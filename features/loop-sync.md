# Shorter loop sync divisions

The stored values for 1/32 and 1/64 come after the old values, but the encoder needs to put them before 1/16. The audio mapper and the display renderer also interpret those values independently. That is how a working 1/64 loop could initially look almost full width.

## Current implementation

- [loop_sync.s](../firmware_builder/direct/sources/loop_sync.s)
- [pic.py](../firmware_builder/direct/pic.py)
- [pic_recipes.json](../firmware_builder/direct/pic_recipes.json)
- [qnx.py](../firmware_builder/direct/qnx.py)

## Engineering notes

The following notes cover 2.2.2.2.1, 2.2.2.2.2. Addresses, sizes and test counts refer to those builds.

## Encoding and editing contract

Sync IDs are `0x1d` and `0x5e`. Raw 0–15 preserve their original meaning; raw 16 = 1/32 Step, raw 17 = 1/64 Step. Relative logical order is `[17,16,0,1,...,15]`. Absolute setters, stored presets and wire representation retain raw encodings. Both Layers derives the result from Layer A, then uses existing setter layer handling.

The common editor supports 13 identified Sync-capable relative routes (dedicated, generic and MIDI). Its replacement uses a compact ID gate and rank conversion, retaining the pinned signed-add/clamp helper. For valid raw values, rank is raw+2 for raw<16, otherwise (raw+2) XOR 19. Inverse is rank-2 for rank>=2, otherwise rank XOR 17.

Register allocation avoids changing s0/s1/s2, eliminating redundant saves/restores. Caller-saved state survives only because the pinned clamp helper writes v0/v1; this dependency must be rechecked when rebasing. The Type selector wrapper, 32-byte frame, RA at SP+0x1c and maximum argument at SP+0x30 remain.

## In-place PIC layout

**Patch location:** Both PIC controller (MIPS) and QNX application (x86-64). PIC supplies selection/labels/validation/geometry; QNX supplies the shorter audio-loop mapping.

**Patch size:** Initial .2.1 PIC layout reuses the 156-byte editor and 88-byte display region, plus two 2-byte bound fields. QNX mapping uses 136 code bytes + 20 constant bytes and a 7-byte hook, with associated unwind/index edits. Final .2.2 geometry correction writes 132 instruction bytes in existing PIC blocks; versus .2.1, 113 functional PIC bytes differ (120 whole-package bytes including metadata). Neither stage grows the payloads.

| Range / address | Change |
|---|---|
| `0x9d04fa74–0x9d04fb10` | 152 active bytes plus 4-byte unreachable NOP inside original 156-byte editor |
| `0x9d060278–0x9d060298` | 32-byte label formatter entry |
| `0x9d062074–0x9d062088` | Two ten-byte NUL-terminated labels |
| `0x9d062088–0x9d06209a` | 18 unsigned byte offsets replacing 16 word pointers |
| `0x9d06209a–0x9d06209c` | Alignment |
| `0x9d06209c–0x9d0620ac` | 16-byte append/epilogue continuation |
| `0x9d0475f4`, `0x9d047900` | Sync maximum halfwords 15→17; default remains zero |

Display uses 88/96 bytes; remaining eight bytes are not borrowed. Original division strings and separate table/formatter at `0x9d062034` / `0x9d060718` remain. Display lookup requires validated raw 0–17; arbitrary corrupt/unchecked values were not made safe.

## QNX audio mapping

Existing mapper hook is ELF file offset `0x1ae55–0x1ae5c` (Ghidra address `0x0011ae55`); helper file offset `0x101700–0x10179c` (Ghidra `0x00201700`), 136 code bytes plus 20 constant bytes. Old values replay displaced code and retain original mapping, modulation scale and clamps. New values interpolate across 1/64, 1/32 and 1/16 with the existing runtime multiplier, then rejoin BPM/duration handling.

