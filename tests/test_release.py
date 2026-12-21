"""Synthetic release composition and flash layout checks."""
import sys
import struct
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'firmware_builder/direct'))
from core import sha
from release import compose, prepare_pic


class ReleaseTests(unittest.TestCase):
    def test_replaced_bytes_split_base_ownership(self):
        row = dict(offset=1, size=3, owner='base', source='test', generated_sha256=sha(b'BCD'))
        final, rows = compose('PIC', b'abcd', b'aBCD', [row], b'aBxDz')
        self.assertEqual(final, b'aBxDz')
        self.assertEqual([(r['offset'], r['size']) for r in rows], [(1,1),(2,1),(3,1),(4,1)])
        self.assertEqual([r['owner'] for r in rows[::2]], ['base', 'base'])
        with self.assertRaises(ValueError):
            compose('PIC', b'abcd', b'aBAD', [row], final)

    def test_display_initializers_preserve_headers_and_zero_fill(self):
        pic = bytearray(530784)
        struct.pack_into('<III', pic, 0x1480, 0x8003a450, 0x18018, 1)
        struct.pack_into('<II', pic, 0x81094, 0x3c089d00, 0x25081480)
        struct.pack_into('<I', pic, 0x52fe0, 0x244513c4)
        pic[0x3519c:0x351a4] = bytes.fromhex('2000023c4d3a4224')
        pic[0x35218:0x3521c] = bytes.fromhex('1000a627')
        for i in range(3):
            struct.pack_into('<Q', pic, 0x148c + i*0x8008, i+1)
        result = prepare_pic(pic)
        for i in range(3):
            dst = 0x8003a450 + i*0x8008
            row = struct.unpack_from('<IIIQIII', result, 0x19444 + i*32)
            self.assertEqual(row, (dst,8,1,i+1,dst+8,0x8000,0))
        pic[0x1494] = 1
        with self.assertRaises(AssertionError):
            prepare_pic(pic)
