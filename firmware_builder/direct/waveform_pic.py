"""MIPS32 (LE) helper generator for Prophet X OLED Sample Waveform Display (v2).

Targets reclaimed PIC flash [0x9D001480, 0x9D019438) and feature RAM
0x80058000 (1 KiB reserved, 637 bytes used):

  0x80058000..0x800581EF : uint16_t front[4][62]  (4 slots x 124 bytes = 496 B)
  0x800581F0..0x8005826B : uint16_t back[62]      (124 bytes)
  0x8005826C             : uint32_t front_valid   (bit per slot: 0..3)
  0x80058270             : uint32_t back_mask_lo  (bits 0..31)
  0x80058274             : uint32_t back_mask_hi  (bits 32..61; full = 0x3FFFFFFF)
  0x80058278             : uint8_t  back_slot     (0..3 or 0xFF = closed)
  0x80058279             : uint8_t  back_seq
  0x8005827A             : uint8_t  back_csum     (running XOR of 124 data bytes)
  0x8005827B             : uint8_t  redraw_pending
  0x8005827C             : uint8_t  back_open

Verified PIC firmware addresses (identical in 2.2.2.0.0 and 2.2.2.2.2):
  - QNX message reader call : 0x9D051180 (jal 0x9D075D10) inside ISR 0x9D050F3C
  - Displayed instrument    : *(uint16_t*)0x80052E1E  (0 = Inst 1, 1 = Inst 2)
  - Displayed layer         : (*(uint16_t*)0x80052E5C == 1) ? 1 : 0  (0 = A, 1 = B)
  - Slot encoding           : (layer << 1) | (inst & 1)  -> 0..3
  - FillRect(x1,y1,x2,y2)   : 0x9D067A2C
  - DrawLine(x1,y1,x2,y2)   : 0x9D067AD0
  - Draw color globals      : *(u16*)(gp - 0x7DE8) = c, *(u32*)(gp - 0x7DF0) = c*0x01010101
  - Renderer tick hook      : 0x9D03AE24 (sets *(u16*)(s0 + 0xD8) = 1 if redraw_pending)
  - Renderer draw hook      : 0x9D03AE90 (before all stock overlays)
"""

import struct

WF_RAM_BASE    = 0x80058000
OFF_FRONT      = 0x000
OFF_BACK       = 0x1F0
OFF_VALID      = 0x26C
OFF_MASK_LO    = 0x270
OFF_MASK_HI    = 0x274
OFF_BACK_SLOT  = 0x278
OFF_BACK_SEQ   = 0x279
OFF_BACK_CSUM  = 0x27A
OFF_REDRAW     = 0x27B
OFF_BACK_OPEN  = 0x27C

PIC_INST_ADDR  = 0x80052E1E
PIC_LAYER_ADDR = 0x80052E5C
QNX_READ_VA    = 0x9D075D10
FILL_RECT_VA   = 0x9D067A2C
DRAW_LINE_VA   = 0x9D067AD0

# Hook sites (verified identical in 2.2.2.0.0 and 2.2.2.2.2)
HOOK_RX_VA     = 0x9D051180
HOOK_RX_NORM   = 0x9D051188
HOOK_RX_DRAIN  = 0x9D051228
HOOK_TICK_VA   = 0x9D03AE2C
HOOK_TICK_NEXT = 0x9D03AE40
HOOK_DRAW_VA   = 0x9D03AE90

# Register numbers
ZERO, AT, V0, V1 = 0, 1, 2, 3
A0, A1, A2, A3 = 4, 5, 6, 7
T0, T1, T2, T3, T4, T5, T6, T7 = 8, 9, 10, 11, 12, 13, 14, 15
S0, S1, S2, S3, S4, S5, S6, S7 = 16, 17, 18, 19, 20, 21, 22, 23
T8, T9 = 24, 25
GP, SP, FP, RA = 28, 29, 30, 31


def R(op, rs, rt, rd, shamt, funct):
    return (((op & 0x3F) << 26) | ((rs & 0x1F) << 21) | ((rt & 0x1F) << 16) |
            ((rd & 0x1F) << 11) | ((shamt & 0x1F) << 6) | (funct & 0x3F))


