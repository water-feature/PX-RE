import contextlib,errno,hashlib,io,json,os,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import backup,backup_destinations
from restore_preflight import RestoreError

def sleepy_worker(*args):time.sleep(30)

class StreamTests(unittest.TestCase):
    def test_short_reads_and_writes_preserve_all_bytes_and_stream_hash(self):
        with tempfile.TemporaryFile() as source,tempfile.TemporaryFile() as target:
            content=bytes(range(256))*101;source.write(content);source.flush()
            real_read=os.pread;real_write=os.write
            with patch('backup.os.pread',side_effect=lambda fd,n,off:real_read(fd,min(n,7),off)),patch('backup.os.write',side_effect=lambda fd,data:real_write(fd,data[:5])):
                digest=backup.copy_stream(source.fileno(),target.fileno(),len(content),lambda:None,Mock(),chunk=113)
            target.seek(0);self.assertEqual(target.read(),content);self.assertEqual(digest,hashlib.sha256(content).hexdigest())
    def test_unexpected_eof_and_disk_full_are_failures(self):
        with tempfile.TemporaryFile() as source,tempfile.TemporaryFile() as target:
            source.write(b'1234');source.flush()
            with self.assertRaisesRegex(RestoreError,'stopped returning data'):backup.copy_stream(source.fileno(),target.fileno(),8,lambda:None,Mock())
            with patch('backup.os.write',side_effect=OSError(errno.ENOSPC,'disk full')),self.assertRaises(OSError):backup.copy_stream(source.fileno(),target.fileno(),4,lambda:None,Mock())
    def test_waiting_worker_is_killed_on_disconnect_and_stall(self):
        for mode in ('disconnect','stall'):
            with self.subTest(mode=mode),tempfile.TemporaryFile() as source,tempfile.TemporaryFile() as target,patch('backup.copy_worker',sleepy_worker):
                check=Mock(side_effect=RestoreError('Source SSD disconnected')) if mode=='disconnect' else lambda:None
                started=time.monotonic()
                with self.assertRaisesRegex(RestoreError,'disconnected|stalled'):backup.guarded_copy(source.fileno(),target.fileno(),4,check,Mock(),Path('/tmp'),stall_seconds=.1)
                self.assertLess(time.monotonic()-started,3)

class CreationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.source=self.root/'source';self.source.write_bytes(bytes(range(256))*64);self.destination=self.root/'output';self.destination.mkdir()
        self.identity={'path':str(self.source),'bytes':self.source.stat().st_size,'rdev':self.source.stat().st_rdev,'model':'PX source','serial':'TEST','major_minor':'0:0'}
    def create(self,**kwargs):
        with patch('backup.source_identity',return_value=self.identity),patch('backup.TargetMonitor'),patch('backup.layout_from_mbr'),patch('backup.probe_publication'),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return backup.create_backup(self.identity,self.destination,**kwargs)
    def test_image_is_in_root_source_open_is_read_only_and_hash_matches(self):
        original=os.open;flags=[]
        def opened(path,mode,*args,**kwargs):
            if str(path)==str(self.source):flags.append(mode)
            return original(path,mode,*args,**kwargs)
        before=self.source.read_bytes()
        with patch('backup.os.open',side_effect=opened):result=self.create()
        self.assertTrue(flags);self.assertTrue(all(flag&os.O_ACCMODE==os.O_RDONLY for flag in flags))
        image=self.destination/result['image'];self.assertEqual(image.parent,self.destination)
        self.assertEqual(image.read_bytes(),before);self.assertEqual(self.source.read_bytes(),before)
        self.assertEqual(result['sha256'],hashlib.sha256(before).hexdigest())
        self.assertTrue(image.with_name(image.name+'.sha256').exists());self.assertEqual(json.loads(image.with_name(image.name+'.json').read_text())['status'],'complete')
        self.assertFalse(list(self.destination.glob('*.partial')))
    def test_insufficient_space_does_not_open_the_source_or_create_output(self):
        with patch('backup.shutil.disk_usage',return_value=type('Space',(),{'free':0})()),patch('backup.os.open') as opened,self.assertRaisesRegex(RestoreError,'free space'):self.create()
        opened.assert_not_called();self.assertEqual(list(self.destination.iterdir()),[])
    def test_disconnect_leaves_hidden_partial_and_no_completed_image(self):
        with self.assertRaisesRegex(RestoreError,'destination disconnected'):self.create(destination_check=Mock(side_effect=RestoreError('destination disconnected')))
        self.assertFalse(list(self.destination.glob('*.img')));self.assertTrue(list(self.destination.glob('.*.partial')))
    def test_publication_never_replaces_existing_image(self):
        final=self.destination/'existing.img';final.write_bytes(b'keep this');partial=self.destination/'.new.partial';partial.write_bytes(b'new')
        with self.assertRaises(FileExistsError):backup.publish(partial,final)
        self.assertEqual(final.read_bytes(),b'keep this');self.assertEqual(partial.read_bytes(),b'new')

