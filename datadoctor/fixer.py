"""Safe, deterministic dataset auto-cleaner producing before/after audit diffs."""

from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from datadoctor.auditor import SENTINEL_NULLS, audit_rows
from datadoctor.models import AuditReport, FixAction
from datadoctor.readers import read_dataset, write_csv


def fix_rows(
    headers: list[str],
    rows: list[dict[str, str]],
    *,
    source: str = "<in-memory>",
    target: str | None = None,
    drop_constant: bool = False,
) -> tuple[list[str], list[dict[str, str]], list[FixAction], AuditReport, AuditReport]:
    """Clean common reversible quality issues safely and return before/after reports.

    Actions applied:
    1. Trim leading/trailing whitespace across all cells.
    2. Normalize hidden sentinel nulls ('N/A', 'null', '-', 'unknown', etc.) to ''.
    3. Normalize inconsistent casing in categorical columns to the dominant spelling.
    4. Remove exact duplicate rows (preserving first occurrence).
    5. Optionally drop constant (zero-variance) columns when drop_constant=True.
    """
    before = audit_rows(headers, rows, source=source, target=target)
    actions: list[FixAction] = []
    cleaned: list[dict[str, str]] = [dict(r) for r in rows]
    out_headers = list(headers)

    # 1. Trim whitespace & 2. Normalize sentinel nulls
    for col in out_headers:
        trimmed = 0
        sentinels = 0
        for row in cleaned:
            raw = row[col]
            stripped = raw.strip()
            if stripped != raw:
                row[col] = stripped
                trimmed += 1
            if stripped != "" and stripped.lower() in SENTINEL_NULLS:
                row[col] = ""
                sentinels += 1
        if trimmed:
            actions.append(FixAction("trim_whitespace", col, trimmed, f"Trimmed spaces in {trimmed} cell(s)."))
        if sentinels:
            actions.append(FixAction("normalize_nulls", col, sentinels, f"Converted {sentinels} sentinel null(s) to empty."))

    # 3. Normalize casing variants to the most frequent spelling per column
    profile_map = {p.name: p for p in before.columns}
    for col in out_headers:
        prof = profile_map.get(col)
        if not prof or not prof.case_variants:
            continue
        counts_by_lower: dict[str, Counter[str]] = defaultdict(Counter)
        for row in cleaned:
            v = row[col]
            if v:
                counts_by_lower[v.lower()][v] += 1
        canonical = {low: ctr.most_common(1)[0][0] for low, ctr in counts_by_lower.items() if len(ctr) > 1}
        if not canonical:
            continue
        fixed_cnt = 0
        for row in cleaned:
            v = row[col]
            canon = canonical.get(v.lower())
            if canon and v != canon:
                row[col] = canon
                fixed_cnt += 1
        if fixed_cnt:
            actions.append(FixAction("normalize_casing", col, fixed_cnt, f"Standardized casing for {fixed_cnt} cell(s)."))

    # 4. Drop exact duplicates (after trimming/casing fixes so disguised dups are caught too!)
    seen: set[tuple[str, ...]] = set()
    deduped: list[dict[str, str]] = []
    dropped = 0
    for row in cleaned:
        sig = tuple(row[h] for h in out_headers)
        if sig in seen:
            dropped += 1
        else:
            seen.add(sig)
            deduped.append(row)
    cleaned = deduped
    if dropped:
        actions.append(FixAction("drop_duplicates", None, dropped, f"Removed {dropped} exact duplicate row(s)."))

    # 5. Optional: drop constant columns
    if drop_constant:
        keep_cols: list[str] = []
        for col in out_headers:
            distinct = {r[col] for r in cleaned if r[col] != ""}
            if len(distinct) <= 1 and col != target:
                actions.append(FixAction("drop_constant_column", col, len(cleaned), f"Dropped constant/empty column `{col}`."))
            else:
                keep_cols.append(col)
        out_headers = keep_cols
        cleaned = [{h: r[h] for h in out_headers} for r in cleaned]

    after = audit_rows(out_headers, cleaned, source=f"{source} (cleaned)", target=target)
    return out_headers, cleaned, actions, before, after


def fix_file(
    input_path: str | Path,
    output_path: str | Path,
    *,
    target: str | None = None,
    drop_constant: bool = False,
) -> dict[str, Any]:
    """Clean a dataset file and write the sanitized CSV output."""
    headers, rows = read_dataset(input_path)
    out_headers, cleaned, actions, before, after = fix_rows(
        headers,
        rows,
        source=str(input_path),
        target=target,
        drop_constant=drop_constant,
    )
    write_csv(output_path, out_headers, cleaned)
    return {
        "input": str(input_path),
        "output": str(output_path),
        "rows_before": before.row_count,
        "rows_after": after.row_count,
        "score_before": before.health_score,
        "score_after": after.health_score,
        "grade_before": before.grade,
        "grade_after": after.grade,
        "actions": [a.to_dict() for a in actions],
    }
