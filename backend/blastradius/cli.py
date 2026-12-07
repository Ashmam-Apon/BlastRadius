from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from typing import Literal
import webbrowser
from rich.console import Console
from rich.table import Table
from rich.tree import Tree
import typer
import uvicorn

from blastradius.analyzer.gemini_client import DEFAULT_MODEL, MissingApiKeyError
from blastradius.pipeline import run_analysis_pipeline
from blastradius.schemas import BlastRadiusReport, VerificationResult, VerificationStatus
from blastradius.server.app import _resolve_asset_dir, create_app, load_demo_report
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


def _validate_git_refs(repo_root: Path, base: str, head: str) -> None:
    """Validate repository and git refs before running slicing or worktrees."""
    err_console = Console(stderr=True)
    if not repo_root.is_dir():
        err_console.print(f"[red]Error:[/red] Repository path does not exist: {repo_root}")
        raise typer.Exit(code=1)

    inside = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if inside.returncode != 0:
        err_console.print(
            f"[red]Error:[/red] Not a git repository: {repo_root}. "
            "Run inside a git repo, pass `--repo <path>`, or try `blastradius demo`."
        )
        raise typer.Exit(code=1)

    for label, ref in (("base", base), ("head", head)):
        check = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        if check.returncode != 0:
            err_console.print(
                f"[red]Error:[/red] Git {label} ref '{ref}' not found in {repo_root}. "
                f"Pass `--{label} <commit_or_branch>` explicitly."
            )
            raise typer.Exit(code=1)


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

    if not report.results:
        out.print("[dim]No modified Python/TypeScript symbols with upstream callers found.[/dim]")
        return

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


