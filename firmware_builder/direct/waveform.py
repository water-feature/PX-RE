"""Link the waveform display and sender into the generated components."""
import struct as S
import subprocess
from pathlib import Path
import waveform_pic as wp
import screen_lock_pic as slp

DIR = Path(__file__).resolve().parent
# QNX ELF verified PLT & internal addresses (ELF file offsets / VAs relative to image base 0)
QNX_SYMBOLS = {
    "open":                 0x0075a0,
    "lseek":                0x007360,
    "read":                 0x0078c0,
    "close":                0x007810,
    "usleep":               0x007b90,
    "pthread_create":       0x007540,
    "pthread_self":         0x007250,
    "pthread_setschedprio": 0x0072a0,
    "memcpy":               0x007b20,
    "memset":               0x0073f0,
    "pow":                  0x0075c0,
    "px_gettime_ms":        0x04a4d0,  # gettime_ms @ Ghidra 0x0014a4d0
    "orig_noteon_target":   0x100db7,  # b15_noteon_thunk in fixed 2.2.2.2.2+
    "orig_sync_done":       0x018dd0,  # SetAllSynchronousProcessingIsDone @ Ghidra 0x00118dd0
}

SH_FMT = "<IIQQQQIIQQ"
PH_FMT = "<IIQQQQQQ"


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def align(n: int, a: int) -> int:
    return (n + a - 1) & ~(a - 1)


def parse_elf_sections(b: bytes):
    shoff = S.unpack_from("<Q", b, 40)[0]
    shn, shstr = S.unpack_from("<HH", b, 60)
    secs = [list(S.unpack_from(SH_FMT, b, shoff + i * 64)) for i in range(shn)]
    st = secs[shstr]
    sdata = b[st[4] : st[4] + st[5]]
    names = [sdata[s[0]:].split(b"\0", 1)[0].decode("ascii", "replace") for s in secs]
    return secs, names


def compile_qnx_objects(obj_dir):
    obj_dir.mkdir(exist_ok=True)
    c_flags = [
        "clang", "-target", "x86_64-unknown-linux-gnu",
        "-O2", "-ffreestanding", "-fPIC", "-fvisibility=hidden", "-fno-stack-protector",
        "-fno-strict-aliasing", "-fno-math-errno", "-fno-trapping-math",
        "-fasynchronous-unwind-tables", "-Wall", "-Wextra",
        "-DWF_TARGET_QNX",
    ]
    s_flags = ["clang", "-target", "x86_64-unknown-linux-gnu", "-fPIC"]
    c_obj = obj_dir / "waveform_qnx.o"
    s_obj = obj_dir / "waveform_hooks.o"
    subprocess.check_call(c_flags + ["-c", str(DIR / "waveform_qnx.c"), "-o", str(c_obj)])
    subprocess.check_call(s_flags + ["-c", str(DIR / "waveform_hooks.s"), "-o", str(s_obj)])
    return [c_obj, s_obj]


