# Prophet X Hardware and Firmware Architecture

The Prophet X splits sample playback and panel control between an x86-64 computer running QNX and a PIC controller. They have separate memory budgets. The SSD holds the operating system and sample files.

## Contents

1. [System overview](#system-overview)
2. [Firmware update format](#firmware-update-format) · [Package layout](#exact-package-layout)
3. [PIC controller](#pic-controller) · [Reclaimed flash](#reclaimed-pic-flash) · [RAM and stack](#pic-ram-budget)
4. [QNX computer](#qnx-computer) · [Code space](#qnx-helper-reservations) · [Runtime memory](#writable-memory-at-runtime)
5. [Interprocessor communication](#interprocessor-communication)
6. [OLED displays](#oled-displays)
7. [SSD and boot environment](#ssd-and-boot-environment) · [Boot speed postmortem](#boot-speed-postmortem)
8. [Outstanding research questions](#outstanding-research-questions)

## System overview

| Component | Representation | Role and boundary |
|---|---|---|
| QNX application | Record 1; little-endian x86-64 ELF | SSD-resident ProphetX application, including the sample-processing and control code patched by this project. It is distinct from the SSD's QNX boot image and filesystem. |
| FPGA | Record 2; opaque payload | Retained unchanged by the final build, including its complete container record. This project does not provide an internal FPGA map. |
| PIC controller | Record 3; little-endian MIPS image | Controller firmware, including SysEx handling and UI/control paths patched by this project. Address mapping uses base `0x9D000000`. |
| SSD boot image | `.boot/x86_64-generic.bin` on the SSD | QNX boot environment used to build the separate maintenance VM image. It is not the QNX application ELF extracted from record 1. |

The PIC handles the encoders, menus, displays and MIDI channel filtering. The QNX application runs the sample playback code. A panel edit can change stored parameters on the PIC while modulation changes only the effective playback values on QNX. The [sample window investigation](features/endpoint-editing.md) shows why both paths matter.

For installation, use the [main README](README.md) and [recovery guide](RECOVERY.md). For source locations, see the [directory map](firmware_builder/README.md#directory-map). See the [changelog](README.md) for feature history.

## Firmware update format

This is an orientation guide to the structures used by this project, as discovered in Ghidra. Offsets below were checked against the exact factory **2.2.2.0.0** and accepted modified **2.2.2.2.7** packages. Other builds can have different layouts. No firmware bytes are included here.

[px_container.py](firmware_builder/direct/px_container.py) is the executable format reference. The accepted files contain one `F0` framing byte, three records in order (kinds 1, 2, 3), and one final `F7` byte. This describes the stored update file, not the complete MIDI transfer protocol.

Each record contains:

| Relative offset | Length | Meaning |
|---|---:|---|
| 0 | 1 | Record kind |
| 1 | 1 | Header marker `0x7B` |
| 2 | 5 | Component revision bytes |
| 7 | 1 | Header marker `0x7A` |
| 8 | 4 | Payload length, big-endian |
| 12 | Variable | Payload |
| 12 + payload length | 2 | Trailer |

For records 1 and 2, the trailer is the sum of little-endian 16-bit payload words, modulo 65536, stored little-endian. Odd payload lengths are rejected. Record 3 preserves the legacy two-byte trailer `30 30` (ASCII `00`), not that word sum. PIC transfer blocks have their own checksums.

The parser rejects incorrect framing, record order/markers, truncated payloads, invalid trailers and trailing data. These structural checks do not authenticate the image; the builder separately checks its factory and final SHA-256 identities.

### Exact package layout

All offsets in this table are **zero-based byte offsets in the complete update file**, written in decimal. Header offsets identify the first byte of each 12-byte record header. Payload lengths exclude headers and trailers.

| Package | Record | Header offset | Payload offset | Payload bytes | Trailer offset |
|---|---|---:|---:|---:|---:|
| Factory 2.2.2.0.0 | QNX | 1 | 13 | 986,520 | 986,533 |
| Factory 2.2.2.0.0 | FPGA | 986,535 | 986,547 | 1,581,716 | 2,568,263 |
| Factory 2.2.2.0.0 | PIC | 2,568,265 | 2,568,277 | 530,784 | 3,099,061 |
| Modified 2.2.2.2.7 | QNX | 1 | 13 | 1,084,584 | 1,084,597 |
| Modified 2.2.2.2.7 | FPGA | 1,084,599 | 1,084,611 | 1,581,716 | 2,666,327 |
| Modified 2.2.2.2.7 | PIC | 2,666,329 | 2,666,341 | 530,784 | 3,197,125 |

The QNX payload grows by 98,064 bytes. Later container records move accordingly; their offsets must be parsed rather than copied from another build. PIC length is unchanged. FPGA content and its record bytes are unchanged.

| Package | Total bytes | SHA-256 |
|---|---:|---|
| Factory 2.2.2.0.0 | 3,099,064 | `a4b304b3bb48ca933ae63c99c0098698c497ebfc7c38ab2a823b5e0df4919fa9` |
| Modified 2.2.2.2.7 | 3,197,128 | `a3fe4c183a49bf4ae6bb1516c80b756b29df9aa38802bfc9830b08a178cb62d5` |
| Modified 2.2.2.2.8 | 3,197,128 | `5cb2f1ab837dc56b370d35af2024d0742324cbc88d6ebdbf70a96e12a2874211` |
| Modified 2.2.2.2.9 | 3,197,128 | `4a3218dba9ee9c35be40efdf4168909e9411da868c6acf45b0f8d3a2b1b1cbe7` |

## PIC controller

### PIC image

For the mapped PIC image used by these patches:

```text
PIC payload offset = PIC virtual address - 0x9D000000
Update file offset = record 3 payload offset + PIC payload offset
```

Instruction words are stored little-endian. MIPS branch delay slots and address-region rules matter when relocating instructions. A payload offset, a controller virtual address, a container offset and an external-flash staging address are separate coordinate systems.

The transfer parser and external-flash staging checks do not establish general bootloader safety or recovery independence.

### Reclaimed PIC flash

**2.2.2.2.9 leaves 95,540 contiguous bytes (93.30 KiB) available for new PIC code and data** inside the existing 530,784-byte payload. Compacting the display startup table reclaimed 98,244 bytes. The waveform routines occupy `[0x9D001480, 0x9D0019A8)` (1,320 bytes including alignment gaps), Screen Lock occupies `[0x9D001A00, 0x9D001F04)` (1,284 bytes including its 39-byte section group table), and the shared feature-RAM initialisation record uses another 12 bytes.

The owner reported normal operation with all 98,244 bytes filled with a test pattern in 2.2.2.2.6. The waveform implementation in 2.2.2.2.7 and Screen Lock in 2.2.2.2.9 use the beginning of that region for executable code.

| PIC virtual interval, end exclusive | Use in 2.2.2.2.9 |
|---|---|
| `[0x9D001480, 0x9D0019A8)` | Waveform routines and hooks (1,104 bytes) plus placement gaps (216 bytes). |
| `[0x9D001A00, 0x9D001F04)` | Screen Lock routines and 39-byte group table (1,284 bytes; `[0x9D001A00, 0x9D002000)` budget). |
| `[0x9D001F04, 0x9D019438)` | **95,540 bytes free** in one contiguous block. |
| `[0x9D019438, 0x9D019444)` | Startup record to clear feature RAM (`0x80058000..0x80058400`). |
| `[0x9D019444, 0x9D0194A4)` | Six live startup records. Reserve all 96 bytes. |
| `[0x9D0194A4, 0x9D01A84C)` | Remaining 92 original records, followed by the original terminator. |
| `[0x9D081094, 0x9D08109C)` | Startup pointer instructions now select 0x9D019438. |

The old first DINIT record copied three display structures into RAM at `0x8003A450`, `0x80042458` and `0x8004A460`. Each new pair copies the eight-byte header and zero-fills 32 KiB. RAM layout, display routines and PIC payload size stay unchanged by this optimization.

**Placement rule.** Verify the compacted table and its pointer before using this range. In 2.2.2.2.2 and 2.2.2.2.3 it still holds live initialization data. Future helpers need their own placement and execution checks. The .6 experiment exercises storage only. Version 2.2.2.2.3 also extends the browsing helper through `0x9D000E00` exclusive.

### PIC RAM budget

The 2.2.2.2.6 investigation found about 161 KiB between the last known reservation and the starting stack pointer. The controller uses part of that space to keep track of running functions and interrupts. Setting aside the top 64 KiB for that work leaves room for one contiguous 96 KiB block and a small safety gap.

The 512 KiB below belongs to the PIC controller. The waveform display reserves the first 1 KiB of the proposed 96 KiB block. Peak stack use remains unmeasured on hardware.

| PIC RAM range, end exclusive | Size | Use |
|---|---:|---|
| `[0x80000000, 0x80053AE0)` | 342,752 bytes | Existing data, displays, small gaps and alignment |
| `[0x80053AE0, 0x80057AA0)` | 16,320 bytes | Heap for temporary allocations |
| `[0x80057AA0, 0x80057AE0)` | 64 bytes | Stretch state |
| `[0x80057AE0, 0x80058000)` | 1,312 bytes | Proposed safety gap |
| `[0x80058000, 0x80058400)` | 1 KiB | Feature RAM: waveform display (`0x80058000..0x8005827C`) + Screen Lock (`0x80058280..0x80058285`) |
| `[0x80058400, 0x80070000)` | 95 KiB | Proposed space for future features |
| `[0x80070000, 0x80080000)` | 64 KiB | Proposed stack allowance, including 16 bytes above the initial stack pointer |

Startup sets the stack pointer to `0x8007FFF0`. The stack grows downwards. The deepest staged test used 8,408 bytes, including an 8,288-byte function frame and nested display calls. Other callers, indirect calls, recursion and interrupts could push usage higher. The 64 KiB allowance is a planning choice.

**Before allocating more of this block**, test it on hardware with a known pattern and record the lowest stack pointer reached during heavy use, startup, diagnostics and recovery. Check for unexpected writes and investigate possible reads or DMA use separately. Keep the existing heap limit and Stretch state intact. Future features must explicitly initialize their own data because the startup table only clears the first 1 KiB of this block.

### Full Main revision in the Global menu

The short version display assembled only three fields. The [PIC preparation code](firmware_builder/direct/release.py) redirects the menu at `0x9D03519C` to the existing string path at `0x9D035218`. Both that path and the diagnostic reference at `0x9D052FE0` use the full string at `0x9D0813C3`. The [revision writes](firmware_builder/direct/waveform_pic.py) also update both Main report instructions at `0x9D001394` and `0x9D0013A0`. The display text and the revisions reported by the controller are separate checks.

### PIC code caves in the earlier 2.2.2.2.2 build

Before flash reclamation, the original PIC code caves were nearly full. The main code cave found at `[0x9D0002A0, 0x9D000C00)` holds the Stretch helpers and has just **4 bytes remaining** - one MIPS instruction word. Stretch also uses three small regions of disabled acceleration code, as shown in the [Stretch placement code](firmware_builder/direct/pic_stretch.py).

The following figures describe the exact **2.2.2.2.2** local build before display compaction. Addresses are PIC virtual addresses; range ends are exclusive. Used bytes count the final helper/hook writes, including their delay-slot instructions.

| Region | Final use | Used / region bytes |
|---|---|---:|
| `[0x9D0002A0, 0x9D000C00)` | Stretch helpers | 2,396 / 2,400 |
| `[0x9D000C00, 0x9D000D84)` | Center/window helper | 388 / 388 |
| `[0x9D000D84, 0x9D000DF4)` | Preset browsing helper | 112 / 112 |
| `[0x9D001220, 0x9D001480)` | Window helpers, Center hook, version-report thunks and display helpers | 516 / 608 |

SysEx occupies the preceding `[0x9D001200, 0x9D001220)` range. The last helper in the later region ends at `0x9D00146C`, leaving **20 bytes before DINIT data at `0x9D001480`**. The other unused bytes in that region are scattered gaps between helpers. These figures are not a pool of freely allocatable space: new placement needs its own reference, control-flow and data-use review. In particular, the unexplained `[0x9D000E00, 0x9D000EC0)` interval was left unused by the loop sync changes.

An empty or `FF`-filled range alone is not evidence that it is safe to overwrite. The final [PIC generator](firmware_builder/direct/pic.py) and [Stretch placement recipe](firmware_builder/direct/pic_stretch.py) specify the current allocations. For new features, use the [reclaimed PIC flash](#reclaimed-pic-flash) as the starting point. The figures above describe only the original code caves.

## QNX computer

**The QNX application can grow. Its maximum size and the amount of spare runtime RAM have not been measured.** Unlike the PIC flash layout, the QNX ELF describes how much code to load from the file and how much memory to reserve when the process starts. The waveform feature increased both. These are separate budgets.

### QNX ELF

An ELF virtual address is not generally an offset in the extracted file. For a file-backed `PT_LOAD` segment containing address `va`:

```text
ELF file offset = p_offset + (va - p_vaddr)
Update file offset = record 1 payload offset + ELF file offset
```

The requested byte range must fit inside `p_filesz`. Memory beyond that file-backed range, such as BSS, has no corresponding firmware bytes. A disassembler's chosen image base can introduce another address adjustment; identify its convention before using an address from a report.

Key ELF metadata for the two exact images:

| Field | Factory | Modified final |
|---|---|---|
| ELF entry virtual address | `0x81A0` | `0x81A0` |
| Section-table file offset | 984,152 | 1,081,768 |
| Executable `PT_LOAD`: file offset / virtual address | 0 / 0 | 0 / 0 |
| Executable `PT_LOAD`: file-backed length | 644,224 | 1,081,344 |
| Writable `PT_LOAD`: file offset / virtual address | 647,864 / 2,745,016 | 647,864 / 2,745,016 |
| Writable `PT_LOAD`: file-backed length | 25,048 | 25,048 |

These mappings explain why subtracting one fixed base from every QNX address is incorrect. The final executable mapping also spans added helper areas; mapping coverage alone does not establish that space is unused or safe to patch. Consult the relevant feature's ownership, relocation and unwind checks.

### QNX helper reservations

The [waveform linker](firmware_builder/direct/waveform.py) places code and constants in the executable segment, rounds its end up to a 4 KiB boundary, then moves the section names and headers after it. The following figures come from the 2.2.2.2.7 ELF. Each range ends just before the second address.

| Code and constants | Reserved range | Used bytes | Trailing padding |
|---|---|---:|---:|
| Sample-end fade | `[0xF1000, 0xF4000)` | 11,458 | 830 |
| Completed sample handling | `[0xF8000, 0xFA000)` | 4,667 | 3,525 |
| Stretch, Center modulation, scrolling and sync | `[0x100000, 0x102000)` | 6,044 | 2,148 |
| Waveform | `[0x105000, 0x108000)` | 9,296 | 2,992 |

The first three gaps total 6,503 bytes in separate locations. Their [generator](firmware_builder/direct/qnx.py) also reserves space for unwind records, which describe how to walk the call stack. The records use 3,100, 1,324 and 1,972 bytes respectively in three separate 4,096-byte reservations. Those reservations are excluded from the code figures.

**The simplest place to extend the waveform code is at `0x107450`.** There are 2,992 bytes before the current executable mapping ends at `0x108000`. The linker permits two more 4 KiB pages through `0x10A000` exclusive. That gives **11,184 contiguous bytes including the 2,992 already mapped**, before alignment costs. The ceiling is a check in the waveform linker. It does not establish a QNX or hardware limit. A larger extension would require revisiting that check, the segment layout, relocations and the updater’s handling of a larger file.

### Writable memory at runtime

The ELF loader copies `p_filesz` bytes from the file and zeroes the remainder up to `p_memsz`. The waveform worker uses this zero-initialised area (`.bss`) for its peak cache, file read buffer and message state. The update does not need to store a copy of those zeros.

| QNX measurement | 2.2.2.2.2 | 2.2.2.2.7 | Increase |
|---|---:|---:|---:|
| Application file | 1,075,240 | 1,084,584 | 9,344 bytes |
| Executable segment, page aligned | 1,069,056 | 1,081,344 | 12,288 bytes |
| Writable segment, bytes from file | 25,048 | 25,048 | 0 bytes |
| Writable segment, bytes in memory | 81,672 | 232,776 | 151,104 bytes |

The waveform object uses 148,948 bytes of static storage from `0x2B21C0` to `0x2D6794`. Rounding the writable segment up to `0x2D7000` leaves **2,156 bytes of alignment padding**. Further zero-initialised state can grow the segment again. The linker updates the writable mapping, the section size and the end symbols.

The tested build demonstrates that this allocation worked on the instrument. It does not tell us how much RAM remains under heavy sample use. The mapping sizes also exclude the worker thread’s stack and dynamic allocations. To establish a practical RAM budget, measure available memory and peak usage on the synth under demanding playback and loading conditions.

## Interprocessor communication

For the [waveform display](features/waveform.md), QNX identifies the sample triggered by a note and computes its peaks in a worker thread. It sends the result over the PCIe message queue in 64 words. The PIC checks the frame before replacing the displayed waveform. It draws the Start, End and loop markers locally, so moving a marker does not require another sample read.

In 2.2.2.2.7 the [QNX sender](firmware_builder/direct/waveform_qnx.c) computes the sample overview. Its code and read-only data use 9,296 bytes starting at `0x105000`. The [runtime memory breakdown](#writable-memory-at-runtime) explains why the writable mapping grows by 151,104 bytes while the file grows by only 9,344 bytes. The [linker](firmware_builder/direct/waveform.py) installs hooks for note events, queue writes and the processing barrier.

## OLED displays

The [PIC receiver](firmware_builder/direct/waveform_pic.py) collects a complete frame before displaying it. Each of four front buffers stores 62 packed words representing 246 visible columns. The receiver, tick and draw routines occupy 1,020 bytes of the reclaimed flash. Two hook routines add 84 bytes. See the [waveform guide](features/waveform.md) for the message format and drawing algorithm. The reservation for display state belongs to the controller and does not increase sample capacity.

### Why keep the OLED layout?

The three displays use 96 KiB plus 24 bytes of headers. Two main-screen drawing paths write through row 77 even though only rows 0–63 are visible. Two redraws on the second smaller display reach row 131 and clear parts of the next RAM object in emulation. Changing the row spacing redirects those writes into proposed feature storage. The effect of the original writes on hardware remains unknown.

A separate experiment kept the existing row spacing and changed both display clear paths in emulation. It preserved **48 KiB in 256 separate 192-byte pieces** across the two smaller displays. The rendered pixels and display transfers matched on the tested paths. This remains a fallback if the contiguous block proves insufficient. The current firmware still clears those pieces.

## SSD and boot environment

The SSD contains the QNX boot image at `.boot/x86_64-generic.bin` and a separate ProphetX application. Extracting the application from a firmware update cannot replace a full disk backup. The maintenance tool uses the boot image from the backup to prepare a recovery environment.

See [SSD backup and expansion](SSD%20expansion/README.md), [firmware recovery](RECOVERY.md), [QNX application repair with QEMU](SSD%20expansion/RECOVERY.md) and the [changelog](README.md).

### Boot speed postmortem

Two attempts to speed up or measure startup passed host checks but failed on the synth. Neither change is in the current firmware.

**Skipping manifest parsing.** During startup, the QNX application parses sample-group manifests to look up UUIDs. Build `2.2.2.1.3` checked the column headers first and skipped the full parse when the missing columns ruled out a usable UUID. The shortcut produced the same UUID output as the stock parser for all 927 manifests tested. On hardware, the progress bar filled and the synth hung. The bar alone could not identify which startup stage had stalled.

**Tracing startup.** A later diagnostic build based on `2.2.2.1.15` stopped with “Cannot reach audio processor”. It wrote trace data to disk at QNX offset `0x7F97`, before the first `ProcessLoop` call. The message thread waits for a flag that this call sets. A blocking write there could have delayed the PIC handshake. Neither failure’s cause was confirmed, and the trace yielded no usable startup timings.

**Why the backup failed.** On the first SSD, the boot image was intact, but `ProphetX` and `ProphetXBackup` both contained the failed application. Five seconds after launch, `startup.sh` checks whether the process still exists. A hung process can pass that check, causing the script to copy the broken application over the working backup. SysEx recovery failed in both cases. [Replacing both application copies](SSD%20expansion/RECOVERY.md) restored the first drive. An SSD restore resolved the second failure.

## Outstanding research questions

- **PIC stack and RAM.** How low does the stack pointer fall during startup, heavy use, diagnostics and recovery? Are there other users of the proposed [95 KiB block](#pic-ram-budget)?
- **QNX memory.** How much RAM remains during demanding playback and sample loading, including worker stacks and dynamic allocations?
- **Application size.** How large an executable will the updater and loader accept beyond the [current linker ceiling](#qnx-helper-reservations)?
- **OLED writes.** What effect do the off-screen writes seen in emulation have on the physical instrument? See the [display layout investigation](#why-keep-the-oled-layout).
