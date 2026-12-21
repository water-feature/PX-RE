# SysEx reception across MIDI channels

Stock firmware drops incoming SysEx messages unless the synth is set to Omni or MIDI channel 2. SysEx messages have no channel, but the PIC ran them through its normal channel filter, which read a fixed `1` from the event queue and mistook it for channel 2. The fix bypasses the channel filter for `F0` SysEx messages.

## Current implementation

- [pic.py](../firmware_builder/direct/pic.py)

## Engineering notes

The following notes cover 2.2.2.0.3, 2.2.2.0.7. Addresses, sizes and test counts refer to those builds.

## Problem and resulting behavior

**Patch location:** PIC controller (MIPS).

**Patch size:** 32-byte trampoline + one 4-byte hook = 36 functional write-span bytes. PIC payload length is unchanged. Revision/checksum edits are separate packaging metadata.

Queued SysEx messages were incorrectly passed through the ordinary MIDI channel matcher. Their internal field 4 normally contains 1, which the matcher interpreted as MIDI channel 2. SysEx requests could consequently be rejected depending on the configured channel and Multi Mode settings.

The patch recognizes SysEx status `F0` and supplies the primary acceptance result directly. Ordinary MIDI continues through the original matcher. Downstream SysEx framing checks, including field 4 equal to 1, remain in place.

## Implementation and placement

All PIC addresses below are runtime virtual addresses with payload base `0x9D000000`. Instruction words are shown numerically; their stored byte order is little-endian. Address ranges exclude the end.

| Location | Final implementation |
|---|---|
| `0x9D0295B0` | Replace `jal 0x9D05EE4C` with `j 0x9D001200`, word `0x0B400480` |
| `0x9D0295B4` | Preserve the existing delay-slot instruction `lbu a0,4(a1)` |
| `[0x9D001200, 0x9D001220)` | Eight-word matcher trampoline |
| `0x9D0295B8` | Resume stock execution |

Trampoline words, in order:

```text
90A30005 386300F0 10600003 00001021
0F417B93 90A40004 0B40A56E 00000000
```

The trampoline reads event status from byte 5. For `F0`, it leaves `v0=0` and returns to the stock continuation. Other statuses call the original matcher, which retains its primary/additional-channel/rejection results of 0/1/2. The preserved hook delay slot and trampoline delay slots are part of the implementation.

The functional patch occupies 32 helper bytes and one four-byte hook, without growing the payload. Placement is after startup's unconditional transfer and before DINIT descriptors beginning at `0x9D001480`. Recorded vector, DINIT and reference checks support this placement within the supplied image; they do not exclude every possible computed reference.

The [PIC generator](../firmware_builder/direct/pic.py) embeds the trampoline words directly; there is no separate assembly source. Preserve the helper, hook and delay slot when integrating later features.

## Validation evidence

These are recorded offline results; no feature matrices were rerun during documentation cleanup.

| Check | Recorded result | Scope |
|---|---|---|
| Channel gate | PASS: 8,704 executions across 4,352 inputs | Ordinary MIDI unchanged; only F0 bypasses filtering |
| Command-6 reply | PASS: identical 4,688-byte replies in all 34 candidate channel/Multi combinations | Transport mocked; zero parameter fixture; one DSP load supplied |
| Layer differential audit | PASS: 512 pairs; identical call arguments, non-stack writes and returns | Direct callees mocked; 1,024 interpreter executions, 1,020 Unicorn crosschecks; four cases lack a completed Unicorn crosscheck |
| PIC staging | PASS: 130 blocks, 129 × 4,096 plus 2,400 bytes | Queue, serial flash, timing and UI modeled |
| Hardware | PASS, owner-reported for `.3` and `.7` | `.3` successful testing confirmed by owner; additional stock rollback reproduced failure, and `.7` install and power cycle restored the channel-10 request |

[Back to the changelog](../README.md)
