from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

LANGUAGE = "solidity"
EXCLUDED_DIRS = {
    ".git",
    "Lloyd",
    "MasterWu",
    "artifacts",
    "build",
    "cache",
    "interfaces",
    "jay-logic",
    "lib",
    "mock",
    "mocks",
    "node_modules",
    "out",
    "test",
    "tests",
}

KEYWORD_CALLS = {
    "assert",
    "delete",
    "emit",
    "for",
    "if",
    "mapping",
    "modifier",
    "new",
    "require",
    "return",
    "revert",
    "while",
}

TRANSFER_METHODS = {"call", "delegatecall", "send", "transfer", "transferFrom", "safeTransfer", "safeTransferFrom"}


def detect(project_root: Path, include_files: list[Path] | None = None) -> bool:
    return any(_iter_files(project_root, include_files=include_files))


def collect(project_root: Path, include_files: list[Path] | None = None) -> dict:
    nodes: list[dict] = []
    edges: list[dict] = []
    declarations = defaultdict(list)
    bodies = []
    issues = defaultdict(set)
    for path in sorted(set(_iter_files(project_root, include_files=include_files))):
        parsed = _parse_file(project_root, path)
        nodes.extend(parsed["nodes"])
        bodies.extend(parsed["bodies"])
        for key, options in parsed["declarations"].items():
            declarations[key].extend(options)

    state_names = {name for _, kind, name in declarations if kind == "state_var"}
    inherited = _inherited_declarations(nodes)
    external_nodes = {}
    for fn, line, body, parameters in bodies:
        _extract_edges(fn, line, body, parameters, declarations, inherited, state_names, external_nodes, nodes, edges, issues)

    # Reject collisions before the language-neutral merge can discard a declaration.
    seen = {}
    for node in nodes:
        if seen.setdefault(node["id"], node) != node:
            raise ValueError(f"conflicting Solidity node id: {node['id']}")
    diagnostics = [
        {"file": file, "line": line, "owner_id": owner, "symbol": name, "reason": reason,
         "candidate_ids": sorted(issues[file, line, owner, name, reason])}
        for file, line, owner, name, reason in sorted(issues)
    ]
    return {"language": LANGUAGE, "nodes": nodes, "edges": edges, "diagnostics": diagnostics}


def _iter_files(project_root: Path, include_files: list[Path] | None = None):
    if include_files is not None:
        for path in include_files:
            if path.suffix == ".sol":
                yield path
        return
    for path in project_root.rglob("*.sol"):
        if any(part in EXCLUDED_DIRS for part in path.relative_to(project_root).parts[:-1]):
            continue
        if path.name.endswith(".t.sol") or "Mock" in path.name or "Test" in path.name:
            continue
        yield path


def _rel(project_root: Path, path: Path) -> str:
    return path.relative_to(project_root).as_posix()


def _stable_id(kind: str, *parts: object) -> str:
    raw = ":".join(str(p).replace(":", "_").replace(" ", "_") for p in parts)
    return f"{kind}:{raw}"


def _node(node_type: str, language: str, file: str, name: str, signature: str, start: int, end: int, confidence: str, adapter: str, **extra) -> dict:
    item = {
        "id": extra.pop("id"),
        "type": node_type,
        "language": language,
        "file": file,
        "name": name,
        "signature": signature,
        "start_line": start,
        "end_line": end,
        "confidence": confidence,
        "source_adapter": adapter,
    }
    item.update(extra)
    return item


def _edge(edge_type: str, source: str, target: str, file: str, line: int, label: str, confidence: str = "medium") -> dict:
    edge_id = _stable_id("edge", edge_type, source, target, file, line, label)
    return {
        "id": edge_id,
        "type": edge_type,
        "from": source,
        "to": target,
        "file": file,
        "start_line": line,
        "end_line": line,
        "label": label.strip(),
        "confidence": confidence,
        "source_adapter": LANGUAGE,
    }


# Mask lexical trivia before locating braces. Keep all line breaks and offsets.
_TRIVIA = re.compile(r"""//[^\n]*|/\*.*?(?:\*/|\Z)|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""", re.S)


def _mask(match: re.Match) -> str:
    token = match.group()
    # Retain a single opaque operand so a string argument still counts.
    fill = re.sub(r"[^\n]", " ", token)
    return fill if token.startswith("/") else token[0] + fill[1:-1] + token[-1]


def _owner(node: dict) -> str:
    return node.get("parent_id") or "file:" + node["file"]


