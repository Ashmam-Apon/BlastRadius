from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import networkx as nx

from blastradius.schemas import CallEdge, Language, SlicePair, SymbolNode
from blastradius.slicer.ast_parser import ParsedFile, RawCallSite, detect_language, parse_source
from blastradius.slicer.diff_mapper import ModifiedSymbolDiff, get_file_at_ref, map_diff_to_symbols

_IGNORED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "__pycache__",
    ".blastradius_cache",
    ".pytest_cache",
}


@dataclass
class SliceResult:
    """Output of Stage 1 static analysis & 2-hop upstream slicing."""

    nodes: list[SymbolNode]
    edges: list[CallEdge]
    pairs: list[SlicePair]
    graph: nx.DiGraph


def iter_repo_source_files(repo_root: Path) -> list[Path]:
    """List supported Python and TypeScript files in repo_root, skipping build/vendor dirs."""
    files: list[Path] = []
    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in _IGNORED_DIRS for part in path.parts):
            continue
        if detect_language(path) is not None:
            files.append(path)
    return sorted(files)


def _resolve_python_module_to_file(
    caller_file: str, module_spec: str, known_files: set[str]
) -> str | None:
    if module_spec.startswith("."):
        dots = len(module_spec) - len(module_spec.lstrip("."))
        remainder = module_spec.lstrip(".")
        base_parts = list(PurePosixPath(caller_file).parent.parts)
        up = max(0, dots - 1)
        if up > len(base_parts):
            return None
        prefix_parts = base_parts[: len(base_parts) - up] if up else base_parts
        rel_parts = [*prefix_parts, *(remainder.split(".") if remainder else [])]
        rel_mod = "/".join(p for p in rel_parts if p)
    else:
        rel_mod = module_spec.replace(".", "/")

    candidates = [f"{rel_mod}.py", f"{rel_mod}/__init__.py"]
    for cand in candidates:
        if cand in known_files:
            return cand
    # Support src/-prefixed or nested package layouts when suffix matches uniquely.
    suffix_matches = [
        f for f in known_files if any(f.endswith(f"/{cand}") for cand in candidates)
    ]
    if len(suffix_matches) == 1:
        return suffix_matches[0]
    return None


def _resolve_ts_module_to_file(
    caller_file: str, module_spec: str, known_files: set[str]
) -> str | None:
    if not module_spec.startswith("."):
        return None
    caller_dir = PurePosixPath(caller_file).parent
    joined = (caller_dir / module_spec).as_posix()
    # Normalize "a/b/../c" segments cleanly without touching filesystem.
    parts: list[str] = []
    for part in joined.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            if parts:
                parts.pop()
        else:
            parts.append(part)
    base = "/".join(parts)
    for ext in ("", ".ts", ".tsx", "/index.ts", "/index.tsx"):
        cand = f"{base}{ext}"
        if cand in known_files:
            return cand
    return None


def _resolve_call_target(
    call: RawCallSite,
    parsed_by_file: dict[str, ParsedFile],
    symbols_by_id: dict[str, SymbolNode],
    symbols_by_name: dict[str, list[SymbolNode]],
    known_files: set[str],
) -> str | None:
    caller_sym = symbols_by_id[call.caller_id]
    caller_parsed = parsed_by_file[caller_sym.file_path]

    # 1. Handle self.method() / this.method() inside the same class.
    if call.qualifier in {"self", "this"} and "." in caller_sym.name:
        class_name = caller_sym.name.split(".", 1)[0]
        candidate_id = f"{caller_sym.file_path}::{class_name}.{call.callee_name}"
        if candidate_id in symbols_by_id:
            return candidate_id

    # 2. Check explicit import aliases in the caller file.
    if call.qualifier and call.qualifier in caller_parsed.imports:
        module_spec, _ = caller_parsed.imports[call.qualifier]
        target_file = (
            _resolve_python_module_to_file(caller_sym.file_path, module_spec, known_files)
            if caller_sym.language == Language.PYTHON
            else _resolve_ts_module_to_file(caller_sym.file_path, module_spec, known_files)
        )
        if target_file and target_file in parsed_by_file:
            for sym in parsed_by_file[target_file].symbols:
                if sym.name == call.callee_name or sym.name.endswith(f".{call.callee_name}"):
                    return sym.symbol_id

    if call.qualifier is None and call.callee_name in caller_parsed.imports:
        module_spec, orig_name = caller_parsed.imports[call.callee_name]
        target_name = orig_name or call.callee_name
        target_file = (
            _resolve_python_module_to_file(caller_sym.file_path, module_spec, known_files)
            if caller_sym.language == Language.PYTHON
            else _resolve_ts_module_to_file(caller_sym.file_path, module_spec, known_files)
        )
        if target_file and target_file in parsed_by_file:
            for sym in parsed_by_file[target_file].symbols:
                if sym.name == target_name:
                    return sym.symbol_id

    # 3. Same-file function call.
    same_file_id = f"{caller_sym.file_path}::{call.callee_name}"
    if same_file_id in symbols_by_id:
        return same_file_id

    # 4. Unambiguous single repo-wide match by symbol name or method suffix.
    if call.qualifier is None:
        direct = symbols_by_name.get(call.callee_name, [])
        if len(direct) == 1:
            return direct[0].symbol_id
    else:
        suffix_matches = [
            sym
            for sym in symbols_by_id.values()
            if sym.name == f"{call.qualifier}.{call.callee_name}"
        ]
        if len(suffix_matches) == 1:
            return suffix_matches[0].symbol_id

    return None