def patch_qnx_elf(qnx_in: bytes, obj_paths):
    """Link waveform_qnx.o + waveform_hooks.o into 2.2.2.2.2 QNX ELF."""
    # Verify hook site guards on fixed base before touching anything
    orig_noteon = QNX_SYMBOLS["orig_noteon_target"]
    assert qnx_in[0x23b2d : 0x23b32] == b"\xe8" + S.pack("<i", orig_noteon - 0x23b2d - 5), \
        f"0x23b2d guard failed (expected call b15_noteon_thunk @ {hex(orig_noteon)})"
    assert qnx_in[0x07fff : 0x08004] == b"\xe8" + S.pack("<i", 0x018dd0 - 0x07fff - 5), \
        "0x07fff guard failed (expected call SetAllSynchronousProcessingIsDone)"
    assert qnx_in[0x44f10 : 0x44f17] == bytes.fromhex("488b4f084885c9"), \
        "0x44f10 guard failed (expected CPCIeMessages::PushMessage prologue)"

    secs, names = parse_elf_sections(qnx_in)
    phoff = S.unpack_from("<Q", qnx_in, 32)[0]
    phn = S.unpack_from("<H", qnx_in, 56)[0]
    progs = [list(S.unpack_from(PH_FMT, qnx_in, phoff + i * 56)) for i in range(phn)]

    rx_ph = next(p for p in progs if p[0] == 1 and p[1] == 5 and p[2] == 0)
    rw_ph = next(p for p in progs if p[0] == 1 and p[1] == 6)
    eh_ph = next(p for p in progs if p[0] == 0x6474e550)

    assert rx_ph[5] == 0x105000, f"Unexpected 2.2.2.2.2 RX filesz: {hex(rx_ph[5])}"
    old_bss_end = rw_ph[3] + rw_ph[6]
    assert old_bss_end == 0x2b21c0, f"Unexpected 2.2.2.2.2 BSS end: {hex(old_bss_end)}"

    # Place new code + rodata starting at 0x105000 (extending RX PT_LOAD to 0x109000)
    # Place new .bss starting at 0x2b21c0 (extending RW PT_LOAD p_memsz)
    rx_cursor = 0x105000
    bss_cursor = align(old_bss_end, 64)
    symbols = dict(QNX_SYMBOLS)
    parsed_objs = []

    for op in obj_paths:
        b = op.read_bytes()
        osecs, onames = parse_elf_sections(b)
        loc = {}
        for i, (s, nm) in enumerate(zip(osecs, onames)):
            styp, sflags, _, _, soff, ssz, _, _, salign, _ = s
            if ssz == 0:
                continue
            al = max(salign, 16)
            if nm == ".text" or nm.startswith(".text."):
                rx_cursor = align(rx_cursor, al)
                loc[i] = ("rx", rx_cursor, b[soff : soff + ssz])
                rx_cursor += ssz
            elif nm == ".rodata" or nm.startswith(".rodata."):
                rx_cursor = align(rx_cursor, al)
                loc[i] = ("rx", rx_cursor, b[soff : soff + ssz])
                rx_cursor += ssz
            elif nm == ".bss" or nm.startswith(".bss."):
                bss_cursor = align(bss_cursor, max(al, 64))
                loc[i] = ("bss", bss_cursor, b"")
                bss_cursor += ssz
            elif nm == ".data" or nm.startswith(".data."):
                raise RuntimeError(f"Unexpected non-empty .data in {op.name} ({ssz} B)")

        sym_idx = onames.index(".symtab")
        symsec = osecs[sym_idx]
        strsec = osecs[symsec[6]]
        strtab = b[strsec[4] : strsec[4] + strsec[5]]
        osyms = []
        for j in range(0, symsec[5], 24):
            sno, sinfo, sother, shndx, sval, ssz = S.unpack_from("<IBBHQQ", b, symsec[4] + j)
            sname = strtab[sno:].split(b"\0", 1)[0].decode("ascii", "replace")
            osyms.append((sname, shndx, sval))
            if shndx in loc and sname and (sinfo >> 4) != 0:  # STB_GLOBAL / STB_WEAK
                symbols[sname] = loc[shndx][1] + sval
        parsed_objs.append((op.name, b, osecs, onames, loc, osyms))

    new_rx_end = align(rx_cursor, 0x1000)
    new_bss_end = align(bss_cursor, 0x1000)
    assert new_rx_end <= 0x10A000, f"WF RX exceeded budget: {hex(new_rx_end)}"

    # Relocate all RX sections
    placed_rx = []
    for obj_name, b, osecs, onames, loc, osyms in parsed_objs:
        mut = {i: bytearray(data) for i, (kind, _, data) in loc.items() if kind == "rx"}
        for rs in osecs:
            if rs[1] != 4:  # SHT_RELA
                continue
            target = rs[7]
            if target not in mut:
                continue
            t_va = loc[target][1]
            for j in range(0, rs[5], 24):
                roff, rinfo, radd = S.unpack_from("<QQq", b, rs[4] + j)
                rtyp = rinfo & 0xFFFFFFFF
                sname, shndx, sval = osyms[rinfo >> 32]
                if shndx in loc:
                    sym_va = loc[shndx][1] + sval
                elif sname in symbols:
                    sym_va = symbols[sname]
                else:
                    raise RuntimeError(f"Unresolved symbol '{sname}' in {obj_name}")
                # R_X86_64_PC32 (2) or R_X86_64_PLT32 (4)
                if rtyp not in (2, 4):
                    raise RuntimeError(f"Unsupported relocation type {rtyp} for '{sname}' in {obj_name}")
                disp = sym_va + radd - (t_va + roff)
                assert -0x80000000 <= disp <= 0x7FFFFFFF, f"Reloc overflow for {sname}"
                S.pack_into("<i", mut[target], roff, disp)
        for i, buf in mut.items():
            placed_rx.append((loc[i][1], bytes(buf), f"{obj_name}:{onames[i]}"))

    # Rebuild ELF: keep [0, 0x105000), write new RX at [0x105000, new_rx_end),
    # then append updated section string table + section header table.
    shstr_idx = S.unpack_from("<H", qnx_in, 62)[0]
    old_shstr = secs[shstr_idx]
    shstr_bytes = bytearray(qnx_in[old_shstr[4] : old_shstr[4] + old_shstr[5]])

    # Add .wf_text section header covering [0x105000, rx_cursor)
    wf_name_off = len(shstr_bytes)
    shstr_bytes += b".wf_text\0"
    secs.append([wf_name_off, 1, 6, 0x105000, 0x105000, rx_cursor - 0x105000, 0, 0, 16, 0])

    # Update .bss section size
    bss_idx = names.index(".bss")
    secs[bss_idx][5] = new_bss_end - secs[bss_idx][3]

    # Place updated .shstrtab and section header table after new_rx_end
    new_shstr_off = new_rx_end
    new_shoff = align(new_shstr_off + len(shstr_bytes), 8)
    secs[shstr_idx][4] = new_shstr_off
    secs[shstr_idx][5] = len(shstr_bytes)
    total_size = align(new_shoff + len(secs) * 64, 2)  # even length for sum16!

    out = bytearray(total_size)
    out[0:0x105000] = qnx_in[0:0x105000]
    for va, data, _ in placed_rx:
        out[va : va + len(data)] = data
    out[new_shstr_off : new_shstr_off + len(shstr_bytes)] = shstr_bytes
    for i, s in enumerate(secs):
        S.pack_into(SH_FMT, out, new_shoff + i * 64, *s)

    # Update ELF header (e_shoff, e_shnum)
    S.pack_into("<Q", out, 40, new_shoff)
    S.pack_into("<H", out, 60, len(secs))

    # Update PT_LOAD descriptors (RX filesz/memsz, RW memsz)
    for i, p in enumerate(progs):
        if p[0] == 1 and p[1] == 5 and p[2] == 0:
            p[5] = p[6] = new_rx_end
            S.pack_into(PH_FMT, out, phoff + i * 56, *p)
        elif p[0] == 1 and p[1] == 6:
            p[6] = new_bss_end - p[3]
            S.pack_into(PH_FMT, out, phoff + i * 56, *p)

    # Update end / _end symbols in .dynsym / .symtab
    for s in secs:
        if s[1] not in (2, 11):
            continue
        st = secs[s[6]]
        s0 = qnx_in[st[4] : st[4] + st[5]]
        for j in range(0, s[5], s[9]):
            no, info, other, ndx, val, sz = S.unpack_from("<IBBHQQ", qnx_in, s[4] + j)
            nm = s0[no:].split(b"\0", 1)[0]
            if nm in (b"end", b"_end") and val == old_bss_end:
                S.pack_into("<Q", out, s[4] + j + 8, new_bss_end)

    # Install the 3 QNX hooks:
    # 1. 0x23b2d: call wf_noteon_thunk (chains to b15_noteon_thunk)
    noteon_va = symbols["wf_noteon_thunk"]
    out[0x23b2d : 0x23b32] = b"\xe8" + S.pack("<i", noteon_va - 0x23b2d - 5)
    # 2. 0x07fff: call wf_pump_thunk (after CSynchronizer::SetThreadFinished wait @ 0x7ff9)
    pump_va = symbols["wf_pump_thunk"]
    out[0x07fff : 0x08004] = b"\xe8" + S.pack("<i", pump_va - 0x07fff - 5)
    # 3. 0x44f10: jmp wf_push_locked; nop; nop (serializes ALL PCIe ring writers on g_push_lock)
    push_va = symbols["wf_push_locked"]
    out[0x44f10 : 0x44f17] = b"\xe9" + S.pack("<i", push_va - 0x44f10 - 5) + b"\x90\x90"

    # Bump DSP revision from 2.2.2.2.2/3 -> 2.2.2.2.9
    assert out[0x1f4e3 : 0x1f4e7] in (S.pack("<I", 0x40139222), S.pack("<I", 0x40139223)) and out[0x250ef] in (2, 3)
    out[0x1f4e3] = 0x29
    out[0x250ef] = 0x09

    info = {
        "rx_range": [hex(0x105000), hex(rx_cursor)],
        "rx_bytes_used": rx_cursor - 0x105000,
        "rx_pt_load_end": hex(new_rx_end),
        "bss_range": [hex(old_bss_end), hex(new_bss_end)],
        "bss_bytes_added": new_bss_end - old_bss_end,
        "hooks": {
            "0x23b2d": f"call wf_noteon_thunk ({hex(noteon_va)}) -> b15_noteon_thunk ({hex(orig_noteon)})",
            "0x07fff": f"call wf_pump_thunk ({hex(pump_va)}) -> SetAllSynchronousProcessingIsDone (0x18dd0) + wf_pump_tick",
            "0x44f10": f"jmp wf_push_locked ({hex(push_va)}) -> serialized CPCIeMessages::PushMessage",
        },
        "symbols": {k: hex(v) for k, v in sorted(symbols.items()) if k.startswith("wf_")},
    }
    return bytes(out), info


