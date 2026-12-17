#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "skills/jay-logic/scripts/jay_logic.py"


def run_cli(*args: object, error: str = "") -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], text=True, capture_output=True)
    assert proc.returncode == (1 if error else 0), (args, proc)
    assert error.lower() in proc.stderr.lower() and "Traceback" not in proc.stderr, (error, proc)


def load(path: str | Path) -> dict:
    return json.loads(Path(path).read_text())


def assert_has_edge(graph: dict, edge_type: str, target_name: str) -> None:
    nodes = {node["id"]: node for node in graph["nodes"]}
    for edge in graph["edges"]:
        if edge["type"] == edge_type and nodes[edge["to"]]["name"] == target_name:
            return
    raise AssertionError(f"missing edge type {edge_type} to {target_name}")


def assert_has_function(graph: dict, name: str) -> dict:
    for node in graph["nodes"]:
        if node["type"] == "function" and node["name"] == name:
            return node
    raise AssertionError(f"missing function {name}")


def assert_owner_edge(graph: dict, kind: str, symbol: str, owners: set[str]) -> None:
    nodes = {node["id"]: node for node in graph["nodes"]}
    found = []
    for edge in graph["edges"]:
        origin, target = nodes[edge["from"]], nodes[edge["to"]]
        if edge["type"] != kind or target["name"] != symbol:
            continue
        assert origin["parent_id"] == target["parent_id"], edge
        assert origin["file"] == target["file"] == edge["file"], edge
        found.append(nodes[target["parent_id"]]["name"])
    assert sorted(found) == sorted(owners), (kind, symbol, found)


def test_declaration_owners() -> None:
    template = """contract NAME {
    uint256 public count;
    event Updated(uint256 value);
    function record() internal { emit Updated(count); }
    function set() external { count = 1; record(); }
}
"""
    with tempfile.TemporaryDirectory() as raw:
        project = Path(raw)
        for name in ("A", "B"):
            (project / f"{name}.sol").write_text(template.replace("NAME", name))
        (project / "Both.sol").write_text(template.replace("NAME", "C") + template.replace("NAME", "D"))
        relations = []
        for files in (["A.sol", "B.sol"], ["B.sol", "A.sol"], ["Both.sol"]):
            run_cli("build", project, "--lang", "solidity", "--files", *files)
            graph = load(project / "MasterWu/Jay/jay-logic.json")
            owners = {"A", "B"} if len(files) == 2 else {"C", "D"}
            for kind, symbol in (("writes", "count"), ("reads", "count"), ("calls", "record"), ("emits", "Updated")):
                assert_owner_edge(graph, kind, symbol, owners)
            relations.append({(e["from"], e["to"], e["type"], e["start_line"]) for e in graph["edges"]})
        assert relations[0] == relations[1]
        (project / "Interface.sol").write_text(
            "interface Counter {\n event Updated(uint256 value);\n function value() external view returns (uint);\n}\n")
        run_cli("build", project, "--lang", "solidity", "--files", "Interface.sol", "A.sol")
        graph = load(project / "MasterWu/Jay/jay-logic.json")
        nodes = {n["id"]: n for n in graph["nodes"]}
        assert sorted(nodes[n["parent_id"]]["name"] for n in nodes.values()
                      if n["type"] == "event" and n["name"] == "Updated") == ["A", "Counter"]
        assert not any(n["type"] == "function" and n["file"] == "Interface.sol" for n in nodes.values())
        assert_owner_edge(graph, "emits", "Updated", {"A"})
        # v1 IDs replace spaces with underscores. Distinct declarations must not collapse.
        conflicting = ["With Space.sol", "With_Space.sol"]
        for name in conflicting:
            (project / name).write_text(template.replace("NAME", "Duplicate"))
        run_cli("build", project, "--lang", "solidity", "--files", *conflicting, error="node id")


