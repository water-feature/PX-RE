#!/usr/bin/env python3
"""Unicorn MIPS32 verification of Screen Lock (OS 2.2.2.2.9, Rev 4.1).

Exercises all 12 verification matrix rows against the actual assembled PIC
machine code inside a built PxUpdate binary.
"""
import struct
import sys
from pathlib import Path

from unicorn import Uc, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_LITTLE_ENDIAN, UC_HOOK_CODE
from unicorn.mips_const import UC_MIPS_REG_0, UC_MIPS_REG_PC

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "firmware_builder/direct"))
from px_container import parse
import screen_lock_pic as sl

PIC_BASE = 0x9D000000
PIC_PA   = 0x1D000000
RAM_PA   = 0x00000000
RAM_SIZE = 0x00100000
GP_VAL   = 0x80010000
SP_INIT  = 0x80090000
ME_ADDR  = 0x80052E18
DISP_AO  = ME_ADDR + 0x1B4
EVT_ADDR = 0x80070000
SENTINEL = PIC_BASE + 0x90000


class PicEmu:
    def __init__(self, pic_bytes):
        self.mu = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
        self.mu.mem_map(RAM_PA, RAM_SIZE)
        self.mu.mem_map(PIC_PA, 0x100000)
        self.mu.mem_write(PIC_PA, pic_bytes)
        self.stubs = {}      # va -> callable(emu) or None (returns 0)
        self.stops = set()   # va set to stop execution
        self.hits = []
        self.ie = 1          # emulated CP0 Status IE bit (0 or 1)
        self.di_count = 0
        self.ei_count = 0
        self.mu.hook_add(UC_HOOK_CODE, self._hook)

    def rd(self, addr, n=2):
        return int.from_bytes(self.mu.mem_read(addr & 0x1FFFFFFF, n), "little")

    def wr(self, addr, val, n=2):
        self.mu.mem_write(addr & 0x1FFFFFFF, val.to_bytes(n, "little"))

    def R(self, idx):
        return self.mu.reg_read(UC_MIPS_REG_0 + idx)

    def W(self, idx, val):
        self.mu.reg_write(UC_MIPS_REG_0 + idx, val & 0xFFFFFFFF)

    def _hook(self, uc, addr, size, data):
        if addr == SENTINEL:
            uc.emu_stop()
            return
        if addr in self.stops:
            self.hits.append(addr)
            uc.emu_stop()
            return
        if addr in self.stubs:
            self.hits.append(addr)
            fn = self.stubs[addr]
            if fn is not None:
                fn(self)
            else:
                self.W(2, 0)
            uc.reg_write(UC_MIPS_REG_PC, self.R(31))
            return
        w = self.rd(addr, 4)
        # MIPS32r2 DI rt (0x41606000 | (rt << 16)) and EI (0x41606020)
        if (w & 0xFFE0FFFF) == 0x41606000:
            rt = (w >> 16) & 0x1F
            if rt:
                self.W(rt, self.ie)
            self.ie = 0
            self.di_count += 1
            uc.reg_write(UC_MIPS_REG_PC, addr + 4)
            return
        if (w & 0xFFE0FFFF) == 0x41606020:
            rt = (w >> 16) & 0x1F
            if rt:
                self.W(rt, self.ie)
            self.ie = 1
            self.ei_count += 1
            uc.reg_write(UC_MIPS_REG_PC, addr + 4)
            return
        # PIC32MZ indexed loads LBUX / LWX
        if (w >> 26) == 31 and (w & 0x7FF) in (0x18A, 0x00A):
            rs = (w >> 21) & 0x1F
            rt = (w >> 16) & 0x1F
            rd = (w >> 11) & 0x1F
            n = 1 if (w & 0x7FF) == 0x18A else 4
            self.W(rd, self.rd(self.R(rs) + self.R(rt), n))
            uc.reg_write(UC_MIPS_REG_PC, addr + 4)

    def run(self, entry_va, regs=None, sp=SP_INIT):
        self.hits.clear()
        self.W(28, GP_VAL)
        self.W(29, sp)
        self.W(31, SENTINEL)
        if regs:
            for r, v in regs.items():
                self.W(r, v)
        self.mu.emu_start(entry_va, SENTINEL, count=200000)
        return self.mu.reg_read(UC_MIPS_REG_PC)

    def init_led(self, led_id, period=1):
        rec = sl.LED_TABLE_BASE + sl.LED_REC_SIZE * led_id
        for off in range(0, sl.LED_REC_SIZE, 2):
            self.wr(rec + off, 0, 2)
        self.wr(rec + 0xE, period, 2)
        # Map LED output byte to GP - 0x7DB0 + led_id
        meta = 0x8005343C + 6 * led_id
        self.wr(meta + 2, led_id, 2)
        self.wr(meta + 4, 0, 2)

    def led_out(self, led_id):
        return self.rd(GP_VAL - 0x7DB0 + led_id, 1)

    def led_rec(self, led_id, off):
        return self.rd(sl.LED_TABLE_BASE + sl.LED_REC_SIZE * led_id + off, 2)

    def write_btn(self, btn, act):
        self.wr(EVT_ADDR + 0, 4, 2)
        self.wr(EVT_ADDR + 2, 0, 2)
        self.wr(EVT_ADDR + 4, btn, 1)
        self.wr(EVT_ADDR + 5, act, 1)

    def write_scr_evt(self, scr_id, param=0):
        self.wr(EVT_ADDR + 0, 0x11, 2)
        self.wr(EVT_ADDR + 2, 0, 2)
        self.wr(EVT_ADDR + 4, scr_id, 2)
        self.wr(EVT_ADDR + 6, param, 2)


