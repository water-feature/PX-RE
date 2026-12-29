"""Recovery uses disposable files, simulated clocks and mocked Linux mount calls."""
import contextlib, errno, io, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_nbd as nbd
import restore


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.image = Path(tmp.name) / 'backup.img'
        self.image.write_bytes(b'a' * 4096)
        with self.image.open('rb') as f:
            self.server = nbd.BackupNBDServer(self.image.with_suffix('.sock'), self.image,
                                               f.fileno(), 4096, reconnect_interval=0)
        self.addCleanup(self.server.close)

    def test_no_mount_discovery_for_user_path(self):
        with patch.object(nbd.subprocess, 'run') as run:
            self.assertIsNone(nbd.describe_backup_volume(self.image))
            run.assert_not_called()

    def test_no_detach_for_replaced_mount_or_live_disk(self):
        self.server.volume_info = dict(mount_root=self.image.parent, rel_path=self.image.name, mount_id='11')
        for current, removed in [('22', True), ('11', False)]:
            with patch.object(nbd, '_mount_id', return_value=current), \
                 patch.object(nbd, '_removed', return_value=removed), \
                 patch.object(nbd.subprocess, 'run') as run:
                with self.assertRaises(OSError):
                    self.server._attempt_reopen()
                run.assert_not_called()

    def test_bad_sector_does_not_detach_attached_disk(self):
        self.server.volume_info = {'mount_id': '11'}
        with patch.object(nbd, '_removed', return_value=False), \
             patch.object(nbd, '_pread_all', side_effect=OSError(errno.EIO, 'bad sector')) as read, \
             patch.object(self.server, '_attempt_reopen') as reopen:
            with self.assertRaisesRegex(OSError, 'byte 512'):
                self.server.read_at(512, 512)
            self.assertEqual(read.call_count, 3)
            reopen.assert_not_called()

    def test_bad_sector_after_successful_reopens_is_bounded(self):
        original = os.pread
        def flaky(fd, length, pos):
            if pos == 512:
                raise OSError(errno.EIO, 'bad sector')
            return original(fd, length, pos)
        with patch.object(os, 'pread', flaky), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(OSError, 'byte 512'):
                self.server.read_at(512, 512)

    def test_paused_console_keeps_target_checks_and_remaining_budget(self):
        c = object.__new__(restore.Console)
        c.process = Mock()
        c.process.poll.return_value = None
        c.buffer = b''
        c.selector = Mock()
        c.selector.select.return_value = []
        c.check_health = Mock()
        c.copy_progress = Mock()
        c.is_paused = lambda: True
        c.active_time = Mock(side_effect=[0, 4, 4, 4, 5.1])
        with patch.object(restore.time, 'monotonic', side_effect=range(0, 100, 3)):
            with self.assertRaisesRegex(restore.RestoreError, 'Timed out'):
                c.expect(b'never', 5, progress=True)
        self.assertGreaterEqual(c.check_health.call_count, 3)
        c.copy_progress.update.assert_not_called()

    def test_inflight_query_keeps_partial_reply_and_checks_target(self):
        p = object.__new__(restore.CopyProgress)
        p.pending = b''
        p.server = self.server
        p.check_devices = Mock()
        p.socket = Mock()
        p.socket.recv.side_effect = [b'{"ret', b'urn": 12}\n']
        with patch.object(restore.select, 'select', side_effect=[([1], [], []), ([], [], []), ([1], [], [])]), \
             patch.object(self.server, 'active_time', side_effect=[0, 59, 59, 59]):
            self.assertEqual(p.response(), {'return': 12})
        self.assertEqual(p.check_devices.call_count, 3)

    def test_target_disconnect_interrupts_paused_query(self):
        p = object.__new__(restore.CopyProgress)
        p.server = self.server
        self.server.reconnecting.set()
        p.socket = Mock()
        p.check_devices = Mock(side_effect=restore.RestoreError('destination removed'))
        with self.assertRaisesRegex(restore.RestoreError, 'destination removed'):
            p.call('query-blockstats')
        p.socket.sendall.assert_not_called()

    def test_final_verification_only_reads_target(self):
        hashes = dict.fromkeys(restore.APPLICATION_FILES, 'digest')
        with patch.object(restore, 'partition_hashes', return_value=hashes) as read:
            self.assertEqual(restore.verify_target_application(hashes, 9, {}, 'session'), hashes)
            read.assert_called_once_with(9, {}, 'session')

    def test_all_builders_include_proxy(self):
        dev = Path(__file__).resolve().parents[1] / 'development'
        for file in ('mac-arm64/update_image.py', 'virtualbox-iso/build_host.py', 'virtualbox-iso/build_guest.py'):
            self.assertIn("'backup_nbd.py'", (dev / file).read_text())
