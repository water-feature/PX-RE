import contextlib,copy,io,json,os,stat,struct,subprocess,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch,Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import restore_preflight as pre
import restore

class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.p=Path(self.tmp.name)/'source.raw'
        m=bytearray(512);m[510:]=b'\x55\xaa'
        for i,(flag,kind,start,length) in enumerate([(128,177,2048,524288),(0,179,526336,8192)]):
            m[446+i*16]=flag;m[450+i*16]=kind;struct.pack_into('<II',m,454+i*16,start,length)
        with self.p.open('wb') as f:f.write(m);f.truncate((526336+8192)*512)
    def test_layout_and_truncation(self):
        self.assertEqual(pre.backup_layout(self.p)['sample_start'],526336)
        with self.p.open('r+b') as f:f.truncate(512)
        with self.assertRaises(pre.RestoreError):pre.backup_layout(self.p)
    def test_bad_signature(self):
        with self.p.open('r+b') as f:f.seek(510);f.write(b'xx')
        with self.assertRaises(pre.RestoreError):pre.backup_layout(self.p)
    def test_preflight_hashes_only_maintenance(self):
        maintenance=self.p.with_name('maintenance.img')
        maintenance.write_bytes(b'maintenance')
        with patch.object(pre,'digest_file',return_value=pre.BOOT_SHA256) as digest:
            layout,identities=pre.verify_inputs(self.p,maintenance)
            digest.assert_called_once_with(maintenance)
            self.assertEqual(layout['sample_start'],526336)
            self.assertIn(str(self.p),identities)
    def test_local_build_digest_is_session_specific(self):
        image=self.p.with_name('maintenance.img')
        image.write_bytes(b'own build')
        expected=pre.digest_file(image)
        pre.verify_inputs(self.p,image,built_sha256=expected)
        with self.assertRaises(pre.RestoreError):pre.verify_inputs(self.p,image)
        image.write_bytes(b'own builD')
        with self.assertRaisesRegex(pre.RestoreError,'changed after building'):
            pre.verify_inputs(self.p,image,built_sha256=expected)

    def test_wrong_maintenance_hash_rejected(self):
        with patch.object(pre,'digest_file',return_value='1'*64):
            with self.assertRaises(pre.RestoreError):pre.verify_inputs(self.p,self.p)
    def test_chs_rounding_and_bad_capacity(self):
        self.assertEqual(pre.boundary(526336,300000000000,585922680),585922679)
        with self.assertRaises(pre.RestoreError):pre.boundary(526336,300000000000,500000000)