class DestinationTests(unittest.TestCase):
    def test_writable_share_is_restored_to_read_only_after_success_or_failure(self):
        for failed in (False,True):
            with self.subTest(failed=failed),tempfile.TemporaryDirectory() as tmp:
                info={'source':'Backup disk','fstype':'9p','options':'ro'};item={'kind':'share','path':tmp,'info':info}
                run=Mock(return_value=type('Result',(),{'returncode':0})())
                with patch('backup_destinations.mount_info',return_value=info),patch('backup_destinations.subprocess.run',run),patch.object(Path,'is_mount',return_value=True):
                    try:
                        with backup_destinations.destination_root(item):
                            if failed:raise RestoreError('copy failed')
                    except RestoreError:self.assertTrue(failed)
                mounts=[call.args[0] for call in run.call_args_list if call.args[0][0]=='mount']
                self.assertEqual(mounts[0][4],'rw,trans=virtio,version=9p2000.L');self.assertEqual(mounts[-1][4],'ro,trans=virtio,version=9p2000.L')
    def test_fat32_rejected_for_large_backup_and_source_not_offered_as_destination(self):
        source={'path':'/dev/sda','bytes':240057407488}
        nodes={'blockdevices':[{'path':'/dev/sda','type':'disk','size':source['bytes'],'fstype':'vfat','maj:min':'8:0','ro':False,'mountpoints':[]},{'path':'/dev/sdb','type':'disk','size':500000000000,'maj:min':'8:16','ro':False,'mountpoints':[],'children':[{'path':'/dev/sdb1','type':'part','size':499999000000,'fstype':'vfat','maj:min':'8:17','ro':False,'mountpoints':[]}]}]}
        original=Path.read_text
        with patch('backup_destinations.disk_token',return_value=(1,2,3,'4')),patch('backup_destinations.subprocess.check_output',return_value=json.dumps(nodes)),patch.object(Path,'read_text',lambda p,*a,**kw:'Filename Type Size Used Priority\n' if str(p)=='/proc/swaps' else original(p,*a,**kw)):
            found,rejected=backup_destinations.destinations(source,[])
        self.assertEqual(found,[]);self.assertEqual(len(rejected),1);self.assertIn('FAT32',rejected[0][1])
    def test_disconnect_prompt_occurs_only_after_destination_is_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);closed=[]
            @contextlib.contextmanager
            def mounted(item):
                yield root,lambda:None
                closed.append(True)
            source={'path':'/dev/sda','bytes':1000,'model':'Prophet X SSD','serial':'TEST'}
            answers=iter(['1','YES',''])
            def answer(prompt):
                if 'Press Enter' in prompt:self.assertTrue(closed)
                return next(answers)
            with patch('backup.sources',return_value=([source],[])),patch('backup_destinations.destinations',return_value=([{'kind':'share','label':'Backup disk root'}],[])),patch('backup_destinations.destination_root',mounted),patch('backup.create_backup',return_value={'image':'new.img','sha256':'abc'}) as create,patch('builtins.input',side_effect=answer),contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(backup.guided([]),0)
            create.assert_called_once();self.assertEqual(create.call_args.args[1],root)
            self.assertIn('DISCONNECT THE PROPHET X SSD',output.getvalue())

    def test_failed_unmount_never_recursively_deletes_volume_contents(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);disk=root/'disk';disk.touch();mountpoint=root/'mount';mountpoint.mkdir();important=mountpoint/'existing-owner-file'
            item={'disk':{'path':str(disk),'size':10000,'maj:min':'0:0'},'path':str(disk),'fstype':'ext4','token':(1,)}
            fresh={'blockdevices':[{'path':str(disk),'ro':False,'mountpoints':[],'fstype':'ext4','maj:min':'0:0'}]}
            def run(args,**kwargs):
                if args[0]=='mount':important.write_text('preserve this')
                if args[0]=='umount':raise subprocess.CalledProcessError(1,args)
            with patch('backup_destinations.disk_token',return_value=(1,)),patch('backup_destinations.TargetMonitor'),patch('backup_destinations.tempfile.mkdtemp',return_value=str(mountpoint)),patch('backup_destinations.subprocess.check_output',return_value=json.dumps(fresh)),patch('backup_destinations.subprocess.run',side_effect=run),patch.object(Path,'read_text',return_value=''),contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(subprocess.CalledProcessError):
                    with backup_destinations.mounted_volume(item,True):pass
            self.assertEqual(important.read_text(),'preserve this')

    def test_backup_search_releases_unselected_formatted_target_before_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'backupdisk';target=root/'formatted-target';source.mkdir();target.mkdir();image=source/'backup.img';image.write_bytes(b'backup')
            opened=[]
            source_stack=contextlib.ExitStack();source_stack.callback(opened.append,'source closed')
            target_stack=contextlib.ExitStack();target_stack.callback(opened.append,'target closed')
            roots=backup_destinations.BackupRoots([]);roots.extend([source,target]);roots.mounted=[(source,source_stack),(target,target_stack)]
            roots.keep_for(image)
            self.assertEqual(opened,['target closed']);self.assertEqual(list(roots),[source])
            source_stack.close();target_stack.close();self.assertEqual(opened,['target closed','source closed'])

