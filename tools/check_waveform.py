"""Host & MIPS32 Unicorn test suite for Prophet X OLED Waveform Display (v2)."""

import ctypes
import math
import os
import struct
import subprocess
import tempfile
import wave

from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_LITTLE_ENDIAN, UC_HOOK_CODE
from unicorn.mips_const import (
    UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3,
    UC_MIPS_REG_V0, UC_MIPS_REG_SP, UC_MIPS_REG_GP, UC_MIPS_REG_RA,
    UC_MIPS_REG_S0, UC_MIPS_REG_S1, UC_MIPS_REG_S2, UC_MIPS_REG_S3,
)

import sys
from pathlib import Path
DIRECT = Path(__file__).resolve().parents[1] / 'firmware_builder/direct'
sys.path.insert(0, str(DIRECT))
if not __debug__:
    raise RuntimeError('Enable assertions')
import waveform_pic as wp

DIR = DIRECT
tmp_lib = tempfile.TemporaryDirectory()
SO_PATH = os.path.join(tmp_lib.name, "libwaveform_qnx.so")

# ---- 1. Compile waveform_qnx.c ----
subprocess.check_call([
    "cc", "-O2", "-Wall", "-Wextra", "-shared", "-fPIC",
    os.path.join(DIR, "waveform_qnx.c"),
    "-lm", "-o", SO_PATH,
])

lib = ctypes.CDLL(SO_PATH)
SEND_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32)

lib.wf_compute_from_wav_ex.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint16), ctypes.c_int]
lib.wf_compute_from_wav_ex.restype = ctypes.c_int
lib.wf_reset_state.argtypes = []
lib.wf_config.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int]
lib.wf_on_note.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_char_p]
lib.wf_clear_slot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
lib.wf_worker_step.argtypes = []
lib.wf_worker_step.restype = ctypes.c_int
lib.wf_pump.argtypes = [ctypes.c_void_p, SEND_CB, ctypes.c_uint64]
lib.wf_pump.restype = ctypes.c_int


def unpack_heights(chunks):
    h = []
    for d in chunks:
        h.extend([(d >> 12) & 0xF, (d >> 8) & 0xF, (d >> 4) & 0xF, d & 0xF])
    return h[:246]


def write_wav_raw(path, fmt_body, data_bytes, extra_chunks=()):
    chunks = bytearray()
    for tag, body in extra_chunks:
        chunks += tag + struct.pack("<I", len(body)) + body
        if len(body) & 1:
            chunks += b"\x00"
    chunks += b"fmt " + struct.pack("<I", len(fmt_body)) + fmt_body
    if len(fmt_body) & 1:
        chunks += b"\x00"
    chunks += b"data" + struct.pack("<I", len(data_bytes)) + data_bytes
    if len(data_bytes) & 1:
        chunks += b"\x00"
    riff = b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + bytes(chunks)
    with open(path, "wb") as f:
        f.write(riff)


