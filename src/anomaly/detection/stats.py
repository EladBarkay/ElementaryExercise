"""Pure statistical helpers — no DB, no I/O, fully unit-testable.

Robust statistics (median / MAD / modified z-score) are used throughout
detection because table metrics are spiky and often have small samples;
mean/stddev would be dominated by the very outliers we want to flag.
"""
from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Sequence

# 0.6745 = 75th percentile of the standard normal; scales MAD to be a
# consistent estimator of the standard deviation for normal data.
_MAD_SCALE = 0.6745


def median_or_none(values: Sequence[float]) -> float | None:
    return median(values) if values else None


def mad(values: Sequence[float], center: float | None = None) -> float:
    """Median Absolute Deviation. Returns 0.0 for empty/constant input."""
    if not values:
        return 0.0
    c = center if center is not None else median(values)
    return median([abs(v - c) for v in values])


def modified_z_score(value: float, values: Sequence[float]) -> float:
    """Robust z-score of ``value`` against the distribution ``values``.

    Uses MAD. When MAD is 0 (constant baseline) we fall back to a mean-absolute
    deviation so an identical-history table can still flag a real departure,
    and return 0.0 only when the value equals the baseline center.
    """
    if not values:
        return 0.0
    center = median(values)
    spread = mad(values, center)
    if spread == 0:
        mean_abs_dev = sum(abs(v - center) for v in values) / len(values)
        if mean_abs_dev == 0:
            return 0.0 if value == center else float("inf")
        return abs(value - center) / (mean_abs_dev * 1.2533)  # E|X-med| scale
    return _MAD_SCALE * (value - center) / spread


def robust_baseline(values: Sequence[float]) -> dict:
    """Summary used both to score and to persist for reproducibility."""
    if not values:
        return {"n_samples": 0, "median": None, "mad": None}
    center = median(values)
    return {
        "n_samples": len(values),
        "median": center,
        "mad": mad(values, center),
        "min": min(values),
        "max": max(values),
    }


def expected_range(values: Sequence[float], k: float = 3.5) -> tuple[float, float] | None:
    """Robust ``k``-modified-z interval around the median: the band a value must
    leave to be considered anomalous. ``None`` if no data."""
    if not values:
        return None
    center = median(values)
    spread = mad(values, center)
    if spread == 0:
        return (center, center)
    half = k * spread / _MAD_SCALE
    return (center - half, center + half)


def inter_event_gaps(timestamps: Sequence[datetime]) -> list[float]:
    """Seconds between consecutive (sorted) change timestamps."""
    ts = sorted(timestamps)
    return [(ts[i] - ts[i - 1]).total_seconds() for i in range(1, len(ts))]
