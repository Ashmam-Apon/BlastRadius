from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from blastradius.schemas import BlastRadiusReport, VerificationStatus
from blastradius.server.app import create_app, load_demo_report


def test_demo_fixture_loads_and_serves_offline_without_gemini_key(monkeypatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    report, diffs = load_demo_report()
    assert isinstance(report, BlastRadiusReport)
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
    assert validated.repo_name == "acme-commerce"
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

    diff_resp = client.get("/api/diff/pricing/discounts.py::resolve_tier_discount")
    assert diff_resp.status_code == 200
    diff_data = diff_resp.json()
    assert "return None" in diff_data["after_code"]
    assert '{"rate": 0.0' in diff_data["before_code"]
