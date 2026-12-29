#!/usr/bin/env python3
"""Read-only checks and pinned target identity for the guided Linux restore."""
import hashlib,json,os,stat,struct,subprocess
from pathlib import Path

BOOT_SHA256='d09c8e53353ac9aabe7bcc9e905c6e5feabaa3002a0f92f72a99ac85beca4662'
SAMPLE_START=526336

class RestoreError(Exception): pass

def digest_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(8*1024*1024),b''):h.update(b)
    return h.hexdigest()

def file_identity(path):
    s=os.stat(path)
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)

def backup_layout(path):
    if Path(path).name.endswith('.partial'):raise RestoreError('Incomplete .partial backup cannot be restored.')
    s=os.stat(path)
    if not stat.S_ISREG(s.st_mode) or s.st_size%512:raise RestoreError('Backup must be a whole-disk raw file with 512-byte sectors.')
    with open(path,'rb') as f:m=f.read(512)
    return layout_from_mbr(m,s.st_size)

def layout_from_mbr(m,size):
    if len(m)!=512 or m[510:]!=b'\x55\xaa':raise RestoreError('Backup has no valid MBR signature.')
    parts=[]
    for i in range(4):
        e=m[446+16*i:462+16*i]; start,length=struct.unpack_from('<II',e,8)
        parts.append((e[0],e[4],start,length))
    if parts[0]!=(128,177,2048,524288):raise RestoreError('Unsupported boot partition: expected active type 177 at LBA 2048, length 524288.')
    flag,kind,start,length=parts[1]
    if flag!=0 or kind!=179 or start!=SAMPLE_START or length<=0 or start+length>size//512:raise RestoreError('Unsupported sample partition layout.')
    if any(p!=(0,0,0,0) for p in parts[2:]):raise RestoreError('Unexpected extra MBR partitions.')
    return {'bytes':size,'sample_start':start,'sample_length':length,'sample_end':start+length-1}

def verify_inputs(backup,maintenance,*,built_sha256=None):
    identities={str(p):file_identity(p) for p in (backup,maintenance)}
    layout=backup_layout(backup)
    expected=BOOT_SHA256 if built_sha256 is None else built_sha256
    if digest_file(maintenance)!=expected:
        raise RestoreError('Maintenance image changed after building.' if built_sha256 is not None else 'Maintenance boot image differs from the tested reference.')
    for p,identity in identities.items():
        if file_identity(p)!=identity:raise RestoreError('An input changed during verification: '+p)
    return layout,identities

def walk(node):
    yield node
    for child in node.get('children',[]):yield from walk(child)

def usb_serial(major_minor,sys_root):
    """Read the same USB descriptor serial used by udev, without requiring udev."""
    root=sys_root.resolve()
    try:node=(root/'dev/block'/major_minor).resolve(strict=True)
    except OSError:return ''
    if not node.is_relative_to(root):return ''
    for parent in (node,*node.parents):
        if parent==root:break
        if (parent/'idVendor').is_file() and (parent/'idProduct').is_file():
            try:value=(parent/'serial').read_text().strip()
            except OSError:return ''
            return value if value and value.isprintable() else ''
    return ''

def device_serial(major_minor,sys_root):
    """Use kernel-cached USB/SCSI/ATA identity; no device writes or udev dependency."""
    serial=usb_serial(major_minor,sys_root)
    if serial:return serial
    root=sys_root.resolve()
    try:node=(root/'dev/block'/major_minor).resolve(strict=True)
    except OSError:return ''
    if not node.is_relative_to(root):return ''
    try:
        value=(node/'device/serial').read_text().strip()
        if value and value.isprintable():return value
    except OSError:pass
    try:
        data=(node/'device/vpd_pg80').read_bytes()
        if len(data)>=4 and data[1]==0x80:
            length=int.from_bytes(data[2:4],'big')
            if length and len(data)>=4+length:
                value=data[4:4+length].rstrip(b'\0 ').decode('ascii').strip()
                if value and value.isprintable():return value
    except (OSError,UnicodeError):pass
    return ''

