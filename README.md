<div align="center">

# DataDoctor

**One command to audit ANY CSV, TSV, JSON, NDJSON, or Excel dataset before you trust it.**

Zero required dependencies · Runs in milliseconds · Self-contained interactive HTML report · CI-ready

<p>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/dependencies-0%20required-10b981?style=flat-square" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/license-MIT-0ea5e9?style=flat-square" alt="MIT License" />
  <img src="https://img.shields.io/badge/tests-passing-10b981?style=flat-square" alt="Tests" />
</p>

</div>

---

Every data analyst, ML engineer, student, and startup has been burned by the same silent bugs: hidden `"N/A"` strings disguised as text, duplicate IDs inflating revenue, `"India"` vs `"india "` splitting charts, PII accidentally leaked in a CSV, or a sneaky post-outcome column giving a fake `99%` CV score.

**DataDoctor** catches all of them in **one command**, scores your dataset **0–100 (Grade A–F)**, exports a gorgeous **zero-CDN interactive HTML report**, and safely **auto-cleans** reversible defects with `--fix`.

```mermaid
flowchart LR
    A["CSV / TSV / JSON<br/>NDJSON / XLSX"] --> B["DataDoctor Auditor<br/>(zero dependencies)"]
    B --> C["Health Score 0–100<br/>5 Quality Pillars"]
    B --> D["PII & ML Leakage<br/>Alerts"]
    B --> E["Interactive HTML<br/>& CI JSON Report"]
    B --> F["Safe --fix Cleaner<br/>(Before → After Diff)"]
```

---

## Report Preview

![DataDoctor Interactive HTML Report](docs/report_preview.png)

---

## What It Catches

| Pillar | Automated Checks |
|---|---|
| **Completeness** | Empty columns, missing-value percentages, hidden sentinel nulls (`N/A`, `null`, `none`, `-`, `?`, `unknown`, `TBD`) |
| **Validity** | Mixed data types (strings inside numeric columns), robust outliers (Tukey IQR `1.5×` **+** MAD modified z-score `> 3.5`), constant zero-variance columns, collinear numeric pairs (`|r| >= 0.96`) |
| **Uniqueness** | Exact duplicate rows and duplicate identifier values (`*_id`, `uuid`, `key`) |
| **Consistency** | Leading/trailing whitespace breaking SQL `JOIN`s & `GROUP BY`, inconsistent casing (`INDIA` / `India` / `india`), disguised nulls |
| **Privacy & ML Safety** | **PII leaks** (email, phone, SSN, IPv4, Luhn-validated credit cards) & **ML target leakage** (`|r| >= 0.90` against `--target`) |

---

## Quickstart

Zero required packages — installs in under a second on Python 3.11+:

```bash
git clone https://github.com/harinibabu23-smart/datadoctor.git
cd datadoctor
pip install -e .
```

*(Add Excel `.xlsx` support anytime with `pip install -e ".[excel]"`.)*

### 1. Audit any dataset (terminal + interactive HTML report)

```bash
datadoctor audit examples/dirty_sales.csv --target churn --html report.html
```

Actual output (`2.25 ms` runtime):

```text
====================================================================
  DataDoctor — Universal Dataset Health Report
====================================================================
  Source:      examples/dirty_sales.csv
  Shape:       24 rows × 8 cols  (dups: 2)
  Health:      55.1/100  (Grade D)
  Time:        2.25 ms
--------------------------------------------------------------------
  completeness   ███████████████████░   95.6
  validity       ██████████████░░░░░░   74.8
  uniqueness     ███████████████░░░░░   76.7
  consistency    █████████████████░░░   85.0
  privacy_ml     ██████████████░░░░░░   70.0
--------------------------------------------------------------------
  [CRITICAL] Possible target leakage: `churn_score_leak` vs `churn` (r = 0.998)
  [HIGH    ] Potential PII detected in `customer_email`: email (24)
  [HIGH    ] 5 statistical outlier(s) in `churn_score_leak` (20.8%)
  [HIGH    ] 2 duplicate identifier(s) in `order_id`
  [MEDIUM  ] Inconsistent casing in `country`: (INDIA / India / india), (USA / usa), (UK / uk)
  [MEDIUM  ] 12.5% missing values in `status`
  [MEDIUM  ] 3 hidden placeholder null(s) in `status`
  [MEDIUM  ] 2 exact duplicate row(s) (8.3%)
  [MEDIUM  ] Mixed data types in `amount` (inferred float)
  [MEDIUM  ] 1 statistical outlier(s) in `amount` (4.2%)
  [LOW     ] Constant column `constant_flag` (zero variance)
  [LOW     ] 2 value(s) with leading/trailing whitespace in `country`
====================================================================
```

### 2. Safely auto-clean reversible defects (`--fix`)

`fix` repairs whitespace, sentinel nulls, casing drift, duplicate rows, and optional constant columns — while **never silently deleting** ambiguous rows like PII, outliers, or leakage that need human review:

```bash
datadoctor fix examples/dirty_sales.csv -o clean_sales.csv --target churn --drop-constant
```

```text
  Health:  55.1 (Grade D) → 67.8 (Grade D)
  • trim_whitespace: Trimmed spaces in 2 cell(s).
  • normalize_nulls: Converted 3 sentinel null(s) to empty.
  • normalize_casing: Standardized casing for 4 cell(s).
  • drop_duplicates: Removed 2 exact duplicate row(s).
  • drop_constant_column: Dropped constant/empty column `constant_flag`.
```

### 3. CI / GitHub Actions Gate

Fail any pull request or pipeline when dataset health drops below your threshold:

```bash
datadoctor audit data/training.csv --target label --json report.json --fail-below 80
```

### 4. Python API

```python
from datadoctor import audit_file, fix_file, render_html_report

report = audit_file("examples/dirty_sales.csv", target="churn")
print(report.health_score, report.grade)
render_html_report(report, "report.html")

summary = fix_file("examples/dirty_sales.csv", "clean.csv", target="churn", drop_constant=True)
print(summary["score_before"], "->", summary["score_after"])
```

---

## Development & Tests

```bash
pip install -e ".[dev]"
ruff check .
pytest -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) if you want to add Parquet support, new PII detectors, or more auto-fix rules.

## License

MIT — see [LICENSE](LICENSE).
