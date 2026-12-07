from __future__ import annotations

from importlib import resources
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from blastradius.schemas import BlastRadiusReport, VerificationResult
from blastradius.slicer.ast_parser import detect_language, parse_source
from blastradius.slicer.diff_mapper import build_symbol_unified_diff, get_file_at_ref

DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _resolve_asset_dir(explicit: Path | None, repo_rel: str, packaged_rel: str) -> Path | None:
    if explicit is not None:
        return explicit
    repo_candidate = DEFAULT_PROJECT_ROOT / repo_rel
    if repo_candidate.exists():
        return repo_candidate
    try:
        pkg_candidate = Path(str(resources.files("blastradius").joinpath("_assets", packaged_rel)))
        if pkg_candidate.exists():
            return pkg_candidate
    except Exception:
        pass
    return None


def load_demo_report(fixtures_dir: Path | None = None) -> tuple[BlastRadiusReport, dict[str, dict[str, str]]]:
    """Load pre-verified offline BlastRadiusReport and companion callee diffs."""
    base_dir = _resolve_asset_dir(fixtures_dir, "demo_fixtures", "demo_fixtures")
    if base_dir is None:
        raise FileNotFoundError("Demo fixture directory 'demo_fixtures' not found.")
    report_path = base_dir / "sample_run.json"
    if not report_path.is_file():
        raise FileNotFoundError(f"Demo fixture not found: {report_path}")
    report = BlastRadiusReport.model_validate_json(report_path.read_text(encoding="utf-8"))

    diffs: dict[str, dict[str, str]] = {}
    diffs_path = base_dir / "sample_diffs.json"
    if diffs_path.is_file():
        diffs = json.loads(diffs_path.read_text(encoding="utf-8"))
    return report, diffs


def _resolve_callee_diff(
    report: BlastRadiusReport,
    callee_id: str,
    diffs: dict[str, dict[str, str]],
    repo_root: Path | None,
) -> dict[str, str]:
    if callee_id in diffs:
        return diffs[callee_id]

    node = next((n for n in report.nodes if n.symbol_id == callee_id), None)
    if node is None:
        raise HTTPException(status_code=404, detail=f"Callee symbol not found: {callee_id}")

    before_code = ""
    if repo_root is not None and (repo_root / ".git").exists():
        base_src = get_file_at_ref(repo_root, report.base_ref, node.file_path)
        lang = detect_language(node.file_path)
        if base_src and lang is not None:
            parsed = parse_source(base_src, node.file_path, lang)
            match = next(
                (s for s in parsed.symbols if s.symbol_id == callee_id or s.name == node.name),
                None,
            )
            if match is not None:
                before_code = match.source_code

    unified_diff = build_symbol_unified_diff(callee_id, before_code, node.source_code)
    payload = {
        "callee_id": callee_id,
        "before_code": before_code,
        "after_code": node.source_code,
        "unified_diff": unified_diff,
    }
    diffs[callee_id] = payload
    return payload


def create_app(
    report: BlastRadiusReport,
    diffs: dict[str, dict[str, str]] | None = None,
    repo_root: Path | None = None,
    frontend_dist_dir: Path | None = None,
) -> FastAPI:
    """Create a FastAPI app serving the BlastRadiusReport API and built React Flow UI."""
    app = FastAPI(title="BlastRadius API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    diff_cache = dict(diffs or {})
    results_by_id: dict[str, VerificationResult] = {r.pair_id: r for r in report.results}

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/report", response_model=BlastRadiusReport)
    def get_report() -> BlastRadiusReport:
        return report

    @app.get("/api/results/{pair_id:path}", response_model=VerificationResult)
    def get_result(pair_id: str) -> VerificationResult:
        res = results_by_id.get(pair_id)
        if res is None:
            raise HTTPException(status_code=404, detail=f"Result not found: {pair_id}")
        return res

    @app.get("/api/diff/{callee_id:path}")
    def get_diff(callee_id: str) -> dict[str, Any]:
        return _resolve_callee_diff(report, callee_id, diff_cache, repo_root)

    dist_dir = _resolve_asset_dir(frontend_dist_dir, "frontend/dist", "frontend_dist")
    if dist_dir is not None and dist_dir.is_dir() and (dist_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend")
    else:

        @app.get("/", response_class=HTMLResponse)
        def fallback_index() -> str:
            return (
                "<!doctype html><html><body style='font-family:sans-serif;padding:2rem'>"
                "<h1>BlastRadius API Server</h1>"
                "<p>API ready at <a href='/api/report'>/api/report</a>. "
                "Build <code>frontend/</code> (<code>npm run build</code>) to serve the interactive UI.</p>"
                "</body></html>"
            )

    return app
