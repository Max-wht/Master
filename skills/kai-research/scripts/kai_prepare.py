#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "1.0.0"
PENDING_MARKER = "PENDING_KAI_AGENT_OUTPUT"
PLACEHOLDER = re.compile(r"(?:pending|todo|tbd|to be (?:done|filled|completed)|待填写|待完成|待审核)", re.I)
EXCLUDED_DIRS = {
    ".git",
    "Lloyd",
    "MasterWu",
    "artifacts",
    "build",
    "cache",
    "interfaces",
    "lib",
    "mock",
    "mocks",
    "node_modules",
    "out",
    "test",
    "tests",
}
CONFIDENCE_VALUES = {"low", "medium", "high"}
BASE_REFERENCES = ["shared-rules.md", "report-formatting.md", "senior-auditor-sop.md"]
RUNTIME_REFERENCE = "runtime-semantics.md"
RUNTIME_VALUES = {"auto", "solidity", "move", "anchor"}
RUNTIME_EXTENSIONS = {
    "solidity": {".sol"},
    "move": {".move"},
    "anchor": {".rs"},
}
CODE_FENCES = {"solidity": "solidity", "move": "move", "anchor": "rust"}

AGENTS = [
    {
        "id": 1,
        "slug": "math-precision",
        "title": "Math Precision",
        "reference": "subAgents/agent-01-math-precision.md",
        "edge_types": {"reads", "writes", "state_transition"},
        "node_types": {"function", "state_var"},
        "keywords": ["round", "decimal", "scale", "precision", "mulDiv", "wad", "ray", "cast", "uint", "int", "u64", "u128", "checked", "overflow", "underflow", "division", "fee", "bps", "coin", "lamports", "spl"],
    },
    {
        "id": 2,
        "slug": "access-control",
        "title": "Access Control",
        "reference": "subAgents/agent-02-access-control.md",
        "edge_types": {"guards", "external_call", "precondition_written_by"},
        "node_types": {"function", "guard", "state_var"},
        "keywords": ["owner", "admin", "role", "auth", "only", "init", "initialize", "upgrade", "delegatecall", "proxy", "permission", "guardian", "governance", "signer", "cap", "capability", "has_one", "seeds", "pda", "authority"],
    },
    {
        "id": 3,
        "slug": "economic-security",
        "title": "Economic Security",
        "reference": "subAgents/agent-03-economic-security.md",
        "edge_types": {"external_call", "transfers_value", "reads", "writes"},
        "node_types": {"function", "state_var", "external_symbol"},
        "keywords": ["token", "transfer", "balance", "price", "oracle", "swap", "fee", "reward", "incentive", "flash", "liquidity", "share", "asset", "coin", "treasurycap", "tokenaccount", "token-2022", "mint", "lamports"],
    },
    {
        "id": 4,
        "slug": "execution-trace",
        "title": "Execution Trace",
        "reference": "subAgents/agent-04-execution-trace.md",
        "edge_types": {"calls", "external_call", "writes", "guards", "state_transition", "precondition_written_by"},
        "node_types": {"function", "guard", "state_var"},
        "keywords": ["entry", "execute", "process", "settle", "finalize", "callback", "branch", "state", "phase", "nonce", "queue", "context", "cpi", "module", "resource", "account"],
    },
    {
        "id": 5,
        "slug": "invariant",
        "title": "Invariant",
        "reference": "subAgents/agent-05-invariant.md",
        "edge_types": {"reads", "writes", "state_transition", "precondition_written_by"},
        "node_types": {"function", "state_var", "guard"},
        "keywords": ["total", "supply", "balance", "debt", "asset", "liability", "cap", "limit", "reserve", "share", "accounting", "invariant", "resource", "object", "pda", "mint", "tokenaccount"],
    },
    {
        "id": 6,
        "slug": "periphery",
        "title": "Periphery",
        "reference": "subAgents/agent-06-periphery.md",
        "edge_types": {"calls", "external_call", "reads", "writes"},
        "node_types": {"function", "contract_or_module", "external_symbol"},
        "keywords": ["helper", "library", "util", "encode", "decode", "wrapper", "adapter", "router", "base", "abstract", "preview", "quote", "idl", "remaining_accounts", "uncheckedaccount"],
    },
    {
        "id": 7,
        "slug": "first-principles",
        "title": "First Principles",
        "reference": "subAgents/agent-07-first-principles.md",
        "edge_types": {"reads", "writes", "guards", "external_call", "transfers_value", "state_transition"},
        "node_types": {"function", "state_var", "guard", "external_symbol"},
        "keywords": ["assume", "trust", "intent", "model", "solvent", "permissionless", "permissioned", "canonical", "underlying", "source", "truth", "type", "owner", "discriminator", "metadata"],
    },
    {
        "id": 8,
        "slug": "asymmetry",
        "title": "Asymmetry",
        "reference": "subAgents/agent-08-asymmetry.md",
        "edge_types": {"reads", "writes", "guards", "state_transition", "calls"},
        "node_types": {"function", "state_var", "guard"},
        "keywords": ["deposit", "withdraw", "mint", "burn", "buy", "sell", "open", "close", "lock", "unlock", "admin", "user", "pause", "unpause", "split", "join", "close_account", "realloc"],
    },
    {
        "id": 9,
        "slug": "boundary",
        "title": "Boundary",
        "reference": "subAgents/agent-09-boundary.md",
        "edge_types": {"external_call", "transfers_value", "guards", "reads", "writes"},
        "node_types": {"function", "guard", "external_symbol"},
        "keywords": ["payable", "address(0)", "zero", "sentinel", "bytes", "decode", "encode", "length", "deadline", "min", "max", "slippage", "fallback", "pubkey::default", "system_program", "remaining_accounts", "uncheckedaccount"],
    },
    {
        "id": 10,
        "slug": "numerical-gap",
        "title": "Numerical Gap",
        "reference": "subAgents/agent-10-numerical-gap.md",
        "edge_types": {"reads", "writes", "state_transition", "guards"},
        "node_types": {"function", "state_var", "guard"},
        "keywords": ["round", "decimal", "cap", "limit", "total", "balance", "share", "amount", "min", "max", "precision", "boundary"],
    },
    {
        "id": 11,
        "slug": "trust-gap",
        "title": "Trust Gap",
        "reference": "subAgents/agent-11-trust-gap.md",
        "edge_types": {"guards", "external_call", "transfers_value", "reads", "writes", "precondition_written_by"},
        "node_types": {"function", "guard", "state_var", "external_symbol"},
        "keywords": ["role", "admin", "owner", "token", "oracle", "price", "transfer", "reward", "user", "keeper", "trusted", "asymmetry"],
    },
    {
        "id": 12,
        "slug": "flow-gap",
        "title": "Flow Gap",
        "reference": "subAgents/agent-12-flow-gap.md",
        "edge_types": {"calls", "external_call", "writes", "state_transition", "guards", "precondition_written_by"},
        "node_types": {"function", "state_var", "guard", "external_symbol"},
        "keywords": ["execute", "callback", "router", "adapter", "helper", "settle", "claim", "finalize", "intent", "state", "flow"],
    },
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare Kai Research Jay-guided agent bundles.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    prepare = subparsers.add_parser("prepare", help="Prepare Kai run artifacts")
    prepare.add_argument("project_root", nargs="?", default=".", type=Path)
    prepare.add_argument("--lang", default="auto", choices=sorted(RUNTIME_VALUES), help="Runtime language to prepare")
    prepare.add_argument("--files", nargs="*", default=None, help="Explicit source files to scan, relative to project root unless absolute")
    prepare.add_argument("--run-id", default=None, help="Deterministic run id, mostly for tests")
    prepare.add_argument("--out-root", default="MasterWu/Kai", help="Kai output root, relative to project root unless absolute")
    prepare.add_argument("--jay-out", default="MasterWu/Jay", help="Jay output root, relative to project root unless absolute")
    prepare.add_argument("--jay-skill-dir", default=None, type=Path, help="Override sibling jay-logic skill path")

    prepare.add_argument("--profile", choices=("classic", "scoped"), default="classic")
    prepare.add_argument("--threat-model", type=Path, help="Solidity project constraints in UTF-8 JSON")
    validate = subparsers.add_parser("validate-hypotheses", help="Validate one Kai hypotheses.json file")
    validate.add_argument("json_path", type=Path)

    validate_all = subparsers.add_parser("validate-run", help="Verify a completed run against its frozen inputs")
    validate_all.add_argument("run_dir", type=Path)
    stats = subparsers.add_parser("coverage", help="Summarize observed source ranges and task budgets")
    stats.add_argument("run_dir", type=Path)
    stats.add_argument("--events", type=Path, help="Complete local JSONL event history")
    args = parser.parse_args()
    READS.clear()
    try:
        if args.command == "prepare":
            return command_prepare(args)
        if args.command == "validate-run":
            return validate_run(args.run_dir.resolve())
        if args.command == "coverage":
            return coverage(args.run_dir.resolve(), args.events)
        return command_validate_hypotheses(args.json_path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        print(f"{args.command} {sys.argv[2:]}: {exc}", file=sys.stderr)
        return 1


def require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


READS: dict[Path, str] = {}


def read_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    checksum = hashlib.sha256(raw).hexdigest()
    require(READS.setdefault(path, checksum) == checksum, f"{path}: changed during validation")
    return raw


def check_inputs() -> None:
    for path in READS:
        read_bytes(path)


def sha(path: Path) -> str:
    read_bytes(path)
    return READS[path]


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def stage_file(path: Path, raw: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.is_symlink() and (not path.exists() or path.is_file()), f"invalid output path {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staging = Path(tmp.name)
        try:
            tmp.write(raw)
            tmp.flush()
        except OSError:
            staging.unlink(missing_ok=True)
            raise
    return staging


def atomic_write(path: Path, raw: bytes) -> None:
    staging = stage_file(path, raw)
    try:
        staging.replace(path)
    finally:
        staging.unlink(missing_ok=True)


def publish_snapshot(run: Path, latest: Path, manifest: dict) -> None:
    # Stage the whole generation first. The manifest is the last commit point.
    staged = {}
    backups = {}
    replaced = []
    protected = {p.resolve() for p in READS}
    try:
        for name in jay_files(manifest["runtime"]):
            path = latest / name
            require(path.resolve() not in protected, f"{path}: Jay output overlaps project input")
            staged[path] = stage_file(path, (run / "jay" / name).read_bytes())
            if path.exists():
                backups[path] = stage_file(path, path.read_bytes())
        dest = run / "spawn-manifest.json"
        staged[dest] = stage_file(dest, (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
        check_inputs()
        for path, temp in staged.items():
            temp.replace(path)
            replaced.append(path)
    except OSError:
        for path in reversed(replaced):
            if path in backups:
                backups[path].replace(path)
            else:
                path.unlink(missing_ok=True)
        raise
    finally:
        for temp in (*staged.values(), *backups.values()):
            temp.unlink(missing_ok=True)


def checked_file(root: Path, name: str) -> Path:
    require(nonempty(name), f"{root}: empty path")
    path = (root / name).resolve()
    require(path.is_relative_to(root) and path.relative_to(root).as_posix() == name and path.is_file(),
            f"{root}: missing or redirected file {name}")
    return path


def read_json(path: Path) -> dict:
    try:
        value = json.loads(read_bytes(path).decode("utf-8"))
        require(isinstance(value, dict), "expected object")
        return value
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def source_records(root: Path, scope: list[str]) -> list[dict]:
    records = []
    for name in sorted(scope):
        raw = read_bytes(checked_file(root, name))
        records.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest(),
                        "lines": len(raw.decode("utf-8").splitlines())})
    return records


def jay_files(runtime: str) -> list[str]:
    files = ["jay-logic.json", "functions.md", "entry-flows.md", "line-links.tsv", "call-graph.mmd", "storage-flow.mmd"]
    if runtime == "solidity":
        files.append("resolution.json")
    return files


def keyed(rows, label: str, field="id") -> dict:
    require(isinstance(rows, list), f"{label}: expected list")
    result = {}
    for row in rows:
        require(isinstance(row, dict) and nonempty(row.get(field)) and row[field] not in result,
                f"{label}: expected unique {field}")
        result[row[field]] = row
    return result


def string_list(value) -> bool:
    return isinstance(value, list) and all(map(nonempty, value))


def validate_tasks(context: dict, scope: list[str], templates: set[int]) -> list[dict]:
    tasks = keyed(context.get("tasks"), "tasks", "task_id")
    require(tasks, "scoped requires non-empty tasks")
    properties = keyed(context["properties"], "properties")
    for name, task in tasks.items():
        require(re.fullmatch("[A-Za-z0-9_-]+", name), f"invalid task_id {name}")
        template = task.get("template_id")
        require(type(template) is int and template in templates, f"{name}: invalid template_id")
        require(nonempty(task.get("property_id")) and task["property_id"] in properties
                and "property_ids" not in task, f"{name}: expected one known property_id")
        files = task.get("scope")
        require(string_list(files) and files and len(set(files)) == len(files) and set(files) <= set(scope),
                f"{name}: scope must be a non-empty subset of scope_files")
        budget = task.get("budget_tokens")
        require(type(budget) is int and budget > 0, f"{name}: budget_tokens must be a positive integer")
        goal = task.get("goal")
        require(nonempty(goal) and len(goal.splitlines()) == 1 and "goals" not in task,
                f"{name}: expected one goal")
        quota = r"\b(?:find|produce|report|discover)\s+(?:at least\s+)?(?:\d+|one|two|three|a)\s+(?:\w+\s+)?(?:bugs?|findings?|vulnerabilit\w*)\b|(?:发现|找出|提交|报告|至少|找到)\s*[0-9一二三四五六七八九十]+\s*[个条项]?\s*(?:漏洞|问题|发现)"
        require(not re.search(quota, goal, re.I), f"{name}: goal cannot require a finding count")
    return [tasks[name] for name in sorted(tasks)]


def validate_context(context: dict, root: Path, scope: list[str]) -> None:
    require(context.get("schema_version") == SCHEMA_VERSION, "context schema_version mismatch")
    for field in ("assets", "boundaries", "exclusions"):
        require(string_list(context.get(field)), f"context {field} must be a list of strings")
    roles = keyed(context.get("roles"), "roles")
    for role in roles.values():
        require(role.get("trust") in ("ordinary", "trusted"), "roles.trust must be ordinary or trusted")
    assumptions = keyed(context.get("assumptions"), "assumptions")
    props = keyed(context.get("properties"), "properties")
    for row in [*assumptions.values(), *props.values(), *context.get("tasks", [])]:
        for field, allowed in (("role_ids", roles), ("assumption_ids", assumptions)):
            refs = row.get(field, [])
            require(string_list(refs) and set(refs) <= set(allowed), f"unknown {field} reference")
        if "role_id" in row:
            require(nonempty(row["role_id"]) and row["role_id"] in roles, "unknown role_id")
    for prop in props.values():
        require(nonempty(prop.get("statement")) and "assumption_ids" in prop, "property statement and assumption_ids required")
    for name, assumption in assumptions.items():
        require(nonempty(assumption.get("statement")) and assumption.get("review") in ("open", "confirmed"),
                f"{name}: invalid assumption statement or review")
        require("assumption_ids" not in assumption, f"{name}: nested assumption_ids are unsupported")
        source = assumption.get("source")
        if source is None and assumption["review"] == "open":
            continue
        require(isinstance(source, dict) and nonempty(source.get("path")), f"{name}: confirmed source required")
        path = (root / source["path"]).resolve()
        require(path.is_relative_to(root) and path.relative_to(root).as_posix() == source["path"] and path.is_file(),
                f"{name}: invalid project source path")
        require(path.suffix.lower() not in (".sol", ".move", ".rs") or source["path"] in scope,
                f"{name}: source outside authorized code scope")
        raw = read_bytes(path)
        require(hashlib.sha256(raw).hexdigest() == source.get("sha256"), f"{name}: source sha256 mismatch at {path}")
        start, end = source.get("start_line"), source.get("end_line")
        require(type(start) is int and type(end) is int and 1 <= start <= end <= len(raw.decode("utf-8").splitlines()),
                f"{name}: invalid source start_line/end_line")


def open_assumptions(context: dict, task: dict) -> list[str]:
    prop = next(p for p in context["properties"] if p["id"] == task["property_id"])
    needed = set(prop["assumption_ids"]) | set(task.get("assumption_ids", []))
    return sorted(a["id"] for a in context["assumptions"] if a["id"] in needed and a["review"] == "open")


def validate_receipt(data: dict, pending: list[str]) -> None:
    outcome, missing = data.get("outcome"), data.get("missing_context")
    require(outcome in ("consistent", "discrepancy", "needs_context"), "invalid outcome")
    require(string_list(missing) and bool(missing) == (outcome == "needs_context"),
            "missing_context must list the gaps for needs_context only")
    require("Review pending" not in missing, "missing_context still contains a pending placeholder")
    if outcome == "consistent":
        require(not pending and not data["hypotheses"], "consistent outcome conflicts with open assumptions or hypotheses")
    elif outcome == "discrepancy":
        require(data["hypotheses"], "discrepancy outcome requires hypotheses")


def load_context(path: Path | None, root: Path, scope: list[str], profile: str) -> dict | None:
    if not path:
        require(profile == "classic", "scoped requires --threat-model")
        return None
    context = read_json(path)
    validate_context(context, root, scope)
    if profile == "scoped":
        validate_tasks(context, scope, {a["id"] for a in AGENTS})
    return context


def plan_tasks(profile: str, context: dict | None, scope: list[str]) -> tuple[list[dict], list[str]]:
    if profile == "classic":
        return AGENTS, []
    templates = {a["id"]: a for a in AGENTS}
    planned, assigned = [], set()
    for idx, task in enumerate(sorted(context["tasks"], key=lambda item: item["task_id"]), 1):
        template = templates[task["template_id"]]
        planned.append({**template, "id": idx, "task": task})
        assigned.update(task["scope"])
    return planned, sorted(set(scope) - assigned)


def render_context(context: dict) -> str:
    rows = ["# Project threat model", ""]
    for field in ("assets", "roles", "boundaries", "exclusions", "assumptions", "properties"):
        rows.extend([f"## {field.title()}", ""])
        rows.extend("- " + json.dumps(item, ensure_ascii=False, sort_keys=True) for item in context[field])
        rows.append("")
    return "\n".join(rows)


def snapshot_context(run: Path, manifest: dict, inputs: dict) -> tuple[list, dict | None]:
    profile = manifest.get("profile", "classic")
    require(profile in ("classic", "scoped") and profile == inputs.get("profile", "classic"), "profile mismatch")
    checksum = manifest.get("context_sha256")
    require(checksum == inputs.get("context_sha256"), "context_sha256 mismatch")
    require(manifest["runtime"] == "solidity" or (profile == "classic" and checksum is None),
            "only Solidity supports a threat model")
    path = checked_file(run, "context.json") if checksum is not None else None
    if path:
        require(sha(path) == checksum, f"{path}: context_sha256 mismatch")
    context = load_context(path, Path(manifest["project_root"]), manifest["scope_files"], profile)
    if context:
        require(digest(context) == checksum, "context.json is not canonical")
    require(manifest.get("tasks_ignored", False) is bool(context and context.get("tasks") and profile == "classic"),
            "tasks_ignored mismatch")
    planned, unassigned = plan_tasks(profile, context, manifest["scope_files"])
    require(manifest.get("unassigned_files", []) == unassigned, "unassigned_files mismatch")
    return planned, context


def frozen_artifacts(run: Path, manifest: dict) -> list[dict]:
    paths = ["scope.txt", "source.md"]
    if manifest.get("context_sha256"):
        paths.extend(["context.json", "THREAT_MODEL.md"])
    paths.extend("jay/" + name for name in jay_files(manifest["runtime"])[1:])
    for task in manifest["agents"]:
        for key in ("bundle_path", "jay_slice_path"):
            paths.append(Path(task[key]).relative_to(run).as_posix())
    return [{"path": name, "sha256": sha(checked_file(run, name))} for name in sorted(paths)]


def check_graph(graph: dict, manifest: dict, sources: list[dict]) -> dict:
    require(graph.get("schema_version") == SCHEMA_VERSION and graph["project_root"] == manifest["project_root"]
            and graph["languages"] == [manifest["runtime"]], "graph version, root or runtime mismatch")
    lines = {record["path"]: record["lines"] for record in sources}
    ids = {}
    for group, field in (("nodes", "node_ids"), ("edges", "edge_ids")):
        records = graph[group]
        require(isinstance(records, list), f"graph {group} must be a list")
        ids[field] = set()
        for item in records:
            start, end = item["start_line"], item["end_line"]
            require(type(start) is int and type(end) is int and 1 <= start <= end <= lines.get(item["file"], 0),
                    f"graph {group}: invalid source range for {item['file']}")
            require(nonempty(item["id"]) and item["id"] not in ids[field], f"graph {group}: invalid id")
            ids[field].add(item["id"])
            if group == "edges":
                require(item["from"] in ids["node_ids"] and item["to"] in ids["node_ids"], "graph endpoint mismatch")
    require(isinstance(graph.get("line_links"), list), "graph line_links missing")
    for link in graph["line_links"]:
        number = link["line"]
        require(type(number) is int and 1 <= number <= lines.get(link["file"], 0)
                and all(isinstance(link[key], list) and set(link[key]) <= known for key, known in ids.items()),
                "graph line_links contain an invalid source range or reference")
    return ids


def load_snapshot(run: Path) -> tuple[dict, dict, dict]:
    manifest = read_json(checked_file(run, "spawn-manifest.json"))
    require(manifest.get("schema_version") == SCHEMA_VERSION and type(manifest.get("snapshot_version")) is int
            and manifest["snapshot_version"] == 1, "unsupported schema_version or snapshot_version")
    require(manifest["run_id"] == run.name, f"run_id mismatch at {run}")
    root = Path(manifest["project_root"]).resolve()
    require(root.is_dir() and str(root) == manifest["project_root"], "invalid project_root")
    require(manifest["runtime"] in RUNTIME_EXTENSIONS, "invalid runtime")
    require(manifest["jay_snapshot"] == str(run / "jay"), "jay_snapshot must be run-local")
    path = checked_file(run, "inputs.json")
    require(sha(path) == manifest["inputs_sha256"], f"{path}: inputs_sha256 mismatch")
    inputs = read_json(path)
    for key in ("run_id", "runtime", "scope_files"):
        require(inputs[key] == manifest[key], f"inputs.json {key} mismatch")
    scope = manifest["scope_files"]
    require(isinstance(scope, list) and scope and len(scope) == len(set(scope)), "invalid scope_files")
    sources = source_records(root, scope)
    require(len(inputs["sources"]) == len(sources), "source count mismatch")
    for expected, actual in zip(inputs["sources"], sources):
        require(digest(expected) == digest(actual), f"source {actual['path']} line count or sha256 changed")
    require(inputs["agents_sha256"] == digest(manifest["agents"]), "manifest agents_sha256 mismatch")
    planned, context = snapshot_context(run, manifest, inputs)
    require(len(manifest["agents"]) == len(planned), "incomplete agents")
    for task, agent in zip(manifest["agents"], planned):
        if "task" in agent:
            for key in ("task_id", "property_id", "scope", "template_id", "budget_tokens", "goal"):
                require(digest(task.get(key)) == digest(agent["task"][key]), f"{key} mismatch")
        name = f"{agent['id']:02d}-{agent['slug']}"
        directory = run / "agents" / name
        require(type(task["agent_id"]) is int and task["agent_id"] == agent["id"]
                and task["agent_name"] == agent["slug"], f"{name}: agent_id or agent_name mismatch")
        for key, expected in (("agent_dir", directory), ("bundle_path", directory / "bundle.md"),
                              ("jay_slice_path", run / "jay-slices" / f"agent-{name}.md"),
                              ("hypotheses_path", directory / "hypotheses.json"), ("report_path", directory / "report.md")):
            require(task[key] == str(expected) and expected.resolve() == expected, f"{name}: invalid {key}")
    artifacts = frozen_artifacts(run, manifest)
    require(len(inputs["artifacts"]) == len(artifacts), "missing snapshot artifacts")
    for expected, actual in zip(inputs["artifacts"], artifacts):
        require(expected == actual, f"{actual['path']}: artifact sha256 mismatch")
    require(inputs["rules"] and all(nonempty(r["name"]) and re.fullmatch("[0-9a-f]{64}", r["sha256"])
                                    for r in inputs["rules"]), "invalid rules")
    require(sorted(rule["name"] for rule in inputs["rules"]) ==
            sorted(BASE_REFERENCES + [RUNTIME_REFERENCE] + [a["reference"] for a in AGENTS]), "incomplete rules")
    path = checked_file(run, "jay/jay-logic.json")
    require(sha(path) == inputs["graph_sha256"], f"{path}: graph_sha256 mismatch")
    return manifest, {**inputs, "context": context}, check_graph(read_json(path), manifest, sources)


def validate_agent(task: dict, manifest: dict, inputs: dict, ids: dict) -> dict:
    report = Path(task["report_path"])
    text = read_bytes(report).decode("utf-8")
    body = text.strip(" \t\r\n#*_-!.<>:`")
    require(body.strip() and PENDING_MARKER not in text and not PLACEHOLDER.fullmatch(body),
            f"{report}: empty or pending report")
    path = Path(task["hypotheses_path"])
    data = read_json(path)
    errors = validate_hypotheses(data)
    require(not errors, f"{path}: " + "\n".join(errors))
    require(data["run_id"] == manifest["run_id"], f"{path}: run_id mismatch")
    for key in ("agent_id", "agent_name"):
        require(data[key] == task[key], f"{path}: {key} mismatch")
    if manifest.get("profile") == "scoped":
        context = inputs["context"]
        assignment = next(row for row in context["tasks"] if row["task_id"] == task["task_id"])
        pending = open_assumptions(context, assignment)
        require(data.get("task_id") == task["task_id"], f"{path}: task_id mismatch")
        require(data.get("context_sha256") == manifest["context_sha256"], f"{path}: context_sha256 mismatch")
        validate_receipt(data, pending)
    else:
        require(not {"task_id", "context_sha256", "outcome", "missing_context"}.intersection(data),
                f"{path}: scoped receipt fields cannot be used in classic")
    lines = {s["path"]: s["lines"] for s in inputs["sources"]}
    for item in data["hypotheses"]:
        for ev in item["evidence"]:
            require(ev["file"] in lines, f"{path}: evidence file outside scope")
            require(ev["end_line"] <= lines[ev["file"]], f"{path}: end_line outside source")
        for field, allowed in ids.items():
            require(set(item["jay_refs"][field]) <= allowed, f"{path}: jay_refs.{field} mismatch")
    return data


def validate_run(run: Path) -> int:
    manifest, inputs, ids = load_snapshot(run)
    for task in manifest["agents"]:
        validate_agent(task, manifest, inputs, ids)
    check_inputs()
    print(f"Kai run {run.name} is valid")
    return 0


def read_events(path: Path | None, manifest: dict, sources: dict, tasks: dict) -> dict:
    events = {name: [] for name in tasks}
    if path is None:
        return events

    def unique_fields(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, f"duplicate field {key}")
            obj[key] = value
        return obj

    seen = {}
    for number, line in enumerate(read_bytes(path).splitlines(), 1):
        label = f"{path}:{number}"
        try:
            event = json.loads(line.decode("utf-8"), object_pairs_hook=unique_fields)
            value = canonical(event)
        except ValueError as exc:
            raise ValueError(f"{label}: invalid JSON: {exc}") from exc
        require(isinstance(event, dict), f"{label}: expected JSON object")
        require(event.get("run_id") == manifest["run_id"], f"{label}: invalid run_id")
        task, identity = event.get("task_id"), event.get("event_id")
        require(nonempty(task) and task in tasks, f"{label}: invalid task_id")
        require(nonempty(identity), f"{label}: invalid event_id")
        key = (event["run_id"], task, identity)
        if key in seen:
            require(seen[key] == value, f"{label}: conflicting event_id {identity}")
            continue
        seen[key] = value
        kind = event.get("kind")
        if kind == "read":
            name = event.get("file")
            require(nonempty(name) and name in sources, f"{label}: file outside authorized scope")
            require(event.get("source_sha256") == sources[name]["sha256"], f"{label}: source_sha256 mismatch")
            start, end = event.get("start_line"), event.get("end_line")
            require(type(start) is int and type(end) is int and 1 <= start <= end <= sources[name]["lines"],
                    f"{label}: invalid line range")
        elif kind == "usage":
            delta = event.get("tokens_delta")
            require(type(delta) is int and delta >= 0, f"{label}: invalid tokens_delta")
        elif kind == "resume":
            amount = event.get("additional_tokens")
            require("budget_tokens" in tasks[task], f"{label}: resume requires a scoped budget")
            require(type(amount) is int and amount > 0, f"{label}: invalid additional_tokens")
            require(nonempty(event.get("reason")), f"{label}: resume reason required")
        else:
            raise ValueError(f"{label}: invalid kind")
        events[task].append(event)
    return events


def merge_ranges(ranges: list) -> list:
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(end, merged[-1][1])
        else:
            merged.append([start, end])
    return merged


def summarize_usage(task: dict, events: list, completed: bool) -> dict:
    usage = [e["tokens_delta"] for e in events if e["kind"] == "usage"]
    resumes = [e for e in events if e["kind"] == "resume"]
    budget = task.get("budget_tokens")
    if budget is not None:
        budget += sum(e["additional_tokens"] for e in resumes)
    return {"tokens_used": sum(usage) if usage else "unknown", "budget_tokens": budget, "resumes": resumes,
            "completed": completed, "budget_exhausted": bool(not completed and usage and budget and sum(usage) >= budget)}


def cited_source(task: dict, receipt: dict, sources: dict) -> bool:
    if any(item["evidence"] for item in receipt["hypotheses"]):
        return True  # validate_agent checked each bound.
    text = read_bytes(Path(task["report_path"])).decode("utf-8")
    for name, source in sources.items():
        pattern = r"(?<![\w./-])" + re.escape(name) + r":(\d+)(?:-(\d+))?(?![\w-])"
        for start, end in re.findall(pattern, text):
            if 1 <= int(start) <= int(end or start) <= source["lines"]:
                return True
    return False


def coverage(run: Path, log: Path | None) -> int:
    manifest, inputs, ids = load_snapshot(run)
    sources = {row["path"]: row for row in inputs["sources"]}
    tasks = {a.get("task_id", str(a["agent_id"])): a for a in manifest["agents"]}
    events = read_events(log, manifest, sources, tasks)
    assigned, reviewed, missing, exhausted = set(), set(), [], []
    summaries, files = {}, {}
    by_file = {name: [] for name in sources}
    for name, task in tasks.items():
        ranges = {}
        for event in events[name]:
            if event["kind"] == "read":
                ranges.setdefault(event["file"], []).append([event["start_line"], event["end_line"]])
        observed = {path: merge_ranges(values) for path, values in ranges.items()}
        for path, intervals in observed.items():
            by_file[path].extend(intervals)
        scope = task.get("scope", manifest["scope_files"])
        assigned.update(scope)
        try:
            receipt = validate_agent(task, manifest, inputs, ids)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            # A pending or invalid assignment is unfinished. The frozen run was checked above.
            receipt, diagnostic = None, str(exc)
        summary = summarize_usage(task, events[name], receipt is not None)
        summary.update(assigned=scope, observed=observed)
        if receipt is None:
            summary["pending_reason"] = diagnostic
        elif receipt.get("outcome") == "needs_context":
            missing.append(name)
        elif "property_id" in task and cited_source(task, receipt, sources):
            reviewed.add(task["property_id"])
        if summary["budget_exhausted"]:
            exhausted.append(name)
        summaries[name] = summary

    total = sum(row["lines"] for row in sources.values())
    count, unknown = 0, []
    for path, ranges in by_file.items():
        observed = merge_ranges(ranges)
        lines = sources[path]["lines"]
        if not observed:
            unknown.append(path)
        count += sum(end - start + 1 for start, end in observed)
        gaps, cursor = [], 1
        for start, end in observed:
            if cursor < start:
                gaps.append([cursor, start - 1])
            cursor = end + 1
        if cursor <= lines:
            gaps.append([cursor, lines])
        files[path] = {"assigned": path in assigned, "observed": observed, "unobserved": gaps,
                       "status": "observed" if observed else "unknown", "lines": lines}
    lower = "N/A" if not total else (count / total if count else "unknown")
    result = {"run_id": run.name, "inputs_sha256": manifest["inputs_sha256"],
              "context_sha256": manifest.get("context_sha256"), "events_sha256": READS[log] if log else None,
              "total_lines": total, "observed_lines": count, "observed_lower_bound": lower,
              "assigned_files": sorted(assigned), "unknown_files": unknown, "files": files, "tasks": summaries,
              "reviewed": sorted(reviewed), "reviewed_count": len(reviewed), "needs_context": missing,
              "budget_exhausted": exhausted}
    dest = run / "coverage.json"
    require(dest not in {p.resolve() for p in READS}, f"{dest}: coverage output overlaps input")
    check_inputs()
    atomic_write(dest, (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode())
    print(f"Coverage written to {dest}")
    return 0


def command_prepare(args: argparse.Namespace) -> int:
    project_root = args.project_root.resolve()
    if not project_root.is_dir():
        print(f"Project root not found: {project_root}", file=sys.stderr)
        return 2

    print(f"Kai Research: preparing {project_root}")
    runtime, scope_files = collect_scope(project_root, args.files, args.lang)
    if not scope_files:
        print(f"No in-scope {runtime} files found.", file=sys.stderr)
        return 2
    print(f"Kai Research runtime: {runtime}")

    scoped_rel_paths = [rel(project_root, path) for path in scope_files]
    try:
        require(runtime == "solidity" or (args.profile == "classic" and not args.threat_model),
                "--profile scoped and --threat-model require Solidity")
        context = load_context(args.threat_model, project_root, scoped_rel_paths, args.profile)
    except (ValueError, OSError, TypeError, KeyError, AttributeError) as exc:
        print(f"Invalid --threat-model: {exc}", file=sys.stderr)
        return 2
    planned, unassigned = plan_tasks(args.profile, context, scoped_rel_paths)
    skill_dir = Path(__file__).resolve().parents[1]
    references = load_references(skill_dir / "references")

    jay_skill_dir = args.jay_skill_dir.resolve() if args.jay_skill_dir else skill_dir.parent / "jay-logic"
    jay_script = jay_skill_dir / "scripts" / "jay_logic.py"
    if not jay_script.is_file():
        print(f"Required sibling Jay skill not found: {jay_script}", file=sys.stderr)
        return 2

    run_id = args.run_id
    if run_id is None:
        run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    if not run_id.strip() or run_id in (".", "..") or any(char in run_id for char in "/\\\r\n"):
        print("Invalid --run-id: expected a single directory name", file=sys.stderr)
        return 2
    runs = (path_under_project(project_root, args.out_root) / "runs").resolve()
    run_dir = runs / run_id
    jay_dir = path_under_project(project_root, args.jay_out).resolve()
    if jay_dir.is_relative_to(runs) or any((parent / "spawn-manifest.json").exists() for parent in (jay_dir, *jay_dir.parents)):
        print("--jay-out overlaps Kai runs", file=sys.stderr)
        return 2
    try:
        run_dir.mkdir(parents=True)
    except FileExistsError:
        print(f"Kai run directory already exists: {run_dir}", file=sys.stderr)
        return 2
    if context:
        atomic_write(run_dir / "context.json", canonical(context))
        atomic_write(run_dir / "THREAT_MODEL.md", render_context(context).encode())
    sources = source_records(project_root, scoped_rel_paths)
    snapshot = run_dir / "jay"
    if not run_jay(project_root, jay_script, str(snapshot), runtime, scope_files):
        return 1
    graph = read_json(snapshot / "jay-logic.json")
    source_text = render_source(project_root, scope_files, run_id, runtime)
    (run_dir / "jay-slices").mkdir(parents=True, exist_ok=True)
    (run_dir / "agents").mkdir(parents=True, exist_ok=True)
    (run_dir / "scope.txt").write_text("\n".join(scoped_rel_paths) + "\n", encoding="utf-8")
    (run_dir / "source.md").write_text(source_text, encoding="utf-8")

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "project_root": str(project_root),
        "runtime": runtime,
        "jay_output": str(jay_dir),
        "jay_snapshot": str(snapshot),
        "snapshot_version": 1,
        "profile": args.profile,
        "context_sha256": digest(context) if context else None,
        "tasks_ignored": bool(context and context.get("tasks") and args.profile == "classic"),
        "unassigned_files": unassigned,
        "scope_files": scoped_rel_paths,
        "agents": [],
    }

    check_graph(graph, manifest, sources)
    for agent in planned:
        task = agent.get("task", {})
        agent_name = f"{agent['id']:02d}-{agent['slug']}"
        agent_dir = run_dir / "agents" / agent_name
        agent_dir.mkdir(parents=True, exist_ok=True)
        slice_text = render_jay_slice(graph, agent, task.get("scope", scoped_rel_paths), snapshot / "jay-logic.json")
        slice_path = run_dir / "jay-slices" / f"agent-{agent_name}.md"
        slice_path.write_text(slice_text, encoding="utf-8")
        (agent_dir / "bundle.md").write_text(render_bundle(agent, run_id, project_root, runtime, agent_dir, references, slice_text, source_text, context, sources), encoding="utf-8")
        (agent_dir / "report.md").write_text(render_pending_report(agent, run_id), encoding="utf-8")
        receipt = empty_hypotheses(run_id, agent)
        if task:
            receipt.update(task_id=task["task_id"], context_sha256=manifest["context_sha256"],
                           outcome="needs_context", missing_context=["Review pending"])
        write_json(agent_dir / "hypotheses.json", receipt)
        manifest["agents"].append(
            {
                **{key: task[key] for key in ("task_id", "property_id", "scope", "goal", "budget_tokens", "template_id") if task},
                "agent_id": agent["id"],
                "agent_name": agent["slug"],
                "title": agent["title"],
                "agent_dir": str(agent_dir),
                "bundle_path": str(agent_dir / "bundle.md"),
                "report_path": str(agent_dir / "report.md"),
                "hypotheses_path": str(agent_dir / "hypotheses.json"),
                "jay_slice_path": str(slice_path),
                "spawn_prompt": f"Read only {agent_dir / 'bundle.md'} first. Write final output to {agent_dir / 'report.md'} and {agent_dir / 'hypotheses.json'}.",
            }
        )

    inputs = {
        "profile": args.profile, "context_sha256": manifest["context_sha256"],
        "run_id": run_id, "runtime": runtime, "scope_files": scoped_rel_paths,
        "sources": sources, "graph_sha256": sha(snapshot / "jay-logic.json"),
        "agents_sha256": digest(manifest["agents"]), "artifacts": frozen_artifacts(run_dir, manifest),
        "rules": [{"name": name, "sha256": hashlib.sha256(content.encode()).hexdigest()}
                  for name, content in sorted(references.items())],
    }
    write_json(run_dir / "inputs.json", inputs)
    manifest["inputs_sha256"] = sha(run_dir / "inputs.json")
    require(sources == source_records(project_root, scoped_rel_paths), "source changed during preparation")
    publish_snapshot(run_dir, jay_dir, manifest)
    print(f"Kai Research run prepared at {run_dir}")
    return 0


def collect_scope(project_root: Path, explicit_files: list[str] | None, requested_lang: str) -> tuple[str, list[Path]]:
    if requested_lang not in RUNTIME_VALUES:
        raise SystemExit(f"Unsupported runtime language: {requested_lang}")
    if explicit_files is not None:
        files = []
        for raw in explicit_files:
            path = Path(raw)
            if not path.is_absolute():
                path = project_root / path
            path = path.resolve()
            try:
                path.relative_to(project_root)
            except ValueError:
                raise SystemExit(f"Explicit file outside project root: {path}")
            if not path.is_file():
                raise SystemExit(f"Explicit file not found: {path}")
            files.append(path)
        files = sorted(dict.fromkeys(files), key=lambda item: rel(project_root, item))
        runtime = resolve_explicit_runtime(project_root, files, requested_lang)
        return runtime, files

    scopes = {
        "solidity": collect_runtime_files(project_root, "solidity"),
        "move": collect_runtime_files(project_root, "move"),
        "anchor": collect_runtime_files(project_root, "anchor"),
    }
    if requested_lang != "auto":
        return requested_lang, scopes[requested_lang]
    present = [runtime for runtime, files in scopes.items() if files]
    if len(present) > 1:
        raise SystemExit(f"Multiple runtimes detected ({', '.join(present)}). Re-run with --lang <runtime> or an explicit --files list.")
    if not present:
        return "auto", []
    runtime = present[0]
    return runtime, scopes[runtime]


def excluded_solidity_name(name: str) -> bool:
    return name.endswith(".t.sol") or "Test" in name or "Mock" in name


def collect_runtime_files(project_root: Path, runtime: str) -> list[Path]:
    files = []
    if runtime == "solidity":
        for path in project_root.rglob("*.sol"):
            parts = path.relative_to(project_root).parts
            if any(part in EXCLUDED_DIRS for part in parts[:-1]):
                continue
            if excluded_solidity_name(path.name):
                continue
            files.append(path)
    elif runtime == "move":
        for path in project_root.rglob("*.move"):
            parts = path.relative_to(project_root).parts
            if any(part in EXCLUDED_DIRS for part in parts[:-1]):
                continue
            files.append(path)
    elif runtime == "anchor":
        for path in project_root.rglob("*.rs"):
            parts = path.relative_to(project_root).parts
            if any(part in EXCLUDED_DIRS or part in {"target", ".anchor"} for part in parts[:-1]):
                continue
            if is_anchor_file(project_root, path):
                files.append(path)
    return sorted(files, key=lambda item: rel(project_root, item))


def resolve_explicit_runtime(project_root: Path, files: list[Path], requested_lang: str) -> str:
    detected = sorted({runtime_for_file(project_root, path, requested_lang) for path in files})
    if requested_lang != "auto":
        invalid = [path for path in files if path.suffix not in RUNTIME_EXTENSIONS[requested_lang]]
        if invalid:
            raise SystemExit(f"Explicit file does not match --lang {requested_lang}: {invalid[0]}")
        return requested_lang
    if len(detected) != 1:
        raise SystemExit(f"Explicit files span multiple runtimes ({', '.join(detected)}); pass one runtime at a time.")
    return detected[0]


def runtime_for_file(project_root: Path, path: Path, requested_lang: str) -> str:
    if path.suffix == ".sol":
        return "solidity"
    if path.suffix == ".move":
        return "move"
    if path.suffix == ".rs":
        if requested_lang == "anchor" or is_anchor_file(project_root, path):
            return "anchor"
    raise SystemExit(f"Unsupported explicit source file for Kai runtime scan: {path}")


def is_anchor_file(project_root: Path, path: Path) -> bool:
    if path.suffix != ".rs":
        return False
    text = path.read_text(errors="ignore")
    if any(marker in text for marker in ("#[program]", "#[derive(Accounts)]", "anchor_lang::prelude", "Context<")):
        return True
    return (project_root / "Anchor.toml").is_file() and "programs" in path.relative_to(project_root).parts


def run_jay(project_root: Path, jay_script: Path, jay_out: str, runtime: str, scope_files: list[Path]) -> bool:
    build_cmd = [sys.executable, str(jay_script), "build", str(project_root), "--out", jay_out, "--lang", runtime]
    build_cmd.extend(["--files", *[rel(project_root, path) for path in scope_files]])
    if not run_command(build_cmd, "Jay build"):
        return False
    validate_cmd = [sys.executable, str(jay_script), "validate", str(path_under_project(project_root, jay_out) / "jay-logic.json")]
    return run_command(validate_cmd, "Jay validate")


def run_command(cmd: list[str], label: str) -> bool:
    proc = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr.rstrip(), file=sys.stderr)
        print(f"{label} failed with exit code {proc.returncode}", file=sys.stderr)
        return False
    return True


def path_under_project(project_root: Path, raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else project_root / path


def load_references(references_dir: Path) -> dict[str, str]:
    required = BASE_REFERENCES + [RUNTIME_REFERENCE] + [agent["reference"] for agent in AGENTS]
    out = {}
    for name in required:
        path = references_dir / name
        if not path.is_file():
            raise SystemExit(f"Missing Kai reference: {path}")
        out[name] = path.read_bytes().decode("utf-8")
    return out


def render_source(project_root: Path, scope_files: list[Path], run_id: str, runtime: str) -> str:
    lines = [
        "# Kai Source Bundle",
        "",
        f"- Run: `{run_id}`",
        f"- Project root: `{project_root}`",
        f"- Runtime: `{runtime}`",
        f"- Files: `{len(scope_files)}`",
        "",
    ]
    fence = CODE_FENCES.get(runtime, "")
    for path in scope_files:
        relative = rel(project_root, path)
        lines.extend([f"## File: `{relative}`", "", f"```{fence}".rstrip()])
        lines.append(path.read_text(encoding="utf-8"))
        lines.extend(["```", ""])
    return "\n".join(lines).rstrip() + "\n"


def render_jay_slice(graph: dict, agent: dict, scope_files: list[str], graph_path: Path) -> str:
    scope_set = set(scope_files)
    node_by_id = {node["id"]: node for node in graph.get("nodes", [])}
    scoped_nodes = [node for node in graph.get("nodes", []) if node.get("file") in scope_set]
    scoped_edges = [edge for edge in graph.get("edges", []) if edge.get("file") in scope_set]
    relevant_nodes = [node for node in scoped_nodes if node_is_relevant(node, agent)]
    relevant_edges = [edge for edge in scoped_edges if edge_is_relevant(edge, agent, node_by_id)]
    relevant_node_ids = {node["id"] for node in relevant_nodes}
    relevant_edge_ids = {edge["id"] for edge in relevant_edges}
    for edge in relevant_edges:
        relevant_node_ids.add(edge.get("from"))
        relevant_node_ids.add(edge.get("to"))
    line_links = [
        item
        for item in graph.get("line_links", [])
        if item.get("file") in scope_set
        and (set(item.get("node_ids", [])) & relevant_node_ids or set(item.get("edge_ids", [])) & relevant_edge_ids)
    ]
    def is_entry(node):
        explicit = node.get("metadata", {}).get("entry_point")
        if graph["languages"] == ["solidity"] and type(explicit) is bool:
            return explicit
        return explicit or node.get("visibility") in {"public", "external", "entry"}

    entries = [n for n in scoped_nodes if n["type"] == "function" and is_entry(n)]
    lines = [
        f"# Jay Slice: Agent {agent['id']:02d} {agent['slug']}",
        "",
        f"- Agent focus: {agent['title']}",
        f"- Jay schema: `{graph.get('schema_version', 'unknown')}`",
        f"- Scope files: `{len(scope_files)}`",
        f"- Relevant nodes: `{len(relevant_nodes)}`",
        f"- Relevant edges: `{len(relevant_edges)}`",
        "",
        f"Full graph: {graph_path}",
    ]
    for title, records, cap, render in (
        ("Entry Functions", entries, 120, render_node_rows),
        ("Relevant Nodes", relevant_nodes, 240, render_node_rows),
        ("Relevant Edges", relevant_edges, 320, lambda rows: render_edge_rows(rows, node_by_id)),
        ("Line Links", line_links, 320, render_line_link_rows),
    ):
        shown = min(cap, len(records))
        lines.extend(["", f"## {title}", "",
                      f"total={len(records)} shown={shown} omitted={len(records) - shown}", ""])
        lines.extend(render(records[:shown]))
        if len(records) > cap:
            lines.append(f"Slice capped. Check {graph_path} for omitted entries.")
    return "\n".join(lines).rstrip() + "\n"


def node_is_relevant(node: dict, agent: dict) -> bool:
    text = " ".join(str(node.get(key, "")) for key in ("type", "name", "signature", "visibility")).lower()
    return node.get("type") in agent["node_types"] or any(keyword.lower() in text for keyword in agent["keywords"])


def edge_is_relevant(edge: dict, agent: dict, node_by_id: dict[str, dict]) -> bool:
    source = node_by_id.get(edge.get("from"), {})
    target = node_by_id.get(edge.get("to"), {})
    text = " ".join(
        [
            str(edge.get("type", "")),
            str(edge.get("label", "")),
            str(source.get("name", "")),
            str(source.get("signature", "")),
            str(target.get("name", "")),
            str(target.get("signature", "")),
        ]
    ).lower()
    return edge.get("type") in agent["edge_types"] or any(keyword.lower() in text for keyword in agent["keywords"])


def render_node_rows(nodes: list[dict]) -> list[str]:
    if not nodes:
        return ["No matching nodes."]
    lines = ["| id | type | name | location | confidence |", "| --- | --- | --- | --- | --- |"]
    for node in nodes:
        lines.append(
            f"| `{md(node.get('id'))}` | `{md(node.get('type'))}` | `{md(node.get('name'))}` | "
            f"`{md(node.get('file'))}:{node.get('start_line')}-{node.get('end_line')}` | `{md(node.get('confidence'))}` |"
        )
    return lines


def render_edge_rows(edges: list[dict], node_by_id: dict[str, dict]) -> list[str]:
    if not edges:
        return ["No matching edges."]
    lines = ["| id | type | from | to | location | label | confidence |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for edge in edges:
        source = node_by_id.get(edge.get("from"), {"name": edge.get("from")})
        target = node_by_id.get(edge.get("to"), {"name": edge.get("to")})
        lines.append(
            f"| `{md(edge.get('id'))}` | `{md(edge.get('type'))}` | `{md(source.get('name'))}` | `{md(target.get('name'))}` | "
            f"`{md(edge.get('file'))}:{edge.get('start_line')}-{edge.get('end_line')}` | {md(edge.get('label'))} | `{md(edge.get('confidence'))}` |"
        )
    return lines


def render_line_link_rows(items: list[dict]) -> list[str]:
    if not items:
        return ["No matching line links."]
    lines = ["| file | line | node ids | edge ids |", "| --- | --- | --- | --- |"]
    for item in items:
        lines.append(
            f"| `{md(item.get('file'))}` | `{item.get('line')}` | `{md(','.join(item.get('node_ids', [])))}` | "
            f"`{md(','.join(item.get('edge_ids', [])))}` |"
        )
    return lines


def render_bundle(agent: dict, run_id: str, project_root: Path, runtime: str, agent_dir: Path, references: dict[str, str], slice_text: str, source_text: str, context: dict | None, sources: list) -> str:
    task = agent.get("task")
    instructions = []
    run = agent_dir.parents[1]
    if context:
        instructions.extend([render_context(context), f"Frozen context: {run / 'context.json'} SHA-256 {digest(context)}"])
    if task:
        instructions.extend([
            f"Task {task['task_id']} · Template {task['template_id']} · Property {task['property_id']}",
            f"Goal: {task['goal']}", f"Budget: {task['budget_tokens']} tokens",
            "Cite the property, reviewed lines and contrary evidence. A function name or candidate count is insufficient.",
            "Record the conclusion or missing material. Identify dependencies read from the authorized inputs.json scope.",
            "Do not read any other assignment's drafts. Record a model name only from an actual execution record.",
        ])
    parts = [
        f"# Kai Agent Bundle: {agent['id']:02d} {agent['slug']}",
        "",
        *instructions,
        "## Assignment",
        "",
        f"You are Kai agent {agent['id']:02d}, `{agent['slug']}`. Search only for candidate vulnerability hypotheses in your specialty.",
        "",
        "Write exactly these files:",
        "",
        f"- `{agent_dir / 'report.md'}`",
        f"- `{agent_dir / 'hypotheses.json'}`",
        "",
        f"- Run id: `{run_id}`",
        f"- Project root: `{project_root}`",
        f"- Runtime: `{runtime}`",
        "",
        "## Shared Rules",
        "",
        references["shared-rules.md"],
        "",
        "## Report Formatting",
        "",
        references["report-formatting.md"],
        "",
        "## Senior Auditor SOP",
        "",
        references["senior-auditor-sop.md"],
        "",
        "## Runtime Semantics",
        "",
        references[RUNTIME_REFERENCE],
        "",
        "## Specialist Prompt",
        "",
        references[agent["reference"]],
        "",
        "## Jay Graph Slice",
        "",
        slice_text,
        "",
    ]
    if task:
        parts.extend(["## Source Index", "", f"Use {run / 'source.md'} or the matching original file."])
        for source in sources:
            if source["path"] in task["scope"]:
                parts.append(f"- {source['path']}:1-{source['lines']} SHA-256 {source['sha256']}")
    else:
        parts.extend(["## Full In-Scope Source", "", source_text])
    return "\n".join(part.rstrip() for part in parts).rstrip() + "\n"


def render_pending_report(agent: dict, run_id: str) -> str:
    return "\n".join(
        [
            f"# Kai Agent {agent['id']:02d}: {agent['title']}",
            "",
            f"- Run: `{run_id}`",
            f"- Status: `{PENDING_MARKER}`",
            "",
            "This file must be replaced by the assigned agent.",
            "",
        ]
    )


def empty_hypotheses(run_id: str, agent: dict) -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "agent_id": agent["id"],
        "agent_name": agent["slug"],
        "hypotheses": [],
    }


def command_validate_hypotheses(json_path: Path) -> int:
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"{json_path}: {exc}", file=sys.stderr)
        return 1
    errors = validate_hypotheses(data)
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    if {"task_id", "context_sha256", "outcome", "missing_context"}.intersection(data):
        for key, pattern in (("task_id", "[A-Za-z0-9_-]+"), ("context_sha256", "[0-9a-f]{64}")):
            require(nonempty(data.get(key)) and re.fullmatch(pattern, data[key]), f"{json_path}: invalid {key}")
        validate_receipt(data, [])
    print("hypotheses.json is valid")
    return 0


def nonempty(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_hypotheses(data: dict) -> list[str]:
    if not isinstance(data, dict):
        return ["expected hypotheses JSON object"]
    errors = []
    for field in ("schema_version", "run_id", "agent_id", "agent_name", "hypotheses"):
        if field not in data:
            errors.append(f"missing top-level field: {field}")
    if errors:
        return errors
    if data["schema_version"] != SCHEMA_VERSION:
        errors.append(f"unsupported schema_version: {data['schema_version']}")
    if not isinstance(data["hypotheses"], list):
        errors.append("hypotheses must be a list")
        return errors
    if type(data["agent_id"]) is not int or data["agent_id"] < 1:
        errors.append("agent_id must be a positive integer")
    for field in ("agent_name", "run_id"):
        if not nonempty(data[field]):
            errors.append(f"{field} must be non-empty")
    ids = set()
    required = {
        "id",
        "title",
        "claim",
        "category",
        "confidence",
        "evidence",
        "jay_refs",
        "attack_sketch",
        "why_might_be_real",
        "why_might_be_false_positive",
        "next_validation_steps",
    }
    forbidden = {"severity", "verdict", "final_verdict", "confirmed"}
    for idx, item in enumerate(data["hypotheses"]):
        if not isinstance(item, dict):
            errors.append(f"hypotheses[{idx}] must be an object")
            continue
        missing = required - set(item)
        if missing:
            errors.append(f"hypotheses[{idx}] missing fields: {sorted(missing)}")
        present_forbidden = forbidden & set(item)
        if present_forbidden:
            errors.append(f"hypotheses[{idx}] forbidden fields: {sorted(present_forbidden)}")
        where = f"hypotheses[{idx}]"
        for key in ("id", "title", "claim", "category", "attack_sketch", "why_might_be_real", "why_might_be_false_positive"):
            if not nonempty(item.get(key)):
                errors.append(f"{where}.{key} must be a non-empty string")
        if nonempty(item.get("id")):
            if item["id"] in ids:
                errors.append(f"{where}: duplicate hypothesis id")
            ids.add(item["id"])
        if not nonempty(item.get("confidence")) or item["confidence"] not in CONFIDENCE_VALUES:
            errors.append(f"{where}: invalid confidence")
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            errors.append(f"{where}.evidence must be a non-empty list")
        else:
            for i, entry in enumerate(evidence):
                if not isinstance(entry, dict) or not nonempty(entry.get("file")):
                    errors.append(f"{where}.evidence[{i}]: missing file")
                    continue
                start, end = entry.get("start_line"), entry.get("end_line")
                if type(start) is not int or type(end) is not int or not 1 <= start <= end:
                    errors.append(f"{where}.evidence[{i}]: invalid start_line/end_line")
        refs = item.get("jay_refs")
        for key in ("node_ids", "edge_ids"):
            if not isinstance(refs, dict) or not isinstance(refs.get(key), list) or not all(map(nonempty, refs[key])):
                errors.append(f"{where}.jay_refs.{key} must be a string list")
        steps = item.get("next_validation_steps")
        if not isinstance(steps, list) or not steps or not all(map(nonempty, steps)):
            errors.append(f"{where}.next_validation_steps must be a non-empty string list")
    return errors


def write_json(path: Path, data: dict) -> None:
    atomic_write(path, (json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n").encode())


def rel(project_root: Path, path: Path) -> str:
    return path.relative_to(project_root).as_posix()


def md(raw: object) -> str:
    return str(raw).replace("|", "\\|").replace("\n", " ")


if __name__ == "__main__":
    raise SystemExit(main())