def I(op, rs, rt, imm):
    return (((op & 0x3F) << 26) | ((rs & 0x1F) << 21) | ((rt & 0x1F) << 16) |
            (imm & 0xFFFF))


def J(op, target_va):
    return ((op & 0x3F) << 26) | ((target_va >> 2) & 0x03FFFFFF)


NOP   = lambda: 0
LUI   = lambda rt, imm: I(0x0F, 0, rt, imm)
ORI   = lambda rt, rs, imm: I(0x0D, rs, rt, imm)
ANDI  = lambda rt, rs, imm: I(0x0C, rs, rt, imm)
XORI  = lambda rt, rs, imm: I(0x0E, rs, rt, imm)
ADDIU = lambda rt, rs, imm: I(0x09, rs, rt, imm)
SLTIU = lambda rt, rs, imm: I(0x0B, rs, rt, imm)
ADDU  = lambda rd, rs, rt: R(0, rs, rt, rd, 0, 0x21)
SUBU  = lambda rd, rs, rt: R(0, rs, rt, rd, 0, 0x23)
OR    = lambda rd, rs, rt: R(0, rs, rt, rd, 0, 0x25)
AND   = lambda rd, rs, rt: R(0, rs, rt, rd, 0, 0x24)
XOR   = lambda rd, rs, rt: R(0, rs, rt, rd, 0, 0x26)
NOR   = lambda rd, rs, rt: R(0, rs, rt, rd, 0, 0x27)
SRL   = lambda rd, rt, sa: R(0, 0, rt, rd, sa, 0x02)
SLL   = lambda rd, rt, sa: R(0, 0, rt, rd, sa, 0x00)
SLLV  = lambda rd, rt, rs: R(0, rs, rt, rd, 0, 0x04)
SRLV  = lambda rd, rt, rs: R(0, rs, rt, rd, 0, 0x06)
LW    = lambda rt, off, rs: I(0x23, rs, rt, off)
LHU   = lambda rt, off, rs: I(0x25, rs, rt, off)
LBU   = lambda rt, off, rs: I(0x24, rs, rt, off)
SW    = lambda rt, off, rs: I(0x2B, rs, rt, off)
SH    = lambda rt, off, rs: I(0x29, rs, rt, off)
SB    = lambda rt, off, rs: I(0x28, rs, rt, off)
JAL   = lambda va: J(0x03, va)
JMP   = lambda va: J(0x02, va)
JR    = lambda rs: R(0, rs, 0, 0, 0, 0x08)
# MIPS32r2 DI rt / EI (COP0 MFMC0: op=0x10, rs=0x0B, rd=0x0C, sc=0/1)
DI    = lambda rt: R(0x10, 0x0B, rt, 0x0C, 0x00, 0x00)
EI    = lambda rt=ZERO: R(0x10, 0x0B, rt, 0x0C, 0x00, 0x20)


class MipsAsm:
    """Tiny two-pass label assembler so branch offsets can never drift."""
    def __init__(self, base_va):
        self.base_va = base_va
        self.items = []
        self.labels = {}

    def label(self, name):
        self.labels[name] = len(self.items)

    def emit(self, word):
        self.items.append(("W", word))

    def beq(self, rs, rt, lbl):
        self.items.append(("B", 0x04, rs, rt, lbl))

    def bne(self, rs, rt, lbl):
        self.items.append(("B", 0x05, rs, rt, lbl))

    def build(self):
        out = []
        for idx, it in enumerate(self.items):
            if it[0] == "W":
                out.append(it[1])
            else:
                _, op, rs, rt, lbl = it
                rel = self.labels[lbl] - (idx + 1)
                assert -32768 <= rel <= 32767, f"Branch out of range: {lbl} ({rel})"
                out.append(I(op, rs, rt, rel))
        return self.base_va, b"".join(struct.pack("<I", w) for w in out)


def _emit_get_displayed_slot(a, dst_reg, tmp1, tmp2):
    """dst_reg = ((*(u16*)0x80052E5C == 1) << 1) | (*(u16*)0x80052E1E & 1)."""
    a.emit(LUI(tmp1, 0x8005))
    a.emit(LHU(tmp2, 0x2E5C, tmp1))
    a.emit(XORI(tmp2, tmp2, 1))
    a.emit(SLTIU(tmp2, tmp2, 1))       # 1 if layer B, else 0
    a.emit(SLL(tmp2, tmp2, 1))         # layer << 1
    a.emit(LHU(dst_reg, 0x2E1E, tmp1)) # inst (0 or 1)
    a.emit(ANDI(dst_reg, dst_reg, 1))
    a.emit(OR(dst_reg, dst_reg, tmp2))


