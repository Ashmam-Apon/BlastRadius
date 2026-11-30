"""Contract-drift hypothesis synthesis with SHA-256 disk caching."""

from blastradius.analyzer.cache import DiskCache, compute_cache_key
from blastradius.analyzer.gemini_client import analyze_slice_pair, build_contract_prompt

__all__ = [
    "DiskCache",
    "analyze_slice_pair",
    "build_contract_prompt",
    "compute_cache_key",
]
