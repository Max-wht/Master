#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "1.0.0"
DEFAULT_OUT = "MasterWu/cole"
PENDING_MARKER = "PENDING_KAI_AGENT_OUTPUT"
PLACEHOLDER = re.compile(r"(?:pending|todo|tbd|to be (?:done|filled|completed)|待填写|待完成|待审核)", re.I)

CONFIDENCE_ORDER = {"low": 0, "medium": 1, "high": 2}
VALID_TEST_RESULTS = {"not-run", "passed", "failed", "blocked"}
VALID_RUNTIME_VALUES = {"auto", "solidity", "move", "anchor"}
MAX_JUDGE_PARALLEL = 6
VALID_CLASSIFICATIONS = {"High", "Medium", "Low", "Info", "Gas", "Invalid"}
CLASSIFICATION_PREFIX = {
    "High": "H",
    "Medium": "M",
    "Low": "L",
    "Info": "I",
    "Gas": "G",
    "Invalid": "Invalid",
}
VALID_CONDITION_STATUSES = {"true", "false", "depend on role"}
SECURITY_CLASSIFICATIONS = {"High", "Medium", "Low", "Gas"}
VALID_BOUNTY_RECOMMENDATIONS = {"Submit bounty", "Do not submit"}
AMBIGUOUS_LABEL_RE = re.compile(
    r"\b(conditional|potential|possible|likely|maybe|needs?\s*-?\s*poc|tentative|uncertain|unconfirmed|unproven|unknown|unclear)\b",
    re.IGNORECASE,
)

