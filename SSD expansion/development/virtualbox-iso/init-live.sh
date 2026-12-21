#!/bin/busybox sh
# Read-only live ISO root with a temporary RAM overlay. Never installs to a disk.
export PATH=/sbin:/bin:/usr/sbin:/usr/bin
/bin/busybox --install -s
mkdir -p /dev /proc /sys /run /sysroot
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs -o mode=0755 tmpfs /run
mkdir -p /run/px/iso /run/px/lower /run/px/cow/upper /run/px/cow/work
fail() {
    echo
    echo "Prophet X restore could not start: $*"
    echo 'The SSDs have not been written. Check the boot USB stick or the ISO attached to the virtual CD drive.'
    echo 'A diagnostics shell follows.'
    exec /bin/sh
}
for module in loop squashfs overlay iso9660 sr_mod sd_mod ata_piix ahci virtio_pci virtio_blk virtio_scsi usb_storage uas xhci_pci ehci_pci uhci_hcd; do
    modprobe "$module" 2>/dev/null || true
done
mdev -s
found=no
count=0
while [ "$count" -lt 20 ]; do
    for disk in /dev/sr* /dev/sd* /dev/nvme*n* /dev/mmcblk* /dev/vd*; do
        [ -b "$disk" ] || continue
        if mount -t iso9660 -o ro "$disk" /run/px/iso 2>/dev/null; then
            if [ -f /run/px/iso/px/rootfs.squashfs ]; then
                found=yes
                break
            fi
            umount /run/px/iso
        fi
    done
    [ "$found" = yes ] && break
    count=$((count+1))
    sleep 0.5
    mdev -s
done
[ "$found" = yes ] || fail 'the live ISO payload was not found'
mount -t squashfs -o loop,ro /run/px/iso/px/rootfs.squashfs /run/px/lower || fail 'the live filesystem could not be read'
mount -t overlay overlay -o lowerdir=/run/px/lower,upperdir=/run/px/cow/upper,workdir=/run/px/cow/work /sysroot || fail 'the temporary workspace could not be opened'
mkdir -p /sysroot/run /sysroot/dev /sysroot/proc /sysroot/sys
mount --move /run /sysroot/run || fail 'workspace handoff failed'
mount --move /dev /sysroot/dev
mount --move /proc /sysroot/proc
mount --move /sys /sysroot/sys
exec switch_root /sysroot /sbin/init