def test_solidity_resolution() -> None:
    source = """contract Base {
    function inherited() internal {}
}
contract C is Base {
    uint256 public count;
    function choose(uint256 x) internal {}
    function choose(address x) internal {}
    function helper() internal {}
    function helper(uint256 x) internal {}
    function inspect(uint256 x) external {
        choose(x);
        helper();
        inherited();
        this.compare();
        /*
        helper(5); count = 8;
        */
        string memory text = "count = 9; choose(x);";
    }
    function shadowParam(uint256 count) external pure { count++; }
    function shadowLocal() external pure {
        uint256 count = 1;
        count++;
    }
    function compare() external view returns (bool) { return count == 1; }
    function guard() external view { require(count == 1); }
    function change() external {
        if (count == 2) count = 3;
        count += 1;
        ++count;
        delete count;
    }
}
"""
    with tempfile.TemporaryDirectory() as raw:
        project = Path(raw)
        (project / "C.sol").write_text(source)
        run_cli("build", project, "--lang", "solidity")
        out = project / "MasterWu/Jay"
        graph = load(out / "jay-logic.json")
        nodes = {n["id"]: n for n in graph["nodes"]}
        edges = graph["edges"]
        calls = [e for e in edges if e["type"] == "calls"]
        assert len(calls) == 1, calls
        target = nodes[calls[0]["to"]]
        assert target["name"] == "helper" and target["metadata"]["parameter_count"] == 0
        assert nodes[calls[0]["from"]]["name"] == "inspect" and calls[0]["start_line"] == 12
        dotted = [e for e in edges if e["type"] == "external_call"]
        assert len(dotted) == 1 and dotted[0]["confidence"] == "low"
        assert nodes[dotted[0]["to"]]["name"] == "this.compare"

        state = [(e["type"], e["start_line"]) for e in edges if nodes[e["to"]]["name"] == "count"]
        assert sorted(state) == sorted([("reads", 25), ("guards", 26), ("state_transition", 28),
                                       ("writes", 28), ("writes", 29), ("writes", 30), ("writes", 31)]), state
        entries = (out / "entry-flows.md").read_text()
        assert assert_has_function(graph, "compare")["metadata"]["entry_point"] is False
        assert "## inspect " in entries and "## change " in entries
        for name in ("shadowParam", "shadowLocal", "compare", "guard"):
            assert f"## {name} " not in entries

        resolution = load(out / "resolution.json")
        assert resolution["schema_version"] == graph["schema_version"] == "1.0.0"
        diagnostics = resolution["diagnostics"]
        keys = [(d["file"], d["line"], d["owner_id"], d["symbol"], d["reason"]) for d in diagnostics]
        assert keys == sorted(keys)
        for d in diagnostics:
            assert d["file"] == "C.sol" and d["symbol"] in source.splitlines()[d["line"] - 1], d
            assert d["reason"] in {"ambiguous", "unresolved", "shadowing", "unsupported"}
            assert d["candidate_ids"] == sorted(set(d["candidate_ids"]))
            assert all(cid in nodes for cid in d["candidate_ids"])
        owner = assert_has_function(graph, "inspect")["parent_id"]
        assert ("C.sol", 11, owner, "choose", "ambiguous") in keys
        assert ("C.sol", 13, owner, "inherited", "unresolved") in keys
        assert any(d["symbol"] == "count" and d["reason"] == "shadowing" for d in diagnostics)
        overload = next(d for d in diagnostics if d["line"] == 11 and d["symbol"] == "choose")
        assert len(overload["candidate_ids"]) == 2
        assert {nodes[cid]["name"] for cid in overload["candidate_ids"]} == {"choose"}


def test_uncertain_references() -> None:
    source = """contract Base {
    function pick(uint n) internal {}
}
contract Derived is Base {
    uint count=0;
    function pick(address a) internal {}
    function check(uint n) internal { pick(n); }
    function transform(function(uint) internal returns (uint) callback, uint count) internal {
        count = callback(count);
    }
    function local() internal {
        uint
            count = 0;
        count++;
    }
    function increment() internal { count++; }
}
"""
    with tempfile.TemporaryDirectory() as raw:
        project = Path(raw)
        (project / "Derived.sol").write_text(source)
        run_cli("build", project, "--lang", "solidity")
        out = project / "MasterWu/Jay"
        graph = load(out / "jay-logic.json")
        assert [e["start_line"] for e in graph["edges"] if e["type"] == "writes"] == [16]
        assert not any(e["type"] == "calls" for e in graph["edges"])
        issues = load(out / "resolution.json")["diagnostics"]
        assert any(d["line"] == 7 and d["symbol"] == "pick" for d in issues)


