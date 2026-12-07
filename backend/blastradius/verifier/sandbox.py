from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from blastradius.schemas import (
    ContractHypothesis,
    SlicePair,
    VerificationResult,
    VerificationStatus,
)

_SAFE_ENV_KEYS = (
    "PATH",
    "SYSTEMROOT",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
)


def _sanitized_env(worktree_dir: Path, repo_root: Path, framework: str) -> dict[str, str]:
    """Return stripped environment variables with zero API secrets."""
    env: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    if framework == "pytest":
        env["PYTHONPATH"] = str(worktree_dir)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
    elif framework == "vitest":
        node_modules = repo_root / "node_modules"
        if node_modules.is_dir():
            env["NODE_PATH"] = str(node_modules)
            bin_dir = node_modules / ".bin"
            if bin_dir.is_dir():
                existing_path = env.get("PATH", "")
                env["PATH"] = f"{bin_dir}{os.pathsep}{existing_path}" if existing_path else str(bin_dir)
    return env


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


def _execute_in_worktree(
    worktree_dir: Path,
    repo_root: Path,
    pair_hash: str,
    hypothesis: ContractHypothesis,
    timeout_seconds: float,
) -> tuple[int, str]:
    framework = hypothesis.test_framework
    if framework == "pytest":
        test_name = f"_blastradius_repro_{pair_hash}.py"
        cmd = [sys.executable, "-m", "pytest", "-q", test_name]
    else:
        test_name = f"_blastradius_repro_{pair_hash}.test.ts"
        local_vitest = repo_root / "node_modules" / ".bin" / ("vitest.cmd" if os.name == "nt" else "vitest")
        if local_vitest.is_file():
            cmd = [str(local_vitest), "run", test_name]
        else:
            npx_bin = shutil.which("npx") or "npx"
            cmd = [npx_bin, "vitest", "run", test_name]

    test_path = worktree_dir / test_name
    test_path.write_text(hypothesis.reproduction_test_code, encoding="utf-8")

    try:
        proc = subprocess.run(
            cmd,
            cwd=worktree_dir,
            env=_sanitized_env(worktree_dir, repo_root, framework),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
        )
        combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
        return proc.returncode, combined
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        err = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
        detail = "\n".join(part for part in (out.strip(), err.strip()) if part)
        msg = f"Reproduction test timed out after {timeout_seconds}s"
        return 124, f"{msg}\n{detail}".strip()


def verify_hypothesis(
    repo_root: Path,
    base_ref: str,
    head_ref: str,
    pair: SlicePair,
    hypothesis: ContractHypothesis,
    timeout_seconds: float = 10.0,
) -> VerificationResult:
    """Execute generated reproduction test in isolated base/head git worktrees."""
    pair_id = f"{pair.caller.symbol_id}->{pair.callee.symbol_id}"
    if not hypothesis.has_drift:
        return VerificationResult(
            pair_id=pair_id,
            caller_id=pair.caller.symbol_id,
            callee_id=pair.callee.symbol_id,
            status=VerificationStatus.SAFE_CALLER,
            hypothesis=hypothesis,
        )

    short_hash = hashlib.sha256(pair_id.encode("utf-8")).hexdigest()[:10]
    run_dir = Path(tempfile.mkdtemp(prefix=f"br_sandbox_{short_hash}_"))
    base_dir = run_dir / f"br_base_{short_hash}"
    head_dir = run_dir / f"br_head_{short_hash}"

    started = time.perf_counter()
    base_exit: int | None = None
    head_exit: int | None = None
    failure_trace: str | None = None

    try:
        _run_git(repo_root, ["worktree", "add", "--detach", str(base_dir), base_ref])
        _run_git(repo_root, ["worktree", "add", "--detach", str(head_dir), head_ref])

        base_exit, base_output = _execute_in_worktree(
            base_dir, repo_root, short_hash, hypothesis, timeout_seconds
        )
        head_exit, head_output = _execute_in_worktree(
            head_dir, repo_root, short_hash, hypothesis, timeout_seconds
        )

        if base_exit == 0 and head_exit != 0:
            status = VerificationStatus.VERIFIED_REGRESSION
            failure_trace = head_output or f"Head exited with code {head_exit}"
        else:
            status = VerificationStatus.UNVERIFIED_HYPOTHESIS
            if base_exit != 0:
                failure_trace = f"[base exit={base_exit}]\n{base_output}".strip()
            else:
                failure_trace = (
                    "Reproduction test passed on both base and head revisions "
                    "(no behavioral divergence observed)."
                )
    finally:
        for worktree_dir in (base_dir, head_dir):
            if worktree_dir.exists():
                _run_git(repo_root, ["worktree", "remove", "--force", str(worktree_dir)], check=False)
        _run_git(repo_root, ["worktree", "prune"], check=False)
        shutil.rmtree(run_dir, ignore_errors=True)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return VerificationResult(
        pair_id=pair_id,
        caller_id=pair.caller.symbol_id,
        callee_id=pair.callee.symbol_id,
        status=status,
        hypothesis=hypothesis,
        base_exit_code=base_exit,
        head_exit_code=head_exit,
        failure_trace=failure_trace,
        execution_ms=elapsed_ms,
    )
