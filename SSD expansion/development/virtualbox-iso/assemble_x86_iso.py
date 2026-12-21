"""Create BIOS/UEFI x86_64 optical media using the verified upstream boot records."""
from pathlib import Path
import hashlib,json,subprocess
BASE=Path(__file__).resolve().parent

def main():
    report=json.loads((BASE/'build-report.json').read_text())
    assert report['architecture']=='x86_64' and report['status']=='PASS'
    for name,info in report['files'].items():
        path=BASE/name
        assert path.stat().st_size==info['bytes'] and hashlib.sha256(path.read_bytes()).hexdigest()==info['sha256']
    grub=BASE/'restore-grub.cfg';grub.write_text('set timeout=1\ninsmod all_video\nset gfxmode=1280x1024,1280x800,auto\nset gfxpayload=1280x800\nmenuentry "Prophet X SSD Restore" {\n linux /boot/vmlinuz-virt console=tty0 console=ttyS0,115200 video=1072x800 fbcon=font:VGA8x16 quiet\n initrd /boot/initramfs-virt\n}\n')
    bios=BASE/'restore-syslinux.cfg';bios.write_text('SERIAL 0 115200\nTIMEOUT 10\nPROMPT 0\nDEFAULT pxrestore\n\nLABEL pxrestore\nMENU LABEL Prophet X SSD Restore\nKERNEL /boot/vmlinuz-virt\nINITRD /boot/initramfs-virt\nAPPEND vga=794 console=tty0 console=ttyS0,115200 video=1072x800 fbcon=font:VGA8x16 quiet\n')
    iso=BASE/'prophet-x-restore-x86_64.iso'
    if iso.exists():raise RuntimeError('ISO already exists; preserve previous evidence')
    candidate=BASE/'prophet-x-restore-x86_64.building.iso'
    if candidate.exists():raise RuntimeError('Unfinished candidate exists; preserve and inspect it')
    cmd=['xorriso','-indev',str(BASE/'alpine-virt-3.24.4-x86_64.iso'),'-outdev',str(candidate),'-volid','PX_RESTORE_X64','-rm_r','/apks','/boot/modloop-virt','--','-map',str(BASE/'rootfs.squashfs'),'/px/rootfs.squashfs','-map',str(BASE/'initramfs-live.gz'),'/boot/initramfs-virt','-map',str(BASE/'vmlinuz-virt'),'/boot/vmlinuz-virt','-map',str(grub),'/boot/grub/grub.cfg','-map',str(bios),'/boot/syslinux/syslinux.cfg','-boot_image','any','replay','-commit']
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
