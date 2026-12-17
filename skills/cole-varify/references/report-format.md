# Report Format

`candidates.json` keeps the deduped Kai hypotheses. `wreport.md` is the human report. `results.json` is written only after strict Judge outputs are merged.

## Candidate IDs

Candidate IDs are local to one run.

```text
finding-001
finding-002
```

A new run can assign `finding-001` to a different group. Preserve historical groups and IDs. To review a suspected grouping error, trace the original Kai records and collect into a fresh output directory. Do not reuse Judge outputs across runs or expose old finding prefixes in report headings, PoC filenames, or test commands.

## Candidate grouping

`collect` assigns each Kai hypothesis to exactly one candidate in `candidates.json`. Two hypotheses merge only when their full `group_basis` arrays match. To reproduce the display key `dedupe_key`, take the first 16 hexadecimal digits of the SHA-256 digest of the canonical JSON array (compact UTF-8, sorted object keys). A matching key alone never merges candidates.

The array contains these values in order.

1. `category`, `title`, `claim`
2. All evidence ranges sorted by file, start line and end line, with exact path spelling
3. The bound `property_id`, applicable `assumption_ids` and the assignment’s explicit `role_id` and `role_ids`
4. `actor`, `role`, `prerequisites`, `consequence`
5. `attack_sketch` and the remaining context fields, including unrecognized fields

Cole compares copies of the prose using Unicode NFC and collapsed whitespace. Case, punctuation and numbers remain significant. Missing positions use `null`. For example, two otherwise identical claims stay separate if only one specifies an actor.

The candidate keeps the highest-confidence source's original title and claim, breaking ties by agent ID and hypothesis ID. Source identity, confidence and review notes may differ within a group.

- Check `convergence.source_count` against `source_hypotheses[]`. Each entry records `agent_id`, `agent_name`, `hypothesis_id`, `hypotheses_path`, its own `extra` fields and any bound task and context identifiers.
- Review the group's `counterevidence` union alongside the distinct `why_might_be_false_positive` notes. Use each source's `extra` to trace individual contributions.

## Draft wreport

`collect` writes one section per candidate to `MasterWu/cole/runs/<run-id>/wreport.md`. The draft keeps supporting and contrary observations under Review notes and proposed checks under Next validation steps. Every draft Impact section contains only the fixed sentence shown below.

```markdown
## Finding 1: title
<!-- candidate_id: finding-001 -->

### Description

### Review notes

### Next validation steps

### Impact

Impact is not yet verified by Judge.
```

The header marks the draft `DRAFT`. It has no severity. After publication, a repeat collection of the same candidates writes `draft.md` and preserves the final report. Use a new output root for a different attempt.

## Verification

Before preflight, `candidates.json` has `verification: null`. Collect again after preflight. Bound candidates, the Judge manifest and final results share `verification` with `binding_version: 1`, `attempt_id`, `runtime`, `verification_mode`, `kai_sha256` and `preflight_sha256`. The mode is `local-build` or `logic-only`.

The manifest and results also carry `candidates_path` and `candidates_sha256`, which excludes the top-level `generated_at`. Results record `manifest_path`. The report header's `results_sha256` covers the exact results file bytes. If publication stops after results are written, restore the report with `render-report` after the inputs pass revalidation.

## Judge Output

If manual review suggests that separate candidates share a root cause, record both `related_candidate_ids` and `relation_reason` in `judge.json`. Otherwise omit both. Use a nonempty list of distinct IDs of other candidates from this run and a nonempty explanation. Each candidate still requires its own Judge output.

Copy the task identity into `judge.json`. Keep the explanatory fields alongside the five assessments. In this synthetic local example, the fixture defines an empty method to show its interface. The build passed and a reviewer checked the source. Replace the task placeholders and the source file digest before validation.