def is_boot_disk(major_minor,sys_root=Path('/sys'),marker=Path('/run/px/boot-diskseq')):
    # A removed boot stick's device name may be reused by the next USB SSD.
    if not marker.exists():return False
    try:sequence=marker.read_text().strip()
    except FileNotFoundError:return False
    if not sequence:return False
    return sequence==(sys_root/'dev/block'/major_minor/'diskseq').read_text().strip()

def inspect_target(path,minimum,run=subprocess.run,sys_root=Path('/sys'),swaps_path=Path('/proc/swaps'),source=False):
    path=Path(path).resolve();s=path.stat()
    if not stat.S_ISBLK(s.st_mode):raise RestoreError('Select a Linux whole-disk block device, not a partition or file.')
    cmd=['lsblk','--json','--bytes','--output','NAME,PATH,TYPE,SIZE,MODEL,SERIAL,LOG-SEC,MOUNTPOINTS,RO,MAJ:MIN',str(path)]
    r=run(cmd,check=True,capture_output=True,text=True)
    roots=json.loads(r.stdout)['blockdevices']
    if len(roots)!=1:raise RestoreError('Ambiguous target device.')
    n=roots[0]
    if n['type']!='disk' or Path(n['path']).resolve()!=path:raise RestoreError('Target must be a whole disk.')
    if is_boot_disk(n['maj:min'],sys_root):raise RestoreError('This is the boot drive.')
    model=(n.get('model') or '').strip();serial=(n.get('serial') or '').strip()
    if not serial:serial=device_serial(n['maj:min'],sys_root)
    virtualbox_identity={}
    if model.upper()=='VBOX HARDDISK':
        # A Windows raw-disk VMDK exposes the virtual controller's identity,
        # not necessarily the physical SSD serial. Pin its kernel generation.
        try:diskseq=(sys_root/'dev/block'/n['maj:min']/'diskseq').read_text().strip()
        except OSError:diskseq=''
        if not diskseq.isdigit():raise RestoreError('Cannot pin the VirtualBox disk identity: kernel disk sequence is unavailable.')
        virtualbox_identity={'kernel_diskseq':diskseq,'identity_note':'VirtualBox does not expose the hardware serial. Verify that its raw-disk mapping points to the replacement SSD; the tool pins the VM disk identity.'}
    if not model or (not serial and not virtualbox_identity):raise RestoreError('Target model or serial is missing; use a connection that exposes both.')
    if int(n['log-sec'])!=512:raise RestoreError('Target must report 512-byte logical sectors.')
    size=int(n['size'])
    if size<minimum:raise RestoreError(f'Target is too small: {size:,} bytes; backup requires at least {minimum:,} bytes (short by {minimum-size:,} bytes).')
    if size<=0 or size>2_000_000_000_000:raise RestoreError('Target must have positive capacity and be no larger than 2 TB.')
    swaps=set()
    for line in swaps_path.read_text().splitlines()[1:]:
        if line.split():swaps.add(str(Path(line.split()[0]).resolve()))
    for item in walk(n):
        if (item.get('ro') and not source) or any(item.get('mountpoints') or []):raise RestoreError('Target or a child device is read-only or mounted.')
        if str(Path(item['path']).resolve()) in swaps:raise RestoreError('Target contains active swap.')
        holders=sys_root/'dev/block'/item['maj:min']/'holders'
        if holders.exists() and any(holders.iterdir()):raise RestoreError('Target or a partition is held by another block device.')
    return {'path':str(path),'model':model,'serial':serial,'bytes':size,'rdev':s.st_rdev,'major_minor':n['maj:min'],**virtualbox_identity}

def boundary(sample_start,target_bytes,guest_sectors):
    host_sectors=target_bytes//512
    if target_bytes%512 or guest_sectors<=sample_start or abs(host_sectors-guest_sectors)>=16065:
        raise RestoreError('Guest and host capacity differ unexpectedly; stop and inspect the disk mapping.')
    total=min(host_sectors,guest_sectors);length=((total-sample_start)//8)*8
    if length<=0:raise RestoreError('No space for the sample partition.')
    return sample_start+length-1

def guest_command(sample_start,target_bytes,guest_sectors=None):
    end=boundary(sample_start,target_bytes,guest_sectors or target_bytes//512)
    return f'sh /dev/shmem/qnx_restore.sh /dev/hd1 /dev/hd2 {sample_start} {end}'