def _inherited_declarations(nodes):
    """Use known base declarations only to detect ambiguity, never to force a target."""
    contracts = defaultdict(list)
    members = defaultdict(list)
    inherited = defaultdict(list)
    for node in nodes:
        if node["type"] == "contract_or_module":
            contracts[node["name"]].append(node)
        elif node["type"] in {"function", "event"}:
            members[_owner(node)].append(node)
    for group in contracts.values():
        for owner in group:
            pending, seen = [owner], set()
            while pending:
                current = pending.pop()
                if current["id"] in seen:
                    continue
                seen.add(current["id"])
                if current != owner:
                    for member in members[current["id"]]:
                        inherited[owner["id"], member["type"], member["name"]].append(member)
                for base in current["signature"].partition(" is ")[2].split(","):
                    name = base.partition("(")[0].strip().split(".")[-1]
                    pending.extend(contracts.get(name, []))
    return inherited


def _balanced_end(text, start):
    opening = text[start]
    closing = {"(": ")", "{": "}"}[opening]
    depth = 0
    for i in range(start, len(text)):
        depth += (text[i] == opening) - (text[i] == closing)
        if not depth:
            return i + 1
    return len(text)


def _parameters(signature: str, name: str) -> tuple[dict, set[str]]:
    """Split only at top-level commas, including for function-typed parameters."""
    start = signature.index("(")
    end = _balanced_end(signature, start)
    parts = []
    previous = cursor = start + 1
    while cursor < end:
        if signature[cursor] == "(":
            cursor = _balanced_end(signature, cursor)
            continue
        if signature[cursor] in ",)":
            if signature[previous:cursor].strip():
                parts.append(signature[previous:cursor])
            previous = cursor + 1
        cursor += 1
    types, names = [], set()
    for part in parts:
        param = re.sub(r"\b(memory|calldata|storage|indexed)\b", "", part).strip()
        param = re.sub(r"\s*\.\s*", ".", param)
        named = re.fullmatch(r"(.+?)\s+([a-zA-Z_]\w*)", param)
        if named and named[2] not in {"payable", "internal", "external", "pure", "view"}:
            names.add(named[2])
            param = named[1]
        types.append(re.sub(r"\s+", "", param))
    returns = re.search(r"\breturns\s*\(([^()]*)\)", signature[end:])
    if returns:
        for part in returns[1].split(","):
            named = re.search(r"\s+([a-zA-Z_]\w*)\s*$", part.strip())
            if named and named[1] not in {"memory", "storage", "calldata", "payable"}:
                names.add(named[1])
    return {"normalized_signature": f"{name}({','.join(types)})", "parameter_count": len(types)}, names


def _parse_file(project_root: Path, path: Path) -> dict:
    rel = _rel(project_root, path)
    text = _TRIVIA.sub(_mask, "\n".join(path.read_text(encoding="utf-8").splitlines()))
    breaks = [m.start() for m in re.finditer("\n", text)]

    def line(pos):
        return 1 + bisect_right(breaks, pos)

    nodes, bodies = [], []
    declarations = defaultdict(list)
    contract = function = None
    depth = start = 0
    # Only parse declarations at file level or directly inside the contract.
    for match in re.finditer(r"[{};]", text):
        pos, delimiter = match.start(), match.group()
        previous, start = start, pos + 1
        if delimiter == "}":
            depth -= 1
            if function and depth == int(contract is not None):
                function["end_line"] = line(pos)
                bodies.append((function, line(body_start - 1), text[body_start:pos], parameters))
                function = None
            if depth == 0:
                contract = None
            continue
        outer = depth == int(contract is not None)
        if delimiter == "{":
            depth += 1
        if not outer:
            continue
        segment = text[previous:pos]
        idx = line(previous + len(segment) - len(segment.lstrip()))
        sig = " ".join(segment.split())
        head = re.match(r"(?:abstract )?(contract|library|interface) ([a-zA-Z_]\w*)", sig)
        if head and delimiter == "{" and not contract:
            name = head[2]
            contract = _node("contract_or_module", LANGUAGE, rel, name, sig, idx, line(pos), "medium", LANGUAGE,
                             id=_stable_id("contract", rel, name, idx), metadata={"kind": head[1]})
            nodes.append(contract)
            continue
        parent = contract["id"] if contract else None
        owner_name = contract["name"] if contract else "file"
        fn = re.match(r"(?:function ([a-zA-Z_]\w*)|constructor)\s*\(", sig)
        event = re.match(r"event ([a-zA-Z_]\w*)\s*\(", sig)
        if contract and contract["metadata"]["kind"] == "interface" and not event:
            continue
        if fn:
            name = fn[1] or "constructor"
            metadata, parameters = _parameters(sig, name)
            qualifiers = sig[_balanced_end(sig, sig.index("(")):].partition("returns")[0]
            visibility = _visibility(qualifiers)
            metadata.update(contract=owner_name if contract else None,
                            entry_point=visibility in {"external", "public"} and not re.search(r"\b(view|pure)\b", qualifiers))
            node = _node("function", LANGUAGE, rel, name, sig, idx, line(pos), "medium", LANGUAGE,
                         id=_stable_id("function", rel, owner_name, name, idx), parent_id=parent,
                         visibility=visibility, metadata=metadata)
            if delimiter == "{":
                function, body_start = node, start
            else:
                metadata["declaration_only"] = True
        elif event:
            name = event[1]
            metadata, _ = _parameters(sig, name)
            node = _node("event", LANGUAGE, rel, name, sig + ";", idx, line(pos), "medium", LANGUAGE,
                         id=_stable_id("event", rel, owner_name, name, idx), parent_id=parent, metadata=metadata)
        elif contract and delimiter == ";" and (name := _extract_state_var_name(sig + ";")):
            node = _node("state_var", LANGUAGE, rel, name, sig + ";", idx, line(pos), "medium", LANGUAGE,
                         id=_stable_id("state", rel, owner_name, name), parent_id=parent)
        else:
            continue
        nodes.append(node)
        declarations[_owner(node), node["type"], name].append(node)

    return {"nodes": nodes, "bodies": bodies, "declarations": declarations}


