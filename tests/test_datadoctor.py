"""Tests for DataDoctor auditor, fixer, readers, HTML report, and CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from datadoctor import audit_file, audit_rows, fix_file, render_html_report

SAMPLE = Path(__file__).resolve().parent.parent / "examples" / "dirty_sales.csv"


def test_audits_dirty_sample_catches_all_key_issues() -> None:
    report = audit_file(SAMPLE, target="churn")
    codes = {i.code for i in report.issues}

    assert report.row_count == 24
    assert report.duplicate_rows == 2
    assert "DD-DUP-ROWS" in codes
    assert "DD-DUP-ID" in codes
    assert "DD-SENTINEL-NULL" in codes
    assert "DD-WHITESPACE" in codes
    assert "DD-CASE-DRIFT" in codes
    assert "DD-MIXED-TYPES" in codes
    assert "DD-OUTLIERS" in codes
    assert "DD-CONSTANT-COL" in codes
    assert "DD-PII-DETECTED" in codes
    assert "DD-TARGET-LEAKAGE" in codes
    assert report.health_score < 70.0


def test_clean_dataset_scores_high() -> None:
    headers = ["user_id", "score", "tier"]
    rows = [
        {"user_id": str(i), "score": str(50 + i * 2), "tier": "pro" if i % 2 == 0 else "free"}
        for i in range(1, 21)
    ]
    report = audit_rows(headers, rows, source="clean.csv")
    assert report.health_score >= 98.0
    assert report.grade == "A"
    assert report.issues == []


def test_fix_improves_health_score_and_cleans_rows(tmp_path: Path) -> None:
    out_csv = tmp_path / "clean_sales.csv"
    res = fix_file(SAMPLE, out_csv, target="churn", drop_constant=True)
    assert out_csv.exists()
    assert res["rows_after"] == 22
    assert res["score_after"] > res["score_before"]

    after = audit_file(out_csv, target="churn")
    after_codes = {i.code for i in after.issues}
    assert "DD-DUP-ROWS" not in after_codes
    assert "DD-WHITESPACE" not in after_codes
    assert "DD-CASE-DRIFT" not in after_codes
    assert "DD-SENTINEL-NULL" not in after_codes
    assert "DD-CONSTANT-COL" not in after_codes


def test_json_and_ndjson_readers(tmp_path: Path) -> None:
    jpath = tmp_path / "data.json"
    jpath.write_text(json.dumps([{"id": 1, "val": 10}, {"id": 2, "val": 20}, {"id": 3, "val": 30}]))
    rep_j = audit_file(jpath)
    assert rep_j.row_count == 3
    assert rep_j.column_count == 2

    npath = tmp_path / "data.ndjson"
    npath.write_text('{"id": 1, "val": 5}\n{"id": 2, "val": 6}\n')
    rep_n = audit_file(npath)
    assert rep_n.row_count == 2


def test_html_report_is_self_contained(tmp_path: Path) -> None:
    report = audit_file(SAMPLE, target="churn")
    html_out = tmp_path / "report.html"
    content = render_html_report(report, html_out)
    assert html_out.exists()
    assert "DataDoctor" in content
    assert "TARGET LEAKAGE" in content.upper()
    assert "http://" not in content.split("<style>")[0]  # no external CDN dependencies


def test_cli_fail_below_returns_nonzero(tmp_path: Path) -> None:
    html_out = tmp_path / "cli_report.html"
    proc = subprocess.run(
        [sys.executable, "-m", "datadoctor.cli", "audit", str(SAMPLE), "--target", "churn", "--html", str(html_out), "--fail-below", "90", "--no-color"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 1
    assert html_out.exists()
    assert "DataDoctor" in proc.stdout
