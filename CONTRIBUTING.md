# Contributing to DataDoctor

Thanks for considering a contribution! DataDoctor is designed to stay **fast, lightweight, and dependency-free** at its core.

## Local Setup

```bash
git clone https://github.com/harinibabu23-smart/datadoctor.git
cd datadoctor
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -v
ruff check .
```

## Good First Issues
- Additional PII detectors (IBAN, Aadhaar/PAN, passport formats)
- Parquet / DuckDB optional reader plugin
- Additional auto-fix strategies with safe dry-run previews
- Dark/light theme toggle in the HTML report

Please include tests for any new detector or fix rule and keep the core module zero-dependency.