def build_wf_pic_rx(base_va=0x9D001480):
    """bool wf_pic_rx(uint32_t msg_word): returns 1 if consumed (0x51xx), else 0.

    Runs inside the QNX message ISR (0x9D050F3C). Leaf function, uses only
    a0, v0, v1, t0..t9 (no stack frame needed).
    """
    a = MipsAsm(base_va)

    # Check top byte == 0x51
    a.emit(SRL(T0, A0, 24))
    a.emit(ADDIU(T1, ZERO, 0x51))
    a.bne(T0, T1, "not_ours")
    a.emit(ADDIU(V0, ZERO, 0))         # delay slot: v0 = 0

    # From here on, packet is consumed -> return 1
    a.emit(ADDIU(V0, ZERO, 1))
    a.emit(LUI(T2, 0x8005))
    a.emit(ORI(T2, T2, 0x8000))        # t2 = WF_RAM_BASE
    a.emit(SRL(T0, A0, 16))
    a.emit(ANDI(T0, T0, 0xFF))         # t0 = sub
    a.emit(ANDI(T9, A0, 0xFFFF))       # t9 = d16

    # ---- DATA: sub < 62 ----
    a.emit(SLTIU(T1, T0, 62))
    a.beq(T1, ZERO, "check_begin")
    a.emit(NOP())

    # Ignore DATA if back_open == 0 or back_slot >= 4
    a.emit(LBU(T3, OFF_BACK_OPEN, T2))
    a.beq(T3, ZERO, "ret_done")
    a.emit(NOP())
    a.emit(LBU(T3, OFF_BACK_SLOT, T2))
    a.emit(SLTIU(T1, T3, 4))
    a.beq(T1, ZERO, "ret_done")
    a.emit(NOP())

    # back[sub] = d16
    a.emit(SLL(T3, T0, 1))
    a.emit(ADDU(T3, T2, T3))
    a.emit(SH(T9, OFF_BACK, T3))

    # Update back_mask_lo (sub < 32) or back_mask_hi (sub >= 32)
    a.emit(SLTIU(T1, T0, 32))
    a.beq(T1, ZERO, "mask_hi")
    a.emit(ADDIU(T4, ZERO, 1))         # delay slot: t4 = 1
    a.emit(SLLV(T4, T4, T0))
    a.emit(LW(T5, OFF_MASK_LO, T2))
    a.emit(OR(T5, T5, T4))
    a.beq(ZERO, ZERO, "update_csum")
    a.emit(SW(T5, OFF_MASK_LO, T2))    # delay slot

    a.label("mask_hi")
    a.emit(ADDIU(T5, T0, -32))
    a.emit(SLLV(T4, T4, T5))
    a.emit(LW(T5, OFF_MASK_HI, T2))
    a.emit(OR(T5, T5, T4))
    a.emit(SW(T5, OFF_MASK_HI, T2))

    # Running XOR checksum: back_csum ^= (d16 >> 8) ^ (d16 & 0xFF)
    a.label("update_csum")
    a.emit(LBU(T5, OFF_BACK_CSUM, T2))
    a.emit(SRL(T6, T9, 8))
    a.emit(ANDI(T7, T9, 0xFF))
    a.emit(XOR(T5, T5, T6))
    a.emit(XOR(T5, T5, T7))
    a.emit(SB(T5, OFF_BACK_CSUM, T2))
    a.beq(ZERO, ZERO, "ret_done")
    a.emit(NOP())

    # ---- BEGIN: sub == 0x80 ----
    a.label("check_begin")
    a.emit(ADDIU(T1, ZERO, 0x80))
    a.bne(T0, T1, "check_end")
    a.emit(NOP())

    a.emit(ANDI(T3, T9, 0x0F))         # slot = d16 & 0xF
    a.emit(SLTIU(T1, T3, 4))
    a.bne(T1, ZERO, "begin_valid_slot")
    a.emit(NOP())
    a.emit(SB(ZERO, OFF_BACK_OPEN, T2))
    a.emit(ADDIU(T3, ZERO, 0xFF))      # invalid slot -> close
    a.beq(ZERO, ZERO, "begin_store_slot")
    a.emit(NOP())
    a.label("begin_valid_slot")
    a.emit(ADDIU(T1, ZERO, 1))
    a.emit(SB(T1, OFF_BACK_OPEN, T2))
    a.label("begin_store_slot")
    a.emit(SB(T3, OFF_BACK_SLOT, T2))
    a.emit(SRL(T4, T9, 8))             # seq = d16 >> 8
    a.emit(SB(T4, OFF_BACK_SEQ, T2))
    a.emit(SW(ZERO, OFF_MASK_LO, T2))
    a.emit(SW(ZERO, OFF_MASK_HI, T2))
    a.emit(SB(ZERO, OFF_BACK_CSUM, T2))
    a.beq(ZERO, ZERO, "ret_done")
    a.emit(NOP())

    # ---- END: sub == 0x81 ----
    a.label("check_end")
    a.emit(ADDIU(T1, ZERO, 0x81))
    a.bne(T0, T1, "check_clear")
    a.emit(NOP())

    # Validate back_open != 0 and back_slot < 4
    a.emit(LBU(T3, OFF_BACK_OPEN, T2))
    a.beq(T3, ZERO, "end_close")
    a.emit(NOP())
    a.emit(LBU(T3, OFF_BACK_SLOT, T2))
    a.emit(SLTIU(T1, T3, 4))
    a.beq(T1, ZERO, "end_close")
    a.emit(NOP())

    # Validate seq == back_seq
    a.emit(SRL(T4, T9, 8))
    a.emit(LBU(T5, OFF_BACK_SEQ, T2))
    a.bne(T4, T5, "end_close")
    a.emit(NOP())

    # Validate csum == back_csum
    a.emit(ANDI(T4, T9, 0xFF))
    a.emit(LBU(T5, OFF_BACK_CSUM, T2))
    a.bne(T4, T5, "end_close")
    a.emit(NOP())

    # Validate back_mask_lo == 0xFFFFFFFF and back_mask_hi == 0x3FFFFFFF
    a.emit(LW(T4, OFF_MASK_LO, T2))
    a.emit(ADDIU(T5, ZERO, -1))
    a.bne(T4, T5, "end_close")
    a.emit(NOP())
    a.emit(LW(T4, OFF_MASK_HI, T2))
    a.emit(LUI(T5, 0x3FFF))
    a.emit(ORI(T5, T5, 0xFFFF))
    a.bne(T4, T5, "end_close")
    a.emit(NOP())

    # Commit: copy 124 bytes (31 words) from back -> front[slot]
    # slot_off = slot * 124 = (slot << 7) - (slot << 2)
    a.emit(SLL(T4, T3, 7))
    a.emit(SLL(T5, T3, 2))
    a.emit(SUBU(T4, T4, T5))
    a.emit(ADDU(T4, T2, T4))           # t4 = &front[slot][0]
    a.emit(ADDIU(T5, T2, OFF_BACK))    # t5 = &back[0]
    a.emit(ADDIU(T6, ZERO, 31))        # 31 x 4 = 124 bytes
    a.label("commit_loop")
    a.emit(LW(T7, 0, T5))
    a.emit(SW(T7, 0, T4))
    a.emit(ADDIU(T5, T5, 4))
    a.emit(ADDIU(T4, T4, 4))
    a.emit(ADDIU(T6, T6, -1))
    a.bne(T6, ZERO, "commit_loop")
    a.emit(NOP())

    # front_valid |= (1 << slot)
    a.emit(ADDIU(T4, ZERO, 1))
    a.emit(SLLV(T4, T4, T3))
    a.emit(LW(T5, OFF_VALID, T2))
    a.emit(OR(T5, T5, T4))
    a.emit(SW(T5, OFF_VALID, T2))

    # If slot == displayed_slot -> redraw_pending = 1
    _emit_get_displayed_slot(a, T4, T5, T6)
    a.bne(T3, T4, "end_close")
    a.emit(NOP())
    a.emit(ADDIU(T4, ZERO, 1))
    a.emit(SB(T4, OFF_REDRAW, T2))

    a.label("end_close")
    a.emit(SB(ZERO, OFF_BACK_OPEN, T2))
    a.emit(ADDIU(T4, ZERO, 0xFF))
    a.emit(SB(T4, OFF_BACK_SLOT, T2))
    a.beq(ZERO, ZERO, "ret_done")
    a.emit(NOP())

    # ---- CLEAR: sub == 0x82 ----
    a.label("check_clear")
    a.emit(ADDIU(T1, ZERO, 0x82))
    a.bne(T0, T1, "ret_done")
    a.emit(NOP())

    a.emit(ANDI(T3, T9, 0x0F))         # slot
    a.emit(SLTIU(T1, T3, 4))
    a.beq(T1, ZERO, "ret_done")
    a.emit(NOP())

    # front_valid &= ~(1 << slot)
    a.emit(ADDIU(T4, ZERO, 1))
    a.emit(SLLV(T4, T4, T3))
    a.emit(NOR(T4, T4, ZERO))
    a.emit(LW(T5, OFF_VALID, T2))
    a.emit(AND(T5, T5, T4))
    a.emit(SW(T5, OFF_VALID, T2))

    # If slot == displayed_slot -> redraw_pending = 1
    _emit_get_displayed_slot(a, T4, T5, T6)
    a.bne(T3, T4, "ret_done")
    a.emit(NOP())
    a.emit(ADDIU(T4, ZERO, 1))
    a.emit(SB(T4, OFF_REDRAW, T2))

    a.label("ret_done")
    a.label("not_ours")
    a.emit(JR(RA))
    a.emit(NOP())

    return a.build()


