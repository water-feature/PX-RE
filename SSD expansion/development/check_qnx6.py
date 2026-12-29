"""Read-only regression check inside a booted appliance with the private test fixture."""
import argparse
import hashlib
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, '/opt/px-restore')
from restore import partition_hashes
from restore_preflight import backup_layout, BOOT_SHA256, digest_file
from restore_prepare import build_tools, prepare


def check_fixture(image):
    if not image.is_file() or image.stat().st_size != 2 * 1024**3:
        raise ValueError('Expected the 2 GiB fixture file')
    if digest_file(image) != '947248d29ee7bcccb2e947a895c0929fabceb92871509c14e5b2e6b205f12932':
        raise ValueError('Use the unchanged fixture-source.raw')
    layout = backup_layout(image)
    with image.open('rb') as f, tempfile.TemporaryDirectory() as tmp:
        def serial(offset):
            f.seek(offset + 8)
            return struct.unpack('<Q', f.read(8))[0]

        start = layout['sample_start'] * 512
        if serial(2048 * 512 + 8192) <= serial(start - 4096):
            raise ValueError('Boot partition must exercise the first superblock')
        if serial(start + 8192) >= serial(image.stat().st_size - 4096):
            raise ValueError('Sample partition must exercise the second superblock')
        boot, _ = prepare(image, Path(tmp), build_tools())
        if digest_file(boot) != BOOT_SHA256:
            raise ValueError('Unexpected maintenance image from boot partition')
        actual = partition_hashes(f.fileno(), layout, tmp)
        for name, content in [('ProphetX', b'fixture-app\n'),
                              ('ProphetXBackup', b'fixture-backup\n'),
                              ('startup.sh', b'fixture-startup\n')]:
            if actual[name] != hashlib.sha256(content).hexdigest():
                raise ValueError('Wrong content for ' + name)
    print('PASS: boot superblock 1, sample superblock 2, all application hashes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    check_fixture(parser.parse_args().image)
