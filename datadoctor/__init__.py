"""DataDoctor: Universal dataset health check, anomaly, PII & leakage auditor."""

from datadoctor.auditor import audit_file, audit_rows
from datadoctor.fixer import fix_file, fix_rows
from datadoctor.html_report import render_html_report

__all__ = ["audit_file", "audit_rows", "fix_file", "fix_rows", "render_html_report"]
__version__ = "0.1.0"
