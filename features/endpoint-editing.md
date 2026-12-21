# Endpoint edits, linked layers and Center modulation

There are two different paths into the same window. Panel edits change stored parameters on the PIC. Modulation changes the playback window on QNX without writing those changes to the preset. Testing just the knobs misses the second path.

## Current implementation

- [endpoint_edits.py](../firmware_builder/direct/sources/endpoint_edits.py)
- [pic.py](../firmware_builder/direct/pic.py)
- [center_modulation.c](../firmware_builder/direct/sources/center_modulation.c)
- [center_modulation_hooks.s](../firmware_builder/direct/sources/center_modulation_hooks.s)

## Engineering notes

The following notes cover 2.2.2.0.8, 2.2.2.1.12. Addresses, sizes and test counts refer to those builds.

## Original fix - 2.2.2.0.8

**Patch location:** PIC for the original .0.8 endpoint/linked-layer fixes; QNX for the .1.12 LFO-to-Center follow-up.

**Patch size:** Original PIC fix: 300 helper-code bytes + 48 hook bytes = 348 functional write-span bytes (helpers occupy a 372-byte extent with untouched gaps). QNX follow-up: 859 code/constant bytes + a 12-byte hook, 188 unwind bytes and 16 added index bytes, all within inherited reservations; versus .1.11, 951 QNX bytes and two PIC revision bytes differ. No payload growth.

Start/End edits that strictly cross Center push stored Center to the accepted endpoint when looping is enabled. Retreat leaves Center where it was pushed; equality does not push. Loop-off edits retain Center. The same patch fixes stock linked-layer endpoint ordering: an absolute linked request is evaluated independently against each layer's own opposite endpoint, preserving Start<=End even when A/B have unequal windows.

[Direct Center movement](center-moves-window.md) arrived in `.0.9`. The original `.0.8` change preserved stock Center and Size behaviour, raw coordinates and descriptor limits.

### Start > End bug when editing both layers

**Fixed in 2.2.2.0.8; owner-confirmed hardware PASS.** In stock firmware, editing Start or End with both layers selected could invert one layer's window when A and B had different endpoint limits. Start could exceed End, or End could fall below Start.

The patch preserves the original absolute requested value and evaluates it independently against each layer's own opposite endpoint. A retains its stock ordering checks; B receives an ordering check before descriptor limiting, storage and notification. A's accepted/clamped value is not substituted for B's original request. Both layers retain `Start <= End`; equality is allowed. This protection applies with looping on or off and is separate from the loop-on Center-push behavior.

For example, if A has End=800 and B has End=400, a linked Start request of 600 can be accepted as 600 in A while B is limited to its own End of 400. B must not inherit A's accepted 600 and become inverted. This illustrates the per-layer rule, rather than an additional reported hardware fixture.

The request-capture hook is at `0x9D04DAF4`; the B-ordering hook is at `0x9D04DFA0`, entering helper `0x9D001240`. The validation below covers unequal layer windows, both endpoint directions, linked versus individual edits and retreat. The owner confirmed the ordering fix working on hardware.

### PIC patch map

PIC addresses are runtime virtual addresses with base `0x9D000000`; instruction words are stored little-endian. Ranges exclude the end.

| Hook | Destination / purpose |
|---|---|
| `0x9D04DAF4` | `0x9D001220`, capture original full-width absolute request |
| `0x9D04DFA0` | `0x9D001240`, order layer-B request before limiting/storage |
| `0x9D04DE68` | `0x9D0012C0`, layer-A endpoint adapter |
| `0x9D04DFBC` | `0x9D0012F0`, layer-B endpoint adapter |
| `0x9D04DCC4`, `0x9D04E2D0`, `0x9D04E420`, `0x9D04E4D4` | Jump to `0x9D04E4EC`, preserving original NOP delay slots |
| `0x9D04DBFC`, `0x9D04DDE8`, `0x9D04E45C`, `0x9D04E498` | Jump to `0x9D04E4B0`, preserving original NOP delay slots |

The four main hooks preserve their original delay-slot operations, including endpoint storage. Inserted helper ranges:

| Helper | Range | Bytes |
|---|---|---:|
| Request capture | `[0x9D001220, 0x9D00122C)` | 12 |
| B ordering | `[0x9D001240, 0x9D00129C)` | 92 |
| A adapter | `[0x9D0012C0, 0x9D0012E8)` | 40 |
| B adapter | `[0x9D0012F0, 0x9D001318)` | 40 |
| Shared Center push | `[0x9D001320, 0x9D001394)` | 116 |

These total 75 instructions/300 code bytes within a 372-byte extent including untouched gaps. Twelve hook words occupy 48 bytes. Placement is within `[0x9D001220, 0x9D001480)`, preserving SysEx at `[0x9D001200, 0x9D001220)` and DINIT at `0x9D001480`. Payload length is unchanged.

The original 32-bit `a3` request is saved at existing frame `SP+0x10`, beyond the four-argument home area and before saved registers at `+0x14`. Recursive setters use separate 48-byte frames. Layer B uses its own accepted request before descriptor limiting, storage and notification. Center storage/output precedes the corresponding endpoint output; A completes before B. Existing custom-loop calls and engine/MIDI gates are preserved. Inhibited output still permits ordered storage and Center push.

