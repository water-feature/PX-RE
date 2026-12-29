## Prophet X SSD tool

A bootable Linux-based tool that backs up the entire Prophet X SSD to a local image file, and restores it to the factory drive, a same-size replacement, or a larger SATA SSD for more sample storage.

- Works with stock and patched firmware. No firmware update is required.
- The factory SSD is mounted read-only during backup.
- Keep the original drive as a fallback if you upgrade.

**Steps:** [Boot the tool](#1-boot-the-tool) → [Back up](#2-back-up-the-original-ssd) → [Restore and expand](#3-restore-and-expand-to-the-replacement-ssd) → [Fit and test](#4-fit-and-test-in-the-prophet-x)

---

### What you need

| Item | Notes |
| --- | --- |
| **Original Prophet X SSD** | Power off the synth and [remove the drive](https://www.youtube.com/watch?v=tF9Ji9iL00g). |
| **USB-to-SATA adapter** | Connects the SSD to your computer. A PC booted directly from USB can also use an internal SATA port. |
| **Spare USB stick** | 1 GB or larger. Only needed to boot a PC directly from USB. It will be erased. |
| **Separate backup storage** | 245 GB free for the stock 240 GB SSD. For other drives: full drive capacity plus 64 MiB. |
| **Replacement SATA SSD** | For a restore or upgrade. At least as large as the original, up to 2 TB, with 512-byte logical sectors. Tested with a 500 GB SSD. |

> [!CAUTION]
> If macOS or Windows asks to initialise or format the SSD, choose **Ignore** or **Cancel**.

### Downloads

Download the **v1.1** image for your computer from [GitHub Releases (`ssd-tools-v1.1`)](https://github.com/water-feature/PX-RE/releases/tag/ssd-tools-v1.1). Check that the menu shows **v1.1** before connecting an SSD.

| Computer | Download | Boot with |
| --- | --- | --- |
| Apple silicon Mac | [`Prophet-X-SSD-Tool-v1.1-macOS-ARM64.qcow2`](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.1/Prophet-X-SSD-Tool-v1.1-macOS-ARM64.qcow2) | [UTM](https://mac.getutm.app/) |
| 64-bit Intel or AMD PC | [`Prophet-X-SSD-Tool-v1.1-PC-x86_64.iso`](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.1/Prophet-X-SSD-Tool-v1.1-PC-x86_64.iso) | A USB stick (recommended) or [VirtualBox](https://www.virtualbox.org/) on Windows |

On macOS, run `shasum -a 256 Prophet-X-SSD-Tool-v1.1-macOS-ARM64.qcow2` before importing the disk. On Windows, run `Get-FileHash Prophet-X-SSD-Tool-v1.1-PC-x86_64.iso -Algorithm SHA256` in PowerShell. Compare the result with the matching filename in [`SHA256SUMS`](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.1/SHA256SUMS).

---

### 1. Boot the tool

Open the section for your computer.

<details>
<summary><b>Apple silicon Mac</b> · UTM</summary>
<br>

1. In UTM, choose **Virtualize → Linux**. Allocate **2 GB RAM** and enable **UEFI**.
2. Import the `.qcow2` file as an existing **VirtIO** hard disk. Do not extract it or attach it as a CD. Import a copy to preserve the downloaded checksum. UTM writes to the virtual disk during use. Keep it attached until the VM shuts down. The PC boot-stick removal message does not apply to this disk.
3. In UTM **VM Settings → Sharing**, set **Directory Share Mode** to **VirtFS** (not SPICE WebDAV). With your backup drive already mounted in macOS, set **Shared Directory** to your backup folder *before* starting the VM (allow write access when creating a backup). Do **not** pass the backup drive through UTM’s USB menu.
4. Start the VM. Attach **only** the Prophet X SSD or replacement SSD through UTM’s USB device menu (not backup drives or card readers) and wait a few seconds before rescanning.

</details>

<details>
<summary><b>Intel or AMD PC</b> · Boot directly from USB</summary>
<br>

This is the most reliable option on a PC. Linux sees the SSD directly, so there's no VirtualBox USB passthrough to set up.

1. **Write the ISO to the USB stick** in raw/DD mode, for example with [Rufus](https://rufus.ie/) (choose **DD Image mode** if asked) or [balenaEtcher](https://etcher.balena.io/). This erases the stick. Copying the `.iso` file onto the stick won't work.
2. **Shut Windows down fully** if your backup is stored on (or will be saved to) a Windows-formatted drive, including the PC's own Windows drive: hold **Shift** while clicking **Shut down**. Windows Fast Startup or hibernation can leave the drive locked, which may prevent the tool from reading or writing it.
3. **Boot from the stick** using the PC's boot menu (often **F12**, **F11**, **F8** or **Esc** at power-on), with Secure Boot disabled. Wait for the main menu before removing any drive.
4. **Read the boot media message.** With enough memory the tool copies its compressed filesystem to RAM, checks its SHA-256 and unmounts the boot stick automatically. We recommend at least 2 GB RAM. The tool checks available memory at boot and reserves 1,280 MiB beyond the compressed image size.
   - **Running entirely from RAM. You may now remove the boot USB stick.** You can unplug just the boot stick and reuse its port.
   - **Boot media required.** Keep the stick connected until shutdown. This also applies if you do not see the removal message.

Keep your backup and SSD connected throughout copying and verification. A checksum failure stops startup. Recheck the ISO and recreate the boot stick if that happens.

If Rufus offers a choice, DD Image mode remains the easiest way to preserve the boot layout. The new image can also find its files on a FAT32 partition created in ISO Image mode. Copying the unopened ISO file to a formatted stick still won’t work.

If the normal UEFI entry goes black or stalls, restart and select **Prophet X SSD Restore (safe graphics)** during the five-second GRUB menu. If it still stops, photograph the last visible lines and note the PC model and Rufus mode. You can test booting to the menu with both Prophet X drives disconnected.

</details>

<details>
<summary><b>Windows PC</b> · VirtualBox</summary>
<br>

Use this only if you can't boot from USB. Getting VirtualBox to pass a USB SSD through can be fiddly.

1. Create a **64-bit Linux** VM with **2 GB RAM**. Skip unattended installation and virtual hard disk creation.
2. Mount the downloaded ISO as the optical disk and leave it attached. v1.1 can copy the live filesystem into RAM automatically in VirtualBox too. The removal message only concerns boot media, never the SSD or backup drive.
3. Under **Settings → USB**, enable the **USB 3.0 (xHCI) Controller**. VirtualBox versions older than 7.0 need the Oracle Extension Pack for this.
4. Under **Settings → Shared Folders**, add your backup folder. Leave **Read-only** off when creating a backup. You can enable it for a restore.
5. Start the VM and wait for the tool's menu **before** plugging in the SSD. Then plug it in and tick it under **Devices → USB**. It disappears from Windows while the VM is using it. Cancel any Windows initialise/format prompt.

</details>

> [!NOTE]
> Once the tool is booted, follow the instructions on screen. The rest of this readme provides more details on potential blockers at each step and how to resolve them.

---

### 2. Back up the original SSD

1. **Connect the original SSD.** For internal SATA, connect it before booting. For USB, attach it to the running VM or PC. Choose **2. Create a backup from an SSD**.
2. **Select the drive.** Check the detected model and capacity. If several drives appear, select the original by number.
3. **Choose where to save.** Connect the backup drive, wait for it to spin up and press **R** then **Enter** to refresh the list. Unavailable drives are listed with the reason. If space is insufficient, choose another destination. Select your backup drive or shared folder by number, then type `YES` to start. Existing files are kept.
4. **Wait for `Backup complete`.** Keep the disk image (`.img`), checksum (`.sha256`) and backup details (`.json`) together.
5. **Disconnect the original SSD.** For internal SATA, shut down the PC before removing the drive.

> [!TIP]
> **Backup only?** Choose **3. Shut down** and refit the original SSD in the powered-off Prophet X.

---

### 3. Restore and expand to the replacement SSD

> [!CAUTION]
> Restoring will erase everything on the selected SSD. Disconnect your original Prophet X SSD and double-check the replacement drive’s model, serial number and capacity before continuing.

<details>
<summary><b>Windows VirtualBox with an internal SATA port</b> (raw-disk VMDK, VirtualBox 7.x)</summary>
<br>

If your replacement SSD is connected directly to a motherboard SATA port instead of a USB adapter, create a raw-disk pointer so VirtualBox can write to it directly:

1. Close VirtualBox and open **PowerShell as Administrator**. List your disks and note the replacement SSD's `Number`. Don't pick your Windows system disk or backup drive, and cancel any Windows initialise/format prompt.
   ```powershell
   Get-Disk | Format-Table Number,FriendlyName,SerialNumber,Size,IsBoot,IsSystem,IsOffline
   ```
2. Take **only** the replacement SSD offline (replace `N` with its disk number):
   ```powershell
   Set-Disk -Number N -IsOffline $true
   ```
3. Create the raw-disk pointer on your Windows system drive (replace `PhysicalDriveN` with your disk number):
   ```powershell
   New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\VirtualBox VMs\PX-SSD"
   & "C:\Program Files\Oracle\VirtualBox\VBoxManage.exe" createmedium disk --filename "$env:USERPROFILE\VirtualBox VMs\PX-SSD\replacement-ssd.vmdk" --format VMDK --variant RawDisk --property 'RawDrive=\\.\PhysicalDriveN'
   ```
4. Launch VirtualBox using **Run as administrator**. With the VM powered off, go to **Settings → Storage**, add `replacement-ssd.vmdk` under the SATA controller, and keep `Prophet-X-SSD-Tool-v1.1-PC-x86_64.iso` attached as optical media.
5. Boot the VM. The replacement may appear as `VBOX HARDDISK` without its physical serial. Double-check its capacity and the Windows disk number before confirming `ERASE`.
6. After shutting down the VM, leave the restored SSD offline in Windows and cancel any initialise/format prompts.

</details>

1. **Connect the replacement SSD.** For internal SATA, connect it before booting. For USB, attach it to the running VM or PC. Choose **1. Restore/expand from an existing verified backup**.
2. **Select the backup.** Choose the `.img` file by number. The tool searches the root of each attached drive or shared folder, and one folder deep.
3. **Select the replacement.** Check its model and capacity before selecting it by number.
4. **Confirm.** Type `ERASE` when prompted. Formatting starts automatically after the partition check. The tool checks the partition layout, essential boot files and matching file counts.
5. **Shut down.** Choose **3. Shut down** and wait for the VM or PC to power off before disconnecting the SSD.

#### If the backup drive disconnects during restore

On both Mac and PC, the tool pauses the copy when a backup read fails after disconnection. Reconnect the same drive with the original image unchanged. In UTM or VirtualBox, attach the drive to the VM again if needed. Only drives mounted by the tool can be remounted automatically. For a host shared folder, restore access at the same path. Press Ctrl+C to stop waiting.

The tool reads the application hashes before erasure and compares them with the replacement SSD after copying. This checks three application files. It does not verify every sample.

A disconnected replacement SSD or repeated read failure stops the restore. Start again from the beginning. Keep both drives connected through shutdown. Backup creation and preparation before erasure do not resume automatically.

#### SSD not listed?

During restore, the tool displays a reason for each disk it excludes. Nothing has been written to any disk at this point. Fix the problem, wait for the disk to spin up, then press **R** and **Enter** to rescan.

| Message | Fix |
| --- | --- |
| Disk not shown at all | On VirtualBox, check that USB 3.0 is enabled and the SSD is ticked under **Devices → USB**. Otherwise try another USB port or cable. |
| "512-byte logical sectors" or "model or serial is missing" | Your USB-to-SATA adapter hides or changes the disk details. Try a different adapter, or boot the PC from USB and use an internal SATA port. |
| "mounted" or "held" | Something else is using the disk. On VirtualBox, unplug it, plug it back in and tick it again under **Devices → USB**. |
| "too small" | The replacement must be at least as large as the backup. |

---

### 4. Fit and test in the Prophet X

1. With the Prophet X powered off, fit the replacement SSD.
2. Power on and check that the synth boots, plays factory and user instruments, and imports samples.
3. To check the new available space, connect a USB stick containing PX samples then go **Global → Update Library**.

> [!IMPORTANT]
> If anything goes wrong, power off and refit the original SSD. See the [recovery guide](../RECOVERY.md#ssd--qnx-recovery) or [report a bug](../CONTRIBUTING.md#reporting-a-bug).

---

### Source code

<details>
<summary>Scripts, tests and build notes</summary>
<br>

The scripts included in the bootable images are in this folder:

| Files | Purpose |
| --- | --- |
| [backup.py](backup.py), [backup_destinations.py](backup_destinations.py) | Read-only backup creator |
| [backup_nbd.py](backup_nbd.py) | Read-only backup access and reconnect handling during restore |
| [restore.py](restore.py), [restore_preflight.py](restore_preflight.py), [restore_prepare.py](restore_prepare.py), [qnx_restore.sh](qnx_restore.sh) | Guided restore and expansion engine |
| [maintenance image build tool/](maintenance%20image%20build%20tool/build_maintenance.py) | Builds the QNX maintenance boot image from the backup |
| [extract_qnx.py](extract_qnx.py) | Standalone firmware QNX extractor |
| [tests/](tests/test_restore.py) | Automated safety tests |

Run the tests with:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -q
```

**Building the boot images**

[appliance.py](development/alpine-prototype/appliance.py) runs the backup and restore scripts. The [ARM64 disk updater](development/mac-arm64/update_image.py) and [x86 build host](development/virtualbox-iso/build_host.py) document how the guests are assembled. These are maintainer tools. They require external build media, including a prepared ARM64 base disk. The repository does not contain a complete VM build environment.

The [QNX6 patch](development/qnx6-active-superblock.patch) uses the selected superblock for inode and long-filename metadata. The PC builder applies it before compiling the driver. The Mac updater requires the patched `px-alpine-arm64-qnx6-active.raw.xz` base and checks the module hash before packaging. See the [build and regression notes](development/QNX6.md).

</details>
