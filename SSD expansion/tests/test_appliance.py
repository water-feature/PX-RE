import importlib.util,tempfile,unittest
from pathlib import Path
SOURCE=Path(__file__).resolve().parents[1]/'development/alpine-prototype/appliance.py'
spec=importlib.util.spec_from_file_location('px_appliance',SOURCE)
appliance=importlib.util.module_from_spec(spec);spec.loader.exec_module(appliance)
class MountTagTests(unittest.TestCase):
    def test_sysfs_null_terminated_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'mount_tag';path.write_bytes(b'share\x00\n')
            self.assertEqual(appliance.read_mount_tag(path),'share')
    def test_newline_terminated_tag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'tag';path.write_bytes(b'backup-folder\n')
            self.assertEqual(appliance.read_mount_tag(path),'backup-folder')

class USBIdentityTests(unittest.TestCase):
    def test_usb_descriptor_serial_without_udev(self):
        from restore_preflight import usb_serial
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);usb=root/'devices/usb1/1-1';device=usb/'1-1:1.0/host0/block/sda';device.mkdir(parents=True)
            for name,value in [('idVendor','1234'),('idProduct','5678'),('serial','PX-TEST-123\n')]:
                (usb/name).write_text(value)
            link=root/'dev/block/8:0';link.parent.mkdir(parents=True);link.symlink_to(device)
            self.assertEqual(usb_serial('8:0',root),'PX-TEST-123')
            (usb/'serial').write_text('')
            self.assertEqual(usb_serial('8:0',root),'')
    def test_missing_sysfs_identity_still_rejected(self):
        from restore_preflight import usb_serial
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(usb_serial('8:0',Path(tmp)),'')

class BackupSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
    def backup(self,path):
        import struct
        path.parent.mkdir(parents=True,exist_ok=True)
        m=bytearray(512);m[510:]=b'\x55\xaa'
        for i,(flag,kind,start,length) in enumerate([(128,177,2048,524288),(0,179,526336,8192)]):
            m[446+i*16]=flag;m[450+i*16]=kind;struct.pack_into('<II',m,454+i*16,start,length)
        with path.open('wb') as f:f.write(m);f.truncate((526336+8192)*512)
        return path
    def test_finds_supported_backup_without_linux_path_or_extension(self):
        self.backup(self.root/'a.img');self.backup(self.root/'Mac folder'/'backup without extension')
        found,limited=appliance.discover_backups([self.root])
        self.assertEqual([x['label'] for x in found],['a.img','Mac folder/backup without extension'])
        self.assertFalse(limited)
    def test_ignores_symlinks_vm_packages_and_deep_folders(self):
        outside=self.backup(self.root/'outside'/'deep'/'original.raw')
        (self.root/'link.raw').symlink_to(outside)
        self.backup(self.root/'machine.utm'/'disk.raw')
        self.assertEqual(appliance.discover_backups([self.root])[0],[])
    def test_number_selection_and_cancel(self):
        from unittest.mock import patch
        import contextlib,io
        path=self.backup(self.root/'qnx-backup.img')
        with contextlib.redirect_stdout(io.StringIO()),patch('builtins.input',return_value='1'):
            self.assertEqual(appliance.choose_backup([self.root]),path)
        for answer in ['0','99','not a number']:
            with contextlib.redirect_stdout(io.StringIO()),patch('builtins.input',return_value=answer):
                self.assertIsNone(appliance.choose_backup([self.root]))
    def test_changed_backup_is_not_handed_off(self):
        from unittest.mock import patch
        import contextlib,io
        path=self.backup(self.root/'backup.img')
        def change(prompt):
            with path.open('ab') as f:f.write(b'changed')
            return '1'
        with contextlib.redirect_stdout(io.StringIO()),patch('builtins.input',side_effect=change):
            self.assertIsNone(appliance.choose_backup([self.root]))
    def test_scan_is_bounded_and_does_not_hash_files(self):
        self.backup(self.root/'a.img');self.backup(self.root/'b.img')
        from unittest.mock import patch
        import contextlib,io
        with patch('restore_preflight.digest_file',side_effect=AssertionError('must not hash')):
            found,limited=appliance.discover_backups([self.root],limit=1)
        self.assertTrue(limited);self.assertLessEqual(len(found),1)
        with contextlib.redirect_stdout(io.StringIO()) as out,patch.object(appliance,'discover_backups',return_value=(found,True)),patch('builtins.input',return_value='0'):
            appliance.choose_backup([self.root])
        self.assertNotIn('Search limit',out.getvalue())

    def test_incomplete_backup_is_never_offered_even_with_valid_header(self):
        path=self.backup(self.root/'incomplete.img.partial')
        self.assertEqual(appliance.discover_backups([self.root])[0],[])
        from restore_preflight import backup_layout,RestoreError
        with self.assertRaisesRegex(RestoreError,'Incomplete'):backup_layout(path)

class VirtualBoxShareTests(unittest.TestCase):
    def test_virtualbox_output_names_with_spaces_and_flags(self):
        output='VirtualBox Guest Additions\nShared Folder mappings (2):\n\n01 - Backup [idRoot=0 readonly auto-mount]\n02 - My Backup Folder [idRoot=1 writable mnt-pt=/media/sf_Backup]\n'
        self.assertEqual(appliance.virtualbox_share_names(output),['Backup','My Backup Folder'])
    def test_unavailable_virtualbox_host_is_ignored(self):
        from unittest.mock import patch,Mock
        with patch.object(appliance.shutil,'which',return_value='/usr/bin/VBoxControl'):
            run=Mock(return_value=type('Result',(),{'returncode':1,'stdout':''})())
            self.assertEqual(appliance.virtualbox_shares(run),[])
    def test_mounting_virtualbox_share_is_read_only(self):
        from unittest.mock import patch,Mock
        with tempfile.TemporaryDirectory() as tmp:
            # Redirect only the appliance mount destination; sysfs discovery is empty on this host.
            original=appliance.Path
            def paths(value):return original(tmp) if value=='/mnt' else original(value)
            run=Mock(return_value=type('Result',(),{'returncode':0})())
            with patch.object(appliance,'Path',side_effect=paths),patch.object(appliance,'virtualbox_shares',return_value=['My Backup Folder']),patch.object(appliance.subprocess,'run',run):
                found=appliance.shares()
            self.assertEqual(len(found),1)
            args=run.call_args.args[0]
            self.assertEqual(args[:6],['mount','-t','vboxsf','-o','ro','My Backup Folder'])

class CachedDiskIdentityTests(unittest.TestCase):
    def test_native_sata_cached_vpd_serial_without_udev(self):
        from restore_preflight import device_serial
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);disk=root/'devices/ata1/block/sda';(disk/'device').mkdir(parents=True)
            link=root/'dev/block/8:0';link.parent.mkdir(parents=True);link.symlink_to(disk)
            value=b'PX-NATIVE-SATA-1234';(disk/'device/vpd_pg80').write_bytes(b'\x00\x80'+len(value).to_bytes(2,'big')+value)
            self.assertEqual(device_serial('8:0',root),value.decode())
            (disk/'device/vpd_pg80').write_bytes(b'\x00\x80\x01\x00bad')
            self.assertEqual(device_serial('8:0',root),'')

class BannerTests(unittest.TestCase):
    def test_owner_banner_dimensions_and_no_subtitle(self):
        rows=appliance.BANNER.splitlines()
        self.assertEqual(len(rows),10);self.assertEqual(max(map(len,rows)),134)
        self.assertEqual(rows[0],'#'*134)
        self.assertIn('-  ',rows[1]);self.assertNotIn('SSD tool',appliance.BANNER)