def make_pcm16_wav(path, samples, channels=1, sr=48000):
    with wave.open(path, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def make_pcm24_wav(path, samples, channels=1, sr=48000):
    data = bytearray()
    for s in samples:
        u = s & 0xFFFFFF
        data.extend((u & 0xFF, (u >> 8) & 0xFF, (u >> 16) & 0xFF))
    fmt = struct.pack("<HHIIHH", 1, channels, sr, sr * channels * 3, channels * 3, 24)
    write_wav_raw(path, fmt, bytes(data))


def make_float32_wav(path, samples, channels=1, sr=48000):
    data = struct.pack(f"<{len(samples)}f", *samples)
    fmt = struct.pack("<HHIIHH", 3, channels, sr, sr * channels * 4, channels * 4, 32)
    write_wav_raw(path, fmt, data)


def make_extensible_pcm16_wav(path, samples, channels=1, sr=48000):
    data = struct.pack(f"<{len(samples)}h", *samples)
    # 40-byte WAVEFORMATEXTENSIBLE with SubFormat = KSDATAFORMAT_SUBTYPE_PCM (0x0001)
    guid = struct.pack("<HHI8s", 1, 0, 0x00100000, b"\x80\x00\x00\xaa\x00\x38\x9b\x71")
    fmt = struct.pack("<HHIIHHHHII", 0xFFFE, channels, sr, sr * channels * 2, channels * 2, 16, 22, 16, 1, 0)[:24] + guid
    # Odd-size JUNK chunk before fmt to test odd-byte padding
    write_wav_raw(path, fmt, data, extra_chunks=[(b"JUNK", b"abcde")])


def compute(path, mode=0):
    out = (ctypes.c_uint16 * 62)()
    rc = lib.wf_compute_from_wav_ex(path.encode(), out, mode)
    assert rc == 0, f"wf_compute_from_wav_ex failed: rc={rc} for {path}"
    return list(out)


# ---- 2. QNX Extraction Tests ----
print("=== Testing QNX WAV extraction ===")
with tempfile.TemporaryDirectory() as td:
    # 2a. Decaying sine (16-bit stereo) in linear mode
    p_decay = os.path.join(td, "decay.wav")
    n = 48000
    samps = []
    for i in range(n):
        env = math.exp(-4.0 * i / n)
        v = int(30000 * env * math.sin(2 * math.pi * 220 * i / n))
        samps.extend([v, -v])
    make_pcm16_wav(p_decay, samps, channels=2)
    h_lin = unpack_heights(compute(p_decay, mode=1))
    assert max(h_lin) == 14 and h_lin[0] >= 12 and h_lin[-1] <= 2, f"decay lin bad: {h_lin[:5]}..{h_lin[-5:]}"

    # 2b. Single-sample impulse spike (proves true max-abs; strided reader would miss it!)
    p_spike = os.path.join(td, "spike.wav")
    spike_samps = [0] * 48000
    # Place spike at exact 7.664% into file -> should land near col 123 in EXP mode!
    exp_mid_idx = int(((1.0049999952316284 ** 499.5) - 1.0) * 0.006903898436576128 * 48000)
    spike_samps[exp_mid_idx] = 32000
    make_pcm16_wav(p_spike, spike_samps, channels=1)

    h_sp_lin = unpack_heights(compute(p_spike, mode=1))
    nz_lin = [i for i, v in enumerate(h_sp_lin) if v > 0]
    assert len(nz_lin) == 1 and h_sp_lin[nz_lin[0]] == 14, f"linear spike missed: {nz_lin}"

    h_sp_exp = unpack_heights(compute(p_spike, mode=0))
    nz_exp = [i for i, v in enumerate(h_sp_exp) if v > 0]
    assert len(nz_exp) == 1 and h_sp_exp[nz_exp[0]] == 14, f"exp spike missed: {nz_exp}"
    assert 121 <= nz_exp[0] <= 125, f"exp spike at wrong column {nz_exp[0]} (expected ~123)"

    # 2c. 24-bit PCM
    p_24 = os.path.join(td, "pcm24.wav")
    make_pcm24_wav(p_24, [0] * 1000 + [8000000] + [0] * 1000, channels=1)
    h_24 = unpack_heights(compute(p_24, mode=1))
    assert max(h_24) == 14 and h_24[123] == 14

    # 2d. 32-bit IEEE float stereo
    p_f32 = os.path.join(td, "flt32.wav")
    f_samps = [0.0] * 4000
    f_samps[2001] = -0.95  # right channel only
    make_float32_wav(p_f32, f_samps, channels=2)
    h_f32 = unpack_heights(compute(p_f32, mode=1))
    assert max(h_f32) == 14 and h_f32[123] == 14

    # 2e. WAVE_FORMAT_EXTENSIBLE + odd-size JUNK chunk
    p_ext = os.path.join(td, "ext.wav")
    make_extensible_pcm16_wav(p_ext, [16000] * 1000, channels=1)
    h_ext = unpack_heights(compute(p_ext, mode=1))
    assert all(v == 14 for v in h_ext)

    # 2f. Short sample (N < 246 frames)
    p_short = os.path.join(td, "short.wav")
    make_pcm16_wav(p_short, [10000, -20000, 30000, 0, 15000, 0, 0, 0, 0, 0], channels=1)
    h_short = unpack_heights(compute(p_short, mode=1))
    assert max(h_short) == 14 and all(0 <= v <= 14 for v in h_short)

    # 2g. Silence (all zeros -> all 0, no div-by-zero)
    p_sil = os.path.join(td, "silence.wav")
    make_pcm16_wav(p_sil, [0] * 2000, channels=1)
    h_sil = unpack_heights(compute(p_sil, mode=0))
    assert all(v == 0 for v in h_sil)

    print("PASS: 16/24/float32/extensible/odd-chunk/short/silence/spike/exp-map extraction")

    # ---- 3. QNX Pipeline (wf_on_note -> wf_worker_step -> wf_pump) ----
    print("=== Testing QNX pipeline, pacing, dedup, rate-limit ===")
    lib.wf_reset_state()
    lib.wf_config(16, 100, 0)  # 16 words/cycle, 100 ms min interval, EXP mode

    tx = []
    @SEND_CB
    def on_send(ctx, op, d16):
        tx.append((op, d16))

    # NoteOn for Inst 0, Layer 0 -> slot 0
    lib.wf_on_note(0, 0, 0x1111, p_decay.encode())
    # Duplicate pointer -> ignored
    lib.wf_on_note(0, 0, 0x1111, p_decay.encode())
    assert lib.wf_worker_step() == 1
    assert lib.wf_worker_step() == 0  # nothing dirty now

    # 64-word frame paced at 16 words/cycle -> 4 calls
    for step in range(4):
        n_sent = lib.wf_pump(None, on_send, 1000 + step)
        assert n_sent == 16, f"expected 16 words, got {n_sent}"
    assert lib.wf_pump(None, on_send, 1010) == 0
    assert len(tx) == 64
    assert tx[0][0] == 0x5180 and (tx[0][1] & 0xF) == 0   # BEGIN slot 0
    assert tx[1][0] == 0x5100 and tx[62][0] == 0x513D    # 62 DATA
    assert tx[63][0] == 0x5181                           # END
    frame0_words = [(op << 16) | d for op, d in tx]

    # Rate limit test: frame 0 completed at t=1003, so t=1050 is rate-limited, t=1103 is allowed
    tx.clear()
    lib.wf_on_note(0, 0, 0x2222, p_spike.encode())
    assert lib.wf_worker_step() == 1
    assert lib.wf_pump(None, on_send, 1050) == 0   # rate limited!
    assert lib.wf_pump(None, on_send, 1103) == 16  # now allowed!
    for step in range(3):
        assert lib.wf_pump(None, on_send, 1104 + step) == 16
    assert len(tx) == 64
    frame0_b_words = [(op << 16) | d for op, d in tx]

    # Multi-slot: Inst 1, Layer 1 -> slot 3
    tx.clear()
    lib.wf_on_note(1, 1, 0x3333, p_ext.encode())
    assert lib.wf_worker_step() == 1
    for step in range(4):
        assert lib.wf_pump(None, on_send, 1200 + step) == 16
    assert (tx[0][1] & 0xF) == 3  # slot 3
    frame3_words = [(op << 16) | d for op, d in tx]

    # CLEAR slot 3 (flows through unified request->worker->sender pipeline)
    tx.clear()
    lib.wf_clear_slot(1, 1)
    assert lib.wf_worker_step() == 1
    assert lib.wf_pump(None, on_send, 1300) == 1
    assert tx == [(0x5182, 3)]
    clear3_word = (0x5182 << 16) | 3

    # Congestion deferral test: fail every 3rd word via wf_pump_checked -> must deliver all 64 intact
    TRY_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32)
    lib.wf_pump_checked.argtypes = [ctypes.c_void_p, TRY_CB, ctypes.c_uint64]
    lib.wf_pump_checked.restype = ctypes.c_int
    tx_cong = []
    attempts = [0]
    @TRY_CB
    def on_try_send(ctx, op, d16):
        attempts[0] += 1
        if attempts[0] % 5 == 0:
            return 4  # simulate ring full / congestion
        tx_cong.append((op, d16))
        return 0
    lib.wf_on_note(1, 1, 0x4444, p_ext.encode())
    assert lib.wf_worker_step() == 1
    for step in range(30):
        lib.wf_pump_checked(None, on_try_send, 1500 + step)
    assert len(tx_cong) == 64, f"congestion lost words: got {len(tx_cong)}"
    assert tx_cong[0][0] == 0x5180 and tx_cong[-1][0] == 0x5181

    print("PASS: QNX pipeline, pacing (16w/cycle), dedup, rate-limit (100ms), multi-slot, CLEAR, congestion deferral")


