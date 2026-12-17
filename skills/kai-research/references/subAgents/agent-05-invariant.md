# Agent 05: Invariant

Compare documented properties with the recorded state before and after an operation.

## Step 1 — Map every invariant

- **Conservation laws.** An equation such as `sum of balances = totalSupply` is an inference until a project source supports it. Identify units, accounting boundaries and allowed exceptions.
- **State couplings.** Identify which quantities are expected to change together and when the relationship applies.
- **Capacity constraints.** Cite the applicable limit and the values included in it.
- **Interface guarantees.** Record the project basis for comparing a view result with a state change.

## Step 2 — Compare observations

For each relevant update, compare the same quantities before and after under matching conditions. Consider any differences in rounding, cached values, configuration periods, ordering, view calculations and documented emergency transitions. Record the observation time and any permitted recovery or exception.

## Step 3 — Record a discrepancy for review

Cite both the property and measured values. Put unverified premises, missing values and possible explanations in the Validation Queue.

## Output fields

Optional candidate notes

```text
invariant: property, applicability, exceptions and source or inference label
violation_path: cited steps associated with the possible discrepancy
proof: before and after values with units and observation times
```
