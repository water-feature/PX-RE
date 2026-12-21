# Stretch velocity selection

Hold a key at low velocity and enable Stretch. The synth should stretch the sound that was playing. The key alone cannot identify that sound when the instrument has multiple velocity layers.

## Current implementation

- [stretch_controller.py](../firmware_builder/direct/sources/stretch_controller.py)
- [pic_stretch.py](../firmware_builder/direct/pic_stretch.py)
- [stretch_core.c](../firmware_builder/direct/sources/stretch_core.c)
- [stretch_adapter.c](../firmware_builder/direct/sources/stretch_adapter.c)
- [stretch_hooks.s](../firmware_builder/direct/sources/stretch_hooks.s)

## Engineering notes

The following notes cover 2.2.2.1.8. Addresses, sizes and test counts refer to those builds.

## Original problem and hardware behaviour

Stock Stretch selects the currently held key. With no key held, it retains the existing Stretch Key; it does not capture the last released note. Stock velocity capture selects the highest layer rather than the layer actually played, and turning Sample Vel during Stretch does not change the Stretch sample.

Sample Vel offers On and the instrument's existing layers. The internal descriptor maximum of 16 is not the menu's selectable layer count. QNX sends layer-count metadata to PIC, which dynamically clamps the selection.

## Implemented behaviour

- Enabling Stretch with a held key captures its actual played velocity layer and key.
- With no held key, enabling selects the highest available layer at the retained Stretch Key. No prior velocity-layer history is restored.
- Vel displays the actual selected Stretch layer. Turning Vel selects another layer while preserving the key.
- Stretch Key edits retain the numeric target layer; target and actual resolution are separate.
- On leaves the Stretch sample and target unchanged. Disabling Stretch reveals the stored ordinary Sample Vel setting.
- Explicit edits immediately update the stored Sample Vel parameter. Capture/display feedback does not change it.
- A/B and both instruments retain independent state and layer limits.
- Early Vel turns awaiting fresh capture/key/group feedback may be dropped. This was explicitly accepted to reduce code size. Current feedback restores the truthful actual-layer display.

## Final design

**Patch location:** Both PIC controller (MIPS) and QNX application (x86-64). PIC handles capture/UI/state; QNX implements the playback-side layer behavior.

PIC edits are immediate and absolute. QNX resolves the selected handler and sends display-only actual-layer feedback; feedback never writes the stored Sample Vel parameter. A transient PIC cursor handles encoder edits while Stretch is active, including the special On/capture states. There are no reverse parameter mirrors, queued relative-edit commands or new persistence waits.

Capture snapshots the held key’s accepted layer before panic/note clearing, then commits after the final Stretch Key is stored. This also avoids rereading Instrument 2’s velocity after clearing its notes. QNX tracks accepted note handlers per pair/key, rather than inferring the layer from raw MIDI velocity. With no held key it resolves the highest available layer at the retained key.

PIC runtime state occupies 64 bytes at 80057aa0–80057ae0. Both heap providers were reduced from 0x4000 to 0x3fc0 at 9d081868 and 9d07fb40. Both changes are present in the fitted/package image. Startup clears and all decoded DINIT destinations were checked for overlap; whole-program indirect accesses and runtime stack high-water were not exhaustively proved.

Feedback uses per-pair 32-bit epochs and ordered framing to reject old contexts. Display-only feedback cannot overwrite stored preset parameters. Preset load/import/defaults/reset/compare/restore invalidate context; bulk replay resolves at its end without newly introduced waits or failure returns.

## Hardware and validation boundaries

**Hardware PASS:** the owner confirmed Stretch working well on 8 October 2026.

Host validation executes emitted MIPS hooks with adversarial ABI clobbers, stock setter/parameter serialization paths, paired native QNX policy/adapter code, formatter guards and 28 seeded lifecycle cases. The lifecycle roots include replay/load/import/edit-apply/defaults/reset/compare/restore plus bypass and startup routes. Physical transport, flash/device completion and parts of stock runtime behavior remain modeled. No-reply target waits, actual IRQ nesting/delivery, every lifecycle input and runtime stack high-water are not exhaustively covered.

Both heap reservations are essential: reverting either `0x3FC0` provider can make the heap cover Stretch state. Startup clear bounds and all 93 fitted DINIT records were checked for overlap. Raw pointer/immediate inventories and nearby address constructions found no additional identified state placement, but arbitrary indirect/computed pointers, generic runtime copy destinations, DMA and all possible allocator-bound overrides were not closed. Owner hardware acceptance does not claim those theoretical audits complete.

Focused hardware scenarios cover held/no-held capture, actual layer display, Vel edits including On, key edits across varying layer counts, both instruments and A/B/Both, group changes, save/recall/import/default/reset/compare/restore and rejection of stale feedback. Early Vel edits while awaiting fresh feedback may be dropped as accepted behavior; subsequent feedback restores the actual display.

## Corrections included in 2.2.2.2.7

An enable request can arrive when Stretch is already on. The earlier QNX early return left the controller waiting for feedback. The enabled branch of `b15_enable` now publishes the current selection and epoch again without resetting the target to the highest layer.

A direct velocity edit with Both selected must reach each bank separately. The PIC helper `b15_setter_both` saves the arguments, calls the original setter for bank 0, restores the request and processes bank 1. The bank helper masks the index to one bit. The entry hook is at `0x9D04DACC`. These changes also explain why the original placement figures are historical.

The waveform note-on hook at QNX offset `0x23B2D` chains through the existing Stretch thunk at `0x100DB7`. A regression check should compare the audible layer, the Vel readout and the waveform after a repeated enable and after a linked velocity edit.

[Back to the changelog](../README.md)
