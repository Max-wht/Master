# Agent 02: Access Control

Compare permissions with the assigned role and operation.

## Authorization evidence

**Map the permission model.** Record who grants each role, the initialization responsibilities, and the conditions on its use. Use `runtime-semantics.md` for runtime-native identity and authorization terms.

**Compare guards.** For comparable operations, cite each role, applicable modifier, inline check and relevant caller constraint. Account for inherited checks, overrides and any documented delegation. State which differences the authorization policy allows.

**Single-role operations.** If no parallel function exists, mark the comparison N/A. Cite only the actual function and its applicable policy. Put missing policy or configuration details in the Validation Queue.

## Output fields

Optional candidate notes

```text
guard_gap: role, expected constraint, observed constraint and comparable location or N/A
proof: source and policy citations for the authorization comparison
```
