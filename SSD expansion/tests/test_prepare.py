import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from restore_prepare import build_tools,prepare
from restore_preflight import RestoreError

class PreparationTests(unittest.TestCase):
    def test_arm_requires_cross_tools(self):
        with patch('restore_prepare.platform.machine',return_value='aarch64'),patch('restore_prepare.shutil.which',return_value=None),patch('restore_prepare.Path.is_file',return_value=False):
            with self.assertRaisesRegex(RestoreError,'binutils-x86-64-linux-gnu'):build_tools()

    def test_mount_failure_detaches_read_only_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=type('Result',(),{'returncode':1,'stderr':'no driver'})()
            with patch('restore_prepare.backup_layout'),patch('restore_prepare.file_identity'),patch('restore_prepare.subprocess.check_output',return_value='/dev/loop7\n') as loop,patch('restore_prepare.subprocess.run',return_value=result) as run:
                with self.assertRaisesRegex(RestoreError,'QNX6 driver'):prepare(Path('/backup.raw'),Path(tmp),('as','ld'))
                args=loop.call_args.args[0]
                self.assertIn('--read-only',args)
                self.assertEqual(args[args.index('--offset')+1],str(2048*512))
                self.assertEqual(args[args.index('--sizelimit')+1],str(524288*512))
                self.assertEqual(run.call_args.args[0],['losetup','-d','/dev/loop7'])

    def test_bad_boot_unmounts_and_detaches(self):
        with tempfile.TemporaryDirectory() as tmp:
            def command(args,**kwargs):
                if args[0]=='mount':
                    boot=Path(args[-1])/'.boot';boot.mkdir();(boot/'x86_64-generic.bin').write_bytes(b'bad')
                return type('Result',(),{'returncode':0})()
            with patch('restore_prepare.backup_layout'),patch('restore_prepare.file_identity'),patch('restore_prepare.subprocess.check_output',return_value='/dev/loop8\n'),patch('restore_prepare.subprocess.run',side_effect=command) as run:
                with self.assertRaisesRegex(RestoreError,'boot-file size'):prepare(Path('/backup.raw'),Path(tmp),('as','ld'))
                self.assertEqual([c.args[0][0] for c in run.call_args_list],['mount','umount','losetup'])

class GuidedEntryTests(unittest.TestCase):
    def run_guided(self,sidecar,rejected=False):
        import restore
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();backup=root/'backup.raw';backup.write_bytes(b'fixture')
            maintenance=root/'maintenance.img';maintenance.write_bytes(b'boot')
            if sidecar:backup.with_suffix('.raw.sha256').write_text('ignored old checksum record\n')
            answers=[str(backup),'0']
            session=root/'private-session'
            def make_session(**kwargs):session.mkdir(mode=0o700);return str(session)
            with patch('restore.sys.platform','linux'),patch('restore.os.geteuid',return_value=0),patch('restore.shutil.which',return_value='/tool'),patch('restore.backup_layout',return_value={'bytes':512}),patch('restore.subprocess.run',return_value=type('Result',(),{'stdout':'{"blockdevices": [{"path": "/dev/sdb", "type": "disk"}]}' if rejected else '{"blockdevices": []}'})()),patch('restore.inspect_target',side_effect=RestoreError('Target model or serial is missing; use a connection that exposes both.')),patch('restore.prepare') as prep,patch('restore.tempfile.mkdtemp',side_effect=make_session),patch('builtins.input',side_effect=answers) as prompt:
                self.assertEqual(restore.main([]),1)
                prep.assert_not_called()
                self.assertEqual(prompt.call_count,len(answers))
                self.assertTrue((session/'result.json').exists())
    def test_no_flags_prompts_and_writable_default_session(self):self.run_guided(False)
    def test_no_flags_ignores_old_checksum_sidecar(self):self.run_guided(True)

    def test_visible_rejected_disk_reports_path_and_reason(self):
        import contextlib,io
        with contextlib.redirect_stdout(io.StringIO()) as output:self.run_guided(False,True)
        self.assertIn('/dev/sdb: Target model or serial is missing',output.getvalue())

    def test_target_rescan_refreshes_disk_list(self):
        import contextlib,io,restore
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();backup=root/'backup.raw';backup.write_bytes(b'fixture')
            session=root/'private-session'
            def make_session(**kwargs):session.mkdir(mode=0o700);return str(session)
            lsblk_out=[
                type('Result',(),{'stdout':'{"blockdevices": []}'})(),
                type('Result',(),{'stdout':'{"blockdevices": [{"path": "/dev/sdc", "type": "disk"}]}'})(),
            ]
            disk={'path':'/dev/sdc','model':'SAMSUNG','serial':'S1','bytes':500000000000,'rdev':1,'major_minor':'8:32'}
            with patch('restore.sys.platform','linux'),patch('restore.os.geteuid',return_value=0),patch('restore.shutil.which',return_value='/tool'),patch('restore.backup_layout',return_value={'bytes':512}),patch('restore.subprocess.run',side_effect=lsblk_out) as scan,patch('restore.inspect_target',return_value=disk),patch('restore.tempfile.mkdtemp',side_effect=make_session),patch('builtins.input',side_effect=['r','0']),contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(restore.main(['--backup',str(backup)]),1)
            self.assertEqual(scan.call_count,2)
            self.assertIn('SAMSUNG',out.getvalue())
            self.assertIn('press R and Enter',out.getvalue())

