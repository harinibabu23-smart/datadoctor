"""Core zero-dependency dataset health, anomaly, PII & leakage auditor."""

from __future__ import annotations

import math
import re
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from datadoctor.models import AuditReport, ColumnProfile, ColumnType, Issue, Severity
from datadoctor.readers import read_dataset

SENTINEL_NULLS = {
    "n/a",
    "na",
    "n.a.",
    "null",
    "none",
    "nan",
    "nil",
    "missing",
    "unknown",
    "-",
    "--",
    "?",
    "tbd",
    "undefined",
}

_BOOL_VALUES = {"true", "false", "yes", "no", "y", "n", "t", "f"}
_INT_RE = re.compile(r"^[+-]?\d+$")
_FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.\d*|\.\d+|\d+[eE][+-]?\d+|\d+\.\d+[eE][+-]?\d+)$")
_DATE_RE = re.compile(
    r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)

_PII_PATTERNS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"),
    "phone": re.compile(r"^(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)?\d{3}[\s.-]?\d{4}$"),
    "ssn": re.compile(r"^\d{3}-\d{2}-\d{4}$"),
    "ipv4": re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$"),
    "credit_card": re.compile(r"^(?:\d[ -]?){13,19}$"),
}

_SEV_RANK: dict[Severity, int] = {"CRITICAL": 4, "HIGH": 3, "MEDIUM": 2, "LOW": 1, "INFO": 0}


def _luhn_valid(raw: str) -> bool:
    digits = [int(ch) for ch in raw if ch.isdigit()]
    if not (13 <= len(digits) <= 19):
        return False
    total = 0
    for idx, d in enumerate(reversed(digits)):
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _classify_scalar(val: str) -> str:
    s = val.strip()
    if s.lower() in _BOOL_VALUES:
        return "boolean"
    if _INT_RE.match(s):
        return "integer"
    if _FLOAT_RE.match(s):
        return "float"
    if _DATE_RE.match(s):
        return "date"
    return "text"


def _compute_numeric_stats(values: list[float]) -> tuple[dict[str, float], int, list[int]]:
    n = len(values)
    sorted_v = sorted(values)
    mean = statistics.fmean(sorted_v)
    median = statistics.median(sorted_v)
    std = statistics.pstdev(sorted_v) if n > 1 else 0.0
    q1 = sorted_v[max(0, int(0.25 * (n - 1)))]
    q3 = sorted_v[max(0, int(0.75 * (n - 1)))]
    iqr = q3 - q1

    # Combine IQR (Tukey 1.5x) and MAD modified z-score for robust outlier flagging.
    low_fence = q1 - 1.5 * iqr
    high_fence = q3 + 1.5 * iqr
    mad = statistics.median([abs(x - median) for x in sorted_v]) if n > 1 else 0.0
    outliers = 0
    for x in sorted_v:
        iqr_out = iqr > 0 and (x < low_fence or x > high_fence)
        mad_out = mad > 0 and abs(0.6745 * (x - median) / mad) > 3.5
        if iqr_out and (mad == 0 or mad_out):
            outliers += 1

    # Build 12-bin histogram for inline SVG sparklines.
    vmin, vmax = sorted_v[0], sorted_v[-1]
    bins = [0] * 12
    if vmax > vmin:
        span = vmax - vmin
        for x in sorted_v:
            idx = min(11, int(((x - vmin) / span) * 12))
            bins[idx] += 1
    else:
        bins[6] = n

    stats = {
        "min": round(vmin, 4),
        "q1": round(q1, 4),
        "median": round(median, 4),
        "mean": round(mean, 4),
        "q3": round(q3, 4),
        "max": round(vmax, 4),
        "std": round(std, 4),
    }
    return stats, outliers, bins


def _pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 6 or len(xs) != len(ys):
        return None
    mx = statistics.fmean(xs)
    my = statistics.fmean(ys)
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx < 1e-12 or dy < 1e-12:
        return None
    return num / (dx * dy)


def _to_numeric_if_possible(rows: list[dict[str, str]], col: str) -> list[float | None]:
    out: list[float | None] = []
    for r in rows:
        raw = r[col].strip()
        if raw == "" or raw.lower() in SENTINEL_NULLS:
            out.append(None)
            continue
        low = raw.lower()
        if low in ("true", "yes", "y", "t"):
            out.append(1.0)
            continue
        if low in ("false", "no", "n", "f"):
            out.append(0.0)
            continue
        try:
            out.append(float(raw.replace(",", "")))
        except ValueError:
            out.append(None)
    return out


