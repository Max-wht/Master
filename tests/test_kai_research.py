#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

KAI = Path(__file__).resolve().parents[1] / "skills/kai-research"
SCRIPT = KAI / "scripts/kai_prepare.py"
REFERENCES = KAI / "references"
SPECIALIST_MARKERS = [
    ("proof:", "rounding"), ("guard_gap:",), ("proof:", "cost"),
    ("input:", "assumption:"), ("invariant:",), ("report-formatting.md",),
    ("assumption:", "senior-auditor-sop.md"), ("pair_or_branch:", "asymmetry:"),
    ("boundary:", "assumption:", "actual:"), ("seam:", "precision"),
    ("actor:", "seam:"), ("trace:", "violated_principle:"),
]

AGENT_SLUGS = [
    "01-math-precision",
    "02-access-control",
    "03-economic-security",
    "04-execution-trace",
    "05-invariant",
    "06-periphery",
    "07-first-principles",
    "08-asymmetry",
    "09-boundary",
    "10-numerical-gap",
    "11-trust-gap",
    "12-flow-gap",
]
EXCLUDED_PREFIXES = ("MasterWu/", "Lloyd/", "interfaces/", "lib/", "mock/", "mocks/", "test/", "tests/")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def assert_valid_hypotheses(path: Path, agent_id: int, agent_name: str) -> None:
    data = load_json(path)
    assert data["schema_version"] == "1.0.0"
    assert data["agent_id"] == agent_id
    assert data["agent_name"] == agent_name
    assert isinstance(data["hypotheses"], list)
    for item in data["hypotheses"]:
        assert item["confidence"] in {"low", "medium", "high"}
        assert "severity" not in item
        assert "verdict" not in item


def check_default_run(run_dir: Path) -> None:
    manifest = load_json(run_dir / "spawn-manifest.json")
    assert manifest["schema_version"] == "1.0.0"
    assert manifest["run_id"] == "check-kai"
    assert manifest["runtime"] == "solidity"
    assert manifest["profile"] == "classic" and manifest["unassigned_files"] == []
    assert not manifest.get("context_sha256") and not (run_dir / "context.json").exists()
    assert len(manifest["agents"]) == 12

    scope = (run_dir / "scope.txt").read_text(encoding="utf-8").splitlines()
    assert scope == ["src/Vault.sol"], scope
    assert not any(path.startswith(EXCLUDED_PREFIXES) for path in scope)

    source = (run_dir / "source.md").read_text(encoding="utf-8")
    assert "contract Vault" in source
    assert "IgnoredInterface" not in source
    assert "GeneratedLloydArtifact" not in source
    assert "GeneratedMasterWuArtifact" not in source

    slices = sorted((run_dir / "jay-slices").glob("agent-*.md"))
    assert len(slices) == 12

    shared = (REFERENCES / "shared-rules.md").read_text(encoding="utf-8").strip()
    for idx, slug in enumerate(AGENT_SLUGS, start=1):
        agent_dir = run_dir / "agents" / slug
        assert agent_dir.is_dir()
        bundle = (agent_dir / "bundle.md").read_text(encoding="utf-8")
        entry = manifest["agents"][idx - 1]
        name = slug.split("-", 1)[1]
        title = name.replace("-", " ").title()
        assert (entry["agent_id"], entry["agent_name"], entry["title"]) == (idx, name, title)
        assert Path(entry["agent_dir"]).resolve() == agent_dir.resolve()
        assert bundle.count(shared) == 1
        for old in ("## Judging", "## Lead promotion", "Start at **100**", "CONFIRMED",
                    "reverts on overflow", "never argue yourself out", "do NOT refute", "Add to FINDINGs"):
            assert old not in bundle, (slug, old)
        template = (REFERENCES / "subAgents" / f"agent-{slug}.md").read_text(encoding="utf-8").strip()
        assert title in template.splitlines()[0] and bundle.count(template) == 1, slug
        for marker in SPECIALIST_MARKERS[idx - 1]:
            assert marker in template.lower(), (slug, marker)
        assert "## Jay Graph Slice" in bundle
        assert "## Runtime Semantics" in bundle
        assert "## Full In-Scope Source" in bundle
        assert "src/Vault.sol" in bundle
        report = (agent_dir / "report.md").read_text(encoding="utf-8")
        assert "PENDING_KAI_AGENT_OUTPUT" in report
        assert_valid_hypotheses(agent_dir / "hypotheses.json", idx, slug.split("-", 1)[1])
        receipt = load_json(agent_dir / "hypotheses.json")
        assert {"task_id", "context_sha256", "outcome", "missing_context"}.isdisjoint(receipt)