# ---- 4. PIC MIPS32 Emulation (Unicorn) ----
print("=== Testing PIC MIPS32 machine code in Unicorn ===")
rx_va, rx_bytes = wp.build_wf_pic_rx()
tk_va, tk_bytes = wp.build_wf_pic_tick()
dr_va, dr_bytes = wp.build_wf_pic_draw()

FLASH_VA_BASE = 0x9D000000
FLASH_PA_BASE = FLASH_VA_BASE & 0x1FFFFFFF  # KSEG0 physical backing: 0x1D000000
FLASH_SIZE    = 0x00080000                  # 512 KiB
RAM_VA_BASE   = 0x80050000
RAM_PA_BASE   = RAM_VA_BASE & 0x1FFFFFFF    # KSEG0 physical backing: 0x00050000
RAM_SIZE      = 0x00030000                  # 0x80050000..0x8007FFFF
RET_SENTINEL  = 0x9D07FFF0
GP_VAL        = 0x8005A000                  # gp - 0x7DE8 = 0x80052218 (in RAM)
COLOR16_ADDR  = GP_VAL - 0x7DE8
COLOR32_ADDR  = GP_VAL - 0x7DF0


def pa(va):
    return va & 0x1FFFFFFF


mu = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
mu.mem_map(FLASH_PA_BASE, FLASH_SIZE)
mu.mem_map(RAM_PA_BASE, RAM_SIZE)

