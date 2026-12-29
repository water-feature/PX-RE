# Prophet X SSD expansion — maintenance image compatibility

**Release notes · v1.1 · 29 December 2026**

## Decision for review

Should the restore tool accept a maintenance disk built from the owner's backup when its contents differ from the developer's reference disk?

The local implementation now allows this within the existing QNX layout. This supersedes the earlier proposal to accept only builds that reproduce the reference disk. The change is unpublished. The earlier audit did **not** approve this wider scope.

## What the tool checks

The tool extracts a boot file, then deliberately changes its startup instructions to build a temporary maintenance disk. The two files should have different hashes. Each copy is checked against its own source.

| Step | Expected SHA-256 | Implementation |
| --- | --- | --- |
| Extract | Boot file on the read-only backup, hashed before copying | [restore_prepare.py](restore_prepare.py) |
| Build | Compare extracted bytes with that source digest before decoding. Hash the completed maintenance disk in memory before writing it. | [build_maintenance.py](maintenance%20image%20build%20tool/build_maintenance.py) |
| Launch | Rehash the saved disk against the digest returned in memory by this build. Recheck file identity when opening it for QEMU. | [restore.py](restore.py), [restore_preflight.py](restore_preflight.py) |
| External maintenance disk | The existing fixed reference digest still applies to explicitly supplied `--maintenance` files. | [restore_preflight.py](restore_preflight.py) |

The build report still records whether the generated payload and disk match the reference. That result is informational for internal builds. The separate 512-byte loader still has a fixed digest. The restore script copies the original boot area from the backup to the replacement SSD.

## What can still fail

- Compressed file length may vary within the 32 MiB cap. The startup section must still be 160,008 bytes and the decoded filesystem 23,246,540 bytes. A different decoded length is still rejected.
- The supported header starts at 0xf30. The reference image address is 0x01400f30, including the prefix. The filesystem starts with seven ASCII bytes spelling `imagefs`, followed by 0x04.
- The builder checks the compression profile, block stream, terminator, alignment, checksums, directory bounds and startup script. The packaged loader still uses 715 total and 6 low-memory chunks.

## Re-audit changes

The builder rejects unaligned loader link records and regular files overlapping the startup script. Before erasure, Linux reads the SHA-256 digests of ProphetX, ProphetXBackup and startup.sh from the backup. After guest exit it flushes the replacement and checks those files against the saved digests using bounded read-only QNX6 mounts. Physical restores cannot report success if these checks fail. Unprivileged disposable image tests skip this step. The comparison and mocked cleanup tests passed. Loop mappings and QNX6 mounts passed with synthetic files on both appliances. Actual factory file types remain unverified. Sample audio contents are outside this check.

## Backup and restore verification

Compare `ProphetX`, `ProphetXBackup` and `startup.sh` at both stages. Each file must match its counterpart on the user's own source, whether stock or patched.

| When | Compare SHA-256 for each file | Status |
| --- | --- | --- |
| After writing the backup, before reporting success | Original SSD → saved image | Implemented locally |
| After restoring, before reporting success | Saved image → replacement SSD | Implemented locally for physical restores |

In [backup.py](backup.py), keep the original SSD connected and read-only through verification. After flushing and closing the completed `.partial` image and checking its size and partition layout, reopen it read-only. Reuse the restore helper to read each sample partition within its own bounds. Keep monitoring drive identity and disconnects throughout.

- **All three match.** Release the read-only mounts and loop devices, record the three digests in the backup details, then publish the backup and display **Backup complete**.
- **Mismatch or incomplete check.** Identify the affected file or failed operation, clean up mounts and loop devices, and retain the existing `.partial` file. Do not publish it as a completed backup. Distinguish a read or mount failure from a confirmed mismatch.

Keep the whole-image SHA-256 generated during copying. The extra readback covers only these three files. It does not independently verify sample audio or the entire disk, or check for changes to the backup between sessions.

**Timing and acceptance tests.** Expect a small overhead because the tool reads only three files from each side plus filesystem metadata. The earlier estimate of a few seconds is unmeasured. Time this step separately on both appliances with local and shared-folder destinations, including a slow USB adapter. Test stock and patched files, a same-size change to each file, missing files, mount failures and disconnection. Confirm cleanup and that failure never produces a success message.

## What the checks do not establish

Matching hashes show that the checked bytes survived copying. They cannot detect corruption already present in the owner's source, prove a changed guest works, or establish that it is safe to run.

**Main audit question:** [restore.py](restore.py) still gives QEMU a writable target at launch. [qnx_restore.sh](qnx_restore.sh) waits for ERASE and FORMAT. The host asks the operator for ERASE once and sends FORMAT automatically after checking the partition table and target. The writable disk is already attached during these checks. Unlike the previous release, a non-reference guest can now receive that access. Review whether this is acceptable before shipping.

## Evidence and outstanding tests

| Check | Result |
| --- | --- |
| Local automated suite | 116 tests passed, including extraction mismatch, changed output and the separate external-image policy. See [preparation tests](tests/test_prepare.py) and [restore tests](tests/test_restore.py). |
| Original private fixture | Rebuilt the reference disk with the original digest. |
| Synthetic non-reference build | Changing one byte in the boot prefix produced a different disk whose on-disk digest matched the builder's digest. It was never booted. This did not exercise a different decoded filesystem. |
| Earlier +44-byte padding experiment | Superseded. Extra zero padding violates the current stream termination check. |
| Owner's 9,278,844-byte file | Unavailable. The 44-byte difference from 9,278,800 bytes does not identify what changed. Compatibility remains unknown. |
| Appliance integration | Ran the updated helper inside the ARM64 and x86-64 release guests under QEMU. Three synthetic files on a 2 GiB QNX6 fixture matched across a virtual disk held with exclusive read-only and read/write descriptors and a read-only 9p share. Invalid partition mounts returned a mount error with no verification mounts left. |
| Remaining coverage | No end-to-end backup to a writable share, VBox shared folders, virtiofs, physical USB SSD or production timing measurements. |
| Packaged appliances and hardware | Both v1.1 images were built locally and hardware-tested on Mac and Windows. A genuine non-reference boot variant remains untested. |

## Requested audit findings

1. Verify that extraction and launch compare independent reads, and that no external file can supply its own expected digest through the CLI.
2. Review the remaining layout assumptions and startup-script transformation. Identify any malformed inputs that must be rejected before launch.
3. Decide whether non-reference builds should remain restricted to disposable targets until a genuine variant has passed boot and restore testing. The current code does not impose this restriction.
4. Identify the minimum evidence needed before release. Include a genuine variant, both appliance architectures, an unchanged backup and a spare target. Keep private boot files out of published fixtures.
