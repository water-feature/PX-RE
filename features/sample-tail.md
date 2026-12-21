# Keeping a completed sample silent

Hold a note until an unlooped sample ends, then extend End. The newly exposed audio used to start playing. A reader can have fetched the last buffer without the engine having played it, so the fix tracks consumption separately from read-ahead and fade state.

## Current implementation

- [sample_completion_hooks.py](../firmware_builder/direct/sources/sample_completion_hooks.py)
- [completion_helpers.s](../firmware_builder/direct/sources/completion_helpers.s)
- [helpers.py](../firmware_builder/direct/helpers.py)

## Engineering notes

The following notes cover 2.2.2.0.6. Addresses, sizes and test counts refer to those builds.

## Implemented state and completion rule

**Patch location:** QNX application (x86-64); inherited PIC behavior is unchanged.

**Patch size:** 4,646 machine-code bytes + 16 constant bytes + 5 alignment bytes = 4,667-byte appended code/constant payload. New unwind records use 1,324 bytes including terminator, and the active index grows by 56 bytes. ELF and update-container growth is 24,728 bytes. Incremental reader heap cost is 1,024 bytes, separate from firmware patch size.

Only one persistent reader-owned byte at **CWavReader +0x1c0** is added. Bit 0 means consumed completion; bit 1 remembers that this completed instance had an endpoint fade envelope that must survive an unavailable return. There is **no new batch record, geometry snapshot, delay history, sequence, pointer table or tracking framework**. Both bits clear together on legitimate initialization.

Before the fade routine accepts new controls, the completion guard checks the published `published_key`, `published_boundary`, `published_start`, `published_sequence`, count and success/publication bits. Ownership requires the RAM scheduler vtable, valid slot index/stride/owner and matching reader sidecar at +0x1b8. The descriptor must belong to the active reader and current published/staged sequence. Skip this old-reader decision when Client's pending-replacement flag is set.

`u = min(slot+0x24 consumed, slot+0x18 requested)`. Require a successful matching nonlooping publication, matching count, `u > 0`, and terminal destination-frame offset `0 <= e <= requested`; latch when **u >= e**. An opaque-prefix publication additionally requires its ordinary anchor (`e >= published_start`, `u > published_start`). Direction and delay are already reflected in `e`: forward B-P, reverse P-A, plus actual delay/ordinary prefix. Exact reach qualifies. An unconsumed exhausted batch does not; an ordinary exhausted batch with e=0 qualifies after positive consumption. Entirely delayed/unanchored input does not invent a terminal descriptor.

This deliberately avoids stock UpdateLoc +0x98, cursor comparisons against edited boundaries, amplitude, speculative Read EOF and fade completion. Default-mode UpdateLoc advances within file-wide bounds through padded zeros; its position does not establish selected-boundary completion. The existing publication is authoritative even when Read chose reverse from fractional follows-center geometry and stock UpdateLoc's truncated comparison would differ.

## Interaction with the endpoint fade and reset behavior

For a completed active reader, Prepare restores working first-lane controls from the previous consumed bank and pending reader controls from the previous Read snapshots. It holds the effective rate and clears this slot's dirty-control application bits. CParams/scheduler control packet values remain available for the next note initialization. This keeps the existing endpoint fade requested/observed keys stable, clears stale endpoint fade pending requests, and preserves its existing fade start/end/clock and zero tail. No existing endpoint fade helper is rewritten.

The Read gate runs after bank/parameter/origin bookkeeping and inherited geometry observation, before ordinary/splice/delay copying. Completed readers mark the buffer valid, clear stale opaque classification, publish terminal zero input, and branch to the existing endpoint fade EOF/whole-request zero-fill path. Original normalization and filter histories continue normally. Endpoint, rate, reverse, follows-center, custom mode or loop edits cannot revive that instance. Tiny fade-ineligible regions receive zero source and retain their normal history drain; no new fade or early mute policy is introduced.

