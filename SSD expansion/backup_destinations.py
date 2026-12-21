"""Existing destination-volume roots; no formatting, repartitioning or path entry."""
import contextlib,json,os,stat,subprocess,tempfile
from pathlib import Path
from restore_preflight import RestoreError,walk,device_serial
from restore import TargetMonitor

FILESYSTEMS={'ntfs':'ntfs3','exfat':'exfat','ext4':'ext4','ext3':'ext3','ext2':'ext2','vfat':'vfat'}

def mount_info(path):
    result=subprocess.run(['findmnt','--json','--mountpoint',str(path),'--output','SOURCE,FSTYPE,OPTIONS'],capture_output=True,text=True,check=True)
    return json.loads(result.stdout)['filesystems'][0]

def disk_token(disk):
    node=Path(disk['path']);value=node.stat()
    sequence=(Path('/sys/dev/block')/disk['maj:min']/'diskseq').read_text().strip()
    if not stat.S_ISBLK(value.st_mode) or not sequence.isdigit():raise RestoreError('Cannot pin backup destination disk identity.')
    return value.st_dev,value.st_ino,value.st_rdev,sequence

def destinations(source,shares,writable=True):
    found=[];rejected=[]
    for share in shares:
        try:
            info=mount_info(share)
            if info['fstype'] not in ('9p','vboxsf','virtiofs'):continue
            found.append({'kind':'share','path':str(share),'info':info,'label':info['source']+' (shared disk/folder root)'})
        except (OSError,ValueError,subprocess.SubprocessError):continue
    command=['lsblk','--json','--bytes','--output','PATH,TYPE,SIZE,MODEL,SERIAL,FSTYPE,LABEL,MOUNTPOINTS,RO,MAJ:MIN']
    nodes=json.loads(subprocess.check_output(command,text=True))['blockdevices']
    swaps={line.split()[0] for line in Path('/proc/swaps').read_text().splitlines()[1:] if line.split()}
    for disk in nodes:
        if disk['type']!='disk' or Path(disk['path']).resolve()==Path(source['path']).resolve():continue
        disk['serial']=(disk.get('serial') or '').strip() or device_serial(disk['maj:min'],Path('/sys'))
        reason=''
        for node in walk(disk):
            if (node.get('ro') and writable) or any(node.get('mountpoints') or []):reason='Disk is read-only or in use by Linux.'
            holders=Path('/sys/dev/block')/node['maj:min']/'holders'
            if node['path'] in swaps or (holders.exists() and any(holders.iterdir())):reason='Disk contains swap or is held by another device.'
        if reason:
            rejected.append((disk['path'],reason));continue
        volumes=[n for n in walk(disk) if n.get('fstype') in FILESYSTEMS]
        if not volumes:rejected.append((disk['path'],'No supported existing filesystem; use NTFS, exFAT or a Linux filesystem. Nothing will be formatted.'))
        if volumes:
            try:token=disk_token(disk)
            except (OSError,RestoreError) as error:
                rejected.append((disk['path'],str(error)));continue
        for node in volumes:
            if node['fstype']=='vfat' and writable and source['bytes']>4294967295:
                rejected.append((node['path'],'FAT32 cannot hold this backup as one file. Use exFAT or NTFS.'));continue
            found.append({'kind':'volume','path':node['path'],'fstype':node['fstype'],'disk':disk,'token':token,'label':f'{disk.get("model") or disk["path"]} — {node.get("label") or node["path"]}, {node["fstype"]}, {int(node["size"])/1e9:.1f} GB'})
    return found,rejected

