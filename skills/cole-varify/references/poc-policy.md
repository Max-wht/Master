# PoC Policy

Create PoCs only after preflight succeeds and source triage identifies a candidate worth testing.

Preflight succeeds for PoC purposes only when `preflight.json` has `status: "passed"`. If it has `status: "skipped-local-build"`, stay in logic-only mode and do not create PoCs or run tests.

Directories:

```text
Solidity: test/MasterWuCole/
Move: tests/MasterWuCole/
Anchor: tests/masterwu/
```

Example filenames to keep throughout review and publication

```text
Solidity: finding-001.t.sol
Move: finding_001.move
Anchor: finding-001.ts
```

Keep the test name and command as executed. Final IDs appear only in the report and results.

Invalid findings should not receive new PoCs. If an invalidation PoC exists, keep it referenced as evidence but do not present it as an exploit PoC.

Example commands:

```bash
forge test --match-path test/MasterWuCole/finding-001.t.sol -vvv
sui move test --filter finding_001
aptos move test --filter finding_001
anchor test -- --grep finding-001
```

Rules:

- Do not modify target contracts.
- Do not use old finding prefixes in filenames, paths, test filters, or report text.
- For Move, do not modify target modules; add test-only modules under `tests/MasterWuCole/`.
- For Anchor, prefer the existing test harness and add focused tests under `tests/masterwu/`; validate account constraints, PDA seeds, token program/mint/account ownership, CPI, and lamport/token deltas.
- Keep each PoC minimal and candidate-specific.
- A PoC may prove exploitability or prove that the candidate is invalid.
- Prefer local deterministic tests over fork tests for v1 unless a fork is required for the claim.
- Record the exact test command and result in `judge.json`.

## Execution records

After a successful build, set `test_result` to `not-run` or `blocked` for an unexecuted test. Leave `path` and `test_command` empty, omit `execution` and explain why in `notes`.

For an executed test, keep the file and the actual log, including failures. Set `poc.path` relative to the project and `execution.log_path` relative to the current Cole run. Absolute paths must resolve within the same respective roots. Copy the task's `attempt_id` and `candidate_sha256` into `poc.execution`. Its `command` must match `poc.test_command` exactly. Use lowercase SHA-256 digests of the raw file bytes for `test_sha256` and `log_sha256`. See the example in `report-format.md`.

| Test result | Integer exit_code | Integer case_count |
| --- | --- | --- |
| `passed` | 0 | At least 1 |
| `failed` | Nonzero | At least 0 |

Cole only checks the record for consistency. Reviewers must verify the count, what the assertions establish and whether a failure provides counterevidence. A test outcome alone does not establish impact.

Skip-local-build mode:

- Do not create test files, run tests or claim execution. Omit `poc.execution` and use `Do not submit`.
- Keep the same values in `judge.poc` and the final finding's `poc`.
- Use `poc.path: ""`.
- Use `poc.test_command: ""`.
- Use `poc.test_result: "not-run"` or `"blocked"`.
- Use `poc.notes: "Skipped because --skip-local-build was used."`.
- Leave execution-dependent conclusions open until the required evidence is available.
