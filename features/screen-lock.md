# Screen Lock

Tweaking a dedicated front-panel knob on the Prophet X normally pulls the OLED away from whatever soft-knob page you are editing. Screen Lock freezes the OLED on the current edit page—allowing simultaneous adjustments across different sections (for example, `Hack` and filter cutoff, or Instrument tone and envelope decay)—while keeping both `Revert` and `Show` LEDs lit as a clean hardware indicator.

Introduced in **PxUpdate 2.2.2.2.9** (PIC controller only; QNX audio engine and FPGA payloads are unchanged aside from revision metadata).

## Current implementation

- [screen_lock_pic.py](../firmware_builder/direct/screen_lock_pic.py)
- [waveform.py](../firmware_builder/direct/waveform.py)
- [release.py](../firmware_builder/direct/release.py)
- [check_screen_lock.py](../tools/check_screen_lock.py)

## Overview & Behavior

- **Activate:** Hold `Revert` and press `Show` (holding `Show` and pressing `Revert` is also accepted) from any normal edit page (`screen_id` `1..38` excluding Mod Matrix `0x1A`). The UI returns to Normal state with both the `Revert` and `Show` LEDs lit **solid ON** and **no OLED overlay**. Releasing either button in either order leaves Screen Lock active.
- **Editing while locked:** Front-panel knobs and buttons continue to edit parameters normally, while screen switches to other edit pages are suppressed. Live redraws on the locked page—including Soft Knobs 1–4, waveform updates, and edits belonging to the locked page—continue updating normally.
- **Sibling tab navigation:** Pressing any of the four Soft Buttons under the OLED (`btn 12–15`) can still switch sibling tabs within the current section (Groups 1–9 below), while preventing accidental jumps across unrelated sections or back to Program.
- **Exit:** Pressing either `Revert` or `Show` in Normal state unlocks Screen Lock, turns both LEDs off, restores any saved LED blink periods, and consumes that button press (the next press behaves normally).
- **Auto-unlock:** Screen Lock automatically unlocks before entering any modal or system screen—including `Mod Matrix` (`0x1A`), `Write` (`0x2B`), `Global` (`0x2C`), `Playlist`, `Copy`, `Confirm`, and diagnostics—and on active patch replacements from the front panel, MIDI Program Change, or SysEx program/edit-buffer dumps.
- **Lock-preserving operations:** `Compare`, MIDI Bank Select (`CC0`/`CC32`) alone, queued or rejected program selections, and storage-only operations preserve the lock.

### Soft-button section groups

| Group | Page IDs (decimal) |
|---|---|
| 1 | `3–5` |
| 2 | `6–9` |
| 3 | `10–12` |
| 4 | `13–16` |
| 5 | `17–19` |
| 6 | `20–22` |
| 7 | `23–25` |
| 8 | `31–34` |
| 9 | `35–37` |

All other IDs (including Program `1`, single-page screens `2` and `38`, and `26–30`) map to group `0`, which never authorizes a cross-page switch.

---

## Verified Addresses & Hooks (`2.2.2.2.9`)

### PIC Controller (`MIPS32 LE`, base `0x9D000000`)

All 14 hook sites are guarded against exact factory `2.2.2.0.0` bytes and verified disjoint from earlier `2.2.2.2.8` PIC patches:

| # | Address | Size | Original Factory Words | Role |
|---:|---|---:|---|---|
| 1 | `0x9D03D85C` | 4 B | `0F40F393` (delay `96060006`) | Display `sig 0x11` gate (`jal sl_display_gate` replacing `jal 0x9D03CE4C`) |
| 2 | `0x9D07C900` | 8 B | `50A0003D`, `00042880` | `SetLED` guard (`sl_set_led`; `$v0/$v1` scratch only) |
| 3 | `0x9D07CAEC` | 8 B | `10C0001F`, `00804821` | `BlinkLED` guard (`sl_blink_led`; `$v0/$v1` scratch only) |
| 4 | `0x9D020598` | 4 B | `9D0206DC` | Revert state `case 17` (`Show` press) → `sl_revert_show_combo` |
| 5 | `0x9D028278` | 8 B | `0B409DB2`, `00001021` | Show state default (`btn >= 46`) → `sl_show_revert_combo` (reads `evt+4` directly) |
| 6 | `0x9D02B8B8` | 8 B | `90A30005`, `24020001` | Normal state `Revert` (`btn 51`) press → unlock & consume via `0x9D029370` |
| 7 | `0x9D02B0EC` | 8 B | `90A30005`, `24020001` | Normal state `Show` (`btn 17`) press → unlock & consume via `0x9D029370` |
| 8 | `0x9D0291EC` | 8 B | `90A20004`, `2C430035` | Normal state `sig 4` dispatch → sets `SL_SOFT_NAV` on locked press of `btn 12–15` |
| 9 | `0x9D0291E4` | 8 B | `03E00008`, `27BD0038` | Normal state epilogue 1 → clears `SL_SOFT_NAV` without modifying `$v0` |
| 10 | `0x9D02938C` | 8 B | `03E00008`, `27BD0038` | Normal state epilogue 2 → clears `SL_SOFT_NAV` without modifying `$v0` |
| 11 | `0x9D041E18` | 4 B | `0F41076C` (delay `00000000`) | `LoadActiveProgram` (`0x9D041DB0`) post-apply unlock wrapper |
| 12 | `0x9D078244` | 4 B | `0F41D133` (delay `97848168`) | SysEx type 2 program import (`0x9D0744CC`) post-apply unlock wrapper |
| 13 | `0x9D0783B0` | 4 B | `0F41D133` (delay `97848168`) | SysEx type 3 edit import (`0x9D0744CC`) post-apply unlock wrapper |
| 14 | `0x9D0231A4` | 4 B | `0F411B93` (delay `00000000`) | Edit-buffer apply (`0x9D046E4C`) post-apply unlock wrapper |