def _extract_state_var_name(stripped: str) -> str | None:
    if not stripped or not stripped.endswith(";"):
        return None
    if any(stripped.startswith(prefix) for prefix in ("using ", "import ", "pragma ", "event ", "error ", "modifier ", "function ", "constructor ")):
        return None
    statement = stripped[:-1].strip()
    if statement.startswith("mapping"):
        match = re.search(
            r"\)\s+(?:(?:public|private|internal|external|constant|immutable|override)\s+)*([A-Za-z_][A-Za-z0-9_]*)\s*$",
            statement,
        )
        return match.group(1) if match else None
    left = statement.partition("=")[0].strip()
    if not left or "(" in left:
        return None
    match = re.search(r"([A-Za-z_][A-Za-z0-9_]*)\s*(?:\[[^\]]*\]\s*)*$", left)
    if not match:
        return None
    name = match.group(1)
    if name in {"public", "private", "internal", "external", "constant", "immutable", "override"}:
        return None
    return name


def _visibility(signature: str) -> str:
    for visibility in ("external", "public", "internal", "private"):
        if re.search(rf"\b{visibility}\b", signature):
            return visibility
    return "default"


# Simple lexical declarations, including local user-defined types and array types.
_LOCAL = re.compile(
    r"(?:^|[;{}(,])\s*(?!(?:emit|return|revert|delete|new|else|if)\b)"
    r"(?:[A-Za-z_]\w*(?:\.\w+)*(?:\s*\[[^\]]*\])*|mapping\s*\([^)]*\))"
    r"\s+(?:(?:memory|storage|calldata|payable)\s+)*([A-Za-z_]\w*)\b"
)
_CALL = re.compile(r"\b([A-Za-z_]\w*(?:\s*\.\s*[A-Za-z_]\w*)*)\s*\(")
_BUILTIN = re.compile(r"(?:u?int\d*|bytes\d*|bool|string|address|payable|type|keccak256|sha256|blockhash|assert)")


