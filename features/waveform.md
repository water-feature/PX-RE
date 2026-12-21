# OLED sample waveform

The instrument name alone cannot tell the display which audio to draw. A different key, velocity or round-robin choice can select a different file. The note-on path identifies the sample, a QNX worker reduces it to peaks, and the PIC draws the last complete frame for the selected slot.

## Current implementation

- [waveform_qnx.c](../firmware_builder/direct/waveform_qnx.c)
- [waveform_hooks.s](../firmware_builder/direct/waveform_hooks.s)
- [waveform_pic.py](../firmware_builder/direct/waveform_pic.py)
- [waveform.py](../firmware_builder/direct/waveform.py)
- [release.py](../firmware_builder/direct/release.py)

## Overview & Behavior

- Prophet X instruments are multisampled (key zones × velocity layers × round-robins), so there is no single static waveform per instrument.
- **Trigger:** Each note-on updates that slot's waveform to the triggered `.wav` sample.
- **Slots:** `slot = (layer << 1) | (inst & 1)` (`0..3`, matching both QNX `CSampleGroup` indexing and PIC globals). The PIC retains the latest committed waveform for all 4 slots and renders the slot currently selected on the Sample/Loop OLED page.
- **X-axis alignment:** The PIC Sample/Loop renderer plots Start, End, Loop Center, and Loop Window **linearly** in raw parameter space `p ∈ [0, 999]` (`x = 5 + floor(246 * p / 999)`, no zoom), while QNX maps `p ∈ [0, 999]` **exponentially** via `ApplySampleEndpointExpMap` (`frac(p) = (1.005^p - 1.0) * 0.006903898436576128`). QNX buckets the 246 waveform columns using that exact exponential curve so every marker aligns pixel-for-pixel with the audio sample.
- **Visuals:** Waveform is rendered in 4-bit OLED grayscale shade `4` (`0x04040404`) behind the stock dim Loop Center line (`2`) and bright white Start/End/Loop Window overlays (`0xF`).

---

## Verified Addresses & Hooks (`2.2.2.2.7`)

### QNX Application (`x86-64` PIE ELF, image-relative offsets)

| Site / Symbol | Offset | Role |
|---|---|---|
| `CSampleOsc::NoteOn` call in `HandleMessage` | `0x023b2d` | **Hook 1:** `call wf_noteon_thunk` (`0x107410`) → calls `wf_on_note_entry(inst=%r9d, layer=%r8d, wh=%rsi)` then tail-jumps to `b15_noteon_thunk` (`0x100db7`, preserving Stretch) |
| `SetAllSynchronousProcessingIsDone` call in `main()` | `0x007fff` | **Hook 2:** `call wf_pump_thunk` (`0x10743d`) → calls `0x018dd0` then `wf_pump_tick(this)`. Runs once per audio block on `main` (priority 250, CPU 0) **after** `CSynchronizer::SetThreadFinished` (`0x007ff9`) has waited for all 3 audio workers |
| `CPCIeMessages::PushMessage` | `0x044f10` | **Hook 3:** `jmp wf_push_locked` (`0x106ef0`) → serializes all PCIe ring writers on `g_push_lock` |
| `gettime_ms()` | `0x04a4d0` | Firmware monotonic millisecond clock (`clock_gettime(CLOCK_MONOTONIC)`) |
| `ApplySampleEndpointExpMap` constants | `0x05ec0c`, `0x05ec10` | `1.0049999952316284` and `0.006903898436576128` |
| Extended RX `PT_LOAD` (`.wf_text`) | `[0x105000, 0x107450)` | `9,296` bytes (`p_filesz`/`p_memsz` extended to `0x108000`; zero `.data`) |
| Extended `.bss` (`RW PT_LOAD`) | `[0x2b21c0, 0x2d7000)` | `151,104` bytes added (`end`/`_end` symbols updated) |

### PIC Controller (`MIPS32 LE`, base `0x9D000000`)

