# PX-RE: unofficial resources for the Sequential Prophet X

[Browser-based firmware patcher](https://water-feature.github.io/PX-RE/) · [SSD Tools](SSD%20expansion/README.md) · [Hardware and software architecture](ARCHITECTURE.md)

<img width="3627" height="815" alt="DSCF4341-EDIT (1)" src="https://github.com/user-attachments/assets/ae2b7896-605d-4646-afc4-67acbed88af7" />


## Changelog

| PxUpdate   | Date&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; | Change                                                                                                                                                                                                                                                                                                                                     |
| ---------- | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 2.2.2.2.8  | 2026-12-21 | [Waveform display](features/waveform.md) - last-played sample on currently-selected instrument                                                                                                                                                                                                                   |
|            |            | [Stretch activation and linked velocity edits](features/stretch.md#corrections-included-in-22227) - bugfix                                                                                                                                                                                                                               |
|            |            | [Faster voice-steal fade](features/voice-stealing.md#faster-quick-release-in-22228) - bugfix                                                                                                                                                                                                                                             |
|   |            | [Full Main version display](ARCHITECTURE.md#full-main-revision-in-the-global-menu) - small tweak to display full 'main' version number                                                                                                                                                                                                 |
|   |            | [Reclaimed controller flash](ARCHITECTURE.md#reclaimed-pic-flash) - compacted display startup data to reclaim 98kb of flash space                                                                                                                                                                                                      |
|   |            | [Preset scheduling](features/preset-browsing.md) - further tweaks to speed up preset browsing.                                                                                                                                                                                                                                         |
| 2.2.2.2.2  | 2026-10-11 | [Shorter loop divisions](features/loop-sync.md) - Added 1/32 and 1/64 loop sync divisions.                                                                                                                                                                                                                                             |
|   |            | [Type encoder](features/instrument-selection.md) - changing Type selects the second instrument entry when available, skipping the blank first entry.                                                                                                                                                                                   |
|  |            | [Loop scrolling](features/window-scrolling.md) - reduced clicks when scrolling across loop boundaries. Still not perfect!                                                                                                                                                                                                              |
|   |            | [Stretch velocity](features/stretch.md) - Stretch selects the held note’s velocity layer and allows menu changes.                                                                                                                                                                                                                      |
|   |            | [Encoder acceleration](features/encoders.md) - fast turns no longer skip ahead through menu values. Sample controls remain accelerated.                                                                                                                                                                                                |
|   |            | [Preset browsing](features/preset-browsing.md) - reduced display lag when browsing presets.                                                                                                                                                                                                                                            |
|   |            | [Center moves window](features/center-moves-window.md) - turning Center past either edge shifts Start and End together.                                                                                                                                                                                                                |
|   |            | [Linked layer editing](features/endpoint-editing.md) - protected the sample window when editing both layers. Moving Start or End can push Center.                                                                                                                                                                                      |
|   |            | [Sample tail bug fix](features/sample-tail.md) - extending End after playback finishes no longer retriggers the sample tail.                                                                                                                                                                                                           |
|   |            | [Sample-end fade](features/sample-end-fade.md) - reduce clicks by adding a 5 ms fade at the end of unlooped samples, including reverse playback                                                                                                                                                                                        |
|   |            | [SysEx bug fix](features/sysex.md) — synth no longer has to be set to channel 2 to receive sysex                                                                                                                                                                                                                                       |
| 2.2.2.0.2  | 2026-10-3  | [Voice stealing bug fix](features/voice-stealing.md) - voice stealing now respects the amp envelope attack, reducing clicks on retrigger.                                                                                                                                                                                              |
| 2.2.2.0.0  | 2022-02-02 | Factory firmware - Sequential’s original update is the input for the patcher.                                                                                                                                                                                                                                                          |
|            |            |                                                                                                                                                                                                                                                                                                                                            |

## Installation

1. Read the [recovery guide](RECOVERY.md) and [back up your SSD](SSD%20expansion/README.md#2-back-up-the-original-ssd). Installing unofficial firmware carries risk.
2. Get the original [Sequential OS](https://sequential.com/support/download/prophet-x-operating-system/) and extract `PxUpdate_V2.2.2.0.0.bin`.
3. Open the [browser patcher](https://water-feature.github.io/PX-RE/) and select that file. For offline use, download the repository, extract it and open `website/index.html`. Processing stays on your computer.
4. Copy `PxUpdate_V2.2.2.2.8.bin` to your update USB drive. Keep the filename exactly as shown. Check the saved copy against the values below.
5. Follow [Sequential’s update instructions](https://sequential.com/updating-prophet-x-os/).

The SSD tools work independently of the firmware patcher. Keep firmware files, extracted components and disk images private.

## Independently verify the saved file

Compare both the size and SHA-256 with these values. Renaming a file does not change its identity.

| File | Bytes | SHA-256 |
|---|---:|---|
| Factory 2.2.2.0.0 | 3,099,064 | `a4b304b3bb48ca933ae63c99c0098698c497ebfc7c38ab2a823b5e0df4919fa9` |
| Patched 2.2.2.2.8 | 3,197,128 | `5cb2f1ab837dc56b370d35af2024d0742324cbc88d6ebdbf70a96e12a2874211` |

This command reads the saved file independently of the patcher. Replace the path with your output path; use `py -3` on Windows:

```sh
python3 -c "import hashlib,pathlib,sys; p=pathlib.Path(sys.argv[1]); b=p.read_bytes(); print('Bytes:',len(b)); print('SHA-256:',hashlib.sha256(b).hexdigest())" /path/to/private-workspace/PxUpdate_V2.2.2.2.8.bin
```

Require **both** final values to match before installation. Repeat the check on the copy placed on the update media. A mismatch means that copy is not the documented final package.

## Development

[Build locally](firmware_builder/README.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md)

This project is unaffiliated with Sequential. Thanks to [rvense](https://rven.se/prophet-x/) for the early research. Development used LLMs throughout. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
