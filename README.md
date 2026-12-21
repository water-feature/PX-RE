# PX-RE: unofficial resources for the Sequential Prophet X

[Browser-based firmware patcher](https://water-feature.github.io/PX-RE/) · [SSD Tools](SSD%20expansion/README.md) · [Hardware and software architecture](ARCHITECTURE.md)


## Firmware changelog

| PxUpdate  | Date&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp; | Change                                                                                                                                               |
| --------- | ---------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| 2.2.2.2.9 | 2026-12-22                                                                                     | [Screen Lock](features/screen-lock.md) - hold Revert + press Show to lock the screen on the current page; press either button to exit                |
| 2.2.2.2.8 | 2026-12-21                                                                                     | [Waveform display](features/waveform.md) - last-played sample on currently-selected instrument                                                       |
|           |                                                                                                | [Stretch activation and linked velocity edits](features/stretch.md#corrections-included-in-22227) - bugfix                                           |
|           |                                                                                                | [Faster voice-steal fade](features/voice-stealing.md#faster-quick-release-in-22228) - bugfix                                                         |
|           |                                                                                                | [Full Main version display](ARCHITECTURE.md#full-main-revision-in-the-global-menu) - small tweak to display full 'main' version number               |
|           |                                                                                                | [Reclaimed controller flash](ARCHITECTURE.md#reclaimed-pic-flash) - compacted display startup data to reclaim 98kb of flash space                    |
|           |                                                                                                | [Preset scheduling](features/preset-browsing.md) - further tweaks to speed up preset browsing.                                                       |
| 2.2.2.2.2 | 2026-10-11                                                                                     | [Shorter loop divisions](features/loop-sync.md) - Added 1/32 and 1/64 loop sync divisions.                                                           |
|           |                                                                                                | [Type encoder](features/instrument-selection.md) - changing Type selects the second instrument entry when available, skipping the blank first entry. |
|           |                                                                                                | [Loop scrolling](features/window-scrolling.md) - reduced clicks when scrolling across loop boundaries. Still not perfect!                            |
|           |                                                                                                | [Stretch velocity](features/stretch.md) - Stretch selects the held note’s velocity layer and allows menu changes.                                    |
|           |                                                                                                | [Encoder acceleration](features/encoders.md) - fast turns no longer skip ahead through menu values. Sample controls remain accelerated.              |
|           |                                                                                                | [Preset browsing](features/preset-browsing.md) - reduced display lag when browsing presets.                                                          |
|           |                                                                                                | [Center moves window](features/center-moves-window.md) - turning Center past either edge shifts Start and End together.                              |
|           |                                                                                                | [Linked layer editing](features/endpoint-editing.md) - protected the sample window when editing both layers. Moving Start or End can push Center.    |
|           |                                                                                                | [Sample tail bug fix](features/sample-tail.md) - extending End after playback finishes no longer retriggers the sample tail.                         |
|           |                                                                                                | [Sample-end fade](features/sample-end-fade.md) - reduce clicks by adding a 5 ms fade at the end of unlooped samples, including reverse playback      |
|           |                                                                                                | [SysEx bug fix](features/sysex.md) — synth no longer has to be set to channel 2 to receive sysex                                                     |
| 2.2.2.0.2 | 2026-10-3                                                                                      | [Voice stealing bug fix](features/voice-stealing.md) - voice stealing now respects the amp envelope attack, reducing clicks on retrigger.            |
| 2.2.2.0.0 | 2022-02-02                                                                                     | Factory firmware - Sequential’s original update is the input for the patcher.                                                                        |
|           |                                                                                                |                                                                                                                                                      |

## Installation

1. Read the [recovery guide](RECOVERY.md) and [back up your SSD](SSD%20expansion/README.md#2-back-up-the-original-ssd). Installing unofficial firmware carries risk.
2. Download the latest factory [firmware file](https://sequential.com/support/download/prophet-x-operating-system/) and extract `PxUpdate_V2.2.2.0.0.bin`.
3. Open the [browser patcher](https://water-feature.github.io/PX-RE/) and select that file. To build manually, use the python [firmware builder](firmware_builder).
4. Copy `PxUpdate_V2.2.2.2.9.bin` to your update USB drive and follow [Sequential’s update instructions](https://sequential.com/updating-prophet-x-os/).


## Development

[Build locally](firmware_builder/README.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md)

This project is unaffiliated with Sequential. Thanks to [rvense](https://rven.se/prophet-x/) for the early research. Development used LLMs throughout. See [LICENSE](LICENSE) and [NOTICE](NOTICE).
