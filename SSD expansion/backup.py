#!/usr/bin/env python3
"""Read a whole Prophet X SSD through a read-only descriptor into a new raw backup."""
import argparse,ctypes,datetime,errno,multiprocessing,hashlib,json,os,re,shutil,stat,subprocess,sys,tempfile,time,uuid
from pathlib import Path
from restore_preflight import RestoreError,inspect_target,layout_from_mbr
from restore import TargetMonitor,partition_hashes

CHUNK=4*1024*1024

def ask(prompt):
    answer=input(prompt)
    print(flush=True)
    return answer


def source_identity(path):
    return inspect_target(path,0,source=True)

def sources():
    nodes=json.loads(subprocess.check_output(['lsblk','--json','--bytes','--nodeps','--output','PATH,TYPE'],text=True))['blockdevices']
    accepted=[];rejected=[]
    for node in nodes:
        if node['type']!='disk':continue
        try:
            identity=source_identity(node['path'])
            fd=os.open(identity['path'],os.O_RDONLY|os.O_EXCL)
            try:layout_from_mbr(os.pread(fd,512,0),identity['bytes'])
            finally:os.close(fd)
            accepted.append(identity)
        except (RestoreError,OSError,ValueError) as error:rejected.append((node['path'],str(error)))
    return accepted,rejected

class Progress:
    def __init__(self,total):self.total=total;self.start=self.last=time.monotonic();self.done=0;self.finished=False
    def __call__(self,done,force=False):
        now=time.monotonic()
        if not force and now-self.last<2:return
        rate=(done-self.done)/1024**2/max(now-self.last,.001)
        percent=100*done/self.total;width=12;filled=min(width,int(width*done/self.total))
        seconds=int(now-self.start);hours,seconds=divmod(seconds,3600);minutes,seconds=divmod(seconds,60)
        line=f'Backup [{"="*filled}{" "*(width-filled)}] {percent:5.1f}% | {done/1024**3:.2f} GiB | {rate:.1f} MiB/s now | {hours:02}:{minutes:02}:{seconds:02}'
        print(('\r' if sys.stdout.isatty() else '')+line,end='' if sys.stdout.isatty() else '\n',flush=True)
        self.last=now;self.done=done
    def finish(self):
        if not self.finished and sys.stdout.isatty():print(flush=True)
        self.finished=True

def copy_stream(source_fd,output_fd,total,check,progress,chunk=CHUNK):
    """Bounded memory, no second source pass; short reads continue, EOF fails."""
    digest=hashlib.sha256();done=0
    while done<total:
        check()
        data=os.pread(source_fd,min(chunk,total-done),done)
        if not data:raise RestoreError(f'Source stopped returning data after {done:,} of {total:,} bytes.')
        view=memoryview(data)
        while view:
            check()
            written=os.write(output_fd,view)
            if written<=0:raise RestoreError('Backup destination stopped accepting data.')
            view=view[written:]
        digest.update(data);done+=len(data);progress(done)
    check();os.fsync(output_fd);check();progress(done,force=True)
    return digest.hexdigest()

def copy_worker(source_fd,output_fd,total,connection,directory):
    done=0;next_space=0
    def check():
        nonlocal next_space
        if time.monotonic()>=next_space:
            if shutil.disk_usage(directory).free<max(0,total-done)+8*1024**2:raise RestoreError('The backup disk no longer has enough free space.')
            next_space=time.monotonic()+2
    def progress(count,force=False):
        nonlocal done
        done=count;connection.send(('progress',count))
    try:connection.send(('complete',copy_stream(source_fd,output_fd,total,check,progress)))
    except BaseException as error:connection.send(('error',str(error) or type(error).__name__))
    finally:connection.close()

def guarded_copy(source_fd,output_fd,total,check,progress,directory,stall_seconds=120):
    # The parent remains responsive to unplug events even when read/write/fsync
    # in the separate worker is blocked in kernel I/O.
    context=multiprocessing.get_context('fork');reader,writer=context.Pipe(duplex=False)
    process=context.Process(target=copy_worker,args=(source_fd,output_fd,total,writer,directory))
    process.start();writer.close();last_progress=time.monotonic();done=0
    try:
        while True:
            check()
            if reader.poll(.25):
                try:kind,value=reader.recv()
                except EOFError:raise RestoreError('Backup copy process exited before completion.')
                if kind=='error':raise RestoreError(value)
                if kind=='complete':
                    check();process.join(timeout=2)
                    if process.exitcode!=0:raise RestoreError('Backup copy process did not exit cleanly.')
                    progress(total,force=True)
                    return value
                done=value;progress(done);last_progress=time.monotonic()
            progress(done)
            if not process.is_alive() and not reader.poll():raise RestoreError('Backup copy process exited before completion.')
            if time.monotonic()-last_progress>stall_seconds:raise RestoreError('Backup stalled: no completed writes for two minutes. Partial backup retained.')
    finally:
        if process.is_alive():
            process.terminate();process.join(timeout=1)
            if process.is_alive():process.kill();process.join(timeout=1)
        reader.close()

