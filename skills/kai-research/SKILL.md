---
name: kai-research
description: "Jay-guided large smart-contract vulnerability hypothesis search. Use when Codex needs to prepare and run parallel specialist agents over Solidity, Move, or Anchor code to find candidate vulnerabilities, evidence paths, and validation leads without writing PoCs, modifying target code, or issuing final vulnerability verdicts."
---

# Kai Research

Prepare Jay-guided bundles for Solidity, Move or Anchor reviews. The default `classic` profile runs 12 specialists in parallel. The optional Solidity `scoped` profile assigns one property per task. Kai records candidate observations for later verification.

## Quick Start

Resolve `$SKILL_DIR` to the directory containing this `SKILL.md`, then run:

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare <project-root>
```

Select one runtime per run when a repository contains multiple runtimes:

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare <project-root> --lang move
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare <project-root> --lang anchor
```

For explicit source files:

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare <project-root> --files src/Vault.sol src/Strategy.sol
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare <project-root> --lang anchor --files programs/vault/src/lib.rs
```

If the user does not provide a project root, use the current working directory. Kai writes worktree artifacts under `MasterWu/Kai/runs/<run-id>/` and requires sibling skill `jay-logic`; stop if Jay is unavailable or fails validation.

### Optional Solidity project model

Use project documents to describe roles, assumptions and properties. Keep the original materials read-only. Set `PROJECT` to the project root and `MODEL` to the absolute path of a separate UTF-8 JSON file. This example leaves a unit definition open for a project containing `src/Vault.sol`.

```json
{
  "schema_version": "1.0.0",
  "assets": ["Account balance"],
  "roles": [{"id": "user", "trust": "ordinary"}],
  "boundaries": ["Asset interface"],
  "exclusions": [],
  "assumptions": [
    {"id": "A1", "statement": "The balance unit needs a project definition.", "review": "open", "source": null}
  ],
  "properties": [
    {"id": "P1", "statement": "Balance entries use the documented unit.", "assumption_ids": ["A1"], "role_ids": ["user"]}
  ],
  "tasks": [
    {"task_id": "T01", "template_id": 5, "property_id": "P1", "scope": ["src/Vault.sol"],
     "goal": "Compare the documented unit with the balance update and cite both sources.", "budget_tokens": 4000}
  ]
}
```

Use unique IDs and resolve all references within the model. Role trust is `ordinary` or `trusted`. A property's optional `role_ids` names the relevant roles. Mark an assumption `confirmed` only with a `source` object containing a project-relative POSIX `path`, inclusive one-based `start_line` and `end_line`, and the lowercase `sha256` of the entire file's original bytes. Any code source must belong to the authorized files. Cite project documentation separately. Use `open` and `source: null` for missing evidence.

For `scoped`, supply at least one task. Give each task a unique `task_id` matching `[A-Za-z0-9_-]+`, an existing specialist `template_id`, one `property_id`, a nonempty subset of authorized paths in `scope`, a single-line goal and a positive integer `budget_tokens`. Require cited evidence. A list of function names or a finding quota cannot establish completion.

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare "$PROJECT" --lang solidity --run-id scoped-01 --profile scoped --threat-model "$MODEL"
python3 "$SKILL_DIR/scripts/kai_prepare.py" prepare "$PROJECT" --lang solidity --run-id classic-01 --profile classic --threat-model "$MODEL"
```

The second command is an optional comparison. Solidity classic ignores the model's task assignments, records `tasks_ignored` and keeps all 12 full-source bundles. Move and Anchor use the original commands. Requests for scoped review or a project model on those runtimes fail.

## Workflow

### Turn 1: Discover

1. Print a short banner naming Kai and the project root.
2. Confirm one in-scope runtime: `solidity`, `move`, or `anchor`. If auto-detection sees multiple runtimes, stop and require `--lang` or explicit `--files`.
3. Confirm source files for that runtime. Default exclusions still remove generated, dependency, test, mock, and `MasterWu/` artifacts. Explicit `--files` overrides directory exclusions but must stay inside the project and match the selected runtime.
4. Locate sibling `jay-logic` under the same parent skill directory.

### Turn 2: Prepare

1. Reserve a fresh run directory. If specifying `--run-id`, use a single nonempty directory name without separators or dot components. An existing ID exits 2 before Jay runs. Build and validate Jay in `MasterWu/Kai/runs/<run-id>/jay/`.
2. Build `MasterWu/Kai/runs/<run-id>/source.md` from all in-scope source files with runtime-appropriate code fences.
3. With a model, freeze the structured input in `context.json` and its readable view in `THREAT_MODEL.md`. Use the manifest's `context_sha256` for this run. Build one slice per assignment from `jay/jay-logic.json`. Check total, shown and omitted counts for entries, nodes, edges and line links. Expand truncated lists only from this run's graph.
4. Include shared rules, runtime semantics, report formatting, the senior auditor SOP, one specialist template and the assignment's Jay slice in each bundle.
   - Classic uses the 12 original agent IDs and includes the full `source.md` in every bundle.
   - Scoped sorts by `task_id` and assigns `agent_id` from 1. The `template_id` selects the specialist. Repeated templates get separate `agents/<NN>-<slug>/` directories. Start with the project constraints, sources, goal and completion criteria. Use the scoped slice and numbered source index to consult the shared `source.md` as needed. Keep `unassigned_files` for separate review.
5. Verify the source digests again. Record the frozen inputs in `inputs.json` and publish `spawn-manifest.json` last. The manifest carries `snapshot_version: 1`, `inputs_sha256`, `jay_snapshot`, agent identities and output paths. The latest copy at `jay_output` defaults to `MasterWu/Jay/` and can be changed with `--jay-out`.

