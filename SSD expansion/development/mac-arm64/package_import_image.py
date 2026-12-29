"""Publish a ready-to-import qcow2 disk, avoiding accidental XZ-byte imports."""
from pathlib import Path
import hashlib,json,shutil,subprocess,uuid
BASE=Path(__file__).resolve().parent

def publish_delivery(final,report):
    (BASE/'archive').mkdir(exist_ok=True)
    root=BASE.parents[1];delivery=root/'SSD-Tool-for-Mac';delivery.mkdir(exist_ok=True)
    target=delivery/'Prophet-X-SSD-Tool.qcow2'
    if target.exists():
        with target.open('rb') as stream:old=hashlib.file_digest(stream,'sha256').hexdigest()
        if old!=report['sha256']:
            archive=BASE/'archive'/('delivery-'+old[:12]+'-'+uuid.uuid4().hex[:8]);archive.mkdir(exist_ok=False)
            for path in list(delivery.iterdir()):
                if path.is_file():shutil.move(path,archive/path.name)
    if not target.exists():subprocess.run(['cp','-c',str(final),str(target)],check=True)
    with target.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==report['sha256']
    target.with_name(target.name+'.sha256').write_text(report['sha256']+'  '+target.name+'\n')
    (delivery/'START-HERE.txt').write_text('Import Prophet-X-SSD-Tool.qcow2 directly as an existing VirtIO hard disk in an ARM64 Linux VM with UEFI and 2 GiB RAM.\nDo not extract or rename it. It is already a bootable disk, with 1 GiB virtual capacity.\nThis folder contains the only Mac disk intended for import.\n')
    report['delivery_file']=str(target.relative_to(root));report['delivery_sha256']=report['sha256']
    # XZ is a build intermediate, never a current import/download file.
    compressed=BASE/'prophet-x-restore-arm64.raw.xz'
    if compressed.exists():
        archive=BASE/'archive'/('build-xz-'+report['source_artifact_sha256'][:12]+'-'+uuid.uuid4().hex[:8]);archive.mkdir(exist_ok=False)
        for path in (compressed,compressed.with_name(compressed.name+'.sha256')):
            if path.exists():shutil.move(path,archive/path.name)
        metadata_path=BASE/'artifact.json';metadata=json.loads(metadata_path.read_text())
        metadata.update(status='ARCHIVED BUILD INTERMEDIATE; DO NOT IMPORT',artifact=str((archive/compressed.name).relative_to(BASE)),preferred_delivery=report['delivery_file'])
        metadata_path.write_text(json.dumps(metadata,indent=2)+'\n')
    return report

def main():
    source=BASE/'prophet-x-restore-arm64.raw';metadata=json.loads((BASE/'artifact.json').read_text())
    with source.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    assert digest==metadata['raw_sha256'],'Generated raw disk differs from tested artifact'
    final=BASE/'prophet-x-restore-arm64.qcow2';candidate=final.with_name(final.name+'.building')
    if final.exists() or candidate.exists():raise RuntimeError('Preserve existing import artifact first')
    subprocess.run(['qemu-img','convert','-f','raw','-O','qcow2','-c',str(source),str(candidate)],check=True)
    info=json.loads(subprocess.check_output(['qemu-img','info','--output=json',str(candidate)],text=True))
    assert info['format']=='qcow2' and info['virtual-size']==1073741824
    subprocess.run(['qemu-img','check',str(candidate)],check=True)
    subprocess.run(['qemu-img','compare','-f','raw','-F','qcow2',str(source),str(candidate)],check=True)
    candidate.rename(final)
    with final.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
    final.with_name(final.name+'.sha256').write_text(digest+'  '+final.name+'\n')
    report={'status':'PACKAGED','artifact':final.name,'format':'qcow2','bytes':final.stat().st_size,'virtual_bytes':info['virtual-size'],'sha256':digest,'raw_sha256':metadata['raw_sha256'],'same_virtual_contents_as_tested_raw':'PASS','qcow2_consistency_check':'PASS','source_artifact_sha256':metadata['sha256'],'embedded_sources':metadata['embedded_sources'],'extraction_required':False,'owner_qnx_files_included':False,'physical_ssd_written':False}
    report=publish_delivery(final,report)
    (BASE/'import-artifact.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v for k,v in report.items() if k!='embedded_sources'},indent=2))
if __name__=='__main__':main()