def build_call_graph(parsed_files: list[ParsedFile]) -> tuple[nx.DiGraph, dict[str, SymbolNode]]:
    """Build a directed call graph where edges point caller_id -> callee_id."""
    graph = nx.DiGraph()
    parsed_by_file = {pf.file_path: pf for pf in parsed_files}
    known_files = set(parsed_by_file.keys())
    symbols_by_id: dict[str, SymbolNode] = {}
    symbols_by_name: dict[str, list[SymbolNode]] = {}

    for pf in parsed_files:
        for sym in pf.symbols:
            symbols_by_id[sym.symbol_id] = sym
            symbols_by_name.setdefault(sym.name, []).append(sym)
            graph.add_node(sym.symbol_id, symbol=sym)

    for pf in parsed_files:
        for call in pf.call_sites:
            target_id = _resolve_call_target(
                call, parsed_by_file, symbols_by_id, symbols_by_name, known_files
            )
            if target_id is None or target_id == call.caller_id:
                continue
            if not graph.has_edge(call.caller_id, target_id):
                graph.add_edge(call.caller_id, target_id, call_site_line=call.call_site_line)

    return graph, symbols_by_id


def slice_upstream_callers(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    max_hops: int = 2,
) -> SliceResult:
    """Parse repo symbols at head_ref, map git diff hunks, and extract 1-hop/2-hop SlicePairs."""
    # Gather tracked/present source files at head_ref so slicing reflects head_ref accurately.
    parsed_files: list[ParsedFile] = []
    for file_path in iter_repo_source_files(repo_root):
        rel_path = file_path.relative_to(repo_root).as_posix()
        lang = detect_language(rel_path)
        if lang is None:
            continue
        head_src = get_file_at_ref(repo_root, head_ref, rel_path)
        source_text = head_src if head_src else file_path.read_text(encoding="utf-8", errors="replace")
        parsed_files.append(parse_source(source_text, rel_path, lang))

    parsed_head_symbols = {pf.file_path: pf.symbols for pf in parsed_files}
    modified_diffs: dict[str, ModifiedSymbolDiff] = map_diff_to_symbols(
        repo_root, base_ref, head_ref, parsed_head_symbols
    )

    graph, symbols_by_id = build_call_graph(parsed_files)

    selected_node_ids: set[str] = set(modified_diffs.keys())
    selected_edges: dict[tuple[str, str], CallEdge] = {}
    pairs: list[SlicePair] = []
    seen_pairs: set[tuple[str, str]] = set()

    for mod_id, mod_diff in modified_diffs.items():
        if mod_id not in graph:
            continue
        # Reverse BFS from modified callee to upstream callers up to max_hops (1 and 2).
        visited_hops: dict[str, int] = {mod_id: 0}
        queue: deque[tuple[str, int]] = deque([(mod_id, 0)])

        while queue:
            current_callee, depth = queue.popleft()
            if depth >= max_hops:
                continue
            next_hop = depth + 1
            for caller_id in sorted(graph.predecessors(current_callee)):
                if caller_id in modified_diffs:
                    # Skip modified-to-modified edges as upstream blast pairs if already visited.
                    if caller_id not in visited_hops:
                        visited_hops[caller_id] = next_hop
                edge_data = graph.get_edge_data(caller_id, current_callee) or {}
                call_edge = CallEdge(
                    caller_id=caller_id,
                    callee_id=current_callee,
                    call_site_line=int(edge_data.get("call_site_line", 1)),
                    hop_distance=next_hop,
                )
                edge_key = (caller_id, current_callee)
                if edge_key not in selected_edges or next_hop < selected_edges[edge_key].hop_distance:
                    selected_edges[edge_key] = call_edge

                selected_node_ids.add(caller_id)
                selected_node_ids.add(current_callee)

                pair_key = (caller_id, mod_id)
                if pair_key not in seen_pairs and caller_id != mod_id:
                    seen_pairs.add(pair_key)
                    pairs.append(
                        SlicePair(
                            callee=mod_diff.symbol,
                            callee_before_code=mod_diff.before_code,
                            callee_after_code=mod_diff.after_code,
                            unified_diff=mod_diff.unified_diff,
                            caller=symbols_by_id[caller_id],
                            edge=call_edge,
                        )
                    )

                if caller_id not in visited_hops:
                    visited_hops[caller_id] = next_hop
                    queue.append((caller_id, next_hop))

    nodes = [symbols_by_id[nid] for nid in sorted(selected_node_ids) if nid in symbols_by_id]
    edges = [selected_edges[key] for key in sorted(selected_edges.keys())]
    return SliceResult(nodes=nodes, edges=edges, pairs=pairs, graph=graph)
