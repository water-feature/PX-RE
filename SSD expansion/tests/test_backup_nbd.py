import contextlib, errno, io, json, os, socket, struct, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_nbd


def _nbd_handshake(conn, use_go=True):
    magic, opt_magic, flags = struct.unpack('>8s8sH', backup_nbd._recv_exact(conn, 18))
    assert magic == b'NBDMAGIC' and opt_magic == b'IHAVEOPT'
    conn.sendall(struct.pack('>I', flags))
    if use_go:
        conn.sendall(struct.pack('>8sII', b'IHAVEOPT', backup_nbd.NBD_OPT_GO, 6) + b'\x00' * 6)
        size = None
        while True:
            rmagic, opt, rtype, rlen = struct.unpack('>QIII', backup_nbd._recv_exact(conn, 20))
            assert rmagic == backup_nbd.NBD_REPLY_MAGIC and opt == backup_nbd.NBD_OPT_GO
            payload = backup_nbd._recv_exact(conn, rlen) if rlen else b''
            if rtype == backup_nbd.NBD_REP_INFO:
                info_type, size, tflags = struct.unpack('>HQH', payload)
                assert info_type == backup_nbd.NBD_INFO_EXPORT
                assert tflags & backup_nbd.NBD_FLAG_READ_ONLY
            elif rtype == backup_nbd.NBD_REP_ACK:
                return size
    else:
        conn.sendall(struct.pack('>8sII', b'IHAVEOPT', backup_nbd.NBD_OPT_EXPORT_NAME, 0))
        size, tflags = struct.unpack('>QH', backup_nbd._recv_exact(conn, 10))
        assert tflags & backup_nbd.NBD_FLAG_READ_ONLY
        return size


def _nbd_read(conn, handle, offset, length):
    conn.sendall(struct.pack('>IHHQQI', backup_nbd.NBD_REQUEST_MAGIC, 0, backup_nbd.NBD_CMD_READ, handle, offset, length))
    rmagic, err, rhandle = struct.unpack('>IIQ', backup_nbd._recv_exact(conn, 16))
    assert rmagic == backup_nbd.NBD_SIMPLE_REPLY_MAGIC and rhandle == handle and err == 0
    return backup_nbd._recv_exact(conn, length)


class BackupNBDTests(unittest.TestCase):
    def test_reconnect_requests_flat_partition_list(self):
        volume = dict(size=4096, fstype='ext4', uuid='fs', partuuid='part')
        disk = dict(path='/dev/sdc', type='disk', size=8192)
        partition = dict(volume, path='/dev/sdc1', type='part', mountpoints=[None])
        output = json.dumps({'blockdevices': [disk, partition]})
        with patch('backup_nbd.subprocess.check_output', return_value=output) as lsblk:
            matches = backup_nbd._matching_devices(dict(volume, mount_root='/mnt/backup'))
        self.assertIn('--list', lsblk.call_args.args[0])
        self.assertEqual(matches, [('/dev/sdc1', False)])

    def test_read_only_nbd_serves_reads_and_refuses_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / 'backup.img'
            payload = bytes(range(256)) * 64
            img.write_bytes(payload)
            sock_path = Path(tmp) / 'backup.sock'
            fd = os.open(img, os.O_RDONLY)
            try:
                srv = backup_nbd.BackupNBDServer(sock_path, img, fd, len(payload), reconnect_interval=0.05)
                srv.start()
                try:
                    for use_go in (True, False):
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
                            c.connect(str(sock_path))
                            self.assertEqual(_nbd_handshake(c, use_go=use_go), len(payload))
                            self.assertEqual(_nbd_read(c, 1, 512, 1024), payload[512:1536])
                            # Write must be rejected with EROFS
                            c.sendall(struct.pack('>IHHQQI', backup_nbd.NBD_REQUEST_MAGIC, 0, backup_nbd.NBD_CMD_WRITE, 2, 0, 4) + b'xxxx')
                            rmagic, err, rhandle = struct.unpack('>IIQ', backup_nbd._recv_exact(c, 16))
                            self.assertEqual((rmagic, err, rhandle), (backup_nbd.NBD_SIMPLE_REPLY_MAGIC, errno.EROFS, 2))
                            c.sendall(struct.pack('>IHHQQI', backup_nbd.NBD_REQUEST_MAGIC, 0, backup_nbd.NBD_CMD_DISC, 3, 0, 0))
                finally:
                    srv.close()
            finally:
                os.close(fd)

    def test_reconnects_after_eio_and_rejects_mismatched_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            img = Path(tmp) / 'backup.img'
            wrong = Path(tmp) / 'wrong.img'
            payload = b'PX-BACKUP-HEADER' + bytes(range(256)) * 32
            img.write_bytes(payload)
            wrong.write_bytes(b'WRONG-BACKUP-HDR' + bytes(range(256)) * 32)
            sock_path = Path(tmp) / 'backup.sock'
            fd = os.open(img, os.O_RDONLY)
            try:
                srv = backup_nbd.BackupNBDServer(sock_path, img, fd, len(payload), reconnect_interval=0.02)
                srv.start()
                try:
                    attempts = {'count': 0}
                    real_pread = os.pread

                    def flaky_pread(f, n, pos):
                        if attempts['count'] == 0 and pos == 1024:
                            attempts['count'] += 1
                            raise OSError(errno.EIO, 'USB drive disconnected')
                        return real_pread(f, n, pos)

                    reopen_calls = {'n': 0}
                    def fake_reopen():
                        reopen_calls['n'] += 1
                        if reopen_calls['n'] == 1:
                            # First attempt: wrong file must be rejected by fingerprint check
                            return srv._try_open_verified(wrong)
                        return srv._try_open_verified(img)

                    with patch('backup_nbd.os.pread', side_effect=flaky_pread), \
                         patch.object(srv, '_attempt_reopen', side_effect=fake_reopen), \
                         contextlib.redirect_stdout(io.StringIO()) as out:
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
                            c.connect(str(sock_path))
                            _nbd_handshake(c, use_go=True)
                            data = _nbd_read(c, 42, 1024, 512)
                            self.assertEqual(data, payload[1024:1536])
                            c.sendall(struct.pack('>IHHQQI', backup_nbd.NBD_REQUEST_MAGIC, 0, backup_nbd.NBD_CMD_DISC, 43, 0, 0))
                    self.assertTrue(srv.reconnected)
                    self.assertFalse(srv.reconnecting.is_set())
                    self.assertEqual(reopen_calls['n'], 2)
                    self.assertIn('waiting for it to reconnect', out.getvalue())
                    self.assertIn('resuming restore', out.getvalue())
                finally:
                    srv.close()
            finally:
                os.close(fd)


if __name__ == '__main__':
    unittest.main()
