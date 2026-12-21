# Voice stealing and envelope attack

With a long release, a newly assigned sample could start at the level left by the previous note. The change coordinates the release of the selected voices before restarting them. The important trade-off is a short wait on voice reuse.

## Current implementation

- [voice_stealing.json](../firmware_builder/direct/voice_stealing.json)
- [qnx.py](../firmware_builder/direct/qnx.py)

## Engineering notes

The following notes cover 2.2.2.0.2. Addresses, sizes and test counts refer to those builds.

## Problem and hardware result

With a sample starting at a nonzero waveform level and a long amp release, a reused voice ignored the amp attack setting and clicked. Increasing attack removed ordinary note-on clicks but did not remove stolen-voice clicks. With Multi Mode off, reuse began on note 9 in 8-voice mode and note 17 in 16-voice mode. Multi Mode halved the allocation range even with panel Split/Stack off.

On 3 October 2026 the voice-only firmware was successfully tested on hardware. The original long-release reproducer now respects amp attack: increasing attack removes the clicks. Initial additional tests were good, but exhaustive regression testing has yet to be completed.

## Mechanism and chosen fix

Static analysis found that stock gate-on can move an envelope from idle/release to delay/attack without clearing its level buffer. Delay can fill the next block from the previous last level. A new sample can therefore start while the reused amplitude envelope retains its release level. This was the leading mechanism; the internal state was not instrumented on hardware.

To preserve continuity while downstream filter energy decays, the patch reuses the existing continuous quick release, waits for the selected voices as one group, then performs stock oscillator shutdown and fresh activation. It applies to sample, synth and mixed selected voices; it is not sample-only.

Approximate quick-release multiplier is 0.912 per sample, with idle threshold about 0.0001. Starting at level 1 normally requires four 32-sample blocks before the next status pass can mark idle: about 2.67 ms at an assumed 48 kHz, plus scheduling and shutdown. This is not measured retrigger latency or an unconditional upper bound. The separate stock sample shutdown ramp is 32 samples, about 0.667 ms at 48 kHz.

## Implementation map

**Patch location:** QNX application (x86-64).

**Patch size:** 258 bytes of replacement helpers + 47 bytes of hook spans + a 4-byte diagnostic stub; 193 bytes of replacement unwind metadata. All reuse existing image space; no application or update-file growth.

Let L be CMessageAudioLoop and E = [L+0x298]. Individual software amp envelope is envelope 1, not envelope 0. Envelope 0 participates in cutoff control.

| State | Location |
|---|---|
| Individual quick-release byte | E + voice |
| Off-pending byte | E + 0x44 + voice |
| Envelope-1 state | E + 0x6C + voice*16 |
| Envelope-1 32-float buffer | [E+0x288] + (voice*4+1)*0x80 |
| Quiet mask/mutex/condition | L+0x3644 / +0x3648 / +0x3650 |
| Oscillator-close mask/mutex/condition | L+0x3658 / +0x365C / +0x3664 |
| Global startup mutex | 0x2A57A0 |

The first scan preserves stock voice selection and collects a bitmask instead of requesting oscillator closure. One quiet request waits in a predicate loop for coordinator acknowledgement. The second scan replays stock oscillator-close handling without another quiet request. Fresh activation acquires startup before sample setup and clears the selected quick-release/off-pending bytes. No forced envelope state or level write is added. No-restart legato retains its stock acquisition. Coordinator startup acquisition moves earlier so assignment and amp/stream scanning cannot observe half-completed activation.

| Stock hook | Replacement | Bytes |
|---|---|---:|
| 0x21399 | CALL 0x49FD4, batch initialization | 7 |
| 0x21489 | JMP 0x49FE6, collect voices | 5 |
| 0x215B8 | JMP 0x4A005, group wait | 7 |
| 0x216BF | JMP 0x4A038, fresh activation | 7 |
| 0x2174C | CALL 0x4A066, conditional lock | 5 |
| 0x1B49E | JMP 0x4A071, earlier coordinator lock | 11 |
| 0x1B7E5 | Five NOPs, remove old lock call | 5 |

Replacement helpers total 258 bytes: 185 bytes at `0x49FD4..0x4A08D` and a 73-byte quiet helper at `0x8FED0..0x8FF19`. Seven hook spans total 47 bytes. DebugPrintf becomes the four-byte stub `or eax,-1; ret` at `0x49FD0`. The quiet helper replaces suppressed diagnostic strings; existing executable/readable load mappings are retained. Scratch phase byte `rbp-0x817` and mask `rbp-0x814..-0x811` are free only within the audited note-path lifetime. Frame size is unchanged.

Startup is not held across quiet or oscillator-close waits. Coordinator nesting is startup then close/quiet; handler releases wait mutexes before acquiring startup. Quieting uses one request mask for the whole selected group to avoid serial per-voice delays. Shared envelope slots 32/33 are not directly cleared or quick-released.

## Unwind and placement ownership

193 bytes of replacement unwind metadata occupy `0x89C18..0x89D09` in a suppressed diagnostic pool. New records cover the stub/hooks and quiet helper; translated LSDA preserves the handler cleanup for added calls. The frame index grows from 838 to 839 entries using existing padding; its header moves from `0x91598` to `0x91590`. Loaded segments and original .eh_frame placement stay unchanged. Indexed lookup matters because the new records lie outside the original .eh_frame.

Audited DebugPrintf references use suppressed priorities 3/5 and return -1, matching the stub. Arbitrary computed callers are not globally excluded; the stub removes any unobserved priority-0..2 logging capability. Shutdown log persistence, exception routines and unrelated log helpers are retained.

## Recorded offline validation

- Candidate-loaded selection loop: 18 cases; fresh/legato/coordinator hooks: 7 cases.
- Actual firmware FDE lookup: 3,484 cases across two load biases; pointer decoder: 6 cases; CFI boundaries: 61 checked.
- Deterministic rebuild matched the candidate; 7 invalid-input rejection cases passed.
- ELF layout checks retained PT_LOAD layout and permissions. Logger comparisons: 6 cases; separate synth branch/position tests: 47 cases.
- Owner supplied an independent review supporting displaced instructions, liveness, voice bounds, lock pairing and unwind indexing. These are analysis checks, not additional hardware trials.

Hardware confirms effectiveness on the original reproducer, not exhaustive concurrency or timing coverage. Positive additive VCA modulation can leave output audible despite envelope silence. Sample preparation under startup can block on the RAM-file reader lock; target CPU headroom and deadlines were not measured. Quieting assumes a running coordinator, one requester and valid initialized pthread objects. Generic cancellation/forced-unwind safety was not added or demonstrated. Preserve these limits without reopening unrelated hardening work.

## Faster quick-release in 2.2.2.2.8

The stock quick-release SIMD vectors at QNX offsets `0x583f0` (`[r, r^2, r^3, r^4]`) and `0x58400` (`[r^4, r^4, r^4, r^4]`) used `r = 0.912f`, which reached the `0.0001f` idle threshold on sample 100 — spilling 4 samples into a fourth 32-sample block (~2.67 ms at 48 kHz). Updating both vectors to `r = 0.907f` reaches idle at sample 95 (`8.52e-5 <= 0.0001f` at block 3), cutting the fade from 4 blocks (~2.67 ms) to **3 blocks (~2.00 ms)** while keeping nearly the same initial slope (9.3% vs 8.8% first-sample drop). Because `0x583f0`/`0x58400` are shared by `ProcessEnvVals`, this also applies to other quick-release paths such as `RampOutAllNotes`. Confirmed working on hardware on 21 December 2026.

[Back to the changelog](../README.md)