def patch_pic_image(pic_in: bytes):
    BASE = 0x9D000000
    out = bytearray(pic_in)
    patches = wp.build_all_pic_patches(pic_in)
    sl_patches, sl_syms = slp.build_all_pic_patches(pic_in)
    for va, data in sl_patches.items():
        for ova, odata in patches.items():
            assert va + len(data) <= ova or ova + len(odata) <= va, (
                f"Screen Lock patch {hex(va)} overlaps waveform patch {hex(ova)}"
            )
        patches[va] = data

    # Verify hook site original instructions before patching
    assert S.unpack_from("<II", pic_in, wp.HOOK_RX_VA - BASE) == (0x0F41D744, 0x00000000), "PIC RX hook guard failed"
    assert S.unpack_from("<I", pic_in, wp.HOOK_TICK_VA - BASE)[0] == 0x0B40EB90, "PIC tick hook guard failed"
    assert S.unpack_from("<I", pic_in, wp.HOOK_DRAW_VA - BASE)[0] == 0x2402000F, "PIC draw hook guard failed"

    # Zero reclaimed flash [0x9D001480, 0x9D019438) to inert NOPs before placing helpers
    out[0x1480:0x19438] = b"\x00" * (0x19438 - 0x1480)

    for va, data in sorted(patches.items()):
        off = va - BASE
        assert 0 <= off and off + len(data) <= len(out)
        out[off : off + len(data)] = data

    # Dynamically count total live DINIT records from final PIC bytes
    pos = 0x19438
    dinit_count = 0
    while S.unpack_from("<I", out, pos)[0] != 0:
        _, sz, kind = S.unpack_from("<III", out, pos)
        assert kind in (0, 1)
        pos += 12 + (((sz + 3) & ~3) if kind else 0)
        dinit_count += 1

    info = {
        "dinit_compacted_start": "0x9d019438",
        "dinit_records": dinit_count,
        "dinit_terminator_offset": hex(pos),
        "ram_zeroed_on_boot": ["0x80058000", "0x80058400"],
        "screen_lock_symbols": {k: hex(v) for k, v in sorted(sl_syms.items())},
        "patches": {hex(va): len(data) for va, data in sorted(patches.items())},
    }
    return bytes(out), info