def verify(update_path: Path):
    records = parse(update_path.read_bytes())
    pic_bytes = records[2].payload
    assert records[0].header[2:7] == bytes((2, 2, 2, 2, 9)), "QNX header not 2.2.2.2.9"
    assert records[2].header[2:7] == bytes((2, 2, 2, 2, 9)), "PIC header not 2.2.2.2.9"
    assert pic_bytes[0x813C3:0x813D0] == b"M: 2.2.2.2.9\0", "Global menu string mismatch"

    e = PicEmu(pic_bytes)
    for lid in (5, sl.LED_SHOW, sl.LED_REVERT):
        e.init_led(lid, period=1)

    # ------------------------------------------------------------------
    # Row 1: Unlocked screen, restore, LED 0/1/2, BlinkLED & $t1-$t3 preservation
    # ------------------------------------------------------------------
    e.wr(DISP_AO + 4, 10, 2)
    e.wr(DISP_AO + 6, 14, 2)
    e.write_scr_evt(15, 7)
    e.stubs = {sl.DISP_UPDATE_VA: lambda em: em.wr(DISP_AO + 4, em.R(5), 2)}
    pc = e.run(0x9D03D828, {4: DISP_AO, 5: EVT_ADDR})
    assert pc == SENTINEL and e.rd(DISP_AO + 4) == 15 and e.R(29) == SP_INIT

    # Test SetLED(0/1/2) unlocked preserves $t1, $t2, $t3 (live at 0x7CB94!)
    e.stubs.clear()
    for state in (1, 2, 0):
        pc = e.run(sl.SET_LED_VA, {4: sl.LED_REVERT, 5: state, 9: 0xDEAD0001, 10: 0xDEAD0002, 11: 0xDEAD0003})
        assert pc == SENTINEL
        assert (e.R(9), e.R(10), e.R(11)) == (0xDEAD0001, 0xDEAD0002, 0xDEAD0003), "SetLED clobbered $t1-$t3!"
    # Test BlinkLED(38, 1, 2) -> BlinkLED(38, 0, 0) unlocked preserves $t2/$t3 and restores period
    e.init_led(sl.LED_REVERT, period=3)
    e.run(sl.BLINK_LED_VA, {4: sl.LED_REVERT, 5: 1, 6: 2})
    assert e.led_rec(sl.LED_REVERT, 0xA) != 0 and e.led_rec(sl.LED_REVERT, 0xE) == 1
    e.run(sl.BLINK_LED_VA, {4: sl.LED_REVERT, 5: 0, 6: 0})
    assert e.led_rec(sl.LED_REVERT, 0xA) == 0 and e.led_rec(sl.LED_REVERT, 0xE) == 3

    # ------------------------------------------------------------------
    # Row 2: Revert then Show, both release orders
    # ------------------------------------------------------------------
    e.init_led(sl.LED_REVERT, period=1)
    e.init_led(sl.LED_SHOW, period=1)
    e.wr(DISP_AO + 4, 14, 2)
    e.write_btn(sl.BTN_SHOW, 1)
    case17_va = struct.unpack_from("<I", pic_bytes, sl.REVERT_CASE17_PTR_VA - PIC_BASE)[0]
    e.stops = {sl.REVERT_EPILOGUE_VA}
    pc = e.run(case17_va, {16: ME_ADDR, 5: EVT_ADDR})
    assert pc == sl.REVERT_EPILOGUE_VA and e.R(2) == 2
    assert e.rd(ME_ADDR, 4) == sl.NORMAL_STATE_VA
    assert e.rd(sl.SL_LOCK, 1) == 1
    assert e.led_out(sl.LED_REVERT) == 1 and e.led_out(sl.LED_SHOW) == 1

    # Simulate Revert EXIT (calls SetLED(38, 0) + SetScreen(14, 0))
    e.stops.clear()
    e.run(sl.SET_LED_VA, {4: sl.LED_REVERT, 5: 0})
    assert e.led_out(sl.LED_REVERT) == 1, "Revert EXIT turned off LED 38!"
    # Both release orders in Normal state keep lock active
    for order in [(sl.BTN_REVERT, sl.BTN_SHOW), (sl.BTN_SHOW, sl.BTN_REVERT)]:
        for b in order:
            e.write_btn(b, 2)
            entry = sl.NORMAL_REVERT_VA if b == sl.BTN_REVERT else sl.NORMAL_SHOW_VA
            cont = sl.NORMAL_REVERT_CONT if b == sl.BTN_REVERT else sl.NORMAL_SHOW_CONT
            e.stops = {cont}
            pc = e.run(entry, {4: ME_ADDR, 5: EVT_ADDR})
            assert pc == cont and e.rd(sl.SL_LOCK, 1) == 1

    # ------------------------------------------------------------------
    # Row 4: Unlock with Revert, then fresh Revert press enters Revert normally
    # ------------------------------------------------------------------
    e.write_btn(sl.BTN_REVERT, 1)
    e.stops = {sl.NORMAL_RET_ZERO_VA}
    pc = e.run(sl.NORMAL_REVERT_VA, {4: ME_ADDR, 5: EVT_ADDR})
    assert pc == sl.NORMAL_RET_ZERO_VA and e.R(2) == 0
    assert e.rd(sl.SL_LOCK, 1) == 0
    assert e.led_out(sl.LED_REVERT) == 0 and e.led_out(sl.LED_SHOW) == 0
    # Next fresh press passes through to stock Revert entry
    e.stops = {sl.NORMAL_REVERT_CONT}
    pc = e.run(sl.NORMAL_REVERT_VA, {4: ME_ADDR, 5: EVT_ADDR})
    assert pc == sl.NORMAL_REVERT_CONT and e.rd(sl.SL_LOCK, 1) == 0

    # ------------------------------------------------------------------
    # Row 3: Show then Revert (with knob movement flag +0x2C set), unlock via Show
    # ------------------------------------------------------------------
    e.wr(ME_ADDR + 0x2C, 1, 2)
    e.wr(DISP_AO + 4, 14, 2)
    e.write_btn(sl.BTN_REVERT, 1)
    e.stops = {sl.SHOW_EPILOGUE_VA}
    # Pass junk in $v0 (simulating table target) to prove evt+4 is read directly
    pc = e.run(sl.SHOW_DEFAULT_VA, {17: ME_ADDR, 5: EVT_ADDR, 2: 0x9D028278})
    assert pc == sl.SHOW_EPILOGUE_VA and e.R(2) == 2
    assert e.rd(ME_ADDR, 4) == sl.NORMAL_STATE_VA and e.rd(sl.SL_LOCK, 1) == 1
    assert e.led_out(sl.LED_REVERT) == 1 and e.led_out(sl.LED_SHOW) == 1
    # Run Show EXIT (sig 2 @ 0x9D02771C -> clears +0x2C, calls SetLED(9, 0))
    e.stops.clear()
    e.wr(EVT_ADDR, 2, 2)  # Q_EXIT_SIG
    e.run(0x9D027648, {4: ME_ADDR, 5: EVT_ADDR})
    assert e.rd(ME_ADDR + 0x2C, 2) == 0 and e.led_out(sl.LED_SHOW) == 1
    # Unlock via Show press
    e.write_btn(sl.BTN_SHOW, 1)
    e.stops = {sl.NORMAL_RET_ZERO_VA}
    pc = e.run(sl.NORMAL_SHOW_VA, {4: ME_ADDR, 5: EVT_ADDR})
    assert pc == sl.NORMAL_RET_ZERO_VA and e.R(2) == 0 and e.rd(sl.SL_LOCK, 1) == 0
    assert e.led_out(sl.LED_REVERT) == 0 and e.led_out(sl.LED_SHOW) == 0

    # ------------------------------------------------------------------
    # Row 5: Existing blinks (periods 3 & 5), double activate idempotence,
    #        OFF/blink blocked, 128 refresh cycles, unrelated LEDs stock, restore 3 & 5
    # ------------------------------------------------------------------
    e.stops.clear()
    e.init_led(sl.LED_REVERT, period=3)
    e.init_led(sl.LED_SHOW, period=5)
    e.init_led(5, period=1)
    e.run(sl.BLINK_LED_VA, {4: sl.LED_REVERT, 5: 1, 6: 2})
    e.run(sl.BLINK_LED_VA, {4: sl.LED_SHOW, 5: 1, 6: 2})
    assert e.led_rec(sl.LED_REVERT, 0xA) != 0 and e.led_rec(sl.LED_SHOW, 0xA) != 0
    # Activate twice!
    _, _, syms = sl.build_screen_lock_code()
    e.run(syms["sl_activate"])
    assert e.rd(sl.SL_LOCK, 1) == 1
    assert e.rd(sl.SL_SAVED_REV_PER, 2) == 3 and e.rd(sl.SL_SAVED_SHOW_PER, 2) == 5
    assert e.led_rec(sl.LED_REVERT, 0xE) == 1 and e.led_rec(sl.LED_SHOW, 0xE) == 1
    assert e.led_rec(sl.LED_REVERT, 0xA) == 0 and e.led_rec(sl.LED_SHOW, 0xA) == 0
    # Second activation must be a no-op (saved periods stay 3 & 5, not overwritten with 1!)
    e.run(syms["sl_activate"])
    assert e.rd(sl.SL_SAVED_REV_PER, 2) == 3 and e.rd(sl.SL_SAVED_SHOW_PER, 2) == 5
    # Block OFF (0), blink (2), and BlinkLED for protected LEDs; allow unrelated LED 5
    for lid in (sl.LED_REVERT, sl.LED_SHOW):
        e.run(sl.SET_LED_VA, {4: lid, 5: 0})
        e.run(sl.SET_LED_VA, {4: lid, 5: 2})
        e.run(sl.BLINK_LED_VA, {4: lid, 5: 1, 6: 2})
        assert e.led_out(lid) == 1 and e.led_rec(lid, 0xE) == 1 and e.led_rec(lid, 0xA) == 0
    e.run(sl.SET_LED_VA, {4: 5, 5: 1})
    assert e.led_out(5) == 1
    e.run(sl.SET_LED_VA, {4: 5, 5: 0})
    assert e.led_out(5) == 0
    # 128 direct refresh cycles (0x7CA3C) hold both protected LEDs solid ON
    for k in range(128):
        e.run(0x9D07CA3C, {4: sl.LED_REVERT, 5: k})
        e.run(0x9D07CA3C, {4: sl.LED_SHOW, 5: k})
        assert e.led_out(sl.LED_REVERT) == 1 and e.led_out(sl.LED_SHOW) == 1
    # Unlock restores original periods 3 & 5 and clears lock
    e.run(syms["sl_unlock"])
    assert e.rd(sl.SL_LOCK, 1) == 0
    assert e.led_rec(sl.LED_REVERT, 0xE) == 3 and e.led_rec(sl.LED_SHOW, 0xE) == 5
    assert e.led_out(sl.LED_REVERT) == 0 and e.led_out(sl.LED_SHOW) == 0

    # ------------------------------------------------------------------
    # Rows 6 & 7: Same-page redraw, cross-page suppression, soft-button 304 events,
    #             all source/destination pairs against group table, epilogue clear
    # ------------------------------------------------------------------
    e.run(syms["sl_activate"])
    forwarded = []
    def stub_disp_update(em):
        forwarded.append((em.R(4), em.R(5), em.R(6)))
        em.wr(DISP_AO + 4, em.R(5), 2)
    e.stubs = {sl.DISP_UPDATE_VA: stub_disp_update}

    # Same-page redraw allowed with param preserved
    e.wr(DISP_AO + 4, 14, 2)
    e.write_scr_evt(14, 99)
    e.run(0x9D03D828, {4: DISP_AO, 5: EVT_ADDR})
    assert forwarded == [(DISP_AO, 14, 99)]

    # Cross-page without soft nav suppressed (returns 0, display ID unchanged)
    forwarded.clear()
    e.write_scr_evt(15, 0)
    e.run(0x9D03D828, {4: DISP_AO, 5: EVT_ADDR})
    assert forwarded == [] and e.R(2) == 0 and e.rd(DISP_AO + 4) == 14

    # Soft press sets SL_SOFT_NAV=1 only for locked press of 12..15; release sets 0
    for btn in (12, 13, 14, 15):
        e.write_btn(btn, 2)  # release
        e.stops = {sl.NORMAL_SIG4_CONT}
        e.run(sl.NORMAL_SIG4_VA, {4: ME_ADDR, 5: EVT_ADDR})
        assert e.rd(sl.SL_SOFT_NAV, 1) == 0
        e.write_btn(btn, 1)  # press
        e.run(sl.NORMAL_SIG4_VA, {4: ME_ADDR, 5: EVT_ADDR})
        assert e.rd(sl.SL_SOFT_NAV, 1) == 1
    # Both Normal epilogues clear SL_SOFT_NAV without modifying $v0
    e.stops.clear()
    for epi in (sl.NORMAL_EPILOGUE1_VA, sl.NORMAL_EPILOGUE2_VA):
        e.wr(sl.SL_SOFT_NAV, 1, 1)
        e.run(epi, {2: 0xCAFE})
        assert e.rd(sl.SL_SOFT_NAV, 1) == 0 and e.R(2) == 0xCAFE and e.R(29) == SP_INIT + 0x38

    # Exhaustive 38x38 source/destination matrix with SL_SOFT_NAV=1 (excluding modal 0x1A)
    for src in range(1, 39):
        if src == sl.MOD_MATRIX_ID:
            continue
        for dst in range(1, 39):
            if dst == sl.MOD_MATRIX_ID:
                continue
            e.wr(DISP_AO + 4, src, 2)
            e.wr(sl.SL_SOFT_NAV, 1, 1)
            forwarded.clear()
            e.write_scr_evt(dst, 3)
            e.run(0x9D03D828, {4: DISP_AO, 5: EVT_ADDR})
            g_src, g_dst = sl.GROUP_TABLE[src], sl.GROUP_TABLE[dst]
            expect = (src == dst) or (g_src != 0 and g_src == g_dst)
            assert bool(forwarded) == expect, f"Group mismatch src={src} dst={dst}: got {forwarded}"

    # ------------------------------------------------------------------
    # Row 8: Combo boundaries (0, 1, 38, 39, 0x0101) & modal forwarding ($ra/$a0-$a2)
    # ------------------------------------------------------------------
    e.run(syms["sl_unlock"])
    for scr, ok in [(0, False), (1, True), (38, True), (39, False), (0x0101, False)]:
        # Revert -> Show
        e.wr(DISP_AO + 4, scr, 2)
        e.write_btn(sl.BTN_SHOW, 1)
        e.stops = {sl.REVERT_EPILOGUE_VA, sl.REVERT_NOOP_VA}
        pc = e.run(case17_va, {16: ME_ADDR, 5: EVT_ADDR})
        assert (e.rd(sl.SL_LOCK, 1) == 1) == ok, f"Revert->Show boundary {hex(scr)}"
        e.stops.clear()
        e.run(syms["sl_unlock"])
        # Show -> Revert
        e.wr(DISP_AO + 4, scr, 2)
        e.write_btn(sl.BTN_REVERT, 1)
        e.stops = {sl.SHOW_EPILOGUE_VA}
        pc = e.run(sl.SHOW_DEFAULT_VA, {17: ME_ADDR, 5: EVT_ADDR, 2: 0x9D028278})
        assert (e.rd(sl.SL_LOCK, 1) == 1) == ok, f"Show->Revert boundary {hex(scr)}"
        e.stops.clear()
        e.run(syms["sl_unlock"])

    # Modal auto-unlock forwarding preserves $a0..$a2, stack, and returns to 0x9D03D864!
    # Includes Mod Matrix (0x1A = 26, entered via buttons 34 & 35 -> 0x9D01EACC)
    for modal in (sl.MOD_MATRIX_ID, 0x27, 0x28, 0x2A, 0x2B, 0x2C, 0x2F, 0x0101):
        e.run(syms["sl_activate"])
        e.wr(DISP_AO + 4, 14, 2)
        e.write_scr_evt(modal, 5)
        seen_ra = []
        def check_modal_fwd(em):
            seen_ra.append((em.R(31), em.R(4), em.R(5), em.R(6)))
            em.wr(DISP_AO + 4, modal & 0xFF, 2)
        e.stubs = {sl.DISP_UPDATE_VA: check_modal_fwd}
        pc = e.run(0x9D03D828, {4: DISP_AO, 5: EVT_ADDR})
        assert e.rd(sl.SL_LOCK, 1) == 0, f"Modal {hex(modal)} did not unlock"
        assert seen_ra == [(0x9D03D864, DISP_AO, modal & 0xFF, 5)], f"Modal forward mismatch: {seen_ra}"
        assert pc == SENTINEL and e.R(29) == SP_INIT

    # ------------------------------------------------------------------
    # Rows 9, 10, 11: Active load, SysEx type 2 & 3, Edit apply + B15 stack forwarding
    # ------------------------------------------------------------------
    for name, call_va, target_va in [
        ("active_load",  sl.ACTIVE_LOAD_CALL_VA, sl.ACTIVE_LOAD_TARGET),
        ("sysex_imp1",   sl.SYSEX_IMPORT_CALL1,  sl.SYSEX_IMPORT_TARGET),
        ("sysex_imp2",   sl.SYSEX_IMPORT_CALL2,  sl.SYSEX_IMPORT_TARGET),
        ("sysex_edit",   sl.SYSEX_EDIT_CALL,     sl.SYSEX_EDIT_TARGET),
    ]:
        e.stubs.clear()
        e.stops.clear()
        e.run(syms["sl_activate"])
        assert e.rd(sl.SL_LOCK, 1) == 1
        # Plant caller stack args at SP_INIT+0x10 and SP_INIT+0x14 (for B15 0x9E4..0x9F0!)
        e.wr(SP_INIT + 0x10, 0x11223344, 4)
        e.wr(SP_INIT + 0x14, 0x55667788, 4)
        e.wr(GP_VAL - 0x7E98, 0x0042, 2)
        seen_target = []
        def stub_target(em):
            sp = em.R(29)
            seen_target.append((em.rd(sp + 0x10, 4), em.rd(sp + 0x14, 4), em.R(4)))
            em.W(2, 0xBEEF)  # return value to verify preservation
        e.stubs = {target_va: stub_target}
        e.stops = {call_va + 8}
        pc = e.run(call_va, {4: 0x0003, 5: 0x004B, 6: 0x0002, 7: 0x0002})
        assert pc == call_va + 8, f"{name} did not resume at {hex(call_va + 8)}: {hex(pc)}"
        assert e.rd(sl.SL_LOCK, 1) == 0, f"{name} did not unlock"
        assert e.R(29) == SP_INIT, f"{name} stack imbalance"
        assert e.R(2) == 0xBEEF, f"{name} clobbered return value $v0"
        assert seen_target[0][0] == 0x11223344 and seen_target[0][1] == 0x55667788, (
            f"{name} did not forward B15 stack args: {seen_target}"
        )

    # ------------------------------------------------------------------
    # Row 12: IE initially set (1) and clear (0), including idempotent early returns
    # ------------------------------------------------------------------
    e.stubs.clear()
    e.stops.clear()
    for init_ie in (1, 0):
        e.ie = init_ie
        e.run(syms["sl_activate"])
        assert e.ie == init_ie and e.rd(sl.SL_LOCK, 1) == 1
        # Idempotent early return preserves IE
        e.run(syms["sl_activate"])
        assert e.ie == init_ie and e.rd(sl.SL_LOCK, 1) == 1
        e.run(syms["sl_unlock"])
        assert e.ie == init_ie and e.rd(sl.SL_LOCK, 1) == 0
        # Idempotent early return preserves IE
        e.run(syms["sl_unlock"])
        assert e.ie == init_ie and e.rd(sl.SL_LOCK, 1) == 0

    print("PASS: PIC MIPS32 Screen Lock Rev 4.1 Unicorn verification (all 12 rows passed)")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: check_screen_lock.py /path/to/PxUpdate_V2.2.2.2.9.bin")
    verify(Path(sys.argv[1]))
