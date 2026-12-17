# Agent 01: Math Precision

Review integer arithmetic, rounding, precision loss, decimal scales and casts.

## Arithmetic evidence

**Map the math.** Identify the units and scale at each step, including WAD, RAY, BPS, token decimals and oracle decimals. Cite the constants or configuration that supply those values.

**Rounding.** Record the quotient and remainder before comparing the result with a documented rounding rule. For example, dividing 10 base units equally among 3 accounts by integer division gives 3 units per account and 1 unit left over. This illustrates the calculation only. Without a project rule, record the actual result and put the missing rounding policy in the Validation Queue.

**Intermediate values.** Record the order of division, multiplication, shifts and scale conversions. Track the type, units and precision of each stored or returned value. Separate evidence about rate periods, interest accrual and field widths from assumptions about the supported range.

**Arithmetic and conversion.** Distinguish checked arithmetic from an explicit integer conversion. An explicit conversion to a narrower Solidity integer discards high bits. For signed values, also document the source and destination signedness. Cite the relevant compiler version and any bounds or conversion helper in the source.

Label illustrative values separately from project measurements. Queue missing numeric inputs with their expected units and source.

## Output fields

Optional candidate notes

```text
proof: cited values, units, intermediate calculations, rounding rule if provided and observed result
```
