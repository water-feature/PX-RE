"""MIPS32 (LE) helper generator for Prophet X Screen Lock (OS 2.2.2.2.9, Rev 4.1).

Memory layout (inside reclaimed PIC flash and DINIT-zeroed feature RAM):
  - Flash: [0x9D001A00, 0x9D002000) (1,536-byte budget; code + 39-byte group table)
  - RAM  : 0x80058280 (SL_LOCK, 1 B)          -- zeroed on boot by DINIT
           0x80058281 (SL_SOFT_NAV, 1 B)      -- zeroed on boot by DINIT
           0x80058282 (SL_SAVED_REV_PER, 2 B) -- saved LED 38 period (+0xE)
           0x80058284 (SL_SAVED_SHOW_PER, 2 B)-- saved LED 9 period (+0xE)

All 14 hook sites are verified against factory 2.2.2.0.0 and 2.2.2.2.8 PIC bytes.
"""

import struct

from waveform_pic import (
    MipsAsm,
    ZERO, V0, V1, A0, A1, A2, A3,
    T0, T1, T2, T3, S0, S1, SP, RA,
    NOP, LUI, ADDIU, ANDI, SLTIU, ADDU, SLL,
    LBU, LHU, LW, SB, SH, SW,
    JMP, JAL, JR, DI, EI,
)

BASE = 0x9D000000
EHB = lambda: 0x000000C0  # MIPS32r2 sll $zero, $zero, 3 (execution hazard barrier)

# Feature RAM (inside 0x80058000..0x80058400 DINIT zero-fill block)
SL_RAM_BASE       = 0x80058280
SL_LOCK           = SL_RAM_BASE + 0   # uint8_t: 0 = unlocked, 1 = locked
SL_SOFT_NAV       = SL_RAM_BASE + 1   # uint8_t: 1 during locked Soft Button 12..15 press
SL_SAVED_REV_PER  = SL_RAM_BASE + 2   # uint16_t: saved LED 38 +0xE period
SL_SAVED_SHOW_PER = SL_RAM_BASE + 4   # uint16_t: saved LED 9 +0xE period

# Code + table placement in reclaimed PIC flash (waveform ends at 0x9D0019A8)
SL_CODE_VA  = 0x9D001A00
SL_CODE_MAX = 0x9D002000

# Button & LED IDs (verified in factory 2.2.2.0.0 PIC image)
BTN_REVERT = 51       # 0x33
BTN_SHOW   = 17       # 0x11
LED_REVERT = 38       # 0x26
LED_SHOW   = 9
LED_TABLE_BASE = 0x80007544
LED_REC_SIZE   = 20
LED_REV_REC    = LED_TABLE_BASE + LED_REC_SIZE * LED_REVERT  # 0x8000783C
LED_SHOW_REC   = LED_TABLE_BASE + LED_REC_SIZE * LED_SHOW    # 0x800075F8

# Edit domain: unsigned screen IDs 1..38 (inclusive), excluding modal Mod Matrix (0x1A = 26)
EDIT_MIN     = 1
EDIT_MAX     = 38
MOD_MATRIX_ID = 0x1A  # 26: modal state 0x9D01EACC (entered by Mod Matrix buttons 34 & 35)

# 39-byte soft-button section group table (indexed 0..38; 0 = no cross-page nav)
GROUP_TABLE = bytes([
    0,              # 0: invalid
    0,              # 1: Program
    0,              # 2: single page
    1, 1, 1,        # 3-5
    2, 2, 2, 2,     # 6-9
    3, 3, 3,        # 10-12
    4, 4, 4, 4,     # 13-16
    5, 5, 5,        # 17-19
    6, 6, 6,        # 20-22
    7, 7, 7,        # 23-25
    0, 0, 0, 0, 0,  # 26-30
    8, 8, 8, 8,     # 31-34
    9, 9, 9,        # 35-37
    0,              # 38: single page
])
assert len(GROUP_TABLE) == 39

# Verified stock PIC addresses (untouched by 2.2.2.2.8 patches)
NORMAL_STATE_VA      = 0x9D029118

DISP_GATE_CALL_VA    = 0x9D03D85C  # jal 0x9D03CE4C (delay slot: lhu $a2, 6($s0))
DISP_UPDATE_VA       = 0x9D03CE4C
DISP_EPILOGUE_VA     = 0x9D03D95C

