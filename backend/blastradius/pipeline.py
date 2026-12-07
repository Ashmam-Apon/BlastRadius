from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import threading
from typing import Any

from blastradius.analyzer.cache import DiskCache
from blastradius.analyzer.gemini_client import DEFAULT_MODEL, analyze_slice_pair
from blastradius.schemas import BlastRadiusReport, SlicePair, VerificationResult, VerificationStatus
from blastradius.slicer.call_graph import slice_upstream_callers
from blastradius.verifier.sandbox import verify_hypothesis


def run_analysis_pipeline(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    max_hops: int = 2,
    model: str = DEFAULT_MODEL,
    client: Any | None = None,
    cache_dir: Path | None = None,
    timeout_seconds: float = 10.0,
    max_workers: int = 4,
    on_progress: Callable[[str], None] | None = None,
) -> BlastRadiusReport:
    """Execute Stage 1 (AST Slice) -> Stage 2 (Gemini Contract Analysis) -> Stage 3 (Worktree Gate)."""
    if on_progress:
        on_progress(f"Slicing AST and 1..{max_hops}-hop upstream callers ({base_ref}..{head_ref})")
    sliced = slice_upstream_callers(repo_root, base_ref=base_ref, head_ref=head_ref, max_hops=max_hops)
    cache = DiskCache(cache_dir or (repo_root / ".blastradius_cache"))

    total = len(sliced.pairs)
    progress_lock = threading.Lock()
    completed = 0

    def _process_pair(pair: SlicePair) -> VerificationResult:
        nonlocal completed
        hypothesis = analyze_slice_pair(pair, client=client, cache=cache, model=model)
        result = verify_hypothesis(
            repo_root=repo_root,
            base_ref=base_ref,
            head_ref=head_ref,
            pair=pair,
            hypothesis=hypothesis,
            timeout_seconds=timeout_seconds,
        )
        if on_progress:
            with progress_lock:
                completed += 1
                on_progress(f"[{completed}/{total}] Verified {pair.caller.symbol_id}")
        return result

    if total <= 1 or max_workers <= 1:
        results = [_process_pair(pair) for pair in sliced.pairs]
    else:
        worker_count = min(max_workers, total)
        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            results = list(pool.map(_process_pair, sliced.pairs))

    summary_stats = {
        "total_nodes": len(sliced.nodes),
        "modified_nodes": sum(1 for node in sliced.nodes if node.is_modified),
        "total_edges": len(sliced.edges),
        "total_pairs": len(sliced.pairs),
        "verified_regressions": sum(
            1 for r in results if r.status == VerificationStatus.VERIFIED_REGRESSION
        ),
        "unverified_hypotheses": sum(
            1 for r in results if r.status == VerificationStatus.UNVERIFIED_HYPOTHESIS
        ),
        "safe_callers": sum(
            1 for r in results if r.status == VerificationStatus.SAFE_CALLER
        ),
    }

    return BlastRadiusReport(
        repo_name=repo_root.name,
        base_ref=base_ref,
        head_ref=head_ref,
        nodes=sliced.nodes,
        edges=sliced.edges,
        results=results,
        summary_stats=summary_stats,
    )