Use only runs with a manifest. If preparation is interrupted before publication, keep the incomplete directory and choose a new ID. With an existing manifest, resume only unfinished assignments against the same inputs.

### Turn 3: Run the manifest assignments

The host launches all 12 classic agents in one round or one agent per scoped manifest task. Each agent starts with its own `bundle.md`, works independently and writes only the two assigned files.

```text
agents/<id-name>/report.md
agents/<id-name>/hypotheses.json
```

Check each completed assignment independently. Do not create a central summary report. Confirm that `report.md` no longer contains `PENDING_KAI_AGENT_OUTPUT` and validate `hypotheses.json`.

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" validate-hypotheses <path/to/hypotheses.json>
```

This command checks structure only. An empty array still requires a completed five-section report. Keep counterevidence and open questions in the report.

Before handing off to Cole, validate the complete run.

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" validate-run <project-root>/MasterWu/Kai/runs/<run-id>
```

This checks the run's frozen files, current source digests, output identities, evidence ranges, Jay IDs and applicable task receipts. Pending or empty reports block handoff. A complete `needs_context` receipt passes this check. Cole can preflight and collect, but a missing prerequisite blocks Judge preparation and publication. Changed sources, a revised model or a legacy run without a snapshot require a fresh `prepare` and new ID. Never replace a run's graph or context in place.

### Coverage and resuming work

The host may record one UTF-8 JSON object per line. Use the manifest's `run_id` and scoped `task_id`. For classic, use the decimal `agent_id` as a string, such as `"1"`. Give each event a distinct `event_id` within that run and task. Kai ignores identical repeats and rejects conflicting ones.

This example uses the scoped Quick Start. Replace the digest with the matching source's `sha256` from `inputs.json`. Record only inclusive, one-based source ranges actually returned by a tool and nonnegative integer usage increments.

```jsonl
{"event_id":"e1","run_id":"scoped-01","task_id":"T01","kind":"read","file":"src/Vault.sol","start_line":24,"end_line":28,"source_sha256":"<source digest>"}
{"event_id":"e2","run_id":"scoped-01","task_id":"T01","kind":"usage","tokens_delta":4000}
{"event_id":"e3","run_id":"scoped-01","task_id":"T01","kind":"resume","additional_tokens":1000,"reason":"Reviewer approved checking the cited dependency"}
```

Set `RUN` to the run directory and `EVENTS` to the full cumulative log. Pass the entire history each time, including after a resume. Kai rebuilds `coverage.json` without reading previous totals. Omit `--events` if no log exists. Missing usage is `unknown` and missing reads cannot establish full coverage.

```bash
python3 "$SKILL_DIR/scripts/kai_prepare.py" coverage "$RUN" --events "$EVENTS"
```

Only the host controls dispatch. With trusted metering, pause further dispatch when an unfinished scoped task reaches its `budget_tokens` limit (`budget_exhausted`). Keep the task pending. After explicit reviewer approval, append a `resume` event with a positive integer allowance and a nonempty reason. Recheck coverage and resume the same task against the same frozen context. In the example the limit rises to 5,000 and usage stays at 4,000. Coverage never changes validation or audit decisions. For a scoped conclusion, cite an authorized source as `file:line` or `file:start-end` in the report or supply hypothesis evidence. The `reviewed` list counts each property once and excludes receipts marked `needs_context`.

## Agents

1. `math-precision`: rounding, decimal scale, casts, overflows, precision loss.
2. `access-control`: permissions, initialization, role escalation, proxy/delegatecall.
3. `economic-security`: token behavior, external dependencies, prices, incentives, flash-loan value extraction.
4. `execution-trace`: entry-to-state paths, cross-transaction state, branching, external calls.
5. `invariant`: conservation, coupled state, caps, view/write consistency.
6. `periphery`: helper, library, encoder, wrapper, base contract surfaces.
7. `first-principles`: invalid protocol assumptions.
8. `asymmetry`: paired functions, branch variants, admin/user variants, read/write asymmetry.
9. `boundary`: external calls, payable, sentinel addresses, bytes decode, boundary values.
10. `numerical-gap`: precision x invariant x boundary gaps.
11. `trust-gap`: access x economics x asymmetry gaps.
12. `flow-gap`: execution x periphery x protocol-intent gaps.

## Runtime Rules

- Use `references/runtime-semantics.md` before translating an EVM idea into Move or Anchor.
- In Move, entry points, signer/resource/capability boundaries, and type identity are the core evidence.
- In Anchor, instruction handlers, account constraints, signer bits, PDA seeds, account owner/discriminator, CPI targets, token program, mint, token-account owner, and lamport/token deltas are the core evidence.
- Do not create a fake cross-runtime call graph in mixed repositories. Run one runtime at a time and connect components only through explicit bridge/message/CPI/binding boundaries.

## Output Contract

Each `hypotheses.json` must use schema version `1.0.0` and contain only vulnerability hypotheses, not final verdicts or severity ratings. Every hypothesis needs source evidence, Jay refs when available, an attack sketch, false-positive reasons, and next validation steps.

Only scoped assignments add `task_id`, `context_sha256`, `outcome` and `missing_context` at the top level. Follow `references/report-formatting.md` even for zero candidates. For the sample task, record `needs_context` and request the balance unit definition for A1 in both `missing_context` and the report's Validation Queue.

## References

- `references/shared-rules.md`: global constraints all agents must follow.
- `references/runtime-semantics.md`: Solidity / Move / Anchor semantic mapping.
- `references/report-formatting.md`: Markdown and JSON output contract.
- `references/senior-auditor-sop.md`: search procedure.
- `references/subAgents/agent-*.md`: specialist assignments.