SET_LED_VA           = 0x9D07C900  # beql $a1, $zero, 0x9D07C9F8; sll $a1, $a0, 2
SET_LED_CONT_VA      = 0x9D07C908
SET_LED_OFF_VA       = 0x9D07C9F8

BLINK_LED_VA         = 0x9D07CAEC  # beqz $a2, 0x9D07CB6C; move $t1, $a0
BLINK_LED_CONT_VA    = 0x9D07CAF4
BLINK_LED_ZERO_VA    = 0x9D07CB6C

REVERT_CASE17_PTR_VA = 0x9D020598
REVERT_NOOP_VA       = 0x9D0206DC
REVERT_EPILOGUE_VA   = 0x9D0206E0

SHOW_DEFAULT_VA      = 0x9D028278
SHOW_EPILOGUE_VA     = 0x9D0276C8

NORMAL_REVERT_VA     = 0x9D02B8B8
NORMAL_REVERT_CONT   = 0x9D02B8C0
NORMAL_SHOW_VA       = 0x9D02B0EC
NORMAL_SHOW_CONT     = 0x9D02B0F4
NORMAL_RET_ZERO_VA   = 0x9D029370

NORMAL_SIG4_VA       = 0x9D0291EC
NORMAL_SIG4_CONT     = 0x9D0291F4
NORMAL_EPILOGUE1_VA  = 0x9D0291E4
NORMAL_EPILOGUE2_VA  = 0x9D02938C

ACTIVE_LOAD_CALL_VA  = 0x9D041E18  # jal 0x9D041DB0; nop
ACTIVE_LOAD_TARGET   = 0x9D041DB0

SYSEX_IMPORT_CALL1   = 0x9D078244  # jal 0x9D0744CC; lhu $a0, -0x7e98($gp)
SYSEX_IMPORT_CALL2   = 0x9D0783B0  # jal 0x9D0744CC; lhu $a0, -0x7e98($gp)
SYSEX_IMPORT_TARGET  = 0x9D0744CC

SYSEX_EDIT_CALL      = 0x9D0231A4  # jal 0x9D046E4C; nop
SYSEX_EDIT_TARGET    = 0x9D046E4C


def _hi_lo(addr):
    hi = ((addr + 0x8000) >> 16) & 0xFFFF
    lo = addr & 0xFFFF
    return hi, lo


def _emit_lbu_abs(a, dst, tmp, addr):
    hi, lo = _hi_lo(addr)
    a.emit(LUI(tmp, hi))
    a.emit(LBU(dst, lo, tmp))


def _emit_lhu_abs(a, dst, tmp, addr):
    hi, lo = _hi_lo(addr)
    a.emit(LUI(tmp, hi))
    a.emit(LHU(dst, lo, tmp))


def _emit_sb_abs(a, src, tmp, addr):
    hi, lo = _hi_lo(addr)
    a.emit(LUI(tmp, hi))
    a.emit(SB(src, lo, tmp))


def _emit_sh_abs(a, src, tmp, addr):
    hi, lo = _hi_lo(addr)
    a.emit(LUI(tmp, hi))
    a.emit(SH(src, lo, tmp))


