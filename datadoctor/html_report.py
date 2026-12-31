"""Generate a gorgeous, zero-CDN, self-contained interactive HTML audit report."""

from __future__ import annotations

import html
import json
from pathlib import Path

from datadoctor.models import AuditReport, ColumnProfile


def _score_color(score: float) -> str:
    if score >= 85:
        return "#10b981"
    if score >= 68:
        return "#f59e0b"
    return "#f43f5e"


def _sparkline_svg(col: ColumnProfile) -> str:
    if col.histogram:
        mx = max(col.histogram) or 1
        bars = []
        w = 18
        for i, val in enumerate(col.histogram):
            h = max(3, int((val / mx) * 34))
            x = i * 20 + 2
            y = 38 - h
            bars.append(f'<rect x="{x}" y="{y}" width="{w - 2}" height="{h}" rx="3" fill="#22d3ee" fill-opacity="0.85"/>')
        return f'<svg viewBox="0 0 244 42" class="spark" aria-label="Distribution">{"".join(bars)}</svg>'
    if col.top_values:
        mx = max(v for _, v in col.top_values) or 1
        rows = []
        for label, cnt in col.top_values[:3]:
            pct = max(4, int((cnt / mx) * 100))
            esc_l = html.escape(label[:18])
            rows.append(
                f'<div class="cat-row"><span class="cat-name">{esc_l}</span>'
                f'<div class="cat-track"><div class="cat-fill" style="width:{pct}%"></div></div>'
                f'<span class="cat-cnt">{cnt}</span></div>'
            )
        return f'<div class="cat-bars">{"".join(rows)}</div>'
    return '<div class="muted small">No distribution data</div>'


