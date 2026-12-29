# QNX6 driver verification for v1.1

The Linux 6.18.71 driver checks both superblocks and keeps the one with the higher serial number. When the second one wins, the unpatched driver still uses the first buffer for metadata checks and inode lookup. That buffer has already been released. On the regression fixture this exposed an older directory containing only `.boot`.

[The patch](qnx6-active-superblock.patch) uses the retained superblock before checking the metadata levels and building the inode and long-filename indexes. It leaves the selection rule, checksums and read-only mounts intact. No backup or target metadata is rewritten to work around the issue.

## Building the module

Use a disposable Alpine 3.24 build environment for each architecture, with the signed kernel development package matching the runtime kernel. v1.1 uses `linux-lts-dev=6.18.71-r0` for x86_64 and `linux-virt-dev=6.18.71-r0` for aarch64. The module source is [Linux v6.18.71 fs/qnx6](https://github.com/gregkh/linux/tree/v6.18.71/fs/qnx6). From a fresh copy of that directory with the patch in its parent, run the following with `KERNEL` set to the exact release below.

```sh
patch -p3 < ../qnx6-active-superblock.patch
sed -i 's/^obj-$(CONFIG_QNX6FS_FS)/obj-m/' Makefile
make -C "/lib/modules/$KERNEL/build" M="$PWD" -j2 modules
modinfo qnx6.ko
```

- **PC, 6.18.71-0-lts.** The ISO builder applies the patch in the guest. v1.1 retains the patched driver in SquashFS. After building SquashFS, the builder embeds its size and SHA-256 in the initramfs. Rebuild both together if the payload changes.
- **Mac, 6.18.71-0-virt.** v1.1 keeps the patched RC9 kernel and driver. The old 6.18.62 base needs an upgrade. In an offline copy of the ARM64 root, install the matching `linux-virt` package, put the new driver at `/lib/modules/6.18.71-0-virt/kernel/fs/qnx6/qnx6.ko`, then run `depmod 6.18.71-0-virt` and `mkinitfs 6.18.71-0-virt` inside that root. Preserve the PXROOT label, GPT layout and EFI loader. Check the unmounted ext4 partition with `e2fsck -fn`. The prepared base is `development/alpine-prototype/px-alpine-arm64-qnx6-active.raw.xz` with a companion `.sha256` file. These external build inputs stay outside Git. The updater checks the tested module digest. Revalidate any new kernel or module before changing the pin.

## Regression checks

Use the original 2 GiB private `fixture-source.raw` on a read-only share in each booted guest. Run [check_qnx6.py](check_qnx6.py) as root inside the disposable VM with the fixture path as its only argument. It checks the fixture digest, both superblock orderings, the rebuilt maintenance image and three known application hashes. It needs no target disk.

For the end-to-end check, attach only a disposable 4 GiB virtual USB target to the VM. Restore the unchanged fixture. Require five regular files on both sides and matching hashes for `ProphetX`, `ProphetXBackup` and `startup.sh`. A passing guest file count alone does not cover the Linux driver. Keep the fixture, session files, and virtual target out of the release folder.
