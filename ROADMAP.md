# Firmware roadmap

Priorities can change as we test feasibility on the instrument. See the [changelog](CHANGELOG.md) for implemented features.

## In progress

- new mod matrix dests: all arp params, tempo, stretch key and layer
- changing unison or voice modes no longer dumps the Hold buffer
- smooth decimate and decimate keystretch knob so you can do the fairlight thing
- encoder acceleration on/off on a per-control basis
- build expandable system for additional future parameters and nrpns
- increase qnx application capacity 
- overhaul boot system to enable auto-repair of bad qnx application via recovery usb
- copy and paste mod matrix rows - right soft key shortcut
- hold soft key and turn tune to lock jumps to octaves
- autosave and reload active patch buffer when synth is turned off

## Planned

- **Vintage Knob & Slop Overhaul** 
  - Per-voice component tolerance offsets (pitch, filter cutoff, VCA level, envelope A/D/R) rather than continuous LFO wobble.
  - Must affect both digital oscillators and sample instruments.
  - Candidate placement: `VCA > Vol/Pan` tab, Soft Knob 3 (`NRPN 394`, `0–100`, default `0`, Layer A/B independent, live effect).

- - **Free-Running Looped Samples**
  - Option for looped samples to run continuously rather than retriggering from the start on every keypress. (where to put the UI toggle?)

- **Sample Fine-Tuning / Slop Scaling Fix**
  - Fix overly coarse pitch modulation scaling on sample oscillators in the mod matrix and Slop 

- **Patch Name Visibility (Save & Compare)**
  - Show the existing patch name in the destination slot when saving (so you aren't "flying blind").

- **Arpeggiator & Sequencer Gate Length** - copy Kevin's suggestion:
  - Default arpeggiator note length to `100%` of the step (stock is `50%`).
  - Add per-program parameters on the Arpeggiator `BPM/Div` tab (Layer A/B independent, saved per program):
    - **Soft Knob 3 — Arp Gate** (`10–100%`, default `100%`, `1%` per click, NRPN `10–100` where `0 = 100%`)
    - **Soft Knob 4 — Seq Gate** (`10–100%`, default `100%`, releases 1 clock tick / `1/48` beat before next step so notes never hang; swing-aware; tied steps unchanged)
- do we need independent gate controls for arp and seq?

- **On-the-fly transpose toggle:** Turn sequence transposing on/off without holding `REC`.

- **Variable Envelope Slope / Snappiness**: Per-envelope variable curve/snappiness control for each envelope (rather than fixed synth-model presets). How to resolve UI?

## Needs Investigation

- **`VEL > VCA` Always-On Bug:** Verify whether `VEL > VCA` stays stuck on when using fixed velocity for sample selection. Someone reported years ago but haven't tested yet.
  
- **Maintain constant loop size:** from factory the sample controls use logarithmic scaling to provide more precise control at the start of the sample, but this also means that scanning a loop window through the sample will change the effective loop size. This feels like a bug to me but I'm not sure how feasible it will be to fix.

- **MPE Support** - learnings from P12 cfw project?

- **Seq modes:** Forward / Reverse / Random direction, ratcheting, step jump.

## Suggested but on hold

- **Synth-specific Vintage / Env Shape presets** — prefer variable per-envelope snappiness + `Voice Number` mod source.
- **Binaural mode** 
- **8-bit / 12-bit lo-fi mode** 
- **Linear FM / Phase Distortion** 
- **Deeper changes to playback engine: granular, wavetable etc**

