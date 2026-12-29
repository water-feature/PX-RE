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
for module in loop squashfs overlay iso9660 fat vfat nls_cp437 nls_iso8859_1 nvme xhci_hcd ehci_hcd sr_mod sd_mod ata_piix ahci virtio_pci virtio_blk virtio_scsi usb_storage uas xhci_pci ehci_pci uhci_hcd; do
    modprobe "$module" 2>/dev/null || true
done
mdev -s
found=no
count=0
while [ "$count" -lt 20 ]; do
    for disk in /dev/sr* /dev/sd* /dev/nvme*n* /dev/mmcblk* /dev/vd*; do
        [ -b "$disk" ] || continue
        for fs in iso9660 vfat; do
            mount -t "$fs" -o ro,nosuid,nodev,noexec "$disk" /run/px/iso 2>/dev/null || continue
            if [ -f /run/px/iso/px/rootfs.squashfs ]; then
                found=yes
                break 2
            fi
            umount /run/px/iso || fail "unable to release $disk"
        done
    done
    [ "$found" = yes ] && break
    count=$((count+1))
    sleep 0.5
    mdev -s
done
[ "$found" = yes ] || fail 'the live ISO payload was not found'
# These constants are filled in after the release SquashFS is built.
expected='@PX_SHA256@'
size=@PX_BYTES@
source=/run/px/iso/px/rootfs.squashfs
copy=/run/px/rootfs.squashfs
payload=$source
mode=media
[ "$(stat -c %s "$source")" = "$size" ] || fail 'live filesystem size mismatch'
# Reserve 1.25 GiB for Linux, the overlay, maintenance VM and verification.
available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
node=/sys/class/block/${disk##*/}
[ ! -f "$node/partition" ] || node=$node/..
if [ "${available:-0}" -ge "$((1310720 + (size + 1023) / 1024))" ] &&
   cat "$node/diskseq" > /run/px/boot-diskseq && [ -s /run/px/boot-diskseq ]; then
    echo 'Copying the live filesystem to RAM. Keep the boot drive connected...'
    if cp "$source" "$copy"; then
        payload=$copy
    else
        rm -f "$copy"
    fi
fi
echo 'Checking the live filesystem...'
digest=$(sha256sum "$payload") || fail 'cannot read the live filesystem'
[ "${digest%% *}" = "$expected" ] || fail 'live filesystem checksum mismatch'
mount -t squashfs -o loop,ro "$payload" /run/px/lower || fail 'the live filesystem could not be read'
if [ "$payload" = "$copy" ] && umount /run/px/iso; then
    mode=ram
fi
echo "$mode" > /run/px/boot-mode || fail 'cannot record boot media status'
mount -t overlay overlay -o lowerdir=/run/px/lower,upperdir=/run/px/cow/upper,workdir=/run/px/cow/work /sysroot || fail 'the temporary workspace could not be opened'
mkdir -p /sysroot/run /sysroot/dev /sysroot/proc /sysroot/sys
mount --move /run /sysroot/run || fail 'workspace handoff failed'
mount --move /dev /sysroot/dev
mount --move /proc /sysroot/proc
mount --move /sys /sysroot/sys
exec switch_root /sysroot /sbin/init
