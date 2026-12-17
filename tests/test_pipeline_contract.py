#!/usr/bin/env python3
"""Run the three local CLIs on temporary fixtures and synthetic review records."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
KAI = ROOT / "skills/kai-research/scripts/kai_prepare.py"
COLE = ROOT / "skills/cole-varify/scripts/cole_varify.py"


def cli(script: Path, *args: object, error: str = "") -> None:
    cmd = [sys.executable, str(script), *map(str, args)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if (proc.returncode != (1 if error else 0) or error.lower() not in proc.stderr.lower()
            or "Traceback" in proc.stderr):
        raise AssertionError(f"{cmd} returned {proc.returncode}, expected diagnostic {error!r}\n{proc.stderr}")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def digest(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def prepare_fixture(project: Path, run_id: str, *options: object) -> Path:
    (project / "src").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "tests/fixtures/solidity/src/Vault.sol", project / "src/Vault.sol")
    cli(KAI, "prepare", project, "--run-id", run_id, *options)
    run = project / "MasterWu/Kai/runs" / run_id
    cli(KAI, "validate-run", run, error="report")
    cli(COLE, "preflight", project, "--run", run, "--skip-local-build", error="report")
    manifest = load(run / "spawn-manifest.json")
    assert manifest["run_id"] == run_id and manifest["snapshot_version"] == 1
    assert Path(manifest["jay_snapshot"]) == run / "jay"
    assert manifest["inputs_sha256"] == sha(run / "inputs.json")
    inputs = load(run / "inputs.json")
    assert inputs["agents_sha256"] == digest(manifest["agents"])
    assert inputs["graph_sha256"] == sha(run / "jay/jay-logic.json")
    return run


def complete_outputs(run: Path, with_candidate: bool, *, missing: str = "") -> None:
    manifest = load(run / "spawn-manifest.json")
    graph = load(run / "jay/jay-logic.json")
    deposit = next(n for n in graph["nodes"] if n["name"] == "deposit" and n["type"] == "function")
    edge = next(e for e in graph["edges"] if e["from"] == deposit["id"] and e["type"] == "writes")
    assert deposit["start_line"] == 24 and edge["start_line"] == 27
    text = (KAI.parents[1] / "references/report-formatting.md").read_text(encoding="utf-8")
    example = json.loads(text.split("```json", 1)[1].split("```", 1)[0])
    candidate = example["hypotheses"][0]
    candidate["jay_refs"] = {"node_ids": [deposit["id"]], "edge_ids": [edge["id"]]}
    for index, task in enumerate(manifest["agents"]):
        path = Path(task["hypotheses_path"])
        data = load(path)
        data["hypotheses"] = [candidate] if with_candidate and index == 0 else []
        if manifest.get("profile") == "scoped":
            outcome = "discrepancy" if data["hypotheses"] else "consistent"
            data.update(task_id=task["task_id"], context_sha256=manifest["context_sha256"],
                        outcome="needs_context" if missing else outcome, missing_context=[missing] if missing else [])
        else:
            assert {"task_id", "context_sha256", "outcome", "missing_context"}.isdisjoint(data)
        write(path, data)
        conclusion = candidate["title"] if data["hypotheses"] else "No candidate in the synthetic review."
        Path(task["report_path"]).write_text(
            f"# Kai Agent {task['agent_id']:02d}: {task['title']}\n\n## Scope Read\nsrc/Vault.sol:24-28\n"
            f"## Candidate Hypotheses\n{conclusion}\n## Rejected Leads\nNone.\n## Validation Queue\n{missing or 'None.'}\n",
            encoding="utf-8",
        )
    cli(KAI, "validate-run", run)


def check_changed_inputs(run: Path) -> None:
    manifest = load(run / "spawn-manifest.json")
    project = Path(manifest["project_root"])
    first = manifest["agents"][0]

    def reject_both(field: str) -> None:
        cli(KAI, "validate-run", run, error=field)
        cli(COLE, "collect", project, "--run", run, error=field)

    for path, field in (
        (project / "src/Vault.sol", "Vault.sol"),
        (run / "jay/jay-logic.json", "graph"),
        (Path(first["bundle_path"]), "bundle.md"),
        (run / "inputs.json", "inputs_sha256"),
    ):
        original = path.read_bytes()
        path.write_bytes(original + b"\n")
        reject_both(field)
        path.write_bytes(original)
    report = Path(first["report_path"])
    original = report.read_bytes()
    for text in ("PENDING", "# TODO", " **TBD** ", "待填写", "<!-- pending -->"):
        report.write_text(text)
        reject_both("report")
    report.write_bytes(original + b"Optional appendix pending.\n")
    cli(KAI, "validate-run", run)
    cli(COLE, "collect", project, "--run", run)
    report.write_bytes(original)
    # Even a refreshed outer hash cannot make a dangling reverse link valid.
    graph_path, input_path, manifest_path = run / "jay/jay-logic.json", run / "inputs.json", run / "spawn-manifest.json"
    frozen = {file: file.read_bytes() for file in (graph_path, input_path, manifest_path)}
    graph = load(graph_path)
    graph["line_links"][0]["line"] = 999
    write(graph_path, graph)
    write(input_path, {**load(input_path), "graph_sha256": sha(graph_path)})
    write(manifest_path, {**manifest, "inputs_sha256": sha(input_path)})
    reject_both("line_links")
    for file, raw in frozen.items():
        file.write_bytes(raw)
    path = Path(first["hypotheses_path"])
    original = path.read_bytes()
    for key in ("node_ids", "edge_ids"):
        data = json.loads(original)
        data["hypotheses"][0]["jay_refs"][key] = ["unknown"]
        write(path, data)
        reject_both("jay_refs")
    path.write_bytes(original)
    cli(KAI, "validate-run", run)


def verify_round_trip(run: Path, count: int, *, spec: dict | None = None) -> None:
    manifest = load(run / "spawn-manifest.json")
    project = Path(manifest["project_root"])
    out = project / "MasterWu/cole/runs" / run.name
    candidates = out / "candidates.json"
    results = out / "results.json"
    cli(COLE, "preflight", project, "--run", run, "--skip-local-build")
    cli(COLE, "collect", project, "--run", run)
    cli(COLE, "prepare-judges", candidates)
    judges = load(out / "judges/manifest.json")
    assert len(judges["judges"]) == count
    refs = [{"kind": "source", "path": "src/Vault.sol", "sha256": sha(project / "src/Vault.sol"),
             "start_line": 24, "end_line": 28}]
    semantic_refs = refs + [{"kind": "spec", **spec}] if spec else refs
    for task in judges["judges"]:
        write(Path(task["output_json"]), {
            "schema_version": "1.0.0", "candidate_id": task["candidate_id"],
            "attempt_id": task["attempt_id"], "candidate_sha256": task["candidate_sha256"],
            "classification": "Info", "verdict": "Info", "title": task["title"],
            "finding_summary": "Synthetic source observation only.",
            "required_conditions": [{"condition": "Balance update exists.", "status": "true",
                                     "evidence": "src/Vault.sol:27"}],
            "reachability": "Public deposit while active.",
            "code_reality": "The balance and event both use the input amount.",
            "protocol_semantics": "This is a description of the fixture's accounting.",
            "impact": "No loss claimed.", "bounty_recommendation": "Do not submit",
            "evidence_mode": "source", "manual_review": True,
            "assessment": {
                "code": {"status": "observed", "refs": refs, "reason": "The balance increases by amount."},
                "semantics": {"status": "intended", "refs": semantic_refs,
                              "reason": "The event and credit use the same integer units."},
                "reach": {"status": "ordinary", "refs": refs, "reason": "Anyone may deposit while active."},
                "impact": {"status": "none", "refs": refs, "reason": "The observation claims no loss."},
                "submission": {"status": "ineligible", "refs": refs, "reason": "Only a design observation.",
                               "scope_ok": False, "duplicate_checked": False, "duplicate_found": False,
                               "known_checked": False, "known_found": False, "config_checked": False},
            },
            "poc": {"path": "", "test_command": "", "test_result": "not-run",
                    "notes": "Skipped because --skip-local-build was used."},
        })
        Path(task["output_markdown"]).write_text("# Synthetic review\nNo loss claimed.\n")
    cli(COLE, "validate-judges", out / "judges")
    cli(COLE, "apply-judges", candidates)
    cli(COLE, "validate-results", results)
    cli(COLE, "render-report", results, "--out", out / "rendered.md")
    report = (out / "wreport.md").read_bytes()
    assert report == (out / "rendered.md").read_bytes()
    assert b"local build skipped; PoC validation not performed" in report
    assert sha(results).encode() in report
    data = load(results)
    assert data["run_id"] == run.name and len(data["findings"]) == count
    assert data["verification"] == judges["verification"] == load(candidates)["verification"]
    assert data["verification"]["preflight_sha256"] == sha(out / "preflight.json")
    files = [run / "inputs.json", run / "spawn-manifest.json"]
    if manifest.get("context_sha256"):
        files.append(run / "context.json")
    files.extend(Path(task[k]) for task in manifest["agents"] for k in ("hypotheses_path", "report_path"))
    fingerprints = [["run/" + p.relative_to(run).as_posix(), sha(p)] for p in files]
    fingerprints.extend(["project/" + name, sha(project / name)] for name in manifest["scope_files"])
    assert data["verification"]["kai_sha256"] == digest(sorted(fingerprints))
    if count:
        assert data["findings"][0]["final_id"] == "I-1" and b"[I-1]" in report
        prior = results.read_bytes()
        target = out / "standalone.md"
        cli(COLE, "export-finding", results, "--id", "I-1", "--out", target, error="logic-only")
        assert not target.exists() and results.read_bytes() == prior and (out / "wreport.md").read_bytes() == report
        assert data["findings"][0]["judge"] == load(Path(judges["judges"][0]["output_json"]))
    else:
        assert data["findings"] == []


def check_missing_recovery(out: Path) -> None:
    results, report = out / "results.json", out / "wreport.md"
    published = {p: p.read_bytes() for p in (results, report)}
    task = load(out / "judges/manifest.json")["judges"][0]
    path, markdown = Path(task["output_json"]), Path(task["output_markdown"])
    judge, notes = load(path), markdown.read_bytes()
    missing, queue = path.with_name("missing.json"), out / "review-queue.json"
    # Rendering cannot create a pending record or replace the queue with Markdown.
    queue.unlink(missing_ok=True)
    for reserved in (missing, queue):
        cli(COLE, "render-report", results, "--out", reserved, error="output")
        assert not reserved.exists()

    gap = {key: task[key] for key in ("candidate_id", "attempt_id", "candidate_sha256")}
    gap.update(layer="semantics", materials=["Comparison of the credited and emitted amounts."],
               reason="Confirm the event unit against the balance update.")
    path.unlink()
    markdown.unlink()
    write(missing, gap)

    # Read-only checks must discover the gap independently and leave the queue untouched.
    rendered = out / "recovered.md"
    cli(COLE, "validate-results", results, error="missing")
    cli(COLE, "render-report", results, "--out", rendered, error="missing")
    cli(COLE, "export-finding", results, "--id", "I-1", "--out", rendered, error="missing")
    assert not queue.exists() and not rendered.exists()
    assert all(p.read_bytes() == before for p, before in published.items())

    # Both commands must reconstruct pending work even when the cached queue says it is empty.
    for command, target in (("validate-judges", out / "judges"), ("apply-judges", out / "candidates.json")):
        write(queue, {"pending": []})
        cli(COLE, command, target, error="missing")
        assert load(queue)["pending"] == [gap]
        assert all(p.read_bytes() == before for p, before in published.items())

    missing.unlink()
    judge["assessment"]["semantics"]["reason"] = "Lines 27 and 28 credit and emit the same input amount."
    write(path, judge)
    markdown.write_bytes(notes)
    cli(COLE, "validate-judges", out / "judges")
    assert load(queue)["pending"] == []
    assert all(p.read_bytes() == before for p, before in published.items())
    cli(COLE, "apply-judges", out / "candidates.json")
    assert load(queue)["pending"] == []
    cli(COLE, "validate-results", results)
    cli(COLE, "render-report", results, "--out", rendered)
    [finding] = load(results)["findings"]
    assert finding["final_id"] == "I-1" and finding["judge"] == judge
    final_report = report.read_bytes()
    assert rendered.read_bytes() == final_report and sha(results).encode() in final_report
    assert judge["assessment"]["semantics"]["reason"].encode() in final_report


def verify_model_profiles(project: Path) -> None:
    spec = project / "units.md"
    spec.write_text("The balance records integer units.\nUnrelated note outside the confirmed range.\n", encoding="utf-8")
    source = {"path": spec.name, "start_line": 1, "end_line": 1, "sha256": sha(spec)}
    task = {"template_id": 5, "property_id": "P1", "scope": ["src/Vault.sol"], "budget_tokens": 4000}
    model = {
        "schema_version": "1.0.0", "assets": ["记账余额"], "boundaries": ["Token units"], "exclusions": [],
        "roles": [{"id": "user", "trust": "ordinary"}],
        "assumptions": [{"id": "A1", "statement": "Balance units are integral.", "review": "confirmed", "source": source}],
        "properties": [{"id": "P1", "statement": "Balance uses the agreed units.", "assumption_ids": ["A1"]}],
        "tasks": [{**task, "task_id": "read_B", "goal": "Compare the event and balance update."},
                  {**task, "task_id": "read_A", "goal": "Compare the balance and documented units."}],
    }
    model_path = project / "model.json"
    write(model_path, model)
    runs = {profile: prepare_fixture(project, "model-" + profile, "--profile", profile, "--threat-model", model_path)
            for profile in ("classic", "scoped")}
    model_path.unlink()  # The model file is an input to prepare only.
    checksum = digest(model)
    for profile, run in runs.items():
        manifest = load(run / "spawn-manifest.json")
        assert manifest["profile"] == profile
        assert manifest["context_sha256"] == checksum == sha(run / "context.json")
        agents = manifest["agents"]
        if profile == "classic":
            assert len(agents) == 12 and manifest["tasks_ignored"] is True
            for agent in agents:
                assert "task_id" not in agent
                bundle = Path(agent["bundle_path"]).read_text()
                assert "contract Vault" in bundle and checksum in bundle
        else:
            assert [a["task_id"] for a in agents] == ["read_A", "read_B"]
        complete_outputs(run, True)
        verify_round_trip(run, 1, spec=source)
        out = project / "MasterWu/cole/runs" / run.name
        report = (out / "wreport.md").read_text(encoding="utf-8")
        assert "spec units.md:1-1" in report and source["sha256"] in report
        candidates = load(out / "candidates.json")
        judges = load(out / "judges/manifest.json")
        assert candidates["context_sha256"] == judges["context_sha256"] == checksum
        sources = candidates["candidates"][0]["source_hypotheses"]
        assert sources == load(out / "results.json")["findings"][0]["source_hypotheses"]
        assert len(sources) == 1 and sources[0]["context_sha256"] == checksum
        judge_bundle = Path(judges["judges"][0]["bundle_path"]).read_text()
        assert checksum in judge_bundle and str(run / "context.json") in judge_bundle
        if profile == "scoped":
            assert sources[0]["task_id"] == "read_A" and sources[0]["property_id"] == "P1"
            assert sources[0]["template_id"] == 5 and "read_A" in judge_bundle
        else:
            assert "task_id" not in sources[0]

    check_stale_context(project, runs["scoped"], spec)
    model["assumptions"][0].update(review="open", source=None)
    write(model_path, model)
    run = prepare_fixture(project, "open", "--profile", "scoped", "--threat-model", model_path)
    complete_outputs(run, False, missing="A1 needs a unit definition.")
    cli(COLE, "preflight", project, "--run", run, "--skip-local-build")
    cli(COLE, "collect", project, "--run", run)
    out = project / "MasterWu/cole/runs/open"
    candidates = out / "candidates.json"
    assert load(candidates)["candidate_count"] == 0 and load(candidates)["needs_context"] == ["read_A", "read_B"]
    draft = (out / "wreport.md").read_bytes()
    assert b"DRAFT" in draft
    for command in ("prepare-judges", "apply-judges"):
        cli(COLE, command, candidates, error="needs_context")
    assert not (out / "results.json").exists() and not (out / "judges/manifest.json").exists()
    assert (out / "wreport.md").read_bytes() == draft


def check_stale_context(project: Path, run: Path, spec: Path) -> None:
    out = project / "MasterWu/cole/runs" / run.name
    results = out / "results.json"
    published = {p: p.read_bytes() for p in (results, out / "wreport.md")}
    # The digest covers both lines, but the confirmed assumption only cites the first.
    path = Path(load(out / "judges/manifest.json")["judges"][0]["output_json"])
    saved = path.read_bytes()
    judge = json.loads(saved)
    refs = judge["assessment"]["semantics"]["refs"]
    next(ref for ref in refs if ref["kind"] == "spec")["end_line"] = 2
    write(path, judge)
    cli(COLE, "validate-judges", out / "judges", error="spec")
    cli(COLE, "apply-judges", out / "candidates.json", error="spec")
    cli(COLE, "validate-results", results, error="spec")
    cli(COLE, "render-report", results, error="spec")
    assert all(p.read_bytes() == before for p, before in published.items())
    path.write_bytes(saved)

    first, second = load(run / "spawn-manifest.json")["agents"]
    receipt = Path(first["hypotheses_path"])
    original = load(receipt)
    # Keep agent identity valid to isolate task-level binding, even with a shared template.
    copied = {**load(Path(second["hypotheses_path"])), "agent_id": first["agent_id"]}
    for path, changed, error in (
        (run / "context.json", b"{}", "context"),
        (spec, b"Updated unit definition.\n", "source"),
        (receipt, json.dumps(copied).encode(), "task_id"),
        (receipt, json.dumps({**original, "context_sha256": "0" * 64}).encode(), "context_sha256"),
        (receipt, json.dumps({**original, "outcome": "consistent"}).encode(), "consistent"),
    ):
        saved = path.read_bytes()
        path.write_bytes(changed)
        cli(KAI, "validate-run", run, error=error)
        cli(COLE, "collect", project, "--run", run, error=error)
        cli(COLE, "apply-judges", out / "candidates.json", error=error)
        cli(COLE, "render-report", results, error=error)
        assert all(p.read_bytes() == before for p, before in published.items())
        path.write_bytes(saved)
    cli(COLE, "validate-results", results)


def main() -> int:
    with TemporaryDirectory() as raw:
        project = Path(raw).resolve()
        run = prepare_fixture(project, "pipeline")
        complete_outputs(run, True)
        check_changed_inputs(run)
        verify_round_trip(run, 1)
        out = project / "MasterWu/cole/runs"
        check_missing_recovery(out / run.name)
        empty = prepare_fixture(project, "empty")
        complete_outputs(empty, False)
        verify_round_trip(empty, 0)
        cli(COLE, "validate-results", out / "pipeline/results.json",
            "--candidates", out / "empty/candidates.json", error="manifest")
        verify_model_profiles(project)
    print("pipeline contract passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
