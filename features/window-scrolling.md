# Clicks while scrolling a loop window

Moving a loop boundary across the playhead can put the next rendered frame halfway through a crossfade. Starting at that calculated blend jumps straight to a mixture the listener never heard building up. The correction uses the frames left before handoff to introduce the incoming side.

## Current implementation

- [window_scrolling.c](../firmware_builder/direct/sources/window_scrolling.c)
- [window_scrolling_hooks.s](../firmware_builder/direct/sources/window_scrolling_hooks.s)
- [qnx.py](../firmware_builder/direct/qnx.py)

## Engineering notes

The following notes cover 2.2.2.1.15. Addresses, sizes and test counts refer to those builds.

**Hardware: PARTIAL SUCCESS:** Window-scroll clicks were substantially reduced, but residual clicks remain, especially with several notes held. The .1.16 experiment produced no detectable improvement over .1.15 in the reported hardware test.

The later `.1.16` minimum-fade experiment passed host checks but produced no detectable improvement over `.1.15` on hardware in Regular mode with Crossfade 255. It is not the retained implementation. The subsequent feature chain continues from `.1.15`.

## Problem and reproduction

Moving Center against playback with shorter loop settings can click: moving left during forward playback, or right during reverse playback. The issue was observed in Regular mode and across all three FwdRev settings. A useful reproducer is Start 0, End 999, Loop on, an approximately 250 ms window, and Crossfade 255 (though Crossfade appears to have no effect here). Around 500 ms the problem decreased; this is an observed trend, not a fixed safe threshold. Pitched mode was clean in the tested sample above approximately Crossfade 50; Sync was clean under its existing minimum constraints.

This correction applies to ordinary loop crossfades. The [sample-end fade](sample-end-fade.md) handles unlooped playback.

When an edit places the playhead partway into an ordinary fade, the inherited calculation can introduce an incoming contribution immediately. The retained correction starts a newly entered fade at outgoing-only audio. With N >= 2 available frames, progress is `k/(N-1)` and the final frame is exactly incoming audio. It preserves the inherited blend law, outgoing source timeline and actual handoff position.

Read stages the origin; Update commits it only after positive actual consumption. Discarded renders do not commit it. Ownership lasts only while the splice identity remains valid. Seeks suppress a new correction while preserving an already owned envelope until consumption changes its identity. Already active unowned splices and forced fade paths retain inherited behavior.

For reverse bounce, the first incoming read is aligned to `2*A-P`, matching Update's trajectory regardless of render size. This happens before LocalRead, without a duplicate read or an extra audio buffer.

Each reader gains 16 bytes at the end of its existing endpoint allocation (`0x500` → `0x510`): flags and staged geometry. Constructor initialization, Close and successful Open reset validity; the original destructor frees the extended allocation. Endpoint cloning copies only the original `0x500` bytes. The committed origin uses the existing retained-envelope start at reader offset `0x10`. There is no reader-object layout change, shared state table or allocation during Read/Update.

The build hooks Read `0x3F840`, Update `0x41870`, Close `0x42510`, Open `0x42CD1`, endpoint allocation and the affected fade/reverse-read call sites. New text starts at `0x1012C0`; new unwind data starts at `0x1025A4`. All 899 inherited unwind entries remain, with ten new entries. ELF file size and PT_LOAD mappings remain unchanged. Inherited fade, completion and Stretch code and frames remain byte-identical to `.1.12`.

## Verification and limits

Saved host results execute the emitted `.1.15` code through an x86_64 ctypes harness. They are not a simulation of the correction itself, but the geometry edits, source data and producer timing are synthetic.

- 162,528 phase trials, including 6,900 corrected entries and complete transitions. Entry and final handoff excess relative to the respective source's adjacent sample were zero. Worst transition step decreased from 20,834 to 754 PCM counts in this sweep.
- 32 lifecycle configurations, 32 source-sequence/handoff cases and 32 repeated-edit/tail cases passed. Partitioned PCM differed by at most one count.
- 96 no-edit cases, 96 preservation cases and 48 FwdRev cases passed. Storage, lifecycle, seeking and independent-reader checks passed.
- 43,528 inherited Center fixture cases passed against the emitted image.
- 16,000 short-distance tests establish a limit: zero available frames retain inherited behavior; one frame cannot preserve both arbitrary endpoints continuously; two frames may concentrate the entire content change into one step. The worst measured step at N=0/1/2 was 23,976 counts.

**Short fades are a possible limitation, not the established cause of the remaining hardware clicks.** The real panel-to-reader delivery path has not been reproduced by the host sweep. Multi-reader probes did not establish shared-state corruption and do not reproduce the full hardware control path.

## Remaining investigation

Trace actual `.1.15` panel-message delivery through `WritePlaybackParams` (`0x3CA40`), `ClientProcessStream` (`0x3CB50`), Read (`0x3F840`), geometry dispatch (`0x3FC18`) and Update (`0x41870`). Correlate endpoint-bank geometry, committed cursor, direction, flags, remaining fade frames and PCM at entry/interior/handoff with resampler consumption. Establish how paired Center values, dirty controls and bank timing reach held voices. The existing host tests directly install synthetic geometry and cannot establish this timing. No further candidate should be described as resolving the hardware issue on host evidence alone.

[Back to the changelog](../README.md)
