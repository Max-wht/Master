---
name: cole-varify
description: "Validate Kai Research hypotheses after $kai-research. Use when Codex needs to preflight Solidity, Move, or Anchor builds, normalize and deduplicate Kai hypotheses, launch strict Judge subagents, reject fuzzy severity labels, create minimal runtime-appropriate PoCs, run local tests, and produce wreport.md under MasterWu/cole/."
---

# Cole Varify

Cole Varify turns Kai hypotheses into an evidence-backed verification report. Keep the user-requested `varify` spelling for the skill name.

## Quick Start

Resolve `$SKILL_DIR` to this skill directory. Stop after collection if a task still needs context or a required project assumption remains open.

```bash
python3 "$SKILL_DIR/scripts/cole_varify.py" preflight <project-root> --run <project-root>/MasterWu/Kai/runs/<run-id>
python3 "$SKILL_DIR/scripts/cole_varify.py" collect <project-root> --run <project-root>/MasterWu/Kai/runs/<run-id> --out MasterWu/cole
python3 "$SKILL_DIR/scripts/cole_varify.py" prepare-judges <project-root>/MasterWu/cole/runs/<run-id>/candidates.json
```

Cole reads the runtime from the Kai manifest. An explicit `--runtime` must agree with the recorded value.

```bash
python3 "$SKILL_DIR/scripts/cole_varify.py" preflight <project-root> --run <kai-run-dir> --runtime anchor
```

To skip local compilation and review source evidence only:

```bash
python3 "$SKILL_DIR/scripts/cole_varify.py" preflight <project-root> --run <project-root>/MasterWu/Kai/runs/<run-id> --skip-local-build
```

If preflight fails, stop. Report the input error or the failed command and suggested fix from `MasterWu/cole/runs/<run-id>/build-blocker.md`. A retry invalidates the previous attempt even if the retry fails.

With `--skip-local-build`, record `evidence_mode: "source"`, `manual_review: true` and citations for all five assessments. Do not create PoCs, run tests or recommend submission. Record any execution-dependent gap in `missing.json`.

## Kai input checks

Use the completed run's `spawn-manifest.json`, `inputs.json` and `jay/` snapshot read-only. Cole independently checks run and agent identities, source ranges, graph references and the recorded digests, including the frozen bundles. A previous Kai validation cannot replace this check. Ignore the mutable `MasterWu/Jay/` copy.

For Solidity runs with a project model, verify the frozen `context.json` and its readable view `THREAT_MODEL.md`. Use `context_sha256` to trace the same project facts from each source through the Judge bundle. Classic keeps 12 agents and ignores task assignments. For scoped runs, match each receipt's `task_id` and context digest to its manifest assignment. Check the property, cited assumptions and roles against the model. A repeated specialist template can serve several tasks. Never infer project roles from agent IDs.

A complete `needs_context` receipt or a required `open` assumption allows preflight and collection for review. **Stop before `prepare-judges`.** Judge preparation and publication remain blocked even when the candidate count is zero. Request the named materials in the Kai report's Validation Queue. If new evidence changes the project model, start a new Kai run and repeat preflight and collection. Keep the previous snapshot read-only.

For a legacy manifest without `snapshot_version`, collection can produce only an unbound draft when the project root, scope and complete outputs are available. Otherwise keep it for archive review. Unknown versions and damaged snapshots fail validation. Prepare a fresh Kai run with an updated Kai skill before publishing. Never backfill a historical snapshot from the latest graph.

## Workflow

1. **Preflight first.** Validate the Kai run, ensure reports are complete, detect the build system, and run the minimum build command. If the project does not build, stop. With `--skip-local-build`, skip build detection and continue with source review only.
2. **Collect candidates.** Require a complete report and hypotheses file from each Kai agent, even with zero candidates. Collecting before preflight produces a `DRAFT` with `verification: null`. Run `collect` again after a successful or explicitly skipped build to bind the candidates to that attempt.
3. **Prepare strict Judge tasks.** Once Kai's context requests and required project assumptions are resolved, run `prepare-judges` to create one bundle per deduped finding under `MasterWu/cole/runs/<run-id>/judges/`.
4. **Launch Judge subagents in waves of at most 6.** Each Judge reviews the bundle and authorized materials read-only. Assess code, semantics, reachability, final impact and submission separately. Copy the task's `candidate_id`, `attempt_id` and `candidate_sha256` into either the completed `judge.json` with a nonempty `judge.md`, or only `missing.json` for a gap. Follow `references/report-format.md`.
5. **Collect local test evidence when needed.** Only after triage and a `passed` preflight, follow `references/poc-policy.md`. Keep target contracts and modules unchanged. Preserve the original test path, exact command, result and log. A final ID such as `H-1` never renames `finding-001.t.sol`.
6. **Recheck the Judge outputs.** Have the Judge review new evidence and update both completed outputs, including `poc.execution` for a passed or failed test. Run `validate-judges` on the entire manifest after every change. Cole checks files, references and status combinations without executing commands from JSON. The reviewer decides what the evidence establishes.
7. **Write final results and report.** Run `apply-judges` to write `results.json` and overwrite `wreport.md` with eight internal sections per finding.

