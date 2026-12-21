"""Private read-only boot extraction and deterministic maintenance preparation."""
import importlib.util, os, platform, shutil, subprocess, tempfile
from pathlib import Path
from restore_preflight import RestoreError, backup_layout, digest_file, file_identity

BOOT_FILE_SHA256='6a5124d8ee0eb6ad7561bf394e3c7469115dc6184e397d34ea7e3b72f8f6fccc'

def build_tools():
    prefix='' if platform.machine() in ('x86_64','i386','i686') else 'x86_64-linux-gnu-'
    names=(prefix+'as',prefix+'ld')
    prebuilt=Path(__file__).parent/'maintenance image build tool/bootloader.bin'
    if prebuilt.is_file():names=(None,None)
    if names[0] is not None and not all(shutil.which(x) for x in names):
        package='binutils' if not prefix else 'binutils-x86-64-linux-gnu'
        raise RestoreError('Maintenance preparation needs x86 build tools. On Ubuntu/Debian run: sudo apt install '+package)
    for name in ('losetup','mount','umount'):
        if not shutil.which(name):raise RestoreError('Missing '+name+'. On Ubuntu/Debian run: sudo apt install util-linux')
    if os.geteuid()!=0:raise RestoreError('Automatic boot preparation needs administrator access. Run: sudo python3 restore.py')
    return names

def prepare(backup,session,tools):
    backup_layout(backup)
    initial=file_identity(backup)
    boot=session/'original-boot.bin'
    # Map only the boot partition. The kernel and filesystem both enforce read-only access.
    with tempfile.TemporaryDirectory(prefix='boot-mount-',dir=session) as mountdir:
        loop=subprocess.check_output(['losetup','--find','--show','--read-only','--offset',str(2048*512),'--sizelimit',str(524288*512),str(backup)],text=True).strip()
        mounted=False
        try:
            r=subprocess.run(['mount','-t','qnx6','-o','ro',loop,mountdir],capture_output=True,text=True)
            if r.returncode:raise RestoreError('Cannot read the backup boot partition. Linux needs the QNX6 driver; try sudo modprobe qnx6. Details: '+r.stderr.strip())
            mounted=True
            source=Path(mountdir)/'.boot/x86_64-generic.bin'
            if source.stat().st_size!=9278800:raise RestoreError('Unsupported original boot-file size.')
            with source.open('rb') as src,boot.open('xb') as dst:shutil.copyfileobj(src,dst)
            if digest_file(boot)!=BOOT_FILE_SHA256:raise RestoreError('Unsupported original boot-file SHA-256; preparation stopped.')
        finally:
            try:
                if mounted:subprocess.run(['umount',mountdir],check=True)
            finally:
                subprocess.run(['losetup','-d',loop],check=True)
    if file_identity(backup)!=initial:raise RestoreError('Backup changed during boot extraction.')
    builder=Path(__file__).parent/'maintenance image build tool/build_maintenance.py'
    spec=importlib.util.spec_from_file_location('px_maintenance_builder',builder)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    with (session/'maintenance-build.log').open('w') as log:
        import contextlib
        with contextlib.redirect_stdout(log):module.build(boot,session/'maintenance',*tools)
    return session/'maintenance/px-maintenance-vm-boot.img'
