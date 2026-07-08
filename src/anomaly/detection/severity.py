"""Score → severity mapping. Shared and DB-agnostic.

The per-DB connector owns *measuring* (produces a normalized score in a
``DetectionSignal``); this module owns *classifying* that score into a severity
using config-driven bands, so behavior is consistent across databases and the
"config declares which severities alert" rule has one home.

Band shape (ordered most-severe first; first match wins; below all → normal):

    [
      {"level": "fatal",   "min_score": 8.0, "or_abs": {"metric": "staleness_hours", "gte": 72}},
      {"level": "error",   "min_score": 5.0},
      {"level": "warning", "min_score": 3.5}
    ]

A band matches when the score clears ``min_score`` OR an optional absolute
guard (``or_abs``) on a named metric is satisfied — guards make results
interpretable ("72h stale" regardless of the statistical score).
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from anomaly.core.types import Severity


def _abs_guard_met(guard: Mapping[str, Any], metrics: Mapping[str, float]) -> bool:
    metric = guard.get("metric")
    if metric is None or metric not in metrics:
        return False
    value = metrics[metric]
    if value is None:
        return False
    if "gte" in guard and value >= guard["gte"]:
        return True
    if "lte" in guard and value <= guard["lte"]:
        return True
    if "gt" in guard and value > guard["gt"]:
        return True
    if "lt" in guard and value < guard["lt"]:
        return True
    return False


def map_severity(
    score: float | None,
    bands: Sequence[Mapping[str, Any]] | None,
    metrics: Mapping[str, float] | None = None,
) -> Severity:
    """Classify ``score`` (+ optional absolute guards) into a Severity.

    ``bands`` must be ordered most-severe first (as stored). Returns
    ``Severity.NORMAL`` when no band matches or there is nothing to classify.
    """
    if not bands:
        return Severity.NORMAL
    metrics = metrics or {}
    s = score if score is not None else float("-inf")

    for band in bands:
        min_score = band.get("min_score")
        score_hit = min_score is not None and s >= min_score
        guard_hit = "or_abs" in band and _abs_guard_met(band["or_abs"], metrics)
        if score_hit or guard_hit:
            try:
                return Severity(band["level"])
            except ValueError:
                # Unknown level in config — treat as normal rather than crash.
                return Severity.NORMAL
    return Severity.NORMAL


def is_alertable(severity: Severity, alert_severities: Sequence[str] | None) -> bool:
    """Whether a result at ``severity`` should be pushed to the alert topic."""
    if not alert_severities:
        return False
    return severity.value in set(alert_severities)
