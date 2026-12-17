# Agent 12: Flow Gap

Compare the execution trace, component interactions and documented protocol guarantees. Record only the dimensions that apply.

## Flow relationships

- **Execution × periphery.** Compare the recorded steps with the documented interface response.
- **Periphery × first principles.** Compare a component's commitment with the project guarantee that depends on it.
- **Execution × first principles.** Compare a completed local operation with a documented end-state requirement. For a purely local transition, record the peripheral interaction as N/A.
- **Three-way.** Relate the trace, component response and project commitment when all three are evidenced.

## What this looks like in code

Distinguish observations before and after a call, intermediate states, completed operations and documented recovery. For multi-step flows, cite the configuration applicable at each stage and the project source for each guarantee.

## Discipline

Two supported dimensions suffice for a comparison. Mark genuinely inapplicable dimensions N/A. Put missing inputs and single-dimension observations in the Validation Queue, naming the records needed for review.

## Output fields

Optional candidate notes

```text
seam: applicable combination of execution, periphery and project intent
trace: ordered steps, relevant component interaction or N/A, and recorded outcome
violated_principle: project guarantee under review with its source, or N/A
proof: evidence for the applicable dimensions and any recovery observations
```