mu.mem_write(pa(rx_va), rx_bytes)
mu.mem_write(pa(tk_va), tk_bytes)
mu.mem_write(pa(dr_va), dr_bytes)

# Stub FillRect (0x9D067A2C) and DrawLine (0x9D067AD0) with jr $ra; nop
jr_ra_nop = struct.pack("<II", wp.JR(wp.RA), wp.NOP())
mu.mem_write(pa(wp.FILL_RECT_VA), jr_ra_nop)
mu.mem_write(pa(wp.DRAW_LINE_VA), jr_ra_nop)
# Initialize back_slot = 0xFF (closed)
mu.mem_write(pa(wp.WF_RAM_BASE + wp.OFF_BACK_SLOT), b"\xFF")

fill_calls = []
line_calls = []

def hook_code(uc, address, size, user_data):
    if address == wp.FILL_RECT_VA:
        col16 = struct.unpack("<H", uc.mem_read(pa(COLOR16_ADDR), 2))[0]
        col32 = struct.unpack("<I", uc.mem_read(pa(COLOR32_ADDR), 4))[0]
        fill_calls.append((
            uc.reg_read(UC_MIPS_REG_A0), uc.reg_read(UC_MIPS_REG_A1),
            uc.reg_read(UC_MIPS_REG_A2), uc.reg_read(UC_MIPS_REG_A3),
            col16, col32,
        ))
    elif address == wp.DRAW_LINE_VA:
        col16 = struct.unpack("<H", uc.mem_read(pa(COLOR16_ADDR), 2))[0]
        col32 = struct.unpack("<I", uc.mem_read(pa(COLOR32_ADDR), 4))[0]
        line_calls.append((
            uc.reg_read(UC_MIPS_REG_A0), uc.reg_read(UC_MIPS_REG_A1),
            uc.reg_read(UC_MIPS_REG_A2), uc.reg_read(UC_MIPS_REG_A3),
            col16, col32,
        ))

