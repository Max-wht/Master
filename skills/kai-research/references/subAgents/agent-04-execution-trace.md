# Agent 04: Execution Trace

Describe the execution steps from the supplied source and records. Identify the observation point of each value.

## Within a transaction

- Record the input, encoding, branch taken and constraints at the entry point.
- Distinguish a value read before an external call from the value observed after its return. Cite any assumptions about the return data.
- Distinguish a normal early return, a reverted call and a reverted transaction. A revert record alone cannot establish a persistent state change. Cite the completed operation and its durable effects separately.

## Across transactions

- Mark the start, intermediate and terminal observations in order. Include the applicable configuration and its effective time.
- Cite the project agreement for message delivery, pending operations, dependency versions and recovery where relevant. List missing cross-component commitments in the Validation Queue with the records needed to check them.

## Output fields

Optional candidate notes

```text
input: cited parameter values and their source
assumption: project premise and its supporting reference, or not provided
proof: ordered steps, observation points and separately evidenced persistent state
```