```json
{
  "schema_version": "1.0.0",
  "candidate_id": "finding-001",
  "attempt_id": "<attempt_id>",
  "candidate_sha256": "<candidate_sha256>",
  "classification": "Info",
  "verdict": "Info",
  "evidence_mode": "source",
  "manual_review": true,
  "title": "The fixture exposes an empty withdraw method",
  "finding_summary": "The sample interface accepts calls without changing balances.",
  "required_conditions": [
    {"condition": "The external method has an empty body.", "status": "true", "evidence": "src/Vault.sol line 2 declares withdraw() external {}."}
  ],
  "reachability": "The external method has no caller restriction.",
  "code_reality": "The body contains no statements.",
  "protocol_semantics": "The fixture illustrates an interface with an empty implementation.",
  "impact": "The method makes no transfers or state changes.",
  "bounty_recommendation": "Do not submit",
  "assessment": {
    "code": {
      "status": "observed",
      "reason": "The source declares an empty external method.",
      "refs": [{"kind": "source", "path": "src/Vault.sol", "sha256": "<source_sha256>", "start_line": 2, "end_line": 2}]
    },
    "semantics": {
      "status": "intended",
      "reason": "The empty body matches the interface-only purpose of this fixture.",
      "refs": [{"kind": "source", "path": "src/Vault.sol", "sha256": "<source_sha256>", "start_line": 2, "end_line": 2}]
    },
    "reach": {
      "status": "ordinary",
      "reason": "The declaration is external and has no modifier.",
      "refs": [{"kind": "source", "path": "src/Vault.sol", "sha256": "<source_sha256>", "start_line": 2, "end_line": 2}]
    },
    "impact": {
      "status": "none",
      "reason": "There are no writes, calls or transfers.",
      "refs": [{"kind": "source", "path": "src/Vault.sol", "sha256": "<source_sha256>", "start_line": 2, "end_line": 2}]
    },
    "submission": {
      "status": "ineligible",
      "reason": "The observation has no security impact. Submission checks were not performed.",
      "refs": [{"kind": "source", "path": "src/Vault.sol", "sha256": "<source_sha256>", "start_line": 2, "end_line": 2}],
      "scope_ok": false,
      "duplicate_checked": false,
      "duplicate_found": false,
      "known_checked": false,
      "known_found": false,
      "config_checked": false
    }
  },
  "poc": {"path": "", "test_command": "", "test_result": "not-run", "notes": "The empty method was reviewed directly in source."}
}
```

### References and evidence mode

Every layer needs a nonempty `reason` and a nonempty `refs` array. Use relative POSIX paths, lowercase SHA-256 of the entire file's raw bytes and inclusive, one-based UTF-8 line ranges.

| `kind` | Path base and permitted material |
| --- | --- |
| `source` | Project root. Cite bound, in-scope source for `assessment.code`. |
| `spec` | Project root. For `semantics.status = "violated"`, cite the project rule. With `context.json`, stay within a confirmed source range. Classic runs without a model may cite additional project documents read-only. Exclude code and run outputs. Cole pins document digests in `judges/manifest.json` on validation or apply and rechecks them on subsequent validation and rendering. |
| `execution` | Current Cole run. Cite the matching `poc.execution` log with its canonical run-relative POSIX path and digest. Preserve the original `poc.execution.log_path` unchanged. |

Use top-level `evidence_mode: "source"` for source review. Skipped builds also require `manual_review: true`, the exact skip notes in `poc-policy.md` and `Do not submit`. When a conclusion depends on execution, use `evidence_mode: "execution"`, attach the test record and cite its log in the relevant assessment. If that evidence is missing, record the gap.

For `assessment.impact.status = "demonstrated"`, include `basis: "terminal"` and a boolean `irreversible` in that layer. Cite source lines for source review or the passing test's log for execution review in the impact layer itself. If irreversible, include `recovery_review` with `status: "ruled_out"`, a reason and nonempty `refs` explaining why available recovery paths cannot reverse the outcome.

### Execution record

For an executed test, use the following synthetic `poc` example as a field guide. Replace all placeholders and example values with the actual local record. Keep identical copies under `findings[].poc` and `findings[].judge.poc`. The Impact section includes the result and its supporting material. The final ID does not change the path or command.

```json
{
  "path": "test/MasterWuCole/finding-001.t.sol",
  "test_command": "forge test --match-path test/MasterWuCole/finding-001.t.sol -vvv",
  "test_result": "passed",
  "notes": "Synthetic example with one test case.",
  "execution": {
    "attempt_id": "<attempt_id>",
    "candidate_sha256": "<candidate_sha256>",
    "command": "forge test --match-path test/MasterWuCole/finding-001.t.sol -vvv",
    "test_sha256": "<test_file_sha256>",
    "log_path": "logs/finding-001.log",
    "log_sha256": "<log_file_sha256>",
    "case_count": 1,
    "exit_code": 0
  }
}
```

