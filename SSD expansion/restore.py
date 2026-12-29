#!/usr/bin/env python3
"""Guided Prophet X restore, using a verified backup and the tested maintenance guest."""
import argparse,json,os,re,select,selectors,shutil,subprocess,sys,time,uuid,tempfile,socket,stat
from restore_prepare import build_tools,prepare
from pathlib import Path
from restore_preflight import RestoreError,backup_layout,boundary,file_identity,inspect_target,verify_inputs,digest_file
from backup_nbd import BackupNBDServer,describe_backup_volume

SECTOR_LINE=rb'Total Sectors[ \t]*:[ \t]*([0-9]+)[ \t]*\n'

class TargetMonitor:
    """Watch the pinned Linux block device, including remove/reconnect events."""
    def __init__(self,identity,sys_root=Path('/sys'),events=True,failure_message=None):
        self.failure_message=failure_message
        self.path=Path(identity['path']);self.identity=identity;self.sys_root=sys_root
        self.node=sys_root/'dev/block'/identity['major_minor']
        self.real=self.node.resolve(strict=True)
        self.devpath='/'+str(self.real.relative_to(sys_root.resolve()))
        self.initial=self.path.stat()
        self.diskseq=(self.real/'diskseq').read_text().strip()
        self.events=None
        if events:
            self.events=socket.socket(socket.AF_NETLINK,socket.SOCK_DGRAM,15)
            self.events.bind((0,1));self.events.setblocking(False)
        self.check()
    def check(self):
        try:
            if self.events:
                while True:
                    try:data=self.events.recv(65536)
                    except BlockingIOError:break
                    fields=data.decode(errors='replace').split('\0')
                    if 'ACTION=remove' in fields and 'DEVPATH='+self.devpath in fields:
                        raise OSError('device removal event')
            now=self.path.stat()
            if not stat.S_ISBLK(now.st_mode) or (now.st_dev,now.st_ino,now.st_rdev)!=(self.initial.st_dev,self.initial.st_ino,self.initial.st_rdev):raise OSError('device node changed')
            if self.node.resolve(strict=True)!=self.real:raise OSError('kernel device changed')
            if (self.real/'diskseq').read_text().strip()!=self.diskseq:raise OSError('disk was reconnected or replaced')
            if int((self.real/'size').read_text())*512!=self.identity['bytes']:raise OSError('device capacity changed')
            state=self.real/'device/state'
            if state.exists() and state.read_text().strip() in ('offline','transport-offline','deleted','cancel'):raise OSError('device offline')
        except (OSError,ValueError) as e:
            raise RestoreError(self.failure_message or 'Destination SSD disconnected or changed. Restore stopped; the destination is incomplete. Reconnect it and restart with a fresh format.') from e
    def close(self):
        if self.events:self.events.close()

