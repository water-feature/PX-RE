# Screen Lock

Hold `Revert` + press `Show` (or hold `Show` + press `Revert`) to lock the OLED display on the current edit page. Both the `Revert` and `Show` LEDs light solid ON with no on-screen overlay. Press either `Revert` or `Show` to exit.

## Behavior

- **Parameter editing while locked:** Front-panel knobs and buttons continue to edit parameters normally, while screen switches to other edit pages are suppressed. Live waveform updates, Soft Knobs 1–4, and edits on the locked page redraw normally.
- **Sibling tab navigation:** The four Soft Buttons can still switch sibling tabs within the current section (Groups 1–9), while preventing accidental jumps across unrelated sections or to Program.
- **Auto-unlock:** Screen Lock automatically unlocks (clearing both LEDs and restoring any saved LED blink periods) before entering any modal/system screen (`Mod Matrix`, `Write`, `Global`, `Playlist`, `Copy`, `Confirm`, diagnostics), and on active patch replacements from the panel, MIDI Program Change, or SysEx program/edit-buffer dumps. Compare, queued/rejected selections, and storage-only operations preserve the lock.

## Implementation

Implemented in [screen_lock_pic.py](../firmware_builder/direct/screen_lock_pic.py) inside reclaimed PIC flash (`0x9D001A00..0x9D001F04`, 1,284 / 1,536 bytes, including the 39-byte section group table) and 6 bytes of DINIT-zeroed feature RAM (`0x80058280..0x80058285`) across 14 verified PIC hook sites.

## Verification

- Emulated all 12 verification matrix scenarios in Unicorn MIPS32 ([check_screen_lock.py](../tools/check_screen_lock.py)), including `$t1–$t3` live register preservation across `SetLED`, exhaustive 38×38 group-table matrix, LED period save/restore across 128 refresh cycles, B15 stack-argument forwarding, and `DI`/`EHB`/`EI` interrupt-state preservation.
- Confirmed working on hardware on 22 December 2026.