def rename_noreplace(source,target):
    """Atomic, OS-enforced refusal of an existing destination; no placeholders."""
    libc=ctypes.CDLL(None,use_errno=True)
    if sys.platform.startswith('linux'):
        function=getattr(libc,'renameat2',None)
        if function is None:raise OSError(errno.ENOSYS,'renameat2 is unavailable')
        function.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
        function.restype=ctypes.c_int
        result=function(-100,os.fsencode(source),-100,os.fsencode(target),1) # AT_FDCWD, RENAME_NOREPLACE
    elif sys.platform=='darwin':
        function=libc.renamex_np
        function.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint];function.restype=ctypes.c_int
        result=function(os.fsencode(source),os.fsencode(target),4) # RENAME_EXCL; host fixture tests only
    else:raise OSError(errno.ENOSYS,'No exclusive rename API on this platform')
    if result:
        code=ctypes.get_errno();raise OSError(code,os.strerror(code),str(target))

def saved_identity(path):
    info=Path(path).lstat()
    if not stat.S_ISREG(info.st_mode):raise RestoreError('Saved backup file is not a regular file: '+str(path))
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns

def publish(partial,final):
    partial=Path(partial);final=Path(final)
    if partial.absolute()==final.absolute():raise RestoreError('Temporary and completed names must differ.')
    identity=saved_identity(partial)
    # A previous hard-link publication may have succeeded before unlink failed.
    if final.exists() and not final.is_symlink() and saved_identity(final)==identity:
        partial.unlink();return
    try:rename_noreplace(partial,final)
    except OSError as error:
        if error.errno not in (errno.ENOSYS,errno.EINVAL,errno.EOPNOTSUPP):raise
        # 9p can lack exclusive rename but support exclusive hard-link creation.
        # This creates the final name pointing at the COMPLETE data, no empty
        # reservation, overwrite, recopy or second allocation of image contents.
        os.link(partial,final,follow_symlinks=False)
        partial.unlink()

def probe_publication(directory):
    """Check successful rename AND collision protection before copying an SSD."""
    with tempfile.TemporaryDirectory(prefix='.px-rename-test-',dir=directory) as work:
        source=Path(work)/'probe.partial';final=Path(work)/'probe'
        source.write_bytes(b'completed fixture');publish(source,final)
        source.write_bytes(b'keep this second fixture')
        try:publish(source,final)
        except FileExistsError:pass
        else:raise RestoreError('Destination did not refuse an existing filename.')
        if final.read_bytes()!=b'completed fixture' or source.read_bytes()!=b'keep this second fixture':
            raise RestoreError('Destination did not preserve existing files in the rename check.')

class BackupCompletionError(RestoreError):
    def __init__(self,completion,error):
        self.completion=completion
        super().__init__(f'Could not {completion.operation}: {str(error) or "interrupted"}')

