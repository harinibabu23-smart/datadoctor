"""Typed data structures for DataDoctor audit reports and fix logs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Severity = Literal["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]
ColumnType = Literal["integer", "float", "boolean", "date", "categorical", "text", "empty"]


@dataclass
class Issue:
    code: str
    severity: Severity
    category: str
    column: str | None
    title: str
    detail: str
    fix_hint: str = ""
    count: int = 0
    percent: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ColumnProfile:
    name: str
    inferred_type: ColumnType
    non_null_count: int
    missing_count: int
    missing_percent: float
    sentinel_null_count: int
    unique_count: int
    unique_percent: float
    sample_values: list[str] = field(default_factory=list)
    numeric_stats: dict[str, float] | None = None
    top_values: list[tuple[str, int]] = field(default_factory=list)
    histogram: list[int] = field(default_factory=list)
    outlier_count: int = 0
    whitespace_count: int = 0
    case_variants: list[list[str]] = field(default_factory=list)
    pii_hits: dict[str, int] = field(default_factory=dict)
    mixed_types: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AuditReport:
    source: str
    row_count: int
    column_count: int
    duplicate_rows: int
    duplicate_percent: float
    health_score: float
    grade: str
    summary: str
    target_column: str | None
    category_scores: dict[str, float]
    issues: list[Issue]
    columns: list[ColumnProfile]
    correlations: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "duplicate_rows": self.duplicate_rows,
            "duplicate_percent": self.duplicate_percent,
            "health_score": self.health_score,
            "grade": self.grade,
            "summary": self.summary,
            "target_column": self.target_column,
            "category_scores": self.category_scores,
            "issues": [i.to_dict() for i in self.issues],
            "columns": [c.to_dict() for c in self.columns],
            "correlations": self.correlations,
            "duration_ms": self.duration_ms,
        }


@dataclass
class FixAction:
    action: str
    column: str | None
    rows_affected: int
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
