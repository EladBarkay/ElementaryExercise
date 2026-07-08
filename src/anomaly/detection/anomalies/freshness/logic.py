"""Pure cadence-MAD freshness scoring — shared across connectors.

Freshness detection is identical in spirit for every source: the connector
turns metadata (``LAST_ALTERED`` on Snowflake, ``ALL_TAB_MODIFICATIONS`` on
Oracle, ...) into a series of change timestamps during metadata polling, and
the scanner accumulates them into ``history.change_timestamps``. Only the
*acquisition* of those timestamps is DB-specific; the scoring is not.

This function is that DB-agnostic scoring step, factored out so each
connector's ``collect_freshness`` is a one-liner and the ~70 lines of stats
logic live in exactly one place. It reads nothing but the ``HistoryView`` and
so is fully unit-testable without any connection.
"""
from __future__ import annotations

from datetime import datetime, timezone

import isodate

from anomaly.core.types import (
    DetectionSignal,
    Direction,
    HistoryView,
    ResultStatus,
    TableRef,
)
from anomaly.detection import stats
from anomaly.detection.anomalies.freshness.interface import FreshnessParams


def _lookback_cutoff(now: datetime, iso_duration: str) -> datetime:
    return now - isodate.parse_duration(iso_duration)


def freshness_signal_from_changes(
    table: TableRef, params: FreshnessParams, history: HistoryView, *, approach: str
) -> DetectionSignal:
    """Score freshness from accumulated change timestamps (cadence-MAD).

    ``approach`` is a short label naming the connector's metadata source, stored
    in ``details`` for reproducibility (e.g. Snowflake's LAST_ALTERED vs Oracle's
    ALL_TAB_MODIFICATIONS). The scoring itself is source-independent.
    """
    now = history.now or datetime.now(timezone.utc)
    cutoff = _lookback_cutoff(now, params.lookback)
    changes = sorted(t for t in history.change_timestamps if t >= cutoff)

    declared = params.expected_cadence_seconds
    # With a declared cadence (an SLA) we only need the last change time; we
    # do not have to infer the cadence from a history of changes.
    min_changes = 1 if declared is not None else params.min_events
    if len(changes) < min_changes:
        need = "1 change (declared cadence)" if declared is not None \
            else f"{params.min_events} changes"
        return DetectionSignal(
            status=ResultStatus.INSUFFICIENT_DATA,
            metric="staleness_seconds",
            message=(f"{table.table_name}: only {len(changes)} change(s) in lookback "
                     f"(need {need})"),
            window_start=cutoff, window_end=now,
            baseline={"method": "cadence_mad", "n_changes": len(changes)},
        )

    gaps = stats.inter_event_gaps(changes)
    cadence = declared if declared is not None else stats.median_or_none(gaps)
    last_change = changes[-1]
    staleness = (now - last_change).total_seconds()

    # Significance: robust z-score of staleness against the observed gap
    # distribution when we have one; otherwise the overdue ratio against the
    # declared cadence (how many cadences overdue).
    if len(gaps) >= 2:
        score = abs(stats.modified_z_score(staleness, gaps))
        rng = stats.expected_range(gaps, params.z_threshold)
    elif cadence:
        score = staleness / cadence
        rng = (0.0, cadence)
    else:
        score = 0.0
        rng = None
    staleness_hours = staleness / 3600.0

    grace = params.grace_period_seconds or 0.0
    is_stale = (cadence is not None and staleness > cadence + grace
                and score >= params.z_threshold)
    # a table that is late but within the grace window is not flagged
    grace_applied = cadence is not None and cadence < staleness <= cadence + grace
    status = ResultStatus.ANOMALY if is_stale else ResultStatus.OK
    direction = Direction.STALE if is_stale else Direction.NONE

    message = (
        f"{table.table_name} last changed {staleness/3600:.1f}h ago "
        f"(typical cadence ~{(cadence or 0)/3600:.1f}h; {score:.1f}σ)"
    )
    return DetectionSignal(
        status=status,
        metric="staleness_seconds",
        score=score,
        observed_value=staleness,
        expected_value=cadence,
        expected_low=rng[0] if rng else None,
        expected_high=rng[1] if rng else None,
        deviation=(staleness - cadence) if cadence is not None else None,
        deviation_pct=((staleness - cadence) / cadence * 100.0)
        if cadence else None,
        direction=direction,
        window_start=cutoff,
        window_end=now,
        baseline={"method": "cadence_mad", "n_changes": len(changes),
                  "median_gap_seconds": cadence, "mad": stats.mad(gaps)},
        message=message,
        details={"approach": approach,
                 "staleness_hours": staleness_hours,
                 "grace_period_applied": grace_applied},
    )