def render_report_markdown(report: BlastRadiusReport) -> str:
    """Render a GitHub-flavored Markdown report suitable for PR comments and CI logs."""
    stats = report.summary_stats
    verified = stats.get("verified_regressions", 0)
    unverified = stats.get("unverified_hypotheses", 0)
    safe = stats.get("safe_callers", 0)
    v_label = "Verified Regression" if verified == 1 else "Verified Regressions"
    s_label = "Safe Caller" if safe == 1 else "Safe Callers"

    lines = [
        f"## BlastRadius Report — `{report.repo_name}` (`{report.base_ref}..{report.head_ref}`)",
        "",
        f"**{verified} {v_label}** · **{unverified} Unverified** · **{safe} {s_label}**",
        "",
        "| Caller | Callee | Status | Verification |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for res in report.results:
        if res.base_exit_code is None and res.head_exit_code is None:
            exit_str = "skipped (no drift)"
        else:
            exit_str = f"`base: {res.base_exit_code} -> head: {res.head_exit_code}`"
        lines.append(
            f"| `{res.caller_id}` | `{res.callee_id}` | `{res.status.value}` | {exit_str} |"
        )

    regressions = [r for r in report.results if r.status == VerificationStatus.VERIFIED_REGRESSION]
    if regressions:
        lines.extend(["", "### Verified Regressions"])
        for reg in regressions:
            lines.append(f"- **`{reg.caller_id}` -> `{reg.callee_id}`**")
            if reg.hypothesis is not None:
                lines.append(f"  - {reg.hypothesis.violated_assumption}")
            if reg.failure_trace:
                lines.extend(
                    [
                        "  <details><summary>Failure trace</summary>",
                        "",
                        "  ```text",
                        *[f"  {trace_line}" for trace_line in reg.failure_trace.splitlines()],
                        "  ```",
                        "  </details>",
                    ]
                )
    return "\n".join(lines)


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


def _serve_report(
    report: BlastRadiusReport,
    diffs: dict[str, dict[str, str]] | None = None,
    repo_root: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 8765,
    no_browser: bool = False,
) -> None:
    fastapi_app = create_app(report=report, diffs=diffs, repo_root=repo_root)
    url = f"http://{host}:{port}"
    typer.echo(f"Serving BlastRadius dashboard at {url}...")
    if not no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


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
    _validate_git_refs(repo_root, base, head)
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
    workers: int = typer.Option(4, "--workers", min=1, max=8, help="Concurrent analysis & verification workers."),
    model: str = typer.Option(DEFAULT_MODEL, "--model", help="Gemini model ID."),
    out: Path = typer.Option(Path("blastradius_report.json"), "--out", help="Report output JSON path."),
    output_format: Literal["rich", "markdown", "json"] = typer.Option("rich", "--format", help="Terminal output format (rich, markdown, json)."),
    fail_on_regression: bool = typer.Option(False, "--fail-on-regression", help="Exit with code 1 if any verified regression is detected."),
    serve: bool = typer.Option(False, "--serve", help="Launch the interactive React Flow dashboard after analysis."),
    port: int = typer.Option(8765, "--port", help="Port when --serve is enabled."),
    host: str = typer.Option("127.0.0.1", "--host", help="Host when --serve is enabled."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open browser automatically when --serve is enabled."),
) -> None:
    """Run full 3-stage BlastRadius analysis (AST slice, Gemini synthesis, worktree verification)."""
    repo_root = repo.resolve()
    _validate_git_refs(repo_root, base, head)
    err_console = Console(stderr=True)

    try:
        with Console(stderr=True).status("Running BlastRadius pipeline...") as status:
            report = run_analysis_pipeline(
                repo_root,
                base_ref=base,
                head_ref=head,
                max_hops=max_hops,
                model=model,
                max_workers=workers,
                on_progress=lambda msg: status.update(msg),
            )
    except MissingApiKeyError as exc:
        err_console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    out.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    if output_format == "markdown":
        typer.echo(render_report_markdown(report))
    elif output_format == "json":
        typer.echo(report.model_dump_json(indent=2))
    else:
        render_report_cli(report)
        typer.echo(f"Report written to {out}")

    if serve:
        _serve_report(
            report=report,
            repo_root=repo_root,
            host=host,
            port=port,
            no_browser=no_browser,
        )

    if fail_on_regression and report.summary_stats.get("verified_regressions", 0) > 0:
        raise typer.Exit(code=1)


@app.command("view")
def view_cmd(
    report_path: Path = typer.Argument(..., help="Path to a BlastRadius report JSON file."),
    repo: Path | None = typer.Option(None, "--repo", help="Optional git repository root for resolving diffs."),
    cli: bool = typer.Option(False, "--cli", help="Print report to terminal instead of launching the web UI."),
    output_format: Literal["rich", "markdown", "json"] = typer.Option("rich", "--format", help="Terminal output format when --cli is set."),
    port: int = typer.Option(8765, "--port", help="Port for FastAPI server."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for FastAPI server."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open the browser automatically."),
) -> None:
    """Open an existing BlastRadiusReport JSON in the interactive dashboard (or terminal with --cli)."""
    if not report_path.is_file():
        Console(stderr=True).print(f"[red]Error:[/red] Report file not found: {report_path}")
        raise typer.Exit(code=1)
    report = BlastRadiusReport.model_validate_json(report_path.read_text(encoding="utf-8"))
    if cli:
        if output_format == "markdown":
            typer.echo(render_report_markdown(report))
        elif output_format == "json":
            typer.echo(report.model_dump_json(indent=2))
        else:
            render_report_cli(report)
        return
    repo_root = repo.resolve() if repo is not None else Path(".").resolve()
    _serve_report(
        report=report,
        repo_root=repo_root,
        host=host,
        port=port,
        no_browser=no_browser,
    )


@app.command("demo")
def demo_cmd(
    port: int = typer.Option(8765, "--port", help="Port for FastAPI demo server."),
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host for FastAPI demo server."),
    no_browser: bool = typer.Option(False, "--no-browser", help="Do not open the browser automatically."),
    cli: bool = typer.Option(False, "--cli", help="Print the call-path tree and failure traces to stdout without starting the server."),
    output_format: Literal["rich", "markdown", "json"] = typer.Option("rich", "--format", help="Terminal output format when --cli is set."),
) -> None:
    """Launch offline BlastRadius demo server (or print terminal tree with --cli)."""
    report, diffs = load_demo_report()
    if cli:
        if output_format == "markdown":
            typer.echo(render_report_markdown(report))
        elif output_format == "json":
            typer.echo(report.model_dump_json(indent=2))
        else:
            render_report_cli(report)
        return
    typer.echo("Starting BlastRadius offline demo (no GEMINI_API_KEY required)...")
    _serve_report(report=report, diffs=diffs, host=host, port=port, no_browser=no_browser)


@app.command("doctor")
def doctor_cmd() -> None:
    """Check local environment prerequisites (Python, git, pytest, Node/npx, GEMINI_API_KEY, UI assets)."""
    table = Table(title="BlastRadius Environment Check", show_header=True, header_style="bold")
    table.add_column("Check", style="bold")
    table.add_column("Status")
    table.add_column("Details", style="dim")

    py_ver = sys.version.split()[0]
    table.add_row("Python >= 3.11", "[green]OK[/green]", py_ver)

    git_bin = shutil.which("git")
    if git_bin:
        git_ver = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip()
        table.add_row("git", "[green]OK[/green]", git_ver)
    else:
        table.add_row("git", "[red]MISSING[/red]", "Install Git to slice diffs and run worktree sandboxes")

    pytest_check = subprocess.run([sys.executable, "-m", "pytest", "--version"], capture_output=True, text=True)
    if pytest_check.returncode == 0:
        table.add_row("pytest", "[green]OK[/green]", pytest_check.stdout.strip())
    else:
        table.add_row("pytest", "[yellow]MISSING[/yellow]", "Needed to verify Python regressions")

    npx_bin = shutil.which("npx")
    if npx_bin:
        table.add_row("Node / npx", "[green]OK[/green]", npx_bin)
    else:
        table.add_row("Node / npx", "[dim]OPTIONAL[/dim]", "Only required for TypeScript (vitest) verification")

    if os.environ.get("GEMINI_API_KEY"):
        table.add_row("GEMINI_API_KEY", "[green]SET[/green]", "Ready for live contract-drift analysis")
    else:
        table.add_row("GEMINI_API_KEY", "[yellow]UNSET[/yellow]", "Required for uncached `analyze`; `demo` works offline")

    demo_dir = _resolve_asset_dir(None, "demo_fixtures", "demo_fixtures")
    ui_dir = _resolve_asset_dir(None, "frontend/dist", "frontend_dist")
    assets_ok = bool(demo_dir and (demo_dir / "sample_run.json").is_file() and ui_dir and (ui_dir / "index.html").is_file())
    table.add_row(
        "Demo & UI assets",
        "[green]OK[/green]" if assets_ok else "[red]MISSING[/red]",
        f"demo={demo_dir is not None}, ui={ui_dir is not None}",
    )

    Console().print(table)


if __name__ == "__main__":
    app()
