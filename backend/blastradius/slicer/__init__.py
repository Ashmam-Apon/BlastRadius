"""Deterministic AST slicing, diff mapping, and 2-hop upstream call-graph extraction."""

from blastradius.slicer.ast_parser import ParsedFile, RawCallSite, parse_file, parse_source
from blastradius.slicer.call_graph import SliceResult, build_call_graph, slice_upstream_callers
from blastradius.slicer.diff_mapper import DiffHunk, get_file_at_ref, map_diff_to_symbols

__all__ = [
    "DiffHunk",
    "ParsedFile",
    "RawCallSite",
    "SliceResult",
    "build_call_graph",
    "get_file_at_ref",
    "map_diff_to_symbols",
    "parse_file",
    "parse_source",
    "slice_upstream_callers",
]