A completed NoteOn attempt defers the existing endpoint fade sidecar reset until **successful owned pending-reader Open**. Both original resampler Reset calls still execute. Failed Open or OpenStream rejection leaves completion and the old endpoint fade envelope intact. Success (EAX=0), correct slot ownership and matching pending-reader identity invoke the existing endpoint fade note initialization when it was deferred, then clear only that pending reader's byte. New playback can then use current requested controls. A pending swap clones existing banks/rates/selector, not the latch byte. Closing the old reader does not clear another instance's completion.

A common PlayNote epilogue guard restores the existing envelope's enabled state after inherited unavailable-return handling, using bit 1 and the original retained start/end. It does not advance the fade clock or construct another fade. Reset clears both readers' bytes in all 64 owned slots **after** existing endpoint fade attach establishes their sidecar pointers; constructor Reset supplies first initialization. Generic Close does not clear the byte. Destruction frees the extended allocations with their readers.

The 5 ms / 240 output-interval policy and inherited prediction code are unchanged. Its historical allowance for endpoint-only resurrection conflicts with the owner's clarified requirement; the combined completed-instance guards supersede that behavior. Intentional successful retriggers remain audible; endpoint extensions before consumed completion remain effective, including after speculative EOF.

## Confirmed hooks, allocation and ownership contracts

All addresses are **ELF VAs**; add 0x100000 for the loaded Ghidra image. New hooks use untouched stock neighborhoods adjacent to existing endpoint fade hooks, leaving every inherited hook and helper intact.

| New edit | Original bytes / target | completion guard helper | Continuation / effect |
|---|---|---|---|
| Prepare JMP **0x372d4**, 7 bytes | `49 8b 7f 30 0f 28 c1` | **0xf85f0** | **0x372db**; replay scheduler load/MOVAPS; existing endpoint fade Prepare JMP at 0x372e5 follows |
| Read gate JMP **0x3fc2d**, 6 bytes | `89 87 94 00 00 00` | **0xf8750** | Replay origin store; normal **0x3fc33**, completed **0x40060** existing EOF/zero-fill |
| Reset JMP **0x3c8f6**, 6 bytes | `31 ed 53 48 89 fb` | **0xf88c0** | **0x3c8fc**; follows inherited attach at 0x3c8f0; replay XOR/PUSH/MOV |
| NoteOn JMP **0x3643f**, 9 bytes | `48 8b 7d 18 e8 18 7e ff ff` | **0xf8a30** | Original Reset **0x2e260** retained; normal existing endpoint fade observer **0x36448**, completed deferred path **0x3644f** |
| PlayNote return JMP **0x3749d**, 5 bytes | `48 8b 4c 24 48` | **0xf8d80** | **0x374a2**; follows existing endpoint fade return observer at 0x37496; replay stack-canary load |
| Owned Open CALL **0x3d492** | Original **0x42660** | **0xf8ee0** | **0x3d497**; forward both stack arguments; successful matching pending Open only |
| Reader allocation immediates **0x3d0fc**, **0x3d11a** | `bf c0 01 00 00` | `bf c8 01 00 00` | 0x1c0 → **0x1c8**, preserves sidecar pointer +0x1b8 |

New dispatcher **0xf8000**. Read extension access is authorized only by the actual owned original-Read return marker, sidecar/staged-reader identity and active wrapper state. Unrelated CWavReader invocations do not read +0x1c0.

The shims save/restore all 15 GPRs, flags and XMM0–15; normal Read gate replays MOV without altering incoming flags for the following JZ. Gate/Note choose their continuation via a scratch stack pointer and indirect JMP, preserving restored flags. The Open wrapper separately captures original-call volatile results, XMM and flags, forwards the two original stack arguments in order, and preserves inherited callee registers. Reset replays its extra PUSH with matching CFI. NoteOn preserves original Reset behavior and scheduler/vtable loads while selectively deferring only the endpoint fade observer.