def test_strict_validation(graph: dict) -> None:
    assert set(graph) == {"schema_version", "generated_at", "project_root", "languages",
                          "nodes", "edges", "line_links", "stats"}
    with tempfile.TemporaryDirectory() as raw:
        path = Path(raw) / "graph.json"
        # Offline validation must not dereference the project's original source paths.
        text = json.dumps({**graph, "project_root": str(path.parent / "missing")})
        path.write_text(text)
        run_cli("validate", path)
        run_cli("validate", path, "--strict")
        path.write_text(json.dumps({**json.loads(text), "line_links": []}))
        run_cli("validate", path)
        run_cli("validate", path, "--strict", error="line_links")
        for section, key, value, error in (
            ("nodes", "parent_id", "missing", "parent"),
            ("nodes", "start_line", True, "line"),
            ("nodes", "end_line", None, "line"),
            ("edges", "to", "missing", "edge"),
            ("edges", "end_line", 0, "line"),
            ("edges", "start_line", "1", "line"),
            ("stats", "functions", -1, "stats"),
            ("line_links", "node_ids", ["missing"], "line_links"),
            ("line_links", "node_ids", [], "line_links"),
        ):
            data = json.loads(text)
            item = data[section] if section == "stats" else data[section][0]
            item[key] = value
            path.write_text(json.dumps(data))
            run_cli("validate", path, "--strict", error=error)


def main() -> int:
    if len(sys.argv) != 4:
        print("Usage: test_jay_logic.py <solidity-json> <move-json> <anchor-json>", file=sys.stderr)
        return 2
    solidity = load(sys.argv[1])
    move = load(sys.argv[2])
    anchor = load(sys.argv[3])

    deposit = assert_has_function(solidity, "deposit")
    assert deposit["start_line"] > 0 and deposit["end_line"] >= deposit["start_line"]
    assert_has_edge(solidity, "writes", "balances")
    assert_has_edge(solidity, "guards", "paused")
    assert_has_edge(solidity, "external_call", "asset.transferFrom")
    assert_has_edge(solidity, "emits", "Deposit")
    targets = {node["id"]: node["name"] for node in solidity["nodes"]}
    located = {(e["type"], targets[e["to"]], e["start_line"]) for e in solidity["edges"]}
    assert {("guards", "paused", 25), ("external_call", "asset.transferFrom", 26),
            ("writes", "balances", 27), ("emits", "Deposit", 28)} <= located
    assert load(Path(sys.argv[1]).with_name("resolution.json"))["diagnostics"] == []
    assert any(item["file"].endswith("Vault.sol") and item["line"] == deposit["start_line"] for item in solidity["line_links"])

    move_deposit = assert_has_function(move, "deposit")
    assert move_deposit.get("metadata", {}).get("entry_point") is True
    move_read = assert_has_function(move, "read")
    assert move_read.get("metadata", {}).get("entry_point") is False
    assert_has_edge(move, "writes", "Balance")
    assert_has_edge(move, "reads", "Balance")
    assert_has_edge(move, "external_call", "signer::address_of")

    anchor_deposit = assert_has_function(anchor, "deposit")
    assert anchor_deposit.get("metadata", {}).get("entry_point") is True
    assert anchor_deposit.get("metadata", {}).get("context") == "Deposit"
    assert_has_edge(anchor, "writes", "Vault")
    assert_has_edge(anchor, "guards", "deposit guard")
    assert_has_edge(anchor, "external_call", "token::transfer")
    assert_has_edge(anchor, "transfers_value", "token::transfer")
    test_declaration_owners()
    test_solidity_resolution()
    test_uncertain_references()
    test_strict_validation(solidity)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