mu.hook_add(UC_HOOK_CODE, hook_code, begin=wp.FILL_RECT_VA, end=wp.FILL_RECT_VA)
mu.hook_add(UC_HOOK_CODE, hook_code, begin=wp.DRAW_LINE_VA, end=wp.DRAW_LINE_VA)


def set_displayed(inst, layer):
    mu.mem_write(pa(wp.PIC_INST_ADDR), struct.pack("<H", inst))
    mu.mem_write(pa(wp.PIC_LAYER_ADDR), struct.pack("<H", layer))


def call_rx(word):
    mu.reg_write(UC_MIPS_REG_A0, word & 0xFFFFFFFF)
    mu.reg_write(UC_MIPS_REG_SP, 0x8007F000)
    mu.reg_write(UC_MIPS_REG_GP, GP_VAL)
    mu.reg_write(UC_MIPS_REG_RA, RET_SENTINEL)
    mu.emu_start(rx_va, RET_SENTINEL)
    return mu.reg_read(UC_MIPS_REG_V0)


def call_tick(screen_addr):
    mu.reg_write(UC_MIPS_REG_A0, screen_addr)
    mu.reg_write(UC_MIPS_REG_SP, 0x8007F000)
    mu.reg_write(UC_MIPS_REG_GP, GP_VAL)
    mu.reg_write(UC_MIPS_REG_RA, RET_SENTINEL)
    mu.emu_start(tk_va, RET_SENTINEL)


def call_draw():
    fill_calls.clear()
    line_calls.clear()
    mu.reg_write(UC_MIPS_REG_SP, 0x8007F000)
    mu.reg_write(UC_MIPS_REG_GP, GP_VAL)
    mu.reg_write(UC_MIPS_REG_RA, RET_SENTINEL)
    mu.reg_write(UC_MIPS_REG_S0, 0x11111111)
    mu.reg_write(UC_MIPS_REG_S1, 0x22222222)
    mu.reg_write(UC_MIPS_REG_S2, 0x33333333)
    mu.reg_write(UC_MIPS_REG_S3, 0x44444444)
    mu.emu_start(dr_va, RET_SENTINEL)
    assert mu.reg_read(UC_MIPS_REG_SP) == 0x8007F000, "SP corrupted!"
    assert mu.reg_read(UC_MIPS_REG_S0) == 0x11111111, "S0 clobbered!"
    assert mu.reg_read(UC_MIPS_REG_S1) == 0x22222222, "S1 clobbered!"
    assert mu.reg_read(UC_MIPS_REG_S2) == 0x33333333, "S2 clobbered!"
    assert mu.reg_read(UC_MIPS_REG_S3) == 0x44444444, "S3 clobbered!"


# 4a. Non-0x51 packet -> returns 0
assert call_rx(0x50123456) == 0
assert call_rx(0x40210000) == 0

# 4b. Valid 64-word frame for slot 0 while displaying slot 0
set_displayed(inst=0, layer=0)
for w in frame0_words:
    assert call_rx(w) == 1
valid_bits = struct.unpack("<I", mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_VALID), 4))[0]
redraw = mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), 1)[0]
assert valid_bits == 0b0001, f"valid_bits={bin(valid_bits)}"
assert redraw == 1, "redraw_pending should be 1 for displayed slot"

# 4c. wf_pic_tick sets *(u16*)(screen + 0xD8) = 1 and clears redraw_pending
SCREEN_ADDR = 0x8005C000
mu.mem_write(pa(SCREEN_ADDR + 0xD8), b"\x00\x00")
call_tick(SCREEN_ADDR)
assert struct.unpack("<H", mu.mem_read(pa(SCREEN_ADDR + 0xD8), 2))[0] == 1
assert mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), 1)[0] == 0

# 4d. wf_pic_draw clears box in color 0, draws 246 lines in color 4, restores 0xF
call_draw()
assert fill_calls == [(5, 14, 250, 42, 0, 0)], f"FillRect bad: {fill_calls}"
assert len(line_calls) == 246, f"expected 246 DrawLine calls, got {len(line_calls)}"
for idx, (x1, y1, x2, y2, c16, c32) in enumerate(line_calls):
    assert x1 == 5 + idx and x2 == 5 + idx
    assert 14 <= y1 <= 28 <= y2 <= 42 and (28 - y1) == (y2 - 28)
    assert c16 == 4 and c32 == 0x04040404