class BackupCompletion:
    """Only saved image/sidecars and destination access; never the source SSD."""
    def __init__(self,partial,result,check=lambda:None):
        self.partial=Path(partial);self.result=result;self.check=check
        self.final=self.partial.with_name(result['image'])
        self.identity=saved_identity(self.partial);self.failed_writes={};self.operation='check the saved image'
    def save_small(self,path,text):
        if path.exists() or path.is_symlink():
            identity=saved_identity(path)
            if self.failed_writes.get(path)==identity:
                path.unlink() # Only our own unchanged failed temporary write.
            elif identity[2]<=65536 and path.read_text()==text:return
            else:raise RestoreError('Existing backup information differs; preserving it: '+str(path))
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb',buffering=0) as out:
            try:
                remaining=memoryview(text.encode())
                while remaining:
                    written=out.write(remaining)
                    if not written:raise OSError(errno.EIO,'Backup information write stopped')
                    remaining=remaining[written:]
                os.fsync(out.fileno())
            except BaseException:
                info=os.fstat(out.fileno())
                self.failed_writes[path]=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)
                raise
        self.failed_writes.pop(path,None)
    def run(self):
        self.operation='check the saved image';self.check()
        if saved_identity(self.partial)!=self.identity:raise RestoreError('Saved image changed; preserving all files.')
        if (self.final.exists() or self.final.is_symlink()) and (self.final.is_symlink() or saved_identity(self.final)!=self.identity):
            raise RestoreError('Completed image filename already exists; preserving all files.')
        if self.identity[2]!=self.result['bytes']:raise RestoreError('Saved image size differs from completion information.')
        with self.partial.open('rb') as image:layout_from_mbr(image.read(512),self.result['bytes'])
        checksum=self.result['sha256']+'  '+self.result['image']+'\n'
        sidecars=[('.sha256','checksum file',checksum),('.json','backup information file',json.dumps(self.result,indent=2)+'\n')]
        print('Saving checksum and backup information…',flush=True)
        for suffix,label,text in sidecars:
            self.operation='save the '+label;self.check()
            final=self.final.with_name(self.final.name+suffix)
            pending=final.with_name('.'+final.name+'.partial')
            if final.exists() or final.is_symlink():
                if saved_identity(final)[2]>65536 or final.read_text()!=text:
                    raise RestoreError('Existing completed file differs; preserving it: '+str(final))
            else:self.save_small(pending,text)
        print('Renaming completed backup files…',flush=True)
        for suffix,label,text in sidecars:
            self.operation='rename the '+label;self.check()
            final=self.final.with_name(self.final.name+suffix);pending=final.with_name('.'+final.name+'.partial')
            if pending.exists() and (not final.exists() or saved_identity(pending)==saved_identity(final)):
                publish(pending,final)
        self.operation='rename the backup image';self.check();publish(self.partial,self.final)
        return self.result

def complete_backup(completion,interactive=False):
    while True:
        try:return completion.run()
        except (RestoreError,OSError,ValueError,KeyboardInterrupt) as error:
            failure=BackupCompletionError(completion,error)
            print('\n'+str(failure)+'\nThe SSD copy is complete. The copied image and any saved checksum/information files have been retained.'+
                  '\nSaved image: '+str(completion.partial)+'\nDo not recopy the SSD. The source SSD is no longer needed.',file=sys.stderr,flush=True)
            if not interactive:
                print('Keep these files. With the destination writable, use --finish-backup to retry from saved completion metadata when available.',file=sys.stderr,flush=True)
                raise failure from error
            while True:
                print('\n1. Retry this step — no recopy\n2. Return to the menu and keep the saved files',flush=True)
                try:answer=ask('Choose: ').strip()
                except (EOFError,KeyboardInterrupt):raise failure from error
                if answer=='1':break
                if answer=='2':raise failure from error

def finish_backup(partial,interactive=False):
    """Load proven completion metadata; never infer completion from size alone."""
    partial=Path(partial).absolute();name=partial.name
    if not name.startswith('.ProphetX-backup-') or not name.endswith('.img.partial'):
        raise RestoreError('Select the saved hidden .img.partial file.')
    name=name[1:-len('.partial')];final=partial.with_name(name)
    if final.exists() or final.is_symlink():raise RestoreError('Final image already exists; preserving all files.')
    def read_sidecar(suffix):
        pending=partial.with_name('.'+name+suffix+'.partial');published=partial.with_name(name+suffix)
        path=pending if pending.exists() or pending.is_symlink() else published
        if saved_identity(path)[2]>65536:raise RestoreError('Backup information file is too large.')
        text=path.read_text()
        if published.exists() or published.is_symlink():
            if saved_identity(published)[2]>65536 or published.read_text()!=text:
                raise RestoreError('Existing sidecar differs; preserving all files.')
        return text
    result=json.loads(read_sidecar('.json'))
    if not isinstance(result,dict) or not isinstance(result.get('source'),dict):raise RestoreError('Invalid completion metadata.')
    digest=result.get('sha256','');size=result.get('bytes')
    if (result.get('status')!='complete' or result.get('image')!=name or result.get('source_modified') is not False or
        type(size) is not int or size<=0 or result['source'].get('bytes')!=size or
        not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest) or read_sidecar('.sha256')!=digest+'  '+name+'\n'):
        raise RestoreError('Completed backup metadata/checksum do not agree; preserving all files.')
    return complete_backup(BackupCompletion(partial,result),interactive)

