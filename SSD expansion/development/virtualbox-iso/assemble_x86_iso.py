"""Create BIOS/UEFI x86_64 optical media using the verified upstream boot records."""
from pathlib import Path
import hashlib,json,subprocess
BASE=Path(__file__).resolve().parent

GRUB="""set timeout=5
insmod all_video
set gfxpayload=keep
menuentry "Prophet X SSD Restore" {
 linux /boot/vmlinuz-lts usbcore.autosuspend=-1 console=ttyS0,115200 console=tty0
 initrd /boot/initramfs-lts
}
menuentry "Prophet X SSD Restore (safe graphics)" {
 linux /boot/vmlinuz-lts usbcore.autosuspend=-1 nomodeset console=tty0
 initrd /boot/initramfs-lts
}
"""
SYSLINUX="""DEFAULT pxrestore
PROMPT 0
TIMEOUT 10
LABEL pxrestore
KERNEL /boot/vmlinuz-lts
INITRD /boot/initramfs-lts
APPEND usbcore.autosuspend=-1 console=ttyS0,115200 console=tty0
"""

def main():
    report=json.loads((BASE/'build-report.json').read_text())
    assert report['architecture']=='x86_64' and report['status']=='PASS'
    for name,info in report['files'].items():
        path=BASE/name
        assert path.stat().st_size==info['bytes'] and hashlib.sha256(path.read_bytes()).hexdigest()==info['sha256']
    grub=BASE/'restore-grub.cfg';grub.write_text(GRUB)
    bios=BASE/'restore-syslinux.cfg';bios.write_text(SYSLINUX)
    iso=BASE/'prophet-x-restore-x86_64.iso'
    if iso.exists():raise RuntimeError('ISO already exists; preserve previous evidence')
    candidate=BASE/'prophet-x-restore-x86_64.building.iso'
    if candidate.exists():raise RuntimeError('Unfinished candidate exists; preserve and inspect it')
    # Retain the volume label searched by the embedded upstream EFI loader.
    cmd=['xorriso','-indev',str(BASE/'alpine-virt-3.24.4-x86_64.iso'),'-outdev',str(candidate),'-rm_r','/apks','/boot/modloop-virt','/boot/vmlinuz-virt','/boot/initramfs-virt','--','-map',str(BASE/'rootfs.squashfs'),'/px/rootfs.squashfs','-map',str(BASE/'initramfs-live.gz'),'/boot/initramfs-lts','-map',str(BASE/'vmlinuz-lts'),'/boot/vmlinuz-lts','-map',str(grub),'/boot/grub/grub.cfg','-map',str(bios),'/boot/syslinux/syslinux.cfg','-boot_image','any','replay','-commit']
    subprocess.run(cmd,check=True)
    candidate.replace(iso)
    digest=hashlib.sha256(iso.read_bytes()).hexdigest()
    (BASE/(iso.name+'.sha256')).write_text(digest+'  '+iso.name+'\n')
    boot=subprocess.run(['xorriso','-indev',str(iso),'-report_el_torito','plain','-report_system_area','plain'],capture_output=True,text=True,check=True)
    (BASE/'x86-iso-boot-records.txt').write_text(boot.stdout+boot.stderr)
    assert 'BIOS' in boot.stdout+boot.stderr and 'UEFI' in boot.stdout+boot.stderr
    result={'status':'CREATED','artifact':iso.name,'architecture':'x86_64 / Intel AMD 64-bit','bytes':iso.stat().st_size,'sha256':digest,'optical_boot':['BIOS','UEFI'],'kernel':report['kernel'],'virtualbox_shared_folder_support_included':True,'owner_qnx_files_included':False,'windows_virtualbox_runtime_test':'NOT VERIFIED','physical_ssd_test':'NOT VERIFIED'}
    (BASE/'x86-iso-artifact.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