@contextlib.contextmanager
def destination_root(item):
    if item['kind']=='share':
        path=Path(item['path']);info=mount_info(path)
        if info['source']!=item['info']['source'] or info['fstype']!=item['info']['fstype']:raise RestoreError('Shared backup destination changed.')
        options='rw,trans=virtio,version=9p2000.L' if info['fstype']=='9p' else 'rw'
        readonly='ro,trans=virtio,version=9p2000.L' if info['fstype']=='9p' else 'ro'
        subprocess.run(['umount',str(path)],check=True)
        try:
            result=subprocess.run(['mount','-t',info['fstype'],'-o',options,info['source'],str(path)],capture_output=True,text=True)
            if result.returncode:raise RestoreError('Backup destination is not writable. Share the destination disk root with host Read-only disabled. '+result.stderr.strip())
            yield path,lambda:None
        finally:
            # Return the share to the restore tool's normal read-only policy.
            if path.is_mount():subprocess.run(['umount',str(path)],check=True)
            subprocess.run(['mount','-t',info['fstype'],'-o',readonly,info['source'],str(path)],check=True)
    else:
        with mounted_volume(item,True) as opened:yield opened

@contextlib.contextmanager
def mounted_volume(item,writable,allowed_mounts=()):
    disk=item['disk'];path=Path(disk['path'])
    if disk_token(disk)!=item['token']:raise RestoreError('Backup disk changed during selection.')
    s=path.stat();identity={'path':str(path),'rdev':s.st_rdev,'bytes':int(disk['size']),'major_minor':disk['maj:min']}
    monitor=TargetMonitor(identity,failure_message='Backup disk disconnected or changed. Partial backup is incomplete.')
    directory=Path(tempfile.mkdtemp(prefix='px-backup-output-' if writable else 'px-backup-input-'))
    mounted=False
    try:
        fresh=json.loads(subprocess.check_output(['lsblk','--json','--output','PATH,RO,MOUNTPOINTS,FSTYPE,MAJ:MIN',str(path)],text=True))['blockdevices'][0]
        for n in walk(fresh):
            if (n.get('ro') and writable) or any(point and point not in allowed_mounts for point in n.get('mountpoints') or []):raise RestoreError('Backup disk became mounted, read-only or otherwise in use.')
        chosen=next((n for n in walk(fresh) if n['path']==item['path']),None)
        if not chosen or chosen.get('fstype')!=item['fstype']:raise RestoreError('Backup filesystem changed during selection.')
        swaps={line.split()[0] for line in Path('/proc/swaps').read_text().splitlines()[1:] if line.split()}
        for n in walk(fresh):
            holders=Path('/sys/dev/block')/n['maj:min']/'holders'
            if n['path'] in swaps or (holders.exists() and any(holders.iterdir())):raise RestoreError('Backup disk is now used by swap or another device.')
        monitor.check()
        subprocess.run(['mount','-t',FILESYSTEMS[item['fstype']],'-o','rw' if writable else 'ro',item['path'],str(directory)],check=True)
        mounted=True;monitor.check()
        yield directory,monitor.check
        monitor.check()
    finally:
        try:
            if mounted:subprocess.run(['umount',str(directory)],check=True)
        finally:
            monitor.close()
            # Never use TemporaryDirectory/rmtree on a mountpoint. If unmount
            # failed, recursive cleanup could delete the destination's data.
            try:directory.rmdir()
            except OSError:print('Backup mountpoint retained. Shut down the VM before disconnecting that disk.',flush=True)

class BackupRoots(list):
    def __init__(self,shares):super().__init__(shares);self.mounted=[]
    def keep_for(self,image):
        image=Path(image).resolve(strict=True)
        if not any(image.is_relative_to(Path(root).resolve()) for root in self):raise RestoreError('Selected backup is outside the discovered storage roots.')
        for directory,stack in self.mounted:
            if not image.is_relative_to(directory.resolve()):
                stack.close()
                if directory in self:self.remove(directory)

@contextlib.contextmanager
def read_only_backup_roots(shares):
    """Expose backup files at existing volume roots during Restore, always read-only."""
    volumes,_=destinations({'path':'/not-a-source-device','bytes':0},[],writable=False)
    roots=BackupRoots(shares);owned=[]
    with contextlib.ExitStack() as stack:
        for item in volumes:
            try:
                volume=contextlib.ExitStack();stack.callback(volume.close)
                directory,_=volume.enter_context(mounted_volume(item,False,owned))
                roots.append(directory);roots.mounted.append((directory,volume));owned.append(str(directory))
            except (OSError,RestoreError,subprocess.SubprocessError) as error:print('Could not open backup disk '+item['label']+': '+str(error),flush=True)
        yield roots