class MaintenanceContainerTests(unittest.TestCase):
    def setUp(self):
        import importlib.util
        script=Path(__file__).resolve().parents[1]/'maintenance image build tool/build_maintenance.py'
        spec=importlib.util.spec_from_file_location('builder',script)
        self.builder=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.builder)

    def container(self,extra=0):
        start=0xf30
        end=start+160008
        data=bytearray(end+16+extra)
        data[start+4:start+12]=bytes.fromhex('01000d0000013e00')
        for offset,value in [(20,0x1400f30),(0,0xff7eeb),(32,160008),(36,len(data)-start),(44,23246540)]:
            self.builder.put(data,start+offset,value)
        self.builder.put(data,end-4,-self.builder.checksum(data[start:end])&0xffffffff)
        return data

    def test_variable_stored_length(self):
        for extra in (0,44):
            self.builder.validate_container(self.container(extra))

    def test_corruption_and_truncation(self):
        data=self.container()
        data[-8]=1
        for bad in (data,data[:-4],data[:32]):
            with self.assertRaises(ValueError):self.builder.validate_container(bad)

    def test_valid_header_does_not_authorise_invalid_stream(self):
        with self.assertRaisesRegex(ValueError,'compressed block size'):
            self.builder.decode_image(self.container(44))

    def test_extraction_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'boot'
            p.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError,'differs from backup'):
                self.builder.build(p,p.parent/'out',None,None,source_sha256='0'*64)

    def test_misaligned_loader_links(self):
        import struct
        good=struct.pack('<HH',4,4)
        bad=struct.pack('<HH',6,4)+bytes(2)
        for links in (good+bad,bad+good):
            with self.assertRaisesRegex(ValueError,'loader links'):
                self.builder.maintenance_script(links)

    def test_overlapping_startup_script(self):
        import struct
        b=bytearray(2048)
        struct.pack_into('<8sIII',b,0,b'imagefs\x04',len(b),132,32)
        for pos,name,off in [(32,b'proc/boot/startup-script',200),(96,b'other',199)]:
            struct.pack_into('<H',b,pos,64)
            struct.pack_into('<I',b,pos+8,0x8000)
            struct.pack_into('<II',b,pos+24,off,8)
            b[pos+32:pos+32+len(name)]=name
        with self.assertRaisesRegex(ValueError,'overlaps'):
            self.builder.patch_ifs(b)
