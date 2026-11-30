from __future__ import annotations

import json
from pathlib import Path
import threading
import webbrowser
import typer
import uvicorn

from blastradius.pipeline import run_analysis_pipeline
from blastradius.server.app import create_app, load_demo_report
from blastradius.slicer.call_graph import slice_upstream_callers

app = typer.Typer(
    name="blastradius",
    help="Detect silent behavioral regressions via AST slicing, Gemini contract analysis, and sandboxed verification.",
    no_args_is_help=True,
)


@app.command("slice")
def slice_cmd(
    base: str = typer.Option("HEAD~1", "--base", help="Base git ref."),
    head: str = typer.Option("HEAD", "--head", help="Head git ref."),
    repo: Path = typer.Option(Path("."), "--repo", help="Path to git repository root."),
    max_hops: int = typer.Option(2, "--max-hops", min=1, max=2, help="Upstream caller hop depth (1 or 2)."),
    out: Path | None = typer.Option(None, "--out", help="Optional output JSON path for sliced pairs."),
) -> None:
    """Run deterministic Stage 1 AST slicing and print/export 1-hop and 2-hop SlicePairs."""
    repo_root = repo.resolve()
    result = slice_upstream_callers(repo_root, base_ref=base, head_ref=head, max_hops=max_hops)
    payload = {
        "nodes": [n.model_dump(mode="json") for n in result.nodes],
        "edges": [e.model_dump(mode="json") for e in result.edges],
        "pairs": [p.model_dump(mode="json") for p in result.pairs],
    }
    if out is not None:
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        typer.echo(f"Wrote {len(result.pairs)} slice pairs to {out}")
    else:
        typer.echo(
            f"Sliced {len(result.nodes)} nodes, {len(result.edges)} edges, {len(result.pairs)} caller pairs."
        )


@app.command("analyze")
def analyze_cmd(
    base: str = typer.Option("HEAD~1", "--base", help="Base git ref."),
    head: str = typer.Option("HEAD", "--head", help="Head git ref."),
    repo: Path = typer.Option(Path("."), "--repo", help="Path to git repository root."),
    max_hops: int = typer.Option(2, "--max-hops", min=1, max=2, help="Upstream caller hop depth (1 or 2)."),
    out: Path = typer.Option(Path("blastradius_report.json"), "--out", help="Report output JSON path."),
) -> None:
    """Run full 3-stage BlastRadius analysis (AST slice, Gemini synthesis, worktree verification)."""
    repo_root = repo.resolve()
    report = run_analysis_pipeline(repo_root, base_ref=base, head_ref=head, max_hops=max_hops)
    out.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    stats = report.summary_stats
    typer.echo(
        f"Report written to {out} | verified_regressions={stats['verified_regressions']}, "
        f"unverified={stats['unverified_hypotheses']}, safe={stats['safe_callers']}."
    )


@app.command("demo")
def demo_cmd(
    port: int = typer.Option(8765, "--port", help="Port for FastAPI demo server."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for FastAPI demo server."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open the browser automatically."),
) -> None:
    """Launch offline BlastRadius demo server from demo_fixtures/sample_run.json."""
    report, diffs = load_demo_report()
    fastapi_app = create_app(report=report, diffs=diffs)
    url = f"http://{host}:{port}"
    typer.echo(f"Starting BlastRadius offline demo at {url} (no GEMINI_API_KEY required)...")
    if not no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