def build_screen_lock_code(base_va=SL_CODE_VA):
    """Assemble group table + all Screen Lock helpers into one contiguous block."""
    # Place 39-byte group table (padded to 40 bytes = 4-byte aligned) at base_va
    table_va = base_va
    table_padded = GROUP_TABLE + b"\x00"
    code_start = base_va + len(table_padded)

    a = MipsAsm(code_start)
    here = lambda: a.base_va + len(a.items) * 4
    syms = {"sl_group_table": table_va}

    nhi, nlo = _hi_lo(NORMAL_STATE_VA)

    # -------------------------------------------------------------------------
    # sl_unlock(): 40-byte o32 frame (0..15 outgoing args; 16..28 $a0..$a3;
    # 32 $ra; 36 saved CP0 Status from DI).
    # Idempotent: DI/EHB before testing SL_LOCK; if already 0, restores IE and
    # returns without touching LEDs or saved periods.
    # Preserves $a0..$a3, $s*, $ra, and original IE state.
    # -------------------------------------------------------------------------
    syms["sl_unlock"] = a.here = here()
    a.emit(ADDIU(SP, SP, -40))
    a.emit(SW(A0, 16, SP))
    a.emit(SW(A1, 20, SP))
    a.emit(SW(A2, 24, SP))
    a.emit(SW(A3, 28, SP))
    a.emit(SW(RA, 32, SP))
    a.emit(DI(V0))
    a.emit(EHB())
    a.emit(SW(V0, 36, SP))
    _emit_lbu_abs(a, V1, V0, SL_LOCK)
    a.beq(V1, ZERO, "unlock_restore_ie")
    a.emit(NOP())
    # Clear lock and soft-nav flags BEFORE turning LEDs off
    _emit_sb_abs(a, ZERO, V0, SL_LOCK)
    _emit_sb_abs(a, ZERO, V0, SL_SOFT_NAV)
    # Turn both protected LEDs OFF
    a.emit(ADDIU(A0, ZERO, LED_REVERT))
    a.emit(JAL(SET_LED_VA))
    a.emit(ADDIU(A1, ZERO, 0))
    a.emit(ADDIU(A0, ZERO, LED_SHOW))
    a.emit(JAL(SET_LED_VA))
    a.emit(ADDIU(A1, ZERO, 0))
    # Restore saved periods into LED records (+0xE)
    _emit_lhu_abs(a, V1, V0, SL_SAVED_REV_PER)
    _emit_sh_abs(a, V1, V0, LED_REV_REC + 0xE)
    _emit_lhu_abs(a, V1, V0, SL_SAVED_SHOW_PER)
    _emit_sh_abs(a, V1, V0, LED_SHOW_REC + 0xE)
    a.label("unlock_restore_ie")
    a.emit(LW(V0, 36, SP))
    a.emit(ANDI(V0, V0, 1))
    a.beq(V0, ZERO, "unlock_no_ei")
    a.emit(NOP())
    a.emit(EI())
    a.emit(EHB())
    a.label("unlock_no_ei")
    a.emit(LW(A0, 16, SP))
    a.emit(LW(A1, 20, SP))
    a.emit(LW(A2, 24, SP))
    a.emit(LW(A3, 28, SP))
    a.emit(LW(RA, 32, SP))
    a.emit(JR(RA))
    a.emit(ADDIU(SP, SP, 40))

    # -------------------------------------------------------------------------
    # sl_activate(): 24-byte o32 frame (0..15 outgoing args; 16 saved IE; 20 $ra).
    # Idempotent: DI/EHB before testing SL_LOCK; if already 1, restores IE and
    # returns without touching timers, LEDs, or saved periods.
    # Cancels active blinks via stock BlinkLED(id, 0, 0) when +0xA != 0, saves
    # resulting +0xE periods, forces both +0xE to 1, sets SL_LOCK = 1, lights
    # both LEDs solid ON.
    # -------------------------------------------------------------------------
    syms["sl_activate"] = here()
    a.emit(ADDIU(SP, SP, -24))
    a.emit(SW(RA, 20, SP))
    a.emit(DI(V0))
    a.emit(EHB())
    a.emit(SW(V0, 16, SP))
    _emit_lbu_abs(a, V1, V0, SL_LOCK)
    a.bne(V1, ZERO, "act_restore_ie")
    a.emit(NOP())
    # Cancel active blink on LED 38 if +0xA != 0 (before setting SL_LOCK)
    _emit_lhu_abs(a, V1, V0, LED_REV_REC + 0xA)
    a.beq(V1, ZERO, "act_rev_clean")
    a.emit(NOP())
    a.emit(ADDIU(A0, ZERO, LED_REVERT))
    a.emit(ADDIU(A1, ZERO, 0))
    a.emit(JAL(BLINK_LED_VA))
    a.emit(ADDIU(A2, ZERO, 0))
    a.label("act_rev_clean")
    # Cancel active blink on LED 9 if +0xA != 0 (before setting SL_LOCK)
    _emit_lhu_abs(a, V1, V0, LED_SHOW_REC + 0xA)
    a.beq(V1, ZERO, "act_show_clean")
    a.emit(NOP())
    a.emit(ADDIU(A0, ZERO, LED_SHOW))
    a.emit(ADDIU(A1, ZERO, 0))
    a.emit(JAL(BLINK_LED_VA))
    a.emit(ADDIU(A2, ZERO, 0))
    a.label("act_show_clean")
    # Save resulting +0xE periods, then force both to 1
    _emit_lhu_abs(a, V1, V0, LED_REV_REC + 0xE)
    _emit_sh_abs(a, V1, V0, SL_SAVED_REV_PER)
    _emit_lhu_abs(a, V1, V0, LED_SHOW_REC + 0xE)
    _emit_sh_abs(a, V1, V0, SL_SAVED_SHOW_PER)
    a.emit(ADDIU(V1, ZERO, 1))
    _emit_sh_abs(a, V1, V0, LED_REV_REC + 0xE)
    _emit_sh_abs(a, V1, V0, LED_SHOW_REC + 0xE)
    # Set SL_LOCK = 1, clear SL_SOFT_NAV = 0, light both LEDs solid ON
    _emit_sb_abs(a, V1, V0, SL_LOCK)
    _emit_sb_abs(a, ZERO, V0, SL_SOFT_NAV)
    a.emit(ADDIU(A0, ZERO, LED_REVERT))
    a.emit(JAL(SET_LED_VA))
    a.emit(ADDIU(A1, ZERO, 1))
    a.emit(ADDIU(A0, ZERO, LED_SHOW))
    a.emit(JAL(SET_LED_VA))
    a.emit(ADDIU(A1, ZERO, 1))
    a.label("act_restore_ie")
    a.emit(LW(V0, 16, SP))
    a.emit(ANDI(V0, V0, 1))
    a.beq(V0, ZERO, "act_no_ei")
    a.emit(NOP())
    a.emit(EI())
    a.emit(EHB())
    a.label("act_no_ei")
    a.emit(LW(RA, 20, SP))
    a.emit(JR(RA))
    a.emit(ADDIU(SP, SP, 24))

    # -------------------------------------------------------------------------
    # sl_display_gate: Hook 1 at 0x9D03D85C (replaces jal 0x9D03CE4C; delay
    # slot lhu $a2, 6($s0) executes before entry).
    # $s0 = evt, $s1 = disp_ao, $a0 = disp_ao, $a1 = low byte ID, $a2 = param,
    # $ra = 0x9D03D864.
    # -------------------------------------------------------------------------
    syms["sl_display_gate"] = here()
    _emit_lbu_abs(a, T0, T1, SL_LOCK)
    a.beq(T0, ZERO, "disp_forward")
    a.emit(NOP())
    # Read full 16-bit destination ID (evt+4) and current ID (disp_ao+4)
    a.emit(LHU(T2, 4, S0))
    a.emit(LHU(T3, 4, S1))
    # Edit domain check: 1 <= dest <= 38 and 1 <= cur <= 38, excluding modal 0x1A (Mod Matrix)
    a.emit(ADDIU(T0, T2, -EDIT_MIN))
    a.emit(SLTIU(T0, T0, EDIT_MAX))
    a.beq(T0, ZERO, "disp_modal_unlock")
    a.emit(ADDIU(T0, T3, -EDIT_MIN))
    a.emit(SLTIU(T0, T0, EDIT_MAX))
    a.beq(T0, ZERO, "disp_modal_unlock")
    a.emit(ADDIU(T0, ZERO, MOD_MATRIX_ID))
    a.beq(T2, T0, "disp_modal_unlock")
    a.emit(NOP())
    a.beq(T3, T0, "disp_modal_unlock")
    a.emit(NOP())
    # Within edit domain: equal IDs always forward (same-page redraw)
    a.beq(T2, T3, "disp_forward")
    a.emit(NOP())
    # Cross-page: require SL_SOFT_NAV != 0 and matching nonzero group
    _emit_lbu_abs(a, T0, T1, SL_SOFT_NAV)
    a.beq(T0, ZERO, "disp_suppress")
    a.emit(NOP())
    thi, tlo = _hi_lo(table_va)
    a.emit(LUI(T1, thi))
    a.emit(ADDIU(T1, T1, tlo))
    a.emit(ADDU(T0, T1, T2))
    a.emit(LBU(T2, 0, T0))        # group[dest]
    a.beq(T2, ZERO, "disp_suppress")
    a.emit(ADDU(T0, T1, T3))
    a.emit(LBU(T3, 0, T0))        # group[cur]
    a.beq(T2, T3, "disp_forward")
    a.emit(NOP())
    a.label("disp_suppress")
    a.emit(JMP(DISP_EPILOGUE_VA))
    a.emit(ADDIU(V0, ZERO, 0))    # Q_RET_HANDLED = 0
    a.label("disp_modal_unlock")
    # Separate 24-byte o32 frame preserving $ra = 0x9D03D864 across sl_unlock
    a.emit(ADDIU(SP, SP, -24))
    a.emit(SW(RA, 20, SP))
    a.emit(JAL(syms["sl_unlock"]))
    a.emit(NOP())
    a.emit(LW(RA, 20, SP))
    a.emit(ADDIU(SP, SP, 24))
    a.label("disp_forward")
    a.emit(JMP(DISP_UPDATE_VA))
    a.emit(NOP())

    # -------------------------------------------------------------------------
    # sl_set_led($a0=led_id, $a1=state): Hook 2 at 0x9D07C900.
    # Uses ONLY $v0/$v1 as scratch (callers such as 0x7CB94 keep $t1-$t3 live!).
    # While locked, permits ONLY state == 1 on LED 38 and LED 9.
    # Reproduces displaced beql $a1, $zero, 0x9D07C9F8; sll $a1, $a0, 2.
    # -------------------------------------------------------------------------
    syms["sl_set_led"] = here()
    a.emit(ADDIU(V0, ZERO, 1))
    a.beq(A1, V0, "led_nonzero")
    a.emit(NOP())
    _emit_lbu_abs(a, V1, V0, SL_LOCK)
    a.beq(V1, ZERO, "led_check_zero")
    a.emit(NOP())
    a.emit(ADDIU(V0, ZERO, LED_REVERT))
    a.beq(A0, V0, "led_block")
    a.emit(ADDIU(V0, ZERO, LED_SHOW))
    a.bne(A0, V0, "led_check_zero")
    a.emit(NOP())
    a.label("led_block")
    a.emit(JR(RA))
    a.emit(NOP())
    a.label("led_check_zero")
    a.beq(A1, ZERO, "led_zero")
    a.emit(NOP())
    a.label("led_nonzero")
    a.emit(JMP(SET_LED_CONT_VA))
    a.emit(NOP())
    a.label("led_zero")
    a.emit(JMP(SET_LED_OFF_VA))
    a.emit(SLL(A1, A0, 2))

    # -------------------------------------------------------------------------
    # sl_blink_led($a0=led_id, $a1, $a2=count): Hook 3 at 0x9D07CAEC.
    # Uses ONLY $v0/$v1 as scratch. Rejects ALL requests for LED 38 & 9 while
    # locked. Replays displaced move $t1, $a0 on both paths.
    # -------------------------------------------------------------------------
    syms["sl_blink_led"] = here()
    _emit_lbu_abs(a, V1, V0, SL_LOCK)
    a.beq(V1, ZERO, "blink_allow")
    a.emit(NOP())
    a.emit(ADDIU(V0, ZERO, LED_REVERT))
    a.beq(A0, V0, "blink_block")
    a.emit(ADDIU(V0, ZERO, LED_SHOW))
    a.bne(A0, V0, "blink_allow")
    a.emit(NOP())
    a.label("blink_block")
    a.emit(JR(RA))
    a.emit(NOP())
    a.label("blink_allow")
    a.beq(A2, ZERO, "blink_zero")
    a.emit(ADDU(T1, A0, ZERO))    # displaced move $t1, $a0 (executes on both paths)
    a.emit(JMP(BLINK_LED_CONT_VA))
    a.emit(NOP())
    a.label("blink_zero")
    a.emit(JMP(BLINK_LED_ZERO_VA))
    a.emit(NOP())

    # -------------------------------------------------------------------------
    # sl_revert_show_combo: Hook 4 at 0x9D020598 (Revert state case 17).
    # $s0 = me, $a1 = evt. Checks action == 1 and full 16-bit screen ID 1..38.
    # -------------------------------------------------------------------------
    syms["sl_revert_show_combo"] = here()
    a.emit(LBU(V0, 5, A1))
    a.emit(ADDIU(V1, ZERO, 1))
    a.bne(V0, V1, "rev_show_noop")
    a.emit(LHU(V0, 0x1B8, S0))
    a.emit(ADDIU(V0, V0, -EDIT_MIN))
    a.emit(SLTIU(V1, V0, EDIT_MAX))
    a.bne(V1, ZERO, "rev_show_press")
    a.emit(NOP())
    a.label("rev_show_noop")
    a.emit(JMP(REVERT_NOOP_VA))
    a.emit(NOP())
    a.label("rev_show_press")
    a.emit(JAL(syms["sl_activate"]))
    a.emit(NOP())
    a.emit(LUI(V0, nhi))
    a.emit(ADDIU(V0, V0, nlo))
    a.emit(SW(V0, 0, S0))
    a.emit(JMP(REVERT_EPILOGUE_VA))
    a.emit(ADDIU(V0, ZERO, 2))    # Q_RET_TRAN

    # -------------------------------------------------------------------------
    # sl_show_revert_combo: Hook 5 at 0x9D028278 (Show state default).
    # $s1 = me, $a1 = evt. Reads btn ID from evt+4 directly (not $v0), checks
    # btn == 51, action == 1, and full 16-bit screen ID 1..38.
    # -------------------------------------------------------------------------
    syms["sl_show_revert_combo"] = here()
    a.emit(LBU(V0, 4, A1))
    a.emit(ADDIU(V1, ZERO, BTN_REVERT))
    a.bne(V0, V1, "show_rev_noop")
    a.emit(LBU(V0, 5, A1))
    a.emit(ADDIU(V1, ZERO, 1))
    a.bne(V0, V1, "show_rev_noop")
    a.emit(LHU(V0, 0x1B8, S1))
    a.emit(ADDIU(V0, V0, -EDIT_MIN))
    a.emit(SLTIU(V1, V0, EDIT_MAX))
    a.bne(V1, ZERO, "show_rev_press")
    a.emit(NOP())
    a.label("show_rev_noop")
    a.emit(JMP(SHOW_EPILOGUE_VA))
    a.emit(ADDIU(V0, ZERO, 0))
    a.label("show_rev_press")
    a.emit(JAL(syms["sl_activate"]))
    a.emit(NOP())
    a.emit(LUI(V0, nhi))
    a.emit(ADDIU(V0, V0, nlo))
    a.emit(SW(V0, 0, S1))
    a.emit(JMP(SHOW_EPILOGUE_VA))
    a.emit(ADDIU(V0, ZERO, 2))    # Q_RET_TRAN

    # -------------------------------------------------------------------------
    # sl_normal_revert / sl_normal_show: Hooks 6 & 7 at 0x9D02B8B8 / 0x9D02B0EC.
    # Locked press (action == 1) unlocks and returns 0 via 0x9D029370.
    # -------------------------------------------------------------------------
    syms["sl_normal_revert"] = here()
    a.emit(LBU(V1, 5, A1))
    a.emit(ADDIU(V0, ZERO, 1))
    a.bne(V1, V0, "norm_rev_cont")
    a.emit(NOP())
    _emit_lbu_abs(a, T0, T1, SL_LOCK)
    a.beq(T0, ZERO, "norm_rev_cont")
    a.emit(NOP())
    a.emit(JAL(syms["sl_unlock"]))
    a.emit(NOP())
    a.emit(JMP(NORMAL_RET_ZERO_VA))
    a.emit(ADDIU(V0, ZERO, 0))
    a.label("norm_rev_cont")
    a.emit(JMP(NORMAL_REVERT_CONT))
    a.emit(NOP())

    syms["sl_normal_show"] = here()
    a.emit(LBU(V1, 5, A1))
    a.emit(ADDIU(V0, ZERO, 1))
    a.bne(V1, V0, "norm_show_cont")
    a.emit(NOP())
    _emit_lbu_abs(a, T0, T1, SL_LOCK)
    a.beq(T0, ZERO, "norm_show_cont")
    a.emit(NOP())
    a.emit(JAL(syms["sl_unlock"]))
    a.emit(NOP())
    a.emit(JMP(NORMAL_RET_ZERO_VA))
    a.emit(ADDIU(V0, ZERO, 0))
    a.label("norm_show_cont")
    a.emit(JMP(NORMAL_SHOW_CONT))
    a.emit(NOP())

    # -------------------------------------------------------------------------
    # sl_sig4_dispatch: Hook 8 at 0x9D0291EC (Normal state sig 4).
    # Sets SL_SOFT_NAV = 1 ONLY for locked press (action == 1) of IDs 12..15.
    # Reproduces both displaced instructions (lbu $v0, 4($a1); sltiu $v1, $v0, 0x35).
    # -------------------------------------------------------------------------
    syms["sl_sig4_dispatch"] = here()
    a.emit(LBU(V0, 4, A1))
    _emit_sb_abs(a, ZERO, T1, SL_SOFT_NAV)
    _emit_lbu_abs(a, T0, T1, SL_LOCK)
    a.beq(T0, ZERO, "sig4_done")
    a.emit(ADDIU(T0, V0, -12))
    a.emit(SLTIU(T0, T0, 4))
    a.beq(T0, ZERO, "sig4_done")
    a.emit(LBU(T2, 5, A1))
    a.emit(ADDIU(T0, ZERO, 1))
    a.bne(T2, T0, "sig4_done")
    a.emit(NOP())
    _emit_sb_abs(a, T0, T1, SL_SOFT_NAV)
    a.label("sig4_done")
    a.emit(JMP(NORMAL_SIG4_CONT))
    a.emit(SLTIU(V1, V0, 0x35))

    # -------------------------------------------------------------------------
    # sl_clear_soft_nav_ret: Hooks 9 & 10 at 0x9D0291E4 & 0x9D02938C.
    # Delay slot of the jump already executed addiu $sp, $sp, 0x38.
    # Clears SL_SOFT_NAV without modifying $v0.
    # -------------------------------------------------------------------------
    syms["sl_clear_soft_nav_ret"] = here()
    _emit_sb_abs(a, ZERO, T1, SL_SOFT_NAV)
    a.emit(JR(RA))
    a.emit(NOP())

    # -------------------------------------------------------------------------
    # Call wrappers (Hooks 11-14): 32-byte o32 frame:
    #   0..15: outgoing argument area
    #   16($sp), 20($sp): forwarded caller stack words from incoming +0x10/+0x14
    #                     (32+16 = 48($sp), 32+20 = 52($sp)) for B15 entries
    #   24($sp): saved $v0 (return value across sl_unlock)
    #   28($sp): saved $ra
    # -------------------------------------------------------------------------
    def emit_post_unlock_wrapper(name, target_va):
        syms[name] = here()
        a.emit(ADDIU(SP, SP, -32))
        a.emit(SW(RA, 28, SP))
        a.emit(LW(T0, 48, SP))
        a.emit(LW(T1, 52, SP))
        a.emit(SW(T0, 16, SP))
        a.emit(SW(T1, 20, SP))
        a.emit(JAL(target_va))
        a.emit(NOP())
        a.emit(SW(V0, 24, SP))
        a.emit(JAL(syms["sl_unlock"]))
        a.emit(NOP())
        a.emit(LW(V0, 24, SP))
        a.emit(LW(RA, 28, SP))
        a.emit(JR(RA))
        a.emit(ADDIU(SP, SP, 32))

    emit_post_unlock_wrapper("sl_active_load_wrap", ACTIVE_LOAD_TARGET)
    emit_post_unlock_wrapper("sl_sysex_import_wrap", SYSEX_IMPORT_TARGET)
    emit_post_unlock_wrapper("sl_sysex_edit_wrap", SYSEX_EDIT_TARGET)

    _, code = a.build()
    blob = table_padded + code
    assert base_va + len(blob) <= SL_CODE_MAX, (
        f"Screen Lock budget exceeded: {len(blob)} > {SL_CODE_MAX - base_va} bytes"
    )
    return base_va, blob, syms


