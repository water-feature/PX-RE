# Moving the window with Center

Turning Center past an edge moves both endpoints by the same amount. The edit preserves their separation in knob units. The sample position curve makes this different from sliding a fixed number of audio frames.

## Current implementation

- [pic.py](../firmware_builder/direct/pic.py)
- [pic_recipes.json](../firmware_builder/direct/pic_recipes.json)
- [endpoint_edits.py](../firmware_builder/direct/sources/endpoint_edits.py)

## Engineering notes

The following notes cover 2.2.2.0.9. Addresses, sizes and test counts refer to those builds.

## Resulting behavior

When looping is enabled, a direct Center edit outside the selected Start/End window moves both endpoints equally until the requested Center is on the nearest window edge. Requests inside the window, or equal to an edge, leave the endpoints unchanged. Each selected layer is handled independently; unselected layers and the other oscillator are unchanged. Loop-off behavior remains stock.

Example in raw 0–999 coordinates: Start=200, End=600, Center=450. Request Center=650 and the window becomes 250–650. Then request Center=150 and it becomes 150–550. Moving back inside the translated window does not restore its earlier position. Requests are bounded to 999; translation preserves the raw End−Start gap and endpoint ordering at the rails.

The [endpoint edit handler](endpoint-editing.md) pushes Center when an endpoint crosses it and protects endpoint ordering. Turning Center moves the window in the opposite case. Custom-loop activation and existing engine/MIDI gates are preserved.

**The preserved width is a raw parameter gap, not a frame count or elapsed duration.** Sample-position mapping is exponential, so equal raw shifts can change actual loop duration and pitch. This translation adds no duration compensation and no QNX playback-geometry change. Later duration-related work is outside this implementation. In testing it was concluded that duration compensation is unnecessary for this feature as shortening size to be lower than the start/end window already provides duration compensation.

## Implementation and locations

**Patch location:** PIC controller (MIPS); QNX changes are revision metadata only.

**Patch size:** 388-byte translation helper + one 4-byte functional hook = 392 functional write-span bytes. The complete manifest covers 109 PIC words / 436 write-span bytes and 410 actual changed PIC bytes including revision/report metadata. Payload lengths are unchanged.

PIC addresses are runtime virtual addresses at base `0x9D000000`. Instruction words are stored little-endian. Ranges exclude the end. QNX version offsets below are ELF file offsets.

| Location | Implementation |
|---|---|
| `0x9D001224` | Hook word `0x0B400300`: jump to helper at `0x9D000C00` |
| `0x9D001228` | Preserve inherited `move s2,a1` delay slot |
| `[0x9D000C00, 0x9D000D84)` | 97-instruction, 388-byte Center-translation helper |
| `0x9D000D7C` | Return word `0x0B4136BF`, targeting `0x9D04DAFC` |
| `0x9D000D80` | Return delay slot `0x24020050` |

The [controller recipes](../firmware_builder/direct/pic_recipes.json) contain the emitted instruction tuples. The helper uses a 48-byte private frame and preserves arguments, saved registers and the endpoint handler’s captured-request slot.

Endpoints are stored expansion-first to maintain Start<=End throughout the update. Notifications precede the original Center setter continuation. Direct endpoint setters are bypassed to avoid recursively pushing Center. A brief endpoints-first, old-Center mismatch is accepted while the operation completes.

The shared parameter setter is at `0x9D04DACC`. Start/Center/Size/End IDs are 7/15/11/9 for oscillator 1 and `0x48/0x50/0x4C/0x4A` for oscillator 2. Parameter RAM begins at `0x8000046C`, with layer-B byte stride `0xD6E`.

Placement reuses the resolved PIC32MZ2048EFG100 vector analysis: under the verified `.8` application configuration, implemented interrupt targets lie at `0x9D000200–0x9D000258`, outside `[0x9D000C00, 0x9D000E00)`. This establishes application interrupt/exception exclusion for the configuration, not vendor ownership or independence from every possible bootloader dependency. Placement is not justified merely by FF-filled bytes.

The original change covered 109 PIC words and 410 differing PIC bytes, including Center translation and revision metadata. Remaining PIC bytes match `.8`; inherited SysEx and endpoint editing helper regions, DINIT and other existing fixes are preserved.

## Validation and hardware evidence

| Evidence | Result and scope |
|---|---|
| Center translation validation | PASS: 193,536 arithmetic/gate/layer/custom cases and 2,400 targeted entry/ABI/endpoint editing cases, executing saved candidate instructions |
| Inherited endpoint editing suites | PASS: endpoint/retreat, side-effect and redispatch checks; includes 52,224 endpoint/retreat cases |
| Final-package verification | PASS: framing, lengths, checksums, candidate equality, all five revision fields, updater gates, 130 receiver-checksum blocks and 260 valid/corrupt comparisons |
| Hardware | PASS for `.9`, owner-confirmed; detailed case-by-case coverage not recorded here |

Host checks summarize external engine/MIDI/UI/descriptor calls. They do not establish physical stack headroom, transport timing or persistence through save/reload. Hardware success does not turn those modeled checks into exhaustive physical coverage. Raw-coordinate duration/pitch drift and the brief update-order mismatch are accepted implementation properties.

[Back to the changelog](../README.md)