FDE at `0x10277c–0x1027b4`; index count at `0x103008`; added index entry at `0x104c74–0x104c7c`. Related unwind/section sizes change; PT_LOAD records and image length remain unchanged. Final geometry correction requires no QNX functional change, only version metadata.

## Placement and compatibility

The retained PIC implementation replaces only established occupied editor/display/renderer ranges. It does not allocate the unexplained `[0x9D000E00,0x9D000EC0)` interval, compact Center and browsing, extend the PIC image or modify bootloader code. Historical alternate layouts and allocation reviews are archived privately.

Old presets retain their raw0–15 meanings. New raw16/17 presets are **not fully backward compatible**: inspected older PIC recall resets them to default0, while older QNX clamps them to15. A matched sync-aware PIC/QNX pair is required. Absolute storage and transport keep raw values; only relative editing permutes the logical order.

Recovery independence was not proved. The owner accepted the same general recovery uncertainty as other application patches; hardware feature acceptance does not establish bootloader/dependency isolation. Display lookup assumes validated raw0–17 and does not harden arbitrary corrupt RAM.

## Final graphical window implementation

**Patch location and size:** PIC; 132 instruction bytes written within existing renderer blocks, with 113 actual functional byte differences versus .2.1. QNX audio mapping is inherited unchanged; its revision metadata is updated.

The actual PIC renderer `0x9d03ad9c` reads object width ID +0xb4, raw parameter RAM and shared metadata maximum. It does not use QNX loop duration for this width.

Legacy half-width: `floor(246*(raw+1)/(2*(maximum+1)))`. With maximum 17, raw 16/17 produced 116/123 pixels. Old values also became slightly narrower. The page configuration `0x9d03ce4c` assigns instrument offset+0x1d, identifying both Sync IDs.

The final `.2.2` implementation changes only occupied renderer blocks `0x9d03b0a0–0x9d03b104` and `0x9d03b55c–0x9d03b57c`; residual bytes through `0x9d03b5b0` remain unchanged. It restores old denominator 32 for Sync raw 0–15. New raw 16 uses 246/64 => half-width 3 pixels; raw 17 uses 246/128 => 1 pixel. Legacy 1/16 is 7 pixels, 1/8 is 15 pixels. This preserves schematic legacy geometry, not a new exact duration visualization.

Center/Start/End clipping and drawing calls stay unchanged. Non-Sync arithmetic and ID0x0b exception retain quotient/remainder and zero-denominator trap. The implementation uses 33 words/132 bytes across original 184-byte blocks. Independent assembly and scoped comparisons passed. User subsequently confirmed the corrected build worked great and feature was complete.

## Validation record and limits

.2.1 independent verification: Ghidra 12.1.4, MIPS:LE:32:default, assembled/disassembled 51 proposed words. Scoped execution: 151,488 Sync cases, 72,114 non-Sync comparisons, 12,624 BPM comparisons, 30 setter context cases; 2,592 executions from all 13 relative call boundaries. Display: 54 executions. Absolute validator: 131,072 cases; preset validator: 256; transport packer: 108.

QNX host/Rosetta execution: 524,752 old bit-exact and 65,594 new mapping cases, eight BPM and thirty runtime-scale checks. All 910 indexed FDEs validated structurally. 130 PIC transport blocks passed checksum arithmetic, including 260 valid/corrupt comparisons; re-extraction/trailers/layout validated.

.2.1 total baseline package diff was 428 bytes: 230 PIC functional, 190 QNX functional, 2 PIC version, 2 QNX version, 2 header, 2 checksum. This is **not the final .2.2 diff**.

Final `.2.2` emitted-byte validation checks all 33 words, 16,330 width cases and 3,024 additional cases executing original getters, clipping and drawing-call argument construction. Only final drawing I/O is intercepted in the latter checks. Exact byte accounting preserves all QNX audio/unwind code and PIC code outside geometry/version scope. Hardware confirmation covers sonic behavior and the corrected graphical feature; full individual MIDI/storage/recovery test coverage is not inferred.

[Back to the changelog](../README.md)