def build_wf_pic_tick(base_va=0x9D001700):
    """void wf_pic_tick(void *screen_s0): called at 0x9D03AE24 in FUN_9d03ad9c.

    If redraw_pending != 0, clears it and sets *(uint16_t*)(a0 + 0xD8) = 1
    so the stock state machine redraws item 3 (Sample/Loop graphic).
    """
    a = MipsAsm(base_va)
    a.emit(LUI(T0, 0x8005))
    a.emit(ORI(T0, T0, 0x8000))
    a.emit(LBU(T1, OFF_REDRAW, T0))
    a.beq(T1, ZERO, "tick_done")
    a.emit(NOP())
    a.emit(SB(ZERO, OFF_REDRAW, T0))
    a.emit(ADDIU(T1, ZERO, 1))
    a.emit(SH(T1, 0xD8, A0))
    a.label("tick_done")
    a.emit(JR(RA))
    a.emit(NOP())
    return a.build()


def build_wf_pic_draw(base_va=0x9D001780):
    """void wf_pic_draw(void): called at 0x9D03AE90 before stock overlays.

    1. Clears sample box (5, 14, 250, 42) in black (color 0) via FillRect.
    2. Computes displayed_slot from 0x80052E1E / 0x80052E5C.
    3. Under DI/EI, checks front_valid[slot] and snapshots front[slot] (124 B)
       onto the stack so ISR commits cannot tear mid-draw.
    4. If valid, sets color 4 (dim gray), draws 246 columns clamped to h<=14
       via DrawLine(5+i, 28-h, 5+i, 28+h).
    5. Restores color 0xF (white) before returning to stock overlays.
    """
    a = MipsAsm(base_va)

    # Stack frame: 160 bytes
    #   0x00..0x0F : callee arg area (O32 ABI)
    #   0x10..0x8B : uint16_t local_wf[62] (124 bytes)
    #   0x8C       : saved s3
    #   0x90       : saved s2
    #   0x94       : saved s1
    #   0x98       : saved s0
    #   0x9C       : saved ra
    a.emit(ADDIU(SP, SP, -160))
    a.emit(SW(RA, 0x9C, SP))
    a.emit(SW(S0, 0x98, SP))
    a.emit(SW(S1, 0x94, SP))
    a.emit(SW(S2, 0x90, SP))
    a.emit(SW(S3, 0x8C, SP))

    # 1. Clear sample window (5, 14, 250, 42) with color 0 (black)
    a.emit(SH(ZERO, -0x7DE8, GP))
    a.emit(SW(ZERO, -0x7DF0, GP))
    a.emit(ADDIU(A0, ZERO, 5))
    a.emit(ADDIU(A1, ZERO, 14))
    a.emit(ADDIU(A2, ZERO, 250))
    a.emit(JAL(FILL_RECT_VA))
    a.emit(ADDIU(A3, ZERO, 42))        # delay slot

    # 2. Compute displayed_slot -> s3
    _emit_get_displayed_slot(a, S3, T0, T1)

    # 3. Critical section: snapshot front_valid + front[s3] (124 bytes) to SP+0x10
    a.emit(LUI(T2, 0x8005))
    a.emit(ORI(T2, T2, 0x8000))        # t2 = WF_RAM_BASE
    a.emit(DI(T8))                     # t8 = previous CP0 Status; interrupts off

    a.emit(LW(T0, OFF_VALID, T2))
    a.emit(SRLV(T0, T0, S3))
    a.emit(ANDI(S2, T0, 1))            # s2 = is_valid (0 or 1)
    a.beq(S2, ZERO, "snap_end")
    a.emit(NOP())

    # src = WF_RAM_BASE + s3 * 124
    a.emit(SLL(T3, S3, 7))
    a.emit(SLL(T4, S3, 2))
    a.emit(SUBU(T3, T3, T4))
    a.emit(ADDU(T3, T2, T3))
    a.emit(ADDIU(T4, SP, 0x10))        # dst = local_wf
    a.emit(ADDIU(T5, ZERO, 31))        # 31 words = 124 bytes
    a.label("snap_loop")
    a.emit(LW(T6, 0, T3))
    a.emit(SW(T6, 0, T4))
    a.emit(ADDIU(T3, T3, 4))
    a.emit(ADDIU(T4, T4, 4))
    a.emit(ADDIU(T5, T5, -1))
    a.bne(T5, ZERO, "snap_loop")
    a.emit(NOP())

    a.label("snap_end")
    # Re-enable interrupts only if they were enabled before DI (bit 0 of t8)
    a.emit(ANDI(T8, T8, 1))
    a.beq(T8, ZERO, "no_ei")
    a.emit(NOP())
    a.emit(EI())
    a.label("no_ei")

    # If slot not valid, skip drawing and restore white
    a.beq(S2, ZERO, "restore_white")
    a.emit(NOP())

    # 4. Set draw color = 4 (dim gray)
    a.emit(ADDIU(T1, ZERO, 4))
    a.emit(SH(T1, -0x7DE8, GP))
    a.emit(LUI(T1, 0x0404))
    a.emit(ORI(T1, T1, 0x0404))
    a.emit(SW(T1, -0x7DF0, GP))

    # Loop s0 = 0..245, s1 = 246, s2 = SP + 0x10
    a.emit(ADDIU(S0, ZERO, 0))
    a.emit(ADDIU(S1, ZERO, 246))
    a.emit(ADDIU(S2, SP, 0x10))

    a.label("draw_loop")
    # chunk_off = (s0 >> 2) << 1
    a.emit(SRL(T0, S0, 2))
    a.emit(SLL(T0, T0, 1))
    a.emit(ADDU(T0, S2, T0))
    a.emit(LHU(T1, 0, T0))
    # shift = (3 - (s0 & 3)) << 2
    a.emit(ANDI(T2, S0, 3))
    a.emit(ADDIU(T3, ZERO, 3))
    a.emit(SUBU(T2, T3, T2))
    a.emit(SLL(T2, T2, 2))
    a.emit(SRLV(T1, T1, T2))
    a.emit(ANDI(T1, T1, 0xF))
    # Clamp h to <= 14 (prevents y=13..43 overflow)
    a.emit(SLTIU(T2, T1, 15))
    a.bne(T2, ZERO, "h_ok")
    a.emit(NOP())
    a.emit(ADDIU(T1, ZERO, 14))
    a.label("h_ok")

    # DrawLine(5 + s0, 28 - h, 5 + s0, 28 + h)
    a.emit(ADDIU(A0, S0, 5))
    a.emit(ADDIU(T4, ZERO, 28))
    a.emit(SUBU(A1, T4, T1))
    a.emit(ADDU(A2, ZERO, A0))
    a.emit(JAL(DRAW_LINE_VA))
    a.emit(ADDU(A3, T4, T1))           # delay slot

    a.emit(ADDIU(S0, S0, 1))
    a.bne(S0, S1, "draw_loop")
    a.emit(NOP())

    # 5. Restore draw color = 0xF (white)
    a.label("restore_white")
    a.emit(ADDIU(T1, ZERO, 0xF))
    a.emit(SH(T1, -0x7DE8, GP))
    a.emit(LUI(T1, 0x0F0F))
    a.emit(ORI(T1, T1, 0x0F0F))
    a.emit(SW(T1, -0x7DF0, GP))

    # Epilogue
    a.emit(LW(RA, 0x9C, SP))
    a.emit(LW(S0, 0x98, SP))
    a.emit(LW(S1, 0x94, SP))
    a.emit(LW(S2, 0x90, SP))
    a.emit(LW(S3, 0x8C, SP))
    a.emit(JR(RA))
    a.emit(ADDIU(SP, SP, 160))         # delay slot

    return a.build()