class CopyProgress:
    """Actual target write activity from QEMU; no guessed completion percentage."""
    def __init__(self,path,server,check_devices):
        self.server=server
        self.check_devices=check_devices
        self.pending=b''
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            self.socket.settimeout(60)
            self.socket.connect(str(path))
            self.response()  # QMP greeting
            self.call('qmp_capabilities')
        except BaseException:
            self.socket.close()
            raise
        self.started=None;self.baseline=0;self.tick=0

    def response(self):
        # A read may already be in flight when the backup disappears. Keep
        # checking the target and preserve partial JSON across the pause.
        deadline=self.server.active_time()+60
        while b'\n' not in self.pending:
            self.check_devices()
            if self.server.active_time()>=deadline:
                raise RestoreError('Timed out waiting for QEMU disk status.')
            if not select.select([self.socket],[],[],.25)[0]:continue
            data=self.socket.recv(65536)
            if not data:raise RestoreError('QEMU disk status connection closed.')
            self.pending+=data
        line,self.pending=self.pending.split(b'\n',1)
        return json.loads(line)

    def call(self,command):
        while self.server.reconnecting.is_set():
            self.check_devices()
            time.sleep(.25)
        self.check_devices()
        self.socket.sendall(json.dumps({'execute':command}).encode()+b'\n')
        while True:
            response=self.response()
            if response.get('event')=='BLOCK_IO_ERROR':raise RestoreError('Disk I/O error. Restore stopped; the destination is incomplete.')
            if 'error' in response:raise RestoreError('Copy progress query failed: '+str(response['error']))
            if 'return' in response:return response['return']
    def written(self):
        for device in self.call('query-blockstats'):
            if device.get('device')=='pxtarget':
                stats=device['stats']
                if any(stats.get(key,0) for key in ('failed_wr_operations','failed_rd_operations','failed_flush_operations')):raise RestoreError('Destination disk I/O failed. Restore stopped; the destination is incomplete.')
                return stats['wr_bytes']
        raise RestoreError('Target write statistics unavailable.')
    def start(self):
        self.baseline=self.written();self.started=time.monotonic();self.last_time=self.started;self.last_written=self.baseline;self.update()
    def update(self):
        now=time.monotonic();total=self.written()
        elapsed=max(now-self.started,.001);interval=max(now-self.last_time,.001)
        rate=max(0,total-self.last_written)/1024**2/interval
        written=max(0,total-self.baseline)
        self.last_time=now;self.last_written=total
        width=16;position=self.tick%(width-2)
        if rate>0:self.tick+=1
        bar=' '*position+'=='+ ' '*(width-position-2)
        seconds=int(elapsed);hours,seconds=divmod(seconds,3600);minutes,seconds=divmod(seconds,60)
        line=f'Copy [{bar}] {written/1024**3:.2f} GiB written | {rate:.1f} MiB/s now | {hours:02}:{minutes:02}:{seconds:02} elapsed'
        print(('\r' if sys.stdout.isatty() else '')+line,end='' if sys.stdout.isatty() else '\n',flush=True)
    def finish(self):
        if self.started is not None:
            if sys.stdout.isatty():print(flush=True)
            self.started=None
    def close(self):
        self.socket.close()

class Console:
    def __init__(self,process,log):
        self.check_health=None;self.copy_progress=None;self.is_paused=lambda:False;self.active_time=time.monotonic;self.process=process;self.log=log;self.buffer=b'';self.selector=selectors.DefaultSelector()
        self.selector.register(process.stdout,selectors.EVENT_READ)
    def send(self,line):
        self.process.stdin.write(line.encode()+b'\r');self.process.stdin.flush()
    def expect(self,pattern,timeout=60,progress=False,wait_message=None):
        pattern=re.compile(pattern,re.M);end=self.active_time()+timeout
        next_progress=time.monotonic()+(2 if self.copy_progress and self.copy_progress.started is not None else 60)
        next_health=0
        while True:
            if self.check_health and time.monotonic()>=next_health:
                self.check_health();next_health=time.monotonic()+1
            match=pattern.search(self.buffer)
            if match:
                self.buffer=self.buffer[match.end():];return match
            if self.process.poll() is not None:raise RestoreError('Maintenance guest exited unexpectedly; see the session log.')
            if self.active_time()>end:raise RestoreError('Timed out waiting for the maintenance guest; see the session log.')
            for key,_ in self.selector.select(.25):
                data=os.read(key.fd,65536)
                if not data:raise RestoreError('Maintenance console closed unexpectedly.')
                self.log.write(data);self.log.flush();self.buffer=(self.buffer+data.replace(b'\r',b''))[-2_000_000:]
            if progress and not self.is_paused() and time.monotonic()>=next_progress:
                if self.copy_progress and self.copy_progress.started is not None:
                    self.copy_progress.update();next_progress=time.monotonic()+2
                else:
                    print(wait_message or 'Waiting for the maintenance guest; transfer activity is not confirmed.',flush=True);next_progress=time.monotonic()+60
    def command(self,command,timeout=60):
        marker='PX_CMD_'+uuid.uuid4().hex
        self.send(command+(' ' if command.rstrip().endswith('&') else '; ')+'px_rc=$?; echo '+marker+':$px_rc')
        m=self.expect(marker.encode()+rb':([0-9]+)\n',timeout)
        if m[1]!=b'0':raise RestoreError('Guest command failed: '+command)
        return m.string[:m.start()].decode(errors='replace')
    def upload(self,script):
        delimiter='PX_SCRIPT_'+uuid.uuid4().hex
        self.send("cat > /dev/shmem/qnx_restore.sh <<'"+delimiter+"'")
        self.expect(rb'(?:^|\n)> ')
        for line in script.splitlines():
            self.send(line)
            self.expect(rb'(?:^|\n)> ')
        self.send(delimiter)
        self.command('[ -s /dev/shmem/qnx_restore.sh ] && sh -n /dev/shmem/qnx_restore.sh')


