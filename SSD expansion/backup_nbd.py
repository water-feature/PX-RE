"""Read-only local NBD proxy that survives USB backup drive disconnects/remounts."""
import errno, hashlib, json, os, socket, struct, subprocess, threading, time
from pathlib import Path

NBD_MAGIC = b'NBDMAGIC'
NBD_OPT_MAGIC = b'IHAVEOPT'
NBD_REPLY_MAGIC = 0x3E889045565A9
NBD_REQUEST_MAGIC = 0x25609513
NBD_SIMPLE_REPLY_MAGIC = 0x67446698

NBD_FLAG_FIXED_NEWSTYLE = 1 << 0
NBD_FLAG_NO_ZEROES = 1 << 1
NBD_FLAG_HAS_FLAGS = 1 << 0
NBD_FLAG_READ_ONLY = 1 << 1

NBD_OPT_EXPORT_NAME = 1
NBD_OPT_ABORT = 2
NBD_OPT_INFO = 6
NBD_OPT_GO = 7

NBD_REP_ACK = 1
NBD_REP_INFO = 3
NBD_REP_ERR_UNSUP = (1 << 31) | 1

NBD_INFO_EXPORT = 0

NBD_CMD_READ = 0
NBD_CMD_WRITE = 1
NBD_CMD_DISC = 2
NBD_CMD_FLUSH = 3

HEAD_SAMPLE_BYTES = 1024 * 1024
MOUNT_FSTYPES = {'ntfs': 'ntfs3', 'ntfs3': 'ntfs3', 'exfat': 'exfat', 'ext4': 'ext4', 'ext3': 'ext3', 'ext2': 'ext2', 'vfat': 'vfat'}


def _pread_all(fd, offset, length):
    chunks = []
    pos = offset
    remaining = length
    while remaining > 0:
        data = os.pread(fd, remaining, pos)
        if not data:
            raise OSError(errno.EIO, 'Unexpected EOF reading backup image')
        chunks.append(data)
        pos += len(data)
        remaining -= len(data)
    return b''.join(chunks)


def _head_digest(fd, total_size):
    sample = min(total_size, HEAD_SAMPLE_BYTES)
    return hashlib.sha256(_pread_all(fd, 0, sample)).hexdigest()


def _recv_exact(conn, length):
    chunks = []
    remaining = length
    while remaining > 0:
        data = conn.recv(remaining)
        if not data:
            raise EOFError('NBD client closed connection')
        chunks.append(data)
        remaining -= len(data)
    return b''.join(chunks)


def _disk_token(major_minor):
    node = (Path('/sys/dev/block') / major_minor).resolve(strict=True)
    disk = node.parent if (node / 'partition').exists() else node
    return disk, (disk / 'diskseq').read_text().strip()


def _removed(volume):
    try:
        return _disk_token(volume['major_minor']) != volume['disk_token']
    except FileNotFoundError:
        return True


