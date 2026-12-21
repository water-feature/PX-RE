"""Compose final factory-relative writes for the waveform release."""
import struct
import tempfile
from pathlib import Path

import browsing
import waveform
from core import Component, Write, sha
from mips import emit


def prepare_pic(image):
    pic = bytearray(image)
    for address, data, owner in browsing.writes():
        offset = address - 0x9d000000
        if not 0 <= offset <= len(pic) - len(data):
            raise ValueError(f'Invalid browsing write: {owner}')
        pic[offset:offset+len(data)] = data

    # Each framebuffer stores eight initial bytes followed by 32 KiB of zeros.
    # Use a copy record and a zero-fill record for each, preserving store order.
    assert struct.unpack_from('<III', pic, 0x1480) == (0x8003a450, 0x18018, 1)
    records = bytearray()
    for i in range(3):
        dst = 0x8003a450 + i * 0x8008
        src = 0x148c + i * 0x8008
        assert pic[src+8:src+0x8008] == bytes(0x8000)
        records += struct.pack('<III', dst, 8, 1) + pic[src:src+8]
        records += struct.pack('<III', dst+8, 0x8000, 0)
    assert len(records) == 96
    pic[0x19444:0x194a4] = records
    assert struct.unpack_from('<II', pic, 0x81094) == (0x3c089d00, 0x25081480)
    struct.pack_into('<II', pic, 0x81094, 0x3c089d02, 0x25089444)

    # Reuse the full Main version string in the Global menu.
    assert struct.unpack_from('<I', pic, 0x52fe0)[0] == 0x244513c4
    pic[0x52fe0] = 0xc3
    assert pic[0x3519c:0x351a4].hex() == '2000023c4d3a4224'
    assert pic[0x35218:0x3521c].hex() == '1000a627'
    pic[0x3519c:0x351a4] = emit([('beq','zero','zero',0x9d035218),('lui','a2',0x9d08)],0x9d03519c)
    pic[0x35218:0x3521c] = emit([('addiu','a2','a2',0x13c3)],0x9d035218)
    return bytes(pic)


def compose(name, factory, base, receipts, final):
    """Split existing ownership only where later generators changed bytes."""
    result = Component(name, factory, len(final))
    def add(start, end, owner, source):
        if start < end:
            result.add(Write(start, final[start:end], sha(factory[start:end]), owner, source))
    cursor = 0
    for row in receipts:
        start = row['offset']
        end = start + row['size']
        if start < cursor or sha(base[start:end]) != row['generated_sha256']:
            raise ValueError('Invalid base receipt')
        cursor = end
        pos = start
        while pos < end:
            if base[pos] != final[pos]:
                pos += 1
                continue
            left = pos
            while pos < end and base[pos] == final[pos]:
                pos += 1
            add(left, pos, row['owner'], row['source'])
    pos = 0
    while pos < len(base):
        if base[pos] == final[pos]:
            pos += 1
            continue
        left = pos
        while pos < len(base) and base[pos] != final[pos]:
            pos += 1
        add(left, pos, name + ' release changes', 'release.py')
    add(len(base), len(final), 'Waveform extension', 'waveform.py')
    if result.render() != final:
        raise ValueError('Final component ownership mismatch')
    return final, result.receipt()


def integrate(old, app, ar, pic, pr):
    if not __debug__:
        raise RuntimeError('Enable Python assertions for firmware builds')
    with tempfile.TemporaryDirectory() as tmp:
        objects = waveform.compile_qnx_objects(Path(tmp))
        new_app, _ = waveform.patch_qnx_elf(app, objects)
    new_pic, _ = waveform.patch_pic_image(prepare_pic(pic))
    return (*compose('QNX', old[0].payload, app, ar, new_app),
            *compose('PIC', old[2].payload, pic, pr, new_pic))