def build_wf_pic_rx_hook(base_va=0x9D001940, rx_va=0x9D001480):
    """ISR trampoline jumped to from 0x9D051180 (replacing jal 0x9D075D10; nop)."""
    a = MipsAsm(base_va)
    a.emit(JAL(QNX_READ_VA))
    a.emit(NOP())
    a.emit(ADDU(T8, ZERO, V0))         # preserve msg_word (wf_pic_rx never touches t8)
    a.emit(JAL(rx_va))
    a.emit(ADDU(A0, ZERO, V0))         # delay slot: a0 = msg_word
    a.bne(V0, ZERO, "rx_consumed")
    a.emit(NOP())
    a.emit(JMP(HOOK_RX_NORM))
    a.emit(ADDU(V0, ZERO, T8))         # delay slot: restore v0 = msg_word
    a.label("rx_consumed")
    a.emit(JMP(HOOK_RX_DRAIN))
    a.emit(ADDU(S6, ZERO, ZERO))       # delay slot: s6 = 0 (keep draining)
    return a.build()


def build_wf_pic_tick_hook(base_va=0x9D001980):
    """Inline trampoline jumped to from 0x9D03AE2C (delay slot addiu $a0, $zero, 0x21 runs before jump)."""
    a = MipsAsm(base_va)
    a.emit(LUI(T0, 0x8005))
    a.emit(ORI(T0, T0, 0x8000))
    a.emit(LBU(T1, OFF_REDRAW, T0))
    a.beq(T1, ZERO, "tick_hook_done")
    a.emit(NOP())
    a.emit(SB(ZERO, OFF_REDRAW, T0))
    a.emit(ADDIU(T1, ZERO, 1))
    a.emit(SH(T1, 0xD8, S0))
    a.label("tick_hook_done")
    a.emit(JMP(HOOK_TICK_NEXT))
    a.emit(NOP())
    return a.build()


