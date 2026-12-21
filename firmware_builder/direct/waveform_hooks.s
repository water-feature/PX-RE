/*
 * Prophet X — QNX x86-64 trampolines for OLED Sample Waveform Display (v2)
 *
 * 1. wf_noteon_thunk: replaces `call 0x100db7` (b15_noteon_thunk) at 0x23b2d
 *    in CMessageAudioLoop::HandleMessage.
 *    Entry registers (at 0x23b2d):
 *      %rdi = CSampleOsc*
 *      %rsi = CWavHandler* (also in %r13)
 *      %rdx = float* vel_vols
 *      %rcx = SPlaybackParams*
 *      %r8d = layer (0 or 1)
 *      %r9d = inst  (0 or 1)
 *    Saves all caller-saved GPRs, calls wf_on_note_entry(inst=%r9d, layer=%r8d, wh=%rsi),
 *    restores all GPRs, and tail-jumps to b15_noteon_thunk (preserving B15 Stretch).
 *
 * 2. wf_pump_thunk: replaces `call 0x18dd0` (SetAllSynchronousProcessingIsDone)
 *    at 0x7fff in main(), AFTER CSynchronizer::SetThreadFinished (0x7ff9) has
 *    waited for all 3 audio worker threads to finish.
 *    Calls SetAllSynchronousProcessingIsDone(this), then wf_pump_tick(this)
 *    once per audio block on the single main thread.
 */

.text

.globl wf_noteon_thunk
.type wf_noteon_thunk, @function
wf_noteon_thunk:
.cfi_startproc
    /* On entry from `call wf_noteon_thunk`, %rsp is 8 mod 16.
     * Pushing 9 regs (72 bytes) makes %rsp 0 mod 16 for the C call! */
    pushq %rax
    .cfi_adjust_cfa_offset 8
    pushq %rcx
    .cfi_adjust_cfa_offset 8
    pushq %rdx
    .cfi_adjust_cfa_offset 8
    pushq %rsi
    .cfi_adjust_cfa_offset 8
    pushq %rdi
    .cfi_adjust_cfa_offset 8
    pushq %r8
    .cfi_adjust_cfa_offset 8
    pushq %r9
    .cfi_adjust_cfa_offset 8
    pushq %r10
    .cfi_adjust_cfa_offset 8
    pushq %r11
    .cfi_adjust_cfa_offset 8

    /* wf_on_note_entry(uint32_t inst=%edi, uint32_t layer=%esi, const void *wh=%rdx) */
    movq  %rsi, %rdx          /* arg3 = CWavHandler* */
    movl  %r9d, %edi          /* arg1 = inst (0/1)   */
    movl  %r8d, %esi          /* arg2 = layer (0/1)  */
    call  wf_on_note_entry

    popq  %r11
    .cfi_adjust_cfa_offset -8
    popq  %r10
    .cfi_adjust_cfa_offset -8
    popq  %r9
    .cfi_adjust_cfa_offset -8
    popq  %r8
    .cfi_adjust_cfa_offset -8
    popq  %rdi
    .cfi_adjust_cfa_offset -8
    popq  %rsi
    .cfi_adjust_cfa_offset -8
    popq  %rdx
    .cfi_adjust_cfa_offset -8
    popq  %rcx
    .cfi_adjust_cfa_offset -8
    popq  %rax
    .cfi_adjust_cfa_offset -8

    jmp   orig_noteon_target
.cfi_endproc
.size wf_noteon_thunk, .-wf_noteon_thunk

.globl wf_pump_thunk
.type wf_pump_thunk, @function
wf_pump_thunk:
.cfi_startproc
    /* Entered via `call wf_pump_thunk` at 0x7fff (%rsp is 8 mod 16).
     * Pushing %rbx (8 bytes) aligns %rsp to 0 mod 16 for both calls. */
    pushq %rbx
    .cfi_adjust_cfa_offset 8
    .cfi_offset %rbx, -16

    movq  %rdi, %rbx          /* save CMessageAudioLoop *this */
    call  orig_sync_done      /* CMessageAudioLoop::SetAllSynchronousProcessingIsDone(this) */
    movq  %rbx, %rdi          /* arg1 = CMessageAudioLoop *this */
    call  wf_pump_tick        /* single-owner once-per-block pump after worker sync */

    popq  %rbx
    .cfi_adjust_cfa_offset -8
    ret
.cfi_endproc
.size wf_pump_thunk, .-wf_pump_thunk
