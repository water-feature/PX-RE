#!/bin/sh
# Run only in the tested maintenance guest, after mapping checks by restore.py.
set -eu
trap 'rc=$?; if [ "$rc" -ne 0 ]; then echo PX_RESTORE_FAILED:$rc; fi' 0
[ "$#" -eq 4 ] || exit 2
src=$1; dst=$2; psec=$3; endsec=$4
[ "$src" = /dev/hd1 ] && [ "$dst" = /dev/hd2 ] || exit 2
[ "$psec" = 526336 ] && [ "$endsec" -gt "$psec" ] || exit 2
# Never reuse a partial tree. Every restore starts by recreating the filesystem.
echo PX_CONFIRM_ERASE
read answer
[ "$answer" = ERASE ] || exit 3
dd if="$src" of="$dst" bs=1048576 count=257
fdisk "$dst" delete -s 2
fdisk "$dst" add -s 2 -t 179 -l -c "$psec,$endsec"
mount -e "$dst"
fdisk "$dst" show -l
echo PX_CONFIRM_FORMAT
read answer
[ "$answer" = FORMAT ] || exit 3
# The formatter also asks for y/n. Supply only this one explicit answer.
echo y | mkqnx6fs -b 4096 -g 16 /dev/hd2t179
mount -t qnx6 /dev/hd2t179 /dst
echo PX_COPY_STARTED
cp -RpPq /src/. /dst/
echo PX_COPY_OK
sync
umount /dst
mount -t qnx6 -o ro /dev/hd2t179 /dst
mount -t qnx6 -o ro /dev/hd2t177 /bootcheck
[ -f /dst/ProphetX ] && [ -f /dst/ProphetXBackup ] && [ -f /dst/startup.sh ]
[ -f /bootcheck/.boot/x86_64-generic.bin ]
# Save traversal output so a failed find cannot be hidden by a counting pipeline.
find /src -type f > /dev/shmem/px-source-files
find /dst -type f > /dev/shmem/px-target-files
source_count=$(grep -c . /dev/shmem/px-source-files)
target_count=$(grep -c . /dev/shmem/px-target-files)
echo PX_FILE_COUNTS:$source_count:$target_count
[ "$source_count" -gt 0 ] && [ "$source_count" = "$target_count" ]
ls -ld /src /dst
ls -l /bootcheck/.boot/x86_64-generic.bin
df -h /dst
cd /
umount /bootcheck
umount /dst
umount /src
sync
rm -f /dev/shmem/px-source-files /dev/shmem/px-target-files
echo PX_RESTORE_OK
