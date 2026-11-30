from __future__ import annotations

from dataclasses import dataclass
import difflib
from pathlib import Path
import re
import subprocess

from blastradius.schemas import SymbolNode
from blastradius.slicer.ast_parser import detect_language, parse_source

_DIFF_FILE_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class DiffHunk:
    """Line span touched in the head revision of a modified file."""

    file_path: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int

    @property
    def head_line_range(self) -> tuple[int, int]:
        """Inclusive 1-based line range in the head revision."""
        if self.new_count == 0:
            anchor = max(1, self.new_start)
            return (anchor, anchor + 1)
        return (self.new_start, self.new_start + self.new_count - 1)


@dataclass
class ModifiedSymbolDiff:
    """A modified SymbolNode paired with its base/head bodies and symbol-scoped diff."""

    symbol: SymbolNode
    before_code: str
    after_code: str
    unified_diff: str


def _run_git(repo_root: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def get_file_at_ref(repo_root: Path, ref: str, rel_path: str) -> str:
    """Return file contents at a git ref, or empty string if the file did not exist."""
    posix_path = Path(rel_path).as_posix().lstrip("./")
    proc = _run_git(repo_root, ["show", f"{ref}:{posix_path}"], check=False)
    if proc.returncode != 0:
        return ""
    return proc.stdout


def parse_unified_diff_hunks(diff_text: str) -> dict[str, list[DiffHunk]]:
    """Parse `git diff --unified=0` output into per-file DiffHunk lists."""
    hunks_by_file: dict[str, list[DiffHunk]] = {}
    current_file: str | None = None

    for line in diff_text.splitlines():
        file_match = _DIFF_FILE_RE.match(line)
        if file_match:
            current_file = file_match.group(2)
            hunks_by_file.setdefault(current_file, [])
            continue
        if line.startswith("+++ "):
            target = line[4:].strip()
            if target == "/dev/null":
                current_file = None
            elif target.startswith("b/"):
                current_file = target[2:]
                hunks_by_file.setdefault(current_file, [])
            continue
        hunk_match = _HUNK_RE.match(line)
        if hunk_match and current_file is not None:
            old_start = int(hunk_match.group(1))
            old_count = int(hunk_match.group(2) or "1")
            new_start = int(hunk_match.group(3))
            new_count = int(hunk_match.group(4) or "1")
            hunks_by_file[current_file].append(
                DiffHunk(
                    file_path=current_file,
                    old_start=old_start,
                    old_count=old_count,
                    new_start=new_start,
                    new_count=new_count,
                )
            )

    return hunks_by_file


def build_symbol_unified_diff(
    symbol_id: str, before_code: str, after_code: str
) -> str:
    """Compute a minimal symbol-scoped unified diff (never whole-file or whole-repo)."""
    before_lines = before_code.splitlines(keepends=True)
    after_lines = after_code.splitlines(keepends=True)
    diff_lines = difflib.unified_diff(
        before_lines,
        after_lines,
        fromfile=f"a/{symbol_id}",
        tofile=f"b/{symbol_id}",
        lineterm="",
    )
    return "\n".join(line.rstrip("\r\n") for line in diff_lines)


def map_diff_to_symbols(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    parsed_head_files: dict[str, list[SymbolNode]],
) -> dict[str, ModifiedSymbolDiff]:
    """Map `git diff` hunks between base_ref..head_ref onto exact modified SymbolNodes."""
    proc = _run_git(
        repo_root,
        ["diff", "--unified=0", "--no-color", f"{base_ref}..{head_ref}"],
        check=True,
    )
    hunks_by_file = parse_unified_diff_hunks(proc.stdout)
    modified: dict[str, ModifiedSymbolDiff] = {}

    for rel_path, hunks in hunks_by_file.items():
        if not hunks:
            continue
        lang = detect_language(rel_path)
        if lang is None:
            continue
        head_symbols = parsed_head_files.get(rel_path)
        if head_symbols is None:
            head_src = get_file_at_ref(repo_root, head_ref, rel_path)
            if not head_src:
                continue
            head_symbols = parse_source(head_src, rel_path, lang).symbols

        base_src = get_file_at_ref(repo_root, base_ref, rel_path)
        base_symbols_by_id: dict[str, SymbolNode] = {}
        base_symbols_by_name: dict[str, SymbolNode] = {}
        if base_src:
            base_parsed = parse_source(base_src, rel_path, lang)
            base_symbols_by_id = {sym.symbol_id: sym for sym in base_parsed.symbols}
            base_symbols_by_name = {sym.name: sym for sym in base_parsed.symbols}

        for sym in head_symbols:
            if not _symbol_overlaps_hunks(sym, hunks):
                continue
            sym.is_modified = True
            base_sym = base_symbols_by_id.get(sym.symbol_id) or base_symbols_by_name.get(sym.name)
            before_code = base_sym.source_code if base_sym is not None else ""
            after_code = sym.source_code
            sym_diff = build_symbol_unified_diff(sym.symbol_id, before_code, after_code)
            modified[sym.symbol_id] = ModifiedSymbolDiff(
                symbol=sym,
                before_code=before_code,
                after_code=after_code,
                unified_diff=sym_diff,
            )

    return modified


def _symbol_overlaps_hunks(symbol: SymbolNode, hunks: list[DiffHunk]) -> bool:
    for hunk in hunks:
        h_start, h_end = hunk.head_line_range
        if h_start <= symbol.end_line and h_end >= symbol.start_line:
            return True
    return False