### Decision and revisions

Set `classification` and `verdict` to the same label from this list.

```text
High
Medium
Low
Info
Gas
Invalid
```

Use only these strings for `required_conditions[].status`.

```text
true
false
depend on role
```

A `false` condition must contain a nonempty `counterevidence` array of references that disprove it. A proven trusted-role dependency uses `depend on role`. For `Invalid` only, a later layer made unnecessary by decisive evidence can use `not_applicable` with that earlier reference and a reason. Always decide submission separately under `triage-policy.md`.

To change a validated classification within the same attempt, add a top-level `reclassification` object with `previous_classification`, `reason` and `refs` including at least one new reference. Retain the latest change when revalidating. Cole preserves the history in the Judge manifest. Changing the Judge directory within an attempt carries forward the previous review. Keep the earlier manifest and logs available for revalidation. After switching, validate and render results from the current manifest. Keep superseded results for archive review. Changes to project assumptions, specifications, configuration or source require a new run.

## Pending review

When a necessary fact remains unresolved, write only `judges/<id>/missing.json` for that task. Copy the same identity fields as for a completed review. Use one of `code`, `semantics`, `reach`, `impact` or `submission` for `layer` and a nonempty list of specific requests for `materials`. For example, a separate fixture might lack a local recovery record.

```json
{
  "candidate_id": "finding-001",
  "attempt_id": "<attempt_id>",
  "candidate_sha256": "<candidate_sha256>",
  "layer": "impact",
  "materials": ["Local test log showing the final balance after recovery"],
  "reason": "The current record ends before recovery, so the final balance is unresolved."
}
```

`validate-judges` and `apply-judges` recalculate `review-queue.json` and its `pending[]` list. A pending or missing output blocks publication. Supplying both `missing.json` and `judge.json` also fails. For unchanged inputs, resolve just the affected task, remove its gap file and write `judge.json` and `judge.md`. Revalidate the whole manifest and apply only after validation succeeds with an empty queue.

## Final IDs

`apply-judges` assigns final ids in report order:

```text
High -> H-1, H-2
Medium -> M-1, M-2
Low -> L-1, L-2
Info -> I-1, I-2
Gas -> G-1, G-2
Invalid -> Invalid-1, Invalid-2
```

Final `wreport.md` headings use bracketed ids:

```markdown
## [H-1] Finding title
```

## Final wreport Sections

Each final finding keeps eight sections. Reachability, Code Reality, Protocol Semantics, Impact and Bounty Recommendation show each assessment's status, reason and references. Impact includes the execution summary and any recovery review. Bounty Recommendation shows all six checks.

```markdown
### Finding Summary
### Required Conditions
### Reachability
### Code Reality
### Protocol Semantics
### Impact
### Verdict
### Bounty Recommendation
```

## Local export

`export-finding <results.json> --id H-1 --out <new-file>` selects one unique `final_id` after the same full revalidation as `render-report`. It requires a passed local build, `bounty_recommendation = "Submit bounty"`, `assessment.submission.status = "eligible"` and `poc.test_result = "passed"`. Keep the [execution record](#execution-record), test file and log available for verification.

Before validation and merge, include three additional nonempty strings at the top level of `judge.json` for export. Use `root` for the cause, `effect` for the final impact and `mitigation` for the proposed fix. Cole preserves them under `findings[].judge`. The heading uses the final ID and the single-line values of `title`, `root` and `effect`. Here is a synthetic example of the heading and four sections.

```markdown
### [H-1] Incomplete fixture summary (Stale count + Missing entry)
#### Description
#### Impact
#### Proof of Concepts
#### Recommended mitigation
```

| Section | Reviewed content |
| --- | --- |
| Description | `code_reality`, `protocol_semantics`, their assessment references and `reachability` |
| Impact | The demonstrated final outcome from `impact` |
| Proof of Concepts | The recorded test file, command, result and supporting execution log |
| Recommended mitigation | The Judge's proposed fix in `mitigation` |

Skipped builds, `Do not submit`, pending reviews, archive-only results, missing fields, stale evidence and unknown IDs fail with exit code 1. Use a fresh destination separate from all inputs and `wreport.md`. Cole reports validation errors without writing a file. Export never overwrites an existing file, changes the review or submits anything externally.
