#!/usr/bin/env python3
"""Small offline console for the private Alpine appliance prototype."""
import ctypes,os,re,shutil,subprocess,sys
from pathlib import Path
sys.path.insert(0,'/opt/px-restore')

OPENING_TEXT='Prophet X SSD tool v1.1\nBack up your SSD or restore it to a replacement SSD up to 2 TB.'

BANNER='######################################################################################################################################\n#################################################################################################################-  ##################\n#################################################################################################################    ######-##########\n#####           ###            ###+            ###           ###  ########  +##   ........+##            #########-  .#--#############\n#####  #######+ -##  ########  .##  +########. -##  .######-  ##  ########  +##  +################  ###############+   ###############\n#####   .....   ###   ......   ###  +########. -##   .....   +##            +##           ########  #############-  ##.  #############\n#####  +###########  +######+  .##  -########  -##  -###########  ########  +##  #################  ##########+   ######-  ###########\n#####  ############  ########-  ###            ###  +###########  ########  +##           .#######  ########+   ###########- .########\n############################################################################################################--+################-######\n######################################################################################################################################'

def ask(prompt):
    answer=input(prompt)
    print(flush=True)
    return answer


def prepare_console():
    # Activate the actual framebuffer; changing stty columns alone cannot stop
    # wrapping on an 80-column VGA display.
    if not sys.stdout.isatty():return
    for module in ('simpledrm','virtio_gpu','vboxvideo','vmwgfx'):
        try:subprocess.run(['modprobe',module],capture_output=True,timeout=5)
        except (OSError,subprocess.SubprocessError):pass
    # Select the built-in 8x16 font on the real Linux VT. This changes its
    # actual cell grid (134 columns at 1072 pixels), not just the reported stty size.
    class FontOperation(ctypes.Structure):
        _fields_=[('op',ctypes.c_uint),('flags',ctypes.c_uint),('width',ctypes.c_uint),('height',ctypes.c_uint),('charcount',ctypes.c_uint),('data',ctypes.c_void_p)]
    name=ctypes.create_string_buffer(b'VGA8x16')
    operation=FontOperation(3,0,0,0,0,ctypes.cast(name,ctypes.c_void_p))
    try:
        with open('/dev/tty1','rb') as terminal:
            libc=ctypes.CDLL(None,use_errno=True)
            libc.ioctl(terminal.fileno(),0x4B72,ctypes.byref(operation)) # KDFONTOP / SET_DEFAULT
    except OSError:pass


def read_mount_tag(path):
    return path.read_bytes().split(b'\x00',1)[0].decode().strip()

def virtualbox_share_names(output):
    names=[]
    for line in output.splitlines():
        match=re.match(r'^\s*\d+\s*-\s*(.+?)(?:\s+\[idRoot=.*)?$',line)
        if match and match[1] not in names:names.append(match[1])
    return names


def virtualbox_shares(run=None):
    if not shutil.which('VBoxControl'):return []
    if run is None:run=subprocess.run
    try:
        for module in ('vboxguest','vboxsf'):
            run(['modprobe',module],capture_output=True,text=True,timeout=10)
        result=run(['VBoxControl','sharedfolder','list'],capture_output=True,text=True,timeout=10)
    except (OSError,subprocess.SubprocessError):return []
    return virtualbox_share_names(result.stdout) if result.returncode==0 else []


def shares():
    locations=[]
    tags=[]
    for p in Path('/sys/bus/virtio/drivers/9pnet_virtio').glob('virtio*/mount_tag'):
        tags.append(('9p',read_mount_tag(p)))
    for p in Path('/sys/bus/virtio/drivers/virtio_fs').glob('virtio*/tag'):
        tags.append(('virtiofs',read_mount_tag(p)))
    tags.extend(('vboxsf',name) for name in virtualbox_shares())
    for index,(kind,tag) in enumerate(tags):
        dest=Path('/mnt')/('backup-share-'+str(index));dest.mkdir(exist_ok=True)
        options='ro,trans=virtio,version=9p2000.L' if kind=='9p' else 'ro'
        r=subprocess.run(['mount','-t',kind,'-o',options,tag,str(dest)],capture_output=True,text=True)
        if r.returncode==0:locations.append(dest)
        else:print('Could not open shared folder '+tag+': '+r.stderr.strip())
    return locations