def capacity(size):return f'{size/1e9:.2f} GB ({size/1024**3:.2f} GiB)'

def log_rejections(kind,rejected):
    lines=[f'{kind} {path}: {reason}' for path,reason in rejected]
    if not lines:return
    try:
        with Path('/tmp/px-backup-discovery.log').open('a') as log:log.write('\n'.join(lines)+'\n')
    except OSError:pass
    if os.environ.get('PX_BACKUP_DIAGNOSTICS')=='1':print('\n'.join(lines),flush=True)

def write_new(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as out:out.write(data);out.flush();os.fsync(out.fileno())

def create_backup(identity,directory,destination_check=lambda:None,interactive=False):
    directory=Path(directory).resolve(strict=True)
    if not directory.is_dir():raise RestoreError('Select a folder for the new backup.')
    if shutil.disk_usage(directory).free<identity['bytes']+64*1024**2:raise RestoreError('Backup folder needs free space for the entire source disk plus 64 MiB.')
    try:probe_publication(directory)
    except (OSError,RestoreError) as error:raise RestoreError('Destination cannot safely rename backup files. Nothing copied: '+str(error)) from error
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S');name=f'ProphetX-backup-{stamp}-{uuid.uuid4().hex[:8]}.img'
    partial=directory/('.'+name+'.partial')
    source_fd=None;output_fd=None;monitor=None;progress=Progress(identity['bytes']);data_copied=False
    try:
        source_fd=os.open(identity['path'],os.O_RDONLY|os.O_EXCL)
        if source_identity(identity['path'])!=identity:raise RestoreError('Source SSD identity or usage changed before backup.')
        if os.fstat(source_fd).st_rdev!=identity['rdev']:raise RestoreError('Source SSD changed while opening it.')
        monitor=TargetMonitor(identity,failure_message='Source SSD disconnected or changed. Backup stopped.')
        source_layout=layout_from_mbr(os.pread(source_fd,512,0),identity['bytes'])
        output_fd=os.open(partial,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        print('\nCopying\nReading source SSD without writing to it. New file: '+name,flush=True)
        next_usage=0
        def check():
            nonlocal next_usage
            monitor.check();destination_check()
            if time.monotonic()>=next_usage:
                if source_identity(identity['path'])!=identity:raise RestoreError('Source SSD identity or usage changed during backup.')
                next_usage=time.monotonic()+2
        digest=guarded_copy(source_fd,output_fd,identity['bytes'],check,progress,directory);data_copied=True
        progress.finish();os.close(output_fd);output_fd=None
        if partial.stat().st_size!=identity['bytes']:raise RestoreError('Backup output size differs from the source disk.')
        print('Checking application files against the original SSD. Keep both drives connected.',flush=True)
        check()
        with partial.open('rb') as output:
            image_layout=layout_from_mbr(output.read(512),identity['bytes'])
            if image_layout!=source_layout:raise RestoreError('Saved partition layout differs from source.')
            try:
                hashes=partition_hashes(source_fd,source_layout,None)
                check()
                saved=partition_hashes(output.fileno(),image_layout,None)
            except RestoreError as exc:
                raise RestoreError(f'Could not verify backup: {exc}') from exc
            check()
            for filename,digest_value in hashes.items():
                if saved[filename]!=digest_value:raise RestoreError('Backup file differs from original SSD: '+filename)
        print('Application file hashes match the original SSD.',flush=True)
        if source_identity(identity['path'])!=identity:raise RestoreError('Source changed before backup completion.')
        result={'status':'complete','image':name,'bytes':identity['bytes'],'sha256':digest,'source':identity,'application_sha256':hashes,'method':'Streaming SHA-256; destination fsync and three-file readback completed','source_modified':False}
    except BaseException:
        progress.finish()
        print(('\nCopy finished, but completion checks failed.' if data_copied else '\nBackup copy interrupted.')+
              '\nSaved file: '+str(partial)+'\nAny .partial file must not be restored.',file=sys.stderr,flush=True)
        raise
    finally:
        progress.finish()
        if output_fd is not None:os.close(output_fd)
        if source_fd is not None:os.close(source_fd)
        if monitor:monitor.close()
    print('\nCopy complete.',flush=True)
    return complete_backup(BackupCompletion(partial,result,destination_check),interactive)

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--source',type=Path);mode.add_argument('--finish-backup',type=Path)
    parser.add_argument('--output-dir',type=Path)
    args=parser.parse_args(argv)
    try:
        if args.finish_backup:result=finish_backup(args.finish_backup)
        else:
            if not args.output_dir:parser.error('--output-dir is required with --source')
            identity=source_identity(args.source)
            result=create_backup(identity,args.output_dir)
        print('Backup complete: '+result['image']+'\nSHA-256: '+result['sha256'],flush=True);return 0
    except (RestoreError,OSError,ValueError,subprocess.SubprocessError,EOFError,KeyboardInterrupt) as error:
        print('Backup stopped: '+(str(error) or 'interrupted'),file=sys.stderr,flush=True);return 1

def guided(shares):
    """Numbered disk selection. Output is always the chosen volume/share root."""
    from backup_destinations import destinations,destination_root
    try:
        print('\nSource SSD\nCreate a backup. Connect the Prophet X SSD as the source. It will be opened read-only.',flush=True)
        available,rejected=sources()
        log_rejections('Source',rejected)
        if not available:raise RestoreError('No unused Prophet X source SSD found. Attach it to the VM and try again.')
        if len(available)==1:
            source=available[0]
            print(f'Detected source SSD: {source["model"]}, serial {source["serial"] or "not exposed by VM"}, {capacity(source["bytes"])} ({source["path"]}), read-only access.',flush=True)
        else:
            for number,disk in enumerate(available,1):print(f'{number}. {disk["model"]}, serial {disk["serial"] or "not exposed by VM"}, {capacity(disk["bytes"])} ({disk["path"]})',flush=True)
            answer=ask('Source SSD number (0 cancels): ').strip()
            if not answer.isdigit() or not 1<=int(answer)<=len(available):return 0
            source=available[int(answer)-1]
        while True:
            print('\nBackup destinations',flush=True)
            outputs,rejected=destinations(source,shares)
            log_rejections('Destination',rejected)
            if rejected and os.environ.get('PX_BACKUP_DIAGNOSTICS')!='1':
                print('Unavailable drives and partitions:')
                for path,reason in rejected:print(f'  {path}: {reason}')
            print(f'Original SSD {source["path"]} is excluded from destinations.')
            if outputs:
                print('Available destinations (free space checked after selection):')
                for number,disk in enumerate(outputs,1):print(f'{number}. {disk["label"]}')
            else:
                print('No backup destination found. Connect an NTFS, exFAT or Linux drive.')
            print('After connecting a drive, wait for it to spin up, then press R and Enter.')
            answer=ask('Destination number, R to rescan, or 0 to cancel: ').strip().lower()
            if answer=='0' or not answer:return 0
            if answer=='r':
                if source_identity(source['path'])!=source:raise RestoreError('Original SSD changed. Select it again.')
                continue
            if not answer.isdigit() or not 1<=int(answer)<=len(outputs):
                print('Choose a listed number, R or 0.')
                continue
            destination=outputs[int(answer)-1]
            if destination['kind']=='volume':print('A raw-mapped destination must be offline in Windows so only this VM uses its filesystem. A writable host share is the alternative.',flush=True)
            try:
                with destination_root(destination) as (directory,check):
                    free=shutil.disk_usage(directory).free
                    print(f'\nSpace check\nBackup needs {capacity(source["bytes"])} plus 64 MiB; destination has {capacity(free)} free.',flush=True)
                    if free<source['bytes']+64*1024**2:
                        print('Not enough free space. Nothing copied. Choose another destination.')
                        continue
                    if ask('Create backup here? Type YES to start: ').strip().upper()!='YES':return 0
                    result=create_backup(source,directory,check,interactive=True)
            except RestoreError as error:
                if 'Could not mount' in str(error):
                    print('\n'+str(error)+'\nChoose another destination or fix the drive and rescan.',flush=True)
                    continue
                raise
            break
        print('\nBackup complete in the destination disk root: '+result['image'],flush=True)
        print('SHA-256: '+result['sha256'],flush=True)
        print('DISCONNECT THE PROPHET X SSD before restoring. For an internal SATA connection, shut down the PC before removing it.',flush=True)
        ask('Press Enter to return to the menu. ')
        return 0
    except BackupCompletionError:return 1
    except (RestoreError,OSError,ValueError,subprocess.SubprocessError,EOFError,KeyboardInterrupt) as error:
        print('Backup stopped: '+(str(error) or 'interrupted'),file=sys.stderr,flush=True);return 1

if __name__=='__main__':sys.exit(main())