def check_explicit_run(run_dir: Path) -> None:
    manifest = load_json(run_dir / "spawn-manifest.json")
    assert manifest["runtime"] == "solidity"
    scope = (run_dir / "scope.txt").read_text(encoding="utf-8").splitlines()
    assert scope == ["lib/ExplicitLibrary.sol"], scope
    source = (run_dir / "source.md").read_text(encoding="utf-8")
    assert "contract ExplicitLibrary" in source
    assert "explicitValue" in source
    first_slice = (run_dir / "jay-slices" / "agent-01-math-precision.md").read_text(encoding="utf-8")
    assert "ExplicitLibrary" in first_slice
    assert "explicitValue" in first_slice


def check_move_run(run_dir: Path) -> None:
    manifest = load_json(run_dir / "spawn-manifest.json")
    assert manifest["runtime"] == "move"
    scope = (run_dir / "scope.txt").read_text(encoding="utf-8").splitlines()
    assert scope == ["sources/vault.move"], scope
    source = (run_dir / "source.md").read_text(encoding="utf-8")
    assert "```move" in source
    assert "public entry fun deposit" in source
    bundle = (run_dir / "agents" / "02-access-control" / "bundle.md").read_text(encoding="utf-8")
    assert "Runtime Semantics" in bundle
    assert "signer" in bundle


def check_anchor_run(run_dir: Path) -> None:
    manifest = load_json(run_dir / "spawn-manifest.json")
    assert manifest["runtime"] == "anchor"
    scope = (run_dir / "scope.txt").read_text(encoding="utf-8").splitlines()
    assert scope == ["programs/vault/src/lib.rs"], scope
    source = (run_dir / "source.md").read_text(encoding="utf-8")
    assert "```rust" in source
    assert "#[program]" in source
    first_slice = (run_dir / "jay-slices" / "agent-02-access-control.md").read_text(encoding="utf-8")
    assert "Deposit.vault constraint" in first_slice
    assert "token::transfer" in first_slice


def check_candidate_contract() -> None:
    text = (REFERENCES / "report-formatting.md").read_text(encoding="utf-8")
    data = json.loads(text.split("```json", 1)[1].split("```", 1)[0])
    item = data["hypotheses"][0]
    assert item["evidence"][0] == {"file": "src/Vault.sol", "start_line": 24, "end_line": 28}
    with tempfile.TemporaryDirectory() as raw:
        path = Path(raw) / "hypotheses.json"

        def check(payload: dict, field: str = "") -> None:
            path.write_text(json.dumps(payload), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(SCRIPT), "validate-hypotheses", str(path)],
                                  capture_output=True, text=True)
            assert proc.returncode == (1 if field else 0), (field, proc)
            assert field in proc.stderr and "Traceback" not in proc.stderr, (field, proc)

        check(data)
        check({**data, "hypotheses": []})
        check({**data, "agent_id": True}, "agent_id")
        check({**data, "agent_name": " "}, "agent_name")
        check({**data, "run_id": ""}, "run_id")
        check({**data, "hypotheses": [item, item]}, "id")
        for key, value in (
            ("id", ""), ("title", []), ("evidence", []), ("confidence", "certain"),
            ("jay_refs", {"node_ids": [1], "edge_ids": []}), ("next_validation_steps", []),
            ("next_validation_steps", [" "]), ("why_might_be_real", ""), ("why_might_be_false_positive", None),
            ("severity", "High"), ("verdict", "High"), ("final_verdict", "High"), ("confirmed", False),
        ):
            check({**data, "hypotheses": [{**item, key: value}]}, key)
        for patch in ({"start_line": True}, {"start_line": 0}, {"end_line": "28"}, {"end_line": 23}):
            changed = {**item, "evidence": [{**item["evidence"][0], **patch}]}
            check({**data, "hypotheses": [changed]}, "evidence")
        # Standalone validation has no source text to establish a line upper bound.
        changed = {**item, "evidence": [{**item["evidence"][0], "end_line": 999}]}
        check({**data, "hypotheses": [changed]})


