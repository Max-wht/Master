#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def hypothesis(hypothesis_id: str, title: str, claim: str, *, extra: dict | None = None) -> dict:
    item = {
        "id": hypothesis_id,
        "title": title,
        "claim": claim,
        "category": "access-control",
        "confidence": "medium",
        "evidence": [{"file": "src/Vault.sol", "start_line": 2, "end_line": 2}],
        "jay_refs": {"node_ids": [], "edge_ids": []},
        "attack_sketch": "An unprivileged caller reaches withdraw.",
        "why_might_be_real": "The cited function is external.",
        "why_might_be_false_positive": "A modifier may block the path.",
        "next_validation_steps": ["Read the modifier and write a PoC."],
    }
    if extra:
        item.update(extra)
    return item


def create_project(root: Path) -> Path:
    project = root / "project"
    (project / "src").mkdir(parents=True)
    (project / "src" / "Vault.sol").write_text(
        "pragma solidity ^0.8.20;\ncontract Vault { function withdraw() external {} }\n",
        encoding="utf-8",
    )
    (project / "foundry.toml").write_text("[profile.default]\nsrc = 'src'\n", encoding="utf-8")
    return project


def create_move_project(root: Path, profile: str) -> Path:
    project = root / f"{profile}-move-project"
    (project / "sources").mkdir(parents=True)
    if profile == "sui":
        (project / "Move.toml").write_text("[package]\nname = 'sui_fixture'\n", encoding="utf-8")
        source = "module test::vault { use sui::coin; public entry fun deposit() {} }\n"
    else:
        (project / "Move.toml").write_text("[package]\nname = 'aptos_fixture'\n[dependencies]\nAptosFramework = { local = '../aptos-framework' }\n", encoding="utf-8")
        source = "module test::vault { use aptos_framework::coin; public entry fun deposit() {} }\n"
    (project / "sources" / "vault.move").write_text(source, encoding="utf-8")
    return project


def create_anchor_project(root: Path) -> Path:
    project = root / "anchor-project"
    (project / "programs" / "vault" / "src").mkdir(parents=True)
    (project / "Anchor.toml").write_text("[programs.localnet]\nvault = 'VaUlt111111111111111111111111111111111111111'\n", encoding="utf-8")
    (project / "programs" / "vault" / "src" / "lib.rs").write_text(
        "use anchor_lang::prelude::*;\n#[program]\npub mod vault { use super::*; pub fn deposit(_ctx: Context<Deposit>) -> Result<()> { Ok(()) } }\n#[derive(Accounts)]\npub struct Deposit<'info> { pub user: Signer<'info> }\n",
        encoding="utf-8",
    )
    return project


def create_kai_run(project: Path, runtime: str = "solidity", count: int | None = None, *, snapshot: bool = True) -> Path:
    source, line = {
        "solidity": ("src/Vault.sol", 2),
        "move": ("sources/vault.move", 1),
        "anchor": ("programs/vault/src/lib.rs", 3),
    }[runtime]
    run = project / "MasterWu" / "Kai" / "runs" / "check-cole"
    agent1 = run / "agents" / "01-access-control"
    agent2 = run / "agents" / "02-trust-gap"
    agent1.mkdir(parents=True)
    agent2.mkdir(parents=True)
    (agent1 / "report.md").write_text("# done\n", encoding="utf-8")
    (agent2 / "report.md").write_text("# done\n", encoding="utf-8")

    shared = hypothesis("KAI-01-001", "Anyone can withdraw", "withdraw lacks caller validation", extra={"actor": "user"})
    duplicate = hypothesis("KAI-02-001", "Anyone can withdraw", "withdraw lacks caller validation", extra={"actor": "user"})
    unique = hypothesis(
        "KAI-02-002",
        "Admin-only sweep is design-sensitive",
        "sweep requires owner and is not ordinary-user reachable",
        extra={"seam": "trust-gap"},
    )

    groups = ([shared], [duplicate, unique]) if count is None else ([candidate(i) for i in range(1, count + 1)], [])
    for group in groups:
        for item in group:
            item["evidence"] = [{"file": source, "start_line": line, "end_line": line}]

    write_json(
        agent1 / "hypotheses.json",
        {
            "schema_version": "1.0.0",
            "run_id": "check-cole",
            "agent_id": 1,
            "agent_name": "access-control",
            "hypotheses": groups[0],
        },
    )
    write_json(
        agent2 / "hypotheses.json",
        {
            "schema_version": "1.0.0",
            "run_id": "check-cole",
            "agent_id": 2,
            "agent_name": "trust-gap",
            "hypotheses": groups[1],
        },
    )
    write_json(
        run / "spawn-manifest.json",
        {
            "schema_version": "1.0.0",
            "run_id": "check-cole",
            "runtime": runtime,
            "project_root": str(project.resolve()),
            "scope_files": [source],
            "agents": [
                {
                    "agent_id": 1,
                    "agent_name": "access-control",
                    "agent_dir": str(agent1),
                    "report_path": str(agent1 / "report.md"),
                    "hypotheses_path": str(agent1 / "hypotheses.json"),
                },
                {
                    "agent_id": 2,
                    "agent_name": "trust-gap",
                    "agent_dir": str(agent2),
                    "report_path": str(agent2 / "report.md"),
                    "hypotheses_path": str(agent2 / "hypotheses.json"),
                },
            ],
        },
    )
    if snapshot:
        add_snapshot(project.resolve(), run.resolve(), runtime, source)
    return run


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def add_snapshot(project: Path, run: Path, runtime: str, source: str) -> None:
    """Synthetic v1 input for standalone Cole checks. The pipeline suite uses real Jay and Kai."""
    path = run / "spawn-manifest.json"
    manifest = read_json(path)
    graph = run / "jay/jay-logic.json"
    write_json(graph, {
        "schema_version": "1.0.0", "generated_at": "2026-01-01T00:00:00Z", "project_root": str(project),
        "languages": [runtime], "nodes": [], "edges": [], "line_links": [],
        "stats": dict.fromkeys(("nodes", "edges", "functions", "state_vars", "guards"), 0),
    })
    artifacts = [run / "scope.txt", run / "source.md"]
    (run / "scope.txt").write_text(source + "\n")
    (run / "source.md").write_bytes((project / source).read_bytes())
    for name in ("functions.md", "line-links.tsv", "entry-flows.md", "call-graph.mmd", "storage-flow.mmd"):
        artifact = graph.with_name(name)
        artifact.write_text("Synthetic Jay output\n")
        artifacts.append(artifact)
    if runtime == "solidity":
        resolution = graph.with_name("resolution.json")
        write_json(resolution, {"schema_version": "1.0.0", "diagnostics": []})
        artifacts.append(resolution)
    (run / "jay-slices").mkdir()
    for entry in manifest["agents"]:
        directory = Path(entry["agent_dir"]).resolve()
        bundle = directory / "bundle.md"
        jay_slice = run / "jay-slices" / f"agent-{directory.name}.md"
        entry.update(title=entry["agent_name"].title(), spawn_prompt="Review the synthetic input.",
                     bundle_path=str(bundle), jay_slice_path=str(jay_slice))
        bundle.write_text("Synthetic bundle\n")
        jay_slice.write_text("Synthetic graph slice\n")
        artifacts.extend([bundle, jay_slice])
    inputs = run / "inputs.json"
    write_json(inputs, {
        "run_id": run.name, "runtime": runtime, "scope_files": [source],
        "sources": [{"path": source, "sha256": file_sha(project / source),
                     "lines": len((project / source).read_text().splitlines())}],
        "graph_sha256": file_sha(graph), "agents_sha256": digest(manifest["agents"]),
        "artifacts": [{"path": p.relative_to(run).as_posix(), "sha256": file_sha(p)} for p in sorted(artifacts)],
        "rules": [{"name": name, "sha256": hashlib.sha256(b"Synthetic rules").hexdigest()}
                  for name in ("shared-rules.md", "subAgents/agent-01-access-control.md", "subAgents/agent-02-trust-gap.md")],
    })
    manifest.update(snapshot_version=1, jay_snapshot=str(graph.parent), jay_output=str(project / "MasterWu/Jay"),
                    inputs_sha256=file_sha(inputs))
    write_json(path, manifest)


