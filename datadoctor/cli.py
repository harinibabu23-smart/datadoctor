"""Command-line interface for DataDoctor."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from datadoctor.auditor import audit_file
from datadoctor.fixer import fix_file
from datadoctor.html_report import render_html_report
from datadoctor.models import AuditReport

_COLORS = {
    "CRITICAL": "\033[91;1m",
    "HIGH": "\033[31;1m",
    "MEDIUM": "\033[33m",
    "LOW": "\033[36m",
    "INFO": "\033[90m",
    "OK": "\033[92;1m",
    "BOLD": "\033[1m",
    "RESET": "\033[0m",
}


def _c(code: str, text: str, use_color: bool) -> str:
    return f"{_COLORS[code]}{text}{_COLORS['RESET']}" if use_color else text


def _print_terminal_report(report: AuditReport, use_color: bool) -> None:
    score_col = "OK" if report.health_score >= 85 else "MEDIUM" if report.health_score >= 68 else "CRITICAL"
    print("=" * 68)
    print(_c("BOLD", "  DataDoctor — Universal Dataset Health Report", use_color))
    print("=" * 68)
    print(f"  Source:      {report.source}")
    print(f"  Shape:       {report.row_count:,} rows × {report.column_count} cols  (dups: {report.duplicate_rows})")
    print(f"  Health:      {_c(score_col, f'{report.health_score:.1f}/100  (Grade {report.grade})', use_color)}")
    print(f"  Time:        {report.duration_ms:.2f} ms")
    print("-" * 68)
    for k, v in report.category_scores.items():
        bar_len = int(v / 5)
        bar = "█" * bar_len + "░" * (20 - bar_len)
        print(f"  {k:<14} {bar}  {v:5.1f}")
    print("-" * 68)
    if not report.issues:
        print(_c("OK", "  ✓ Zero issues detected — dataset is clean!", use_color))
    else:
        for iss in report.issues:
            tag = _c(iss.severity, f"[{iss.severity:<8}]", use_color)
            col = f"({iss.column})" if iss.column else "(dataset)"
            print(f"  {tag} {iss.title} {col}")
            if iss.fix_hint:
                print(f"             ↳ Fix: {iss.fix_hint}")
    print("=" * 68)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="datadoctor",
        description="One-command health check, anomaly, PII, and ML target-leakage auditor for any dataset.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_audit = sub.add_parser("audit", help="Audit a CSV, TSV, JSON, NDJSON, or XLSX dataset")
    p_audit.add_argument("file", help="Path to dataset file")
    p_audit.add_argument("--target", default=None, help="Target column name for ML leakage checks")
    p_audit.add_argument("--html", default=None, help="Write standalone interactive HTML report to path")
    p_audit.add_argument("--json", default=None, dest="json_out", help="Write JSON report to path")
    p_audit.add_argument("--fail-below", type=float, default=None, help="Exit with code 1 if health score is below threshold (CI mode)")
    p_audit.add_argument("--no-color", action="store_true", help="Disable ANSI colors")

    p_fix = sub.add_parser("fix", help="Safely auto-clean common dataset issues")
    p_fix.add_argument("file", help="Input dataset path")
    p_fix.add_argument("-o", "--output", required=True, help="Output cleaned CSV path")
    p_fix.add_argument("--target", default=None, help="Optional target column for before/after score")
    p_fix.add_argument("--drop-constant", action="store_true", help="Also drop constant/empty columns")
    p_fix.add_argument("--html", default=None, help="Write HTML audit report of the cleaned dataset")
    p_fix.add_argument("--no-color", action="store_true", help="Disable ANSI colors")

    args = parser.parse_args()
    use_color = sys.stdout.isatty() and not getattr(args, "no_color", False)

    if args.command == "audit":
        report = audit_file(args.file, target=args.target)
        _print_terminal_report(report, use_color)
        if args.html:
            render_html_report(report, args.html)
            print(f"Saved HTML report → {args.html}")
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
            print(f"Saved JSON report → {args.json_out}")
        if args.fail_below is not None and report.health_score < args.fail_below:
            sys.exit(1)
        return

    result = fix_file(args.file, args.output, target=args.target, drop_constant=args.drop_constant)
    print("=" * 64)
    print(_c("BOLD", "  DataDoctor — Auto-Clean Summary", use_color))
    print("=" * 64)
    print(f"  Input:   {result['input']} ({result['rows_before']} rows)")
    print(f"  Output:  {result['output']} ({result['rows_after']} rows)")
    after_txt = f"{result['score_after']:.1f} (Grade {result['grade_after']})"
    print(
        f"  Health:  {result['score_before']:.1f} (Grade {result['grade_before']}) "
        f"→ {_c('OK', after_txt, use_color)}"
    )
    print("-" * 64)
    for act in result["actions"]:
        print(f"  • {act['action']}: {act['detail']}")
    print("=" * 64)
    if args.html:
        after_report = audit_file(args.output, target=args.target)
        render_html_report(after_report, args.html)
        print(f"Saved cleaned HTML report → {args.html}")


if __name__ == "__main__":
    main()
