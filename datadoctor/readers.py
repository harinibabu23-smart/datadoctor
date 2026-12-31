"""Universal zero-dependency readers for CSV, TSV, JSON, NDJSON, and optional Excel."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def _read_text_with_fallback(path: Path) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _normalize_rows(raw_rows: list[dict[str, Any]]) -> tuple[list[str], list[dict[str, str]]]:
    if not raw_rows:
        return [], []
    headers: list[str] = []
    seen: set[str] = set()
    for row in raw_rows:
        for k in row:
            ks = str(k)
            if ks not in seen:
                headers.append(ks)
                seen.add(ks)
    rows: list[dict[str, str]] = []
    for row in raw_rows:
        normalized: dict[str, str] = {}
        for h in headers:
            v = row.get(h)
            if v is None:
                normalized[h] = ""
            else:
                normalized[h] = str(v)
        rows.append(normalized)
    return headers, rows


def read_dataset(path: str | Path) -> tuple[list[str], list[dict[str, str]]]:
    """Load any CSV, TSV, JSON, NDJSON, or Excel (.xlsx) file into string rows."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Dataset not found: {p}")

    suffix = p.suffix.lower()
    if suffix in (".csv", ".tsv", ".txt"):
        text = _read_text_with_fallback(p)
        delimiter = "\t" if suffix == ".tsv" else None
        if delimiter is None:
            sample = text[:4096]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                delimiter = dialect.delimiter
            except csv.Error:
                delimiter = ","
        reader = csv.DictReader(text.splitlines(), delimiter=delimiter)
        if not reader.fieldnames:
            return [], []
        headers = [h if h is not None else f"col_{i}" for i, h in enumerate(reader.fieldnames)]
        rows: list[dict[str, str]] = []
        for raw in reader:
            row = {h: ("" if raw.get(h) is None else str(raw.get(h))) for h in headers}
            rows.append(row)
        return headers, rows

    if suffix == ".json":
        text = _read_text_with_fallback(p)
        data = json.loads(text)
        if isinstance(data, dict):
            # Support common API envelopes like {"data": [...]} or {"records": [...]}.
            for key in ("data", "records", "rows", "items"):
                if isinstance(data.get(key), list):
                    data = data[key]
                    break
            else:
                data = [data]
        if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
            raise ValueError("JSON dataset must be an array of objects.")
        return _normalize_rows(data)

    if suffix in (".ndjson", ".jsonl"):
        text = _read_text_with_fallback(p)
        objs = [json.loads(line) for line in text.splitlines() if line.strip()]
        if not all(isinstance(x, dict) for x in objs):
            raise ValueError("Each NDJSON line must be a JSON object.")
        return _normalize_rows(objs)

    if suffix in (".xlsx", ".xlsm"):
        try:
            import openpyxl  # type: ignore[import-untyped]
        except ImportError as exc:
            raise ImportError(
                "Excel support requires openpyxl. Install with: pip install 'datadoctor-cli[excel]'"
            ) from exc
        wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
        ws = wb.active
        data_iter = ws.iter_rows(values_only=True)
        header_row = next(data_iter, None)
        if not header_row:
            return [], []
        headers = [f"col_{i}" if h is None else str(h) for i, h in enumerate(header_row)]
        rows = []
        for vals in data_iter:
            rows.append({headers[i]: ("" if i >= len(vals) or vals[i] is None else str(vals[i])) for i in range(len(headers))})
        wb.close()
        return headers, rows

    raise ValueError(f"Unsupported format '{suffix}'. Use CSV, TSV, JSON, NDJSON, or XLSX.")


def write_csv(path: str | Path, headers: list[str], rows: list[dict[str, str]]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
