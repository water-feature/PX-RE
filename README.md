<h3 align="left">PX-RE</h3>

Unofficial Prophet X firmware patches, SSD tools and reverse-engineering documentation 

<p align="left">
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/version-2.2.2.2.9-2ea043" alt="Version 2.2.2.2.9"></a> <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/updated-22%20Dec%202026-2ea043" alt="Updated 22 Dec 2026"></a>
</p>
<p align="left">
  <a href="https://water-feature.github.io/PX-RE/">Browser patcher</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/SSD%20expansion/README.md">SSD tools</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/RECOVERY.md">Recovery</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/ARCHITECTURE.md">Architecture</a> ·
  <a href="https://github.com/water-feature/PX-RE/blob/main/CONTRIBUTING.md">Contributing</a>
</p>

<p align="center">
  <img src="website/banner.jpg" width="900" alt="Prophet X OLED displaying the sample waveform view">
</p>

### Instructions

1. Read the [recovery guide](RECOVERY.md) and ensure you have a midi interface available. Rolling back to stock firmware is possible.
2. Download [factory firmware](https://sequential.com/support/download/prophet-x-operating-system/) and flashing instructions direct from Sequential. Unzip and locate `PxUpdate_V2.2.2.0.0.bin`.
3. Grab a screwdriver, remove your SSD and use the [PX SSD tool](SSD%20expansion) to create a backup image. The same tool can be used to clone the image to a larger SSD, increasing capacity for user samples.
4. Patch your factory firmware using the [browser patcher](https://water-feature.github.io/PX-RE/) or the [Python patcher](firmware_builder).
5. Copy to a suitable USB stick and update your synth.

>[!CAUTION]
>Understand the risks before flashing! I've tested these patches on my own Prophet X and successfully recovered from various bad states, but we’re in uncharted territory so proceed with caution.


### Feature overview

**Screen Lock:** Hold `Revert` + press `Show` to lock. Press either to unlock.  
**Waveform display:** Shows the last sample played on the selected instrument.  
**Clicks and pops:** Reduced at sample endpoints and when scrolling across loop boundaries.  
**Voice stealing:** Now respects the amp envelope attack, reducing clicks on retrigger.  
**Sample tail:** Extending `End` after playback stops no longer retriggers the sample tail.  
**Sample window:** Turn `Center` past either edge to move the whole window.  
**Start and End:** Moving `Start` or `End` past `Center` now moves `Center` too.  
**Stretch:** Select the velocity layer of the held note.  
**Loop sync:** Added `1/32` and `1/64` divisions.  
**Instrument type:** Skips the blank first entry on non-empty categories.  
**Preset browsing:** Reduced display lag when scrolling through presets.  
**Disable encoder acceleration:** except in sample controls.  
**SysEx reception:** No longer requires MIDI channel 2 or Omni.

[Full changelog](CHANGELOG.md)  
[Roadmap](ROADMAP.md)

### Credits & legal

No affiliation with Sequential. Thanks to [rvense](https://rven.se/prophet-x/) for the early Prophet X research. LLMs used throughout.

Open source under [MIT License](LICENSE). See [NOTICE](NOTICE) for legal and source provenance details.