def discover_backups(locations,limit=4096):
    """Inspect headers of large regular files, at most one folder below each share."""
    from restore_preflight import backup_layout,file_identity,RestoreError
    found=[];seen=0
    queue=[(Path(root),Path(root),0) for root in locations]
    while queue:
        folder,root,depth=queue.pop(0)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    seen+=1
                    if seen>limit:return sorted(found,key=lambda x:x['label'].casefold()),True
                    if entry.name.startswith('.') or entry.name.endswith('.partial') or entry.is_symlink():continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth<1 and not entry.name.lower().endswith('.utm'):
                            queue.append((Path(entry.path),root,depth+1))
                        continue
                    if not entry.is_file(follow_symlinks=False):continue
                    path=Path(entry.path)
                    try:
                        identity=file_identity(path)
                        if identity[2]<=526336*512 or identity[2]%512:continue
                        layout=backup_layout(path)
                        if file_identity(path)!=identity:continue
                    except (OSError,RestoreError):continue
                    found.append({'path':path,'label':str(path.relative_to(root)),
                                  'bytes':layout['bytes'],'identity':identity})
        except OSError:continue
    return sorted(found,key=lambda x:x['label'].casefold()),False


def choose_backup(locations):
    from restore_preflight import file_identity
    print('Looking for backup images in your shared folder…',flush=True)
    found,limited=discover_backups(locations)
    if not found:
        print('No backup image found. If running in a VM, ensure shared drive is accessible. This tool searches in the root folder and one level deep.',flush=True)
        return None
    print('Choose the backup you have already verified:',flush=True)
    for number,item in enumerate(found,1):
        print(f'{number}. {item["label"]} — {item["bytes"]/1_000_000_000:.1f} GB',flush=True)
    print('0. Back',flush=True)
    try:choice=ask('Backup number: ').strip()
    except EOFError:return None
    if not choice.isdigit() or not 1<=int(choice)<=len(found):return None
    selected=found[int(choice)-1]
    try:
        if file_identity(selected['path'])!=selected['identity']:
            print('The backup changed during selection. Choose it again.',flush=True);return None
    except OSError:
        print('The backup is no longer accessible. Check the shared folder.',flush=True);return None
    return selected['path']


def main():
    prepare_console()
    banner=BANNER if shutil.get_terminal_size().columns>=max(map(len,BANNER.splitlines())) else 'PROPHET X'
    print('\n'+banner+'\n\n'+OPENING_TEXT+'\n',flush=True)
    subprocess.run(['modprobe','9pnet_virtio'],capture_output=True)
    subprocess.run(['modprobe','virtiofs'],capture_output=True)
    locations=shares()
    mode=Path('/run/px/boot-mode')
    if mode.exists():
        try:in_ram=mode.read_text().strip()=='ram'
        except OSError:in_ram=False
        print('Running entirely from RAM. You may now remove the boot USB stick.' if in_ram else
              'Boot media required. Leave the boot USB stick connected until shutdown.',flush=True)
    while True:
        print('\n1. Restore/expand from an existing verified backup\n2. Create a backup from an SSD\n3. Shut down\n4. Diagnostics shell',flush=True)
        try:choice=ask('Choose: ').strip()
        except EOFError:return
        if choice=='1':
            from backup_destinations import read_only_backup_roots
            from restore_preflight import RestoreError
            try:
                with read_only_backup_roots(locations) as roots:
                    backup=choose_backup(roots)
                    if backup is not None:
                        owned_root=roots.keep_for(backup)
                        import restore
                        restore.main(['--backup',str(backup)],owned_root=owned_root)
            except (RestoreError,OSError,ValueError,subprocess.SubprocessError) as error:print('Restore stopped: '+str(error),flush=True)
        elif choice=='2':
            import backup as backup_tool
            backup_tool.guided(locations)
        elif choice=='3':subprocess.run(['poweroff']);return
        elif choice=='4':subprocess.run(['/bin/sh'])

if __name__=='__main__':main()
