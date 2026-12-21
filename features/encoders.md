# Encoder acceleration and display responsiveness

One fast turn could move a menu selection too far. Simply discarding the magnitude would also discard genuine detents. The PIC now replays accumulated movement one unit at a time for general controls. The four sample controls keep their faster travel. Display transfers needed a separate fix.

## Current implementation

- [pic.py](../firmware_builder/direct/pic.py)
- [pic_recipes.json](../firmware_builder/direct/pic_recipes.json)
- [mips.py](../firmware_builder/direct/mips.py)

## Engineering notes

The following notes cover 2.2.2.1.4, 2.2.2.1.6, 2.2.2.1.7, 2.2.2.1.10. Addresses, sizes and test counts refer to those builds.

## Accepted behavior

The PIC decoder removes speed-dependent acceleration from general/menu encoders and preserves accumulated canonical movement through individual signed-unit events. The dedicated sample Size, Center, Start and End encoders regain factory acceleration in 2.2.2.1.10. Type and Instrument browsing remain unaccelerated. Mod-matrix Amount acceleration was discussed but was not implemented in the available evidence.

The .1.10 sample-acceleration refinement was implemented and reported working on hardware. These reports supersede the original handovers' build-time hardware-not-verified statements; they do not imply exhaustive hardware coverage.

## Investigation and original implementation

**Patch location:** PIC controller (MIPS) for decoding, dispatch, metadata reads and display; QNX edits are revision metadata only.

**Patch size:** Stage-specific write spans: .1.4 decoder/service 160 bytes (146 actual changed values); .1.6 metadata reads 84 bytes (73 changed); .1.7 display 240 bytes (229 changed), including 192 helper bytes. Final .1.10 refinement: 416 functional span bytes + eight revision-span bytes, with 328 actual changed PIC bytes and 333 package bytes versus .1.9. These are successive baseline comparisons, not a cumulative byte total. No payload growth.

Acceleration originated in the PIC encoder decoder at 9d07a298, rather than QNX. The fast path adds weighted magnitudes and accepts extra noncanonical transitions. Movement is also legitimately accumulated in signed encoder record offset +8. Some UI consumers use the entire delta; others consume only its sign. Removing source acceleration alone would leave sign-only consumers collapsing several genuine counts into one step.

## Accepted releases and responsiveness improvements

| Revision | Change and outcome |
|---|---|
| .1.4 | Packaged global canonical decoding and atomic unit replay; owner reported almost perfect behavior with residual very-fast Type/Instrument catchup. |
| .1.6 | Built from .1.4. Reads valid 64-byte sample metadata in one SPI transaction rather than 64 separate transactions. Owner still reported lag. |
| .1.7 | Stable primary display frames: render all dirty sample fields only when both transfers are idle; preserve primary buffer while transfer runs; retain new dirty flags for the next frame. Owner reported improvement and accepted good-enough behavior. |
| .1.10 | Built on .1.9, preserving Stretch and inherited behavior; restores acceleration for four dedicated sample encoders. Owner confirmed working on hardware. |

The accepted `.1.7` solution retains complete snapshot replay and protects display-buffer ownership during transfer.

The .1.6 metadata change uses the existing destination and formatting, retains dependent attribute semantics and bounded polling, and adds no RAM/helper cave. Its valid-record change is73 differing byte values /84 write-span bytes. Enabled Instrument can still refresh metadata twice; reducing transactions is not proof of measured latency.

The .1.7 renderer guard and page/blank/resume/general-clear wrappers occupy 192 bytes in [9d0013ac,9d00146c). The raw change is 229 differing byte values /240 write-span bytes. No new RAM, queue, IRQ masking or stack depth. Page/blanking boundaries cancel obsolete primary transfers before buffer changes. This is not a claim of atomically displayed physical page transitions. Ownership auditing retained36 unresolved indirect sites.

Reported .1.7 validation includes 8,256 active-primary guard cases,774 active-secondary cases,64 render masks, cancellation/prologue equivalence, sustained input, page transitions and secondary fairness; packaging includes22 updater-gate cases and130 transport blocks /260 valid-corrupt comparisons. Drawing/OLED bodies were modeled summaries, not physical I/O emulation.

## Sample encoder acceleration refinement (.1.10)

| Control | Physical encoder ID |
|---|---|
| Size |4|
| Center |5|
| Start |18|
| End |19|

These IDs accelerate in every assignment mode using original timing, warm-up and gain rules. Their full atomic snapshots dispatch once; other IDs retain unit replay. Size alternate assignments retain descriptor maxima. No additional RAM, stack usage or PIC payload growth was reported for this refinement. QNX changes are version metadata only; FPGA unchanged.

Reported host checks: 80,640 decoder cases,1,323 service cases,180 numeric routes, patch/ABI and package/checksum/modeled updater checks. The table below lists the replacement ranges.

## Exact .1.10 implementation map

All addresses are PIC virtual addresses; ranges end exclusively. The `.1.10` builder starts from the exact `.1.9` PIC and accounts for every changed byte:

| Location | Write span | Purpose |
|---|---:|---|
| `0x9D07A298–0x9D07A400` | 360 bytes | Decoder with original acceleration policy for physical IDs 4, 5, 18 and 19; canonical unaccelerated policy for other IDs |
| `0x9D07A440–0x9D07A468` | 40 bytes | Snapshot classifier selecting full dispatch versus unit replay |
| `0x9D07A244–0x9D07A24C` | 8 bytes | Full-snapshot continuation |
| `0x9D07A4B8–0x9D07A4C0` | 8 bytes | Unit-replay sign hook |
| `0x9D001394`, `0x9D0013A0` | 4 bytes each | Revision component 9 → 10 |

The six write spans contain 328 differing PIC byte values including revision metadata. Candidate PIC SHA-256 is `6622acc21ba805bd6049ba639b60399dde77e299048cabf2865d56892dc8c145`. All Stretch helper pieces are compared against their baseline bytes. Additional RAM, stack depth and payload growth for this refinement are zero; the reported remaining code margin is 28 bytes.

The `.1.10` package changes two QNX revision bytes (`0x1F4E3`, `0x250EF`), with no QNX behavior change. Overall package differences total 333 byte values. Full exact before/after spans are in the patch manifest; saved package results record component identities and checksum checks.

## Hardware result and regression scope

**Hardware PASS:**  `.1.7` and  `.1.10` have been successfully tested on hardware. Saved tests are separate from these qualitative device reports; no latency or CPU headroom measurements are recorded.

Regression scenarios cover slow/fast turns, reversal, bounds, Size/Center/Start/End, both instruments and A/B/Both layers, Size modes and alternate assignments. Type/Instrument and mod-matrix Amount retain unaccelerated behavior. Check menu movement, stable display updates and inherited Stretch functionality. Mod-matrix Amount acceleration was discussed but was not implemented.

[Back to the changelog](../README.md)
