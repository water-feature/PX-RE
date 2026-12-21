"""Build the ARM64 EFI loader with a 1072-pixel (134-column) Linux mode.
Uses a disposable guest and private build share; no owner VM or SSD accessed.
"""
from pathlib import Path
import hashlib,json,subprocess,sys,time
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[1]
sys.path.insert(0,str(ROOT/'development/virtualbox-iso'))
from guest_agent import Agent

def main():
 work=BASE/'bootloader-134-build';work.mkdir();share=work/'share';share.mkdir()
 config='insmod part_gpt\ninsmod ext2\nset timeout=0\nsearch --no-floppy --label PXROOT --set=root\nlinux /boot/vmlinuz-virt root=LABEL=PXROOT rootfstype=ext4 rw console=tty0 console=ttyAMA0 video=1072x800 fbcon=font:VGA8x16 quiet\ninitrd /boot/initramfs-virt\nboot\n'
 (share/'grub.cfg').write_text(config)
 overlay=work/'system.qcow2';subprocess.run(['qemu-img','create','-f','qcow2','-F','qcow2','-b',str(BASE/'prophet-x-restore-arm64.qcow2'),str(overlay)],check=True)
 variables=work/'vars.fd';subprocess.run(['cp','-c','/opt/homebrew/share/qemu/edk2-arm-vars.fd',str(variables)],check=True)
 endpoint=work/'agent.sock'
 cmd=['qemu-system-aarch64','-machine','virt,highmem=on','-accel','hvf','-cpu','host','-smp','2','-m','2048','-display','none','-device','virtio-gpu-pci','-serial','stdio','-monitor','none','-nic','none','-drive','if=pflash,unit=0,format=raw,readonly=on,file=/opt/homebrew/share/qemu/edk2-aarch64-code.fd','-drive',f'if=pflash,unit=1,format=raw,file={variables}','-drive',f'file={overlay},if=none,id=system,format=qcow2','-device','virtio-blk-pci,drive=system','-fsdev',f'local,id=build,path={share},security_model=none','-device','virtio-9p-pci,fsdev=build,mount_tag=BootBuild','-device','virtio-serial-pci','-chardev',f'socket,id=qga,path={endpoint},server=on,wait=off','-device','virtserialport,chardev=qga,name=org.qemu.guest_agent.0','-object','rng-random,id=rng0,filename=/dev/urandom','-device','virtio-rng-pci,rng=rng0']
 with (work/'console.log').open('wb') as log:
  p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT)
  try:
   end=time.monotonic()+60
   while 'Starting QEMU Guest Agent' not in (work/'console.log').read_text(errors='replace'):
    if p.poll() is not None or time.monotonic()>end:raise RuntimeError('Bootloader builder did not boot')
    time.sleep(.1)
   a=Agent(endpoint);a.call('guest-sync',{'id':91234})
   output=a.python("""import sys,time,subprocess
from pathlib import Path
sys.path.insert(0,'/opt/px-restore')
from backup_destinations import destination_root,mount_info
share=Path('/mnt/backup-share-0');end=time.monotonic()+20
while not share.is_mount():
 if time.monotonic()>end:raise RuntimeError('Build share not mounted')
 time.sleep(.1)
with destination_root({'kind':'share','path':str(share),'info':mount_info(share)}) as (root,check):
 subprocess.run(['grub-mkstandalone','-O','arm64-efi','-o',str(root/'BOOTAA64.EFI'),'boot/grub/grub.cfg='+str(root/'grub.cfg')],check=True)
print('ARM64 EFI loader build: PASS')
""",120)
   (work/'build.log').write_text(output);print(output,flush=True)
   target=BASE/'BOOTAA64-134.EFI';assert not target.exists();subprocess.run(['cp',str(share/'BOOTAA64.EFI'),str(target)],check=True)
   r={'status':'BUILT','artifact':target.name,'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'architecture':'arm64-efi','linux_video':'1072x800','font':'VGA8x16','columns':134,'grub_config':config,'developer_guest_only':True}
   (BASE/'bootloader-134.json').write_text(json.dumps(r,indent=2)+'\n')
   a.call('guest-exec',{'path':'/sbin/poweroff','arg':[]});p.wait(timeout=30)
  finally:
   if p.poll() is None:p.terminate();p.wait(timeout=10)
if __name__=='__main__':main()