def fake_forge(root: Path, exit_code: int) -> Path:
    return fake_command(root, "forge", f"fake forge \"$@\"", exit_code)


def fake_command(root: Path, name: str, output: str, exit_code: int) -> Path:
    bin_dir = root / "bin"
    bin_dir.mkdir(exist_ok=True)
    command = bin_dir / name
    command.write_text(f"#!/usr/bin/env sh\necho {output}\nexit {exit_code}\n", encoding="utf-8")
    command.chmod(0o755)
    return bin_dir


def run_cli(script: Path, args: list[str], *, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, str(script), *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    if check and proc.returncode != 0:
        raise AssertionError(f"command failed: {proc.args}\nstdout={proc.stdout}\nstderr={proc.stderr}")
    return proc


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def digest(value: object) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def reject(script: Path, args: list, field: str, *, code: int = 1, env: dict | None = None) -> None:
    proc = run_cli(script, list(map(str, args)), check=False, env=env)
    assert proc.returncode == code and field.lower() in proc.stderr.lower(), proc
    assert "Traceback" not in proc.stderr, proc


def candidate(index: int) -> dict:
    return hypothesis(f"KAI-{index:03d}", f"Fixture {index}", f"Claim {index}")


def setup_judges(script: Path, root: Path, count: int = 1, *, skip: bool = False) -> Path:
    project = create_project(root)
    run = create_kai_run(project, count=count)
    args = [str(project), "--run", str(run)]
    env = {**os.environ, "PATH": f"{fake_forge(root, 0)}{os.pathsep}{os.environ.get('PATH', '')}"}
    run_cli(script, ["preflight", *args, *(["--skip-local-build"] if skip else [])], env=env)
    run_cli(script, ["collect", *args])
    out = project / "MasterWu/cole/runs" / run.name
    run_cli(script, ["prepare-judges", str(out / "candidates.json")])
    manifest = read_json(out / "judges/manifest.json")
    candidates = read_json(out / "candidates.json")
    del candidates["generated_at"]
    assert manifest["candidates_sha256"] == digest(candidates)
    assert manifest["verification"] == candidates["verification"]
    assert len(manifest["judges"]) == count
    for task, item in zip(manifest["judges"], candidates["candidates"]):
        assert task["candidate_sha256"] == digest(item)
    return out


def simulated_poc(manifest: dict, task: dict, result: str = "passed") -> dict:
    """Generate synthetic evidence only, without running any test command."""
    relative = f"test/MasterWuCole/{task['candidate_id']}.t.sol"
    test = Path(manifest["project_root"]) / relative
    test.parent.mkdir(parents=True, exist_ok=True)
    test.write_text("// synthetic fixture, never executed\n")
    log = Path(manifest["candidates_path"]).parent / f"{task['candidate_id']}.log"
    log.write_text(f"Simulated fixture: {result}\n")
    command = f"forge test --match-path {relative} -vvv"
    return {
        "path": relative, "test_command": command, "test_result": result, "notes": "Simulated fixture.",
        "execution": {
            "attempt_id": task["attempt_id"], "candidate_sha256": task["candidate_sha256"],
            "command": command, "test_sha256": hashlib.sha256(test.read_bytes()).hexdigest(),
            "log_path": log.name, "log_sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
            "case_count": 1, "exit_code": 0 if result == "passed" else 1,
        },
    }


def evidence_ref(path: Path, kind: str, name: str, line=1) -> dict:
    return {"kind": kind, "path": name, "sha256": file_sha(path), "start_line": line, "end_line": line}


def synthetic_assessment(manifest: dict, classification: str, condition: str, poc: dict) -> dict:
    project = Path(manifest["project_root"])
    source = evidence_ref(project / "src/Vault.sol", "source", "src/Vault.sol", 2)
    spec = project / "units.md"
    if not spec.exists():
        spec.write_text("Synthetic unit requirement.\nReview notes for classification.\n")
    basis = evidence_ref(spec, "spec", spec.name)
    security = classification in ("High", "Medium", "Low")
    invalid = classification == "Invalid" and condition == "false"
    statuses = {
        "code": "contradicted" if invalid else "observed",
        "semantics": "violated" if security else "intended",
        "reach": "trusted_only" if condition == "depend on role" else "ordinary",
        "impact": "demonstrated" if security else "gas_only" if classification == "Gas" else "none",
        "submission": "eligible" if security else "ineligible",
    }
    result = {key: {"status": status, "reason": f"Fixture review of {key}.", "refs": [source]}
              for key, status in statuses.items()}
    if security:
        result["semantics"]["refs"] = [basis]
        result["impact"].update(basis="terminal", irreversible=False)
        if "execution" in poc:
            run = Path(manifest["candidates_path"]).parent
            name = poc["execution"]["log_path"]
            result["impact"]["refs"] = [evidence_ref(run / name, "execution", name)]
    result["submission"].update(scope_ok=security, duplicate_checked=security, known_checked=security,
                                config_checked=security, duplicate_found=False, known_found=False)
    return result


def write_judge_output(path: Path, candidate_id: str, classification: str, *, condition_status: str = "true") -> None:
    manifest = read_json(path.parents[1] / "manifest.json")
    task = next(item for item in manifest["judges"] if item["candidate_id"] == candidate_id)
    binding = manifest["verification"]
    assert task["attempt_id"] == binding["attempt_id"]
    skip = binding["verification_mode"] == "logic-only"
    notes = "Skipped because --skip-local-build was used." if skip else "Source review only."
    poc = {"path": "", "test_command": "", "test_result": "not-run", "notes": notes}
    if not skip and classification == "High":
        poc = simulated_poc(manifest, task)
    assessment = synthetic_assessment(manifest, classification, condition_status, poc)
    condition = {"condition": "Core condition", "status": condition_status, "evidence": "Fixture evidence."}
    if condition_status == "false":
        condition["counterevidence"] = assessment["code"]["refs"]
    Path(task["output_markdown"]).write_text(f"# {classification} fixture review\n", encoding="utf-8")
    write_json(
        path,
        {
            "schema_version": "1.0.0",
            "candidate_id": candidate_id,
            "attempt_id": binding["attempt_id"],
            "candidate_sha256": task["candidate_sha256"],
            "classification": classification,
            "verdict": classification,
            "title": f"{classification} fixture",
            "finding_summary": f"{classification} summary.",
            "required_conditions": [condition], "assessment": assessment,
            "evidence_mode": "execution" if "execution" in poc else "source", "manual_review": True,
            "reachability": "Direct external call.",
            "code_reality": "Fixture code path exists.",
            "protocol_semantics": "Fixture semantics mismatch.",
            "impact": "Fixture impact is closed.",
            "bounty_recommendation": "Do not submit" if classification in {"Info", "Gas", "Invalid"} else "Submit bounty",
            "poc": poc,
        },
    )


def test_preflight_success(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_project(root)
        run = create_kai_run(project)
        bin_dir = fake_forge(root, 0)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        run_cli(script, ["preflight", str(project), "--run", str(run)], env=env)
        preflight = json.loads((project / "MasterWu" / "cole" / "runs" / "check-cole" / "preflight.json").read_text(encoding="utf-8"))
        assert preflight["status"] == "passed"
        assert preflight["build_command"] == "forge build"


def test_preflight_failure_writes_blocker(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_project(root)
        run = create_kai_run(project)
        bin_dir = fake_forge(root, 2)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        proc = run_cli(script, ["preflight", str(project), "--run", str(run)], env=env, check=False)
        assert proc.returncode != 0
        blocker = project / "MasterWu" / "cole" / "runs" / "check-cole" / "build-blocker.md"
        text = blocker.read_text(encoding="utf-8")
        assert "forge build" in text
        assert "fake forge build" in text
        assert not (project / "test" / "MasterWuCole").exists()


def test_preflight_skip_local_build(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_project(root)
        run = create_kai_run(project)
        bin_dir = fake_forge(root, 2)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        run_cli(script, ["preflight", str(project), "--run", str(run), "--skip-local-build"], env=env)
        out_dir = project / "MasterWu" / "cole" / "runs" / "check-cole"
        preflight = json.loads((out_dir / "preflight.json").read_text(encoding="utf-8"))
        assert preflight["status"] == "skipped-local-build"
        assert preflight["skip_local_build"] is True
        assert preflight["verification_mode"] == "logic-only"
        assert preflight["build_system"] == "skipped"
        assert preflight["build_command"] == ""
        assert not (out_dir / "build-blocker.md").exists()
        assert not (project / "test" / "MasterWuCole").exists()


def test_preflight_aptos_move_success(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_move_project(root, "aptos")
        run = create_kai_run(project, "move")
        bin_dir = fake_command(root, "aptos", 'fake aptos "$@"', 0)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        run_cli(script, ["preflight", str(project), "--run", str(run)], env=env)
        preflight = json.loads((project / "MasterWu" / "cole" / "runs" / "check-cole" / "preflight.json").read_text(encoding="utf-8"))
        assert preflight["runtime"] == "move"
        assert preflight["build_system"] == "aptos-move"
        assert preflight["build_command"] == "aptos move compile"


def test_preflight_sui_move_success(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_move_project(root, "sui")
        run = create_kai_run(project, "move")
        bin_dir = fake_command(root, "sui", 'fake sui "$@"', 0)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        run_cli(script, ["preflight", str(project), "--run", str(run)], env=env)
        preflight = json.loads((project / "MasterWu" / "cole" / "runs" / "check-cole" / "preflight.json").read_text(encoding="utf-8"))
        assert preflight["runtime"] == "move"
        assert preflight["build_system"] == "sui-move"
        assert preflight["build_command"] == "sui move build"


def test_preflight_anchor_success(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_anchor_project(root)
        run = create_kai_run(project, "anchor")
        bin_dir = fake_command(root, "anchor", 'fake anchor "$@"', 0)
        env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}
        run_cli(script, ["preflight", str(project), "--run", str(run)], env=env)
        preflight = json.loads((project / "MasterWu" / "cole" / "runs" / "check-cole" / "preflight.json").read_text(encoding="utf-8"))
        assert preflight["runtime"] == "anchor"
        assert preflight["build_system"] == "anchor"
        assert preflight["build_command"] == "anchor build"


def test_collect_writes_draft_wreport_without_old_ids(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_project(root)
        run = create_kai_run(project)
        run_cli(script, ["collect", str(project), "--run", str(run)])

        out_dir = project / "MasterWu" / "cole" / "runs" / "check-cole"
        candidates_path = out_dir / "candidates.json"
        candidates = json.loads(candidates_path.read_text(encoding="utf-8"))
        assert candidates["source_hypothesis_count"] == 3
        assert candidates["candidate_count"] == 2
        assert any(item["convergence"]["source_count"] == 2 for item in candidates["candidates"])
        assert any(item["extra_fields"] for item in candidates["candidates"])
        assert [item["id"] for item in candidates["candidates"]] == ["finding-001", "finding-002"]
        draft = (out_dir / "wreport.md").read_text(encoding="utf-8")
        assert "# WReport" in draft
        assert "## Finding 1: Anyone can withdraw" in draft
        assert "### Description" in draft
        assert "### Impact" in draft
        assert "COLE-" not in json.dumps(candidates)
        assert "COLE-" not in draft
        for item in candidates["candidates"]:
            item.pop("group_basis")
        write_json(candidates_path, candidates)
        previous = candidates_path.read_bytes()
        reject(script, ["collect", project, "--run", run], "historical candidates")
        assert previous == candidates_path.read_bytes()


def test_validate_judges_rejects_ambiguous_classification(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        out_dir = setup_judges(script, root, 1)
        manifest = json.loads((out_dir / "judges" / "manifest.json").read_text(encoding="utf-8"))
        output_json = Path(manifest["judges"][0]["output_json"])
        write_judge_output(output_json, "finding-001", "Conditional Medium")
        proc = run_cli(script, ["validate-judges", str(out_dir / "judges" / "manifest.json")], check=False)
        assert proc.returncode != 0
        assert "classification must be one of" in proc.stderr


def test_apply_judges_merges_only_exact_six_classifications(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        classifications = ["High", "Medium", "Low", "Info", "Gas", "Invalid"]
        out_dir = setup_judges(script, root, 6)
        candidates_path = out_dir / "candidates.json"
        manifest = json.loads((out_dir / "judges" / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["max_parallel"] == 6
        for entry, classification in zip(manifest["judges"], classifications):
            write_judge_output(
                Path(entry["output_json"]),
                entry["candidate_id"],
                classification,
                condition_status="false" if classification == "Invalid" else "true",
            )

        run_cli(script, ["validate-judges", str(out_dir / "judges" / "manifest.json")])
        run_cli(script, ["apply-judges", str(candidates_path)])
        results_path = out_dir / "results.json"
        run_cli(script, ["validate-results", str(results_path), "--candidates", str(candidates_path)])
        run_cli(script, ["render-report", str(results_path)])
        report = (out_dir / "wreport.md").read_text(encoding="utf-8")
        for final_id in ("[H-1]", "[M-1]", "[L-1]", "[I-1]", "[G-1]", "[Invalid-1]"):
            assert final_id in report
        assert "### Finding Summary" in report
        assert "### Required Conditions" in report
        assert "### Verdict" in report
        assert "Needs" not in report
        assert "COLE-" not in report
        results_text = results_path.read_text(encoding="utf-8")
        high = read_json(results_path)["findings"][0]
        original = read_json(Path(manifest["judges"][0]["output_json"]))["poc"]
        assert high["final_id"] == "H-1" and high["poc"] == high["judge"]["poc"] == original
        assert original["test_command"] == "forge test --match-path test/MasterWuCole/finding-001.t.sol -vvv"
        assert "test/MasterWuCole/h-1.t.sol" not in results_text
        assert original["notes"] in report
        assert original["path"] in report and original["execution"]["log_path"] in report
        assert "COLE-" not in results_text


def test_validate_judges_rejects_unproven_condition_status(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        out_dir = setup_judges(script, root, 1)
        manifest = json.loads((out_dir / "judges" / "manifest.json").read_text(encoding="utf-8"))
        write_judge_output(Path(manifest["judges"][0]["output_json"]), "finding-001", "Invalid", condition_status="Unproven")
        proc = run_cli(script, ["validate-judges", str(out_dir / "judges" / "manifest.json")], check=False)
        assert proc.returncode != 0
        assert "invalid status Unproven" in proc.stderr


def test_validate_judges_rejects_role_dependent_security_classification(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        out_dir = setup_judges(script, root, 1)
        manifest = json.loads((out_dir / "judges" / "manifest.json").read_text(encoding="utf-8"))
        write_judge_output(Path(manifest["judges"][0]["output_json"]), "finding-001", "Medium", condition_status="depend on role")
        proc = run_cli(script, ["validate-judges", str(out_dir / "judges" / "manifest.json")], check=False)
        assert proc.returncode != 0
        assert "Medium requires every condition to be true" in proc.stderr


def test_info_accepts_role_dependent_condition(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        out_dir = setup_judges(script, root, 1)
        candidates_path = out_dir / "candidates.json"
        manifest = json.loads((out_dir / "judges" / "manifest.json").read_text(encoding="utf-8"))
        write_judge_output(Path(manifest["judges"][0]["output_json"]), "finding-001", "Info", condition_status="depend on role")
        run_cli(script, ["validate-judges", str(out_dir / "judges" / "manifest.json")])
        run_cli(script, ["apply-judges", str(candidates_path)])
        report = (out_dir / "wreport.md").read_text(encoding="utf-8")
        assert "[depend on role]" in report
        assert "Unproven" not in report


def test_kai_completion_identity(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = create_project(Path(raw))
        run = create_kai_run(project)

        def invalid(field: str) -> None:
            args = [project, "--run", run]
            reject(script, ["collect", *args], field)
            reject(script, ["preflight", *args, "--skip-local-build"], field)

        report = run / "agents/01-access-control/report.md"
        report.unlink()
        invalid("report")
        for content in ("  \n", "# PENDING_KAI_AGENT_OUTPUT", "PENDING", " # TODO "):
            report.write_text(content)
            invalid("report")
        report.unlink()
        report.symlink_to(project / "foundry.toml")
        invalid("report")
        report.unlink()
        report.write_text("# done\n")
        manifest = run / "spawn-manifest.json"
        original = manifest.read_bytes()
        inputs = run / "inputs.json"
        original_inputs = inputs.read_bytes()
        for key, value in (("agent_id", 1), ("agent_id", True), ("report_path", str(report))):
            data = json.loads(original)
            data["agents"][1][key] = value
            write_json(inputs, {**json.loads(original_inputs), "agents_sha256": digest(data["agents"])})
            data["inputs_sha256"] = file_sha(inputs)
            write_json(manifest, data)
            invalid(key)
        manifest.write_bytes(original)
        inputs.write_bytes(original_inputs)

        hypotheses = report.with_name("hypotheses.json")
        original = hypotheses.read_bytes()
        data = json.loads(original)
        data["run_id"] = "other"
        write_json(hypotheses, data)
        invalid("run_id")
        for patch in ({"file": "foundry.toml"}, {"end_line": 1}, {"end_line": 3},
                      {"start_line": True}, {"start_line": "2"}, {"end_line": 2.0}):
            data = json.loads(original)
            data["hypotheses"][0]["evidence"][0].update(patch)
            write_json(hypotheses, data)
            invalid("evidence")
        hypotheses.write_bytes(original)
        reject(script, ["preflight", project, "--run", run, "--runtime", "move", "--skip-local-build"], "runtime", code=2)

    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), 0)
        run_cli(script, ["validate-judges", str(out / "judges")])
        run_cli(script, ["apply-judges", str(out / "candidates.json")])
        assert read_json(out / "results.json")["findings"] == []


def test_draft_requires_recollect(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = create_project(Path(raw))
        run = create_kai_run(project)
        args = [str(project), "--run", str(run), "--out", "custom"]
        out = project / "custom/runs" / run.name
        candidates = out / "candidates.json"
        run_cli(script, ["collect", *args])
        assert read_json(candidates)["verification"] is None
        assert "DRAFT" in (out / "wreport.md").read_text()
        reject(script, ["prepare-judges", candidates], "verification")
        run_cli(script, ["preflight", *args, "--skip-local-build"])
        reject(script, ["prepare-judges", candidates], "verification")
        assert not (out / "judges/manifest.json").exists()
        run_cli(script, ["collect", *args])
        binding = read_json(candidates)["verification"]
        assert set(binding) >= {"binding_version", "attempt_id", "kai_sha256", "preflight_sha256", "verification_mode", "runtime"}
        assert binding["binding_version"] == 1
        assert binding["preflight_sha256"] == hashlib.sha256((out / "preflight.json").read_bytes()).hexdigest()
        assert binding["verification_mode"] == "logic-only" and binding["runtime"] == "solidity"
        run_cli(script, ["prepare-judges", str(candidates)])


def test_preflight_invalidation(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        project = create_project(root)
        run = create_kai_run(project)
        pre = ["preflight", str(project), "--run", str(run)]
        out = project / "MasterWu/cole/runs" / run.name
        stamp = out / "preflight.json"
        blocker = out / "build-blocker.md"
        env = {**os.environ, "PATH": f"{fake_forge(root, 0)}{os.pathsep}{os.environ.get('PATH', '')}"}
        run_cli(script, pre, env=env)
        first = read_json(stamp)["attempt_id"]
        fake_forge(root, 1)
        reject(script, pre, "build", env=env)
        assert not stamp.exists() and blocker.exists()
        fake_forge(root, 0)
        run_cli(script, pre, env=env)
        assert first != read_json(stamp)["attempt_id"] and not blocker.exists()
        # Interrupt only this test's preflight once the fake build starts.
        with subprocess.Popen([sys.executable, str(script), *pre, "--build-command", "touch started && sleep 1"]) as proc:
            for _ in range(500):
                if (project / "started").exists() or proc.poll() is not None:
                    break
                time.sleep(0.01)
            assert (project / "started").exists() and proc.poll() is None
            proc.terminate()
        assert not stamp.exists()
        reject(script, pre, "build", code=2, env={**os.environ, "PATH": str(root / "missing")})
        assert not stamp.exists()
        reject(script, [*pre, "--build-command", "echo changed >> MasterWu/Kai/runs/check-cole/agents/01-access-control/report.md"], "kai")
        assert not stamp.exists()
        run_cli(script, pre, env=env)
        next(run.glob("agents/*/report.md")).unlink()
        reject(script, pre, "report", env=env)
        assert not stamp.exists()


def test_logic_only_matrix(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), skip=True)
        manifest = out / "judges/manifest.json"
        item = read_json(manifest)["judges"][0]
        path = Path(item["output_json"])
        write_judge_output(path, item["candidate_id"], "Info")
        good = path.read_bytes()
        for key, value in (("path", "test.t.sol"), ("test_result", "passed"), ("test_command", "fake"),
                           ("bounty_recommendation", "Submit bounty"), ("notes", ""), ("execution", {})):
            judge = json.loads(good)
            target = judge if key == "bounty_recommendation" else judge["poc"]
            target[key] = value
            write_json(path, judge)
            reject(script, ["validate-judges", manifest], "poc" if target is judge["poc"] else key)
        path.write_bytes(good)
        run_cli(script, ["apply-judges", str(out / "candidates.json")])
        assert "local build skipped; PoC validation not performed" in (out / "wreport.md").read_text()
        assert not (Path(read_json(manifest)["project_root"]) / "test").exists()


def test_execution_evidence(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), 2)
        candidates, results, report = out / "candidates.json", out / "results.json", out / "wreport.md"
        manifest_path = out / "judges/manifest.json"
        manifest = read_json(manifest_path)
        task, other = manifest["judges"]
        path = Path(task["output_json"])
        write_judge_output(path, task["candidate_id"], "High")
        write_judge_output(Path(other["output_json"]), other["candidate_id"], "Info")
        run_cli(script, ["apply-judges", str(candidates)])
        original = results.read_bytes(), report.read_bytes()
        good = path.read_bytes()
        poc = json.loads(good)["poc"]

        def reject_evidence(field: str) -> None:
            for args in (["validate-judges", manifest_path], ["apply-judges", candidates],
                         ["validate-results", results], ["validate-results", results, "--candidates", candidates],
                         ["render-report", results]):
                reject(script, args, field)
            assert original == (results.read_bytes(), report.read_bytes())

        test = Path(manifest["project_root"]) / poc["path"]
        log = out / poc["execution"]["log_path"]
        saved = test.read_bytes()
        test.unlink()
        reject_evidence("path")
        test.write_text("changed")
        reject_evidence("test_sha256")
        test.write_bytes(saved)
        saved = log.read_bytes()
        log.write_text("changed")
        reject_evidence("log_sha256")
        log.write_bytes(saved)
        for key, value in (("case_count", 0), ("case_count", True), ("exit_code", 1), ("exit_code", False),
                           ("candidate_sha256", other["candidate_sha256"]), ("attempt_id", "0" * 32),
                           ("command", "other"), ("log_path", str(test))):
            judge = json.loads(good)
            judge["poc"]["execution"][key] = value
            write_json(path, judge)
            reject_evidence(key)
        judge = json.loads(good)
        del judge["poc"]["execution"]
        write_json(path, judge)
        reject_evidence("execution")
        path.write_bytes(good)
        other_path = Path(other["output_json"])
        info = read_json(other_path)
        info["poc"] = simulated_poc(manifest, other, "failed")
        write_json(other_path, info)
        run_cli(script, ["apply-judges", str(candidates)])
        assert read_json(results)["findings"][1]["poc"] == info["poc"]
        info["poc"]["execution"]["exit_code"] = 0
        write_json(other_path, info)
        reject(script, ["validate-judges", manifest_path], "exit_code")


def test_judge_bijection(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        out = setup_judges(script, root, 2)
        manifest = out / "judges/manifest.json"
        candidates = out / "candidates.json"
        original = manifest.read_bytes()
        entries = read_json(manifest)["judges"]
        for task in entries:
            write_judge_output(Path(task["output_json"]), task["candidate_id"], "Info")
        for changed in (entries[:-1], [*entries, {**entries[0], "candidate_id": "finding-003"}], [entries[0]] * 2):
            write_json(manifest, {**json.loads(original), "judges": changed})
            reject(script, ["validate-judges", manifest], "judge")
        manifest.write_bytes(original)
        other = setup_judges(script, root / "other")
        other_task = read_json(other / "judges/manifest.json")["judges"][0]
        other_path = Path(other_task["output_json"])
        write_judge_output(other_path, other_task["candidate_id"], "Info")
        path = Path(entries[0]["output_json"])
        saved = path.read_bytes()
        path.write_bytes(other_path.read_bytes())
        reject(script, ["validate-judges", manifest], "attempt_id")
        path.write_bytes(saved)
        saved_candidates = candidates.read_bytes()
        payload = read_json(candidates)
        payload["candidates"][0]["claim"] = "rewritten"
        write_json(candidates, payload)
        reject(script, ["apply-judges", candidates], "candidate")
        candidates.write_bytes(saved_candidates)
        data = read_json(out / "preflight.json")
        args = [data["project_root"], "--run", data["kai_run"]]
        run_cli(script, ["preflight", *args, "--build-command", "true"])
        run_cli(script, ["collect", *args])
        run_cli(script, ["prepare-judges", str(candidates)])
        reject(script, ["validate-judges", manifest], "attempt_id")


def test_publish_parity(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        out = setup_judges(script, root, 6)
        candidates = out / "candidates.json"
        judges = root / "review"
        run_cli(script, ["prepare-judges", str(candidates), "--out", str(judges)])
        for task, classification in zip(read_json(judges / "manifest.json")["judges"],
                                        ("High", "Medium", "Low", "Info", "Gas", "Invalid")):
            write_judge_output(Path(task["output_json"]), task["candidate_id"], classification,
                               condition_status="false" if classification == "Invalid" else "true")
        results, report = root / "final.json", root / "review.md"
        run_cli(script, ["apply-judges", str(candidates), "--manifest", str(judges),
                         "--results-out", str(results), "--report-out", str(report)])
        run_cli(script, ["validate-results", str(results)])
        run_cli(script, ["render-report", str(results), "--out", str(report), "--candidates", str(candidates)])
        expected = report.read_bytes()
        valid = results.read_bytes()
        assert hashlib.sha256(valid).hexdigest().encode() in expected
        for key in ("candidate_id", "classification", "poc", "evidence", "source_hypotheses", "title", "final_id"):
            data = json.loads(valid)
            finding = data["findings"][0]
            if key == "poc":
                finding["judge"]["poc"]["notes"] = "changed"
            elif key == "evidence":
                finding[key][0]["start_line"] = 1
            elif key == "source_hypotheses":
                finding[key][0]["agent_id"] = 42
            else:
                finding[key] = {"candidate_id": "finding-999", "classification": "Low", "title": "changed", "final_id": "H-9"}[key]
            write_json(results, data)
            reject(script, ["validate-results", results], key)
            reject(script, ["render-report", results, "--out", report], key)
            assert report.read_bytes() == expected
        results.write_bytes(valid)
        reject(script, ["render-report", results, "--out", candidates], "output")
        assert results.read_bytes() == valid and report.read_bytes() == expected
        reject(script, ["apply-judges", candidates, "--manifest", judges,
                        "--results-out", results, "--report-out", root / "FINAL.json"], "output")
        bundle = Path(task["bundle_path"])
        original = bundle.read_bytes()
        bundle.write_text("wrong")
        reject(script, ["validate-results", results], "bundle")
        bundle.write_bytes(original)
        pre = read_json(out / "preflight.json")
        args = [pre["project_root"], "--run", pre["kai_run"]]
        previous = candidates.read_bytes()
        run_cli(script, ["preflight", *args, "--skip-local-build"])
        reject(script, ["collect", *args], "candidate")
        assert previous == candidates.read_bytes()

    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), 0)
        candidates, report = out / "candidates.json", out / "wreport.md"
        run_cli(script, ["apply-judges", str(candidates)])
        original = (candidates.read_bytes(), report.read_bytes())
        pre = read_json(out / "preflight.json")
        args = [pre["project_root"], "--run", pre["kai_run"]]
        run_cli(script, ["collect", *args])
        assert "DRAFT" in (out / "draft.md").read_text()
        run_cli(script, ["preflight", *args, "--skip-local-build"])
        reject(script, ["collect", *args], "candidate")
        assert original == (candidates.read_bytes(), report.read_bytes())


def test_legacy_kai_draft_only(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = create_project(Path(raw))
        run = create_kai_run(project, snapshot=False)
        path = run / "spawn-manifest.json"
        manifest = read_json(path)
        args = [str(project), "--run", str(run)]
        reject(script, ["preflight", *args, "--skip-local-build"], "snapshot")
        run_cli(script, ["collect", *args])
        out = project / "MasterWu/cole/runs" / run.name
        assert read_json(out / "candidates.json")["verification"] is None
        draft = (out / "wreport.md").read_text()
        assert "DRAFT" in draft and "snapshot" in draft.lower()
        reject(script, ["prepare-judges", out / "candidates.json"], "verification")
        for key in ("project_root", "scope_files"):
            write_json(path, {k: v for k, v in manifest.items() if k != key})
            reject(script, ["collect", *args], key)


def test_legacy_structure_only(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        results = root / "legacy.json"
        write_json(results, {"schema_version": "1.0.0", "run_id": "legacy", "findings": []})
        original = results.read_bytes()
        proc = run_cli(script, ["validate-results", str(results), "--structure-only"])
        assert "STRUCTURE ONLY / NOT REVERIFIED" in proc.stdout
        for command in ("validate-results", "render-report"):
            reject(script, [command, results], "verification")
        assert results.read_bytes() == original and list(root.iterdir()) == [results]


def test_scoped_receipts(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = create_project(Path(raw)).resolve()
        run = create_kai_run(project, count=0)
        manifest = read_json(run / "spawn-manifest.json")
        inputs = read_json(run / "inputs.json")
        for field, value in (("tasks_ignored", True), ("unassigned_files", ["src/Vault.sol"])):
            write_json(run / "spawn-manifest.json", {**manifest, field: value})
            reject(script, ["collect", project, "--run", run], field)
        write_json(run / "spawn-manifest.json", manifest)
        model = {"schema_version": "1.0.0", "assets": ["balance"], "roles": [{"id": "user", "trust": "ordinary"}],
                 "boundaries": [], "exclusions": [], "assumptions": [],
                 "properties": [{"id": "P", "statement": "Check units", "assumption_ids": []}], "tasks": []}
        for agent in manifest["agents"]:
            task = {"task_id": f"T{agent['agent_id']}", "template_id": agent["agent_id"], "property_id": "P",
                    "scope": manifest["scope_files"], "goal": "Compare units", "budget_tokens": 4000}
            model["tasks"].append(task)
            agent.update(task)
        (run / "context.json").write_text(json.dumps(model, sort_keys=True, separators=(",", ":")))
        (run / "THREAT_MODEL.md").write_text("# Synthetic accounting review")
        for name in ("context.json", "THREAT_MODEL.md"):
            inputs["artifacts"].append({"path": name, "sha256": file_sha(run / name)})
        inputs["artifacts"].sort(key=lambda item: item["path"])
        checksum = file_sha(run / "context.json")
        inputs.update(profile="scoped", context_sha256=checksum, agents_sha256=digest(manifest["agents"]))
        write_json(run / "inputs.json", inputs)
        manifest.update(profile="scoped", context_sha256=checksum, inputs_sha256=file_sha(run / "inputs.json"),
                        unassigned_files=[])
        write_json(run / "spawn-manifest.json", manifest)
        for task in manifest["agents"]:
            path = Path(task["hypotheses_path"])
            write_json(path, {**read_json(path), "task_id": task["task_id"], "context_sha256": checksum,
                              "outcome": "needs_context", "missing_context": ["Unit definition"]})
        args = [str(project), "--run", str(run)]
        valid = read_json(path)
        for field, bad in (("task_id", "T1"), ("context_sha256", "x"), ("missing_context", [])):
            write_json(path, {**valid, field: bad})
            reject(script, ["collect", *args], field)
        write_json(path, valid)
        run_cli(script, ["preflight", *args, "--skip-local-build"])
        run_cli(script, ["collect", *args])
        out = project / "MasterWu/cole/runs" / run.name
        reject(script, ["prepare-judges", out / "candidates.json"], "needs_context")
        assert not (out / "results.json").exists()


def test_candidate_contract(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        project = create_project(Path(raw))
        source = Path(__file__).parent / "fixtures/solidity/src/Vault.sol"
        (project / "src/Vault.sol").write_bytes(source.read_bytes())
        run = create_kai_run(project, count=1)
        path = run / "agents/01-access-control/hypotheses.json"
        data = read_json(path)
        item = data["hypotheses"][0]
        item.update(
            id="KAI-01-001", title="Deposit accounting unit needs a reference",
            claim="The credited amount uses the input unit. Check the documented balance unit.",
            category="accounting", confidence="low", proof="Synthetic source note",
            evidence=[{"file": "src/Vault.sol", "start_line": 24, "end_line": 28}],
            attack_sketch="A deposit records an amount and emits the same number.",
            why_might_be_real="The balance update uses the amount directly.",
            why_might_be_false_positive="The units may intentionally coincide.",
            next_validation_steps=["Compare the project unit specification with the balance entry."],
        )

        def check(payload: dict, field: str = "") -> None:
            write_json(path, payload)
            args = ["collect", str(project), "--run", str(run)]
            if field:
                reject(script, args, field)
            else:
                run_cli(script, args)

        check(data)
        check({**data, "hypotheses": []})
        check({**data, "outcome": "needs_context", "missing_context": ["spec"]}, "classic")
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


def test_candidate_grouping(script: Path) -> None:
    import runpy
    cole = runpy.run_path(str(script))
    normalize, group = cole["normalize_hypothesis"], cole["dedupe_candidates"]
    agent = {"agent_id": 1, "agent_name": "first", "hypotheses_path": "one.json",
             "context_origin": {"property_id": "P", "assumption_ids": ["A"]}}
    other = {**agent, "agent_id": 2, "agent_name": "second", "hypotheses_path": "two.json"}
    left = hypothesis("one", "第一项", "记录  10 元", extra={"actor": "user", "prerequisites": ["Ready"],
                      "consequence": "Note", "counterevidence": ["A"], "detail": {"unit": "Café"}})
    right = {**left, "id": "two", "claim": " 记录 10 元 ", "confidence": "high",
             "why_might_be_false_positive": "Second note", "counterevidence": ["B", "A"],
             "detail": {"unit": "Cafe\u0301"}}
    first, second = normalize(agent, left), normalize(other, right)
    different = normalize(other, {**left, "id": "three", "title": "第二项", "claim": "按日记账"})
    assert len(group([normalize(agent, {**left, "claim": "按次记账"}), different])) == 2
    assert len(group([first, different])) == 2
    values = [first, second, different]
    combined = group(values)
    assert len(combined) == 2 and combined == group(values[::-1])
    merged = next(row for row in combined if row["convergence"]["source_count"] == 2)
    assert merged["claim"] == right["claim"] and merged["counterevidence"] == ["A", "B"]
    assert [row["extra"]["counterevidence"] for row in merged["source_hypotheses"]] == [["A"], ["B", "A"]]
    assert merged["group_basis"] and merged["dedupe_key"] == digest(merged["group_basis"])[:16]
    assert sorted(s["hypothesis_id"] for row in combined for s in row["source_hypotheses"]) == ["one", "three", "two"]
    for key, value in (("actor", "admin"), ("role", "trusted"), ("consequence", "Other"), ("prerequisites", []),
                       ("claim", "记录 10 元。"), ("claim", "记录 11 元"), ("detail", {"unit": "café"}),
                       ("claim", "第二项"), ("evidence", [{**left["evidence"][0], "end_line": 3}])):
        candidate_copy = normalize(other, {**left, key: value})
        candidate_copy["dedupe_key"] = first["dedupe_key"]  # A display-key collision cannot establish equality.
        assert len(group([first, candidate_copy])) == 2, key
    for field in ("actor", "prerequisites", "detail"):
        assert len(group([first, normalize(other, {k: v for k, v in left.items() if k != field})])) == 2
    assert len(group([first, normalize({**other, "context_origin": {"property_id": "P", "assumption_ids": ["B"]}},
                                       right)])) == 2
    role_a = normalize({**agent, "context_origin": {"role_ids": ["owner"]}}, left)
    role_b = normalize({**other, "context_origin": {"role_ids": ["member"]}}, right)
    assert len(group([role_a, role_b])) == 2
    ranges = [*left["evidence"], {"file": "src/Z.sol", "start_line": 1, "end_line": 3}]
    assert len(group([normalize(agent, {**left, "evidence": ranges}),
                      normalize(other, {**right, "evidence": ranges[::-1]})])) == 1
    draft = cole["render_draft_wreport"]({"candidates": [merged]})
    assert "Impact is not yet verified" in draft and draft.index("Next validation steps") < draft.index("### Impact")
    for note in (left["why_might_be_real"], left["next_validation_steps"][0]):
        assert note in draft and note not in draft.split("### Impact")[1]

    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), 2)
        judges = out / "judges"
        a, b = read_json(judges / "manifest.json")["judges"]
        for item in (a, b):
            write_judge_output(Path(item["output_json"]), item["candidate_id"], "Info")
        path = Path(a["output_json"])
        record = read_json(path)
        for ids, reason in (([], "why"), ([a["candidate_id"]], "why"), (["finding-099"], "why"),
                            ([b["candidate_id"]] * 2, "why"), ([b["candidate_id"]], " ")):
            write_json(path, {**record, "related_candidate_ids": ids, "relation_reason": reason})
            reject(script, ["validate-judges", judges], "relat")
        write_json(path, {**record, "related_candidate_ids": [b["candidate_id"]], "relation_reason": "Same section"})
        run_cli(script, ["apply-judges", str(out / "candidates.json")])
        assert len(read_json(out / "results.json")["findings"]) == 2
        saved = out / "candidates.json"
        legacy = read_json(saved)
        for item in legacy["candidates"]:
            item.pop("group_basis")
        write_json(saved, legacy)
        previous = saved.read_bytes()
        reject(script, ["collect", legacy["project_root"], "--run", legacy["kai_run"]], "conflict")
        assert saved.read_bytes() == previous


def test_five_layers(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw))
        manifest = out / "judges/manifest.json"
        entry = read_json(manifest)["judges"][0]
        path = Path(entry["output_json"])
        write_judge_output(path, entry["candidate_id"], "High")
        original = read_json(path)
        args = ["validate-judges", manifest]
        write_json(path, {k: v for k, v in original.items() if k != "assessment"})
        reject(script, args, "assessment")
        for layer, field, value in (
            ("code", "status", "contradicted"), ("code", "refs", []), ("semantics", "status", "intended"),
            ("semantics", "reason", " "), ("semantics", "refs", original["assessment"]["code"]["refs"]),
            ("reach", "status", "trusted_only"), ("reach", "status", "blocked"),
            ("impact", "status", "none"), ("impact", "basis", "revert"), ("impact", "basis", "intermediate"),
            ("impact", "irreversible", True), ("submission", "duplicate_checked", False),
            ("submission", "config_checked", 1), ("submission", "known_found", True),
            ("submission", "scope_ok", False), ("submission", "duplicate_found", True),
        ):
            row = json.loads(json.dumps(original))
            row["assessment"][layer][field] = value
            write_json(path, row)
            reject(script, args, layer)
        for field, value in (("sha256", "0" * 64), ("path", "../src/Vault.sol"), ("start_line", True),
                             ("end_line", 3), ("kind", "graph")):
            row = json.loads(json.dumps(original))
            row["assessment"]["code"]["refs"][0][field] = value
            write_json(path, row)
            reject(script, args, "code")
        row = json.loads(json.dumps(original))
        impact = row["assessment"]["impact"]
        impact.update(irreversible=True, recovery_review={"status": "recoverable", "reason": "Restore available.",
                                                         "refs": row["assessment"]["code"]["refs"]})
        write_json(path, row)
        reject(script, args, "recovery_review")
        impact["recovery_review"]["status"] = "ruled_out"
        src = Path(read_json(manifest)["project_root"]) / "src/Vault.sol"
        historical_ref = evidence_ref(src, "source", "src/Vault.sol")
        impact["recovery_review"]["refs"] = [historical_ref]
        write_json(path, row)
        run_cli(script, args)
        for field, value in (("duplicate_found", True), ("scope_ok", False), ("known_found", True),
                             ("known_checked", False), ("config_checked", False)):
            row = json.loads(json.dumps(original))
            row["assessment"]["submission"].update(status="ineligible", **{field: value})
            write_json(path, row)
            reject(script, args, "submission")
            row["bounty_recommendation"] = "Do not submit"
            write_json(path, row)
            run_cli(script, args)
        write_json(path, original)
        run_cli(script, ["apply-judges", out / "candidates.json"])
        results, report = out / "results.json", out / "wreport.md"
        saved = (results.read_bytes(), report.read_bytes())
        spec = Path(read_json(manifest)["project_root"]) / "units.md"
        original_spec = spec.read_bytes()
        spec.write_text("Changed after review.\n")
        reject(script, ["render-report", results], "spec")
        forged = json.loads(json.dumps(original))
        forged["assessment"]["semantics"]["refs"][0]["sha256"] = file_sha(spec)
        write_json(path, forged)
        reject(script, args, "spec")
        assert saved == (results.read_bytes(), report.read_bytes())
        spec.write_bytes(original_spec)
        changed = {**original, "classification": "Medium", "verdict": "Medium"}
        write_json(path, changed)
        reject(script, args, "reclassification")
        changed["reclassification"] = {"previous_classification": "High", "reason": "More specific reference.",
                                       "refs": original["assessment"]["semantics"]["refs"]}
        write_json(path, changed)
        reject(script, args, "reclassification")
        alias = json.loads(json.dumps(changed))
        alias["poc"]["execution"]["log_path"] = "./" + alias["poc"]["execution"]["log_path"]
        alias["assessment"]["impact"]["refs"][0]["path"] = alias["poc"]["execution"]["log_path"]
        alias["reclassification"]["refs"] = alias["assessment"]["impact"]["refs"]
        write_json(path, alias)
        reject(script, args, "execution path")
        changed["reclassification"]["refs"] = [historical_ref]
        write_json(path, changed)
        reject(script, args, "reclassification")
        changed["reclassification"]["refs"] = [evidence_ref(spec, "spec", spec.name, 2)]
        write_json(path, changed)
        run_cli(script, args)
        run_cli(script, ["apply-judges", out / "candidates.json"])
        run_cli(script, ["validate-results", results])
        assert read_json(results)["findings"][0]["final_id"] == "M-1"
        alternate = out / "other-review"
        run_cli(script, ["prepare-judges", out / "candidates.json", "--out", alternate])
        entry = read_json(alternate / "manifest.json")["judges"][0]
        write_judge_output(Path(entry["output_json"]), entry["candidate_id"], "Info")
        reject(script, ["validate-judges", alternate], "reclassification")

    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), skip=True)
        manifest = out / "judges/manifest.json"
        entry = read_json(manifest)["judges"][0]
        path = Path(entry["output_json"])
        args = ["validate-judges", manifest]
        write_judge_output(path, entry["candidate_id"], "Invalid", condition_status="false")
        row = read_json(path)
        refs = row["required_conditions"][0].pop("counterevidence")
        write_json(path, row)
        reject(script, args, "counterevidence")
        row["required_conditions"][0]["counterevidence"] = refs
        for key in ("semantics", "reach", "impact"):
            row["assessment"][key].update(status="not_applicable", reason="Code contradicts the premise.", refs=refs)
        for field, value in (("evidence_mode", "execution"), ("manual_review", False)):
            write_json(path, {**row, field: value})
            reject(script, args, field)
        write_json(path, row)
        run_cli(script, ["apply-judges", out / "candidates.json"])
        assert read_json(out / "results.json")["findings"][0]["classification"] == "Invalid"


def test_documented_judge(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw))
        manifest = read_json(out / "judges/manifest.json")
        task = manifest["judges"][0]
        doc = (script.resolve().parents[1] / "references/report-format.md").read_text()
        example = doc.split("```json", 1)[1].split("```", 1)[0]
        for field in ("attempt_id", "candidate_sha256"):
            example = example.replace("<" + field + ">", task[field])
        write_json(Path(task["output_json"]), json.loads(example.replace("<source_sha256>",
                   file_sha(Path(manifest["project_root"]) / "src/Vault.sol"))))
        Path(task["output_markdown"]).write_text("# Documented synthetic review")
        run_cli(script, ["validate-judges", out / "judges"])
        run_cli(script, ["apply-judges", out / "candidates.json"])
        report = (out / "wreport.md").read_text()
        for name in ("observed", "intended", "ordinary", "none", "ineligible"):
            assert f"**{name}**" in report
        assert "src/Vault.sol:2-2" in report and "duplicate_checked=False" in report
        legacy = read_json(out / "results.json")
        legacy.pop("verification")
        legacy["findings"][0]["judge"].pop("assessment")
        archive = out / "archive.json"
        write_json(archive, legacy)
        run_cli(script, ["validate-results", archive, "--structure-only"])
        reject(script, ["render-report", archive], "verification")


def test_review_generations(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw))
        base, alternate = out / "judges", out / "revised"
        results, candidates = out / "results.json", out / "candidates.json"
        path = Path(read_json(base / "manifest.json")["judges"][0]["output_json"])
        write_judge_output(path, "finding-001", "Info")
        run_cli(script, ["apply-judges", candidates])
        original = (out / "wreport.md").read_bytes()
        run_cli(script, ["prepare-judges", candidates, "--out", alternate])
        reject(script, ["validate-judges", alternate], "missing")
        for command in ("validate-results", "render-report"):
            reject(script, [command, results], "manifest")
        assert original == (out / "wreport.md").read_bytes()
        updated = Path(read_json(alternate / "manifest.json")["judges"][0]["output_json"])
        write_judge_output(updated, "finding-001", "Medium")
        row = read_json(updated)
        row["reclassification"] = {"previous_classification": "Info", "reason": "New project requirement.",
                                   "refs": row["assessment"]["semantics"]["refs"]}
        write_json(updated, row)
        run_cli(script, ["apply-judges", candidates, "--manifest", alternate, "--results-out", out / "new.json"])
        current = (out / "wreport.md").read_bytes()
        assert current != original and b"[M-1]" in current
        reject(script, ["render-report", results], "manifest")
        assert current == (out / "wreport.md").read_bytes()
        run_cli(script, ["validate-results", out / "new.json"])

    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw))
        manifest = out / "judges/manifest.json"
        path = Path(read_json(manifest)["judges"][0]["output_json"])
        write_judge_output(path, "finding-001", "Info")
        run_cli(script, ["apply-judges", out / "candidates.json"])
        manifest.unlink()
        run_cli(script, ["prepare-judges", out / "candidates.json"])
        write_judge_output(path, "finding-001", "Medium")
        reject(script, ["apply-judges", out / "candidates.json"], "reclassification")


def test_revision_logs(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw))
        manifest = out / "judges/manifest.json"
        task = read_json(manifest)["judges"][0]
        path = Path(task["output_json"])
        write_judge_output(path, task["candidate_id"], "Info")
        run_cli(script, ["validate-judges", manifest])
        for previous, label in (("Info", "Medium"), ("Medium", "High")):
            write_judge_output(path, task["candidate_id"], "High")
            row = read_json(path)
            log = out / f"{label}.log"
            log.write_text(f"Synthetic {label} terminal review.\n")
            row["poc"]["execution"].update(log_path=log.name, log_sha256=file_sha(log))
            evidence = evidence_ref(log, "execution", log.name)
            row["assessment"]["impact"]["refs"] = [evidence]
            row.update(classification=label, verdict=label, reclassification={
                "previous_classification": previous, "refs": [evidence], "reason": f"Reviewed {log.name}"})
            write_json(path, row)
            run_cli(script, ["validate-judges", manifest])
        run_cli(script, ["apply-judges", out / "candidates.json"])
        (out / "Medium.log").write_text("Changed record")
        reject(script, ["render-report", out / "results.json"], "sha256")


def test_review_queue(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), 2)
        manifest, candidates = out / "judges/manifest.json", out / "candidates.json"
        items = read_json(manifest)["judges"]
        a, b = (Path(item["output_json"]) for item in items)
        write_judge_output(a, items[0]["candidate_id"], "Info")
        original = a.read_bytes()
        queue = out / "review-queue.json"
        args = ["validate-judges", manifest]
        reject(script, args, "missing")
        assert read_json(queue)["pending"][0]["candidate_id"] == items[1]["candidate_id"]
        gap = {k: items[1][k] for k in ("attempt_id", "candidate_id", "candidate_sha256")}
        gap.update(layer="impact", materials=["End state"], reason="Only intermediate state recorded.")
        missing = b.with_name("missing.json")
        for key, bad in (("attempt_id", "invalid"), ("layer", "unknown"), ("reason", " "), ("materials", [])):
            write_json(missing, {**gap, key: bad})
            reject(script, args, key)
        write_json(missing, gap)
        reject(script, ["apply-judges", candidates], "missing")
        assert read_json(queue)["pending"] == [gap] and not (out / "results.json").exists()
        write_judge_output(b, items[1]["candidate_id"], "Info")
        reject(script, args, "missing")
        missing.unlink()
        run_cli(script, ["apply-judges", candidates])
        assert read_json(queue)["pending"] == [] and a.read_bytes() == original
        assert len(read_json(out / "results.json")["findings"]) == 2


def test_export_finding(script: Path) -> None:
    with tempfile.TemporaryDirectory() as raw:
        out = setup_judges(script, Path(raw), 3)
        manifest = read_json(out / "judges/manifest.json")
        results, candidates, report = out / "results.json", out / "candidates.json", out / "wreport.md"
        for entry, label in zip(manifest["judges"], ("High", "Info", "Medium")):
            path = Path(entry["output_json"])
            write_judge_output(path, entry["candidate_id"], label)
            write_json(path, {**read_json(path), "root": "Unit mismatch", "effect": "Incorrect total",
                              "mitigation": "Use a consistent unit."})
        path = Path(manifest["judges"][0]["output_json"])
        record = read_json(path)
        apply = ["apply-judges", candidates]
        run_cli(script, apply)
        target = out / "delivery/H-1.md"
        export = ["export-finding", results, "--id", "H-1", "--out"]
        files = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
        run_cli(script, [*export, target])
        content = target.read_text()
        assert [line for line in content.splitlines() if line.startswith("#")] == [
            "### [H-1] High fixture (Unit mismatch + Incorrect total)",
            "#### Description", "#### Impact", "#### Proof of Concepts", "#### Recommended mitigation"]
        assert "Info fixture" not in content and "Medium fixture" not in content
        for key in ("code_reality", "protocol_semantics", "impact", "mitigation"):
            assert record[key] in content
        for value in (record["poc"]["path"], record["poc"]["test_command"], "passed",
                      record["poc"]["execution"]["log_path"], record["poc"]["execution"]["log_sha256"]):
            assert value in content
        assert all(p.read_bytes() == before for p, before in files.items())
        assert len([line for line in report.read_text().splitlines() if line.startswith("### ")]) == 24
        for existing in (target, results, candidates, report, path, path.with_name("missing.json")):
            reject(script, [*export, existing], "output")
        for reserved in (path.with_name("missing.json"), out / "draft.md"):
            reject(script, [*export, reserved / "finding.md"], "output")
            assert not reserved.exists()
        assert not path.with_name("missing.json").exists()
        assert target.read_text() == content and all(p.read_bytes() == before for p, before in files.items())
        failed = out / "reject.md"
        symlink = out / "link.md"
        symlink.symlink_to(failed)
        reject(script, [*export, symlink], "output")
        for requested, error in (("H-9", "final_id"), ("[H-1]", "final_id"), ("I-1", "Submit bounty"),
                                 ("M-1", "passed")):
            reject(script, ["export-finding", results, "--id", requested, "--out", failed], error)
            assert not failed.exists()
        markup = "A note.\n---\nMore.\n===\n### Extra\n   ~~~\n```\n<!--"
        write_json(path, {**record, "code_reality": markup})
        run_cli(script, apply)
        marked = out / "notes.md"
        run_cli(script, [*export, marked])
        for marker in ("---", "===", "### Extra", "~~~", "```", "<!--"):
            assert "\\" + marker in marked.read_text()
        assert all(line.lstrip().startswith(chr(92)) for line in marked.read_text().splitlines()
                   if line.lstrip().lstrip(chr(92)) in {"---", "===", "### Extra", "~~~", "```", "<!--"})
        for field in ("mitigation", "root", "effect"):
            write_json(path, {**record, field: " "})
            run_cli(script, apply)
            reject(script, [*export, failed], field)
            assert not failed.exists()
        write_json(path, {**record, "bounty_recommendation": "Do not submit"})
        run_cli(script, apply)
        reject(script, [*export, failed], "Submit bounty")
        write_json(path, record)
        run_cli(script, apply)
        log = out / record["poc"]["execution"]["log_path"]
        before = log.read_bytes()
        log.write_text("stale log")
        reject(script, [*export, failed], "log_sha256")
        log.write_bytes(before)
        path.unlink()
        binding = {k: record[k] for k in ("candidate_id", "attempt_id", "candidate_sha256")}
        write_json(path.with_name("missing.json"), {**binding, "layer": "impact", "materials": ["Review log"],
                                                  "reason": "Recheck terminal outcome."})
        reject(script, [*export, failed], "missing")
        archive = out / "old.json"
        write_json(archive, {"schema_version": "1.0.0", "run_id": "old", "findings": []})
        reject(script, ["export-finding", archive, "--id", "H-1", "--out", failed], "verification")
        assert not failed.exists() and target.read_text() == content


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: test_cole_varify.py <cole_varify.py>", file=sys.stderr)
        return 2
    script = Path(sys.argv[1])
    test_export_finding(script)
    test_documented_judge(script)
    test_five_layers(script)
    test_review_generations(script)
    test_revision_logs(script)
    test_review_queue(script)
    test_candidate_grouping(script)
    test_scoped_receipts(script)
    test_candidate_contract(script)
    test_kai_completion_identity(script)
    test_draft_requires_recollect(script)
    test_preflight_invalidation(script)
    test_logic_only_matrix(script)
    test_execution_evidence(script)
    test_judge_bijection(script)
    test_publish_parity(script)
    test_legacy_structure_only(script)
    test_legacy_kai_draft_only(script)
    test_preflight_success(script)
    test_preflight_failure_writes_blocker(script)
    test_preflight_skip_local_build(script)
    test_preflight_aptos_move_success(script)
    test_preflight_sui_move_success(script)
    test_preflight_anchor_success(script)
    test_collect_writes_draft_wreport_without_old_ids(script)
    test_validate_judges_rejects_ambiguous_classification(script)
    test_apply_judges_merges_only_exact_six_classifications(script)
    test_validate_judges_rejects_unproven_condition_status(script)
    test_validate_judges_rejects_role_dependent_security_classification(script)
    test_info_accepts_role_dependent_condition(script)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
