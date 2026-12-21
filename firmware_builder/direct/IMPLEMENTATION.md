# Direct builder implementation

See the [build guide](../README.md) for prerequisites and commands.

## Build and checks

1. Verify the factory SHA-256 and parse/re-serialize its container without changes.
2. Verify generated compiler-source/include hashes and the pinned object manifest;
   restore redacted spans from the verified factory and check complete object hashes.
3. Link the QNX helpers in memory, generate final hooks and ELF tables, and emit
   authored PIC instructions/data. Every write guards the original factory and
   has one final owner. Conflicts, unowned extensions and relocation errors fail.
4. Compile and link the waveform sender, compact PIC startup data and add the display helpers. Reconcile the final writes against the original factory bytes.
5. Serialize the final update and verify record checksums, unchanged FPGA record,
   all changed-byte ownership, added ELF sections/load mappings, 911 indexed FDE
   targets, revision headers/gates, final length and SHA-256 before publication.

The final firmware is published from a fully written temporary file using an
exclusive hard link, so existing destinations are never replaced. Use a local
filesystem supporting hard links. Successful builds leave the final file and
`<output>.report.json` only. If report publication fails after firmware publication,
the validated firmware remains and the command reports failure. The input is never modified.

## Implementation map

| Files | Purpose |
|---|---|
| `build.py`, `px_container.py` | Command, final checks, parser/serializer, publication |
| `core.py` | Immutable factory guards, one-owner write registry |
| `objects.py`, `cache/manifest.json`, `cache/blobs/` | Pinned source/include checks and redacted-object restoration |
| `elf_objects.py`, `helpers.py`, `final_helpers.py`, `remaining_helpers.py` | Bounded x86-64 relocation and final helper sections |
| `qnx.py`, `voice_stealing.json` | Final QNX layout, hooks, metadata and factory-derived unwind index |
| `mips.py`, `pic.py`, `pic_stretch.py`, `pic_recipes.json` | Bounded MIPS encoder and final PIC composition |
| `sources/`, `object_recipes.json` | Authored source inputs and original source mapping |
| `PROVENANCE.json` | Historical extraction provenance |

## Object provenance and maintenance

The cache contains 15 redacted compiler objects. Factory-matching spans are stored as zero placeholders with
source offsets, sizes and SHA-256 values. Restoration is in memory only and must
match each complete original object hash. Unchanged firmware comes from the user.

The published manifest is an explicitly derived object-only manifest. It retains
original object entry IDs, compiler arguments/environment, source/include hashes,
redaction recipes and original/restored blob hashes. Its provenance identifies the
original compiler recording manifest and toolchain.
`objects.py` pins the derived manifest's exact SHA-256. [PROVENANCE.json](PROVENANCE.json) maps extracted
generators to their reviewed source hashes; feature sources remain in the repository.

The current filenames describe each feature. Compiler input names, object identifiers, assembly symbols and ELF section names retain the identifiers used when the objects were built. The `file` fields in [object_recipes.json](object_recipes.json) point to the current inputs. The `original` fields record historical paths.

For maintenance, compile changed helper sources using the reviewed compiler flags,
redact factory-matching spans, audit the resulting blobs, and record new source,
blob and complete restored-object hashes. Review relocation/layout changes and
update the manifest pin and applicable recipes. Verify the result against the
intended firmware identity before changing its final pin. Do not suppress guards
or reuse a cached object after its source/include hashes change.