def kai(*args, error="", code=1) -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)
    assert proc.returncode == (code if error else 0), (args, proc)
    assert error.lower() in proc.stderr.lower() and "Traceback" not in proc.stderr, (args, proc)


def check_snapshots(first: Path, second: Path) -> None:
    first, second = first.resolve(), second.resolve()
    manifest = load_json(first / "spawn-manifest.json")
    project = Path(manifest["project_root"])
    latest = Path(manifest["jay_output"])
    shared = {path.name: path.read_bytes() for path in latest.iterdir()}
    kai("prepare", project, "--run-id", first.name, error="already exists", code=2)
    assert shared == {path.name: path.read_bytes() for path in latest.iterdir()}, "duplicate id changed shared Jay files"
    for invalid in ("", ".", "..", "../escape", "dir/id", "dir\\id", "/other"):
        kai("prepare", project, "--run-id", invalid, error="run-id", code=2)
    # A failed refresh must not mix graph generations, even at a custom latest path.
    broken = project / "broken-latest"
    broken.mkdir()
    (broken / "jay-logic.json").write_bytes(shared["jay-logic.json"])
    (broken / "storage-flow.mmd").mkdir()
    kai("prepare", project, "--run-id", "broken", "--jay-out", broken, error="storage-flow.mmd")
    assert (broken / "jay-logic.json").read_bytes() == shared["jay-logic.json"]
    assert not (first.parent / "broken/spawn-manifest.json").exists()
    graph = first / "jay/jay-logic.json"
    assert manifest["snapshot_version"] == 1 and Path(manifest["jay_snapshot"]) == graph.parent
    assert graph.read_bytes() != shared["jay-logic.json"] == (second / "jay/jay-logic.json").read_bytes()
    inputs = load_json(first / "inputs.json")
    assert len(inputs["rules"]) == 16
    assert hashlib.sha256((first / "inputs.json").read_bytes()).hexdigest() == manifest["inputs_sha256"]
    assert hashlib.sha256(graph.read_bytes()).hexdigest() == inputs["graph_sha256"]
    assert inputs["sources"] == [{"path": "src/Vault.sol", "lines": 36,
                                   "sha256": hashlib.sha256((project / "src/Vault.sol").read_bytes()).hexdigest()}]
    for item in inputs["artifacts"]:
        assert hashlib.sha256((first / item["path"]).read_bytes()).hexdigest() == item["sha256"]
    assert set(node["file"] for node in load_json(graph)["nodes"]) == {"src/Vault.sol"}
    assert "jay/jay-logic.json" in Path(manifest["agents"][0]["bundle_path"]).read_text()

    kai("validate-run", first, error="pending")
    reports = {Path(a["report_path"]): Path(a["report_path"]).read_bytes() for a in manifest["agents"]}
    for path in reports:
        path.write_text("# Completed fixture review\n")
    kai("validate-run", first)
    for path, field in ((graph, "graph_sha256"), (first / "inputs.json", "inputs_sha256"),
                        (project / "src/Vault.sol", "source"), (first / "source.md", "source.md"),
                        (first / "jay/resolution.json", "resolution.json"),
                        (Path(manifest["agents"][0]["bundle_path"]), "bundle.md")):
        saved = path.read_bytes()
        path.write_bytes(saved + b" ")
        kai("validate-run", first, error=field)
        path.write_bytes(saved)
    hypotheses = Path(manifest["agents"][0]["hypotheses_path"])
    original = hypotheses.read_bytes()
    data = json.loads(original)
    sample = (REFERENCES / "report-formatting.md").read_text().split("```json", 1)[1].split("```", 1)[0]
    data["hypotheses"] = json.loads(sample)["hypotheses"]
    item = data["hypotheses"][0]
    item["jay_refs"]["node_ids"] = [load_json(graph)["nodes"][0]["id"]]
    hypotheses.write_text(json.dumps(data))
    kai("validate-run", first)
    for obj, key, value in ((data, "agent_id", 2), (data, "run_id", "another"),
                            (item["jay_refs"], "node_ids", ["missing"]),
                            (item["jay_refs"], "edge_ids", ["missing"]),
                            (item["evidence"][0], "end_line", 100),
                            (item["evidence"][0], "file", "lib/ExplicitLibrary.sol")):
        previous, obj[key] = obj[key], value
        hypotheses.write_text(json.dumps(data))
        kai("validate-run", first, error=key)
        obj[key] = previous
    hypotheses.write_bytes(original)
    kai("validate-run", first)
    for path, saved in reports.items():
        path.write_bytes(saved)