def build_dinit_for_22226(pic_bytes):
    """Prepend 1 DINIT record at [0x9D019438, 0x9D019444) (12 bytes) onto compacted layout's
    already-compacted DINIT table at 0x9D019444 to zero-fill our 1 KiB waveform RAM
    [0x80058000, 0x80058400) on boot, and update the startup pointer at 0x9D081094.
    """
    # Verify compacted layout's compacted DINIT table and startup pointer are in place
    assert struct.unpack_from("<II", pic_bytes, 0x81094) == (0x3C089D02, 0x25089444), \
        "Expected compacted layout startup pointer to 0x9D019444"
    assert struct.unpack_from("<III", pic_bytes, 0x19444) == (0x8003A450, 8, 1), \
        "Expected compacted layout compacted DINIT[0] at 0x9D019444"

    dinit_start = 0x9D019438
    rec0 = struct.pack("<III", WF_RAM_BASE, 0x400, 0)  # zero-fill 1 KiB at 0x80058000

    # Startup pointer at 0x9D081094: lui $t0, 0x9D02; addiu $t0, $t0, -0x6BC8 -> 0x9D019438
    hi = (dinit_start + 0x8000) >> 16
    lo = dinit_start & 0xFFFF
    assert ((hi << 16) + (lo if lo < 0x8000 else lo - 0x10000)) == dinit_start
    ptr_patch = struct.pack("<II", LUI(T0, hi), ADDIU(T0, T0, lo))

    return {
        dinit_start: rec0,
        0x9D081094: ptr_patch,
    }


