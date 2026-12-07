from __future__ import annotations

import hashlib
from pathlib import Path
import threading

from blastradius.schemas import ContractHypothesis, SlicePair


def compute_cache_key(pair: SlicePair) -> str:
    """Compute SHA-256 of (unified_diff + caller.source_code) for quota-free caching."""
    payload = f"{pair.unified_diff}\n{pair.caller.source_code}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class DiskCache:
    """Thread-safe persistent JSON cache for ContractHypothesis results under .blastradius_cache/."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self._lock = threading.Lock()

    def _entry_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def get(self, key: str) -> ContractHypothesis | None:
        path = self._entry_path(key)
        if not path.is_file():
            return None
        return ContractHypothesis.model_validate_json(path.read_text(encoding="utf-8"))

    def set(self, key: str, hypothesis: ContractHypothesis) -> Path:
        with self._lock:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._entry_path(key)
            tmp_path = self.cache_dir / f".{key}.tmp"
            tmp_path.write_text(hypothesis.model_dump_json(indent=2), encoding="utf-8")
            tmp_path.replace(path)
            return path
