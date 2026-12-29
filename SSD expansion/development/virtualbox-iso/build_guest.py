"""Build the x86_64 live payload inside disposable Alpine Linux, never on an SSD."""
from pathlib import Path
import gzip,hashlib,http.client,json,os,shutil,subprocess,sys,tarfile,time,urllib.parse,urllib.request
os.environ['PATH']='/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'
BASE=Path('/work');ROOT=BASE/'root';URL=sys.argv[1]
def run(*args,**kw):
 print('+',*map(str,args),flush=True);return subprocess.run(list(map(str,args)),check=True,**kw)
def get(name,dest):
 dest.parent.mkdir(parents=True,exist_ok=True)
 urllib.request.urlretrieve(URL+urllib.parse.quote(name),dest)
def put(name,path):
 u=urllib.parse.urlsplit(URL+name);c=http.client.HTTPConnection(u.hostname,u.port,timeout=300)
 with path.open('rb') as f:c.request('PUT',u.path,body=f,headers={'Content-Length':str(path.stat().st_size)})
 r=c.getresponse();response=r.read().decode();c.close()
 if r.status!=201:raise RuntimeError('Upload failed '+name+': '+str(r.status)+' '+response)
 print('Uploaded',name,path.stat().st_size,response,flush=True)
def configure():
 for d in ['dev','proc','sys','run','tmp','mnt','root','opt/px-restore','usr/local/bin','etc/apk','etc/runlevels/default']:(ROOT/d).mkdir(parents=True,exist_ok=True)
 (ROOT/'tmp').chmod(0o1777);(ROOT/'root').chmod(0o700)
 shutil.copytree('/etc/apk/keys',ROOT/'etc/apk/keys',dirs_exist_ok=True)
 shutil.copyfile('/etc/resolv.conf',ROOT/'etc/resolv.conf')
 (ROOT/'etc/apk/repositories').write_text(URL+'apk/main\n'+URL+'apk/community\n')
 mounted=[]
 try:
  for d in ['dev','proc','sys']:
   run('mount','--rbind','/'+d,ROOT/d);mounted.append(ROOT/d);run('mount','--make-rslave',ROOT/d)
  run('apk','--root',ROOT,'--initdb','add','--no-cache','alpine-baselayout','busybox','busybox-binsh','openrc','busybox-mdev-openrc','python3','qemu-system-x86_64','qemu-guest-agent','util-linux','linux-firmware-none','linux-lts','virtualbox-guest-additions')
  version=next((ROOT/'lib/modules').iterdir()).name
  config=(ROOT/'boot'/('config-'+version)).read_text()
  for symbol in ['CONFIG_VBOXGUEST','CONFIG_VBOXSF_FS','CONFIG_USB_STORAGE']:
   if symbol+'=m' not in config and symbol+'=y' not in config:raise RuntimeError('Required kernel support missing: '+symbol)
  print('Kernel supports VirtualBox guest, shared folders and USB storage.',flush=True)
  run('chroot',ROOT,'apk','add','--no-cache','--virtual','.px-build','build-base','linux-lts-dev')
  source=ROOT/'tmp/qnx6-module';source.mkdir(exist_ok=True)
  api=URL+'qnx6-manifest/'+version.split('-')[0]
  request=urllib.request.Request(api,headers={'User-Agent':'px-restore-iso-builder'})
  entries=json.load(urllib.request.urlopen(request));provenance={}
  for entry in entries:
   if entry['type']!='file':continue
   data=urllib.request.urlopen(URL+'qnx6/'+version.split('-')[0]+'/'+entry['name']).read();(source/entry['name']).write_bytes(data)
   provenance[entry['name']]={'url':entry['download_url'],'sha256':hashlib.sha256(data).hexdigest()}
  fix=source/'active.patch'
  get('qnx6-active-superblock.patch',fix)
  run('chroot',ROOT,'patch','-d','/tmp/qnx6-module','-p3','-i','/tmp/qnx6-module/active.patch')
  provenance['active_superblock_patch']={'sha256':hashlib.sha256(fix.read_bytes()).hexdigest(),'patched_inode_sha256':hashlib.sha256((source/'inode.c').read_bytes()).hexdigest()}
  makefile=source/'Makefile';makefile.write_text(makefile.read_text().replace('obj-$(CONFIG_QNX6FS_FS)','obj-m'))
  run('chroot',ROOT,'make','-C','/lib/modules/'+version+'/build','M=/tmp/qnx6-module','-j2','modules')
  dest=ROOT/'lib/modules'/version/'kernel/fs/qnx6';dest.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/'qnx6.ko',dest/'qnx6.ko')
  # Preserve the exclusive-rename fix when moving to a different kernel ABI.
  vbox=ROOT/'tmp/vboxsf';vbox.mkdir()
  release=version.split('-')[0]
  for entry in json.load(urllib.request.urlopen(URL+'vboxsf-manifest/'+release)):
   if entry['type']=='file':get('vboxsf/'+release+'/'+entry['name'],vbox/entry['name'])
  get('vboxsf-noreplace.patch',vbox/'rename.patch')
  run('chroot',ROOT,'patch','-d','/tmp/vboxsf','-p3','-i','/tmp/vboxsf/rename.patch')
  mk=vbox/'Makefile';mk.write_text(mk.read_text().replace('obj-$(CONFIG_VBOXSF_FS)','obj-m'))
  run('chroot',ROOT,'make','-C','/lib/modules/'+version+'/build','M=/tmp/vboxsf','-j2','modules')
  module=ROOT/'lib/modules'/version/'kernel/fs/vboxsf/vboxsf.ko.gz'
  module.write_bytes(gzip.compress((vbox/'vboxsf.ko').read_bytes(),mtime=0))
  shutil.rmtree(vbox)
  run('chroot',ROOT,'depmod',version)
  (BASE/'qnx6-source-provenance.json').write_text(json.dumps(provenance,indent=2)+'\n')
  run('chroot',ROOT,'apk','del','.px-build')
  for name in ['backup.py','backup_destinations.py','backup_nbd.py','restore.py','restore_preflight.py','restore_prepare.py','qnx_restore.sh','maintenance image build tool/build_maintenance.py','maintenance image build tool/bootloader.S','maintenance image build tool/bootloader.bin']:
   get(name,ROOT/'opt/px-restore'/name)
  get('appliance.py',ROOT/'usr/local/bin/px-appliance.py')
  (ROOT/'etc/hostname').write_text('px-restore\n');(ROOT/'etc/fstab').write_text('# Live ISO uses a read-only filesystem and RAM workspace.\n')
  (ROOT/'etc/inittab').write_text('::sysinit:/sbin/openrc sysinit\n::wait:/sbin/openrc boot\n::wait:/sbin/openrc default\ntty1::respawn:/usr/local/bin/px-console-display\nttyS0::respawn:/usr/local/bin/px-console-serial\n::ctrlaltdel:/sbin/reboot\n::shutdown:/sbin/openrc shutdown\n')
  console='#!/bin/sh\nexport PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\nexport PYTHONDONTWRITEBYTECODE=1\nstty sane\npython3 /usr/local/bin/px-appliance.py\necho Restore menu exited. Type python3 /usr/local/bin/px-appliance.py to reopen it.\nexec /bin/sh\n'
  (ROOT/'usr/local/bin/px-console').write_text(console)
  detection='has_display() { [ -d /sys/class/graphics/fb0 ] || grep -qiE "VGA|frame buffer" /sys/class/vtconsole/vtcon*/name 2>/dev/null; }\n'
  (ROOT/'usr/local/bin/px-console-display').write_text('#!/bin/sh\n'+detection+'if has_display; then chvt 1 2>/dev/null || true; exec /usr/local/bin/px-console; fi\nexec sleep 2147483647\n')
  (ROOT/'usr/local/bin/px-console-serial').write_text('#!/bin/sh\n'+detection+'if ! has_display; then exec /usr/local/bin/px-console; fi\necho Restore menu is on the VM display.\nexec sleep 2147483647\n')
  for name in ['px-console','px-console-display','px-console-serial']:(ROOT/'usr/local/bin'/name).chmod(0o755)
  for service,level in [('devfs','sysinit'),('dmesg','sysinit'),('mdev','sysinit'),('hwdrivers','sysinit'),('modules','boot'),('hostname','boot'),('bootmisc','boot'),('sysctl','boot'),('localmount','boot'),('qemu-guest-agent','default'),('killprocs','shutdown'),('mount-ro','shutdown')]:run('chroot',ROOT,'rc-update','add',service,level)
  # Enable the optional host agent only if the hypervisor provides its port.
  agent=ROOT/'etc/init.d/qemu-guest-agent'
  agent.write_text(agent.read_text()+'\nstart() {\n [ -e "${GA_PATH:-/dev/virtio-ports/org.qemu.guest_agent.0}" ] || return 0\n default_start\n}\n')
  # Only early boot drivers belong in RAM. Keep the full LTS modules in SquashFS.
  run('chroot',ROOT,'mkinitfs','-F','base ata scsi cdrom usb nvme mmc virtio squashfs',version)
  ram=BASE/'initramfs-tree';ram.mkdir(exist_ok=True)
  with gzip.open(ROOT/'boot/initramfs-lts','rb') as src:
   archive=BASE/'stock-initramfs.cpio'
   with archive.open('wb') as dst:shutil.copyfileobj(src,dst)
  with archive.open('rb') as src:run('cpio','-idmu',cwd=ram,stdin=src)
  get('init-live.sh',ram/'init');(ram/'init').chmod(0o755)
  shutil.copyfile(ROOT/'boot/vmlinuz-lts',BASE/'vmlinuz-lts')
  build_only=BASE/'build-only';build_only.mkdir(exist_ok=True)
  for name in ['tmp/qnx6-module','boot']:
   path=ROOT/name
   if path.exists():shutil.move(str(path),str(build_only/path.name))
  (ROOT/'boot').mkdir(exist_ok=True)
  packages=run('chroot',ROOT,'apk','info',capture_output=True,text=True).stdout
  forbidden=['gcc','g++','binutils','build-base','linux-lts-dev']
  if set(forbidden)&set(packages.splitlines()):raise RuntimeError('Build dependencies remain in root')
  (BASE/'installed-packages.txt').write_text(packages)
  (ROOT/'etc/apk/repositories').write_text('https://dl-cdn.alpinelinux.org/alpine/v3.24/main\nhttps://dl-cdn.alpinelinux.org/alpine/v3.24/community\n')
 finally:
  for mount in reversed(mounted):run('umount','-R',mount)
 run('mksquashfs',ROOT,BASE/'rootfs.squashfs','-comp','zstd','-Xcompression-level','3','-b','1M','-processors','2','-noappend','-no-progress')
 payload=BASE/'rootfs.squashfs'
 init=ram/'init'
 init.write_text(init.read_text().replace('@PX_SHA256@',hashlib.sha256(payload.read_bytes()).hexdigest()).replace('@PX_BYTES@',str(payload.stat().st_size)))
 paths=['.']
 for folder,dirs,files in os.walk(ram):
  for name in sorted(dirs+files):paths.append(str((Path(folder)/name).relative_to(ram)))
 packed=BASE/'initramfs-live.gz'
 cpio=subprocess.Popen(['cpio','-o','-H','newc','--null'],cwd=ram,stdin=subprocess.PIPE,stdout=subprocess.PIPE)
 with packed.open('wb') as dst:
  compressor=subprocess.Popen(['gzip','-9'],stdin=cpio.stdout,stdout=dst)
  cpio.stdout.close();cpio.stdin.write(b'\0'.join(x.encode() for x in paths)+b'\0');cpio.stdin.close()
  if cpio.wait() or compressor.wait():raise RuntimeError('Initramfs packing failed')
 report={'status':'PASS','architecture':'x86_64','alpine':'3.24','kernel':version,'runtime_packages':packages.splitlines(),'build_dependencies_removed':True,'boot_model':'verified RAM or boot media SquashFS + temporary RAM overlay','files':{name:{'bytes':(BASE/name).stat().st_size,'sha256':hashlib.sha256((BASE/name).read_bytes()).hexdigest()} for name in ['rootfs.squashfs','initramfs-live.gz','vmlinuz-lts']},'virtualbox_guest_tools':True,'virtualbox_vboxsf_kernel_support':True,'qnx6_module':True,'contains_owner_qnx_files':False}
 (BASE/'build-report.json').write_text(json.dumps(report,indent=2)+'\n')
 for name in ['rootfs.squashfs','initramfs-live.gz','vmlinuz-lts','qnx6-source-provenance.json','build-report.json']:put(name,BASE/name)
 print('PX_ISO_PAYLOAD_PASS',flush=True)
def main():
 serial=Path('/sys/block/vda/serial').read_text().strip()
 if serial!='PXISOBUILDONLY':raise RuntimeError('Refusing an unrecognised work disk: '+serial)
 if Path('/sys/block/vda/size').read_text().strip()!=str(8*1024**3//512):raise RuntimeError('Wrong work disk size')
 with open('/dev/vda','rb') as device:header=device.read(4096)
 existing=header[1080:1082]==b'\x53\xef' and header[1144:1160].rstrip(b'\0')==b'PXISOBUILD'
 if not existing and any(header):raise RuntimeError('Work disk has unrelated data')
 if not existing:run('mkfs.ext4','-q','-F','-L','PXISOBUILD','/dev/vda')
 BASE.mkdir(exist_ok=True)
 if subprocess.run(['mountpoint','-q',str(BASE)]).returncode:run('mount','-t','ext4','/dev/vda',BASE)
 configure()
if __name__=='__main__':main()