def build_all_pic_patches(pic_bytes):
    """Build complete PIC patch dict {va: bytes} on top of compacted layout."""
    rx_va, rx_bytes = build_wf_pic_rx(0x9D001480)
    tk_va, tk_bytes = build_wf_pic_tick(0x9D001720)
    dr_va, dr_bytes = build_wf_pic_draw(0x9D001780)
    rxh_va, rxh_bytes = build_wf_pic_rx_hook(0x9D001940, rx_va=rx_va)
    tkh_va, tkh_bytes = build_wf_pic_tick_hook(0x9D001980)

    assert rx_va + len(rx_bytes) <= tk_va, "rx overlaps tick"
    assert tk_va + len(tk_bytes) <= dr_va, "tick overlaps draw"
    assert dr_va + len(dr_bytes) <= rxh_va, "draw overlaps rx_hook"
    assert rxh_va + len(rxh_bytes) <= tkh_va, "rx_hook overlaps tick_hook"
    assert tkh_va + len(tkh_bytes) <= 0x9D019438, "code overlaps DINIT"

    patches = build_dinit_for_22226(pic_bytes)
    patches[rx_va]  = rx_bytes
    patches[tk_va]  = tk_bytes
    patches[dr_va]  = dr_bytes
    patches[rxh_va] = rxh_bytes
    patches[tkh_va] = tkh_bytes

    # Hook 1: 0x9D051180 (jal 0x9D075D10; nop) -> j wf_pic_rx_hook; nop
    patches[HOOK_RX_VA] = struct.pack("<II", JMP(rxh_va), NOP())
    # Hook 2: 0x9D03AE2C (j 0x9D03AE40) -> j wf_pic_tick_hook (preserves delay slot at 0x9D03AE30)
    patches[HOOK_TICK_VA] = struct.pack("<I", JMP(tkh_va))
    # Hook 3: 0x9D03AE90 (5-insn color=0xF setup) -> jal wf_pic_draw; nop; nop; nop; nop
    patches[HOOK_DRAW_VA] = struct.pack("<IIIII", JAL(dr_va), NOP(), NOP(), NOP(), NOP())

    # Bump Main revision from the base implementation -> 2.2.2.2.9 (2 report thunks + Global menu string)
    assert struct.unpack_from("<I", pic_bytes, 0x1394)[0] == 0x24840002
    assert struct.unpack_from("<I", pic_bytes, 0x13A0)[0] == 0x24840002
    assert pic_bytes[0x813C4:0x813CF] == b"M: %d.%d.%d"
    patches[0x9D001394] = struct.pack("<I", 0x24840009)
    patches[0x9D0013A0] = struct.pack("<I", 0x24840009)
    patches[0x9D0813C3] = b"M: 2.2.2.2.9\0"
    return patches


