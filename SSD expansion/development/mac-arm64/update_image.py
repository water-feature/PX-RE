"""Update the clean ARM64 disk without changing architecture, kernel or boot setup."""
from pathlib import Path
import hashlib,json,lzma,struct,subprocess,sys
ROOT=Path(__file__).resolve().parents[2];BASE=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'development/alpine-prototype'))
from fix_image_offline import copy_sparse
DEBUGFS='/opt/homebrew/opt/e2fsprogs/sbin/debugfs';FSCK='/opt/homebrew/opt/e2fsprogs/sbin/e2fsck'
def main():
 # The previous guided base includes the stale-superblock QNX6 module.
 source=ROOT/'development/alpine-prototype/px-alpine-arm64-qnx6-active.raw.xz'
 expected=source.with_name(source.name+'.sha256').read_text().split()[0]
 if hashlib.sha256(source.read_bytes()).hexdigest()!=expected:raise RuntimeError('ARM64 base checksum mismatch')
 loader=BASE/'BOOTAA64-134.EFI'
 if not loader.exists():raise RuntimeError('Build the 134-column EFI loader with build_bootloader.py first')
 raw=BASE/'prophet-x-restore-arm64.raw';part=BASE/'updated-root.ext4'
 if raw.exists() or part.exists() or (BASE/'prophet-x-restore-arm64.qcow2').exists():raise RuntimeError('Preserve existing build outputs')
 with lzma.open(source,'rb') as src,raw.open('xb') as dst:copy_sparse(src,dst)
 with raw.open('rb') as f:
  f.seek(512);h=f.read(512);assert h[:8]==b'EFI PART'
  table=struct.unpack_from('<Q',h,72)[0];size=struct.unpack_from('<I',h,84)[0]
  f.seek(table*512);efi_entry=f.read(size);efi_start=struct.unpack_from('<Q',efi_entry,32)[0]
  f.seek(table*512+size);entry=f.read(size);start,end=struct.unpack_from('<QQ',entry,32)
  f.seek(start*512)
  with part.open('xb') as dst:copy_sparse(f,dst,(end-start+1)*512)
 stage=BASE/'staged-source';stage.mkdir(exist_ok=True)
 replacements=[('maintenance image build tool/bootloader.S','/opt/px-restore/maintenance image build tool/bootloader.S'),('backup.py','/opt/px-restore/backup.py'),('backup_destinations.py','/opt/px-restore/backup_destinations.py'),('backup_nbd.py','/opt/px-restore/backup_nbd.py'),('restore.py','/opt/px-restore/restore.py'),('restore_preflight.py','/opt/px-restore/restore_preflight.py'),('restore_prepare.py','/opt/px-restore/restore_prepare.py'),('qnx_restore.sh','/opt/px-restore/qnx_restore.sh'),('development/alpine-prototype/appliance.py','/usr/local/bin/px-appliance.py'),('maintenance image build tool/build_maintenance.py','/opt/px-restore/maintenance image build tool/build_maintenance.py'),('maintenance image build tool/bootloader.bin','/opt/px-restore/maintenance image build tool/bootloader.bin')]
 module='/lib/modules/6.18.71-0-virt/kernel/fs/qnx6/qnx6.ko'
 driver=stage/'qnx6.ko'
 subprocess.run([DEBUGFS,'-R',f'dump "{module}" "{driver}"',str(part)],check=True)
 module_hash=hashlib.sha256(driver.read_bytes()).hexdigest()
 if module_hash!='ae8bcb51508936994d704d8443572c3044391bd56cbb1589a9ffd915cc208d12':
  raise RuntimeError('Expected the tested ARM64 QNX6 active-superblock driver')
 commands=[];hashes={module:module_hash}
 for i,(name,target) in enumerate(replacements):
  src=ROOT/name;staged=stage/f'file-{i}';staged.write_bytes(src.read_bytes());verified=stage/f'verified-{i}'
  commands += [f'rm "{target}"',f'write "{staged}" "{target}"',f'sif "{target}" mode 0{0o100000|(src.stat().st_mode&0o777):o}',f'dump "{target}" "{verified}"']
  hashes[target]=hashlib.sha256(src.read_bytes()).hexdigest()
 script=BASE/'update.debugfs';script.write_text('\n'.join(commands)+'\n')
 subprocess.run([DEBUGFS,'-w','-f',str(script),str(part)],check=True)
 for i,(name,target) in enumerate(replacements):assert (stage/f'verified-{i}').read_bytes()==(ROOT/name).read_bytes(),target
 subprocess.run([FSCK,'-fn',str(part)],check=True)
 with part.open('rb') as src,raw.open('r+b') as dst:
  dst.seek(start*512)
  for block in iter(lambda:src.read(1024*1024),b''):dst.write(block)
 efi_image=str(raw)+'@@'+str(efi_start*512)
 subprocess.run(['mcopy','-o','-i',efi_image,str(loader),'::/EFI/BOOT/BOOTAA64.EFI'],check=True)
 embedded_loader=subprocess.check_output(['mtype','-i',efi_image,'::/EFI/BOOT/BOOTAA64.EFI'])
 assert embedded_loader==loader.read_bytes(),'EFI loader copy differs'
 artifact=raw.with_suffix('.raw.xz')
 raw_digest=hashlib.sha256()
 with raw.open('rb') as src,lzma.open(artifact,'xb',preset=3) as dst:
  for block in iter(lambda:src.read(1024*1024),b''):raw_digest.update(block);dst.write(block)
 digest=hashlib.sha256(artifact.read_bytes()).hexdigest();artifact.with_name(artifact.name+'.sha256').write_text(digest+'  '+artifact.name+'\n')
 report={'status':'BUILT','architecture':'aarch64 / ARM64, Apple Silicon','artifact':artifact.name,'bytes':artifact.stat().st_size,'raw_bytes':raw.stat().st_size,'raw_sha256':raw_digest.hexdigest(),'sha256':digest,'base_image':str(source.relative_to(ROOT)),'base_sha256':expected,'root_filesystem_check':'PASS','embedded_sources':hashes,'owner_qnx_files_included':False,'physical_ssd_written':False,'console_columns':134,'graphics_mode':'1072x800','efi_loader_sha256':hashlib.sha256(embedded_loader).hexdigest()}
 (BASE/'artifact.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2),flush=True)
 subprocess.run([sys.executable,str(BASE/'package_import_image.py')],check=True)
if __name__=='__main__':main()