| Site / Symbol | Address | Role |
|---|---|---|
| QNX message reader call (inside ISR `0x9D050F3C`) | `0x9D051180` | **Hook 1:** `j wf_pic_rx_hook` (`0x9D001940`). Calls `0x9D075D10`, passes word to `wf_pic_rx`; if `0x51xx` consumed, clears `$s6` and jumps to `0x9D051228` (drain loop); else restores `$v0` and resumes `0x9D051188` |
| Sample/Loop tick handler (`FUN_9d03ad9c`) | `0x9D03AE2C` | **Hook 2:** `j wf_pic_tick_hook` (`0x9D001980`, keeping delay slot `addiu $a0, $zero, 0x21`). If `redraw_pending != 0`, clears it, sets `*(u16*)(s0 + 0xD8) = 1` (dirty item 3 = sample graphic), jumps to `0x9D03AE40` |
| Sample/Loop graphic draw (`FUN_9d03ad9c`) | `0x9D03AE90` | **Hook 3:** `jal wf_pic_draw` (`0x9D001780`) before all stock overlays. Erases `(5,14,250,42)` via `FillRect`, draws waveform in shade `4`, restores white `0xF` |
| Displayed slot globals | `0x80052E1E`, `0x80052E5C` | Verified from `0x9D01E410` (`inst = *(u16*)0x80052E1E`) and `0x9D031B70` (`layer = (*(u16*)0x80052E5C == 1)`) |
| Graphics primitives & color globals | `0x9D067A2C`, `0x9D067AD0` | `FillRect`, `DrawLine`; color at `*(u16*)(gp - 0x7DE8)` and `*(u32*)(gp - 0x7DF0)` |
| Reclaimed PIC flash used | `[0x9D001480, 0x9D0019A8)` | **1,104 bytes of code in a 1,320-byte span including placement gaps**: `wf_pic_rx` (616 B), `wf_pic_tick` (40 B), `wf_pic_draw` (364 B), `wf_pic_rx_hook` (44 B), `wf_pic_tick_hook` (40 B) |
| Compacted DINIT + RAM zero-fill | `0x9D019438`, `0x9D081094` | Prepended 12-byte record at `0x9D019438` zero-filling `[0x80058000, 0x80058400)` on boot before `.6`'s 98 records (`99` total, terminator `0x1A84C`); startup pointer at `0x9D081094` updated to `0x9D019438` |

## Wire Protocol (Tag `0x51`)

Each 32-bit word is `(0x51 << 24) | (sub << 16) | d16`. The PIC dispatcher checks the full top byte (`srl $a0, $v0, 24 == 0x50`), so `0x51` is disjoint from stock `0x50` meters and `0x40xx` control traffic.

| `sub` | Name | `d16` |
|---|---|---|
| `0x00..0x3D` | `DATA` | 4 packed 4-bit half-heights `h0..h3` (`0..14`), MSB nibble first. Columns `246..247` are 0-padded and never drawn |
| `0x80` | `BEGIN` | `(seq << 8) \| (slot & 0xF)` |
| `0x81` | `END` | `(seq << 8) \| csum`, where `csum` = XOR of all 124 data bytes |
| `0x82` | `CLEAR` | `slot & 0xF` — invalidates `front[slot]` |

- **Frame size:** 64 words (256 bytes).
- **Pacing:** up to 16 words per pump visit, ≥ 100 ms minimum interval per slot, and strict `> 256` free-slot headroom reserved in the 4096-word PCIe output ring for stock control/meter traffic.

## QNX Architecture (`waveform_qnx.c`, `waveform_hooks.s`)

### Threading & Lock Safety
- **Triple buffers** (`g_req_pipe` for `HandleMessage → worker`, `g_res_pipe` for `worker → main pump`): `{write_idx, pub & 3, read_idx}` is always a permutation of `{0,1,2}` using XOR-encoded all-zero `.bss` initial state. Producer and consumer never access the same buffer simultaneously.
- **Worker thread:** Spawned lazily from `wf_on_note_entry` with retry on `pthread_create` failure; immediately drops priority to `10` via `pthread_setschedprio(pthread_self(), 10)` (far below `get_messages` at `245` and `main`/audio at `250`), polls every 10 ms via `usleep(10000)`, and never touches the PCIe ring or `g_push_lock`.