assert struct.unpack("<H", mu.mem_read(pa(COLOR16_ADDR), 2))[0] == 0xF
assert struct.unpack("<I", mu.mem_read(pa(COLOR32_ADDR), 4))[0] == 0x0F0F0F0F
saved_front0 = bytes(mu.mem_read(pa(wp.WF_RAM_BASE), 124))

# 4e. Fault injection: dropped DATA chunk -> must NOT commit, front[0] intact
for i, w in enumerate(frame0_b_words):
    if i == 10:
        continue  # drop chunk 9
    assert call_rx(w) == 1
assert bytes(mu.mem_read(pa(wp.WF_RAM_BASE), 124)) == saved_front0
assert mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), 1)[0] == 0

# 4f. Fault injection: wrong checksum in END -> must NOT commit
for w in frame0_b_words[:-1]:
    assert call_rx(w) == 1
assert call_rx(frame0_b_words[-1] ^ 0x01) == 1
assert bytes(mu.mem_read(pa(wp.WF_RAM_BASE), 124)) == saved_front0

# 4g. Fault injection: wrong seq in END -> must NOT commit
for w in frame0_b_words[:-1]:
    assert call_rx(w) == 1
assert call_rx(frame0_b_words[-1] ^ 0x0100) == 1
assert bytes(mu.mem_read(pa(wp.WF_RAM_BASE), 124)) == saved_front0

# 4h. Duplicate BEGIN mid-frame -> aborts first, commits second cleanly
for w in frame0_b_words[:20]:
    assert call_rx(w) == 1
for w in frame0_b_words:
    assert call_rx(w) == 1
assert bytes(mu.mem_read(pa(wp.WF_RAM_BASE), 124)) != saved_front0
assert mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), 1)[0] == 1
mu.mem_write(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), b"\x00")

# 4i. Multi-slot: send slot 3 while displaying slot 0 -> redraw_pending stays 0!
for w in frame3_words:
    assert call_rx(w) == 1
valid_bits = struct.unpack("<I", mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_VALID), 4))[0]
assert valid_bits == 0b1001
assert mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), 1)[0] == 0

# Switch displayed to slot 3 (inst=1, layer=1) -> draws all h=14 (p_ext)
set_displayed(inst=1, layer=1)
call_draw()
assert len(line_calls) == 246
assert all(y1 == 14 and y2 == 42 for _, y1, _, y2, _, _ in line_calls)

# 4j. Clamp test: inject rogue h=15 (0xFFFF) into front[3] -> must clamp to h=14 (y=14..42)!
mu.mem_write(pa(wp.WF_RAM_BASE + 3 * 124), b"\xFF\xFF" * 62)
call_draw()
assert all(y1 == 14 and y2 == 42 for _, y1, _, y2, _, _ in line_calls), "h=15 not clamped!"

# 4k. CLEAR slot 3 -> clears valid bit 3, sets redraw_pending, draw emits 0 lines (only FillRect)
assert call_rx(clear3_word) == 1
valid_bits = struct.unpack("<I", mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_VALID), 4))[0]
assert valid_bits == 0b0001
assert mu.mem_read(pa(wp.WF_RAM_BASE + wp.OFF_REDRAW), 1)[0] == 1
call_draw()
assert fill_calls == [(5, 14, 250, 42, 0, 0)]
assert len(line_calls) == 0

print("PASS: PIC MIPS32 rx/tick/draw Unicorn emulation (framing, faults, ISR DI/EI, clamp, multi-slot, CLEAR)")
print(f"PIC flash footprint: rx={len(rx_bytes)}B + tick={len(tk_bytes)}B + draw={len(dr_bytes)}B = {len(rx_bytes)+len(tk_bytes)+len(dr_bytes)}B / 98244B")
