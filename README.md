# MasterWu Skill Repository

MasterWu is the parent repository for local audit skills. Each skill is a standalone bundle under `skills/`. The core audit pipeline is `jay-logic -> kai-research -> cole-varify` and supports Solidity, Move, and Anchor/Solana runtime profiles.

## Tree

```text
MasterWu/
  scripts/
    check.sh
    install.sh
  skills/
    jay-logic/
      SKILL.md
      agents/
      references/
      scripts/
    kai-research/
      SKILL.md
      agents/
      references/
      scripts/
    cole-varify/
      SKILL.md
      agents/
      references/
      scripts/
  tests/
    fixtures/
    test_pipeline_contract.py
```

## Skill Bundle Contract

Every installable skill must live at `skills/<skill-name>/` and include:

```text
skills/<skill-name>/
  SKILL.md
```

Optional runtime assets should stay inside that skill directory:

```text
skills/<skill-name>/
  agents/
  references/
  scripts/
  templates/
```

## Commands

Check every skill:

```bash
./scripts/check.sh
```

Check one skill:

```bash
./scripts/check.sh jay-logic
./scripts/check.sh kai-research
./scripts/check.sh cole-varify
```

The installer mirrors each selected skill with `rsync --delete`. Back up local edits before installing. To check the bundles in an isolated Codex directory first, run

```bash
STAGE="$(mktemp -d)" && CODEX_HOME="$STAGE" ./scripts/install.sh codex
```

Install every skill to Codex and Claude:

```bash
./scripts/install.sh all
```

Install one skill to one target:

```bash
./scripts/install.sh codex jay-logic
./scripts/install.sh claude jay-logic
./scripts/install.sh codex kai-research
./scripts/install.sh claude kai-research
./scripts/install.sh codex cole-varify
./scripts/install.sh claude cole-varify
```

The scripts discover skills from `skills/*/SKILL.md`. The three skill checks cover Solidity, Move, Anchor, mixed-runtime rejection and build preflight. The full check also runs a local Jay → Kai → Cole round trip once. It uses temporary fixtures and synthetic reviews without a model or blockchain. Run that check alone from the repository root with `python3 -B tests/test_pipeline_contract.py`. Success prints `pipeline contract passed`.

## Run snapshots

### Default review

Set `PROJECT` to the absolute project directory and choose a fresh run ID. From the repository root, prepare the default `classic` review. It creates 12 full-source bundles for Solidity, Move or Anchor. No project model is required.

```bash
KAI=skills/kai-research/scripts/kai_prepare.py
COLE=skills/cole-varify/scripts/cole_varify.py
RUN="$PROJECT/MasterWu/Kai/runs/review-01"
python3 "$KAI" prepare "$PROJECT" --run-id review-01
```

### Optional Solidity pilot

For a task-based review, set `MODEL` to the absolute path of a UTF-8 JSON file with a nonempty `tasks` array. The [Kai Quick Start](skills/kai-research/SKILL.md#quick-start) includes a sample with a missing unit definition. Use the same `KAI` and `COLE` variables as above.

```bash
RUN="$PROJECT/MasterWu/Kai/runs/review-02"
python3 "$KAI" prepare "$PROJECT" --lang solidity --run-id review-02 --profile scoped --threat-model "$MODEL"
```

Each scoped task checks one property within its assigned files. The model cannot expand the authorized source list. Files in `unassigned_files` still need separate review, even if read as dependencies. For a Solidity comparison, pass `--profile classic --threat-model "$MODEL"` with a new run ID. Classic keeps the same project context, ignores task assignments and records `tasks_ignored` in the manifest. Move and Anchor use the default workflow.

### Optional coverage for either profile

Run `coverage <run-dir> [--events <jsonl>]` during or after review. Choose one command. If the host records events, set `EVENTS` to the [complete JSONL log](skills/kai-research/SKILL.md#coverage-and-resuming-work) for this run.

```bash
python3 "$KAI" coverage "$RUN"
python3 "$KAI" coverage "$RUN" --events "$EVENTS"
```

Each call rebuilds `$RUN/coverage.json` from the run and the supplied events. It leaves the manifest, validation and audit decisions unchanged. Invalid events leave the previous report intact.

- `assigned_files` lists the manifest's file assignments. `observed_lines` counts logged source lines once per file across tasks. Reading a bundle or graph alone contributes no lines.
- The observed share (`observed_lower_bound`, a fraction from 0 to 1 when available) is a **lower bound** over all physical source lines in the manifest. Check unobserved ranges and files marked `unknown`. Without read events there is no percentage. An empty denominator gives `N/A`.
- `reviewed` lists distinct property IDs (`reviewed_count`) with a validated scoped conclusion and at least one in-scope citation in hypothesis evidence or the report (`file:line` or `file:start-end`). Kai lists `needs_context` separately.
- Missing usage is `unknown`. Only the host can pause or resume work. Missing logs do not block review.

### Check and collect either profile

Have the host complete each assignment in the selected run's `spawn-manifest.json`, including a report and hypotheses file for zero candidates. Then check the run and start Cole.

```bash
python3 "$KAI" validate-run "$RUN"
python3 "$COLE" preflight "$PROJECT" --run "$RUN"
python3 "$COLE" collect "$PROJECT" --run "$RUN"
```

Each run owns its `jay/` graph and supporting files. `inputs.json` records the source, graph and bundle digests. Use the run's graph for all references. `MasterWu/Jay/` or `--jay-out` holds a convenience copy that later builds may replace. Cole rechecks the inputs independently and defaults to `MasterWu/cole/runs/<run-id>/`.

Runs with a model freeze `context.json` and a readable `THREAT_MODEL.md`. A complete `needs_context` receipt can pass `validate-run`. Cole allows preflight and collection but blocks Judge preparation and publication for missing context or a required open assumption, even with zero candidates. Start a fresh run when the model changes.

Keep one writer per stage and run. If preparation stops before the manifest appears, retain the directory for diagnosis and start a new ID. With a manifest and unchanged inputs, finish only the missing assignments. A changed source or an older Kai run without a snapshot requires fresh preparation before publication. Preserve earlier reports for archive review.

## Release notes for Cole reports

[Complete the Judge workflow](skills/cole-varify/SKILL.md#workflow) after collection. `apply-judges` writes `results.json` and the internal `wreport.md` with eight sections per finding. The new `export-finding` command writes one [four-section Markdown file](skills/cole-varify/references/report-format.md#local-export) locally. It leaves the run unchanged and never submits anything.

Export requires a passed local build, `Submit bounty`, an `eligible` submission assessment and a passing local test with a verifiable `poc.execution` record, test file and log. Before validation and merge, include nonempty `root`, `effect` and `mitigation` at the top level of `judge.json`. Keep `title`, `root` and `effect` each on one line.

Using the default output location above, replace the sample `H-1` with the exact `final_id` and choose a new file.

```bash
OUT="$PROJECT/MasterWu/cole/runs/${RUN##*/}"
NEW_FILE="$PROJECT/${RUN##*/}-H-1.md"
python3 "$COLE" export-finding "$OUT/results.json" --id H-1 --out "$NEW_FILE"
```

Cole rechecks the whole run. A skipped build, pending review, missing or stale evidence, invalid ID or existing destination blocks export. Keep legacy results read-only. `validate-results <results.json> --structure-only` can inspect archives but cannot authorize export.

To roll back the export feature, reinstall the previous Cole bundle and retain all runs and exported files. The internal eight-section workflow remains available.