def render_html_report(report: AuditReport, output_path: str | Path | None = None) -> str:
    """Render AuditReport into a standalone dark-mode HTML file."""
    color = _score_color(report.health_score)
    circumference = 2 * 3.14159 * 54
    offset = circumference * (1.0 - max(0.0, min(100.0, report.health_score)) / 100.0)

    pillar_labels = {
        "completeness": "Completeness",
        "validity": "Validity",
        "uniqueness": "Uniqueness",
        "consistency": "Consistency",
        "privacy_ml": "Privacy & ML Safety",
    }
    pillars_html = "".join(
        f'<div class="pillar">'
        f'<div class="pillar-top"><span>{pillar_labels.get(k, k)}</span><strong>{v:.1f}</strong></div>'
        f'<div class="bar-track"><div class="bar-fill" style="width:{v:.1f}%;background:{_score_color(v)}"></div></div>'
        f"</div>"
        for k, v in report.category_scores.items()
    )

    issue_rows = []
    for iss in report.issues:
        col_tag = html.escape(iss.column) if iss.column else "dataset"
        issue_rows.append(
            f'<div class="issue" data-sev="{iss.severity}">'
            f'<div class="issue-head">'
            f'<span class="sev sev-{iss.severity}">{iss.severity}</span>'
            f'<span class="issue-title">{html.escape(iss.title)}</span>'
            f'<span class="col-pill">{col_tag}</span>'
            f"</div>"
            f'<div class="issue-detail">{html.escape(iss.detail)}</div>'
            f'<div class="issue-fix">Fix: {html.escape(iss.fix_hint)}</div>'
            f"</div>"
        )
    issues_html = "".join(issue_rows) or '<div class="empty">Zero issues detected — your dataset is spotless!</div>'

    col_cards = []
    for col in report.columns:
        badges = []
        if col.pii_hits:
            badges.append(f'<span class="tag tag-bad">PII: {html.escape(", ".join(col.pii_hits.keys()))}</span>')
        if col.outlier_count:
            badges.append(f'<span class="tag tag-warn">{col.outlier_count} outliers</span>')
        if col.case_variants:
            badges.append('<span class="tag tag-warn">case drift</span>')
        if col.sentinel_null_count:
            badges.append(f'<span class="tag tag-warn">{col.sentinel_null_count} sentinel nulls</span>')
        if col.whitespace_count:
            badges.append('<span class="tag tag-info">whitespace</span>')

        stats_line = (
            f"min {col.numeric_stats['min']} · med {col.numeric_stats['median']} · max {col.numeric_stats['max']}"
            if col.numeric_stats
            else f"{col.unique_count} unique ({col.unique_percent:.0f}%)"
        )
        col_cards.append(
            f'<div class="col-card">'
            f'<div class="col-top">'
            f'<span class="col-name">{html.escape(col.name)}</span>'
            f'<span class="type-pill">{col.inferred_type}</span>'
            f"</div>"
            f'<div class="col-stats">{col.missing_percent:.1f}% missing · {html.escape(stats_line)}</div>'
            f"{_sparkline_svg(col)}"
            f'<div class="tags">{"".join(badges)}</div>'
            f"</div>"
        )

    corr_html = ""
    if report.correlations:
        crows = "".join(
            f'<tr><td><code>{html.escape(c["col_a"])}</code></td>'
            f'<td><code>{html.escape(c["col_b"])}</code></td>'
            f'<td class="mono" style="color:{"#f43f5e" if c["abs_r"] >= 0.9 else "#22d3ee"}">{c["r"]:+.3f}</td>'
            f'<td>{"TARGET" if c["target_pair"] else "FEATURE"}</td></tr>'
            for c in report.correlations
        )
        corr_html = (
            '<section class="card"><h2>Correlations &amp; Leakage Check</h2>'
            "<table><thead><tr><th>Column A</th><th>Column B</th><th>Pearson r</th><th>Pair Type</th></tr></thead>"
            f"<tbody>{crows}</tbody></table></section>"
        )

    raw_json = html.escape(json.dumps(report.to_dict(), indent=2))
    src_esc = html.escape(report.source)
    sum_esc = html.escape(report.summary)

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>DataDoctor Report — {src_esc}</title>
<style>
  :root {{ --bg:#070b14; --card:#0f172a; --card2:#0b1220; --line:rgba(148,163,184,.16); --text:#f1f5f9; --muted:#94a3b8; --dim:#64748b; --mono:ui-monospace,Menlo,Consolas,monospace; --sans:system-ui,-apple-system,Segoe UI,sans-serif; }}
  * {{ box-sizing:border-box; margin:0; padding:0; }}
  body {{ background:radial-gradient(ellipse 65% 40% at 15% 0%,rgba(34,211,238,.09),transparent 60%),var(--bg); color:var(--text); font-family:var(--sans); line-height:1.45; }}
  .wrap {{ max-width:1240px; margin:0 auto; padding:24px 20px 44px; }}
  header {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; padding-bottom:16px; border-bottom:1px solid var(--line); margin-bottom:18px; }}
  .brand {{ font-size:1.25rem; font-weight:800; letter-spacing:-.02em; }} .brand span {{ color:#22d3ee; }}
  .meta {{ font-family:var(--mono); font-size:.75rem; color:var(--muted); }}
  .hero {{ display:grid; grid-template-columns:220px 1fr; gap:18px; align-items:center; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:16px; padding:18px 20px; margin-bottom:16px; box-shadow:0 12px 30px rgba(0,0,0,.3); }}
  .card h2 {{ font-size:1rem; margin-bottom:12px; letter-spacing:-.01em; }}
  .gauge {{ position:relative; width:150px; height:150px; margin:0 auto; }}
  .gauge svg {{ transform:rotate(-90deg); width:150px; height:150px; }}
  .gauge-txt {{ position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; }}
  .score {{ font-family:var(--mono); font-size:2.1rem; font-weight:800; color:{color}; line-height:1; }}
  .grade {{ font-family:var(--mono); font-size:.74rem; color:var(--muted); margin-top:4px; letter-spacing:.08em; }}
  .kpis {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin:12px 0 14px; }}
  .kpi {{ background:var(--card2); border:1px solid var(--line); border-radius:10px; padding:10px 12px; }}
  .kpi-v {{ font-family:var(--mono); font-size:1.15rem; font-weight:700; }} .kpi-l {{ font-size:.68rem; color:var(--dim); text-transform:uppercase; letter-spacing:.06em; }}
  .pillars {{ display:grid; grid-template-columns:repeat(5,1fr); gap:10px; }}
  .pillar {{ background:var(--card2); border:1px solid var(--line); border-radius:10px; padding:9px 11px; }}
  .pillar-top {{ display:flex; justify-content:space-between; font-size:.72rem; color:var(--muted); margin-bottom:6px; }}
  .pillar-top strong {{ font-family:var(--mono); color:var(--text); }}
  .bar-track {{ height:6px; background:rgba(148,163,184,.14); border-radius:999px; overflow:hidden; }}
  .bar-fill {{ height:100%; border-radius:999px; }}
  .filters {{ display:flex; gap:6px; flex-wrap:wrap; margin-bottom:12px; }}
  .fbtn {{ background:var(--card2); color:var(--muted); border:1px solid var(--line); border-radius:999px; padding:4px 11px; font-family:var(--mono); font-size:.7rem; cursor:pointer; }}
  .fbtn.active {{ color:#041016; background:#22d3ee; border-color:#22d3ee; font-weight:700; }}
  .issue {{ background:var(--card2); border:1px solid var(--line); border-left:3px solid #64748b; border-radius:10px; padding:11px 13px; margin-bottom:8px; }}
  .issue[data-sev="CRITICAL"] {{ border-left-color:#f43f5e; }} .issue[data-sev="HIGH"] {{ border-left-color:#f97316; }} .issue[data-sev="MEDIUM"] {{ border-left-color:#f59e0b; }} .issue[data-sev="LOW"] {{ border-left-color:#22d3ee; }}
  .issue-head {{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:4px; }}
  .sev {{ font-family:var(--mono); font-size:.64rem; font-weight:700; padding:2px 7px; border-radius:5px; }}
  .sev-CRITICAL {{ background:rgba(244,63,94,.16); color:#fb7185; }} .sev-HIGH {{ background:rgba(249,115,22,.16); color:#fb923c; }} .sev-MEDIUM {{ background:rgba(245,158,11,.16); color:#fbbf24; }} .sev-LOW {{ background:rgba(34,211,238,.14); color:#22d3ee; }}
  .issue-title {{ font-weight:650; font-size:.86rem; }}
  .col-pill {{ margin-left:auto; font-family:var(--mono); font-size:.68rem; color:#a5f3fc; background:rgba(34,211,238,.1); padding:2px 7px; border-radius:5px; }}
  .issue-detail {{ font-size:.78rem; color:var(--muted); }} .issue-fix {{ font-family:var(--mono); font-size:.72rem; color:#6ee7b7; margin-top:5px; }}
  .grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:12px; }}
  .col-card {{ background:var(--card2); border:1px solid var(--line); border-radius:12px; padding:12px 14px; }}
  .col-top {{ display:flex; justify-content:space-between; align-items:center; gap:8px; margin-bottom:4px; }}
  .col-name {{ font-family:var(--mono); font-weight:700; font-size:.82rem; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  .type-pill {{ font-family:var(--mono); font-size:.62rem; color:#22d3ee; background:rgba(34,211,238,.1); border:1px solid rgba(34,211,238,.25); padding:1px 6px; border-radius:999px; }}
  .col-stats {{ font-size:.7rem; color:var(--dim); margin-bottom:8px; font-family:var(--mono); }}
  .spark {{ width:100%; height:44px; display:block; }}
  .cat-bars {{ display:flex; flex-direction:column; gap:4px; }}
  .cat-row {{ display:grid; grid-template-columns:86px 1fr 28px; align-items:center; gap:6px; font-size:.68rem; }}
  .cat-name {{ color:var(--muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  .cat-track {{ height:6px; background:rgba(148,163,184,.12); border-radius:999px; overflow:hidden; }}
  .cat-fill {{ height:100%; background:#10b981; border-radius:999px; }}
  .cat-cnt {{ font-family:var(--mono); text-align:right; color:var(--dim); }}
  .tags {{ display:flex; flex-wrap:wrap; gap:4px; margin-top:8px; }}
  .tag {{ font-family:var(--mono); font-size:.62rem; padding:2px 6px; border-radius:5px; }}
  .tag-bad {{ background:rgba(244,63,94,.16); color:#fb7185; }} .tag-warn {{ background:rgba(245,158,11,.15); color:#fbbf24; }} .tag-info {{ background:rgba(56,189,248,.14); color:#38bdf8; }}
  table {{ width:100%; border-collapse:collapse; font-size:.78rem; }}
  th, td {{ text-align:left; padding:7px 9px; border-bottom:1px solid var(--line); }}
  th {{ color:var(--dim); font-size:.68rem; text-transform:uppercase; }} .mono {{ font-family:var(--mono); }}
  details summary {{ cursor:pointer; font-size:.82rem; color:var(--muted); }}
  pre {{ margin-top:10px; max-height:280px; overflow:auto; background:#05080f; padding:12px; border-radius:10px; font-family:var(--mono); font-size:.72rem; color:#cbd5e1; }}
  .empty {{ text-align:center; color:#10b981; padding:18px; font-weight:600; }}
  .muted {{ color:var(--muted); }} .small {{ font-size:.72rem; }}
  footer {{ text-align:center; font-size:.72rem; color:var(--dim); margin-top:14px; }}
  @media (max-width:960px) {{ .hero {{ grid-template-columns:1fr; }} .pillars {{ grid-template-columns:repeat(2,1fr); }} .grid {{ grid-template-columns:1fr; }} .kpis {{ grid-template-columns:repeat(2,1fr); }} }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div class="brand">Data<span>Doctor</span> Audit Report</div>
    <div class="meta">{src_esc} · {report.duration_ms:.1f} ms · zero-dependency engine</div>
  </header>

  <section class="card hero">
    <div class="gauge">
      <svg viewBox="0 0 130 130">
        <circle cx="65" cy="65" r="54" fill="none" stroke="rgba(148,163,184,.16)" stroke-width="11"/>
        <circle cx="65" cy="65" r="54" fill="none" stroke="{color}" stroke-width="11" stroke-linecap="round"
          stroke-dasharray="{circumference:.1f}" stroke-dashoffset="{offset:.1f}"/>
      </svg>
      <div class="gauge-txt">
        <div class="score">{report.health_score:.0f}</div>
        <div class="grade">GRADE {report.grade}</div>
      </div>
    </div>
    <div>
      <p style="font-size:.95rem;color:#e2e8f0;font-weight:500;">{sum_esc}</p>
      <div class="kpis">
        <div class="kpi"><div class="kpi-v">{report.row_count:,}</div><div class="kpi-l">Rows</div></div>
        <div class="kpi"><div class="kpi-v">{report.column_count}</div><div class="kpi-l">Columns</div></div>
        <div class="kpi"><div class="kpi-v">{report.duplicate_rows}</div><div class="kpi-l">Duplicates ({report.duplicate_percent:.1f}%)</div></div>
        <div class="kpi"><div class="kpi-v">{len(report.issues)}</div><div class="kpi-l">Issues Found</div></div>
      </div>
      <div class="pillars">{pillars_html}</div>
    </div>
  </section>

  <section class="card">
    <h2>Detected Issues ({len(report.issues)})</h2>
    <div class="filters">
      <button class="fbtn active" onclick="filterIssues('ALL', this)">ALL</button>
      <button class="fbtn" onclick="filterIssues('CRITICAL', this)">CRITICAL</button>
      <button class="fbtn" onclick="filterIssues('HIGH', this)">HIGH</button>
      <button class="fbtn" onclick="filterIssues('MEDIUM', this)">MEDIUM</button>
      <button class="fbtn" onclick="filterIssues('LOW', this)">LOW</button>
    </div>
    <div id="issues">{issues_html}</div>
  </section>

  {corr_html}

  <section class="card">
    <h2>Column Profiles ({len(report.columns)})</h2>
    <div class="grid">{"".join(col_cards)}</div>
  </section>

  <section class="card">
    <details>
      <summary>Inspect raw JSON report</summary>
      <pre>{raw_json}</pre>
    </details>
  </section>

  <footer>Generated by <strong>DataDoctor</strong> · github.com/harinibabu23-smart/datadoctor</footer>
</div>
<script>
function filterIssues(sev, btn) {{
  document.querySelectorAll('.fbtn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.querySelectorAll('.issue').forEach(el => {{
    el.style.display = (sev === 'ALL' || el.dataset.sev === sev) ? 'block' : 'none';
  }});
}}
</script>
</body>
</html>
"""
    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(doc, encoding="utf-8")
    return doc
