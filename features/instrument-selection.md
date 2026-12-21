# Instrument selection after a Type change

The blank entry at the start of a category is a valid stored value. Globally changing the clamp would change preset recall. The helper recognises a manual Type change and checks each affected bank before promoting a blank remembered selection.

## Current implementation

- [pic.py](../firmware_builder/direct/pic.py)
- [pic_recipes.json](../firmware_builder/direct/pic_recipes.json)

## Engineering notes

The following notes cover 2.2.2.2.0. Addresses, sizes and test counts refer to those builds.

## Final implementation logic

**Patch location:** PIC controller (MIPS) for manual Type changes; QNX edits are version metadata only. The proposed category-skipping behaviour was never shipped.

The four stock instrument restoration paths read the remembered selection using `9D01E334`, clamp it through stock `9D04D4FC`, store it, and continue through stock load/notification code. The patch redirects only the four clamp-call instructions to a small **guarded helper**.

1. The Type encoder's shared routing derives the actual target category from the existing category and normalised direction. Category range is `0..16`.
2. At a Type boundary, routing returns via existing refresh logic **without invoking the setter** or changing any instrument selection.
3. For a valid manual transition, routing snapshots the old categories for the affected banks and calls existing absolute setter `9D04DACC` with the already bounded common target.
4. The helper recognizes this exact manual invocation by comparing the **full saved return address `9D02DF10`**. Other callers take the original clamp path, preserving preset recall.
5. For each bank, it promotes remembered selection `0` to `1` **only if the bank's old category differs from the target**; it then tail-calls the existing stock clamp. Existing count validation brings `1` back to `0` when a Type is empty. Nonzero selections retain stock clamping behaviour.

Conceptual rule (illustrative, **not original assembly/source**):

```text
if manual_type_change and bank_type_actually_changed and remembered == 0:
    clamp_input = 1
else:
    clamp_input = remembered
result = stock_clamp(clamp_input, placeholder_inclusive_count)
```

In Both Layers, the stock common target is determined from primary bank A. Counts, old-category comparisons and remembered selections remain independent per bank. A secondary bank already at the common target is not promoted, even if its remembered index is zero. Group IDs `0..64` use stock validation and group mapping; no new category-population search exists.

## Exact changed PIC addresses and allocation

All address ranges below are PIC virtual addresses; range end is exclusive.

| Owned location | Allocation | Final purpose |
|---|---:|---|
| `9D02A74C–9D02A794` | 72 bytes | Shared Type dispatch, direction/target handling and primary snapshot |
| `9D02D428–9D02D464` | 60 bytes | Instrument-2 entry, helper tail, secondary snapshot, refresh selector |
| `9D02DD08–9D02DD2C` | 36 bytes | Guarded clamp helper head |
| `9D02DEF8–9D02DF1C` | 36 bytes | Boundary bypass and absolute setter invocation |
| **Four fragment allocations** | **204 bytes** | **200 active bytes + 4 padding bytes** |

Four existing clamp `jal` words (4 bytes each) are replaced in place to call helper `9D02DD08`: `9D04DEBC` (Instrument 1/A), `9D04E010` (1/B), `9D04E54C` (2/A), `9D04E624` (2/B). The corresponding stock selection stores are at `9D04DEC8`, `9D04E01C`, `9D04E558`, `9D04E630`.

No additional PIC storage, persistent RAM or stack frame. The 72 bytes of shared refresh/UI logic outside the allocated Type ranges were explicitly preserved; no unrelated fix was compacted and no unknown `FF`/free region was appropriated. This **supersedes** the interim 16-byte shortfall in `followup_findings.md`; the final 200-byte compact design resolved it. Earlier proposed return identities `9D02DF0C` and `9D02DF14` were superseded by **`9D02DF10`**.

## Cache-consistency investigation and why no cache patch shipped

Early static research found the expanded PIC instrument cache at `80037E90 + 8*(17*group+category)` with records containing placeholder-inclusive count and cumulative name-record offset; empty entries have count `1` and offset `FFFFFFFF`. The getter `9D0792E0` is an unchecked table read. If counts/offsets were stale after removal, a promoted selection could cause the PIC metadata loader to read a record for another category; the QNX normal selection lookup avoids a null folder dereference in its checked branch but does not restore selection zero, and overall audio/display consequences were not proved safe.

The important corrective evidence was the **real User-bank deletion workflow**:

- PIC's User-bank deletion handler invokes QNX command **4036** (`LibraryCopy_DeleteGroup`) and waits for completion.
- PIC then refreshes bank availability and invokes count-page refresh `9D042A8C` at `9D01B904`, name-page refresh `9D042B80` at `9D01B90C`, and expanded-RAM cache builder **`9D040ED8` at `9D01B914`**.
- The count refresh presents the observed text **`Refreshing category files...`**; deleted bank availability is refreshed so encoder navigation skips the bank.
- An instruction harness ran this sequence with controlled I/O and checked all **1,105** expanded-cache rows. The user independently observed the front-panel refresh/skip behaviour on .1.15.

The other suspect path at **`9D022760`** was identified as Debug Menu **`Reload Sample Names`** (item 3). It rebuilds persistent names/counts without an explicit expanded-RAM rebuild, but the operation was not shown to change library population; a reachable stale-count failure from a normal front-panel workflow was **not demonstrated**. The QNX individual-instrument delete backend `4034` was traced but **not established as front-panel-accessible**, and the user confirmed only whole-bank deletion is provided on the front panel.

**Final decision:** omit the proposed two-word cache patch to `9D022794/9D0227A0` from the Type change. It was an uninstalled investigation option, not part of the shipped firmware. This conclusion is scoped to the established normal-user workflows; it does not prove arbitrary external filesystem edits, developer/debug operations or all concurrent mutations safe.

## Hardware test and acceptance

The focused hardware plan covers: real versus empty Types, remembered nonzero selections, manual placeholder choice, Instrument 1/2 and layer A/B, Factory/User/Purchased groups, Both Layers with mixed empty/populated banks and unchanged secondary Type, boundaries, Group navigation, and preset recall of intentionally stored placeholder zeros. Complete User-bank deletion was an optional regression check.

**Actual outcome:** `2.2.2.2.0` was tested working on hardware. No instrument-by-instrument test log, recorded audio, hardware trace, or repeat of the optional deletion test on `2.2.2.2.0` was provided. Preserve this distinction when publishing.

[Back to the changelog](../README.md)
