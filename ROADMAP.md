# Firmware roadmap

These are proposals. Priorities can change as we test feasibility on the instrument. See the [changelog](README.md) for implemented features.

## High Priority

- **Screen Lock**
  - Hold `Revert` + press `Show` to lock the OLED screen on the current soft-knob page (both buttons light up); press either button to exit.
  - Allows tweaking parameters across different sections simultaneously (e.g., `Hack` + filter cutoff, or Instrument tone + envelope decay) without the display jumping away.

- **Free-Running Looped Samples**
  - Option for looped samples to run continuously rather than retriggering from the start on every keypress (eliminates unison phase thump on short/looped samples).

- **Sample Fine-Tuning / Slop Scaling Fix**
  - Fix overly coarse pitch modulation scaling on sample oscillators in the mod matrix and Slop (currently even minimal modulation detunes samples too aggressively).

- **Patch Name Visibility (Save & Compare)**
  - Show the existing patch name in the destination slot when saving (so you aren't "flying blind").
  - Show the patch name when Compare mode is active.

## Planned

- **Vintage Knob & Slop Overhaul** 
  - Per-voice component tolerance offsets (pitch, filter cutoff, VCA level, envelope A/D/R) rather than continuous LFO wobble.
  - Must affect **both digital oscillators and sample instruments**.
  - Candidate placement: `VCA > Vol/Pan` tab, Soft Knob 3 (`NRPN 394`, `0–100`, default `0`, Layer A/B independent, live effect).
  - Expose **Voice Number** as a mod matrix source (covers custom per-voice routing without needing split Vintage targets).
  - *Resolved (`Slop 3` / `Slop 4`):* The PX has 4 independent per-voice slop generators (`Slop Osc 1`, `Slop Osc 2`, `Slop 3`, `Slop 4`). `Slop Osc 1/2` are hard-wired to Osc 1/2 pitch via the `Osc Slop` knob; `Slop 3` and `Slop 4` are two extra unlinked per-voice drift generators available only as mod matrix sources (for routing to filter, envelopes, sample start, or `Inst 1/2 Freq`). Their scaling into `Inst 1/2 Freq` is way too coarse (even amount `1` is too strong; `>2` goes wildly out of tune) because there is no `Inst Fine Tune` mod destination.

- **Variable Envelope Slope / Snappiness**
  - Per-envelope variable curve/snappiness control for each envelope (rather than fixed synth-model presets).

- **Arpeggiator & Sequencer Gate Length**
  - Default arpeggiator note length to `100%` of the step (stock is `50%`).
  - Add per-program parameters on the Arpeggiator `BPM/Div` tab (Layer A/B independent, saved per program):
    - **Soft Knob 3 — Arp Gate** (`10–100%`, default `100%`, `1%` per click, NRPN `10–100` where `0 = 100%`)
    - **Soft Knob 4 — Seq Gate** (`10–100%`, default `100%`, releases 1 clock tick / `1/48` beat before next step so notes never hang; swing-aware; tied steps unchanged)

- **Sequencer Improvements**
  - **On-the-fly transpose toggle:** Turn sequence transposing on/off without holding `REC`.
  - **Playback modes & tricks:** Forward / Reverse / Random direction, ratcheting, step jump.

- **Modulation Matrix Additions**
  - **Sample Rate Reduction** as a mod destination (enables keyboard tracking / Fairlight-style variable sample rate).
  - **Sample Velocity Number** as a mod destination (modulate which velocity layer plays via LFO, wheel, etc.).
  - **Scale-quantized S&H LFO -> Pitch.**

## Needs Investigation

- **`VEL > VCA` Always-On Bug:** Verify whether `VEL > VCA` stays stuck on when using fixed velocity for sample selection.
  
- **Maintain constant loop size:** from factory the sample controls use logarithmic scaling to provide more precise control at the start of the sample, but this also means that scanning a loop window through the sample will change the effective loop size. This feels like a bug to me but I'm not sure how feasible it will be to fix.

## Low Priority

- **MPE Support**

## Suggested by community but on hold for now

- **Synth-specific Vintage / Env Shape presets** — prefer variable per-envelope snappiness + `Voice Number` mod source.
- **Binaural mode** 
- **8-bit / 12-bit lo-fi mode** 
- **Linear FM / Phase Distortion** 
- **`Stretch Key` as mod source**
- ** Deeper changes to playback engine: granular, wavetable etc **
