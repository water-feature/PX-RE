# Sample-end fade and pitch modulation

A hard stop at a nonzero sample value makes a discontinuity even if the amp envelope is still open. The reader predicts the endpoint and fades the output before it gets there. Pitch modulation required a second fix because the playback rate can change while the endpoint stays the same.

## Current implementation

- [sample_fade.c](../firmware_builder/direct/sources/sample_fade.c)
- [sample_fade_adapters.c](../firmware_builder/direct/sources/sample_fade_adapters.c)
- [sample_fade_hooks.py](../firmware_builder/direct/sources/sample_fade_hooks.py)
- [final_helpers.py](../firmware_builder/direct/final_helpers.py)

## Engineering notes

The following notes cover 2.2.2.0.5, 2.2.2.1.11. Addresses, sizes and test counts refer to those builds.

## Original implementation and retained fade policy

**Patch location:** QNX application (x86-64). The .1.11 PIC changes are version metadata only.

**Patch size:** Original .0.5: 11,269 code/constant bytes, 3,028 unwind bytes including terminator, and a 6,916-byte combined unwind index; reservations are 12/4/8 KiB respectively. Final .1.11 correction adds 130 helper bytes within inherited reservations, with no image-length growth; versus .1.10, 285 QNX bytes and two PIC revision bytes differ (291 whole-package bytes).

Non-looping sample playback could click at its selected end in forward playback or selected start in reverse playback while the amp envelope remained open. The reader stopped supplying source audio and filled with zeros while interpolation/filter history continued at the existing gain.

The reader applies one shared output fade after interpolation and oscillator filtering, before gain routing. Both work channels receive the same envelope. The default duration is 5 ms: 240 output intervals at the firmware's 48 kHz output rate. It predicts the first output influenced by terminal input and completes the fade at the preceding 32-output block boundary, up to 31 outputs early.

Looping playback bypasses the fade. So do selected regions whose total playback duration is at most the configured fade duration: eligibility requires source length greater than `240 * rate` at the default setting. Invalid rates bypass prediction. When startup or a late control change leaves less time, the available ramp is shortened and normalized to start at unity; playback is not extended to manufacture a full fade.

Rate and selected-start/end requests are deferred only during the audible ramp, for at most its configured output duration. Latest request wins. Direction, seeks and loop-mode changes remain immediate. Error or unavailable-output returns release an active hold without advancing the rendered clock. No raw PCM, resampler ring or filter history is rewritten. The later `.1.11` correction below preserves this fade policy while fixing rate-modulated endpoint prediction/completion.

An unchanged completed configuration stays at zero gain to prevent tail rebound. The initial fade implementation still allowed endpoint edits to resume playback. The [completion guard](sample-tail.md) prevents this once the reader has consumed the last frame.

## Endpoint clicks under pitch modulation — final correction in 2.2.2.1.11

**Patch location and size:** QNX; 130 helper bytes within the inherited reservation, 285 changed QNX bytes versus .1.10. PIC changes are two revision bytes only; no image-length growth.

**Hardware PASS, owner report dated 8 October 2026:** `.1.11` resolves the reported LFO-modulated sample endpoint clicks. Individual cases from the hardware sequence were not separately reported.

Pitch modulation exposed two rate-sensitive conditions. Buffered endpoint metadata was required to match the current playback rate exactly, although its source-region coordinates remained valid. Also, after the fade completed, a rate-only change could clear its completed-silence state. Because the fade finishes before terminal source/filter influence, removing that state could restore nonzero audio when there was no remaining opportunity to fade again. Tiny rate steps, including approximately one part per million in the modeled fixture, were sufficient.

The final implementation includes both changes:

- Endpoint identity compares selected bounds, direction and loop state independently of rate. Prediction still uses the actual current playback rate; exact control-rate comparisons and active-ramp holds remain in place.
- Core apply and adapter GEOM preserve completed-fade silence for rate-only changes to the same source region, while updating the effective playback rate. Genuine region/direction/loop changes retain cancellation. Note/reset, pre-completion holds and completion guard's completed-reader lifecycle remain intact.

Fade maximum remains 5 ms and existing tiny-region eligibility is unchanged. Sample encoder acceleration is identical to the `.1.10` baseline; PIC changes are only two revision bytes and FPGA is unchanged. This correction does not globally ignore rate changes or introduce a new audio envelope.

### Hardware regression recipe

The original `.1.11` sequence uses an init patch with a single sample oscillator, looping off, a region longer than 5 ms, long release, and a slow sawtooth targeting Inst1Freq. Compare depths 0, 1 and larger values, then isolate and repeat on Inst2Freq. Completed playback should remain silent without a returning click/burst while pitch tracks modulation before completion.

Additional cases cover LFO slope/reset and triangle/sine; low/high pitch and slow/faster modulation; mono/stereo and forward/reverse; active/post-endpoint geometry and loop edits; long release, repeated notes, voice stealing, preset reload/reset and linked layers. Compare regions below/around/above 5 ms without expecting new tiny-region eligibility, and confirm inherited sample-encoder acceleration remains unchanged. In the combined firmware, retrigger a completed reader rather than expecting an endpoint edit to restart it.

[Back to the changelog](../README.md)