def _extract_edges(fn, start_line, body, parameters, declarations, inherited, state_names,
                   external_nodes, nodes, edges, issues):
    rel, owner = fn["file"], _owner(fn)
    scopes = [parameters]

    def diagnose(symbol, reason, options=()):
        issues[rel, line, owner, symbol, reason].update(item["id"] for item in options)

    # Keep line numbers while excluding unsupported assembly and bounding for-loop locals.
    for match in reversed(list(re.finditer(r"\bassembly[^{};]*\{|\bfor\s*\(", body))):
        end = _balanced_end(body, match.end() - 1)
        if match.group().startswith("assembly"):
            line = start_line + body.count("\n", 0, match.start())
            diagnose("assembly", "unsupported")
            body = body[:match.start()] + "\n" * body.count("\n", match.start(), end) + body[end:]
        else:
            end += len(body[end:]) - len(body[end:].lstrip())
            if end < len(body) and body[end] == "{":
                end = _balanced_end(body, end)
            else:
                end = body.find(";", end) + 1 or len(body)
            body = body[:match.start()] + "{" + body[match.start():end] + "}" + body[end:]

    local = {m.start(1) for m in _LOCAL.finditer(body)}
    offset = 0
    for line, raw in enumerate(body.split("\n"), start=start_line):
        code = raw.strip()
        column = offset + len(raw) - len(raw.lstrip())
        offset += len(raw) + 1
        if not code:
            continue
        hidden = set()
        states = {}

        def identifier(match):
            name = match.group()
            if name == "{":
                scopes.append(set())
            elif name == "}":
                if len(scopes) > 1:
                    scopes.pop()
            elif not code[:match.start()].rstrip().endswith("."):
                if column + match.start() in local:
                    scopes[-1].add(name)
                options = declarations.get((owner, "state_var", name), [])
                if any(name in scope for scope in scopes):
                    hidden.add(match.start())
                    if options:
                        diagnose(name, "shadowing", options)
                    return " " * len(name)
                if name in state_names:
                    if len(options) == 1:
                        states[name] = options[0]
                    else:
                        diagnose(name, "ambiguous" if options else "unresolved", options)
            return name

        visible = re.sub(r"[{}]|\b[A-Za-z_]\w*", identifier, code)
        # A field of another object is not a reference to an identically named state variable.
        visible = re.sub(r"\.\s*\w+", ".", visible)
        guard = None
        if _is_guard_line(code):
            guard = _node("guard", LANGUAGE, rel, f"{fn['name']} guard", code, line, line,
                          "medium", LANGUAGE, id=_stable_id("guard", rel, fn["name"], line), parent_id=fn["id"])
            nodes.append(guard)
            edges.append(_edge("guards", fn["id"], guard["id"], rel, line, code))
        for name, state in states.items():
            if _is_state_write(visible, name):
                edges.append(_edge("writes", fn["id"], state["id"], rel, line, code))
            elif guard:
                edges.append(_edge("guards", guard["id"], state["id"], rel, line, name))
            else:
                edges.append(_edge("reads", fn["id"], state["id"], rel, line, code))
        transition = _state_transition(visible, states)
        if transition:
            edges.append(_edge("state_transition", fn["id"], states[transition[0]]["id"], rel, line, code))

        for call in _CALL.finditer(code):
            name = re.sub(r"\s+", "", call[1])
            if name in KEYWORD_CALLS or _BUILTIN.fullmatch(name):
                continue
            prefix = code[:call.start()].rstrip()
            if "." in name:
                target = external_nodes.get((rel, name))
                if target is None:
                    target = _node("external_symbol", LANGUAGE, rel, name, name, line, line, "low", LANGUAGE,
                                   id=_stable_id("external", rel, name), parent_id=fn["id"])
                    external_nodes[rel, name] = target
                    nodes.append(target)
                edges.append(_edge("external_call", fn["id"], target["id"], rel, line, code, "low"))
                if name.split(".")[-1] in TRANSFER_METHODS or "{value:" in code or ".value(" in code:
                    edges.append(_edge("transfers_value", fn["id"], target["id"], rel, line, code, "low"))
                continue
            kind = "event" if re.search(r"\bemit$", prefix) else "function"
            options = declarations.get((owner, kind, name), [])
            if call.start() in hidden:
                diagnose(name, "shadowing", options)
                continue
            if prefix.endswith(".") or re.search(r"\b(?:new|revert)$", prefix):
                diagnose(name, "unsupported", options)
                continue
            bases = inherited.get((owner, kind, name), [])
            args = re.match(r"([^(){}\[\]]*)\)", code[call.end():])
            if args:
                arity = len(args[1].split(",")) if args[1].strip() else 0
                options = [node for node in options if node["metadata"]["parameter_count"] == arity]
                bases = [node for node in bases if node["metadata"]["parameter_count"] == arity]
            elif len(options) > 1:
                diagnose(name, "unsupported", options)
                continue
            if options and bases:
                diagnose(name, "ambiguous", options + bases)
                continue
            if len(options) != 1:
                diagnose(name, "ambiguous" if options else "unresolved", options or bases)
                continue
            target = options[0]
            if target.get("visibility") == "external" or target["metadata"].get("declaration_only"):
                diagnose(name, "unsupported", options)
                continue
            relation = "emits" if kind == "event" else "calls"
            edges.append(_edge(relation, fn["id"], target["id"], rel, line, code))


def _is_guard_line(code: str) -> bool:
    return bool(re.search(r"\b(require|assert)\s*\(", code) or re.search(r"\bif\s*\(.*\)\s*revert\b", code) or code.startswith("revert "))


def _is_state_write(code: str, state_name: str) -> bool:
    escaped = re.escape(state_name)
    return bool(
        re.search(rf"\b{escaped}\b\s*(?:\[[^\]]+\]\s*)*(?:=(?!=)|(?:[+\-*/%&|^]|<<|>>)=|\+\+|--)", code)
        or re.search(rf"(?:\+\+|--)\s*\b{escaped}\b", code)
        or re.search(rf"\bdelete\s+{escaped}\b", code)
    )


def _state_transition(code: str, state_vars: dict[str, dict]) -> tuple[str, str] | None:
    for state_name in state_vars:
        symbol = rf"\b{re.escape(state_name)}\b\s*"
        if re.search(symbol + r"(?:==|!=)\s*[^);]+", code) and re.search(symbol + r"=(?!=)", code):
            return state_name, code
    return None