class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.swap=self.root/'swaps';self.swap.write_text('Filename Type Size Used Priority\n')
        self.node={'name':'sdz','path':'/dev/sdz','type':'disk','size':500000000000,'model':'MODEL','serial':'SERIAL','log-sec':512,'mountpoints':[None],'ro':False,'maj:min':'8:240'}
        self.oldstat=Path.stat
    def inspect(self,n,source=False):
        old=self.oldstat
        def fake(path,*a,**kw):
            if str(path)=='/dev/sdz':return types.SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=123)
            return old(path,*a,**kw)
        runner=lambda *a,**kw:types.SimpleNamespace(stdout=json.dumps({'blockdevices':[n]}))
        with patch.object(Path,'stat',fake):return pre.inspect_target('/dev/sdz',240057407488,run=runner,sys_root=self.root,swaps_path=self.swap,source=source)
    def test_valid_disk(self):self.assertEqual(self.inspect(self.node)['serial'],'SERIAL')
    def test_equal_factory_size_is_accepted(self):
        self.assertEqual(self.inspect(dict(self.node,size=240057407488))['bytes'],240057407488)
    def test_one_sector_too_small_is_rejected_with_exact_sizes(self):
        with self.assertRaisesRegex(pre.RestoreError,r'240,057,406,976 bytes; backup requires at least 240,057,407,488 bytes .*512 bytes'):
            self.inspect(dict(self.node,size=240057406976))
    def test_larger_and_upper_capacity_limit(self):
        self.assertEqual(self.inspect(dict(self.node,size=2_000_000_000_000))['bytes'],2_000_000_000_000)
        with self.assertRaisesRegex(pre.RestoreError,'2 TB'):
            self.inspect(dict(self.node,size=2_000_000_000_512))
    def test_equal_size_does_not_bypass_target_safety(self):
        for change in ({'ro':True},{'mountpoints':['/mounted']},{'log-sec':4096}):
            with self.subTest(change=change),self.assertRaises(pre.RestoreError):
                self.inspect(dict(self.node,size=240057407488,**change))
    def test_rejects_unsafe_variants(self):
        variants=[{'log-sec':4096},{'size':200000000000},{'ro':True},{'serial':''},{'model':''},{'type':'part'},{'mountpoints':['/']},{'children':[{'path':'/dev/sdz1','ro':False,'mountpoints':['/backup'],'maj:min':'8:241'}]}]
        for change in variants:
            with self.subTest(change=change),self.assertRaises(pre.RestoreError):self.inspect(dict(self.node,**change))
    def test_swap_rejected(self):
        self.swap.write_text('Filename Type Size Used Priority\n/dev/sdz partition 100 0 -1\n')
        with self.assertRaises(pre.RestoreError):self.inspect(self.node)
    def test_holder_rejected(self):
        d=self.root/'dev/block/8:240/holders';d.mkdir(parents=True);(d/'dm-0').touch()
        with self.assertRaises(pre.RestoreError):self.inspect(self.node)

    def test_virtualbox_mapping_without_serial_uses_kernel_disk_generation(self):
        seq=self.root/'dev/block/8:240/diskseq';seq.parent.mkdir(parents=True);seq.write_text('71')
        disk=dict(self.node,model='VBOX HARDDISK',serial='')
        identity=self.inspect(disk)
        self.assertEqual(identity['serial'],'')
        self.assertEqual(identity['kernel_diskseq'],'71')
        self.assertIn('raw-disk mapping',identity['identity_note'])
        seq.write_text('72');self.assertNotEqual(self.inspect(disk),identity)
        seq.unlink()
        with self.assertRaisesRegex(pre.RestoreError,'kernel disk sequence'):self.inspect(disk)
    def test_virtualbox_mapping_still_rejects_mounted_read_only_and_wrong_sector_size(self):
        seq=self.root/'dev/block/8:240/diskseq';seq.parent.mkdir(parents=True);seq.write_text('71')
        disk=dict(self.node,model='VBOX HARDDISK',serial='')
        for change in ({'ro':True},{'mountpoints':['/mnt']},{'log-sec':4096},{'size':200000000000}):
            with self.subTest(change=change),self.assertRaises(pre.RestoreError):self.inspect(dict(disk,**change))

    def test_backup_source_allows_read_only_but_still_rejects_mounts(self):
        self.assertEqual(self.inspect(dict(self.node,ro=True),source=True)['serial'],'SERIAL')
        with self.assertRaises(pre.RestoreError):self.inspect(dict(self.node,ro=True,mountpoints=['/mounted']),source=True)

class GuestFailureTests(unittest.TestCase):
    def run_script(self,answer,fail_command=''):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);log=root/'calls'
            stub='#!/bin/sh\necho "$(basename "$0") $*" >> "$CALLS"\n[ "$(basename "$0")" != "$FAIL_COMMAND" ]\n'
            for cmd in ['dd','fdisk','mount','mkqnx6fs','cp','sync','umount','find','grep','ls','df','rm']:
                p=root/cmd;p.write_text(stub);p.chmod(0o755)
            env=dict(os.environ,PATH=str(root)+':/usr/bin:/bin',CALLS=str(log),FAIL_COMMAND=fail_command)
            r=subprocess.run(['sh',str(Path(__file__).resolve().parents[1]/'qnx_restore.sh'),'/dev/hd1','/dev/hd2','526336','585922679'],input=answer,text=True,capture_output=True,env=env)
            return r,log.read_text() if log.exists() else ''
    def test_erase_decline_has_no_disk_calls(self):
        r,calls=self.run_script('NO\n');self.assertNotEqual(r.returncode,0);self.assertEqual(calls,'')
    def test_format_decline_does_not_format(self):
        r,calls=self.run_script('ERASE\nNO\n');self.assertNotEqual(r.returncode,0);self.assertNotIn('mkqnx6fs',calls);self.assertNotIn('cp ',calls)
    def test_copy_error_stops_before_success_cleanup(self):
        r,calls=self.run_script('ERASE\nFORMAT\n','cp');self.assertNotEqual(r.returncode,0);self.assertIn('cp ',calls);self.assertNotIn('sync ',calls);self.assertNotIn('PX_COPY_OK',r.stdout);self.assertNotIn('PX_RESTORE_OK',r.stdout)
    def test_format_error_does_not_copy(self):
        r,calls=self.run_script('ERASE\nFORMAT\n','mkqnx6fs');self.assertNotEqual(r.returncode,0);self.assertNotIn('cp ',calls)