def _mount_id(root):
    result = subprocess.run(['findmnt', '-rn', '--mountpoint', str(root), '-o', 'ID'],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else None


def describe_backup_volume(backup_path, owned_root=None):
    """Capture mount/partition metadata so a disconnected USB backup drive can be remounted."""
    if owned_root is None:
        return None
    try:
        backup = Path(backup_path).resolve(strict=True)
        findmnt = subprocess.run(
            ['findmnt', '--json', '--target', str(backup), '--output', 'SOURCE,TARGET,FSTYPE,ID,MAJ:MIN'],
            capture_output=True, text=True, check=True,
        )
        fs = json.loads(findmnt.stdout)['filesystems'][0]
        source = fs.get('source') or ''
        target = fs.get('target') or ''
        if not source.startswith('/dev/') or not target:
            return None
        mount_root = Path(target).resolve()
        if mount_root != Path(owned_root).resolve(strict=True) or mount_root == Path('/'):
            return None
        rel_path = backup.relative_to(mount_root)
        lsblk = subprocess.run(
            ['lsblk', '--json', '--bytes', '--output', 'PATH,SIZE,FSTYPE,UUID,PARTUUID', source],
            capture_output=True, text=True, check=True,
        )
        node = json.loads(lsblk.stdout)['blockdevices'][0]
        kernel_fs = MOUNT_FSTYPES.get((node.get('fstype') or fs.get('fstype') or '').lower())
        if not kernel_fs:
            return None
        return {
            'mount_root': mount_root,
            'mount_id': str(fs['id']),
            'major_minor': fs['maj:min'],
            'disk_token': _disk_token(fs['maj:min']),
            'rel_path': rel_path,
            'fstype': (node.get('fstype') or '').lower(),
            'mount_type': kernel_fs,
            'size': int(node['size']),
            'uuid': (node.get('uuid') or '').strip(),
            'partuuid': (node.get('partuuid') or '').strip(),
        }
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        return None


def _matching_devices(volume_info):
    try:
        out = subprocess.check_output(
            ['lsblk', '--list', '--json', '--bytes', '--output', 'PATH,TYPE,SIZE,FSTYPE,UUID,PARTUUID,MOUNTPOINTS'],
            text=True,
        )
        nodes = json.loads(out)['blockdevices']
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return []
    matches = []
    want_mount = str(volume_info['mount_root'])
    for node in nodes:
        if node.get('size') is None or int(node['size']) != volume_info['size']:
            continue
        fs = (node.get('fstype') or '').lower()
        if volume_info['fstype'] and fs != volume_info['fstype']:
            continue
        if volume_info['uuid'] and (node.get('uuid') or '').strip() != volume_info['uuid']:
            continue
        if volume_info['partuuid'] and (node.get('partuuid') or '').strip() != volume_info['partuuid']:
            continue
        mounts = [m for m in (node.get('mountpoints') or []) if m]
        if any(m != want_mount for m in mounts):
            continue
        matches.append((node['path'], want_mount in mounts))
    return matches


class BackupNBDServer:
    """Serve a read-only backup image over a Unix socket, reconnecting if the USB drive drops."""

    def __init__(self, socket_path, backup_path, initial_fd, backup_size, volume_info=None, reconnect_interval=2.0):
        self.socket_path = Path(socket_path)
        self.backup_path = Path(backup_path)
        self.backup_size = backup_size
        self.volume_info = volume_info
        self.reconnect_interval = reconnect_interval
        self._lock = threading.Lock()
        self._fd = os.dup(initial_fd)
        self._head_sha256 = _head_digest(self._fd, backup_size)
        self.reconnecting = threading.Event()
        self.reconnected = False
        self.failure = None
        self._paused_at = None
        self._paused_seconds = 0.0
        self._stop = threading.Event()
        self._sock = None
        self._thread = None

    def active_time(self):
        with self._lock:
            now = self._paused_at if self._paused_at is not None else time.monotonic()
            return now - self._paused_seconds

    def current_fd(self):
        with self._lock:
            return self._fd

    def current_size(self):
        with self._lock:
            if self._fd is None:
                raise OSError(errno.ENODEV, 'Backup unavailable during revalidation')
            return os.fstat(self._fd).st_size

    def start(self):
        if self.socket_path.exists():
            self.socket_path.unlink()
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(self.socket_path))
        self._sock.listen(4)
        self._sock.settimeout(0.5)
        self._thread = threading.Thread(target=self._serve, name='px-backup-nbd', daemon=True)
        self._thread.start()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._lock:
            if self._fd is not None:
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                self._fd = None
        try:
            if self.socket_path.exists():
                self.socket_path.unlink()
        except OSError:
            pass

    def _try_open_verified(self, path):
        fd = os.open(path, os.O_RDONLY)
        try:
            if os.fstat(fd).st_size != self.backup_size:
                raise OSError(errno.EINVAL, 'Backup size mismatch after reconnect')
            if _head_digest(fd, self.backup_size) != self._head_sha256:
                raise OSError(errno.EINVAL, 'Backup fingerprint mismatch after reconnect')
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _attempt_reopen(self):
        if self.volume_info is None:
            return self._try_open_verified(self.backup_path)
        mount_root = self.volume_info['mount_root']
        rel_path = self.volume_info['rel_path']
        # Never detach a live disk or a mount subsequently placed here by someone else.
        current = _mount_id(mount_root)
        if current:
            if current != self.volume_info['mount_id'] or not _removed(self.volume_info):
                raise OSError(errno.EBUSY, 'Backup mount changed or still present')
            subprocess.run(['umount', '-l', str(mount_root)], capture_output=True, check=True)
        if _mount_id(mount_root):
            raise OSError(errno.EBUSY, 'Backup mountpoint in use')
        for dev, already_mounted in _matching_devices(self.volume_info):
            if already_mounted:
                continue
            res = subprocess.run(
                ['mount', '-t', self.volume_info['mount_type'], '-o', 'ro', dev, str(mount_root)],
                capture_output=True, text=True,
            )
            if res.returncode != 0:
                continue
            mounted_id = _mount_id(mount_root)
            try:
                if not mounted_id:
                    raise OSError(errno.EIO, 'Cannot verify backup mount')
                fd = self._try_open_verified(mount_root / rel_path)
                fresh = describe_backup_volume(mount_root / rel_path, mount_root)
                if not fresh or fresh['mount_id'] != mounted_id:
                    os.close(fd)
                    raise OSError(errno.EIO, 'Backup mount changed while reopening')
                self.volume_info = fresh
                return fd
            except OSError as error:
                if mounted_id and _mount_id(mount_root) == mounted_id:
                    subprocess.run(['umount', str(mount_root)], capture_output=True, check=True)
                if error.errno not in (errno.ENOENT, errno.EINVAL):
                    raise
        raise OSError(errno.ENODEV, 'Backup drive not yet reconnected')

    def _reconnect(self, failed_fd):
        with self._lock:
            if self._fd is not None and self._fd != failed_fd:
                return self._fd
            if self._fd is not None:
                try:
                    os.close(self._fd)
                except OSError:
                    pass
                self._fd = None
        if not self.reconnecting.is_set():
            with self._lock:
                self._paused_at = time.monotonic()
                self.reconnecting.set()
            print('\nBackup drive disconnected or I/O error — waiting for it to reconnect… (Ctrl+C to abort)', flush=True)
        errors = 0
        while not self._stop.is_set():
            try:
                new_fd = self._attempt_reopen()
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ENODEV, errno.EINVAL):
                    errors += 1
                    if errors >= 3:
                        raise
                self._stop.wait(self.reconnect_interval)
                continue
            with self._lock:
                self._fd = new_fd
                self.reconnected = True
                self._paused_seconds += time.monotonic() - self._paused_at
                self._paused_at = None
                self.reconnecting.clear()
            print('\nBackup drive reconnected — resuming restore…', flush=True)
            return new_fd
        raise OSError(errno.ECANCELED, 'Backup NBD proxy stopped while waiting for reconnect')

    def read_at(self, offset, length):
        if offset < 0 or length < 0 or offset + length > self.backup_size:
            raise OSError(errno.EINVAL, 'Read outside backup bounds')
        failures = 0
        while not self._stop.is_set():
            fd = self.current_fd()
            if fd is None:
                fd = self._reconnect(None)
            try:
                return _pread_all(fd, offset, length)
            except OSError as error:
                failures += 1
                if self._stop.is_set() or failures >= 3:
                    raise OSError(errno.EIO, f'Backup read failed at byte {offset}: {error}') from error
                if self.volume_info and not _removed(self.volume_info):
                    self._stop.wait(self.reconnect_interval)
                    continue
                self._reconnect(fd)
        raise OSError(errno.ECANCELED, 'Backup NBD proxy stopped')

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._handle_client(conn)
            except (EOFError, OSError):
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def _handle_client(self, conn):
        conn.settimeout(None)
        conn.sendall(struct.pack('>8s8sH', NBD_MAGIC, NBD_OPT_MAGIC, NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES))
        client_flags = struct.unpack('>I', _recv_exact(conn, 4))[0]
        no_zeroes = bool(client_flags & NBD_FLAG_NO_ZEROES)
        transmission_flags = NBD_FLAG_HAS_FLAGS | NBD_FLAG_READ_ONLY

        while not self._stop.is_set():
            magic, option, opt_len = struct.unpack('>8sII', _recv_exact(conn, 16))
            if magic != NBD_OPT_MAGIC:
                return
            if opt_len:
                _recv_exact(conn, opt_len)
            if option == NBD_OPT_EXPORT_NAME:
                reply = struct.pack('>QH', self.backup_size, transmission_flags)
                if not no_zeroes:
                    reply += b'\x00' * 124
                conn.sendall(reply)
                break
            if option in (NBD_OPT_GO, NBD_OPT_INFO):
                info = struct.pack('>HQH', NBD_INFO_EXPORT, self.backup_size, transmission_flags)
                conn.sendall(struct.pack('>QIII', NBD_REPLY_MAGIC, option, NBD_REP_INFO, len(info)) + info)
                conn.sendall(struct.pack('>QIII', NBD_REPLY_MAGIC, option, NBD_REP_ACK, 0))
                if option == NBD_OPT_GO:
                    break
            elif option == NBD_OPT_ABORT:
                conn.sendall(struct.pack('>QIII', NBD_REPLY_MAGIC, option, NBD_REP_ACK, 0))
                return
            else:
                conn.sendall(struct.pack('>QIII', NBD_REPLY_MAGIC, option, NBD_REP_ERR_UNSUP, 0))

        while not self._stop.is_set():
            req_magic, _flags, cmd, handle, offset, length = struct.unpack('>IHHQQI', _recv_exact(conn, 28))
            if req_magic != NBD_REQUEST_MAGIC:
                return
            if cmd == NBD_CMD_READ:
                try:
                    data = self.read_at(offset, length)
                except (OSError, subprocess.SubprocessError) as error:
                    self.failure = str(error)
                    self.reconnecting.clear()
                    conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, errno.EIO, handle))
                    return
                conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 0, handle) + data)
            elif cmd == NBD_CMD_FLUSH:
                conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, 0, handle))
            elif cmd == NBD_CMD_DISC:
                return
            elif cmd == NBD_CMD_WRITE:
                if length:
                    _recv_exact(conn, length)
                conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, errno.EROFS, handle))
            else:
                conn.sendall(struct.pack('>IIQ', NBD_SIMPLE_REPLY_MAGIC, errno.EINVAL, handle))