def ask(prompt):
    answer=input(prompt)
    print(flush=True)
    return answer


def partition_table_matches(table,sample_start,sample_end):
    rows=re.findall(rb'QNX6\s+(177|179)\s+(\d+)\s+(\d+)[^\n]*',table)
    expected=[(b'177',b'2048',b'526335'),(b'179',str(sample_start).encode(),str(sample_end).encode())]
    return rows==expected and bool(re.search(rb'QNX6\s+177\s+2048\s+526335[^\n]*\*[ \t]*(?:\n|$)',table))


def run_guest(console,layout,target_bytes,confirm,revalidate,script):
    console.expect(rb'# ',120)
    console.command('export PCI_HW_MODULE=/lib/dll/pci/pci_hw-Intel_x86.so; export PCI_BKWD_COMPAT_MODULE=/lib/dll/pci/pci_bkwd_compat.so')
    console.command('pci-server --aspace-enable > /dev/shmem/px-pci.log 2>&1 &')
    console.command('waitfor /dev/pci')
    console.command('devb-eide eide ioport=0x1f0,irq=14 eide ioport=0x170,irq=15 > /dev/shmem/px-ide.log 2>&1 &')
    console.command('waitfor /dev/hd2',120)
    # fdisk's Total Sectors is CHS-rounded; compare with the exact host size.
    for dev,marker in [('/dev/hd0','PX_INFO_BOOT'),('/dev/hd1','PX_INFO_SOURCE'),('/dev/hd2','PX_INFO_TARGET')]:
        console.send(f'fdisk {dev} info; echo {marker}')
        info=console.expect(SECTOR_LINE,60)
        count=int(info[1]);console.expect(rb'^'+marker.encode()+rb'\n')
        if dev=='/dev/hd0' and count>100000:raise RestoreError('Guest boot disk mapping is wrong.')
        if dev=='/dev/hd1' and abs(layout['bytes']//512-count)>=16065:raise RestoreError('Guest source capacity does not match the backup.')
        if dev=='/dev/hd2':guest_sectors=count
    console.send('fdisk /dev/hd1 show -l; echo PX_SOURCE_TABLE_END')
    table=console.expect(rb'(QNX6\s+177[^\n]+\n[\s\S]*?)^PX_SOURCE_TABLE_END\n')
    if not partition_table_matches(table[1],layout['sample_start'],layout['sample_end']):raise RestoreError('Guest source partition table differs from the verified backup.')
    end=boundary(layout['sample_start'],target_bytes,guest_sectors)
    console.command('mount -t qnx6 -o ro /dev/hd1t179 /src')
    console.command('[ -f /src/ProphetX ] && [ -f /src/ProphetXBackup ] && [ -f /src/startup.sh ]')
    console.upload(script)
    print(f'Sample partition: LBA {layout["sample_start"]}–{end}. A retry starts with a fresh filesystem.',flush=True)
    console.send(f'sh /dev/shmem/qnx_restore.sh /dev/hd1 /dev/hd2 {layout["sample_start"]} {end}')
    console.expect(rb'^PX_CONFIRM_ERASE\n')
    revalidate()
    confirm('ERASE')
    revalidate()
    console.send('ERASE')
    first=console.expect(rb'(?:(QNX6\s+177[^\n]+\n[\s\S]*?)^PX_CONFIRM_FORMAT|^(PX_RESTORE_FAILED:[0-9]+))\n',300)
    if first[2]:raise RestoreError('Boot copy or target partitioning failed.')
    if not partition_table_matches(first[1],layout['sample_start'],end):raise RestoreError('Target partition boundaries differ from the calculated plan. Formatting stopped.')
    print(f'Boot area copied. Formatting sample partition (type 179, LBA {layout["sample_start"]}–{end})…',flush=True)
    revalidate()
    console.send('FORMAT')
    for marker,message,timeout,wait_message in [(b'PX_COPY_STARTED','Copying application and sample files…',300,'Still formatting the sample partition…'),(b'PX_COPY_OK','Copy finished. Checking the read-only target and file counts…',7*24*3600,None)]:
        result=console.expect(rb'^('+marker+rb'|PX_RESTORE_FAILED:[0-9]+)\n',timeout,progress=True,wait_message=wait_message)
        if result[1]!=marker:raise RestoreError('Restore failed or was interrupted. The target is incomplete; rerun from the beginning.')
        if marker==b'PX_COPY_OK' and console.copy_progress:console.copy_progress.finish()
        print(message,flush=True)
        if marker==b'PX_COPY_STARTED' and console.copy_progress:console.copy_progress.start()
    counts=console.expect(rb'^(?:PX_FILE_COUNTS:([0-9]+):([0-9]+)|(PX_RESTORE_FAILED:[0-9]+))\n',3600,progress=True,wait_message='Still verifying read-only target and counting files…')
    if counts[3] or int(counts[1])<=0 or counts[1]!=counts[2]:raise RestoreError('File-count or read-only verification failed.')
    result=console.expect(rb'^(PX_RESTORE_OK|PX_RESTORE_FAILED:[0-9]+)\n',300)
    if result[1]!=b'PX_RESTORE_OK':raise RestoreError('Final unmount or flush failed.')
    return {'sample_start':layout['sample_start'],'sample_end':end,'guest_target_sectors':guest_sectors,'source_regular_files':int(counts[1]),'target_regular_files':int(counts[2])}


APPLICATION_FILES=('ProphetX','ProphetXBackup','startup.sh')

def application_hashes(root):
    hashes={}
    for name in APPLICATION_FILES:
        path=root/name
        if not stat.S_ISREG(path.lstat().st_mode):
            raise RestoreError('Expected regular application file: '+name)
        hashes[name]=digest_file(path)
    return hashes

def partition_hashes(fd,layout,session):
    # Use the already pinned disk and only expose the sample partition.
    start=layout['sample_start']
    mountdir=Path(tempfile.mkdtemp(dir=session,prefix='verify-'))
    loop=None
    try:
        loop=subprocess.check_output(['losetup','--find','--show','--read-only',
            '--offset',str(start*512),'--sizelimit',str((layout['sample_end']+1-start)*512),
            f'/proc/self/fd/{fd}'],pass_fds=(fd,),text=True,stderr=subprocess.PIPE).strip()
        subprocess.run(['mount','-t','qnx6','-o','ro,nosuid,nodev,noexec',loop,str(mountdir)],check=True,capture_output=True,text=True)
        try:
            return application_hashes(mountdir)
        finally:
            subprocess.run(['umount',str(mountdir)],check=True)
    except subprocess.CalledProcessError as exc:
        reason=(exc.stderr or '').strip() or str(exc)
        raise RestoreError(f'QNX6 verification failed during {exc.cmd[0]}: {reason}') from exc
    except OSError as exc:
        raise RestoreError(f'Could not open or read QNX6 application files: {exc}') from exc
    finally:
        if loop:subprocess.run(['losetup','-d',loop],check=True)
        mountdir.rmdir()

def verify_application(backup_fd,target_fd,layout,details,session):
    source=partition_hashes(backup_fd,layout,session)
    return verify_target_application(source,target_fd,details,session)

def verify_target_application(source,target_fd,details,session):
    restored=partition_hashes(target_fd,details,session)
    for name in APPLICATION_FILES:
        if source[name]!=restored[name]:
            raise RestoreError('Restored file differs from backup: '+name)
    return source


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backup',type=Path)
    p.add_argument('--maintenance',type=Path,help='optional prebuilt maintenance image (advanced use)')
    group=p.add_mutually_exclusive_group()
    group.add_argument('--target',type=Path,help='Linux whole-disk device, e.g. /dev/sdb')
    group.add_argument('--test-image',type=Path,help='create a NEW disposable sparse raw file; never a device')
    p.add_argument('--test-bytes',type=int,help='exact size of new test image')
    p.add_argument('--session-dir',type=Path,help='NEW private log/overlay directory; default: private Linux temporary directory')
    p.add_argument('--qemu',default='qemu-system-x86_64')
    return p


def main(argv=None,*,owned_root=None):
    p=parser();a=p.parse_args(argv)
    if sys.platform!='linux':p.error('Run this launcher in Linux (including a Linux VM). See README for the manual UTM method.')
    if (not a.test_image or not a.maintenance) and os.geteuid()!=0:p.error('Whole-disk restore needs root access; run with sudo.')
    if not shutil.which(a.qemu):p.error('QEMU is missing; install qemu-system-x86.')
    if a.session_dir is not None and a.session_dir.exists():p.error('Session directory already exists. Choose a new one; old logs are retained.')
    process=None;copy_progress=None;target_monitor=None;nbd_server=None;fds=[];created_target=None;outcome={'status':'stopped'}
    try:
        print('Prophet X SSD restore. Keep the original SSD disconnected.',flush=True)
        if a.backup is None:a.backup=Path(ask('Backup image path: ').strip())
        backup=a.backup.expanduser().resolve(strict=True)
        if a.session_dir is None:a.session_dir=Path(tempfile.mkdtemp(prefix='px-restore-'))
        else:a.session_dir.mkdir(parents=True,mode=0o700)
        a.session_dir=a.session_dir.resolve()
        print('Private session files: '+str(a.session_dir),flush=True)
        layout=backup_layout(backup)
        backup_identity=file_identity(backup)
        if not a.target and not a.test_image:
            while True:
                devices=json.loads(subprocess.run(['lsblk','--json','--bytes','--nodeps','--output','PATH,TYPE'],check=True,capture_output=True,text=True).stdout)['blockdevices']
                candidates=[];rejected=[]
                for node in devices:
                    if node['type']!='disk':continue
                    try:candidates.append(inspect_target(node['path'],layout['bytes']))
                    except RestoreError as error:rejected.append((node['path'],str(error)))
                if rejected:
                    print('\nVisible disks unavailable for restore:',flush=True)
                    for path,reason in rejected:print(f'  {path}: {reason}',flush=True)
                if candidates:
                    print('\nSuitable unused replacement disks:',flush=True)
                    for i,d in enumerate(candidates,1):print(f'{i}. {d["path"]} — {d["model"]}, serial {d["serial"] or "unavailable (VirtualBox)"}, {d["bytes"]:,} bytes',flush=True)
                else:
                    print('\nNo suitable unused replacement disks found.',flush=True)
                print('After connecting a drive, wait for it to spin up, then press R and Enter.',flush=True)
                choice=ask('Choose target number, R to rescan, or 0 to cancel: ').strip()
                if choice.lower()=='r':continue
                if not choice.isdigit() or not 1<=int(choice)<=len(candidates):raise RestoreError('No target selected.')
                selected=candidates[int(choice)-1]
                a.target=Path(selected['path'])
                if inspect_target(a.target,layout['bytes'])!=selected:raise RestoreError('Selected disk changed during selection.')
                break
        if a.target or os.geteuid()==0:
            for tool in ('losetup','mount','umount'):
                if not shutil.which(tool):raise RestoreError('Application verification requires '+tool)
        if a.target:
            identity=inspect_target(a.target,layout['bytes'])
            print('Target:',json.dumps(identity,indent=2),flush=True)
            if identity.get('identity_note'):print(identity['identity_note'],flush=True)
            target_fd=os.open(identity['path'],os.O_RDWR|os.O_EXCL)
            fds.append(target_fd)
            if os.fstat(target_fd).st_rdev!=identity['rdev']:raise RestoreError('Target changed while being opened.')
        else:
            if not a.test_bytes or a.test_bytes<layout['bytes'] or a.test_bytes%512 or a.test_bytes>2_000_000_000_000:raise RestoreError('Test size must be at least the backup size, be divisible by 512 and be no larger than 2 TB.')
            if a.test_image.exists() or a.test_image.is_symlink():raise RestoreError('Test image already exists; use a fresh filename.')
            if shutil.disk_usage(a.test_image.parent).free<layout['bytes']:raise RestoreError('Test storage needs free space at least equal to the backup size.')
            target_fd=os.open(a.test_image,os.O_RDWR|os.O_CREAT|os.O_EXCL,0o600);created_target=a.test_image.resolve()
            os.ftruncate(target_fd,a.test_bytes)
            identity={'path':str(created_target),'bytes':a.test_bytes,'test_file':True}
            print('Disposable test image:',json.dumps(identity,indent=2),flush=True)
        if target_fd not in fds:fds.append(target_fd)
        if a.target:target_monitor=TargetMonitor(identity)
        # Pin the selected target before spending time extracting/building maintenance.
        built_sha256=None
        if a.maintenance:maintenance=a.maintenance.resolve(strict=True)
        else:
            print('Preparing the maintenance environment from the backup boot partition…',flush=True)
            maintenance,built_sha256=prepare(backup,a.session_dir,build_tools())
        if ',' in str(a.session_dir):raise RestoreError('Session path must not contain commas.')
        layout,identities=verify_inputs(backup,maintenance,built_sha256=built_sha256)
        if identities[str(backup)]!=backup_identity:raise RestoreError('Backup changed during target selection or preparation.')
        target_stat=os.fstat(target_fd)
        def check_devices():
            if target_monitor:target_monitor.check()
            if nbd_server and nbd_server.failure:raise RestoreError(nbd_server.failure)

        def revalidate(*,target_only=False):
            check_devices()
            while not target_only and nbd_server and nbd_server.reconnecting.is_set():
                check_devices()
                time.sleep(.25)
            for path,initial in (() if target_only else identities.items()):
                if nbd_server and nbd_server.reconnected and path==str(backup):
                    if nbd_server.current_size()!=layout['bytes']:raise RestoreError('Reconnected backup size changed.')
                    continue
                if file_identity(path)!=initial:raise RestoreError('Verified input changed before handoff: '+path)
            if a.target and inspect_target(a.target,layout['bytes'])!=identity:raise RestoreError('Target identity or usage changed. No further writes permitted.')
            now=os.stat(identity['path'])
            if (now.st_dev,now.st_ino,now.st_rdev)!=(target_stat.st_dev,target_stat.st_ino,target_stat.st_rdev):raise RestoreError('Target path changed before handoff.')
        revalidate()
        for path in (maintenance,backup):fds.append(os.open(path,os.O_RDONLY))
        for fd,path in zip(fds[1:],(maintenance,backup)):
            s=os.fstat(fd)
            if (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)!=identities[str(path)]:raise RestoreError('An input changed while opening it.')
        verified=a.target is not None or os.geteuid()==0
        if verified:
            print('Reading application hashes before erasing the target…',flush=True)
            source_hashes=partition_hashes(fds[2],layout,a.session_dir)
        nbd_path=a.session_dir/'backup.nbd.sock'
        nbd_server=BackupNBDServer(nbd_path,backup,fds[2],layout['bytes'],describe_backup_volume(backup,owned_root))
        nbd_server.start()
        cmd=[a.qemu,'-accel','tcg','-cpu','max','-smp','1','-m','512','-machine','pc','-display','none','-nic','none','-monitor','none','-chardev','stdio,id=pxserial,signal=off','-serial','chardev:pxserial','-boot','c']
        qmp_path=a.session_dir/'progress.sock'
        cmd+=['-qmp',f'unix:{qmp_path},server=on,wait=off']
        cmd+=['-drive',f'file=/proc/self/fd/{fds[1]},if=ide,index=0,format=raw,snapshot=on']
        cmd+=['-drive',f'file=nbd:unix:{nbd_path},if=ide,index=1,format=raw,snapshot=on']
        cmd+=['-drive',f'file=/proc/self/fd/{fds[0]},if=ide,index=2,format=raw,id=pxtarget,werror=report,rerror=report']
        env=dict(os.environ,TMPDIR=str(a.session_dir.resolve()))
        revalidate()
        process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,pass_fds=fds,env=env)
        deadline=time.monotonic()+10
        while not qmp_path.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.05)
        copy_progress=CopyProgress(qmp_path,nbd_server,check_devices)
        def confirm(stage):
            required=stage
            print('Target: '+identity['path']+' — '+identity.get('model','test image')+', serial '+(identity.get('serial') or 'unavailable'),flush=True)
            print('All target data will be erased.',flush=True)
            if ask('Type '+required+' to continue or anything else to abort: ').strip().upper()!=required:raise RestoreError('Confirmation declined; restore stopped.')
        with (a.session_dir/'qnx-console.log').open('wb') as log:
            console=Console(process,log);console.copy_progress=copy_progress;console.is_paused=nbd_server.reconnecting.is_set
            console.active_time=nbd_server.active_time
            def check_health():
                check_devices()
                if not nbd_server.reconnecting.is_set():
                    copy_progress.written()  # also drains QMP I/O errors during every guest phase
            console.check_health=check_health
            details=run_guest(console,layout,identity['bytes'],confirm,revalidate,Path(__file__).with_name('qnx_restore.sh').read_text())
        revalidate()
        copy_progress.written()  # drain any last target errors before stopping QEMU
        process.terminate()
        process.wait(timeout=10)
        os.fsync(target_fd)
        revalidate(target_only=True)
        if verified:
            print('Comparing restored application files with the backup (SHA-256)…',flush=True)
            details['application_sha256']=verify_target_application(source_hashes,target_fd,details,a.session_dir)
            revalidate(target_only=True)
        else:
            print('Non-root test image: application hash verification skipped.',flush=True)
        outcome={'status':'passed','target':identity,**details,'checks':['boot area copied','partition table','read-only remount','expected boot and application files','matching regular-file counts'],'scope':'No full byte comparison; physical boot, playback and import validation still required.'}
        if verified:
            outcome['checks'].append('SHA-256 matches for '+', '.join(APPLICATION_FILES))
            print('Application file hashes match the backup.',flush=True)
        print('Restore completed. Boot structure, read-only remount and file-count checks passed. Test boot, sample playback and import in the Prophet X.',flush=True)
        return 0
    except (RestoreError,OSError,ValueError,subprocess.SubprocessError,KeyboardInterrupt,EOFError) as e:
        print('\nRestore stopped: '+(str(e) or 'interrupted'),file=sys.stderr)
        outcome['error']=str(e) or 'interrupted';return 1
    finally:
        if copy_progress:
            copy_progress.finish();copy_progress.close()
        if process and process.poll() is None:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:process.kill();process.wait()
        if process:
            process.stdin.close();process.stdout.close()
        if nbd_server:nbd_server.close()
        if target_monitor:target_monitor.close()
        for fd in fds:os.close(fd)
        if a.session_dir is not None and a.session_dir.is_dir():(a.session_dir/'result.json').write_text(json.dumps(outcome,indent=2)+'\n')

if __name__=='__main__':sys.exit(main())
