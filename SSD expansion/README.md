## Prophet X SSD tool

A bootable Linux-based tool that backs up the entire Prophet X SSD to a local image file, then transfers it to a larger SATA SSD for more sample storage.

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

| Computer | Download | Boot with |
| --- | --- | --- |
| Apple silicon Mac | [ARM64 disk image (116 MiB)](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.0/Prophet-X-SSD-Tool-macOS-ARM64.qcow2) | [UTM](https://mac.getutm.app/) |
| 64-bit Intel or AMD PC | [x86-64 ISO (126 MiB)](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.0/Prophet-X-SSD-Tool-Windows-PC-x86_64.iso) | A USB stick (recommended) or [VirtualBox](https://www.virtualbox.org/) on Windows |

<details>
<summary>SHA-256 checksums</summary>

```text
3af4a9e3c273a4516555d344cadeb1541c1ef0b6be8606da2fbc33967cef4244  Prophet-X-SSD-Tool-macOS-ARM64.qcow2
4f8c2b20f08e8c6b51c91ac872b1c5e6e79e6bee847d10b5132ebce06eaea1c5  Prophet-X-SSD-Tool-Windows-PC-x86_64.iso
```

</details>

---

### 1. Boot the tool

Open the section for your computer.

<details>
<summary><b>Apple silicon Mac</b> · UTM</summary>
<br>

1. In UTM, choose **Virtualize → Linux**. Allocate **2 GB RAM** and enable **UEFI**.
2. Import the downloaded `.qcow2` file as a **VirtIO** hard disk. Leave the file intact.
3. Set **Shared Directory** to your backup folder. Allow write access when creating a backup.
4. Start the VM. Each time you connect an SSD, attach it to the VM through UTM’s USB device menu.

</details>

<details>
<summary><b>Intel or AMD PC</b> · Boot directly from USB</summary>
<br>

This is the most reliable option on a PC. Linux sees the SSD directly, so there's no VirtualBox USB passthrough to set up.

1. **Write the ISO to the USB stick** in raw/DD mode, for example with [Rufus](https://rufus.ie/) (choose **DD Image mode** if asked) or [balenaEtcher](https://etcher.balena.io/). This erases the stick. Copying the `.iso` file onto the stick won't work.
2. **Shut Windows down fully** if your backup is stored on (or will be saved to) a Windows-formatted drive, including the PC's own Windows drive: hold **Shift** while clicking **Shut down**. Windows Fast Startup or hibernation can leave the drive locked, which may prevent the tool from reading or writing it.
3. **Boot from the stick** using the PC's boot menu (often **F12**, **F11**, **F8** or **Esc** at power-on), with Secure Boot disabled. Leave the stick connected until shutdown.

</details>

<details>
<summary><b>Windows PC</b> · VirtualBox</summary>
<br>

Use this only if you can't boot from USB. Getting VirtualBox to pass a USB SSD through can be fiddly.

1. Create a **64-bit Linux** VM with **2 GB RAM**. Skip unattended installation and virtual hard disk creation.
2. Mount the downloaded ISO as the optical disk.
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
3. **Choose where to save.** Select your backup drive or shared folder by number, then type `YES` to start. Existing files are kept.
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
4. Launch VirtualBox using **Run as administrator**. With the VM powered off, go to **Settings → Storage**, add `replacement-ssd.vmdk` under the SATA controller, and keep `Prophet-X-SSD-Tool-Windows-PC-x86_64.iso` attached as optical media.
5. Boot the VM. The replacement may appear as `VBOX HARDDISK` without its physical serial. Double-check its capacity and the Windows disk number before confirming `ERASE` and `FORMAT`.
6. After shutting down the VM, leave the restored SSD offline in Windows and cancel any initialise/format prompts.

</details>

1. **Connect the replacement SSD.** For internal SATA, connect it before booting. For USB, attach it to the running VM or PC. Choose **1. Restore/expand from an existing verified backup**.
2. **Select the backup.** Choose the `.img` file by number. The tool searches the root of each attached drive or shared folder, and one folder deep.
3. **Select the replacement.** Check its model and capacity before selecting it by number.
4. **Confirm.** Type `ERASE` and then `FORMAT` when prompted. The tool checks the partition layout, essential boot files and matching file counts.
5. **Shut down.** Choose **3. Shut down** and wait for the VM or PC to power off before disconnecting the SSD.

#### SSD not listed?

During restore, the tool displays a reason for each disk it excludes. Nothing has been written to any disk at this point. Fix the problem, then choose the same menu option again; the disk list is rebuilt each time.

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
3. Open **Global → Update Library** to check the space available for user samples.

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

</details>
