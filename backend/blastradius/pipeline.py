from __future__ import annotations

from pathlib import Path
from typing import Any

from blastradius.analyzer.cache import DiskCache
from blastradius.analyzer.gemini_client import DEFAULT_MODEL, analyze_slice_pair
from blastradius.schemas import BlastRadiusReport, VerificationResult, VerificationStatus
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
) -> BlastRadiusReport:
    """Execute Stage 1 (AST Slice) -> Stage 2 (Gemini Contract Analysis) -> Stage 3 (Worktree Gate)."""
    sliced = slice_upstream_callers(repo_root, base_ref=base_ref, head_ref=head_ref, max_hops=max_hops)
    cache = DiskCache(cache_dir or (repo_root / ".blastradius_cache"))

    results: list[VerificationResult] = []
    for pair in sliced.pairs:
        hypothesis = analyze_slice_pair(pair, client=client, cache=cache, model=model)
        result = verify_hypothesis(
            repo_root=repo_root,
            base_ref=base_ref,
            head_ref=head_ref,
            pair=pair,
            hypothesis=hypothesis,
            timeout_seconds=timeout_seconds,
        )
        results.append(result)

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