def check_slice_caps() -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = Path(raw).resolve()
        latest = project / "custom"
        latest.mkdir()
        (latest / "keep.txt").write_text("untouched")
        functions = [f"function update{i}() external {{}}" for i in range(121)]
        (project / "Many.sol").write_text("\n".join(["contract Many {", *functions,
                                                     "function readOnly() public view {}", "}"]))
        kai("prepare", project, "--run-id", "capped", "--jay-out", latest, "--out-root", "alt")
        run = project / "alt/runs/capped"
        assert (latest / "keep.txt").read_text() == "untouched"
        assert (latest / "jay-logic.json").read_bytes() == (run / "jay/jay-logic.json").read_bytes()
        text = (run / "jay-slices/agent-01-math-precision.md").read_text()
        assert "total=121 shown=120 omitted=1" in text and text.count("omitted=") == 4
        assert "capped" in text and "readOnly" not in text.split("## Relevant Nodes")[0]
        assert "readOnly" in text.split("## Relevant Nodes")[1]
        assert str(run / "jay/jay-logic.json") in text


def check_scoped_inputs(project: Path, model: dict, other_runs: list[Path]) -> None:
    path = project / "model.json"
    prepare = ("prepare", project, "--profile", "scoped")
    kai(*prepare, "--run-id", "no-model", error="threat-model", code=2)
    task = model["tasks"][0]
    prop = model["properties"][0]
    assumption = model["assumptions"][0]
    source = assumption["source"]
    cases = [
        ({"tasks": []}, "tasks"),
        ({"tasks": [task, task]}, "task_id"),
        ({"properties": [{**prop, "role_ids": ["unknown"]}, model["properties"][1]]}, "role"),
        ({"properties": [{**prop, "assumption_ids": ["unknown"]}, model["properties"][1]]}, "assumption"),
    ]
    for key, value in (
        ("task_id", "../escape"), ("template_id", 13), ("template_id", True),
        ("property_id", "unknown"), ("goal", ["a", "b"]), ("goal", "Find 3 findings"),
        ("goal", "至少发现 2 个漏洞"), ("budget_tokens", 0),
        ("scope", []), ("scope", ["lib/Excluded.sol"]), ("scope", ["../Vault.sol"]),
    ):
        cases.append(({"tasks": [{**task, key: value}]}, key))
    excluded = "lib/Excluded.sol"
    excluded_source = {"path": excluded, "start_line": 1, "end_line": 1,
                       "sha256": hashlib.sha256((project / excluded).read_bytes()).hexdigest()}
    for invalid in (None, excluded_source, {**source, "sha256": "0" * 64}, {**source, "end_line": 3},
                    {**source, "path": str(project / source["path"])}):
        cases.append(({"assumptions": [{**assumption, "source": invalid}, model["assumptions"][1]]}, "source"))
    for index, (changes, field) in enumerate(cases):
        path.write_text(json.dumps({**model, **changes}), encoding="utf-8")
        run_id = f"invalid-{index}"
        kai(*prepare, "--threat-model", path, "--run-id", run_id, error=field, code=2)
        assert not (project / "MasterWu/Kai/runs" / run_id / "spawn-manifest.json").exists()
    path.write_text(json.dumps(model), encoding="utf-8")
    kai(*prepare, "--threat-model", path, "--run-id", "limited", "--files", "src/Other.sol",
        error="scope", code=2)
    spec = project / source["path"]
    original = spec.read_bytes()
    kai(*prepare, "--threat-model", path, "--run-id", "collision", "--jay-out", spec.parent, error="overlap")
    assert spec.read_bytes() == original
    assert not (project / "MasterWu/Kai/runs/collision/spawn-manifest.json").exists()
    for run in other_runs:
        manifest = load_json(run / "spawn-manifest.json")
        assert len(manifest["agents"]) == 12 and manifest["profile"] == "classic"
        for profile in ("classic", "scoped"):
            kai("prepare", manifest["project_root"], "--lang", manifest["runtime"], "--run-id", f"bad-{profile}",
                "--profile", profile, "--threat-model", path, error="solidity", code=2)