class HandoffTests(unittest.TestCase):
    def console(self):
        c=Mock();c.send=Mock();c.command=Mock();c.upload=Mock()
        samples=iter([b'# ',b'Total Sectors : 45360\n',b'PX_INFO_BOOT\n',b'Total Sectors : 4193280\n',b'PX_INFO_SOURCE\n',b'Total Sectors : 8385930\n',b'PX_INFO_TARGET\n',b'QNX6 177 2048 526335 33 524288 256 MB *\nQNX6 179 526336 4194303 1 3667968 1 MB\nPX_SOURCE_TABLE_END\n',b'PX_CONFIRM_ERASE\n'])
        def expect(pattern,*args,**kwargs):
            import re
            m=re.search(pattern,next(samples),re.M)
            if not m:raise AssertionError('Bad simulated console transcript')
            return m
        c.expect.side_effect=expect;return c
    def run_changed_target(self,effects):
        c=self.console();confirmation=Mock();check=Mock(side_effect=effects)
        with contextlib.redirect_stdout(io.StringIO()),self.assertRaises(pre.RestoreError):
            restore.run_guest(c,{'bytes':2147483648,'sample_start':526336,'sample_end':4194303},4294967296,confirmation,check,'')
        self.assertNotIn(('ERASE',),[call.args for call in c.send.call_args_list])
        return confirmation
    def test_change_before_confirmation_prevents_erase(self):
        self.assertFalse(self.run_changed_target([pre.RestoreError('changed')]).called)
    def test_change_during_confirmation_prevents_erase(self):
        self.assertTrue(self.run_changed_target([None,pre.RestoreError('changed')]).called)
    def test_only_erase_prompts_user_and_format_proceeds_after_table_check(self):
        c=Mock();c.send=Mock();c.command=Mock();c.upload=Mock();c.copy_progress=None
        samples=iter([
            b'# ',b'Total Sectors : 45360\n',b'PX_INFO_BOOT\n',
            b'Total Sectors : 4193280\n',b'PX_INFO_SOURCE\n',
            b'Total Sectors : 8385930\n',b'PX_INFO_TARGET\n',
            b'QNX6 177 2048 526335 33 524288 256 MB *\nQNX6 179 526336 4194303 1 3667968 1 MB\nPX_SOURCE_TABLE_END\n',
            b'PX_CONFIRM_ERASE\n',
            b'QNX6 177 2048 526335 33 524288 256 MB *\nQNX6 179 526336 8385927 490 7859592 3837 MB\nPX_CONFIRM_FORMAT\n',
            b'PX_COPY_STARTED\n',b'PX_COPY_OK\n',b'PX_FILE_COUNTS:5:5\n',b'PX_RESTORE_OK\n',
        ])
        def expect(pattern,*args,**kwargs):
            import re
            m=re.search(pattern,next(samples),re.M)
            if not m:raise AssertionError('Bad simulated console transcript')
            return m
        c.expect.side_effect=expect
        confirmation=Mock();check=Mock()
        with contextlib.redirect_stdout(io.StringIO()):
            details=restore.run_guest(c,{'bytes':2147483648,'sample_start':526336,'sample_end':4194303},4294967296,confirmation,check,'')
        confirmation.assert_called_once_with('ERASE')
        self.assertIn(('FORMAT',),[call.args for call in c.send.call_args_list])
        self.assertEqual(details['target_regular_files'],5)
        wait_messages=[call.kwargs.get('wait_message') for call in c.expect.call_args_list if call.kwargs.get('progress')]
        self.assertEqual(wait_messages,['Still formatting the sample partition…',None,'Still verifying read-only target and counting files…'])

class TableTests(unittest.TestCase):
    def test_partition_bounds_and_boot_flag_required(self):
        table=b'1. QNX6 177 2048 526335 33 524288 256 MB *\n2. QNX6 179 526336 8385927 490 7859592 3837 MB\n'
        self.assertTrue(restore.partition_table_matches(table,526336,8385927))
        self.assertFalse(restore.partition_table_matches(table.replace(b'*',b' '),526336,8385927))
        self.assertFalse(restore.partition_table_matches(table,526336,8385928))

