# Agent 08: Asymmetry

Compare paired functions, branches and readers or writers of the same state.

## Step 1 — Enumerate every paired surface

Consider the following pairs in each assigned contract.

- **Operation pairs:** deposit ↔ withdraw, mint ↔ burn, lock ↔ unlock, set ↔ get, encode ↔ decode, approve ↔ pull, request ↔ fulfill, open ↔ close, stake ↔ unstake.
- **Walk pairs:** modify ↔ settle, view ↔ modify, simulate ↔ execute, pre ↔ post, init ↔ teardown.
- **Branch pairs (within a function):** native vs ERC20, normal vs admin/force, happy path vs revert path, first-time vs subsequent, empty vs non-empty input.
- **Variant pairs:** user `X()` ↔ admin `forceX()`, normal `X()` ↔ batch `XBatch()`, sync ↔ async.

For each pair, note `file:line` of both sides. If one citation is missing, put that gap in the Validation Queue.

## Step 2 — Storage-write symmetry diff

Compare the two sides under matching conditions.

1. List each storage write and its operator, including assignment, push and delete.
2. List every storage variable each side reads.
3. Record the observed differences and any project rule that explains them. The two sides may be intentionally asymmetric.

## Step 3 — Branch-symmetry diff

Compare validation, storage changes, fees, calls and return behavior under equivalent conditions. Cite any difference in input type or intended behavior that affects the comparison.

## Step 4 — Storage-variable lifecycle audit

Record relevant readers and writers and their observation times. Distinguish missing evidence about a read or write from evidence of a different lifecycle.

## Step 5 — Admin-function variants

Compare the documented roles, operations and permitted differences. Where the authorization basis is missing, queue the specific policy question.

## Step 6 — Intended symmetry

Cite the source for any expected symmetry or deliberate difference, including exceptions and the phase where each check applies. Leave intent unresolved where no source establishes it.

## Output fields

Optional candidate notes

```text
pair_or_branch: pair under review and source location on each side
asymmetry: observed difference and any project basis for it
proof: side-by-side citations with comparable state values
```
