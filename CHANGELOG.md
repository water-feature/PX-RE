# Firmware changelog

| Changes | PxUpdate |
| --- | --- |
| [Screen Lock](features/screen-lock.md) — Hold `Revert` and press `Show` to keep the current page on the OLED. Press either button to unlock it. | `2.2.2.2.9` |
| [Waveform display](features/waveform.md) — The OLED shows the sample that played for the last note on the selected instrument, including the velocity layer and round-robin variation the engine chose. | `2.2.2.2.8` |
| [Faster voice-steal fade](features/voice-stealing.md#faster-quick-release-in-22228) — Shortened the quick release from four audio blocks to three, reducing the fade from about 2.67 ms to 2 ms at 48 kHz. | `2.2.2.2.8` |
| [Stretch activation and linked edits](features/stretch.md#corrections-included-in-22227) — Enabling Stretch again keeps the current velocity layer and sends the selection back to the controller. With `Both` selected, velocity edits now reach both layers. | `2.2.2.2.7` |
| [Main version display](ARCHITECTURE.md#full-main-revision-in-the-global-menu) — The Global menu now shows the full Main firmware revision so you can identify the installed build. | `2.2.2.2.5` |
| [Controller flash](ARCHITECTURE.md#reclaimed-pic-flash) — Compacted the display startup data to free 98 KB of PIC flash for firmware changes. | `2.2.2.2.4` |
| [Preset scheduling](features/preset-browsing.md) — Shortened the delay between preset loads and updated the bank and program numbers while the selected preset is still loading. | `2.2.2.2.3` |
| [Shorter loop divisions](features/loop-sync.md) — Added `1/32` and `1/64` before `1/16` in the Sync menu while preserving the stored values of existing divisions. | `2.2.2.2.2` |
| [Instrument selection](features/instrument-selection.md) — Changing `Type` skips the blank first entry and selects the second instrument when available. | `2.2.2.2.0` |
| [Loop scrolling](features/window-scrolling.md) — Reduced clicks when scrolling across loop boundaries. Some clicks can still occur. | `2.2.2.1.15` |
| [Center modulation](features/endpoint-editing.md#center-modulation-follow-up---222112) — With Loop on, LFO modulation that pushes `Center` past an edge moves the whole window. The window returns as the modulation recedes, leaving the stored endpoints unchanged. | `2.2.2.1.12` |
| [Sample-end fade under pitch modulation](features/sample-end-fade.md) — Fixed clicks that could still occur at the end of a sample when an LFO modulated pitch. | `2.2.2.1.11` |
| [Stretch velocity selection](features/stretch.md) — Stretch uses the velocity layer of the held note. You can also change the layer from the menu while Stretch is active. | `2.2.2.1.8` |
| [Encoder acceleration](features/encoders.md) — Fast turns no longer skip ahead through menu values. Sample controls retain acceleration for large adjustments. | `2.2.2.1.4` |
| [Preset browsing](features/preset-browsing.md) — Turning the encoder updates the pending preset without restarting the load timer on every step, reducing display lag during fast scrolling. | `2.2.2.1.2` |
| [Moving the sample window](features/center-moves-window.md) — Turning `Center` past either edge shifts `Start` and `End` together, preserving the window length. | `2.2.2.0.9` |
| [Linked layer editing](features/endpoint-editing.md) — Each layer now checks its own limits when you edit both layers together, preventing `Start` from crossing `End`. Either endpoint can push `Center` along. | `2.2.2.0.8` |
| [Sample tail](features/sample-tail.md) — Extending `End` after playback finishes no longer retriggers the tail of the sample. | `2.2.2.0.6` |
| [Sample-end fade](features/sample-end-fade.md) — Added a 5 ms fade to reduce clicks at the end of unlooped samples, including during reverse playback. | `2.2.2.0.5` |
| [SysEx reception](features/sysex.md) — The Prophet X now accepts SysEx regardless of the selected MIDI channel. Ordinary MIDI messages still follow the channel setting. | `2.2.2.0.3` |
| [Voice stealing](features/voice-stealing.md) — When a new note takes over a busy voice, the amp envelope now respects the attack setting, reducing clicks on retrigger. | `2.2.2.0.2` |
| **Factory firmware** — Sequential’s original Prophet X update, used as the input for the patcher. | `2.2.2.0.0` |