The [endpoint instruction tables](../firmware_builder/direct/sources/endpoint_edits.py) feed the [PIC generator](../firmware_builder/direct/pic.py). The original patch covered 90 PIC words and 340 differing bytes: inserted code, 12 site words and three revision words. QNX changes only its two revision bytes; voice-stealing, fade and completion implementation bytes are preserved.

### Recorded validation and hardware result

- Instruction validation: 52,224 endpoint cases, each followed by retreat; 1,632 direct-Center equivalence checks; 48 custom-side-effect comparisons; 1,280 linked-vs-single-part comparisons; 24 Size/custom-control checks.
- Version verification: decoded application/PIC gates, reply packing and report/formatter arguments.
- Package verification: exact byte accounting, framing, checksums, unchanged inherited regions, 130 PIC blocks and 260 valid/corrupt checksum comparisons.
- **Hardware PASS:** the supplied branch handover records owner confirmation that Center push and linked ordering both work. The original pre-hardware reports retain historical pending labels.

## Center modulation follow-up - 2.2.2.1.12

**Patch location and size:** QNX; 859 code/constant bytes, a 12-byte hook, 188 unwind bytes and 16 added index bytes within inherited reservations. PIC changes are two revision bytes only; no payload growth.

LFO Center modulation bypassed manual PIC translation, so playback confined Center within unchanged effective endpoints. The final follow-up adds a stateless QNX producer adjustment. With Loop on, primary Center modulation crossing the effective ordered Start/End window translates both effective endpoints equally in raw coordinates. Each pass starts from stored parameters and current modulation: endpoints return as modulation retreats. There is no remembered translated window or preset write.

Only two playback-bank values are written. Both Center lanes, direction, Size modes, manual Center and endpoint behavior and the existing fade and completion fixes remain. Loop off, zero primary Center modulation (including signed zero), in-window/equality cases, nonfinite modulation and inverted effective endpoints retain the existing bank. Endpoint modulation participates in the effective window, but endpoint modulation alone with zero primary Center modulation does not trigger translation. Raw translation does not imply constant frame duration under exponential mapping.

## Loop-window squashing - investigation retained, no implementation

**Abandoned on 8 October 2026.** Inward Start/End edits can compress the effective loop, including in Sync mode. Note that this behaviour is present on factory firmware too. The investigated enhancement would stop inward endpoints before compression, retain outward movement and existing push behavior, and allow modest conservative early stopping. Neither the original endpoint change nor `.1.12` implements that enhancement. Stateless Center translation does not solve endpoint squashing.

The investigation progressed through these approaches:

1. **PIC-local mapped Size limit:** attractive for Regular mode, but PIC lacked complete per-sample/rate geometry for Pitched and Sync. Raw parameter distance was insufficient to preserve effective loop length across modes.
2. **Cached QNX required width:** calculate a conservative requirement in QNX, return it to PIC, and bound inward edits without blocking the setter. It required complete selectable sample/header coverage, independent layer/oscillator association, retained/pending voice accounting, cache invalidation and transport freshness. Rejected/equal edits must not accidentally activate Custom mode; native-to-Custom transitions also require compatibility checks.
3. **Playback-rate cap reservations of 4/8/32:** these are real playback-branch bounds, but reserving them could consume excessive window width. The final proposal superseded cap-based endpoint reservation with tighter paired sample/rate calculations.
4. **Exact pre-clipping geometry:** Read has the requested integer length before `0x3FAA6`; UpdateLoc has its counterpart before `0x41A3B`. A pure geometry helper could reproduce that arithmetic for explicit contexts. Pairing each sample length with its own rate avoids artificial excess from combining unrelated maxima. It still cannot cheaply guarantee useful protection for every possible future note, pitch/tempo/modulation change or unloaded alternative without defined coverage and timely refresh.

The latest design recommended cached required width from paired context geometry, keeping Regular and per-sample Pitched calculations and using actual rates plus a verified future-note envelope for Sync. Wider requirements can be physically genuine: a scalar protecting a much faster future note cannot also guarantee narrow-window travel for the current slower note. Restricting protection to a declared note/pitch domain would be a separate behavior choice; it was not adopted.

Reported arithmetic examples include 7,200 alternating inward edits and 14,400 paired-context comparisons with zero decreases in fixed synthetic contexts. Earlier cap-based calculations reported 48,000 requests and 288,000 comparisons. These were in-memory checks with no saved script/result artifact; they are not independently reproducible validation, measured instrument usability or hardware evidence.

Unresolved at abandonment: real paired sample-header/reachability coverage, silent/unloaded alternatives, static pitch/selection factoring, retained old/pending rate lifetimes, tempo/modulation scope, cache publication/invalidation ordering and practical travel. No patch, reserved-output `.1.0` package or squash-limit hardware result exists. Historical instructions to continue analysis or reserve `.1.0` in the retained revisions are superseded by abandonment.

[Back to the changelog](../README.md)