**Prepare→Client ordering:** existing endpoint fade Prepare replays the virtual CALL through RAM vtable +0x68, whose installed value remains **0x3cb50**. In that Client path, **0x3cba6** UpdateLoc consumes the old min(counts); **0x3cbf4** writes new controls; **0x3cc81** calls inherited Read wrapper; **0x3cd69** calls inherited publication wrapper. The replacement branch skips old UpdateLoc. New preflight executes before this synchronous virtual call. The combined host chain executes the new Prepare JMP → saved stock instructions → actual endpoint fade Prepare shim → virtual Client fixture → actual endpoint fade Read/Publish wrappers. Installed opcode/vtable checks substantiate the target ordering; the saved host tests model stock operations; the owner separately confirmed the installed fix on hardware.

## Validation results

Machine-code host tests: **38,622 checks, 8 focused groups, PASS**. Tests execute emitted completion guard dispatcher/JMP shims/Open wrapper and existing endpoint fade machine code, including the combined Prepare chain. Coverage:

- Forward and reverse ordinary selected terminal completion; 2,624 partial/exact consumption cases; speculative EOF with pre-completion extension; count capping; terminal beyond the current batch.
- Exact whole-batch boundary with no zero suffix, including delay+ordinary exact reach; partially consumed delayed prefixes, entirely delayed batches and the next ordinary batch; exhausted e=0 input; tiny high-rate fade-ineligible region.
- Endpoint/rate/direction/loop/custom/follows-center changes after completion; whole-request zero source and normalized stereo zeros; existing envelope preserved over all 240 intervals and its finished tail. Both channel layouts and both oscillator slot ranges.
- Active loop stays active; loop→nonloop followed by terminal consumption; nonloop→loop before completion; loop request after completion stays silent. Fractional reverse-follows-center publication remains authoritative.
- Stale sequence, loop publication, invalid ordinary anchor and unowned contexts rejected. Existing opaque-prefix anchor conditions checked; no descriptor is invented for unanchored input.
- Failed Open, successful retrigger and pending swap in **all 64 slots**, reader-only latch reset, slot reuse and Reset of all 128 readers; failed completed NoteOn preserves the old envelope; unavailable return repair preserves original start/end/clock.
- Actual new JMP prologues/replays/continuations and Open stack argument forwarding; volatile/callee registers, arithmetic flags and all XMM return values checked. Read gate's incoming flags and whole-buffer zero branch checked.

Installed ELF validation: **5,719 checks, PASS**: exact edit whitelist (47 original bytes change), unchanged inherited voice-stealing and fade code/hooks, all new branch targets/replay bytes/continuations, both allocation immediates, object bytes and resolved relocations, LOAD placement/alignment, CFI at **575 shim instructions**, **9 aligned call sites**, and **2,652 index lookup/range checks** across three load biases. All **863 inherited unwind PC/FDE pairs and FDE bytes** remain unchanged; **7 new FDEs** produce **870 indexed entries**. The voice-stealing helper 0x49fd0–0x4a08c, hook 0x1b49e, NOPs 0x1b7e5–0x1b7e9 and its FDE at 0x89c38 remain byte-identical.

Package validation: **21 independent offline checks, PASS**, plus **7 input/corruption rejection cases**. Application extraction exactly matches the validated ELF; deterministic repack matches the saved BIN; complete FPGA/PIC suffix is identical.

## Hardware status and regression scenarios

Tested working on hardware. No new device test was performed during this documentation cleanup, and no instrumented target CPU measurement is recorded.

The regression scenarios are:

1. Loop off: hold forward playback until silent, extend End and change rate/direction/loop. The completed instance stays silent. Repeat in reverse by moving Start.
2. Retrigger intentionally: the new note plays with current settings. Endpoint extensions before consumed completion remain effective, including after speculative Read exhaustion.
3. Exercise delayed starts, short/high-rate regions, quick repeats and slot reuse, both oscillators and stereo layouts.
4. Start looping, disable it and allow completion, then enable looping while held. The completed instance stays silent; edits made before completion remain effective.
5. Retain the smooth tail and [voice-stealing behaviour](voice-stealing.md) during sustained polyphony.

[Back to the changelog](../README.md)