class ConsoleTests(unittest.TestCase):
    def test_sector_count_waits_for_complete_line(self):
        code="import time;print('Total Sectors : 4',end='',flush=True);time.sleep(.05);print('193280',flush=True);time.sleep(.2)"
        proc=subprocess.Popen([sys.executable,'-c',code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        try:
            with tempfile.TemporaryFile() as log:
                self.assertEqual(restore.Console(proc,log).expect(restore.SECTOR_LINE,5)[1],b'4193280')
        finally:
            proc.wait(timeout=5);proc.stdin.close();proc.stdout.close()

    def test_real_shell_background_and_error_status(self):
        proc=subprocess.Popen(['sh','-i'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        try:
            with tempfile.TemporaryFile() as log:
                console=restore.Console(proc,log)
                console.command('sleep 0.01 &',5)
                console.command('true',5)
                console.command('printf diagnostic-prefix',5)
                with self.assertRaises(pre.RestoreError):console.command('false',5)
        finally:
            proc.stdin.write(b'exit\n');proc.stdin.flush();proc.wait(timeout=5);proc.stdin.close();proc.stdout.close()

    def test_custom_wait_message_replaces_transfer_warning(self):
        c=object.__new__(restore.Console)
        c.process=Mock();c.process.poll.return_value=None
        c.buffer=b'';c.selector=Mock();c.selector.select.return_value=[]
        c.check_health=None;c.copy_progress=None;c.is_paused=lambda:False
        c.active_time=Mock(side_effect=[0,30,61,62])
        with patch.object(restore.time,'monotonic',side_effect=[0,30,61,61,62]),contextlib.redirect_stdout(io.StringIO()) as out:
            with self.assertRaisesRegex(restore.RestoreError,'Timed out'):
                c.expect(b'never',61,progress=True,wait_message='Still verifying read-only target and counting files…')
        self.assertEqual(out.getvalue().strip(),'Still verifying read-only target and counting files…')

if __name__=='__main__':unittest.main()

class ProgressTests(unittest.TestCase):
    def test_target_counter_ignores_source_and_boot(self):
        p=object.__new__(restore.CopyProgress)
        p.call=Mock(return_value=[{'device':'boot','stats':{'wr_bytes':999}}, {'device':'pxtarget','stats':{'wr_bytes':4096}}])
        self.assertEqual(p.written(),4096)
    def test_progress_reports_bytes_speed_and_elapsed_without_percentage(self):
        p=object.__new__(restore.CopyProgress)
        p.written=Mock(side_effect=[1234,1234+1024**3,1234+2*1024**3]);p.tick=0
        with patch('restore.time.monotonic',side_effect=[0,10,20]),contextlib.redirect_stdout(io.StringIO()) as output:
            p.start();p.update()
        self.assertIn('2.00 GiB written',output.getvalue())
        self.assertIn('102.4 MiB/s',output.getvalue())
        self.assertIn('00:00:20 elapsed',output.getvalue())
        self.assertNotIn('%',output.getvalue())

class DisconnectTests(unittest.TestCase):
    def test_waiting_guest_is_interrupted_by_health_check(self):
        proc=subprocess.Popen([sys.executable,'-c','import time;time.sleep(30)'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        try:
            with tempfile.TemporaryFile() as log:
                console=restore.Console(proc,log)
                console.check_health=Mock(side_effect=pre.RestoreError('Destination SSD disconnected'))
                with self.assertRaisesRegex(pre.RestoreError,'disconnected'):console.expect(b'NEVER',60)
        finally:
            proc.kill();proc.wait(timeout=5);proc.stdin.close();proc.stdout.close()
    def test_failed_target_write_is_fatal(self):
        p=object.__new__(restore.CopyProgress)
        p.call=Mock(return_value=[{'device':'pxtarget','stats':{'wr_bytes':1,'failed_wr_operations':1}}])
        with self.assertRaisesRegex(pre.RestoreError,'I/O failed'):p.written()
    def test_current_rate_falls_to_zero_when_writes_stop(self):
        p=object.__new__(restore.CopyProgress);p.tick=0
        p.written=Mock(side_effect=[0,0,20*1024**2,20*1024**2])
        with patch('restore.time.monotonic',side_effect=[0,0,2,4]),contextlib.redirect_stdout(io.StringIO()) as output:
            p.start();p.update();p.update()
        lines=output.getvalue().splitlines()
        self.assertIn('10.0 MiB/s now',lines[-2])
        self.assertIn('0.0 MiB/s now',lines[-1])
    def monitor(self,root):
        real=root/'devices/block/sdz';real.mkdir(parents=True)
        (real/'diskseq').write_text('100');(real/'size').write_text('2048')
        node=root/'dev/block/8:240';node.parent.mkdir(parents=True);node.symlink_to(real)
        initial=types.SimpleNamespace(st_mode=stat.S_IFBLK,st_dev=1,st_ino=2,st_rdev=3)
        original=Path.stat
        def fake(path,*args,**kwargs):
            if str(path)=='/dev/sdz':return initial
            return original(path,*args,**kwargs)
        with patch.object(Path,'stat',fake):
            monitor=restore.TargetMonitor({'path':'/dev/sdz','major_minor':'8:240','bytes':1048576},sys_root=root,events=False)
        return monitor,real,fake
    def test_removed_kernel_disk_and_reused_device_are_rejected(self):
        for change in ('remove','reconnect','offline','capacity'):
            with self.subTest(change=change),tempfile.TemporaryDirectory() as tmp:
                m,real,fake=self.monitor(Path(tmp))
                if change=='remove':(real/'size').unlink()
                if change=='reconnect':(real/'diskseq').write_text('101')
                if change=='offline':(real/'device').mkdir();(real/'device/state').write_text('offline')
                if change=='capacity':(real/'size').write_text('0')
                with patch.object(Path,'stat',fake),self.assertRaisesRegex(pre.RestoreError,'disconnected or changed'):m.check()
    def test_removal_event_is_fatal_even_after_reconnection(self):
        with tempfile.TemporaryDirectory() as tmp:
            m,real,fake=self.monitor(Path(tmp));m.events=Mock()
            m.events.recv.return_value=('ACTION=remove\0DEVPATH='+m.devpath+'\0').encode()
            with patch.object(Path,'stat',fake),self.assertRaisesRegex(pre.RestoreError,'disconnected or changed'):m.check()

class ApplicationHashTests(unittest.TestCase):
    def test_each_file_checked_even_when_length_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for name in restore.APPLICATION_FILES:(root/name).write_bytes(b'abc')
            original=restore.application_hashes(root)
            with patch.object(restore,'partition_hashes',return_value=original):
                self.assertEqual(restore.verify_application(1,2,{}, {},root),original)
            for name in restore.APPLICATION_FILES:
                (root/name).write_bytes(b'abd')
                with patch.object(restore,'partition_hashes',side_effect=[original,restore.application_hashes(root)]):
                    with self.assertRaisesRegex(pre.RestoreError,name):
                        restore.verify_application(1,2,{}, {},root)
                (root/name).write_bytes(b'abc')

    def test_read_only_partition_detached_on_read_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch('restore.subprocess.check_output',return_value='/dev/loop9') as loop, patch('restore.subprocess.run') as run:
            with self.assertRaisesRegex(pre.RestoreError,"Could not open or read"):
                restore.partition_hashes(7,{'sample_start':526336,'sample_end':526343},tmp)
            self.assertIn('--read-only',loop.call_args.args[0])
            self.assertIn('4096',loop.call_args.args[0])
            self.assertEqual([c.args[0][0] for c in run.call_args_list],['mount','umount','losetup'])

    def test_mount_failure_reports_stderr_and_detaches(self):
        failure=subprocess.CalledProcessError(32,['mount'],stderr='bad superblock')
        with tempfile.TemporaryDirectory() as tmp, patch('restore.subprocess.check_output',return_value='/dev/loop9'), patch('restore.subprocess.run',side_effect=[failure,None]) as run:
            with self.assertRaisesRegex(pre.RestoreError,'mount.*bad superblock'):
                restore.partition_hashes(7,{'sample_start':526336,'sample_end':526343},tmp)
            self.assertEqual(run.call_args.args[0],['losetup','-d','/dev/loop9'])
            self.assertFalse(list(Path(tmp).iterdir()))
