# Expand or Back Up the Prophet X SSD

This tool lets you create a full backup of your Sequential Prophet X SSD and restore it onto an equal-sized or larger replacement SSD (up to 2 TB). No firmware update is required.

Your original SSD is only read during backup and stays disconnected during restore, so you can always refit it if anything goes wrong.

![Prophet X SSD tool running in UTM](screenshot.png)

## What you need

- **Your original Prophet X SSD** (removed from the synth - see [this teardown video](https://www.youtube.com/watch?v=tF9Ji9iL00g)).
- **A replacement SATA SSD** (equal to or larger than the original 240 GB drive, up to 2 TB, with 512-byte logical sectors). Its contents will be erased.
- **A USB-to-SATA adapter** (or a direct SATA port on a Windows PC).
- **Storage for the backup** with at least ~245 GB of free space, on a separate drive from both SSDs.
- **A Mac (Apple Silicon) or Windows / Intel / AMD 64-bit PC**.
- **Virtual Machine** software: either UTM (mac) or virtualBox (win), both free

> **Important:** Whenever macOS or Windows pops up a message asking to **initialise** or **format** your Prophet X SSD, always click **Ignore** or **Cancel**.

## Download the tool

Download the image for your computer from [Prophet X SSD Expansion Tools v1.0](https://github.com/water-feature/PX-RE/releases/tag/ssd-tools-v1.0):

| Platform | Download | Size | SHA-256 |
|---|---|---:|---|
| Apple Silicon Mac (UTM / ARM64 VM) | [`Prophet-X-SSD-Tool-macOS-ARM64.qcow2`](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.0/Prophet-X-SSD-Tool-macOS-ARM64.qcow2) | 116 MB | `3af4a9e3c273a4516555d344cadeb1541c1ef0b6be8606da2fbc33967cef4244` |
| Windows / Intel / AMD 64-bit PC (VirtualBox or USB boot) | [`Prophet-X-SSD-Tool-Windows-PC-x86_64.iso`](https://github.com/water-feature/PX-RE/releases/download/ssd-tools-v1.0/Prophet-X-SSD-Tool-Windows-PC-x86_64.iso) | 126 MB | `4f8c2b20f08e8c6b51c91ac872b1c5e6e79e6bee847d10b5132ebce06eaea1c5` |

## 1. Boot the tool

### Apple Silicon Mac (UTM)
1. Install [UTM](https://mac.getutm.app/) (or any ARM64 Linux VM app).
2. Create a new **Virtualize → Linux** VM with **2 GB RAM** and **UEFI** enabled.
3. Import `Prophet-X-SSD-Tool-macOS-ARM64.qcow2` directly as a **VirtIO** hard disk - do not extract or rename it.
4. Set a **Shared Directory** pointing to the folder/drive where you want to save (or read) your backup.
5. Start the VM. When connecting a Prophet X SSD via USB, attach it to the VM using UTM's USB device menu.

### Windows PC (VirtualBox)
1. Install [VirtualBox](https://www.virtualbox.org/).
2. Create a new **64-bit Linux** VM with **2 GB RAM**. Skip unattended installation and skip creating a virtual hard disk.
3. Select `Prophet-X-SSD-Tool-Windows-PC-x86_64.iso` as the VM's optical/ISO image.
4. Under **Settings → Shared Folders**, share the folder or drive root where your backup will be stored (enable **Read-only** if you are only restoring).
5. Attach the Prophet X SSD via VirtualBox's **Devices → USB** menu (or use a raw-disk VMDK pointer if connecting over internal SATA — see below).
6. Start the VM.

<details>
<summary>Using an internal SATA port on Windows (VirtualBox 7.x raw-disk VMDK)</summary>

If your replacement SSD is connected directly to a motherboard SATA port instead of a USB adapter, create a raw-disk pointer so VirtualBox can write to it directly:

1. Close VirtualBox and open **PowerShell as Administrator**. List your disks and note the replacement SSD's `Number` (do not pick your Windows system disk or backup drive; cancel any Windows initialise/format prompt):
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
5. Boot the VM. The replacement may appear as `VBOX HARDDISK` without its physical serial — double-check its capacity and the Windows disk number before confirming `ERASE` and `FORMAT`.
6. After shutting down the VM, leave the restored SSD offline in Windows and cancel any initialise/format prompts.

</details>

### Direct USB boot (Intel/AMD PC, no VM)
Write `Prophet-X-SSD-Tool-Windows-PC-x86_64.iso` to a spare USB stick in **raw/DD mode** (this erases the USB stick) and boot your PC from it with Secure Boot disabled. Keep the USB stick plugged in until you shut down. Fully shut down Windows first (do not leave it hibernated) if saving to an NTFS drive.

## 2. Back up the original SSD

1. Connect your **original Prophet X SSD** to the VM (or PC) and choose **2 Create backup** from the menu.
2. The tool finds the Prophet X SSD automatically and opens it read-only.
3. Choose the destination drive or shared folder by number. Existing files on the destination are kept; nothing is formatted.
4. Wait for the copy and SHA-256 checksum to finish. The tool saves a `.img` backup file, a `.sha256` checksum file, and a summary `.json` file in the destination root.
5. When prompted, **disconnect the original Prophet X SSD** and put it somewhere safe.

## 3. Restore and expand to the replacement SSD

1. Make sure the **original Prophet X SSD is disconnected**.
2. Connect your **replacement SSD** to the VM (or PC) and choose **1 Restore/expand from an existing verified backup**.
3. Select your backup `.img` file by number (the tool searches the root of attached/shared drives and one folder deep).
4. Select your replacement SSD by number. Check the model and capacity carefully.
5. Confirm the `ERASE` and `FORMAT` prompts.
6. Wait for the partition table, boot files, and sample library to be written and verified.
7. Choose **3 Shut down** from the menu and wait for the VM/PC to power off completely before unplugging the SSD.

## 4. Fit and test in the Prophet X

1. With the Prophet X powered off, install the replacement SSD.
2. Power on the synth and check that it boots normally, plays factory and user instruments, and imports samples.
3. Check **Global → Update Library** to see your new sample storage budget.
4. If anything doesn't work as expected, power off and refit your unchanged original SSD, and get in touch to report the bug.

## Source code

The scripts included in the bootable images are in this folder:

- [backup.py](backup.py), [backup_destinations.py](backup_destinations.py) — read-only backup creator
- [restore.py](restore.py), [restore_preflight.py](restore_preflight.py), [restore_prepare.py](restore_prepare.py), [qnx_restore.sh](qnx_restore.sh) — guided restore and expansion engine
- [maintenance image build tool/](maintenance%20image%20build%20tool/build_maintenance.py) — builds the QNX maintenance boot image from the backup
- [extract_qnx.py](extract_qnx.py) — standalone firmware QNX extractor
- [tests/](tests/test_restore.py) — automated safety tests (`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -q`)

## VM source and test coverage

[appliance.py](development/alpine-prototype/appliance.py) runs the backup and restore scripts. The [ARM64 disk updater](development/mac-arm64/update_image.py) and [x86 build host](development/virtualbox-iso/build_host.py) document how the guests are assembled. These are maintainer tools. They require external build media, including a prepared ARM64 base disk. The repository does not contain a complete VM build environment.