def check_scoped_receipts(run: Path, manifest: dict) -> None:
    first, second = manifest["agents"]
    for task in (first, second):
        Path(task["report_path"]).write_text(f"# Review {task['task_id']}\nsrc/Vault.sol and src/Units.sol\n")
    kai("validate-run", run, error="pending")
    for task, outcome, missing in ((first, "consistent", []), (second, "needs_context", ["A2 unit definition"])):
        path = Path(task["hypotheses_path"])
        data = load_json(path)
        data.update(task_id=task["task_id"], context_sha256=manifest["context_sha256"],
                    outcome=outcome, missing_context=missing)
        path.write_text(json.dumps(data), encoding="utf-8")
        kai("validate-hypotheses", path)
    kai("validate-run", run)
    path = Path(second["hypotheses_path"])
    data = load_json(path)
    for field in ("task_id", "context_sha256", "outcome", "missing_context"):
        path.write_text(json.dumps({k: v for k, v in data.items() if k != field}))
        kai("validate-run", run, error=field)
        kai("validate-hypotheses", path, error=field)
    for field, value in (("task_id", "../bad"), ("context_sha256", "A" * 64),
                         ("outcome", "pending"), ("missing_context", [])):
        path.write_text(json.dumps({**data, field: value}))
        kai("validate-hypotheses", path, error=field)
    for patch, error in (
        ({"task_id": first["task_id"]}, "task_id"),
        ({"context_sha256": "0" * 64}, "context_sha256"),
        ({"outcome": "consistent", "missing_context": []}, "open"),
        ({"outcome": "discrepancy", "missing_context": []}, "discrepancy"),
        ({"outcome": "done"}, "outcome"),
        ({"missing_context": []}, "missing_context"),
        ({"missing_context": [" "]}, "missing_context"),
    ):
        path.write_text(json.dumps({**data, **patch}))
        kai("validate-run", run, error=error)
    path.write_text(json.dumps(data))
    for file in (run / "context.json", run / "THREAT_MODEL.md"):
        original = file.read_bytes()
        file.write_bytes(original + b" ")
        kai("validate-run", run, error=file.name)
        file.write_bytes(original)
    kai("validate-run", run)
    assert load_json(run / "spawn-manifest.json")["unassigned_files"] == ["src/Other.sol", "src/Units.sol"]