KAI_REQUIRED = {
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Cole Varify Kai hypothesis verification helpers.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    preflight = subparsers.add_parser("preflight", help="Validate Kai run and project build readiness")
    preflight.add_argument("project_root", type=Path)
    preflight.add_argument("--run", required=True, type=Path, help="Kai run directory")
    preflight.add_argument("--out", default=DEFAULT_OUT, help="Cole output root, relative to project root unless absolute")
    preflight.add_argument("--build-command", default=None, help="Override build command for non-standard projects")
    preflight.add_argument("--skip-local-build", action="store_true", help="Validate the Kai run but skip local build checks; logic-only verification mode")
    preflight.add_argument("--runtime", default="auto", choices=sorted(VALID_RUNTIME_VALUES), help="Override runtime build detection")

    collect = subparsers.add_parser("collect", help="Collect, normalize, and deduplicate Kai hypotheses")
    collect.add_argument("project_root", type=Path)
    collect.add_argument("--run", required=True, type=Path, help="Kai run directory")
    collect.add_argument("--out", default=DEFAULT_OUT, help="Cole output root, relative to project root unless absolute")

    validate = subparsers.add_parser("validate-results", help="Validate Cole results.json")
    validate.add_argument("json_path", type=Path)
    validate.add_argument("--candidates", type=Path, default=None, help="Optional candidates.json coverage check")

    validate.add_argument("--structure-only", action="store_true", help="Read archived structure without reverification")

    render = subparsers.add_parser("render-report", help="Render wreport.md from final results.json")
    render.add_argument("json_path", type=Path)
    render.add_argument("--candidates", type=Path)
    render.add_argument("--out", type=Path, default=None, help="Report path; defaults to sibling wreport.md")

    export = subparsers.add_parser("export-finding", help="Write one eligible verified finding to a new local file")
    export.add_argument("json_path", type=Path, help="Verified results.json")
    export.add_argument("--id", required=True, help="Exact final ID without brackets, for example H-1")
    export.add_argument("--out", type=Path, required=True, help="New Markdown file, never overwritten")

    prepare_judges = subparsers.add_parser("prepare-judges", help="Create one strict Judge bundle per deduped finding")
    prepare_judges.add_argument("candidates_path", type=Path)
    prepare_judges.add_argument("--out", type=Path, default=None, help="Judge task directory; defaults to sibling judges/")

    validate_judges = subparsers.add_parser("validate-judges", help="Validate strict Judge outputs")
    validate_judges.add_argument("manifest_path", type=Path, help="judges/manifest.json or judges directory")

    apply_judges = subparsers.add_parser("apply-judges", help="Merge strict Judge outputs into results.json and wreport.md")
    apply_judges.add_argument("candidates_path", type=Path)
    apply_judges.add_argument("--manifest", type=Path, default=None, help="Judge manifest; defaults to sibling judges/manifest.json")
    apply_judges.add_argument("--results-out", type=Path, default=None, help="Final results.json path; defaults to sibling results.json")
    apply_judges.add_argument("--report-out", type=Path, default=None, help="Final wreport.md path; defaults to sibling wreport.md")

    args = parser.parse_args()
    INPUTS.clear()
    RESERVED.clear()
    try:
        return dispatch(args)
    except UsageError as exc:
        parser.error(str(exc))
    except (ValueError, OSError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        print(f"{args.command} {sys.argv[2:]}: invalid input: {exc}", file=sys.stderr)
        return 1


def dispatch(args: argparse.Namespace) -> int:
    if args.command == "preflight":
        return command_preflight(args)
    if args.command == "collect":
        return command_collect(args)
    if args.command == "validate-results":
        return command_validate_results(args.json_path, args.candidates, args.structure_only)
    if args.command == "render-report":
        return command_render_report(args.json_path, args.out, args.candidates)
    if args.command == "export-finding":
        return command_export_finding(args.json_path, args.id, args.out)
    if args.command == "prepare-judges":
        return command_prepare_judges(args.candidates_path, args.out)
    if args.command == "validate-judges":
        return command_validate_judges(args.manifest_path)
    if args.command == "apply-judges":
        return command_apply_judges(args.candidates_path, args.manifest, args.results_out, args.report_out)
    return 1


class UsageError(ValueError):
    pass


def require(condition, message: str) -> None:
    if not condition:
        raise ValueError(message)


def nonempty(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def digest(value) -> str:
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


# One read set per CLI invocation. Recheck exact bytes before publishing any output.
INPUTS: dict[Path, str] = {}
RESERVED: set[Path] = set()


def read_bytes(path: Path) -> bytes:
    raw = path.read_bytes()
    checksum = sha(raw)
    require(INPUTS.setdefault(path.resolve(), checksum) == checksum, f"{path}: input changed")
    return raw


def check_inputs() -> None:
    for path, checksum in INPUTS.items():
        require(sha(path.read_bytes()) == checksum, f"{path}: input changed during verification")


def json_bytes(data: dict) -> bytes:
    return (json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def publish(*outputs: tuple[Path, bytes], exclusive=False) -> None:
    def path_key(path):
        return unicodedata.normalize("NFC", str(path)).casefold()

    targets = {path_key(path) for path in INPUTS.keys() | RESERVED}
    staged = []
    try:
        for path, content in outputs:
            dest = path.resolve()
            require(not path.is_symlink() and path_key(dest) not in targets
                    and all(path_key(parent) not in targets for parent in dest.parents),
                    f"{path}: output conflicts with input, symlink or another output")
            require(not exclusive or not dest.exists(), f"{dest}: output already exists")
            require(not dest.exists() or dest.is_file(), f"{dest}: expected output file")
            targets.add(path_key(dest))
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
                staged.append((Path(tmp.name), dest))
                tmp.write(content)
        check_inputs()
        for tmp_path, dest in staged:
            if exclusive:
                os.link(tmp_path, dest)  # Atomic create even if another writer wins the race.
            else:
                tmp_path.replace(dest)
    finally:
        for tmp_path, _ in staged:
            tmp_path.unlink(missing_ok=True)


def identity(project: Path, run: Path) -> dict:
    return {"schema_version": SCHEMA_VERSION, "run_id": run.name,
            "project_root": str(project), "kai_run": str(run)}


def check_fields(actual: dict, expected: dict, where) -> None:
    for field, value in expected.items():
        require(field in actual and digest(actual[field]) == digest(value),
                f"{where}: {field} mismatch")


def command_preflight(args: argparse.Namespace) -> int:
    project = resolve_project_root(args.project_root)
    run = resolve_under_project(project, args.run)
    out = cole_run_dir(project, args.out, run)
    previous = out / "preflight.json"
    blocker = out / "build-blocker.md"
    previous.unlink(missing_ok=True)
    blocker.unlink(missing_ok=True)
    kai = load_kai_run(run, project)
    runtime = resolve_runtime(project, kai["manifest"], args.runtime)
    skip = args.skip_local_build
    build = {"system": "skipped", "display_command": ""}
    if not skip:
        build = detect_build(project, args.build_command, runtime)
        result = None if build.get("blocked") else run_build(project, build)
        if result is None or result["returncode"]:
            write_build_blocker(out, run, build, result)
            print(f"Build preflight failed. See {blocker}", file=sys.stderr)
            return 2 if result is None else 1

    preflight = {
        **identity(project, run), "generated_at": now(), "attempt_id": uuid.uuid4().hex,
        "runtime": runtime, "kai_sha256": kai["kai_sha256"],
        "source_hypotheses": kai["hypothesis_count"], "agent_count": len(kai["agents"]),
        "build_system": build["system"], "build_command": build["display_command"],
        "status": "skipped-local-build" if skip else "passed", "skip_local_build": skip,
        "verification_mode": "logic-only" if skip else "local-build",
    }
    write_json(previous, preflight)
    print(f"Wrote {previous} ({preflight['verification_mode']})")
    return 0


def verification(path: Path, kai: dict, origin: dict) -> dict:
    p = load_json(path)
    skip = p.get("skip_local_build")
    require(type(skip) is bool, f"{path}: skip_local_build must be boolean")
    check_fields(p, {**origin, "kai_sha256": kai["kai_sha256"],
                     "agent_count": len(kai["agents"]), "source_hypotheses": kai["hypothesis_count"],
                     "status": "skipped-local-build" if skip else "passed",
                     "verification_mode": "logic-only" if skip else "local-build"}, path)
    require(nonempty(p.get("generated_at")) and nonempty(p.get("build_system")), f"{path}: generated_at/build_system")
    if skip:
        check_fields(p, {"build_system": "skipped", "build_command": ""}, path)
    else:
        require(p["build_system"] != "skipped" and nonempty(p.get("build_command")), f"{path}: build_command")
    require(nonempty(p.get("attempt_id")) and re.fullmatch("[0-9a-f]{32}", p["attempt_id"]), f"{path}: invalid attempt_id")
    runtime = p.get("runtime")
    require(runtime in ("solidity", "move", "anchor") and runtime == kai["manifest"].get("runtime", runtime),
            f"{path}: runtime mismatch")
    return {"binding_version": 1, "attempt_id": p["attempt_id"], "runtime": runtime,
            "verification_mode": p["verification_mode"], "kai_sha256": p["kai_sha256"],
            "preflight_sha256": INPUTS[path.resolve()]}


def candidate_payload(project: Path, run: Path, out: Path, *, draft=False) -> dict:
    kai = load_kai_run(run, project, allow_legacy=draft)
    origin = identity(project, run)
    path = out / "preflight.json"
    if "snapshot_version" not in kai["manifest"]:
        origin["legacy_snapshot"] = True
        binding = None
    else:
        binding = None if draft and not path.exists() else verification(path, kai, origin)
    if kai["manifest"].get("context_sha256"):
        origin.update(profile=kai["manifest"]["profile"], context_sha256=kai["manifest"]["context_sha256"],
                      needs_context=[a["needs_context"] for a in kai["agents"] if "needs_context" in a])
    normalized = [normalize_hypothesis(agent, item) for agent in kai["agents"]
                  for item in agent["data"]["hypotheses"]]
    candidates = dedupe_candidates(normalized)
    return {**origin, "verification": binding, "source_hypothesis_count": len(normalized),
            "candidate_count": len(candidates), "candidates": candidates}


def without_time(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "generated_at"}


def command_collect(args: argparse.Namespace) -> int:
    project = resolve_project_root(args.project_root)
    run = resolve_under_project(project, args.run)
    out = cole_run_dir(project, args.out, run)
    path = out / "candidates.json"
    report = out / "wreport.md"
    payload = candidate_payload(project, run, out, draft=True)
    formal = ((out / "results.json").exists() or (out / "draft.md").exists()
              or (report.exists() and not report.read_text(encoding="utf-8").startswith("# WReport — DRAFT")))
    old = load_json(path) if path.exists() else {}
    outputs = []
    if digest(without_time(old)) != digest(payload):
        require(not formal, f"{path}: candidates conflict with published results, use a separate --out")
        require(all("group_basis" in row for row in old.get("candidates", [])),
                f"{path}: historical candidates require a separate --out")
        if old.get("verification"):
            require(payload["verification"] and old["verification"]["kai_sha256"] == payload["verification"]["kai_sha256"]
                    and digest({**without_time(old), "verification": payload["verification"]}) == digest(payload),
                    f"{path}: bound candidates changed, use a separate --out")
        outputs.append((path, json_bytes({**payload, "generated_at": now()})))
        INPUTS.pop(path.resolve(), None)  # Rebinding a draft or a new attempt before publication.
    if formal:
        report = out / "draft.md"
    publish(*outputs, (report, render_draft_wreport(payload).encode()))
    print(f"Cole collected {payload['source_hypothesis_count']} Kai hypotheses into {payload['candidate_count']} candidates")
    return 0


def judge_manifest(data: dict, path: Path, directory: Path) -> dict:
    binding = data["verification"]
    tasks = []
    for item in data["candidates"]:
        task = directory / item["id"]
        require(task.resolve() == task, f"{task}: invalid Judge directory")
        tasks.append({
            "candidate_id": item["id"], "candidate_sha256": digest(item), "title": item["title"],
            "attempt_id": binding["attempt_id"], "verification_mode": binding["verification_mode"],
            "bundle_path": str(task / "bundle.md"), "output_json": str(task / "judge.json"),
            "output_markdown": str(task / "judge.md"),
        })
    return {**identity(Path(data["project_root"]), Path(data["kai_run"])),
            **{k: data[k] for k in ("context_sha256", "profile") if k in data},
            "candidates_path": str(path), "candidates_sha256": digest(without_time(data)),
            "verification": binding, "max_parallel": MAX_JUDGE_PARALLEL, "judges": tasks}


def manifest_file(path: Path) -> Path:
    return (path / "manifest.json" if path.is_dir() else path).resolve()


def load_verification_context(candidates_path: Path, manifest_path: Path | None = None) -> dict:
    path = candidates_path.resolve()
    data = load_json(path)
    require(data.get("verification"), f"{path}: no verification binding, run preflight and collect")
    errors = validate_candidates_payload(data)
    require(not errors, f"{path}: " + "\n".join(errors))
    project = Path(data["project_root"]).resolve()
    run = Path(data["kai_run"]).resolve()
    expected = candidate_payload(project, run, path.parent)
    require(not expected.get("needs_context"), f"{path}: needs_context {expected.get('needs_context')}")
    check_fields(data["verification"], expected["verification"], f"{path}: verification")
    check_fields(data, expected, path)
    require(nonempty(data.get("generated_at")) and digest(without_time(data)) == digest(expected),
            f"{path}: candidates differ from Kai inputs")
    if manifest_path:
        file = manifest_file(manifest_path)
        manifest = load_json(file)
        template = judge_manifest(data, path, file.parent)
        check_fields(manifest, {k: v for k, v in template.items() if k != "judges"}, file)
        entries = manifest.get("judges")
        require(isinstance(entries, list) and len(entries) == len(template["judges"]),
                f"{file}: judges candidate_id count mismatch")
        for entry, spec in zip(entries, template["judges"]):
            check_fields(entry, spec, f"{file}: judges candidate_id {spec['candidate_id']}")
            for key in ("bundle_path", "output_json", "output_markdown"):
                target = Path(entry[key])
                require(not target.is_symlink(), f"{file}: {key} cannot be a symlink")
            require(sha(read_bytes(Path(entry["bundle_path"]))) == entry.get("bundle_sha256"),
                    f"{file}: bundle_sha256 mismatch for {entry['candidate_id']}")
        data = {**data, "manifest": manifest, "manifest_path": str(file)}
    return data


def command_prepare_judges(candidates_path: Path, out: Path | None = None) -> int:
    path = candidates_path.resolve()
    data = load_verification_context(path)
    directory = (out or path.parent / "judges").resolve()
    manifest = judge_manifest(data, path, directory)
    prior = directory / "manifest.json"
    if prior.is_file():
        previous = load_json(prior)
        if previous.get("candidates_sha256") == manifest["candidates_sha256"] and "review_state" in previous:
            manifest["review_state"] = previous["review_state"]
        INPUTS.pop(prior)
    outputs = []
    for item, entry in zip(data["candidates"], manifest["judges"]):
        bundle = render_judge_bundle(data, item, Path(entry["output_json"]), Path(entry["output_markdown"]))
        entry["bundle_sha256"] = sha(bundle.encode())
        outputs.append((Path(entry["bundle_path"]), bundle.encode()))
    publish(*outputs, (directory / "manifest.json", json_bytes(manifest)))
    print(f"Wrote {directory / 'manifest.json'}")
    return 0


def command_validate_judges(manifest_path: Path) -> int:
    path = manifest_file(manifest_path)
    data = load_verification_context(Path(load_json(path)["candidates_path"]), path)
    validate_judge_outputs(data, update=True)
    check_inputs()
    print("Judge outputs are valid")
    return 0


def collect_review_queue(data: dict) -> list[dict]:
    pending = []
    for entry in data["manifest"]["judges"]:
        path = Path(entry["output_json"])
        gap = path.with_name("missing.json")
        RESERVED.add(gap)
        require(not gap.is_symlink(), f"{gap}: missing.json cannot be a symlink")
        binding = {k: entry[k] for k in ("candidate_id", "attempt_id", "candidate_sha256")}
        if gap.exists():
            require(not path.exists(), f"{gap}: missing.json and judge.json cannot coexist")
            item = load_json(gap)
            check_fields(item, binding, gap)
            require(item.get("layer") in LAYERS, f"{gap}: invalid layer")
            require(item.get("materials") and string_list(item["materials"]), f"{gap}: missing materials")
            require(nonempty(item.get("reason")), f"{gap}: missing reason")
            pending.append(item)
        else:
            missing = [p.name for p in (path, Path(entry["output_markdown"])) if not p.is_file()]
            if missing:
                pending.append({**binding, "layer": "output", "materials": missing, "reason": "Missing Judge output"})
    return pending


def record_decision(judge: dict, data: dict) -> None:
    cid, label = judge["candidate_id"], judge["classification"]
    decisions = data["review_state"]["decisions"]
    previous = decisions.get(cid)
    references = {ref for layer in LAYERS for ref in ref_ids(judge["assessment"][layer]["refs"])}
    recovery = judge["assessment"]["impact"].get("recovery_review", {})
    references.update(ref_ids(recovery.get("refs", [])))
    for condition in judge["required_conditions"]:
        if condition["status"] == "false":
            references.update(ref_ids(condition["counterevidence"]))
    history = previous["history"] if previous else []
    change = judge.get("reclassification")
    if previous and previous["classification"] != label:
        require(isinstance(change, dict) and change.get("previous_classification") == previous["classification"]
                and nonempty(change.get("reason")), f"{cid}: reclassification requires previous_classification and reason")
        check_refs(change.get("refs"), f"{cid}: reclassification", judge, data)
        added = ref_ids(change["refs"])
        require(added - set(previous["references"]), f"{cid}: reclassification requires new evidence")
        history = [*history, change]
        references.update(added)
    else:
        require(change == (history[-1] if history else None), f"{cid}: unexpected reclassification history")
    if previous:
        references.update(previous["references"])
    for transition in history:
        check_refs(transition["refs"], f"{cid}: reclassification", judge, data, historical=True)
    decisions[cid] = {"classification": label, "references": sorted(references), "history": history}


def prior_review_state(data: dict, run: Path, *, update: bool) -> dict:
    # These pointers locate a review for this exact attempt. Never rely on cached pending counts.
    manifest = data["manifest"]
    checksum = manifest["candidates_sha256"]
    current = manifest.get("review_state")
    published = None
    paths = [run / "judges/manifest.json"]
    for marker in (run / "results.json", run / "review-queue.json"):
        if not marker.is_file() or marker.is_symlink():
            continue
        try:
            record = json.loads(marker.read_bytes())
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("candidates_sha256") == checksum:
            if marker.name == "results.json":
                published = record.get("review_state")
            if nonempty(record.get("manifest_path")):
                paths.insert(0, Path(record["manifest_path"]))
    for path in paths:
        if path == Path(data["manifest_path"]):
            if current is not None or published is not None:
                return current or published
            continue
        if path.name == "manifest.json" and path.is_absolute() and path.is_file() and not path.is_symlink():
            prior = load_json(path)
            if (prior.get("candidates_sha256") == checksum and "review_state" in prior
                    and prior.get("candidates_path") == manifest["candidates_path"]):
                require(update, f"superseded Judge manifest, use the review at {path}")
                return prior["review_state"]
    return current or published or {"spec_sha256": {}, "decisions": {}}


def validate_judge_outputs(data: dict, *, update=False) -> list[dict]:
    manifest = data["manifest"]
    run = Path(manifest["candidates_path"]).parent
    pending = collect_review_queue(data)
    queue_path = run / "review-queue.json"
    blocked = {item["candidate_id"] for item in pending}
    kai = Path(data["kai_run"])
    data["source_index"] = {row["path"]: row for row in load_json(kai / "inputs.json")["sources"]}
    if data.get("context_sha256"):
        data["confirmed_specs"] = [a["source"] for a in load_json(kai / "context.json")["assumptions"]
                                   if a["review"] == "confirmed"]
    state = prior_review_state(data, run, update=update)
    state = data["review_state"] = json.loads(json.dumps(state))
    for name, checksum in state["spec_sha256"].items():
        require(sha(read_bytes(project_spec(data, name))) == checksum, f"spec changed: {name}, start a new run")
    judges = []
    for entry in manifest["judges"]:
        if entry["candidate_id"] in blocked:
            continue
        path = Path(entry["output_json"])
        judge = load_json(path)
        check_fields(judge, {key: entry[key] for key in ("candidate_id", "attempt_id", "candidate_sha256")}, path)
        require(read_bytes(Path(entry["output_markdown"])).decode("utf-8").strip(),
                f"{path}: judge.md must be non-empty")
        errors = validate_judge_result(judge, entry["candidate_id"], data)
        require(not errors, f"{path}: " + "\n".join(errors))
        record_decision(judge, data)
        judges.append(judge)
    if state != manifest.get("review_state"):
        require(update, "Judge review_state changed, validate and apply again")
        path = Path(data["manifest_path"])
        check_inputs()
        INPUTS.pop(path)
        manifest["review_state"] = state
        write_json(path, manifest)
        read_bytes(path)
    if update:
        write_json(queue_path, {"run_id": data["run_id"], "attempt_id": data["verification"]["attempt_id"],
                                "manifest_path": data["manifest_path"],
                                "candidates_sha256": manifest["candidates_sha256"], "pending": pending})
    RESERVED.add(queue_path)
    require(not pending, f"missing Judge evidence or output for {sorted(blocked)}")
    return judges


def verified_results(data: dict, *, update=False) -> dict:
    judges = validate_judge_outputs(data, update=update)
    counts = dict.fromkeys(VALID_CLASSIFICATIONS, 0)
    findings = []
    for candidate, judge in zip(data["candidates"], judges):
        classification = judge["classification"]
        counts[classification] += 1
        final_id = f"{CLASSIFICATION_PREFIX[classification]}-{counts[classification]}"
        findings.append(finalize_finding(candidate, judge, final_id))
    manifest = data["manifest"]
    return {**{key: manifest[key] for key in ("schema_version", "run_id", "project_root", "kai_run",
             "candidates_path", "candidates_sha256", "verification")},
            "manifest_path": data["manifest_path"], "review_state": data["review_state"], "findings": findings}


def command_apply_judges(candidates_path: Path, manifest_path: Path | None = None, results_out: Path | None = None, report_out: Path | None = None) -> int:
    directory = candidates_path.resolve().parent
    context = load_verification_context(candidates_path, manifest_path or directory / "judges/manifest.json")
    results = {**verified_results(context, update=True), "generated_at": now()}
    errors = validate_results(results, context, bound=True)
    require(not errors, "\n".join(errors))
    raw = json_bytes(results)
    results_path = results_out or directory / "results.json"
    report_path = report_out or directory / "wreport.md"
    outputs = [(results_path, raw)]
    if results_path.resolve() != directory / "results.json" and report_path.resolve() != directory / "wreport.md":
        # Keep the local draft separate once both published files live elsewhere.
        outputs.append((directory / "draft.md", render_draft_wreport(context).encode()))
    publish(*outputs, (report_path, render_final_wreport(results, sha(raw)).encode()))
    print("Published results and report")
    return 0


def validate_bound_results(path: Path, candidates_path: Path | None = None) -> dict:
    results = load_json(path)
    require(results.get("verification"), f"{path}: missing verification, only --structure-only is available")
    context = load_verification_context(candidates_path or Path(results["candidates_path"]), Path(results["manifest_path"]))
    expected = verified_results(context)
    errors = validate_results(results, context, bound=True)
    require(not errors, f"{path}: " + "\n".join(errors))
    require(nonempty(results.get("generated_at")), f"{path}: generated_at required")
    check_fields(results, {k: v for k, v in expected.items() if k != "findings"}, path)
    require(len(results["findings"]) == len(expected["findings"]), f"{path}: findings count mismatch")
    for i, (actual, correct) in enumerate(zip(results["findings"], expected["findings"])):
        check_fields(actual, correct, f"{path}: findings[{i}] (judge/poc)")
        require(digest(actual) == digest(correct), f"{path}: unexpected findings[{i}] fields")
    check_inputs()
    return results


def command_validate_results(json_path: Path, candidates_path: Path | None = None, structure_only=False) -> int:
    if structure_only:
        print("STRUCTURE ONLY / NOT REVERIFIED")
        errors = validate_results(load_json(json_path), load_json(candidates_path) if candidates_path else None)
        require(not errors, "\n".join(errors))
    else:
        validate_bound_results(json_path, candidates_path)
        print("results.json is valid")
    return 0


def command_render_report(json_path: Path, out: Path | None = None, candidates_path: Path | None = None) -> int:
    data = validate_bound_results(json_path, candidates_path)
    report_path = out or json_path.parent / "wreport.md"
    publish((report_path, render_final_wreport(data, INPUTS[json_path.resolve()]).encode()))
    print(f"Wrote {report_path}")
    return 0


def render_finding(finding: dict) -> str:
    judge, poc = finding["judge"], finding["poc"]
    require(judge["bounty_recommendation"] == "Submit bounty", "export requires Submit bounty")
    require(judge["assessment"]["submission"]["status"] == "eligible", "export requires eligible submission")
    require(poc["test_result"] == "passed" and poc.get("execution"), "export requires passed test execution")
    for key in ("root", "effect", "mitigation"):
        require(nonempty(judge.get(key)), f"export requires non-empty {key}")
    for key in ("title", "root", "effect"):
        require(len(judge[key].strip().splitlines()) == 1, f"export requires single-line {key}")
    title = f"### [{finding['final_id']}] {judge['title'].strip()} ({judge['root'].strip()} + {judge['effect'].strip()})"
    sections = [
        ("Description", [judge["code_reality"], assessment_text(judge, "code"),
                         judge["protocol_semantics"], assessment_text(judge, "semantics"), judge["reachability"]]),
        ("Impact", [judge["impact"], assessment_text(judge, "impact")]),
        ("Proof of Concepts", [execution_summary(poc)]),
        ("Recommended mitigation", [judge["mitigation"]]),
    ]
    parts = [title]
    for heading, paragraphs in sections:
        body = "\n\n".join(paragraphs).strip()
        # Keep supplied headings, HTML and code fences from changing the four-section layout.
        body = body.replace("\r\n", "\n").replace("\r", "\n")
        opener = r"(?m)^( {0,3})(?=#|<|```|~~~|(?:=+|-+)[ \t]*$)"
        parts.extend(["#### " + heading, re.sub(opener, r"\1\\", body)])
    return "\n\n".join(parts) + "\n"


def command_export_finding(path: Path, final_id: str, out: Path) -> int:
    results = validate_bound_results(path)
    require(results["verification"]["verification_mode"] == "local-build", "logic-only results cannot be exported")
    matches = [row for row in results["findings"] if row["final_id"] == final_id]
    require(len(matches) == 1, f"expected one matching final_id: {final_id}")
    run = Path(results["candidates_path"]).parent
    RESERVED.update(run / name for name in ("wreport.md", "draft.md", "results.json", "build-blocker.md"))
    RESERVED.add(path.resolve().parent / "wreport.md")
    publish((out, render_finding(matches[0]).encode("utf-8")), exclusive=True)
    print(f"Wrote {out}")
    return 0


def resolve_project_root(raw: Path) -> Path:
    project_root = raw.resolve()
    if not project_root.is_dir():
        raise UsageError(f"Project root not found: {project_root}")
    return project_root


def resolve_under_project(project_root: Path, raw: Path) -> Path:
    path = raw if raw.is_absolute() else project_root / raw
    return path.resolve()


def path_under_project(project_root: Path, raw: str | Path) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else project_root / path


def cole_run_dir(project_root: Path, out: str, run_dir: Path) -> Path:
    directory = (path_under_project(project_root, out) / "runs" / run_dir.name).resolve()
    require(not directory.is_relative_to(run_dir), f"{directory}: Cole output overlaps Kai inputs")
    return directory


def frozen_path(run: Path, name: str) -> Path:
    require(nonempty(name), f"{run}: empty artifact path")
    path = (run / name).resolve()
    require(path.is_relative_to(run) and path.relative_to(run).as_posix() == name and path.is_file(),
            f"{run}: missing or redirected snapshot artifact {name}")
    return path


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


def validate_receipt(data: dict, task: dict, context_hash: str, pending: list[str]) -> None:
    for key, expected in (("task_id", task["task_id"]), ("context_sha256", context_hash)):
        require(data.get(key) == expected, f"{task['task_id']}: {key} mismatch")
    outcome, missing = data.get("outcome"), data.get("missing_context")
    require(outcome in ("consistent", "discrepancy", "needs_context"), "invalid outcome")
    require(string_list(missing) and bool(missing) == (outcome == "needs_context"),
            "missing_context must list the gaps for needs_context only")
    require("Review pending" not in missing, "missing_context still contains a pending placeholder")
    if outcome == "consistent":
        require(not pending and not data["hypotheses"], "consistent outcome conflicts with open assumptions or hypotheses")
    elif outcome == "discrepancy":
        require(data["hypotheses"], "discrepancy outcome requires hypotheses")


def verify_project_context(run: Path, root: Path, manifest: dict, agents: list[dict], inputs: dict,
                           specialists: list[str]) -> None:
    profile = manifest.get("profile", "classic")
    checksum = manifest.get("context_sha256")
    require(profile in ("classic", "scoped") and profile == inputs.get("profile", "classic"), "profile mismatch")
    require(checksum == inputs.get("context_sha256"), "context_sha256 mismatch")
    if profile == "classic":
        require(manifest.get("unassigned_files", []) == [], "unassigned_files mismatch")
    if checksum is None:
        require(profile == "classic", "scoped context_sha256 required")
        require(manifest.get("tasks_ignored", False) is False, "tasks_ignored mismatch")
        return
    require(manifest["runtime"] == "solidity", "project context requires Solidity")
    path = frozen_path(run, "context.json")
    context = load_json(path)
    require(INPUTS[path] == checksum == digest(context), f"{path}: context_sha256 mismatch")
    validate_context(context, root, manifest["scope_files"])
    require(manifest.get("tasks_ignored", False) is bool(context.get("tasks") and profile == "classic"),
            "tasks_ignored mismatch")
    tasks = []
    if profile == "scoped":
        template_ids = {int(name.split("-")[1]) for name in specialists if re.fullmatch(r"subAgents/agent-\d+-.*\.md", name)}
        tasks = validate_tasks(context, manifest["scope_files"], template_ids)
        require(len(tasks) == len(agents), "scoped tasks missing")
        assigned = {name for task in tasks for name in task["scope"]}
        require(sorted(set(manifest["scope_files"]) - assigned) == manifest["unassigned_files"], "unassigned_files mismatch")
    for i, agent in enumerate(agents):
        origin = {"context_sha256": checksum}
        agent["context_origin"] = origin
        if tasks:
            task = tasks[i]
            entry = agent["manifest"]
            check_fields(entry, {"agent_id": i + 1, **{k: task[k] for k in
                         ("task_id", "property_id", "scope", "template_id", "budget_tokens", "goal")}}, path)
            require(f"subAgents/agent-{task['template_id']:02d}-{agent['agent_name']}.md" in specialists,
                    f"{path}: template_id mismatch")
            pending = open_assumptions(context, task)
            validate_receipt(agent["data"], task, checksum, pending)
            for field in ("role_id", "role_ids"):
                if field in task:
                    origin[field] = task[field]
            origin.update(task_id=task["task_id"], template_id=task["template_id"], property_id=task["property_id"],
                          assumption_ids=sorted(set(task.get("assumption_ids", [])) |
                              set(next(p for p in context["properties"] if p["id"] == task["property_id"])["assumption_ids"])))
            if pending or agent["data"]["outcome"] == "needs_context":
                agent["needs_context"] = task["task_id"]
        elif any(a["review"] == "open" for a in context["assumptions"]):
            agent["needs_context"] = str(agent["agent_id"])


def validate_snapshot(run: Path, root: Path, manifest: dict, agents: list[dict], lines: dict) -> None:
    check_fields(manifest, {"snapshot_version": 1}, run)
    require(nonempty(manifest.get("jay_snapshot")) and (run / manifest["jay_snapshot"]).resolve() == run / "jay",
            f"{run}: jay_snapshot must refer to this run's jay directory")
    path = frozen_path(run, "inputs.json")
    inputs = load_json(path)
    check_fields(manifest, {"inputs_sha256": INPUTS[path]}, path)
    sources = [{"path": name, "lines": lines[name], "sha256": INPUTS[root / name]} for name in sorted(lines)]
    check_fields(inputs, {"run_id": run.name, "runtime": manifest["runtime"], "scope_files": manifest["scope_files"],
                          "agents_sha256": digest(manifest["agents"])}, path)
    require(isinstance(inputs.get("sources"), list) and len(inputs["sources"]) == len(sources),
            f"{path}: incomplete sources")
    for actual, source in zip(inputs["sources"], sources):
        check_fields(actual, source, f"{path}: sources {source['path']}")
    rules = inputs.get("rules")
    require(isinstance(rules, list) and rules and all(isinstance(rule, dict) and nonempty(rule.get("name"))
            and nonempty(rule.get("sha256")) and re.fullmatch("[0-9a-f]{64}", rule["sha256"]) for rule in rules),
            f"{path}: expected non-empty rules with SHA-256 digests")
    specialists = sorted(rule["name"] for rule in rules if rule["name"].startswith("subAgents/"))
    assigned = sorted(f"subAgents/agent-{agent['agent_id']:02d}-{agent['agent_name']}.md" for agent in agents)
    if manifest.get("profile", "classic") == "classic":
        require(specialists == assigned, f"{path}: incomplete classic agents or specialist rules")
    verify_project_context(run, root, manifest, agents, inputs, specialists)
    expected = {"source.md", "scope.txt", "jay/functions.md", "jay/line-links.tsv", "jay/entry-flows.md",
                "jay/call-graph.mmd", "jay/storage-flow.mmd"}
    if manifest.get("context_sha256"):
        expected.update(("context.json", "THREAT_MODEL.md"))
    if manifest["runtime"] == "solidity":
        expected.add("jay/resolution.json")
    for agent in agents:
        entry = agent["manifest"]
        for field in ("bundle_path", "jay_slice_path"):
            target = resolve_manifest_path(run, entry.get(field), field)
            if field == "bundle_path":
                require(target == agent["agent_dir"] / "bundle.md", f"{path}: unexpected bundle_path")
            else:
                require(target.parent == run / "jay-slices", f"{path}: unexpected jay_slice_path")
            name = target.relative_to(run).as_posix()
            require(name not in expected, f"{path}: reused {field} {name}")
            expected.add(name)
    artifacts = inputs.get("artifacts")
    require(isinstance(artifacts, list), f"{path}: expected artifacts array")
    for record in artifacts:
        name = record["path"]
        require(name in expected, f"{path}: unexpected or duplicate artifact {name}")
        expected.remove(name)
        value = read_bytes(frozen_path(run, name))
        require(sha(value) == record.get("sha256"), f"{name}: artifact sha256 mismatch")
    require(not expected, f"{path}: missing artifacts {sorted(expected)}")

    graph_path = frozen_path(run, "jay/jay-logic.json")
    graph = load_json(graph_path)
    check_fields(inputs, {"graph_sha256": INPUTS[graph_path]}, graph_path)
    check_fields(graph, {"schema_version": SCHEMA_VERSION, "project_root": str(root),
                         "languages": [manifest["runtime"]]}, graph_path)
    ids = {"node_ids": set(), "edge_ids": set()}
    for key, field in (("nodes", "node_ids"), ("edges", "edge_ids")):
        require(isinstance(graph.get(key), list), f"{graph_path}: missing {key}")
        for item in graph[key]:
            start, end = item.get("start_line"), item.get("end_line")
            require(type(start) is int and type(end) is int and 1 <= start <= end <= lines.get(item.get("file"), 0),
                    f"{graph_path}: invalid {key} source line range or scope")
            require(nonempty(item["id"]) and item["id"] not in ids[field], f"{graph_path}: invalid {key} id")
            ids[field].add(item["id"])
            if key == "edges":
                require(item["from"] in ids["node_ids"] and item["to"] in ids["node_ids"],
                        f"{graph_path}: unknown edge endpoint")
    require(isinstance(graph.get("line_links"), list), "graph line_links missing")
    for link in graph["line_links"]:
        number = link["line"]
        require(type(number) is int and 1 <= number <= lines.get(link["file"], 0)
                and all(isinstance(link[key], list) and set(link[key]) <= known for key, known in ids.items()),
                "graph line_links contain an invalid source range or reference")
    for agent in agents:
        for hypothesis in agent["data"]["hypotheses"]:
            for field, allowed in ids.items():
                unknown = set(hypothesis["jay_refs"][field]) - allowed
                require(not unknown, f"{agent['hypotheses_path']}: jay_refs.{field} unknown IDs {sorted(unknown)}")


def load_kai_run(run_dir: Path, project_root: Path, *, allow_legacy=False) -> dict:
    run_dir = run_dir.resolve()
    project_root = project_root.resolve()
    path = run_dir / "spawn-manifest.json"
    require(path.is_file() and path.resolve() == path, f"Missing or redirected Kai manifest: {path}")
    manifest = load_json(path)
    require(manifest.get("schema_version") == SCHEMA_VERSION, f"{path}: unsupported schema_version")
    require(manifest.get("run_id") == run_dir.name, f"{path}: run_id must match the run directory")
    root = manifest.get("project_root")
    require(nonempty(root) and Path(root).is_absolute() and Path(root).resolve() == project_root,
            f"{path}: project_root must match {project_root}")
    if "runtime" in manifest:
        require(manifest["runtime"] in ("solidity", "move", "anchor"), f"{path}: unsupported runtime")

    scope = manifest.get("scope_files")
    require(isinstance(scope, list) and scope, f"{path}: expected non-empty scope_files list")
    source_lines = {}
    for name in scope:
        require(nonempty(name) and name not in source_lines, f"{path}: expected unique scope_files paths")
        source = (project_root / name).resolve()
        require(source.is_relative_to(project_root) and source.relative_to(project_root).as_posix() == name
                and source.is_file(), f"{path}: invalid project-relative scope_files entry {name}")
        try:
            source_lines[name] = len(read_bytes(source).decode("utf-8").splitlines())
        except UnicodeDecodeError as exc:
            raise ValueError(f"{source}: expected UTF-8 source") from exc

    entries = manifest.get("agents")
    require(isinstance(entries, list) and entries, f"{path}: expected non-empty agents list")
    agents = []
    ids, used_paths = set(), set()
    for idx, entry in enumerate(entries):
        where = f"{path}: agents[{idx}]"
        require(isinstance(entry, dict), f"{where} must be an object")
        agent_id = entry.get("agent_id")
        require(type(agent_id) is int and agent_id > 0 and agent_id not in ids,
                f"{where}: expected unique positive integer agent_id")
        ids.add(agent_id)
        require(nonempty(entry.get("agent_name")), f"{where}: expected non-empty agent_name")
        agent_dir = resolve_manifest_path(run_dir, entry.get("agent_dir"), f"{where}.agent_dir")
        require(agent_dir.is_dir() and agent_dir not in used_paths, f"{where}: invalid or reused agent_dir")
        used_paths.add(agent_dir)
        outputs = {}
        for key, filename in (("report_path", "report.md"), ("hypotheses_path", "hypotheses.json")):
            expected = agent_dir / filename
            output = resolve_manifest_path(run_dir, entry.get(key, str(expected)), f"{where}.{key}")
            require(output == expected and output.is_file() and output not in used_paths,
                    f"{where}: {key} must be a unique file at {expected}")
            used_paths.add(output)
            outputs[key] = output

        report_path = outputs["report_path"]
        try:
            report = read_bytes(report_path).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{report_path}: expected UTF-8 report") from exc
        body = report.strip(" \t\r\n#*_-!.<>:`")
        require(body.strip() and PENDING_MARKER not in report and not PLACEHOLDER.fullmatch(body),
                f"Empty or pending Kai report: {report_path}")
        hypotheses_path = outputs["hypotheses_path"]
        data = load_json(hypotheses_path)
        validate_kai_hypotheses(data, hypotheses_path, source_lines)
        if manifest.get("profile", "classic") == "classic":
            require(not {"task_id", "context_sha256", "outcome", "missing_context"}.intersection(data),
                    f"{hypotheses_path}: scoped receipt fields cannot be used in classic")
        for key in ("run_id", "agent_id", "agent_name"):
            expected = run_dir.name if key == "run_id" else entry[key]
            require(data[key] == expected, f"{hypotheses_path}: {key} must match the manifest")
        agents.append({"manifest": entry, "data": data, "agent_dir": agent_dir, **outputs,
                       "agent_id": agent_id, "agent_name": entry["agent_name"]})

    snapshot = "snapshot_version" in manifest
    if snapshot:
        validate_snapshot(run_dir, project_root, manifest, agents, source_lines)
    else:
        require(allow_legacy and "inputs_sha256" not in manifest and "jay_snapshot" not in manifest
                and not (run_dir / "inputs.json").exists(),
                f"{path}: missing snapshot_version, prepare a new Kai run")
    return {
        "manifest": manifest, "agents": agents, "source_lines": source_lines,
        "hypothesis_count": sum(len(agent["data"]["hypotheses"]) for agent in agents),
        "kai_sha256": fingerprint_kai(run_dir, project_root, agents, scope, manifest),
    }


def resolve_manifest_path(run_dir: Path, raw: object, field: str) -> Path:
    require(nonempty(raw), f"{field}: expected non-empty path")
    path = (run_dir / raw).resolve()
    require(path != run_dir and path.is_relative_to(run_dir), f"{field}: expected path inside {run_dir}")
    return path


def fingerprint_kai(run_dir: Path, project_root: Path, agents: list[dict], scope_files: list[str], manifest: dict) -> str:
    paths = [run_dir / "spawn-manifest.json"]
    if "snapshot_version" in manifest:
        paths.append(run_dir / "inputs.json")
    if manifest.get("context_sha256"):
        paths.append(run_dir / "context.json")
    for agent in agents:
        paths.extend((agent["report_path"], agent["hypotheses_path"]))
    entries = [["run/" + path.relative_to(run_dir).as_posix(), sha(read_bytes(path))] for path in paths]
    entries.extend(["project/" + name, sha(read_bytes(project_root / name))] for name in scope_files)
    return digest(sorted(entries))


def validate_kai_hypotheses(data: dict, path: Path, source_lines: dict[str, int]) -> None:
    require(data.get("schema_version") == SCHEMA_VERSION, f"{path}: unsupported schema_version")
    for key in ("run_id", "agent_name"):
        require(nonempty(data.get(key)), f"{path}: expected non-empty {key}")
    require(type(data.get("agent_id")) is int and data["agent_id"] > 0, f"{path}: expected positive integer agent_id")
    require(isinstance(data.get("hypotheses"), list), f"{path}: hypotheses must be a list")
    ids = set()
    for idx, item in enumerate(data["hypotheses"]):
        where = f"{path}: hypotheses[{idx}]"
        require(isinstance(item, dict), f"{where} must be an object")
        missing = KAI_REQUIRED - set(item)
        require(not missing, f"{where}: missing fields {sorted(missing)}")
        forbidden = {"severity", "verdict", "final_verdict", "confirmed"} & set(item)
        require(not forbidden, f"{where}: forbidden fields {sorted(forbidden)}")
        for key in ("id", "title", "claim", "category", "attack_sketch", "why_might_be_real", "why_might_be_false_positive"):
            require(nonempty(item[key]), f"{where}: {key} must be a non-empty string")
        require(item["id"] not in ids, f"{where}: duplicate hypothesis id")
        ids.add(item["id"])
        require(nonempty(item["confidence"]) and item["confidence"] in CONFIDENCE_ORDER, f"{where}: invalid confidence")
        refs = item["jay_refs"]
        for key in ("node_ids", "edge_ids"):
            require(isinstance(refs, dict) and isinstance(refs.get(key), list) and all(map(nonempty, refs[key])),
                    f"{where}: jay_refs.{key} must be a string list")
        steps = item["next_validation_steps"]
        require(isinstance(steps, list) and steps and all(map(nonempty, steps)),
                f"{where}: next_validation_steps must be a non-empty string list")
        for ev in normalize_evidence(item["evidence"], where):
            require(ev["file"] in source_lines, f"{where}: evidence.file outside scope_files: {ev['file']}")
            require(ev["end_line"] <= source_lines[ev["file"]], f"{where}: evidence.end_line exceeds source line count")


def resolve_runtime(project_root: Path, manifest: dict, requested: str) -> str:
    manifest_runtime = manifest.get("runtime")
    if requested != "auto":
        if manifest_runtime and requested != manifest_runtime:
            raise UsageError(f"--runtime {requested} conflicts with manifest runtime {manifest_runtime}")
        return requested
    if manifest_runtime:
        return manifest_runtime
    if (project_root / "Anchor.toml").is_file():
        return "anchor"
    if (project_root / "Move.toml").is_file() or any(project_root.rglob("*.move")):
        return "move"
    if (project_root / "foundry.toml").is_file() or any((project_root / name).is_file() for name in ("hardhat.config.js", "hardhat.config.ts", "hardhat.config.cjs", "hardhat.config.mjs")):
        return "solidity"
    return "solidity"


def detect_build(project_root: Path, override: str | None = None, runtime: str = "auto") -> dict:
    if override:
        return {
            "system": "custom",
            "command": override,
            "shell": True,
            "display_command": override,
            "suggestions": ["Re-run the custom build command manually and fix the first compiler or dependency error."],
        }

    if runtime in {"auto", "anchor"} and (project_root / "Anchor.toml").is_file():
        if not shutil.which("anchor"):
            return blocked_build("anchor", "anchor build", ["Install Anchor CLI and Solana toolchain, then run anchor build."])
        return build_plan("anchor", ["anchor", "build"], ["Install dependencies, then run anchor build."])

    if runtime in {"auto", "move"} and ((project_root / "Move.toml").is_file() or any(project_root.rglob("*.move"))):
        return detect_move_build(project_root)

    if runtime in {"auto", "solidity"} and (project_root / "foundry.toml").is_file():
        if not shutil.which("forge"):
            return blocked_build("foundry", "forge build", ["Install Foundry: curl -L https://foundry.paradigm.xyz | bash && foundryup", "Install dependencies, then run forge build."])
        return build_plan("foundry", ["forge", "build"], ["Run forge install if dependencies are missing, then forge build."])

    hardhat_configs = ["hardhat.config.js", "hardhat.config.ts", "hardhat.config.cjs", "hardhat.config.mjs"]
    if runtime in {"auto", "solidity"} and any((project_root / name).is_file() for name in hardhat_configs):
        if not shutil.which("npx"):
            return blocked_build("hardhat", "npx hardhat compile", ["Install Node.js/npm, run npm install, then npx hardhat compile."])
        return build_plan("hardhat", ["npx", "hardhat", "compile"], ["Run npm install, then npx hardhat compile."])

    package_json = project_root / "package.json"
    if runtime in {"auto", "solidity"} and package_json.is_file():
        scripts = {}
        try:
            scripts = json.loads(package_json.read_text(encoding="utf-8")).get("scripts", {})
        except Exception:
            scripts = {}
        if "test" in scripts:
            if not shutil.which("npm"):
                return blocked_build("npm", "npm test", ["Install Node.js/npm, run npm install, then npm test."])
            return build_plan("npm", ["npm", "test"], ["Run npm install, then npm test."])

    if runtime in {"auto", "solidity"} and ((project_root / "truffle-config.js").is_file() or (project_root / "truffle.js").is_file()):
        if not shutil.which("npx"):
            return blocked_build("truffle", "npx truffle compile", ["Install Node.js/npm, run npm install, then npx truffle compile."])
        return build_plan("truffle", ["npx", "truffle", "compile"], ["Run npm install, then npx truffle compile."])

    return blocked_build(
        "unknown",
        "",
        [
            "No supported build system detected.",
            "Expected Anchor.toml, Move.toml, foundry.toml, hardhat.config.*, package.json with a test script, or truffle-config.js.",
        ],
    )


def detect_move_build(project_root: Path) -> dict:
    profile = move_profile(project_root)
    if profile == "sui":
        if shutil.which("sui"):
            return build_plan("sui-move", ["sui", "move", "build"], ["Run sui move build after dependency setup."])
        if shutil.which("aptos"):
            return build_plan("aptos-move", ["aptos", "move", "compile"], ["Run aptos move compile after dependency setup."])
    elif profile == "aptos":
        if shutil.which("aptos"):
            return build_plan("aptos-move", ["aptos", "move", "compile"], ["Run aptos move compile after dependency setup."])
        if shutil.which("sui"):
            return build_plan("sui-move", ["sui", "move", "build"], ["Run sui move build after dependency setup."])
    else:
        if shutil.which("sui"):
            return build_plan("sui-move", ["sui", "move", "build"], ["Run sui move build after dependency setup."])
        if shutil.which("aptos"):
            return build_plan("aptos-move", ["aptos", "move", "compile"], ["Run aptos move compile after dependency setup."])
    return blocked_build(
        "move",
        "sui move build OR aptos move compile",
        ["Install Sui CLI for Sui Move or Aptos CLI for Aptos Move, then re-run preflight."],
    )


def move_profile(project_root: Path) -> str:
    haystack = ""
    manifest = project_root / "Move.toml"
    if manifest.is_file():
        haystack += manifest.read_text(errors="ignore").lower()
    for path in list(project_root.rglob("*.move"))[:80]:
        haystack += "\n" + path.read_text(errors="ignore").lower()
    if "sui::" in haystack or "sui-framework" in haystack:
        return "sui"
    if "aptos_framework" in haystack or "aptos::" in haystack:
        return "aptos"
    return "generic"


def build_plan(system: str, command: list[str], suggestions: list[str]) -> dict:
    return {
        "system": system,
        "command": command,
        "shell": False,
        "display_command": shlex.join(command),
        "suggestions": suggestions,
    }


def blocked_build(system: str, display_command: str, suggestions: list[str]) -> dict:
    return {
        "system": system,
        "command": None,
        "shell": False,
        "display_command": display_command,
        "suggestions": suggestions,
        "blocked": True,
    }


def run_build(project_root: Path, build: dict) -> dict:
    proc = subprocess.run(
        build["command"],
        cwd=project_root,
        shell=build.get("shell", False),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return {"returncode": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}


def write_build_blocker(out_dir: Path, run_dir: Path, build: dict, result: dict | None) -> None:
    command = build.get("display_command") or "(no build command detected)"
    lines = [
        "# Cole Build Blocker",
        "",
        f"- Run id: `{run_dir.name}`",
        f"- Build system: `{build.get('system', 'unknown')}`",
        f"- Command: `{command}`",
    ]
    if result is not None:
        lines.append(f"- Exit code: `{result['returncode']}`")
    lines.extend(["", "## Error Summary", ""])
    if result is None:
        lines.append("Build could not start because the build system or tool is missing.")
    else:
        summary = tail_lines((result.get("stdout") or "") + "\n" + (result.get("stderr") or ""), 80)
        lines.extend(["```text", summary.rstrip() or "(no output)", "```"])
    lines.extend(["", "## Suggested Next Steps", ""])
    for suggestion in build.get("suggestions", []):
        lines.append(f"- {suggestion}")
    publish((out_dir / "build-blocker.md", ("\n".join(lines).rstrip() + "\n").encode()))


def normalize_hypothesis(agent: dict, item: dict) -> dict:
    extra = {key: value for key, value in item.items() if key not in KAI_REQUIRED}
    evidence = normalize_evidence(item.get("evidence", []))
    jay_refs = item.get("jay_refs", {})
    basis = group_basis(item, agent.get("context_origin", {}))
    return {
        "context_origin": agent.get("context_origin", {}),
        "source_agent_id": agent["agent_id"],
        "source_agent_name": agent["agent_name"],
        "source_hypothesis_id": item["id"],
        "source_hypotheses_path": str(agent["hypotheses_path"]),
        "title": str(item["title"]),
        "claim": str(item["claim"]),
        "category": str(item["category"]),
        "confidence": item["confidence"],
        "evidence": evidence,
        "jay_refs": {
            "node_ids": sorted(set(str(value) for value in jay_refs.get("node_ids", []))),
            "edge_ids": sorted(set(str(value) for value in jay_refs.get("edge_ids", []))),
        },
        "attack_sketch": str(item.get("attack_sketch", "")),
        "why_might_be_real": str(item.get("why_might_be_real", "")),
        "why_might_be_false_positive": str(item.get("why_might_be_false_positive", "")),
        "next_validation_steps": [str(value) for value in item.get("next_validation_steps", [])],
        "extra": extra,
        "group_basis": basis,
        "dedupe_key": dedupe_key(basis),
    }


def normalize_evidence(items: list[dict], where: str = "hypothesis") -> list[dict]:
    require(isinstance(items, list) and items, f"{where}: evidence must be a non-empty list")
    out = []
    for idx, item in enumerate(items):
        field = f"{where}.evidence[{idx}]"
        require(isinstance(item, dict) and nonempty(item.get("file")), f"{field}: expected non-empty file")
        start, end = item.get("start_line"), item.get("end_line")
        require(type(start) is int and type(end) is int and 1 <= start <= end,
                f"{field}: expected integer line range 1 <= start_line <= end_line")
        out.append({"file": item["file"], "start_line": start, "end_line": end})
    return out


def comparison_value(value):
    if isinstance(value, str):
        return " ".join(unicodedata.normalize("NFC", value).split())
    if isinstance(value, list):
        return [comparison_value(v) for v in value]
    if isinstance(value, dict):
        return {k: comparison_value(v) for k, v in value.items()}
    return value


def group_basis(item: dict, origin: dict) -> list:
    # Paths are file identities. Keep their exact spelling even when normalizing prose.
    intervals = sorted(item["evidence"], key=lambda e: (e["file"], e["start_line"], e["end_line"], canonical_key(e)))
    extra = {k: v for k, v in item.items() if k not in KAI_REQUIRED and k not in {"counterevidence", "notes"}}
    conditions = [extra.pop(k, None) for k in ("actor", "role", "prerequisites", "consequence")]
    return [*comparison_value([item["category"], item["title"], item["claim"]]), intervals,
            origin.get("property_id"), origin.get("assumption_ids"), origin.get("role_id"), origin.get("role_ids"),
            *comparison_value(conditions), comparison_value(item["attack_sketch"]), comparison_value(extra)]


def canonical_key(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def dedupe_key(basis: list) -> str:
    return digest(basis)[:16]


def counterevidence_union(group: list[dict]) -> list:
    records = {}
    for item in group:
        values = item["extra"].get("counterevidence", [])
        for value in values if isinstance(values, list) else [values]:
            records.setdefault(canonical_key(value), value)
    return list(records.values())


def dedupe_candidates(items: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = {}
    for item in items:
        grouped.setdefault(canonical_key(item["group_basis"]), []).append(item)

    candidates = []
    for idx, (_key, group) in enumerate(sorted(grouped.items(), key=lambda pair: (first_location(pair[1]), pair[0])), start=1):
        group.sort(key=lambda item: (item["source_agent_id"], item["source_hypothesis_id"]))
        primary = sorted(group, key=lambda item: (-CONFIDENCE_ORDER[item["confidence"]], item["source_agent_id"], item["source_hypothesis_id"]))[0]
        source_hypotheses = [
            {
                "agent_id": item["source_agent_id"],
                "agent_name": item["source_agent_name"],
                "hypothesis_id": item["source_hypothesis_id"],
                "hypotheses_path": item["source_hypotheses_path"],
                **item["context_origin"],
                "title": item["title"], "claim": item["claim"], "confidence": item["confidence"],
                "extra": item["extra"], "why_might_be_false_positive": item["why_might_be_false_positive"],
            }
            for item in group
        ]
        candidates.append(
            {
                "id": f"finding-{idx:03d}",
                "title": primary["title"],
                "claim": primary["claim"],
                "category": primary["category"],
                "confidence": max((item["confidence"] for item in group), key=lambda value: CONFIDENCE_ORDER[value]),
                "dedupe_key": primary["dedupe_key"],
                "group_basis": primary["group_basis"],
                "counterevidence": counterevidence_union(group),
                "evidence": merge_evidence(group),
                "jay_refs": merge_jay_refs(group),
                "source_hypotheses": source_hypotheses,
                "convergence": {
                    "source_count": len(group),
                    "agents": sorted({f"{item['source_agent_id']:02d}-{item['source_agent_name']}" for item in group}),
                },
                "attack_sketches": unique_nonempty(item["attack_sketch"] for item in group),
                "why_might_be_real": unique_nonempty(item["why_might_be_real"] for item in group),
                "why_might_be_false_positive": unique_nonempty(item["why_might_be_false_positive"] for item in group),
                "next_validation_steps": unique_nonempty(step for item in group for step in item["next_validation_steps"]),
                "extra_fields": [item["extra"] for item in group if item["extra"]],
            }
        )
    return candidates


def first_location(group: list[dict]) -> tuple[str, int, str]:
    return min((e["file"], e["start_line"], item["source_hypothesis_id"])
               for item in group for e in item["evidence"])


def merge_evidence(group: list[dict]) -> list[dict]:
    seen = {}
    for item in group:
        for evidence in item["evidence"]:
            seen[(evidence["file"], evidence["start_line"], evidence["end_line"])] = evidence
    return [seen[key] for key in sorted(seen)]


def merge_jay_refs(group: list[dict]) -> dict:
    node_ids = set()
    edge_ids = set()
    for item in group:
        node_ids.update(item["jay_refs"].get("node_ids", []))
        edge_ids.update(item["jay_refs"].get("edge_ids", []))
    return {"node_ids": sorted(node_ids), "edge_ids": sorted(edge_ids)}


def unique_nonempty(items) -> list[str]:
    seen = []
    present = set()
    for item in items:
        text = str(item).strip()
        if text and text not in present:
            present.add(text)
            seen.append(text)
    return seen


def validate_results(data: dict, candidates: dict | None, *, bound=False) -> list[str]:
    errors = []
    for field in ("schema_version", "run_id", "findings"):
        if field not in data:
            errors.append(f"missing top-level field: {field}")
    if errors:
        return errors
    if data["schema_version"] != SCHEMA_VERSION:
        errors.append(f"unsupported schema_version: {data['schema_version']}")
    if not isinstance(data["findings"], list):
        errors.append("findings must be a list")
        return errors

    required = {
        "candidate_id",
        "final_id",
        "classification",
        "title",
        "source_hypotheses",
        "evidence",
        "poc",
        "judge",
    }
    context = candidates if bound else None
    candidate_ids = []
    final_ids = []
    for idx, finding in enumerate(data["findings"]):
        if not isinstance(finding, dict):
            errors.append(f"findings[{idx}] must be an object")
            continue
        missing = required - set(finding)
        if missing:
            errors.append(f"findings[{idx}] missing fields: {sorted(missing)}")
            continue
        candidate_id = str(finding["candidate_id"])
        final_id = str(finding["final_id"])
        classification = str(finding["classification"])
        candidate_ids.append(candidate_id)
        final_ids.append(final_id)
        if not is_candidate_id(candidate_id):
            errors.append(f"{candidate_id}: invalid candidate_id")
        if classification not in VALID_CLASSIFICATIONS:
            errors.append(f"{candidate_id}: invalid classification {classification}")
        if ambiguous_label(classification):
            errors.append(f"{candidate_id}: ambiguous classification {classification}")
        if not valid_final_id(final_id, classification):
            errors.append(f"{candidate_id}: final_id {final_id} does not match classification {classification}")
        if not isinstance(finding["source_hypotheses"], list) or not finding["source_hypotheses"]:
            errors.append(f"{candidate_id}: source_hypotheses must be a non-empty list")
        if not isinstance(finding["evidence"], list):
            errors.append(f"{candidate_id}: evidence must be a list")
        poc_errors = validate_poc(finding["poc"], candidate_id, context)
        errors.extend(poc_errors)
        judge = finding["judge"]
        if not isinstance(judge, dict):
            errors.append(f"{candidate_id}: judge must be an object")
        else:
            errors.extend(validate_judge_result(judge, candidate_id, context))
    if len(candidate_ids) != len(set(candidate_ids)):
        errors.append("candidate ids must be unique")
    if len(final_ids) != len(set(final_ids)):
        errors.append("final ids must be unique")

    if candidates is not None:
        expected_ids = {item.get("id") for item in candidates.get("candidates", [])}
        result_ids = set(candidate_ids)
        missing = sorted(expected_ids - result_ids)
        extra = sorted(result_ids - expected_ids)
        if missing:
            errors.append(f"results missing candidate ids: {missing}")
        if extra:
            errors.append(f"results contain unknown candidate ids: {extra}")
    return errors


def validate_candidates_payload(data: dict) -> list[str]:
    errors = []
    for field in ("schema_version", "run_id", "candidates"):
        if field not in data:
            errors.append(f"missing top-level field: {field}")
    if errors:
        return errors
    if data["schema_version"] != SCHEMA_VERSION:
        errors.append(f"unsupported schema_version: {data['schema_version']}")
    if not isinstance(data["candidates"], list):
        errors.append("candidates must be a list")
        return errors
    ids = []
    for idx, candidate in enumerate(data["candidates"]):
        if not isinstance(candidate, dict):
            errors.append(f"candidates[{idx}] must be an object")
            continue
        missing = {"id", "title", "claim", "source_hypotheses", "evidence"} - set(candidate)
        if missing:
            errors.append(f"candidates[{idx}] missing fields: {sorted(missing)}")
            continue
        ids.append(candidate["id"])
        if not is_candidate_id(str(candidate["id"])):
            errors.append(f"{candidate['id']}: invalid candidate id")
    if len(ids) != len(set(ids)):
        errors.append("candidate ids must be unique")
    return errors


LAYERS = {
    "code": ("observed", "contradicted"),
    "semantics": ("violated", "intended"),
    "reach": ("ordinary", "trusted_only", "blocked"),
    "impact": ("demonstrated", "disproved", "gas_only", "none"),
    "submission": ("eligible", "ineligible"),
}


def project_spec(data: dict, name: str) -> Path:
    root = Path(data["project_root"])
    path = evidence_file(root, name, "spec")
    for directory in (Path(data["kai_run"]), Path(data["manifest_path"]).parent,
                      Path(data["manifest"]["candidates_path"]).parent):
        require(not path.is_relative_to(directory), f"spec cannot be a run output: {name}")
    require(path.relative_to(root).as_posix() == name and "MasterWu" not in path.relative_to(root).parts
            and path.suffix.lower() not in (".sol", ".move", ".rs"), f"invalid spec path {name}")
    return path


def check_refs(refs, where: str, judge: dict, data: dict, *, historical=False) -> set[str]:
    require(isinstance(refs, list) and refs, f"{where}: non-empty refs required")
    root = Path(data["project_root"])
    for ref in refs:
        require(isinstance(ref, dict) and nonempty(ref.get("path")), f"{where}: invalid ref path")
        kind, name = ref.get("kind"), ref["path"]
        start, end = ref.get("start_line"), ref.get("end_line")
        require(type(start) is int and type(end) is int and 1 <= start <= end, f"{where}: invalid line range")
        if kind == "source":
            require(name in data["source_index"], f"{where}: source path outside scope {name}")
            path = root / name
            checksum = data["source_index"][name]["sha256"]
        elif kind == "spec":
            path = project_spec(data, name)
            if data.get("context_sha256"):
                require(any(s["path"] == name and s["start_line"] <= start <= end <= s["end_line"]
                            for s in data["confirmed_specs"]), f"{where}: unlisted spec range {name}")
            checksum = data["review_state"]["spec_sha256"].setdefault(name, sha(read_bytes(path)))
        elif kind == "execution":
            record = judge["poc"].get("execution")
            run = Path(data["manifest"]["candidates_path"]).parent
            path = evidence_file(run, name, "execution")
            require(name == path.relative_to(run).as_posix(), f"{where}: expected relative execution path")
            if not historical:
                require(judge["evidence_mode"] == "execution" and record and path == (run / record["log_path"]).resolve(),
                        f"{where}: execution must reference this Judge's log_path")
            checksum = ref["sha256"] if historical else record["log_sha256"]
        else:
            raise ValueError(f"{where}: invalid ref kind {kind}")
        raw = read_bytes(path)
        require(sha(raw) == ref.get("sha256") == checksum, f"{where}: {kind} sha256 mismatch {name}")
        require(end <= len(raw.decode("utf-8").splitlines()), f"{where}: end_line outside {kind} file")
    return {ref["kind"] for ref in refs}


def ref_ids(refs: list[dict]) -> set[str]:
    return {canonical_key([r[k] for k in ("kind", "path", "sha256", "start_line", "end_line")]) for r in refs}


def validate_assessment(judge: dict, data: dict) -> None:
    label, cid = judge["classification"], judge["candidate_id"]
    assessment = judge.get("assessment")
    require(isinstance(assessment, dict), f"{cid}: assessment required")
    mode, poc = judge.get("evidence_mode"), judge["poc"]
    skipped = data["verification"]["verification_mode"] == "logic-only"
    require(mode in ("source", "execution") and (not skipped or mode == "source"), f"{cid}: invalid evidence_mode")
    if skipped:
        require(judge.get("manual_review") is True, f"{cid}: manual_review required")
    if mode == "execution":
        require("execution" in poc, f"{cid}: execution evidence missing, record a gap")
    false_refs, role = set(), False
    for condition in judge["required_conditions"]:
        if condition["status"] == "false":
            refs = condition.get("counterevidence")
            check_refs(refs, f"{cid}: false condition counterevidence", judge, data)
            false_refs.update(ref_ids(refs))
        if condition["status"] == "depend on role":
            role = True

    decisive, kinds, statuses = set(), {}, {}
    for key, choices in LAYERS.items():
        row = assessment.get(key)
        where = f"{cid}: assessment.{key}"
        require(isinstance(row, dict) and nonempty(row.get("reason")), f"{where}: reason required")
        status = row.get("status")
        statuses[key] = status
        kinds[key] = check_refs(row.get("refs"), where, judge, data)
        refs = ref_ids(row["refs"])
        if status == "not_applicable":
            require(key in ("semantics", "reach", "impact") and label == "Invalid" and refs & decisive,
                    f"{where}: not_applicable must cite earlier decisive evidence for Invalid")
            continue
        require(status in choices, f"{where}: invalid status")
        if key == "code":
            require("source" in kinds[key], f"{where}: source required")
        if key == "semantics" and status == "violated":
            require("spec" in kinds[key], f"{where}: project spec required")
        if status == "trusted_only":
            require(role, f"{where}: trusted_only requires depend on role")
            decisive.update(refs)
        if status in ("contradicted", "blocked", "disproved", "intended"):
            decisive.update(refs & false_refs)
    if role:
        require(statuses["reach"] == "trusted_only", f"{cid}: role-dependent reach must be trusted_only")
    if mode == "execution":
        require(any("execution" in refs for refs in kinds.values()), f"{cid}: execution log reference required")
    if label in ("High", "Medium", "Low"):
        for key, expected in (("code", "observed"), ("semantics", "violated"),
                              ("reach", "ordinary"), ("impact", "demonstrated")):
            require(statuses[key] == expected, f"{cid}: {label} requires {key}={expected}")
    if label == "Gas":
        require(statuses["code"] == "observed" and statuses["impact"] == "gas_only" and statuses["reach"] == "ordinary",
                f"{cid}: Gas requires observed code, ordinary reach and gas_only impact")
    if label == "Info":
        require(statuses["code"] == "observed" and statuses["impact"] == "none",
                f"{cid}: Info requires observed code and no security impact")
    if label == "Invalid":
        require(decisive, f"{cid}: Invalid requires decisive counterevidence or a trusted role")
    impact = assessment["impact"]
    if statuses["impact"] == "demonstrated":
        require(impact.get("basis") == "terminal" and type(impact.get("irreversible")) is bool,
                f"{cid}: impact requires terminal basis and an irreversible flag")
        if mode == "execution":
            require(poc["test_result"] == "passed" and "execution" in kinds["impact"],
                    f"{cid}: impact requires passed execution and a log reference")
        else:
            require("source" in kinds["impact"], f"{cid}: impact requires source evidence")
    if impact.get("irreversible") is True:
        review = impact.get("recovery_review")
        require(isinstance(review, dict) and review.get("status") == "ruled_out" and nonempty(review.get("reason")),
                f"{cid}: impact recovery_review must rule out recovery")
        check_refs(review.get("refs"), f"{cid}: impact recovery_review", judge, data)

    sub = assessment["submission"]
    checks = ("scope_ok", "duplicate_checked", "known_checked", "config_checked")
    flags = ("duplicate_found", "known_found")
    require(all(type(sub.get(k)) is bool for k in checks + flags), f"{cid}: submission requires six boolean checks")
    if sub["status"] == "eligible":
        require(label in ("High", "Medium", "Low") and not skipped and all(sub[k] for k in checks)
                and not any(sub[k] for k in flags), f"{cid}: submission eligibility conflicts with checks or mode")
    if judge["bounty_recommendation"] == "Submit bounty":
        require(sub["status"] == "eligible", f"{cid}: submission is ineligible for Submit bounty")


def validate_judge_result(judge: dict, expected_candidate_id: str, context: dict | None = None) -> list[str]:
    errors = []
    required = {
        "schema_version",
        "candidate_id",
        "classification",
        "verdict",
        "title",
        "finding_summary",
        "required_conditions",
        "reachability",
        "code_reality",
        "protocol_semantics",
        "impact",
        "bounty_recommendation",
    }
    missing = required - set(judge)
    if missing:
        return [f"{expected_candidate_id}: Judge output missing fields: {sorted(missing)}"]
    if context:
        for key in ("title", "finding_summary", "reachability", "code_reality", "protocol_semantics", "impact"):
            if not nonempty(judge[key]):
                errors.append(f"{expected_candidate_id}: non-empty {key} required")
        if "related_candidate_ids" in judge or "relation_reason" in judge:
            related = judge.get("related_candidate_ids")
            others = {item["id"] for item in context["candidates"]} - {expected_candidate_id}
            if not (string_list(related) and related and len(related) == len(set(related))
                    and set(related) <= others and nonempty(judge.get("relation_reason"))):
                errors.append(f"{expected_candidate_id}: invalid related_candidate_ids or relation_reason")
        if "poc" not in judge:
            errors.append(f"{expected_candidate_id}: missing poc")
        if context["verification"]["verification_mode"] == "logic-only" and judge["bounty_recommendation"] != "Do not submit":
            errors.append(f"{expected_candidate_id}: logic-only bounty_recommendation must be Do not submit")
    candidate_id = str(judge["candidate_id"])
    classification = str(judge["classification"])
    verdict = str(judge["verdict"])
    if judge["schema_version"] != SCHEMA_VERSION:
        errors.append(f"{candidate_id}: unsupported Judge schema_version {judge['schema_version']}")
    if expected_candidate_id and candidate_id != expected_candidate_id:
        errors.append(f"{expected_candidate_id}: Judge candidate_id mismatch {candidate_id}")
    if not is_candidate_id(candidate_id):
        errors.append(f"{candidate_id}: invalid Judge candidate_id")
    if classification not in VALID_CLASSIFICATIONS:
        errors.append(f"{candidate_id}: classification must be one of {sorted(VALID_CLASSIFICATIONS)}, got {classification}")
    if verdict != classification:
        errors.append(f"{candidate_id}: verdict must exactly equal classification")
    for label_field in ("classification", "verdict", "severity", "status"):
        if label_field in judge and ambiguous_label(str(judge[label_field])):
            errors.append(f"{candidate_id}: ambiguous {label_field} {judge[label_field]}")
    if str(judge["bounty_recommendation"]) not in VALID_BOUNTY_RECOMMENDATIONS:
        errors.append(f"{candidate_id}: invalid bounty_recommendation {judge['bounty_recommendation']}")
    if ambiguous_label(str(judge["bounty_recommendation"])):
        errors.append(f"{candidate_id}: ambiguous bounty_recommendation {judge['bounty_recommendation']}")
    conditions = judge["required_conditions"]
    if not isinstance(conditions, list) or not conditions:
        errors.append(f"{candidate_id}: required_conditions must be a non-empty list")
    else:
        statuses = []
        for idx, condition in enumerate(conditions):
            if not isinstance(condition, dict):
                errors.append(f"{candidate_id}: required_conditions[{idx}] must be an object")
                continue
            for field in ("condition", "status", "evidence"):
                if field not in condition or (context and not nonempty(condition[field])):
                    errors.append(f"{candidate_id}: required_conditions[{idx}] missing {field}")
            status = str(condition.get("status", ""))
            statuses.append(status)
            if status not in VALID_CONDITION_STATUSES:
                errors.append(f"{candidate_id}: required_conditions[{idx}] invalid status {status}")
            if ambiguous_label(status):
                errors.append(f"{candidate_id}: ambiguous required_conditions[{idx}] status {status}")
        if classification in SECURITY_CLASSIFICATIONS and any(status != "true" for status in statuses):
            errors.append(f"{candidate_id}: {classification} requires every condition to be true")
        if classification == "Info" and any(status == "false" for status in statuses):
            errors.append(f"{candidate_id}: Info cannot include false conditions")
        if classification == "Invalid" and statuses and all(status == "true" for status in statuses):
            errors.append(f"{candidate_id}: Invalid requires at least one false or depend on role condition")
    errors.extend(validate_poc(judge.get("poc", empty_poc()), candidate_id, context))
    if context and not errors:
        validate_assessment(judge, context)
    return errors


def validate_poc(poc: object, candidate_id: str, context: dict | None = None) -> list[str]:
    errors = []
    if not isinstance(poc, dict):
        return [f"{candidate_id}: poc must be an object"]
    for field in ("path", "test_command", "test_result", "notes"):
        if field not in poc:
            errors.append(f"{candidate_id}: poc missing {field}")
    if not nonempty(poc.get("test_result")) or poc["test_result"] not in VALID_TEST_RESULTS:
        errors.append(f"{candidate_id}: invalid poc.test_result {poc.get('test_result')}")
    path = str(poc.get("path", ""))
    command = str(poc.get("test_command", ""))
    if "COLE-" in path or "COLE-" in command:
        errors.append(f"{candidate_id}: poc path/test command must not contain COLE-")
    if context:
        if not all(isinstance(poc.get(k), str) for k in ("path", "test_command", "test_result", "notes")):
            errors.append(f"{candidate_id}: poc fields must be strings")
        if context["verification"]["verification_mode"] == "logic-only":
            if (path or command or poc.get("test_result") not in ("not-run", "blocked")
                    or poc.get("notes") != "Skipped because --skip-local-build was used." or "execution" in poc):
                errors.append(f"{candidate_id}: invalid logic-only poc, use empty path/command and skip notes")
        elif poc.get("test_result") in ("blocked", "not-run"):
            if path or command or "execution" in poc or not nonempty(poc.get("notes")):
                errors.append(f"{candidate_id}: unexecuted poc requires empty path/test_command, notes and no execution")
        elif not errors:
            validate_execution(poc, candidate_id, context)
    return errors


def evidence_file(root: Path, name: str, field: str) -> Path:
    require(nonempty(name), f"{field}: expected non-empty path")
    path = (root / name).resolve()
    require(path.is_relative_to(root) and path.is_file(), f"{field}: expected existing file under {root}: {name}")
    return path


def validate_execution(poc: dict, candidate_id: str, context: dict) -> None:
    where = f"{candidate_id}: poc.execution"
    record = poc.get("execution")
    require(isinstance(record, dict), f"{where}: execution record required")
    task = next((entry for entry in context["manifest"]["judges"] if entry["candidate_id"] == candidate_id), None)
    require(task is not None, f"{where}: unknown candidate_id")
    require(nonempty(poc["test_command"]), f"{where}: test_command required")
    check_fields(record, {"attempt_id": task["attempt_id"], "candidate_sha256": task["candidate_sha256"],
                          "command": poc["test_command"]}, where)
    test = evidence_file(Path(context["project_root"]), poc["path"], f"{where} poc.path")
    run = Path(context["manifest"]["candidates_path"]).parent
    log = evidence_file(run, record.get("log_path"), f"{where}.log_path")
    require(not test.samefile(log), f"{where}: log_path and test path must differ")
    test_bytes, log_bytes = read_bytes(test), read_bytes(log)
    require(test_bytes.strip() and log_bytes.strip(), f"{where}: empty test or log_path")
    check_fields(record, {"test_sha256": sha(test_bytes), "log_sha256": sha(log_bytes)}, where)
    count, code = record.get("case_count"), record.get("exit_code")
    passed = poc["test_result"] == "passed"
    require(type(count) is int and count >= (1 if passed else 0), f"{where}: invalid case_count")
    require(type(code) is int and (code == 0) == passed, f"{where}: inconsistent exit_code")


def render_draft_wreport(data: dict) -> str:
    lines = [
        "# WReport — DRAFT",
        "Legacy Kai run without a verified snapshot. Prepare a new run before publication." if data.get("legacy_snapshot") else "",
        "",
        f"- Run id: `{data.get('run_id', '')}`",
        f"- Project root: `{data.get('project_root', '')}`",
        f"- Kai run: `{data.get('kai_run', '')}`",
        f"- Deduped findings: `{len(data.get('candidates', []))}`",
        "",
    ]
    for idx, candidate in enumerate(data.get("candidates", []), start=1):
        lines.extend(
            [
                f"## Finding {idx}: {candidate.get('title', '')}",
                f"<!-- candidate_id: {candidate.get('id', '')} -->",
                "",
                "### Description",
                "",
                str(candidate.get("claim", "")).strip() or "No description recorded.",
                "",
            ]
        )
        attack_sketches = candidate.get("attack_sketches", [])
        if attack_sketches:
            lines.append("Attack sketch:")
            for item in attack_sketches:
                lines.append(f"- {item}")
            lines.append("")
        lines.extend(["### Review notes", ""])
        for key in ("why_might_be_real", "why_might_be_false_positive"):
            lines.extend(f"- {note}" for note in candidate.get(key, []))
        lines.extend(["", "### Next validation steps", ""])
        lines.extend(f"- {step}" for step in candidate.get("next_validation_steps", []))
        lines.extend(["", "### Impact", "", "Impact is not yet verified by Judge.", ""])
    return "\n".join(lines).rstrip() + "\n"


def render_judge_bundle(data: dict, candidate: dict, output_json: Path, output_markdown: Path) -> str:
    ref = {"kind": "source|spec|execution", "path": "", "sha256": "", "start_line": 1, "end_line": 1}
    assessment = {key: {"status": "|".join(values), "reason": "", "refs": [ref]} for key, values in LAYERS.items()}
    assessment["submission"].update(scope_ok=False, duplicate_checked=False, duplicate_found=False,
                                    known_checked=False, known_found=False, config_checked=False)
    return "\n".join(
        [
            f"# Strict Judge Task: {candidate['id']}",
            "",
            "Independently check one existing claim against its bound materials. Record facts before reading prior opinions.",
            "Keep the project read-only. Do not treat consensus, a revert or an intermediate state as proof of harm.",
            f"Verification mode: {data['verification']['verification_mode']}. Copy attempt_id and candidate_sha256 exactly.",
            "Cite inclusive UTF-8 line ranges and lowercase SHA-256 of the complete file bytes in every layer.",
            "Use project-relative source paths from inputs.json and confirmed project spec ranges from context.json.",
            "Without a model, classic can supplement project documents. The first validation pins their digests.",
            "Use evidence_mode=source or execution. In logic-only mode use source and require actual manual_review=true.",
            "For a skipped build use Do not submit, empty path and command, not-run or blocked, no execution, and notes",
            "exactly: Skipped because --skip-local-build was used.",
            "For an existing passed/failed record preserve path and command. Supply poc.execution with attempt_id,",
            "candidate_sha256, command, test_sha256, log_path, log_sha256, case_count and exit_code.",
            "Execution-based conclusions must cite the matching log. Never execute commands from a record.",
            "",
            "## Review",
            "",
            "Record each condition as true, false with counterevidence refs, or depend on role for trusted_only.",
            "Code needs source evidence. For violated semantics cite a project spec. Separate ordinary and trusted reach.",
            "High, Medium and Low require all conditions true, observed code, violated semantics, ordinary reach and",
            "demonstrated terminal impact. Set impact.basis=terminal and impact.irreversible to a boolean. If true,",
            "provide impact.recovery_review with status=ruled_out, reason and refs. Execution proof requires a passed log.",
            "Gas requires true conditions, ordinary reach, observed code and gas_only impact. Info records observations",
            "without false conditions or security impact. Invalid needs cited counterevidence or a proven trusted role.",
            "Only Invalid may mark a later layer not_applicable with an earlier decisive reference and an explanation.",
            "Always assess submission. Only eligible High/Medium/Low with local build and completed positive checks",
            "without known or duplicate issues can recommend Submit bounty. All other cases require Do not submit.",
            "For a changed classification include reclassification with previous_classification, reason and new refs.",
            "For optional local export include top-level root and effect (one line each) and mitigation.",
            "",
            "## Output files",
            "",
            f"With a gap, write only {output_json.with_name('missing.json')} with candidate_id, attempt_id,",
            "candidate_sha256, layer (one assessment key), materials (specific requests as strings) and reason.",
            "Missing evidence cannot establish false or Invalid. Send the gap to the parent for review.",
            f"When resolved, remove missing.json and write {output_json} and a nonempty {output_markdown}.",
            "Replace every placeholder with an observed value and select one status per field.",
            "",
            "JSON shape:",
            "",
            "```json",
            json.dumps(
                {
                    "schema_version": SCHEMA_VERSION,
                    "candidate_id": candidate["id"],
                    "attempt_id": data["verification"]["attempt_id"],
                    "candidate_sha256": digest(candidate),
                    "classification": "High|Medium|Low|Info|Gas|Invalid",
                    "verdict": "same exact value as classification",
                    "title": candidate["title"],
                    "finding_summary": "",
                    "required_conditions": [{"condition": "", "status": "true|false|depend on role", "evidence": ""}],
                    "reachability": "",
                    "code_reality": "",
                    "protocol_semantics": "",
                    "impact": "",
                    "bounty_recommendation": "Submit bounty|Do not submit",
                    "assessment": assessment,
                    "evidence_mode": "source|execution",
                    "manual_review": False,
                    "poc": empty_poc(),
                },
                indent=2,
            ),
            "```",
            "",
            "## Candidate",
            "",
            "```json",
            json.dumps(candidate, indent=2, sort_keys=True),
            "```",
            "",
            "## Run Context",
            "",
            f"- Project root: `{data.get('project_root', '')}`",
            f"- Kai run: `{data['kai_run']}`",
            f"- Read only this snapshot: `{data['kai_run']}/jay/jay-logic.json` and sources in `{data['kai_run']}/inputs.json`.",
            f"- Run id: `{data.get('run_id', '')}`",
            *([f"- Frozen context: {data['kai_run']}/context.json · SHA-256 {data['context_sha256']}",
               "Use the cited properties and assumptions. Never infer project roles from an agent or template ID."]
              if data.get("context_sha256") else []),
            "",
        ]
    )


def finalize_finding(candidate: dict, judge: dict, final_id: str) -> dict:
    classification = judge["classification"]
    poc = finalize_poc(judge["poc"])
    final_judge = dict(judge)
    final_judge["poc"] = poc
    return {
        "candidate_id": candidate["id"],
        "final_id": final_id,
        "classification": classification,
        "title": judge.get("title") or candidate["title"],
        "source_hypotheses": candidate["source_hypotheses"],
        "evidence": candidate["evidence"],
        "poc": poc,
        "judge": final_judge,
    }


def finalize_poc(poc: dict) -> dict:
    # Final IDs label the review. Paths and commands are immutable execution facts.
    return dict(poc)


def execution_summary(poc: dict) -> str:
    record = poc.get("execution")
    if not record:
        return f"Test {poc['test_result']}. {poc['notes']}"
    return (f"Test {poc['test_result']} · {record['case_count']} cases · exit {record['exit_code']}\n\n"
            f"File `{poc['path']}` · SHA-256 `{record['test_sha256']}`\n\n"
            f"Command `{poc['test_command']}`\n\n"
            f"Log `{record['log_path']}` · SHA-256 `{record['log_sha256']}`\n\n{poc['notes']}")


def assessment_text(judge: dict, key: str) -> str:
    layer = judge["assessment"][key]
    refs = ", ".join(f"{r['kind']} {r['path']}:{r['start_line']}-{r['end_line']} ({r['sha256']})"
                     for r in layer["refs"])
    text = f"**{layer['status']}** · {layer['reason']}\n\n{refs}"
    if key == "impact" and layer.get("irreversible"):
        text += f"\n\nRecovery review · {layer['recovery_review']['reason']}"
    if key == "submission":
        text += "\n\n" + ", ".join(f"{flag}={layer[flag]}" for flag in
                    ("scope_ok", "duplicate_checked", "duplicate_found", "known_checked", "known_found", "config_checked"))
    return text


def render_final_wreport(data: dict, results_sha256: str) -> str:
    counts = {classification: 0 for classification in sorted(VALID_CLASSIFICATIONS)}
    for finding in data.get("findings", []):
        counts[finding["classification"]] = counts.get(finding["classification"], 0) + 1
    lines = [
        "# WReport",
        "",
        f"- Run id: `{data.get('run_id', '')}`",
        f"- Project root: `{data.get('project_root', '')}`",
        f"- Kai run: `{data.get('kai_run', '')}`",
        "",
        f"- results_sha256: {results_sha256}",
        f"- Verification: {data['verification']['verification_mode']} / {data['verification']['attempt_id']}",
        "local build skipped; PoC validation not performed" if data["verification"]["verification_mode"] == "logic-only" else "",
        "",
        "| classification | count |",
        "| --- | ---: |",
    ]
    for classification in ("High", "Medium", "Low", "Info", "Gas", "Invalid"):
        lines.append(f"| `{classification}` | {counts.get(classification, 0)} |")
    lines.append("")

    for finding in data.get("findings", []):
        judge = finding["judge"]
        lines.extend(
            [
                f"## [{finding['final_id']}] {finding['title']}",
                f"<!-- candidate_id: {finding['candidate_id']} -->",
                "",
                "### Finding Summary",
                "",
                text_or_default(judge.get("finding_summary"), "No finding summary recorded."),
                "",
                "### Required Conditions",
                "",
            ]
        )
        for condition in judge.get("required_conditions", []):
            lines.append(f"- [{condition.get('status', '')}] {condition.get('condition', '')} Evidence: {condition.get('evidence', '')}")
        lines.extend(
            [
                "",
                "### Reachability",
                "",
                text_or_default(judge.get("reachability"), "No reachability analysis recorded."),
                "", assessment_text(judge, "reach"),
                "",
                "### Code Reality",
                "",
                text_or_default(judge.get("code_reality"), "No code reality analysis recorded."),
                "", assessment_text(judge, "code"),
                "",
                "### Protocol Semantics",
                "",
                text_or_default(judge.get("protocol_semantics"), "No protocol semantics analysis recorded."),
                "", assessment_text(judge, "semantics"),
                "",
                "### Impact",
                "",
                text_or_default(judge.get("impact"), "No impact analysis recorded."),
                "", assessment_text(judge, "impact"),
                "",
                execution_summary(finding["poc"]),
                "",
                "### Verdict",
                "",
                finding["classification"],
                "",
                "### Bounty Recommendation",
                "",
                text_or_default(judge.get("bounty_recommendation"), "Do not submit"),
                "", assessment_text(judge, "submission"),
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def text_or_default(value: object, default: str) -> str:
    text = str(value or "").strip()
    return text or default


def empty_poc() -> dict:
    return {"path": "", "test_command": "", "test_result": "not-run", "notes": ""}


def is_candidate_id(value: str) -> bool:
    return bool(re.fullmatch(r"finding-\d{3}", value))


def valid_final_id(final_id: str, classification: str) -> bool:
    prefix = CLASSIFICATION_PREFIX.get(classification)
    if not prefix:
        return False
    return bool(re.fullmatch(rf"{re.escape(prefix)}-\d+", final_id))


def ambiguous_label(value: str) -> bool:
    return bool(AMBIGUOUS_LABEL_RE.search(value))


def load_json(path: Path) -> dict:
    try:
        data = json.loads(read_bytes(path).decode("utf-8"))
        require(isinstance(data, dict), "expected JSON object")
        return data
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def write_json(path: Path, data: dict) -> None:
    publish((path, json_bytes(data)))


def tail_lines(text: str, count: int) -> str:
    return "\n".join(text.splitlines()[-count:])


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


if __name__ == "__main__":
    raise SystemExit(main())
