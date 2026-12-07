from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from blastradius.cli import app as cli_app
from blastradius.schemas import BlastRadiusReport, VerificationStatus
from blastradius.server import app as server_app
from blastradius.server.app import create_app, load_demo_report


def test_demo_fixture_loads_and_serves_offline_without_gemini_key(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    report, diffs = load_demo_report()
    assert isinstance(report, BlastRadiusReport)
    assert report.repo_name == "py-api-client"
    assert report.summary_stats["verified_regressions"] == 2
    assert report.summary_stats["unverified_hypotheses"] == 1
    assert report.summary_stats["safe_callers"] == 1

    app = create_app(report=report, diffs=diffs)
    client = TestClient(app)

    health_resp = client.get("/api/health")
    assert health_resp.status_code == 200
    assert health_resp.json() == {"status": "ok"}

    report_resp = client.get("/api/report")
    assert report_resp.status_code == 200
    validated = BlastRadiusReport.model_validate(report_resp.json())
    assert validated.repo_name == "py-api-client"
    statuses = {r.status for r in validated.results}
    assert statuses == {
        VerificationStatus.VERIFIED_REGRESSION,
        VerificationStatus.UNVERIFIED_HYPOTHESIS,
        VerificationStatus.SAFE_CALLER,
    }

    first_pair = validated.results[0].pair_id
    res_resp = client.get(f"/api/results/{first_pair}")
    assert res_resp.status_code == 200
    assert res_resp.json()["pair_id"] == first_pair

    diff_resp = client.get("/api/diff/client/http.py::decode_json_body")
    assert diff_resp.status_code == 200
    diff_data = diff_resp.json()
    assert "return None" in diff_data["after_code"]
    assert "return {}" in diff_data["before_code"]


def test_demo_cli_renders_call_tree_and_exit_codes(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    runner = CliRunner()
    result = runner.invoke(cli_app, ["demo", "--cli"])
    assert result.exit_code == 0
    normalized = " ".join(result.output.replace("│", " ").split())
    assert "py-api-client" in normalized
    assert "1 Safe Caller" in normalized
    assert "2 Verified Regressions" in normalized
    assert "base: 0 -> head: 1" in normalized
    assert "AttributeError" in normalized


def test_demo_cli_markdown_and_view_command(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    runner = CliRunner()

    md_res = runner.invoke(cli_app, ["demo", "--cli", "--format", "markdown"])
    assert md_res.exit_code == 0
    assert "## BlastRadius Report" in md_res.output
    assert "### Verified Regressions" in md_res.output

    report, _ = load_demo_report()
    saved_path = tmp_path / "saved_report.json"
    saved_path.write_text(report.model_dump_json(), encoding="utf-8")

    view_res = runner.invoke(cli_app, ["view", str(saved_path), "--cli"])
    assert view_res.exit_code == 0
    assert "py-api-client" in view_res.output


def test_analyze_validates_non_git_repo_cleanly(tmp_path: Path) -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["analyze", "--repo", str(tmp_path)])
    assert res.exit_code == 1
    assert "Not a git repository" in res.output


def test_packaged_assets_fallback_works_outside_repo_root(tmp_path: Path, monkeypatch) -> None:
    # Simulate non-editable install where DEFAULT_PROJECT_ROOT does not contain demo_fixtures/frontend.
    monkeypatch.setattr(server_app, "DEFAULT_PROJECT_ROOT", tmp_path / "nonexistent")
    report, diffs = load_demo_report()
    assert report.repo_name == "py-api-client"
    assert "client/http.py::decode_json_body" in diffs

    app = create_app(report=report, diffs=diffs)
    client = TestClient(app)
    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert 'id="root"' in index_resp.text


def test_doctor_command_reports_environment_checks() -> None:
    runner = CliRunner()
    res = runner.invoke(cli_app, ["doctor"])
    assert res.exit_code == 0
    assert "BlastRadius Environment Check" in res.output
    assert "Python >= 3.11" in res.output
    assert "Demo & UI assets" in res.output
