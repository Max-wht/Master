# Agent 07: First Principles

Review implicit premises and documented design intent.

## Understanding assumptions

Use the reading methods in `senior-auditor-sop.md`. For each applicable assumption, identify the relevant project goal, the scope of the promise and its source. Record the document version and location. Mark an inferred intent as an inference, even when the function name suggests that intent.

## Focus areas

- State freshness and the time at which a value is considered current.
- Relationships between coupled values and the permitted timing of updates.
- Applicability at initial, empty or final states.
- Responsibilities shared across functions and components.

Compare the observed behavior with each supported premise. Keep contrary evidence and list missing project agreements in the Validation Queue. Apply the common exclusions without discarding evidence solely because of its category name.

## Output fields

Optional candidate notes

```text
assumption: stated commitment with a citation, or an explicitly labeled inference
violation: observed difference and conditions under which the comparison applies
proof: supporting and contrary evidence for the comparison
```