if __name__ == "__main__":
    rx_va, rx_bytes = build_wf_pic_rx(0x9D001480)
    tk_va, tk_bytes = build_wf_pic_tick(0x9D001720)
    dr_va, dr_bytes = build_wf_pic_draw(0x9D001780)
    rxh_va, rxh_bytes = build_wf_pic_rx_hook(0x9D001940, rx_va=rx_va)
    tkh_va, tkh_bytes = build_wf_pic_tick_hook(0x9D001980)
    assert rx_va + len(rx_bytes) <= tk_va
    assert tk_va + len(tk_bytes) <= dr_va
    assert dr_va + len(dr_bytes) <= rxh_va
    assert rxh_va + len(rxh_bytes) <= tkh_va
    total = len(rx_bytes) + len(tk_bytes) + len(dr_bytes) + len(rxh_bytes) + len(tkh_bytes)
    print(f"wf_pic_rx        @ {hex(rx_va)}: {len(rx_bytes)} bytes")
    print(f"wf_pic_tick      @ {hex(tk_va)}: {len(tk_bytes)} bytes")
    print(f"wf_pic_draw      @ {hex(dr_va)}: {len(dr_bytes)} bytes")
    print(f"wf_pic_rx_hook   @ {hex(rxh_va)}: {len(rxh_bytes)} bytes")
    print(f"wf_pic_tick_hook @ {hex(tkh_va)}: {len(tkh_bytes)} bytes")
    print(f"Total PIC flash used: {total} / 98232 bytes ({100*total/98232:.2f}%)")
