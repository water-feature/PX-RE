<h3 align="center">PX-RE: Unofficial firmware patches, SSD tools, and reverse-engineering docs for the Sequential Prophet X.</h3>
<p align="center">
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-2.2.2.2.9-2ea043" alt="Version 2.2.2.2.9"></a> <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/released-22%20Dec%202026-2ea043" alt="Released 22 Dec 2026"></a>
</p>
<p align="center">
  <a href="https://water-feature.github.io/PX-RE/">Browser patcher</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/SSD%20expansion/README.md">SSD tools</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/RECOVERY.md">Recovery</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/ARCHITECTURE.md">Architecture</a>
</p>

<p align="center">
  <img src="website/banner.jpg" width="900" alt="Prophet X OLED displaying the sample waveform view">
</p>

### Firmware features

**Screen Lock:** Hold `Revert` and press `Show` to keep the current page on screen.  
**Waveform display:** See the waveform of the last note played on the selected instrument.  
**Reduced clicks and pops:** Hear fewer clicks at sample ends and when scrolling across loop boundaries.  
**Voice stealing:** Retriggered notes now respect the amp envelope attack.  
**Sample tail:** Extending `End` after playback stops no longer retriggers the sample tail.  
**Sample window:** Turn `Center` past either edge to move the whole window.  
**Start and End:** Moving `Start` or `End` past `Center` now moves `Center` too.  
**Stretch:** Select the velocity layer of the held note.  
**Loop sync:** Two shorter divisions are available, `1/32` and `1/64`.  
**Instrument type:** Changing type skips the blank first entry when another instrument is available.  
**Preset browsing:** The display updates faster as you scroll through presets.  
**Encoder acceleration:** Only sample controls accelerate when you turn an encoder quickly.  
**SysEx reception:** The Prophet X can receive SysEx on MIDI channels other than channel 2.

[Full changelog](CHANGELOG.md)

### Instructions

> [!WARNING]
> This unofficial firmware is independent of Sequential. Before installing, [back up your SSD](SSD%20expansion/README.md#2-back-up-the-original-ssd) and have a DIN MIDI interface ready for [SysEx recovery](RECOVERY.md). You can roll back to the factory OS.

1. Download [Sequential’s Prophet X OS](https://sequential.com/support/download/prophet-x-operating-system/) and extract `PxUpdate_V2.2.2.0.0.bin`.
2. Select the file in the **[browser patcher](https://water-feature.github.io/PX-RE/)** and click **Patch firmware**. The patcher verifies both files locally. Nothing is uploaded.
3. Copy `PxUpdate_V2.2.2.2.9.bin` to a USB flash drive and follow [Sequential’s update instructions](https://sequential.com/updating-prophet-x-os/) 

### Documentation

| Guide | What it covers |
| --- | --- |
| [Recovery guide](RECOVERY.md) | MIDI SysEx recovery (`PX_Main_2.2.2.0.0.syx`), SSD restore, and rolling back to stock |
| [SSD backup & expansion](SSD%20expansion/README.md) | Full-disk SSD backup and upgrading to a larger SATA SSD (up to 2 TB) |
| [Architecture](ARCHITECTURE.md) | Prophet X hardware/software architecture, package layout, and reclaimed PIC flash |
| [Firmware builder](firmware_builder/README.md) | Building `PxUpdate` locally in Python, directory map, and emulator checks |
| [Browser patcher internals](website/README.md) | How the client-side patcher works, offline usage, and recipe regeneration |
| [Roadmap](ROADMAP.md) | Features in progress, planned ideas, and open investigations |
| [Contributing](CONTRIBUTING.md) | Bug reports, pull requests, required checks, and hardware-safety guidelines |

### Credits & legal

Thanks to [rvense](https://rven.se/prophet-x/) for the early Prophet X research. Development used LLMs throughout.

Project source code and documentation are released under the [MIT License](LICENSE). See [NOTICE](NOTICE) for legal and source provenance details.