def _grade_for(score: float) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 68:
        return "C"
    if score >= 52:
        return "D"
    return "F"


def audit_rows(
    headers: list[str],
    rows: list[dict[str, str]],
    *,
    source: str = "<in-memory>",
    target: str | None = None,
) -> AuditReport:
    """Run all DataDoctor quality, anomaly, PII & leakage checks on rows."""
    t0 = time.perf_counter()
    n_rows = len(rows)
    n_cols = len(headers)
    issues: list[Issue] = []
    profiles: list[ColumnProfile] = []

    if n_rows == 0 or n_cols == 0:
        elapsed = (time.perf_counter() - t0) * 1000.0
        issues.append(
            Issue(
                code="DD-EMPTY",
                severity="CRITICAL",
                category="completeness",
                column=None,
                title="Dataset is empty",
                detail="No rows or columns were found to analyze.",
                fix_hint="Verify the file path, delimiter, or header row.",
            )
        )
        return AuditReport(
            source=source,
            row_count=n_rows,
            column_count=n_cols,
            duplicate_rows=0,
            duplicate_percent=0.0,
            health_score=0.0,
            grade="F",
            summary="Dataset is empty (0 rows or 0 columns).",
            target_column=target,
            category_scores={"completeness": 0.0, "validity": 0.0, "uniqueness": 0.0, "consistency": 0.0, "privacy_ml": 100.0},
            issues=issues,
            columns=[],
            duration_ms=round(elapsed, 2),
        )

    # 1. Exact duplicate rows
    seen_rows: set[tuple[str, ...]] = set()
    dup_rows = 0
    for row in rows:
        sig = tuple(row[h] for h in headers)
        if sig in seen_rows:
            dup_rows += 1
        else:
            seen_rows.add(sig)
    dup_pct = (dup_rows / n_rows) * 100.0
    if dup_rows > 0:
        sev: Severity = "HIGH" if dup_pct >= 10 else "MEDIUM" if dup_pct >= 2 else "LOW"
        issues.append(
            Issue(
                code="DD-DUP-ROWS",
                severity=sev,
                category="uniqueness",
                column=None,
                title=f"{dup_rows} exact duplicate row(s) ({dup_pct:.1f}%)",
                detail="Duplicate records inflate aggregates, skew averages, and leak across train/test splits.",
                fix_hint="Run `datadoctor fix <file> -o clean.csv` or `df.drop_duplicates()`.",
                count=dup_rows,
                percent=round(dup_pct, 2),
            )
        )

    # 2. Per-column profiling
    numeric_vectors: dict[str, list[float | None]] = {}
    penalties = defaultdict(float)

    for col in headers:
        raw_vals = [row[col] for row in rows]
        missing = 0
        sentinel = 0
        whitespace_hits = 0
        non_null_vals: list[str] = []
        type_counts: Counter[str] = Counter()
        pii_counts: Counter[str] = Counter()
        case_groups: dict[str, set[str]] = defaultdict(set)

        for raw in raw_vals:
            if raw != raw.strip() and raw.strip() != "":
                whitespace_hits += 1
            s = raw.strip()
            if s == "":
                missing += 1
                continue
            if s.lower() in SENTINEL_NULLS:
                sentinel += 1
                missing += 1
                continue
            non_null_vals.append(s)
            type_counts[_classify_scalar(s)] += 1
            case_groups[s.lower()].add(s)

            # PII detection
            for pii_name, pat in _PII_PATTERNS.items():
                if pat.match(s):
                    if pii_name == "credit_card" and not _luhn_valid(s):
                        continue
                    pii_counts[pii_name] += 1

        nn = len(non_null_vals)
        miss_pct = (missing / n_rows) * 100.0
        counts = Counter(non_null_vals)
        unique_count = len(counts)
        unique_pct = (unique_count / nn * 100.0) if nn else 0.0

        # Infer dominant column type
        inferred: ColumnType
        if nn == 0:
            inferred = "empty"
        else:
            num_count = type_counts["integer"] + type_counts["float"]
            if num_count / nn >= 0.8:
                inferred = "float" if type_counts["float"] > 0 else "integer"
            elif type_counts["boolean"] / nn >= 0.85:
                inferred = "boolean"
            elif type_counts["date"] / nn >= 0.8:
                inferred = "date"
            elif unique_count <= max(20, int(0.25 * nn)):
                inferred = "categorical"
            else:
                inferred = "text"

        # Numeric summary & outliers
        num_stats: dict[str, float] | None = None
        outlier_count = 0
        histogram: list[int] = []
        if inferred in ("integer", "float"):
            parsed_nums: list[float] = []
            for s in non_null_vals:
                try:
                    parsed_nums.append(float(s.replace(",", "")))
                except ValueError:
                    continue
            if parsed_nums:
                num_stats, outlier_count, histogram = _compute_numeric_stats(parsed_nums)
            numeric_vectors[col] = _to_numeric_if_possible(rows, col)
        elif inferred == "boolean":
            numeric_vectors[col] = _to_numeric_if_possible(rows, col)

        # Case inconsistency variants
        case_variants = [sorted(v) for v in case_groups.values() if len(v) > 1][:8]
        # Avoid flagging long free-text or emails
        if inferred in ("text",) and unique_pct > 75:
            case_variants = []

        # Mixed-type warning (e.g., numeric column poisoned with strings)
        mixed_dict = dict(type_counts) if len(type_counts) > 1 and inferred in ("integer", "float", "date", "boolean") else {}

        # Emit column issues
        if inferred == "empty":
            penalties["completeness"] += 16
            issues.append(
                Issue(
                    code="DD-EMPTY-COL",
                    severity="HIGH",
                    category="completeness",
                    column=col,
                    title=f"Column `{col}` is 100% empty",
                    detail="An entirely null column adds noise and should be dropped or fixed upstream.",
                    fix_hint=f"Drop column `{col}`: `df.drop(columns=['{col}'])`.",
                    count=n_rows,
                    percent=100.0,
                )
            )
        elif miss_pct >= 5.0:
            sev = "HIGH" if miss_pct >= 30 else "MEDIUM"
            penalties["completeness"] += min(18.0, miss_pct * 0.35)
            issues.append(
                Issue(
                    code="DD-MISSING",
                    severity=sev,
                    category="completeness",
                    column=col,
                    title=f"{miss_pct:.1f}% missing values in `{col}`",
                    detail=f"{missing} of {n_rows} rows are blank or sentinel nulls.",
                    fix_hint=f"Impute median/mode or investigate upstream nulls in `{col}`.",
                    count=missing,
                    percent=round(miss_pct, 2),
                )
            )

        if sentinel > 0:
            penalties["consistency"] += min(10.0, 2.5 + sentinel / n_rows * 18.0)
            issues.append(
                Issue(
                    code="DD-SENTINEL-NULL",
                    severity="MEDIUM",
                    category="consistency",
                    column=col,
                    title=f"{sentinel} hidden placeholder null(s) in `{col}`",
                    detail="Values like 'N/A', 'null', '-', or 'unknown' disguise missing data as real strings.",
                    fix_hint="Run `datadoctor fix` to convert sentinel placeholders into true empty nulls.",
                    count=sentinel,
                    percent=round(sentinel / n_rows * 100.0, 2),
                )
            )

        if whitespace_hits > 0:
            penalties["consistency"] += min(7.0, 1.8 + whitespace_hits / n_rows * 12.0)
            issues.append(
                Issue(
                    code="DD-WHITESPACE",
                    severity="LOW",
                    category="consistency",
                    column=col,
                    title=f"{whitespace_hits} value(s) with leading/trailing whitespace in `{col}`",
                    detail="Hidden spaces break SQL JOINs, GROUP BY counts, and category matching.",
                    fix_hint=f"Trim spaces with `datadoctor fix` or `df['{col}'].str.strip()`.",
                    count=whitespace_hits,
                    percent=round(whitespace_hits / n_rows * 100.0, 2),
                )
            )

        if case_variants:
            penalties["consistency"] += min(9.0, 3.0 + len(case_variants) * 1.5)
            preview = ", ".join(f"({' / '.join(g)})" for g in case_variants[:3])
            issues.append(
                Issue(
                    code="DD-CASE-DRIFT",
                    severity="MEDIUM",
                    category="consistency",
                    column=col,
                    title=f"Inconsistent casing in `{col}`: {preview}",
                    detail="Mixed casing splits identical categories into separate groups in dashboards & models.",
                    fix_hint=f"Normalize `{col}` casing via `datadoctor fix`.",
                    count=len(case_variants),
                )
            )

        if mixed_dict:
            bad_types = {k: v for k, v in mixed_dict.items() if k not in ("integer", "float") or inferred not in ("integer", "float")}
            bad_cnt = sum(bad_types.values())
            if bad_cnt > 0:
                penalties["validity"] += min(14.0, 4.0 + bad_cnt / max(nn, 1) * 20.0)
                issues.append(
                    Issue(
                        code="DD-MIXED-TYPES",
                        severity="HIGH" if bad_cnt >= max(2, int(0.05 * nn)) else "MEDIUM",
                        category="validity",
                        column=col,
                        title=f"Mixed data types in `{col}` (inferred {inferred})",
                        detail=f"Found unexpected value type counts: {mixed_dict}.",
                        fix_hint=f"Coerce or clean non-{inferred} entries in `{col}` before aggregation or training.",
                        count=bad_cnt,
                        percent=round(bad_cnt / max(nn, 1) * 100.0, 2),
                    )
                )

        if outlier_count > 0:
            out_pct = outlier_count / max(nn, 1) * 100.0
            penalties["validity"] += min(10.0, 2.0 + out_pct * 0.8)
            issues.append(
                Issue(
                    code="DD-OUTLIERS",
                    severity="HIGH" if out_pct >= 8 else "MEDIUM",
                    category="validity",
                    column=col,
                    title=f"{outlier_count} statistical outlier(s) in `{col}` ({out_pct:.1f}%)",
                    detail=f"Flagged by both Tukey IQR (1.5×) and robust MAD z-score (>3.5). Range: [{num_stats['min']}, {num_stats['max']}] (median {num_stats['median']})."
                    if num_stats
                    else "",
                    fix_hint=f"Inspect extreme rows in `{col}` for entry errors before computing means.",
                    count=outlier_count,
                    percent=round(out_pct, 2),
                )
            )

        if nn >= 5 and unique_count == 1:
            penalties["validity"] += 5.0
            issues.append(
                Issue(
                    code="DD-CONSTANT-COL",
                    severity="LOW",
                    category="validity",
                    column=col,
                    title=f"Constant column `{col}` (zero variance)",
                    detail=f"Every non-null row contains the exact same value `{non_null_vals[0][:32]}`.",
                    fix_hint=f"Drop `{col}` from modeling features (adds zero predictive signal).",
                    count=nn,
                )
            )

        # Duplicate ID check on likely identifier columns
        if re.search(r"(?i)(^id$|_id$|^uuid$|^key$)", col) and nn > 0 and unique_count < nn:
            dup_ids = nn - unique_count
            penalties["uniqueness"] += min(15.0, 5.0 + dup_ids / nn * 20.0)
            issues.append(
                Issue(
                    code="DD-DUP-ID",
                    severity="HIGH",
                    category="uniqueness",
                    column=col,
                    title=f"{dup_ids} duplicate identifier(s) in `{col}`",
                    detail="Primary-key-like column contains repeated values, risking double-counted joins.",
                    fix_hint=f"Deduplicate or verify grain of `{col}`.",
                    count=dup_ids,
                    percent=round(dup_ids / nn * 100.0, 2),
                )
            )

        if pii_counts:
            top_pii = ", ".join(f"{k} ({v})" for k, v in pii_counts.most_common())
            has_critical_pii = any(k in pii_counts for k in ("ssn", "credit_card"))
            penalties["privacy_ml"] += 22.0 if has_critical_pii else 10.0
            issues.append(
                Issue(
                    code="DD-PII-DETECTED",
                    severity="CRITICAL" if has_critical_pii else "HIGH",
                    category="privacy_ml",
                    column=col,
                    title=f"Potential PII detected in `{col}`: {top_pii}",
                    detail="Sharing raw emails, phones, SSNs, IPs, or card numbers risks privacy and compliance breaches.",
                    fix_hint=f"Hash, mask, or drop `{col}` before publishing datasets or sending to external APIs.",
                    count=sum(pii_counts.values()),
                )
            )

        profiles.append(
            ColumnProfile(
                name=col,
                inferred_type=inferred,
                non_null_count=nn,
                missing_count=missing,
                missing_percent=round(miss_pct, 2),
                sentinel_null_count=sentinel,
                unique_count=unique_count,
                unique_percent=round(unique_pct, 2),
                sample_values=list(counts.keys())[:4],
                numeric_stats=num_stats,
                top_values=counts.most_common(5),
                histogram=histogram,
                outlier_count=outlier_count,
                whitespace_count=whitespace_hits,
                case_variants=case_variants,
                pii_hits=dict(pii_counts),
                mixed_types=mixed_dict,
            )
        )

    # 3. Duplicate-row penalty
    if dup_rows > 0:
        penalties["uniqueness"] += min(28.0, 5.0 + dup_pct * 1.4)

    # 4. Pairwise correlation, multicollinearity & ML target leakage check
    # Exclude identifier columns from collinearity noise.
    _id_re = re.compile(r"(?i)(^id$|_id$|^uuid$|^key$)")
    correlations: list[dict[str, Any]] = []
    num_cols = [c for c in numeric_vectors if not _id_re.search(c) or c == target]
    for i in range(len(num_cols)):
        for j in range(i + 1, len(num_cols)):
            c1, c2 = num_cols[i], num_cols[j]
            pairs = [
                (a, b)
                for a, b in zip(numeric_vectors[c1], numeric_vectors[c2])
                if a is not None and b is not None
            ]
            if len(pairs) < 6:
                continue
            r = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
            if r is None:
                continue
            abs_r = abs(r)
            is_target_pair = target is not None and target in (c1, c2)
            if is_target_pair or abs_r >= 0.70:
                correlations.append({"col_a": c1, "col_b": c2, "r": round(r, 4), "abs_r": round(abs_r, 4), "target_pair": is_target_pair})

            if is_target_pair and abs_r >= 0.90:
                feature_col = c2 if c1 == target else c1
                penalties["privacy_ml"] += 20.0
                issues.append(
                    Issue(
                        code="DD-TARGET-LEAKAGE",
                        severity="CRITICAL",
                        category="privacy_ml",
                        column=feature_col,
                        title=f"Possible target leakage: `{feature_col}` vs `{target}` (r = {r:.3f})",
                        detail="Near-perfect correlation with the target often signals post-outcome data leaking into features, inflating CV scores falsely.",
                        fix_hint=f"Verify whether `{feature_col}` is known at prediction time; drop if derived from `{target}`.",
                        percent=round(abs_r * 100.0, 1),
                    )
                )
            elif not is_target_pair and abs_r >= 0.96:
                penalties["validity"] += 4.0
                issues.append(
                    Issue(
                        code="DD-COLLINEAR",
                        severity="LOW",
                        category="validity",
                        column=c1,
                        title=f"Highly collinear pair: `{c1}` & `{c2}` (r = {r:.3f})",
                        detail="Near-duplicate numeric features add redundancy and destabilize linear/logistic model coefficients.",
                        fix_hint=f"Consider dropping either `{c1}` or `{c2}` before linear modeling.",
                        percent=round(abs_r * 100.0, 1),
                    )
                )

    correlations.sort(key=lambda x: -x["abs_r"])

    # Sort issues by severity then count
    issues.sort(key=lambda i: (-_SEV_RANK[i.severity], -i.count, i.column or ""))

    category_scores = {
        "completeness": round(max(0.0, 100.0 - penalties["completeness"]), 1),
        "validity": round(max(0.0, 100.0 - penalties["validity"]), 1),
        "uniqueness": round(max(0.0, 100.0 - penalties["uniqueness"]), 1),
        "consistency": round(max(0.0, 100.0 - penalties["consistency"]), 1),
        "privacy_ml": round(max(0.0, 100.0 - penalties["privacy_ml"]), 1),
    }

    base_score = (
        0.22 * category_scores["completeness"]
        + 0.23 * category_scores["validity"]
        + 0.20 * category_scores["uniqueness"]
        + 0.17 * category_scores["consistency"]
        + 0.18 * category_scores["privacy_ml"]
    )
    # Apply explicit critical/high defect deductions so severe risks never mask as a "B".
    crit_cnt = sum(1 for i in issues if i.severity == "CRITICAL")
    high_cnt = sum(1 for i in issues if i.severity == "HIGH")
    sev_deduction = crit_cnt * 12.0 + high_cnt * 4.5
    health_score = round(max(0.0, base_score - sev_deduction), 1)
    grade = _grade_for(health_score)

    if not issues:
        summary = f"Healthy dataset ({health_score}/100, Grade {grade}) — zero data-quality, PII, or leakage issues found."
    else:
        summary = (
            f"Health {health_score}/100 (Grade {grade}) across {n_rows:,} rows × {n_cols} cols — "
            f"{len(issues)} issue(s) found ({crit_cnt} critical, {high_cnt} high)."
        )

    elapsed = (time.perf_counter() - t0) * 1000.0
    return AuditReport(
        source=source,
        row_count=n_rows,
        column_count=n_cols,
        duplicate_rows=dup_rows,
        duplicate_percent=round(dup_pct, 2),
        health_score=health_score,
        grade=grade,
        summary=summary,
        target_column=target,
        category_scores=category_scores,
        issues=issues,
        columns=profiles,
        correlations=correlations[:10],
        duration_ms=round(elapsed, 2),
    )


def audit_file(path: str | Path, *, target: str | None = None) -> AuditReport:
    """Load a dataset file and return its full AuditReport."""
    p = Path(path)
    headers, rows = read_dataset(p)
    return audit_rows(headers, rows, source=str(p), target=target)