```bash
python3 "$SKILL_DIR/scripts/cole_varify.py" validate-judges MasterWu/cole/runs/<run-id>/judges/manifest.json
python3 "$SKILL_DIR/scripts/cole_varify.py" apply-judges MasterWu/cole/runs/<run-id>/candidates.json
python3 "$SKILL_DIR/scripts/cole_varify.py" validate-results MasterWu/cole/runs/<run-id>/results.json --candidates MasterWu/cole/runs/<run-id>/candidates.json
python3 "$SKILL_DIR/scripts/cole_varify.py" render-report MasterWu/cole/runs/<run-id>/results.json --candidates MasterWu/cole/runs/<run-id>/candidates.json
```

`validate-results` and `render-report` follow the recorded paths by default. Both recheck the run, preflight, candidates and every Judge. An explicit `--candidates` must match the same binding. Use `validate-results <results.json> --structure-only` only for archives. It prints `STRUCTURE ONLY / NOT REVERIFIED` and cannot publish a report.

After a new preflight, repeat collection and Judge preparation. To preserve a completed review, use the same **new** `--out` root for both preflight and collection. Never reuse previous Judge decisions.

### Optional local export

For a requested export, have the Judge include nonempty top-level `root`, `effect` and `mitigation` in `judge.json` before step 6. Use single-line values for `title`, `root` and `effect`. The selected finding must have `bounty_recommendation: "Submit bounty"`, `assessment.submission.status: "eligible"`, a passed local build and a passed local test with a verified `poc.execution` record. Preserve the original test file and log.

After step 7, set `OUT` to the Cole run directory and `NEW_FILE` to the requested unused file path. Use the exact `final_id` without brackets.

```bash
COLE="$SKILL_DIR/scripts/cole_varify.py"
python3 "$COLE" export-finding "$OUT/results.json" --id H-1 --out "$NEW_FILE"
```

Cole rechecks all results as for `render-report`, then writes one four-section Markdown file. It never edits the run, overwrites a file, runs tests or submits a finding. A skipped build, pending review, legacy structure, missing or stale evidence, or unmatched ID blocks export. Keep archives read-only. Correct current review materials through the Judge workflow and repeat steps 6–7. Never patch `results.json` directly.

## Judge Subagents

When using Codex, launch Judge tasks from `judges/manifest.json` with `multi_agent_v1.spawn_agent` in batches of at most 6. Give each subagent only its assigned `bundle.md` path and ask for the completed review or a gap record. Close completed agents before launching the next batch.

### Resume an incomplete review

Both `validate-judges` and `apply-judges` rebuild `review-queue.json` from the manifest and task outputs. Pending tasks or missing outputs cause a nonzero exit and leave existing results and reports unchanged. Never count a pending task as `Invalid`.

1. Read `pending[]` and validation errors. Correct only affected tasks. Request the specific materials named in each gap.
2. For the same snapshot and attempt, resume the existing task without repeating preparation. Once the evidence resolves the gap, remove its `missing.json` and write both completed files. When changing a validated classification, include `reclassification` with the previous classification, reason and new evidence. Preserve the manifest history.
3. Revalidate **all** tasks. Apply only when validation succeeds and the queue is empty.

If a skipped build now needs execution, start a fresh local-build preflight and repeat collection and preparation. For changes to source, configuration, specification or project assumptions, start a new Kai run. Keep previous decisions with their original inputs.

## Output Contract

Default output root is `MasterWu/cole/`. For a Kai run id `<run-id>`, Cole writes:

- `MasterWu/cole/runs/<run-id>/preflight.json` when build preflight passes or local build is skipped.
- `MasterWu/cole/runs/<run-id>/build-blocker.md` when build preflight fails.
- `MasterWu/cole/runs/<run-id>/candidates.json` after collection.
- `MasterWu/cole/runs/<run-id>/wreport.md` as the initial draft and then the final report. After publication, collecting identical candidates writes `draft.md` separately. Conflicting inputs require a separate output root.
- `MasterWu/cole/runs/<run-id>/judges/manifest.json` plus one Judge bundle per finding.
- `MasterWu/cole/runs/<run-id>/judges/<id>/missing.json` for an unresolved task and `MasterWu/cole/runs/<run-id>/review-queue.json` for the current pending list.
- `MasterWu/cole/runs/<run-id>/results.json` after strict Judge merge.

When `preflight.json` has `status: "skipped-local-build"`, use the exact PoC fields in `references/poc-policy.md` and `Do not submit`. The final report must display `local build skipped; PoC validation not performed`.

Every final result item must include:

- `candidate_id`: internal `finding-001` style id.
- `final_id`: `[H-1]`, `[M-1]`, `[L-1]`, `[I-1]`, `[G-1]`, or `[Invalid-1]` style id without brackets in JSON.
- `classification`: exactly `High`, `Medium`, `Low`, `Info`, `Gas`, or `Invalid`.
- The full Judge record with `assessment`, `evidence_mode` and string condition statuses `true`, `false` or `depend on role`. Each `false` requires cited counterevidence.
- Source hypotheses, evidence, PoC path, test command and test result.

No final output may use labels such as `Conditional Medium`, `Potential High`, `Possible Low`, `Likely Valid`, or a separate missing-proof bucket. If proof is missing, the Judge must ask for the exact missing context instead of producing a mergeable result.

## References

- `references/build-detection.md`: build-system detection and blocker handling.
- `references/triage-policy.md`: reachability, design-vs-bug, and verdict rules.
- `references/poc-policy.md`: PoC directory, test scope, and safety rules.
- `references/report-format.md` covers Judge output, `results.json`, internal `wreport.md` and local export.
- `references/judge-rubric.md`: strict condition-by-condition Judge rubric.
