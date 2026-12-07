from __future__ import annotations

import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
from google.genai import types

import pytest
from blastradius.analyzer.cache import DiskCache, compute_cache_key
from blastradius.analyzer.gemini_client import (
    DEFAULT_MODEL,
    MissingApiKeyError,
    analyze_slice_pair,
    build_contract_prompt,
)
from blastradius.pipeline import run_analysis_pipeline
from blastradius.schemas import (
    CallEdge,
    ContractHypothesis,
    DriftCategory,
    Language,
    SlicePair,
    SymbolNode,
    VerificationStatus,
)
from blastradius.slicer.call_graph import slice_upstream_callers
from blastradius.verifier.sandbox import verify_hypothesis


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout.strip()


def _init_repo(repo_dir: Path) -> None:
    _git(repo_dir, "init")
    _git(repo_dir, "config", "user.email", "test@blastradius.dev")
    _git(repo_dir, "config", "user.name", "BlastRadius Test")


def _sample_pair() -> SlicePair:
    callee = SymbolNode(
        symbol_id="pricing.py::compute_discount",
        name="compute_discount",
        file_path="pricing.py",
        language=Language.PYTHON,
        start_line=1,
        end_line=4,
        signature="def compute_discount(rate: float) -> dict | None",
        source_code="def compute_discount(rate: float) -> dict | None:\n    if rate <= 0:\n        return None\n    return {'rate': rate}",
        is_modified=True,
    )
    caller = SymbolNode(
        symbol_id="checkout.py::calculate_total",
        name="calculate_total",
        file_path="checkout.py",
        language=Language.PYTHON,
        start_line=3,
        end_line=5,
        signature="def calculate_total(amount: float, rate: float) -> float",
        source_code="def calculate_total(amount: float, rate: float) -> float:\n    info = compute_discount(rate)\n    return amount * (1.0 - info['rate'])",
        is_modified=False,
    )
    edge = CallEdge(
        caller_id=caller.symbol_id,
        callee_id=callee.symbol_id,
        call_site_line=4,
        hop_distance=1,
    )
    return SlicePair(
        callee=callee,
        callee_before_code="def compute_discount(rate: float) -> dict:\n    return {'rate': rate}",
        callee_after_code=callee.source_code,
        unified_diff="@@ -1,2 +1,4 @@\n-def compute_discount(rate: float) -> dict:\n+def compute_discount(rate: float) -> dict | None:\n+    if rate <= 0:\n+        return None\n     return {'rate': rate}",
        caller=caller,
        edge=edge,
    )


class _RecordingModels:
    def __init__(self, hypothesis: ContractHypothesis) -> None:
        self.hypothesis = hypothesis
        self.calls: list[dict] = []

    def generate_content(self, *, model: str, contents: str, config: object) -> SimpleNamespace:
        self.calls.append({"model": model, "contents": contents, "config": config})
        return SimpleNamespace(
            parsed=self.hypothesis,
            text=self.hypothesis.model_dump_json(),
        )


class _FakeGenAIClient:
    def __init__(self, hypothesis: ContractHypothesis) -> None:
        self.models = _RecordingModels(hypothesis)


def test_gemini_config_no_schema_duplication_and_sha256_cache(tmp_path: Path) -> None:
    pair = _sample_pair()
    hypothesis = ContractHypothesis(
        has_drift=True,
        drift_category=DriftCategory.NULLABILITY,
        violated_assumption="Caller indexes info['rate'] assuming a dict, but head returns None when rate <= 0.",
        confidence=0.95,
        reproduction_test_code="from checkout import calculate_total\n\ndef test_zero_rate():\n    assert calculate_total(100.0, 0.0) == 100.0\n",
        test_framework="pytest",
    )
    client = _FakeGenAIClient(hypothesis)
    cache = DiskCache(tmp_path / ".blastradius_cache")

    first = analyze_slice_pair(pair, client=client, cache=cache)
    assert first == hypothesis
    assert len(client.models.calls) == 1

    call = client.models.calls[0]
    assert call["model"] == DEFAULT_MODEL
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_schema is ContractHypothesis
    assert call["config"].thinking_config.thinking_level == types.ThinkingLevel.LOW

    prompt = build_contract_prompt(pair)
    assert '"$defs"' not in prompt
    assert '"properties"' not in prompt
    assert "ContractHypothesis" not in prompt

    # Second call with identical (unified_diff + caller.source_code) must hit disk cache with 0 API calls.
    cache_key = compute_cache_key(pair)
    assert (tmp_path / ".blastradius_cache" / f"{cache_key}.json").is_file()
    second = analyze_slice_pair(pair, client=client, cache=cache)
    assert second == hypothesis
    assert len(client.models.calls) == 1


