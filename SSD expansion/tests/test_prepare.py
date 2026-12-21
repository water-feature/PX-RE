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
            answers=[str(backup)]
            session=root/'private-session'
            def make_session(**kwargs):session.mkdir(mode=0o700);return str(session)
            with patch('restore.sys.platform','linux'),patch('restore.os.geteuid',return_value=0),patch('restore.shutil.which',return_value='/tool'),patch('restore.backup_layout',return_value={'bytes':512}),patch('restore.subprocess.run',return_value=type('Result',(),{'stdout':'{"blockdevices": [{"path": "/dev/sdb", "type": "disk"}]}' if rejected else '{"blockdevices": []}'})()),patch('restore.time.monotonic',side_effect=[0,11]),patch('restore.inspect_target',side_effect=RestoreError('Target model or serial is missing; use a connection that exposes both.')),patch('restore.prepare') as prep,patch('restore.tempfile.mkdtemp',side_effect=make_session),patch('builtins.input',side_effect=answers) as prompt:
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