- **Sender-only deduplication & stale-END abort:** Every request carries a monotonic per-slot `req_gen`. Only the sender (`wf_pump_checked`) owns `last_sent_*`, eliminating A-B-A, A-then-fail, and `CWavHandler*` reuse bugs. Before emitting `END`, the sender checks for a newer published result: if it has a different `(is_clear, path_hash, file_size)`, it aborts before `END` so the PIC discards the stale frame; if identical, it absorbs the newer generation and finishes `END`.

### WAV Peak Extraction & Cache
- Supports **16-bit PCM, 24-bit PCM, 32-bit IEEE float, and `WAVE_FORMAT_EXTENSIBLE`**, mono or stereo, bounded chunk walk with odd-byte padding, single sequential pass in 64 KiB chunks via `lseek` + `read`, strict error on short reads (never caches partial peaks).
- True max-abs over every frame in each exponential column bucket; normalized to `0..14` half-height.
- **512-entry real LRU cache** in `.bss` keyed by 64-bit FNV-1a path hash + file size.

---

## PIC Architecture (`waveform_pic.py`)

### Feature RAM Layout (`0x80058000`, 1 KiB zeroed on boot by DINIT `0x9D019438`)

| Offset | Size | Field |
|---|---|---|
| `0x000` | `4 × 124` | `front[4][62]` (committed per-slot packed 4-bit half-heights) |
| `0x1F0` | `124` | `back[62]` (in-progress receive buffer) |
| `0x26C` | `4` | `front_valid` (bitmask, bits `0..3`) |
| `0x270` | `8` | `back_mask_lo` / `back_mask_hi` (62 received-chunk bits) |
| `0x278` | `1` | `back_slot` (`0..3` or `0xFF`) |
| `0x279` | `1` | `back_seq` |
| `0x27A` | `1` | `back_csum` (running XOR) |
| `0x27B` | `1` | `redraw_pending` |
| `0x27C` | `1` | `back_open` (`0` = closed, `1` = open) |

Total used: **637 bytes** inside the 1 KiB reservation.

### Receive & Render Safety
- **`wf_pic_rx` (ISR `0x9D050F3C`):** Writes `DATA` into `back[]` only when `back_open == 1`, sets `back_mask` bit, updates `back_csum`. On `END`, commits `back → front[slot]` (31 words) and sets `front_valid` bit only if `back_open`, `slot < 4`, `seq == back_seq`, `csum == back_csum`, and all 62 mask bits are set; sets `redraw_pending = 1` iff `slot == displayed_slot`. Always closes `back_open = 0` afterward so failed frames leave the previous valid waveform untouched.
- **`wf_pic_draw` (main loop `FUN_9d03ad9c`):** Clears `(5, 14, 250, 42)` in color `0` via `FillRect`, snapshots `front_valid` and `front[displayed_slot]` (124 B) onto its 160-byte stack frame under `DI`/`EI` to keep the ISR from changing the frame during the copy, draws 246 columns in shade `4` with defensive clamping to `h ≤ 14`, and restores white `0xF` for the stock overlays.

## Queue contention and stale frames

A waveform and a meter update could each read the same write index and then overwrite one another. Serialising only the waveform sender would still leave the meter writer outside the lock. The shared push hook therefore covers the stock writers too. If the lock is busy, the waveform sender retries without advancing the chunk number. The meter path can skip a reading. Control messages wait for the lock.

The sender checks for a newer result before sending END. If it belongs to a different sample, the incomplete frame never becomes visible. An identical newer result can complete the existing transfer. The cache key combines path hash with file size, so replacing a file in place with one of exactly the same length can leave cached peaks stale.

## Verification

The owner identified the hardware-tested image by the [release hash](../README.md#independently-verify-the-saved-file). The [host and PIC tests](../tools/check_waveform.py) exercise WAV parsing, display framing, dropped or malformed chunks, slot selection and rendering. The [sender test](../tools/check_sender.py) executes the generated x86 code with a modelled ring and clock. It checks contention, wraparound, all 15 mid-burst deferrals and repeated requests. These checks do not measure real-time performance on the synth.

[Back to the changelog](../README.md)