def build_all_pic_patches(pic_bytes):
    """Return ({va: bytes}, syms) for Screen Lock block + all 14 guarded hooks."""
    def guard(va, expected_words, label):
        off = va - BASE
        actual = struct.unpack_from(f"<{len(expected_words)}I", pic_bytes, off)
        assert actual == expected_words, (
            f"Screen Lock guard failed at {label} ({hex(va)}): "
            f"expected {[hex(x) for x in expected_words]}, got {[hex(x) for x in actual]}"
        )

    # Verify all 14 hook sites (plus audited delay slots for sites 1 & 11)
    guard(DISP_GATE_CALL_VA,    (0x0F40F393, 0x96060006), "Display gate + delay slot")
    guard(SET_LED_VA,           (0x50A0003D, 0x00042880), "SetLED")
    guard(BLINK_LED_VA,         (0x10C0001F, 0x00804821), "BlinkLED")
    guard(REVERT_CASE17_PTR_VA, (REVERT_NOOP_VA,),        "Revert case 17 ptr")
    guard(SHOW_DEFAULT_VA,      (0x0B409DB2, 0x00001021), "Show default btn")
    guard(NORMAL_REVERT_VA,     (0x90A30005, 0x24020001), "Normal Revert")
    guard(NORMAL_SHOW_VA,       (0x90A30005, 0x24020001), "Normal Show")
    guard(NORMAL_SIG4_VA,       (0x90A20004, 0x2C430035), "Normal sig 4")
    guard(NORMAL_EPILOGUE1_VA,  (0x03E00008, 0x27BD0038), "Normal epilogue 1")
    guard(NORMAL_EPILOGUE2_VA,  (0x03E00008, 0x27BD0038), "Normal epilogue 2")
    guard(ACTIVE_LOAD_CALL_VA,  (0x0F41076C, 0x00000000), "Active load + delay slot")
    guard(SYSEX_IMPORT_CALL1,   (0x0F41D133, 0x97848168), "SysEx import 1 + delay slot")
    guard(SYSEX_IMPORT_CALL2,   (0x0F41D133, 0x97848168), "SysEx import 2 + delay slot")
    guard(SYSEX_EDIT_CALL,      (0x0F411B93, 0x00000000), "SysEx edit apply + delay slot")

    blob_va, blob_bytes, syms = build_screen_lock_code(SL_CODE_VA)

    patches = {
        blob_va:              blob_bytes,
        DISP_GATE_CALL_VA:    struct.pack("<I",  JAL(syms["sl_display_gate"])),
        SET_LED_VA:           struct.pack("<II", JMP(syms["sl_set_led"]), NOP()),
        BLINK_LED_VA:         struct.pack("<II", JMP(syms["sl_blink_led"]), NOP()),
        REVERT_CASE17_PTR_VA: struct.pack("<I",  syms["sl_revert_show_combo"]),
        SHOW_DEFAULT_VA:      struct.pack("<II", JMP(syms["sl_show_revert_combo"]), NOP()),
        NORMAL_REVERT_VA:     struct.pack("<II", JMP(syms["sl_normal_revert"]), NOP()),
        NORMAL_SHOW_VA:       struct.pack("<II", JMP(syms["sl_normal_show"]), NOP()),
        NORMAL_SIG4_VA:       struct.pack("<II", JMP(syms["sl_sig4_dispatch"]), NOP()),
        NORMAL_EPILOGUE1_VA:  struct.pack("<II", JMP(syms["sl_clear_soft_nav_ret"]), 0x27BD0038),
        NORMAL_EPILOGUE2_VA:  struct.pack("<II", JMP(syms["sl_clear_soft_nav_ret"]), 0x27BD0038),
        ACTIVE_LOAD_CALL_VA:  struct.pack("<I",  JAL(syms["sl_active_load_wrap"])),
        SYSEX_IMPORT_CALL1:   struct.pack("<I",  JAL(syms["sl_sysex_import_wrap"])),
        SYSEX_IMPORT_CALL2:   struct.pack("<I",  JAL(syms["sl_sysex_import_wrap"])),
        SYSEX_EDIT_CALL:      struct.pack("<I",  JAL(syms["sl_sysex_edit_wrap"])),
    }
    return patches, syms


if __name__ == "__main__":
    va, blob, syms = build_screen_lock_code()
    print(f"Screen Lock PIC block @ {hex(va)}..{hex(va + len(blob))} ({len(blob)} / {SL_CODE_MAX - va} bytes)")
    for k, v in syms.items():
        print(f"  {k:24s}: {hex(v)}")