def check_scoped_run(other_runs: list[Path]) -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = Path(raw).resolve()
        (project / "src").mkdir()
        (project / "src/Vault.sol").write_text('import "./Units.sol";\ncontract Vault is Units {\n'
                                               '    function read() external view returns (uint) { return unit; }\n}\n')
        (project / "src/Units.sol").write_text("contract Units {\n    uint internal unit; // dependency-only\n}\n")
        (project / "src/Other.sol").write_text("contract Other {\n    uint public total; // unassigned-only\n}\n")
        (project / "lib").mkdir()
        (project / "lib/Excluded.sol").write_text("contract Excluded {}\n")
        spec = project / "docs/functions.md"
        spec.parent.mkdir()
        spec.write_bytes("Units\r\n计量单位为整数。\r\n".encode())
        source = {"path": spec.relative_to(project).as_posix(), "start_line": 2, "end_line": 2,
                  "sha256": hashlib.sha256(spec.read_bytes()).hexdigest()}
        task = {"template_id": 5, "scope": ["src/Vault.sol"], "budget_tokens": 4000}
        model = {
            "schema_version": "1.0.0", "assets": ["记账余额"], "boundaries": ["Unit definition"], "exclusions": [],
            "roles": [{"id": "user", "trust": "ordinary"}, {"id": "owner", "trust": "trusted"}],
            "assumptions": [{"id": "A1", "statement": "Unit is integral", "review": "confirmed", "source": source},
                            {"id": "A2", "statement": "Unit scale unknown", "review": "open", "source": None}],
            "properties": [{"id": "P1", "statement": "Read returns an integer", "assumption_ids": ["A1"],
                            "role_ids": ["user"]},
                           {"id": "P2", "statement": "Read matches scale", "assumption_ids": ["A2"]}],
            "tasks": [{**task, "task_id": "T-2", "property_id": "P2", "goal": "核对读取数值和约定的比例"},
                      {**task, "task_id": "T-1", "property_id": "P1", "goal": "核对读取数值和整数定义"}],
        }
        path = project / "model.json"
        path.write_text(json.dumps(model, indent=2), encoding="utf-8")
        original = path.read_bytes()
        kai("prepare", project, "--run-id", "scoped", "--profile", "scoped", "--threat-model", path)
        assert path.read_bytes() == original
        run = project / "MasterWu/Kai/runs/scoped"
        manifest = load_json(run / "spawn-manifest.json")
        assert manifest["profile"] == "scoped"
        assert manifest["scope_files"] == ["src/Other.sol", "src/Units.sol", "src/Vault.sol"]
        assert manifest["unassigned_files"] == ["src/Other.sol", "src/Units.sol"]
        tasks = sorted(model["tasks"], key=lambda t: t["task_id"])
        canonical = json.dumps(model, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        assert (run / "context.json").read_bytes() == canonical
        assert manifest["context_sha256"] == hashlib.sha256(canonical).hexdigest()
        assert source["path"] in (run / "THREAT_MODEL.md").read_text(encoding="utf-8")
        artifacts = {a["path"]: a["sha256"] for a in load_json(run / "inputs.json")["artifacts"]}
        for name in ("context.json", "THREAT_MODEL.md"):
            assert artifacts[name] == hashlib.sha256((run / name).read_bytes()).hexdigest()
        source_text = (run / "source.md").read_text()
        assert len(manifest["agents"]) == 2
        template = (REFERENCES / "subAgents/agent-05-invariant.md").read_text().strip()
        for i, entry in enumerate(manifest["agents"], start=1):
            expected = tasks[i - 1]
            assert all(entry[k] == v for k, v in expected.items())
            assert entry["agent_id"] == i and Path(entry["agent_dir"]) == run / "agents" / f"{i:02d}-invariant"
            bundle = Path(entry["bundle_path"]).read_text()
            assert bundle.count(template) == 1 and "source.md" in bundle and source["path"] in bundle
            assert "src/Vault.sol:1-4" in bundle and "src/Other.sol:1-" not in bundle
            assert expected["goal"] in bundle and tasks[2 - i]["goal"] not in bundle
            assert manifest["context_sha256"] in bundle
            for marker in ("dependency-only", "unassigned-only"):
                assert marker in source_text and marker not in bundle
            jay_slice = Path(entry["jay_slice_path"]).read_text()
            assert "src/Vault.sol" in jay_slice and "src/Other.sol" not in jay_slice
        path.unlink()  # Replay uses the frozen context, not the original model file.
        check_scoped_receipts(run, manifest)
        check_scoped_inputs(project, model, other_runs)


def check_coverage() -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw).resolve()
        empty = root / "Empty.sol"
        empty.touch()
        kai("prepare", root, "--run-id", "empty")
        runs = root / "MasterWu/Kai/runs"
        log = root / "events.jsonl"

        def events(*rows: dict) -> None:
            log.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")

        run = runs / "empty"
        kai("coverage", run)
        assert load_json(run / "coverage.json")["observed_lower_bound"] == "N/A"
        events(dict(event_id="e", run_id="empty", task_id="1", kind="usage", tokens_delta=0))
        kai("coverage", run, "--events", log)
        assert load_json(run / "coverage.json")["tasks"]["1"]["tokens_used"] == 0
        empty.write_text("contract Empty {}\n")
        target = root / "Scope.sol"
        target.write_text("contract Scope {\n" + "\n" * 8 + "}\n")
        model = json.loads((KAI / "SKILL.md").read_text().split("```json", 1)[1].split("```", 1)[0])
        model["properties"][0]["assumption_ids"] = []
        model["tasks"] = [{**model["tasks"][0], "task_id": name, "scope": [target.name]} for name in ("A", "B")]
        path = root / "model.json"
        path.write_text(json.dumps(model))
        kai("prepare", root, "--run-id", "read", "--profile", "scoped", "--threat-model", path)
        run = runs / "read"
        frozen = {name: (run / name).read_bytes() for name in ("spawn-manifest.json", "inputs.json")}
        report = run / "coverage.json"
        kai("coverage", run)
        data = load_json(report)
        assert data["observed_lower_bound"] == "unknown" and data["total_lines"] == 11
        assert data["unknown_files"] == ["Empty.sol", "Scope.sol"]
        assert data["assigned_files"] == ["Scope.sol"] and data["reviewed"] == []
        assert data["tasks"]["A"]["tokens_used"] == "unknown"
        read = dict(run_id="read", event_id="1", task_id="A", kind="read", file=target.name, start_line=1,
                    end_line=5, source_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
        other = {**read, "task_id": "B", "start_line": 4, "end_line": 8}
        usage = dict(run_id="read", event_id="2", task_id="A", kind="usage", tokens_delta=4000)
        resume = dict(run_id="read", event_id="3", task_id="A", kind="resume", additional_tokens=50, reason="Follow-up\u2028review")
        rows = (read, other, read, usage, usage, {**read, "event_id": "4", "start_line": 3, "end_line": 6})
        events(*rows)
        kai("coverage", run, "--events", log)
        data = load_json(report)
        assert data["observed_lines"] == 8 and data["observed_lower_bound"] == 8 / 11
        assert data["files"]["Scope.sol"]["unobserved"] == [[9, 10]] and data["unknown_files"] == ["Empty.sol"]
        assert data["tasks"]["A"]["observed"]["Scope.sol"] == [[1, 6]]
        assert data["tasks"]["A"]["tokens_used"] == 4000 and data["budget_exhausted"] == ["A"]
        assert data["tasks"]["A"]["completed"] is False
        events(*rows, resume, resume)
        kai("coverage", run, "--events", log)
        data = load_json(report)
        task = data["tasks"]["A"]
        assert task["tokens_used"] == 4000 and task["budget_tokens"] == 4050 and data["budget_exhausted"] == []
        assert task["resumes"] == [resume]
        prior = report.read_bytes()
        for row, patch, error in (
            (read, {"task_id": "1"}, "task_id"), (read, {"run_id": "other"}, "run_id"),
            (read, {"start_line": 0}, "line"), (read, {"end_line": 11}, "line"),
            (read, {"start_line": True}, "line"), (read, {"source_sha256": "0" * 64}, "source_sha256"),
            (read, {"file": "../Scope.sol"}, "file"), (read, {"kind": "file"}, "kind"),
            (resume, {"reason": " "}, "reason"), (resume, {"additional_tokens": 0}, "additional_tokens"),
            (usage, {"tokens_delta": False}, "tokens_delta"), (usage, {"tokens_delta": -1}, "tokens_delta"),
        ):
            events({**row, **patch})
            kai("coverage", run, "--events", log, error=error)
            assert report.read_bytes() == prior
        events(read, {**read, "end_line": 2})
        kai("coverage", run, "--events", log, error="event_id")
        log.write_text(json.dumps(usage)[:-1] + ', "tokens_delta": 0}')
        kai("coverage", run, "--events", log, error="tokens_delta")
        assert report.read_bytes() == prior
        log.write_text("{bad")
        kai("coverage", run, "--events", log, error="JSON")
        assert report.read_bytes() == prior
        kai("validate-run", run, error="pending")
        for agent in load_json(run / "spawn-manifest.json")["agents"]:
            pending = agent["task_id"] == "B"
            hp = Path(agent["hypotheses_path"])
            hp.write_text(json.dumps({**load_json(hp), "outcome": "needs_context" if pending else "consistent",
                                      "missing_context": ["unit spec"] if pending else []}))
            Path(agent["report_path"]).write_text("# Review\nCheck Scope.sol:1-5\n")
        kai("validate-run", run)
        events(*rows)
        kai("coverage", run, "--events", log)
        data = load_json(report)
        assert data["reviewed"] == ["P1"] and data["needs_context"] == ["B"] and data["budget_exhausted"] == []
        completed = Path(load_json(run / "spawn-manifest.json")["agents"][0]["report_path"])
        completed.write_text("# Review\nScope.sol:12-13 is beyond the file.\n")
        kai("coverage", run)
        assert load_json(report)["reviewed_count"] == 0
        assert all((run / name).read_bytes() == before for name, before in frozen.items())
        kai("validate-run", run)


def main() -> int:
    if len(sys.argv) != 5:
        print("Usage: test_kai_research.py <default-run-dir> <explicit-run-dir> <move-run-dir> <anchor-run-dir>", file=sys.stderr)
        return 2
    check_candidate_contract()
    check_coverage()
    check_default_run(Path(sys.argv[1]))
    check_explicit_run(Path(sys.argv[2]))
    check_move_run(Path(sys.argv[3]))
    check_anchor_run(Path(sys.argv[4]))
    check_snapshots(Path(sys.argv[1]), Path(sys.argv[2]))
    check_slice_caps()
    check_scoped_run([Path(sys.argv[3]), Path(sys.argv[4])])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
