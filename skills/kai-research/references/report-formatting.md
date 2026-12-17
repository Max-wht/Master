# Report Formatting

Write `report.md` with these sections:

1. `# Kai Agent NN: Name`
2. `## Scope Read`
3. `## Candidate Hypotheses`
4. `## Rejected Leads`
5. `## Validation Queue`

With zero candidates, submit all five sections with the reviewed scope and conclusion, plus an empty `hypotheses` array. An empty file, placeholder or process exit cannot establish completion. Record handoffs and required materials under Validation Queue.

Use the assigned run ID, positive integer agent ID and slug. Give each candidate a unique ID, nonempty strings, at least one source range, two arrays of Jay IDs (empty if unavailable) and at least one next step. Lines are inclusive positive integers. Specialist notes are optional extra fields or report text.

The following example uses the Solidity Vault fixture.

```json
{
  "schema_version": "1.0.0",
  "run_id": "check-kai",
  "agent_id": 1,
  "agent_name": "math-precision",
  "hypotheses": [
    {
      "id": "KAI-01-001",
      "title": "Deposit accounting unit needs a reference",
      "claim": "The credited amount uses the input unit. Check the documented balance unit.",
      "category": "accounting",
      "confidence": "low",
      "evidence": [
        {
          "file": "src/Vault.sol",
          "start_line": 24,
          "end_line": 28
        }
      ],
      "jay_refs": {
        "node_ids": [],
        "edge_ids": []
      },
      "attack_sketch": "A deposit records an amount and emits the same number.",
      "why_might_be_real": "The balance update uses the amount directly.",
      "why_might_be_false_positive": "The units may intentionally coincide.",
      "next_validation_steps": [
        "Compare the project unit specification with the balance entry."
      ]
    }
  ]
}
```

Do not add `severity`, `verdict`, `confirmed`, or `final_verdict`.

## Scoped task receipt

Classic keeps the JSON shape above, including when a project model is present. Scoped reviews require four additional top-level fields in the assigned `hypotheses.json`, even with zero candidates. Keep `task_id` and `context_sha256` from the assigned manifest entry and run. Never reuse another task's receipt. Replace the initial placeholder by setting `outcome` and `missing_context` together.

| `outcome` | Evidence and candidates | `missing_context` |
|---|---|---|
| `consistent` | The assigned property agrees with the cited evidence, all required assumptions are confirmed and `hypotheses` is empty. | `[]` |
| `discrepancy` | At least one candidate describes the observed difference. | `[]` |
| `needs_context` | Required material is missing. A completed report is still due, even with no candidates. | One or more nonempty strings naming the missing material |

For example, if T01 lacks the unit definition, use `needs_context` with `missing_context: ["A1: project definition of the balance unit"]`. Repeat the request under Validation Queue. In Scope Read distinguish assigned files from dependencies and cite the paths and lines actually checked. The receipt records only this task's review. A missing prerequisite prevents publication.
