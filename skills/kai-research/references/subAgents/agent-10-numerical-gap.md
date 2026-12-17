# Agent 10: Numerical Gap

Compare numerical evidence across precision, invariants and input boundaries. Use only the dimensions supported by the available records.

## Numerical relationships

- **Precision × invariant.** Compare exact and rounded values using the property’s documented units and tolerance.
- **Boundary × precision.** Record the applicable input domain and precision at its endpoints.
- **Boundary × invariant.** Cite the conditions under which a property applies at a boundary.
- **Three-way.** Record how the measured precision at the relevant boundary affects the property when all three dimensions apply.

## What this looks like in code

Compare the units and precision of inputs, intermediate terms, stored quantities and displayed totals. Record the rounding stage in aggregate calculations and the time at which values and limits apply.

## Discipline

For a single dimension, record the observation and missing cross-check in the Validation Queue. Do not count it as combined evidence. Queue cross-component questions with the records needed to resolve them.

## Output fields

Optional candidate notes

```text
seam: supported combination of precision, invariant and boundary
proof: values with units at each step, cited range, property and tolerance
```
