from __future__ import annotations

import hashlib
from pathlib import Path

from blastradius.schemas import ContractHypothesis, SlicePair


def compute_cache_key(pair: SlicePair) -> str:
    """Compute SHA-256 of (unified_diff + caller.source_code) for quota-free caching."""
    payload = f"{pair.unified_diff}\n{pair.caller.source_code}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class DiskCache:
    """Persistent JSON cache for ContractHypothesis results under .blastradius_cache/."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir

    def _entry_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> ContractHypothesis | None:
        path = self._entry_path(key)
        if not path.is_file():
            return None
        return ContractHypothesis.model_validate_json(path.read_text(encoding="utf-8"))

    def set(self, key: str, hypothesis: ContractHypothesis) -> Path:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self._entry_path(key)
        path.write_text(hypothesis.model_dump_json(indent=2), encoding="utf-8")
        return path