class PublicationTests(unittest.TestCase):
    setUp=CreationTests.setUp
    create=CreationTests.create
    def test_publication_creates_no_empty_destination_and_never_uses_replace(self):
        partial=self.destination/'.new.partial';partial.write_bytes(b'complete')
        final=self.destination/'new.img'
        with patch('backup.os.open',side_effect=AssertionError('reservation opened')),patch('backup.os.replace',side_effect=AssertionError('overwriting replace')):
            backup.publish(partial,final)
        self.assertEqual(final.read_bytes(),b'complete');self.assertFalse(partial.exists())
    def test_destination_created_during_rename_is_preserved(self):
        partial=self.destination/'partial';partial.write_bytes(b'copy');final=self.destination/'final';real=backup.rename_noreplace
        def race(source,target):
            target.write_bytes(b'owner data');real(source,target)
        with patch('backup.rename_noreplace',side_effect=race),self.assertRaises(FileExistsError):backup.publish(partial,final)
        self.assertEqual(final.read_bytes(),b'owner data');self.assertEqual(partial.read_bytes(),b'copy')
    def test_unsupported_rename_uses_exclusive_link_without_recopy_or_overwrite(self):
        for exists in (False,True):
            with self.subTest(exists=exists):
                partial=self.destination/('partial'+str(exists));partial.write_bytes(b'complete')
                final=self.destination/('final'+str(exists))
                if exists:final.write_bytes(b'owner data')
                with patch('backup.rename_noreplace',side_effect=OSError(errno.EOPNOTSUPP,'unsupported')):
                    if exists:
                        with self.assertRaises(FileExistsError):backup.publish(partial,final)
                        self.assertEqual(final.read_bytes(),b'owner data');self.assertTrue(partial.exists())
                    else:
                        before=partial.stat().st_ino;backup.publish(partial,final)
                        self.assertEqual(final.stat().st_ino,before);self.assertEqual(final.read_bytes(),b'complete');self.assertFalse(partial.exists())
    def test_failed_unlink_after_exclusive_link_can_be_retried(self):
        partial=self.destination/'partial';partial.write_bytes(b'complete');final=self.destination/'final'
        original=Path.unlink
        def unlink(path,*args,**kwargs):
            if path==partial:raise PermissionError('temporary unlink refused')
            return original(path,*args,**kwargs)
        with patch('backup.rename_noreplace',side_effect=OSError(errno.EINVAL,'unsupported')),patch.object(Path,'unlink',unlink),self.assertRaises(PermissionError):backup.publish(partial,final)
        self.assertTrue(partial.exists());self.assertEqual(final.read_bytes(),b'complete')
        backup.publish(partial,final);self.assertFalse(partial.exists());self.assertEqual(final.read_bytes(),b'complete')
    def test_console_retry_cleans_partial_after_sidecar_link_succeeded(self):
        for suffix in ('.sha256.partial','.json.partial','.img.partial'):
            with self.subTest(suffix=suffix):
                original=Path.unlink;failed=False
                def unlink(path,*args,**kwargs):
                    nonlocal failed
                    if path.name.endswith(suffix) and not failed:
                        failed=True;raise PermissionError('unlink refused after successful publication')
                    return original(path,*args,**kwargs)
                with patch('backup.rename_noreplace',side_effect=OSError(errno.EINVAL,'unsupported')),patch.object(Path,'unlink',unlink),patch('builtins.input',return_value='1'):
                    result=self.create(interactive=True)
                self.assertTrue(failed);self.assertTrue((self.destination/result['image']).exists());self.assertFalse(list(self.destination.glob('*.partial')))
                for path in self.destination.iterdir():path.unlink()
    def test_preflight_refuses_unsupported_filesystem_before_source_access(self):
        with patch('backup.rename_noreplace',side_effect=OSError(errno.EOPNOTSUPP,'unsupported')),patch('backup.os.link',side_effect=OSError(errno.EOPNOTSUPP,'unsupported')),patch('backup.source_identity') as source, self.assertRaisesRegex(RestoreError,'Nothing copied'):
            backup.create_backup(self.identity,self.destination)
        source.assert_not_called();self.assertEqual(list(self.destination.iterdir()),[])
    def test_existing_empty_file_and_symlink_are_preserved(self):
        final=self.destination/'final';partial=self.destination/'partial';partial.write_bytes(b'copy')
        final.touch()
        with self.assertRaises(FileExistsError):backup.publish(partial,final)
        final.unlink();final.symlink_to(self.destination/'absent')
        with self.assertRaises(FileExistsError):backup.publish(partial,final)
        self.assertTrue(final.is_symlink());self.assertEqual(partial.read_bytes(),b'copy')
    def failed_completion(self,stage):
        actual=backup.publish;count=0
        def publish(source,target):
            nonlocal count
            count+=1
            if count==stage:raise PermissionError('injected finalization failure')
            actual(source,target)
        with patch('backup.publish',side_effect=publish),self.assertRaises(backup.BackupCompletionError):self.create()
        return next(self.destination.glob('.*.img.partial'))
    def test_each_publication_failure_can_finish_without_source_or_copy(self):
        for stage in (1,2,3):
            with self.subTest(stage=stage):
                partial=self.failed_completion(stage)
                with patch('backup.source_identity',side_effect=AssertionError('source accessed')),patch('backup.guarded_copy',side_effect=AssertionError('recopy')),patch('backup.layout_from_mbr'):
                    result=backup.finish_backup(partial)
                self.assertEqual((self.destination/result['image']).read_bytes(),self.source.read_bytes())
                self.assertFalse(partial.exists())
                for path in self.destination.iterdir():path.unlink()
    def test_recovery_rejects_incomplete_mismatch_and_existing_image_without_changes(self):
        partial=self.failed_completion(1);meta=next(self.destination.glob('.*.json.partial'));original=meta.read_bytes()
        result=json.loads(original)
        for field,value in [('status','incomplete'),('bytes',1),('sha256','0'*64),('image','other.img')]:
            with self.subTest(field=field):
                changed=dict(result);changed[field]=value;meta.write_text(json.dumps(changed))
                before={p.name:p.read_bytes() for p in self.destination.iterdir()}
                with self.assertRaises(RestoreError):backup.finish_backup(partial)
                self.assertEqual(before,{p.name:p.read_bytes() for p in self.destination.iterdir()})
        meta.write_bytes(original);final=self.destination/result['image'];final.write_bytes(b'existing owner data')
        with self.assertRaises(RestoreError):backup.finish_backup(partial)
        self.assertEqual(final.read_bytes(),b'existing owner data');self.assertTrue(partial.exists())
    def test_rename_error_names_operation_and_progress_ends_first(self):
        events=[]
        def fail(*args):events.append('rename');raise PermissionError('denied')
        with patch('backup.source_identity',return_value=self.identity),patch('backup.TargetMonitor'),patch('backup.layout_from_mbr'),patch('backup.probe_publication'),patch.object(backup.Progress,'finish',side_effect=lambda:events.append('newline')),patch('backup.publish',side_effect=fail),contextlib.redirect_stdout(io.StringIO()) as out,contextlib.redirect_stderr(io.StringIO()) as err,self.assertRaises(backup.BackupCompletionError):
            backup.create_backup(self.identity,self.destination)
        self.assertLess(events.index('newline'),events.index('rename'))
        self.assertIn('Could not rename the checksum file',err.getvalue());self.assertIn('Do not recopy',err.getvalue());self.assertNotIn('Backup incomplete',err.getvalue())
        self.assertIn('Saving checksum and backup information',out.getvalue());self.assertIn('Renaming completed backup files',out.getvalue());self.assertNotIn('Finaliz',out.getvalue())
    def test_console_retries_each_rename_without_source_or_recopy(self):
        for suffix in ('.sha256','.json','.img'):
            with self.subTest(suffix=suffix):
                real_publish=backup.publish;copy=backup.guarded_copy;failed=False;source_closed=[]
                monitor=Mock();monitor.close.side_effect=lambda:source_closed.append(True)
                def publish(source,target):
                    nonlocal failed
                    self.assertTrue(source_closed,'Source monitor still open during rename')
                    if target.name.endswith(suffix) and not failed:failed=True;raise PermissionError('injected rename failure')
                    return real_publish(source,target)
                def identify(*args):
                    if failed:raise AssertionError('Source accessed after rename failed')
                    return self.identity
                with patch('backup.source_identity',side_effect=identify),patch('backup.TargetMonitor',return_value=monitor),patch('backup.layout_from_mbr'),patch('backup.probe_publication'),patch('backup.publish',side_effect=publish),patch('backup.guarded_copy',wraps=copy) as copied,patch('builtins.input',return_value='1'),contextlib.redirect_stdout(io.StringIO()) as out,contextlib.redirect_stderr(io.StringIO()):
                    result=backup.create_backup(self.identity,self.destination,interactive=True)
                self.assertTrue(failed);self.assertEqual(copied.call_count,1);self.assertEqual((self.destination/result['image']).read_bytes(),self.source.read_bytes())
                self.assertIn('Retry this step',out.getvalue())
                for path in self.destination.iterdir():path.unlink()
    def test_console_retries_failed_sidecar_fsync_without_recopy(self):
        for suffix in ('.sha256.partial','.json.partial'):
            with self.subTest(suffix=suffix):
                real_sync=os.fsync;failed=False
                def sync(fd):
                    nonlocal failed
                    target=next(self.destination.glob('*'+suffix),None)
                    if target and os.fstat(fd).st_ino==target.stat().st_ino and not failed:
                        failed=True;raise OSError(errno.EIO,'injected metadata flush failure')
                    return real_sync(fd)
                with patch('backup.os.fsync',side_effect=sync),patch('builtins.input',return_value='1'),contextlib.redirect_stdout(io.StringIO()) as out,contextlib.redirect_stderr(io.StringIO()) as err:
                    result=self.create(interactive=True)
                self.assertTrue(failed);self.assertTrue((self.destination/result['image']).exists())
                for path in self.destination.iterdir():path.unlink()
    def test_return_to_menu_keeps_copy_and_no_completed_image(self):
        with patch('backup.publish',side_effect=PermissionError('denied')),patch('builtins.input',return_value='2'),self.assertRaises(backup.BackupCompletionError):self.create(interactive=True)
        self.assertTrue(list(self.destination.glob('.*.img.partial')));self.assertFalse(list(self.destination.glob('*.img')))
    def test_existing_final_image_does_not_gain_wrong_sidecars(self):
        image=self.destination/'.ProphetX-backup-test.img.partial';image.write_bytes(b'copy')
        final=self.destination/'ProphetX-backup-test.img';final.write_bytes(b'owner data')
        result={'image':final.name,'bytes':4,'sha256':'0'*64}
        with patch('backup.layout_from_mbr'),self.assertRaises(backup.BackupCompletionError):
            with contextlib.redirect_stderr(io.StringIO()):backup.complete_backup(backup.BackupCompletion(image,result))
        self.assertEqual(final.read_bytes(),b'owner data');self.assertFalse(list(self.destination.glob('*.sha256')))
    def test_backup_choices_hide_rejections_and_log_them(self):
        source=dict(self.identity)
        source.update(serial='TEST',model='PX')
        with patch('backup.sources',return_value=([source],[('/dev/system','in use')])),patch('backup_destinations.destinations',return_value=([],[('/dev/nope','unsupported')])),patch('backup.log_rejections') as log,contextlib.redirect_stdout(io.StringIO()) as out,contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(backup.guided([]),1)
        self.assertNotIn('/dev/system',out.getvalue());self.assertNotIn('/dev/nope',out.getvalue());self.assertEqual(log.call_count,2)
        self.assertIn('GiB',out.getvalue())
