"""Regression for a completed silent command following an unechoed shell prompt."""
import importlib.util,types,unittest
from pathlib import Path
from unittest.mock import patch
PATH=Path(__file__).resolve().parents[1]/'development/virtualbox-iso/build_host.py'
spec=importlib.util.spec_from_file_location('px_iso_build_host',PATH)
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
class BuilderConsoleTests(unittest.TestCase):
    def test_status_marker_after_shell_prompt_is_recognised(self):
        console=builder.Console.__new__(builder.Console)
        console.buffer=b'PX# PX_HOST_case:0\n'
        sent=[];console.send=sent.append
        with patch.object(builder.uuid,'uuid4',return_value=types.SimpleNamespace(hex='case')):
            self.assertEqual(console.command('silent-command'),'PX# ')
        self.assertEqual(len(sent),1)

class LaptopBootTests(unittest.TestCase):
    def test_lts_media_and_console_fallback(self):
        import runpy
        config=runpy.run_path(str(PATH.with_name('assemble_x86_iso.py')))
        self.assertIn('vmlinuz-lts',builder.OUTPUTS)
        for menu in (config['GRUB'],config['SYSLINUX']):
            self.assertIn('/boot/vmlinuz-lts',menu)
            self.assertIn('/boot/initramfs-lts',menu)
            self.assertIn('console=ttyS0,115200 console=tty0',menu)
            self.assertNotRegex(menu,r'quiet|video=|vga=|gfxmode=')
        self.assertIn('set gfxpayload=keep',config['GRUB'])
        self.assertIn('nomodeset console=tty0',config['GRUB'])

    def test_media_scan_accepts_only_mounted_payloads(self):
        import subprocess,tempfile
        init=PATH.with_name('init-live.sh').read_text()
        scan=init[init.index('        for fs in '):init.index('    [ "$found" = yes ] && break')]
        for accepted,expected in [('iso9660','iso9660'),('vfat','iso9660 vfat'),('none','iso9660 vfat')]:
            with self.subTest(accepted=accepted),tempfile.TemporaryDirectory() as tmp:
                script="""
                found=no
                mount() {
                    echo "$2"
                    if [ "$2" = "$accepted" ]; then touch "$root/payload"; fi
                    return 0
                }
                umount() { :; }
                for disk in virtual; do
                """+scan.replace('/run/px/iso/px/rootfs.squashfs','"$root/payload"')+'\necho "$found"'
                result=subprocess.run(['sh','-ec',script],env={'root':tmp,'accepted':accepted,'PATH':'/usr/bin:/bin'},capture_output=True,text=True,check=True)
                self.assertEqual(result.stdout.split(),expected.split()+['no' if accepted=='none' else 'yes'])

class RamBootTests(unittest.TestCase):
    def boot(self, memory=2000000, copy_status=0, unmount_status=0, digest='correct'):
        import subprocess, tempfile
        init = PATH.with_name('init-live.sh').read_text()
        script = init[init.index("expected='@PX_SHA256@'"):init.index('mount -t overlay')]
        with tempfile.TemporaryDirectory() as tmp:
            script = script.replace('/run/px', tmp).replace('@PX_SHA256@', 'correct').replace('@PX_BYTES@', '1024')
            stubs = f"""
                disk=/dev/fake
                fail() {{ exit 9; }}
                stat() {{ echo 1024; }}
                awk() {{ echo {memory}; }}
                cat() {{ echo 42; }}
                cp() {{ return {copy_status}; }}
                sha256sum() {{ echo '{digest}  file'; }}
                mount() {{ echo "mount $4"; }}
                umount() {{ echo unmount; return {unmount_status}; }}
            """
            result = subprocess.run(['sh', '-c', stubs + script], capture_output=True, text=True)
            mode = Path(tmp, 'boot-mode')
            return result.returncode, result.stdout, mode.read_text().strip() if mode.exists() else None

    def test_removal_only_after_verified_copy_and_unmount(self):
        self.assertEqual(self.boot()[2], 'ram')
        self.assertEqual(self.boot(unmount_status=1)[2], 'media')
        for settings in ({'memory': 900000}, {'copy_status': 1}):
            rc, output, mode = self.boot(**settings)
            self.assertEqual((rc, mode), (0, 'media'))
            self.assertNotIn('unmount', output)

    def test_corruption_stops_before_mount_or_removal_message(self):
        for memory in (900000, 2000000):
            rc, output, mode = self.boot(memory=memory, digest='bad')
            self.assertEqual((rc, mode), (9, None))
            self.assertNotIn('mount ', output)

    def test_device_name_reuse_does_not_exclude_replacement(self):
        import tempfile
        from restore_preflight import is_boot_disk
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            disk = root / 'dev/block/8:0'
            disk.mkdir(parents=True)
            marker = root / 'boot-diskseq'
            marker.write_text('42\n')
            (disk / 'diskseq').write_text('42\n')
            self.assertTrue(is_boot_disk('8:0', root, marker))
            (disk / 'diskseq').write_text('43\n')
            self.assertFalse(is_boot_disk('8:0', root, marker))
