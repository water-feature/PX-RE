# Prophet X recovery

Keep the factory update `PxUpdate_V2.2.2.0.0.bin`, the factory recovery file `PX_Main_2.2.2.0.0.syx`, and an [SSD backup](SSD%20expansion/README.md#2-back-up-the-original-ssd) available privately. Recovery differs between the PIC controller and the SSD-resident QNX system. The synth does not perform any version gating, so rollback to an earlier firmware version is always possible. This has been tested on hardware.


## PIC / Main OS recovery over MIDI

Download **`PX_Main_2.2.2.0.0.syx`** from the attachment in [Sequential's Prophet X OS forum post](https://forum.sequential.com/index.php?topic=2656.0) (this is the factory PIC / Main OS recovery file; the `.bin` will not work here). Power off the instrument. Hold **SAMPLE STRETCH** while powering it on to enter bootloader mode, then transmit the appropriate factory recovery `.syx` file through the synth's DIN MIDI input using a SysEx sender. Wait for reception and the update to complete, then restart. Finally, install your preferred `.bin` firmware via item 33 in the synth's global menu.   

Verify the downloaded `PX_Main_2.2.2.0.0.syx` matches the retained recovery file before transmitting it:

- **Size:** 2,398,215 bytes
- **SHA-256:** `63882cc635caa42dfaa45f0bde6545b406c78e248128732663736d946b94daf0`

Note: This recovery path does not repair the SSD's QNX application or filesystem. If the sysex recovery process fails, the issue is likely related to the QNX system on the SSD - proceed to the next step.

## SSD / QNX recovery

Restore a [verified full-disk backup](SSD%20expansion/README.md#2-back-up-the-original-ssd) or refit the unchanged original SSD. This restores the partition table, boot partition, QNX application and sample filesystem together.

**Warning:** Restoring a disk image overwrites the destination drive, including samples and changes made since the backup.
