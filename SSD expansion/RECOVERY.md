# Repairing the Prophet X QNX application with QEMU

For routine [SSD recovery](../RECOVERY.md#ssd--qnx-recovery), [restore a verified full-disk backup](README.md#3-restore-and-expand-to-the-replacement-ssd) or refit the unchanged original SSD.

In v1.1, confirming `ERASE` starts a whole-disk restore and formatting follows automatically after the partition check. To preserve current samples on the affected SSD, use the manual repair procedure below instead. The PC boot-stick removal message applies only to the live ISO. Leave the backup drive and any VM system disk connected.

This procedure is for a known application failure when the boot partition and sample filesystem are intact and you want to preserve newer data. **You still need a backup image** to build the maintenance image and attach a second disk in QEMU.

After a failed attempt to increase boot speed, the synth hung after the boot bar. Replacing both copies of the application restored normal boot on hardware.

Both `ProphetX` and `ProphetXBackup` contained the failed application. The stock startup script checks whether the process exists after five seconds; a hung process can pass that check and overwrite the backup.

**Other operating systems:** Recovery on Linux or macOS has not been verified but should be possible via QEMU or UTM. Adapting this procedure would require changes to host paths, command quoting, disk access and SSD identification/unmounting. The QNX commands should remain the same if the emulated IDE controllers and disk order are preserved.

## 1. Prepare Windows

Use an elevated **Command Prompt (cmd.exe)**. The commands below assume the same files and drive mapping as the successful session:

- `C:\Program Files\qemu\qemu-system-x86_64.exe`
- `D:\px-maintenance-vm-boot.img` — maintenance boot image; create it using the [maintenance image builder](README.md#source-code), then copy it to this path. Follow only that image-building step for recovery, not the SSD migration steps.
- `D:\qnx-backup.img` — known-good backup image
- `D:\PX_Recovery` — existing folder for transfers
- `\\.\PhysicalDrive2` — affected synth SSD, offline in Windows

**Confirm the physical disk number before launching.** PhysicalDrive2 was correct in our session; another machine or reconnection may assign a different number. Match the SSD model and capacity in Windows Disk Management. Set that SSD offline. Do not initialize or format it.

### Obtain the replacement executable

Choose a firmware update that you know boots correctly on your synth and is compatible with its installed PIC firmware. You need the QNX application from that update, not necessarily the newest build and not specifically .1.2.

Extract the application directly from the complete update `.bin` with [extract_qnx.py](extract_qnx.py). It uses only Python's standard library (Python 3.10 or newer) and runs on Windows, Linux or macOS. From the downloaded repository folder, run this in Windows Command Prompt, replacing the input path:

```bat
python "SSD expansion\extract_qnx.py" "C:\path\to\PxUpdate.bin" -o "D:\PX_Recovery\recovery.elf"
```

On Linux or macOS, use `python3` and the corresponding host paths. The output must be a new file outside the repository. The command verifies the update identity, container checksums and x86-64 ELF structure, then prints the extracted application's size and SHA-256. It does not patch firmware or access the SSD.

Use the official factory 2.2.2.0.0 update. For another known-good compatible update, add `--expected-sha256 HASH`, using an independently verified SHA-256 for that exact update. A matching hash and valid structure do not establish that an update boots correctly or is compatible with your installed PIC firmware.

The extracted executable normally uses the **`.elf` extension**. Copy or save it to:

```text
D:\PX_Recovery\recovery.elf
```

Renaming a complete update `.bin` to `.elf` does not extract its application. On the synth SSD, this same executable must be named `ProphetX` and `ProphetXBackup`, **without an extension**. The copy commands below handle those names.

File size varies between patched builds; do not require the historical .1.2 size or hash.

## 2. Launch the proven VM configuration

Paste this as one command in elevated cmd.exe, after confirming PhysicalDrive2:

```bat
"C:\Program Files\qemu\qemu-system-x86_64.exe" -m 512 -machine pc -drive file=D:\px-maintenance-vm-boot.img,if=ide,index=0,format=raw -drive file=D:\qnx-backup.img,if=ide,index=1,format=raw,snapshot=on -drive file=\\.\PhysicalDrive2,if=ide,index=2,format=raw -drive file=fat:rw:D:\PX_Recovery,if=ide,index=3,format=raw -boot c -display none -serial mon:stdio
```

The backup image uses a temporary snapshot overlay. The physical SSD is passed through directly and can be written by the guest. Initially mount its filesystems read-only.

Do not edit the Windows transfer folder while QEMU is running. Unmount it and quit QEMU before changing its contents from Windows.

## 3. Start the QNX disk driver

At the QNX `#` prompt, enter **one short line at a time**. Long pasted lines were truncated by the serial console during our session.

```sh
p=/lib/dll
export PCI_HW_MODULE=$p/pci/pci_hw-Intel_x86.so
export PCI_BKWD_COMPAT_MODULE=$p/pci/pci_bkwd_compat.so
pci-server --aspace-enable &
waitfor /dev/pci
a=ioport=0x1f0,irq=14
b=ioport=0x170,irq=15
devb-eide eide $a eide $b &
waitfor /dev/hd3
ls -l /dev/hd*
```

Expected mapping for this launch:

| Guest device | Contents |
|---|---|
| `/dev/hd0` | Maintenance boot image |
| `/dev/hd1` | Backup image with temporary overlay |
| `/dev/hd2` | Physical synth SSD |
| `/dev/hd2t177` | Physical SSD boot partition |
| `/dev/hd2t179` | Physical SSD content/application partition |
| `/dev/hd3t6` | Windows transfer folder, presented as FAT |

Plain `devb-eide cam quiet` did not discover disks in the failed attempts. Explicit IDE ports above worked after a fresh VM launch. If no `/dev/hd*` devices exist, fix disk discovery before attempting mounts. An empty `/dev/pci` directory alone is not evidence that PCI startup failed.

To check QEMU attachments, press **Ctrl+A, then C** to enter the monitor:

```text
info block
info pci
```

Confirm the intended physical drive is attached at IDE index 2. Press Ctrl+A, then C again to return to QNX. `quit` at the monitor exits QEMU; unmount filesystems first.

## 4. Preserve evidence read-only

Create separate mount directories:

```sh
mkdir /failed
mkdir /boot
mkdir /out
mount -t qnx6 -o ro /dev/hd2t179 /failed
mount -t qnx6 -o ro /dev/hd2t177 /boot
mount -t dos /dev/hd3t6 /out
mount
ls -l /failed/ProphetX*
cat /failed/startup.sh
ls -l /boot/.boot/x86_64-generic.bin
```

Use separate mountpoints. We accidentally mounted both SSD partitions on `/failed` once; the boot partition then obscured the application files.

Export evidence without changing the SSD:

```sh
cp -p /failed/ProphetX /out/ProphetX
cp -p /failed/ProphetXBackup /out/ProphetXBackup
cp -p /failed/startup.sh /out/startup.sh
cp -p /boot/.boot/x86_64-generic.bin /out/boot.bin
ls -l /out
sync
umount /failed
umount /boot
umount /out
```

Enter the QEMU monitor with Ctrl+A, then C and type:

```text
quit
```

The evidence copies are now in `D:\PX_Recovery`. Preserve them before restoring the application. In the recorded recovery, both applications contained the failed build, while the boot image and startup script were unchanged. No boot-partition rewrite was needed.

## 5. Restore both application files

With QEMU stopped, confirm `recovery.elf` is the final extracted executable obtained in section 1 and is in the transfer folder. Launch the same QEMU command and run the driver setup again.

```sh
mkdir /in
mkdir /fix
mount -t dos /dev/hd3t6 /in
ls -l /in/recovery.elf
mount -t qnx6 /dev/hd2t179 /fix
mount
ls -l /fix/ProphetX*
```

Before copying, confirm `/fix` is the physical SSD's **content partition**, and the original files are present. Then:

```sh
cp /in/recovery.elf /fix/ProphetX
cp /in/recovery.elf /fix/ProphetXBackup
chmod 777 /fix/ProphetX
chmod 777 /fix/ProphetXBackup
sync
ls -l /fix/ProphetX*
```

Both should have the same size as `/in/recovery.elf`, with executable permissions. The historical recovery used this same copy procedure. Leave startup.sh and the boot partition as they are.

## 6. Finish and optionally verify the copies

Unmount, remount read-only and export the repaired copies:

```sh
umount /fix
mount -t qnx6 -o ro /dev/hd2t179 /fix
cp /fix/ProphetX /in/repaired-main
cp /fix/ProphetXBackup /in/repaired-backup
sync
umount /fix
umount /in
```

Quit QEMU through its monitor. The read-back files are now in the Windows transfer folder. You can compare them byte for byte with the replacement executable, without any fixed version-specific hash:

```bat
fc /b D:\PX_Recovery\recovery.elf D:\PX_Recovery\repaired-main
fc /b D:\PX_Recovery\recovery.elf D:\PX_Recovery\repaired-backup
```

Each comparison should report no differences. After a completed VM shutdown, disconnect the SSD, reinstall it in the synth and test boot. If it still hangs, preserve the evidence and investigate further; the procedure does not justify formatting or rewriting the boot partition.

## Troubleshooting from the actual session

- **No `/dev/hd*`:** the disk driver has not discovered the drives. Restart QEMU fresh and use the explicit IDE-port setup. Avoid accumulating duplicate devb-eide processes.
- **DOS mount returns Invalid argument:** first check `/dev/hd3t6` exists. In our session this error occurred before disks were discovered; the same mount worked afterward.
- **Application files disappear after a boot mount:** check `mount` for two partitions sharing a mountpoint. Unmount the covering filesystem and use distinct directories.
- **No `/failedboot/.boot/x86_64-generic.b`:** the actual filename is `x86_64-generic.bin`; use short commands to avoid serial-line truncation.
- **Cannot reach the synth update menu:** this procedure restores the SSD application externally, so it does not depend on that menu. SysEx recovery had not repaired the failing SSD application in this case.
