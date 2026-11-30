from __future__ import annotations

from pathlib import Path
import threading
import webbrowser
from rich.console import Console
from rich.tree import Tree
import typer
import uvicorn

from blastradius.pipeline import run_analysis_pipeline
from blastradius.schemas import BlastRadiusReport, VerificationResult, VerificationStatus
from blastradius.server.app import create_app, load_demo_report
from blastradius.slicer.call_graph import slice_upstream_callers

app = typer.Typer(
    name="blastradius",
    help="Detect silent behavioral regressions via AST slicing, Gemini contract analysis, and sandboxed verification.",
    no_args_is_help=True,
)


def _trim_failure_trace(trace: str | None) -> str | None:
    if not trace:
        return None
    lines = [line.rstrip() for line in trace.splitlines() if line.strip()]
    error_lines = [line for line in lines if line.startswith("E ") or "Error:" in line]
    if error_lines:
        raw = error_lines[-1]
        return raw[1:].strip() if raw.startswith("E ") else raw
    return lines[-1] if lines else None


def _status_tag(status: VerificationStatus) -> str:
    if status == VerificationStatus.VERIFIED_REGRESSION:
        return "[bold red]VERIFIED[/bold red]"
    if status == VerificationStatus.UNVERIFIED_HYPOTHESIS:
        return "[yellow]UNVERIFIED[/yellow]"
    return "[dim]SAFE[/dim]"


def _format_exit_codes(res: VerificationResult) -> str:
    if res.base_exit_code is None and res.head_exit_code is None:
        return "[dim]skipped (no drift)[/dim]"
    base_str = str(res.base_exit_code) if res.base_exit_code is not None else "n/a"
    head_str = str(res.head_exit_code) if res.head_exit_code is not None else "n/a"
    return f"base: {base_str} -> head: {head_str}"


def render_report_cli(report: BlastRadiusReport, console: Console | None = None) -> None:
    """Render a concise call-path tree, exit codes, and trimmed failure traces with Rich."""
    out = console or Console()
    stats = report.summary_stats
    verified = stats.get("verified_regressions", 0)
    unverified = stats.get("unverified_hypotheses", 0)
    safe = stats.get("safe_callers", 0)
    v_label = "Verified Regression" if verified == 1 else "Verified Regressions"
    s_label = "Safe Caller" if safe == 1 else "Safe Callers"

    out.print(
        f"[bold]{report.repo_name}[/bold]  [dim]{report.base_ref}..{report.head_ref}[/dim]  "
        f"[red]{verified} {v_label}[/red] · "
        f"[yellow]{unverified} Unverified[/yellow] · "
        f"[dim]{safe} {s_label}[/dim]"
    )

    results_by_caller = {r.caller_id: r for r in report.results}
    edges_by_callee: dict[str, list[tuple[str, int, int]]] = {}
    for edge in report.edges:
        edges_by_callee.setdefault(edge.callee_id, []).append(
            (edge.caller_id, edge.call_site_line, edge.hop_distance)
        )

    modified_nodes = [n for n in report.nodes if n.is_modified]
    for mod in modified_nodes:
        tree = Tree(f"[bold white]{mod.symbol_id}[/bold white] [dim](modified)[/dim]")
        _attach_callers(tree, mod.symbol_id, edges_by_callee, results_by_caller, visited={mod.symbol_id})
        out.print(tree)


def _attach_callers(
    parent_branch: Tree,
    callee_id: str,
    edges_by_callee: dict[str, list[tuple[str, int, int]]],
    results_by_caller: dict[str, VerificationResult],
    visited: set[str],
) -> None:
    for caller_id, call_line, hop in edges_by_callee.get(callee_id, []):
        if caller_id in visited:
            continue
        res = results_by_caller.get(caller_id)
        if res is not None:
            label = (
                f"{_status_tag(res.status)}  [bold]{caller_id}[/bold] "
                f"[dim]({hop}-hop :L{call_line}, {_format_exit_codes(res)})[/dim]"
            )
            branch = parent_branch.add(label)
            if res.status == VerificationStatus.VERIFIED_REGRESSION:
                trimmed = _trim_failure_trace(res.failure_trace)
                if trimmed:
                    branch.add(f"[red]{trimmed}[/red]")
        else:
            branch = parent_branch.add(f"[bold]{caller_id}[/bold] [dim]({hop}-hop :L{call_line})[/dim]")
        _attach_callers(
            branch,
            caller_id,
            edges_by_callee,
            results_by_caller,
            visited | {caller_id},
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
    import json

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
    render_report_cli(report)
    typer.echo(f"Report written to {out}")


@app.command("demo")
def demo_cmd(
    port: int = typer.Option(8765, "--port", help="Port for FastAPI demo server."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for FastAPI demo server."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open the browser automatically."),
    cli: bool = typer.Option(False, "--cli", help="Print the call-path tree and failure traces to stdout without starting the server."),
) -> None:
    """Launch offline BlastRadius demo server (or print terminal tree with --cli)."""
    report, diffs = load_demo_report()
    if cli:
        render_report_cli(report)
        return
    fastapi_app = create_app(report=report, diffs=diffs)
    url = f"http://{host}:{port}"
    typer.echo(f"Starting BlastRadius offline demo at {url} (no GEMINI_API_KEY required)...")
    if not no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