---

## PIC Architecture (`screen_lock_pic.py`)

### Flash & Feature RAM Layout

- **Reclaimed PIC flash:** `[0x9D001A00, 0x9D001F04)` — **1,284 bytes** (within the 1,536-byte `[0x9D001A00, 0x9D002000)` budget), containing the 39-byte section group table (padded to 40 bytes) followed by all helper routines.
- **Feature RAM:** 6 bytes inside the existing 1 KiB DINIT-zeroed block `[0x80058000, 0x80058400)` (immediately after waveform state at `0x80058000..0x8005827C`; no new DINIT record required):

| Address | Width | Field |
|---|---|---|
| `0x80058280` | 1 B | `SL_LOCK` (`0` = unlocked, `1` = locked) |
| `0x80058281` | 1 B | `SL_SOFT_NAV` (`1` only during a locked press of Soft Buttons `12–15`) |
| `0x80058282` | 2 B | `SL_SAVED_REV_PER` (saved `+0xE` period for LED `38` / `Revert`) |
| `0x80058284` | 2 B | `SL_SAVED_SHOW_PER` (saved `+0xE` period for LED `9` / `Show`) |

### Key Implementation Details

- **Single display gate (`0x9D03D85C`):** Intercepts `sig 0x11` in the Display AO superstate (`0x9D03D828`) rather than individual callers, covering both `SetScreen` (`0x9D036A28`) and `RestorePrevScreen` (`0x9D036A14`). Unlocked requests tail-jump directly to `0x9D03CE4C`. While locked, any source or destination outside `1..38` or equal to `0x1A` (Mod Matrix) unlocks inside a 24-byte o32 frame (preserving `$ra = 0x9D03D864` and `$a0–$a2`) and forwards; suppressed switches jump to the handler epilogue at `0x9D03D95C` with `$v0 = 0` (`Q_RET_HANDLED`), leaving the display ID, history, and state untouched.
- **LED timing & IPA-RA register safety:** Stock callers such as `0x9D07CB94` rely on XC32 interprocedural register allocation keeping `$t1–$t3` live across `jal SetLED`. Both `sl_set_led` and `sl_blink_led` restrict scratch strictly to `$v0/$v1` and block all non-solid-ON states (`0` = off, `2` = blink) and `BlinkLED` timers for LED `38` and LED `9` while locked. On activation, any active blink (`+0xA != 0`) is cancelled via stock `BlinkLED(id, 0, 0)` before setting `SL_LOCK`, the resulting `+0xE` periods are saved and forced to `1` (preventing duty-cycle flicker in `0x9D07CA3C`), and both are restored on unlock. `sl_activate` (24-byte o32 frame) and `sl_unlock` (40-byte o32 frame) wrap flag, period, and LED updates in MIPS32r2 `DI`/`EHB` and restore the original `IE` bit on every exit.
- **Post-application patch unlock & B15 compatibility:** Rather than hooking `SelectProgram` (`0x9D0234CC`), which also fires on queued or rejected MIDI requests, unlock wrappers sit on the actual load/apply calls (`0x9D041E18`, `0x9D078244`, `0x9D0783B0`, `0x9D0231A4`). Each wrapper uses a 32-byte o32 frame that forwards incoming stack arguments at `+0x10` and `+0x14` (required by B15 Stretch detours at `0x9E4–0x9F0`) and preserves `$v0`.

---

## Verification & Status

- **Unicorn MIPS32 emulation** ([check_screen_lock.py](../tools/check_screen_lock.py)): verifies all 12 matrix scenarios against the assembled `2.2.2.2.9` image, including unlocked differential checks (`$t1–$t3` preservation across `SetLED`), both activation combos and release orders, existing blink cancel/restore across 128 refresh cycles, exhaustive `38 × 38` soft-button group-table transitions, modal boundary IDs (`0`, `1`, `0x1A`, `38`, `39`, `0x2B`, `0x2C`, `0x0101`), B15 stack-argument forwarding, and `DI`/`EHB`/`EI` preservation for both `IE=1` and `IE=0`.
- **Hardware confirmation:** Confirmed working on a Prophet X on 22 December 2026 (including the `0x1A` Mod Matrix auto-unlock added after initial hardware testing).

[Back to the changelog](../README.md)