def test_missing_api_key_raises_actionable_error_on_cache_miss(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    pair = _sample_pair()
    cache = DiskCache(tmp_path / ".blastradius_cache")
    with pytest.raises(MissingApiKeyError, match="GEMINI_API_KEY"):
        analyze_slice_pair(pair, client=None, cache=cache)


def test_ephemeral_worktree_gate_verifies_regression_and_strips_secrets(
    tmp_path: Path, monkeypatch
) -> None:
    _init_repo(tmp_path)
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-do-not-leak")

    (tmp_path / "pricing.py").write_text(
        "def compute_discount(rate: float) -> dict:\n"
        '    return {"rate": rate}\n',
        encoding="utf-8",
    )
    (tmp_path / "checkout.py").write_text(
        "from pricing import compute_discount\n\n"
        "def calculate_total(amount: float, rate: float) -> float:\n"
        "    info = compute_discount(rate)\n"
        '    return amount * (1.0 - info["rate"])\n',
        encoding="utf-8",
    )
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "base")
    _git(tmp_path, "tag", "base_ref")

    (tmp_path / "pricing.py").write_text(
        "def compute_discount(rate: float) -> dict | None:\n"
        "    if rate <= 0:\n"
        "        return None\n"
        '    return {"rate": rate}\n',
        encoding="utf-8",
    )
    _git(tmp_path, "add", "pricing.py")
    _git(tmp_path, "commit", "-m", "head")
    _git(tmp_path, "tag", "head_ref")

    sliced = slice_upstream_callers(tmp_path, "base_ref", "head_ref", max_hops=2)
    pair = sliced.pairs[0]

    # Reproduction test also asserts GEMINI_API_KEY is stripped inside sandbox.
    repro_hyp = ContractHypothesis(
        has_drift=True,
        drift_category=DriftCategory.NULLABILITY,
        violated_assumption="calculate_total subscripts None when rate <= 0",
        confidence=0.96,
        reproduction_test_code=(
            "import os\n"
            "from checkout import calculate_total\n\n"
            "def test_regression():\n"
            "    assert 'GEMINI_API_KEY' not in os.environ\n"
            "    assert calculate_total(100.0, 0.0) == 100.0\n"
        ),
        test_framework="pytest",
    )
    res = verify_hypothesis(tmp_path, "base_ref", "head_ref", pair, repro_hyp)
    assert res.status == VerificationStatus.VERIFIED_REGRESSION
    assert res.base_exit_code == 0
    assert res.head_exit_code != 0
    assert res.failure_trace is not None and "TypeError" in res.failure_trace

    # Non-diverging test (passes on both base and head) must stay UNVERIFIED_HYPOTHESIS.
    non_diverging = ContractHypothesis(
        has_drift=True,
        drift_category=DriftCategory.NULLABILITY,
        violated_assumption="Positive rate still works",
        confidence=0.4,
        reproduction_test_code=(
            "from checkout import calculate_total\n\n"
            "def test_positive():\n"
            "    assert calculate_total(100.0, 0.1) == 90.0\n"
        ),
        test_framework="pytest",
    )
    unverified = verify_hypothesis(tmp_path, "base_ref", "head_ref", pair, non_diverging)
    assert unverified.status == VerificationStatus.UNVERIFIED_HYPOTHESIS
    assert unverified.base_exit_code == 0
    assert unverified.head_exit_code == 0

    # End-to-end pipeline with fake client produces BlastRadiusReport and cleans worktrees.
    client = _FakeGenAIClient(repro_hyp)
    report = run_analysis_pipeline(tmp_path, "base_ref", "head_ref", client=client, max_workers=4)
    assert report.summary_stats["verified_regressions"] == 1
    assert report.summary_stats["total_pairs"] == 1

    # Cached CLI end-to-end check: `blastradius analyze --fail-on-regression --format markdown`
    # runs with zero GEMINI_API_KEY using `.blastradius_cache/` and exits 1 on verified regression.
    from typer.testing import CliRunner
    from blastradius.cli import app as cli_app

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    out_report = tmp_path / "ci_report.json"
    cli_res = CliRunner().invoke(
        cli_app,
        [
            "analyze",
            "--repo",
            str(tmp_path),
            "--base",
            "base_ref",
            "--head",
            "head_ref",
            "--out",
            str(out_report),
            "--format",
            "markdown",
            "--fail-on-regression",
        ],
    )
    assert cli_res.exit_code == 1
    assert "## BlastRadius Report" in cli_res.output
    assert out_report.is_file()

    # Ensure only the main worktree remains registered.
    worktree_list = _git(tmp_path, "worktree", "list", "--porcelain")
    assert worktree_list.count("worktree ") == 1
    # Ensure no temporary test files leaked into the active working tree.
    assert not any(p.name.startswith("_blastradius_repro_") for p in tmp_path.iterdir())
