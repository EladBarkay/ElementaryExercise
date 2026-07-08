"""Unit tests for the shared severity mapping."""
from __future__ import annotations

from anomaly.core.types import Severity
from anomaly.detection.severity import is_alertable, map_severity

BANDS = [
    {"level": "fatal", "min_score": 8.0, "or_abs": {"metric": "staleness_hours", "gte": 72}},
    {"level": "error", "min_score": 5.0},
    {"level": "warning", "min_score": 3.5},
]


def test_below_all_bands_is_normal():
    assert map_severity(1.0, BANDS) == Severity.NORMAL


def test_warning_band():
    assert map_severity(4.0, BANDS) == Severity.WARNING


def test_error_band():
    assert map_severity(6.0, BANDS) == Severity.ERROR


def test_fatal_by_score():
    assert map_severity(9.0, BANDS) == Severity.FATAL


def test_most_severe_first_match_wins():
    # score 9 clears every band; ordering must yield fatal, not warning
    assert map_severity(9.0, BANDS) == Severity.FATAL


def test_absolute_guard_escalates_low_score():
    # low statistical score, but 100h stale → fatal via or_abs guard
    assert map_severity(1.0, BANDS, {"staleness_hours": 100}) == Severity.FATAL


def test_absolute_guard_not_triggered_below_threshold():
    assert map_severity(1.0, BANDS, {"staleness_hours": 10}) == Severity.NORMAL


def test_none_score_no_guard_is_normal():
    assert map_severity(None, BANDS) == Severity.NORMAL


def test_empty_bands_is_normal():
    assert map_severity(10.0, None) == Severity.NORMAL


def test_unknown_level_is_normal_not_crash():
    assert map_severity(10.0, [{"level": "catastrophic", "min_score": 1.0}]) == Severity.NORMAL


def test_is_alertable():
    assert is_alertable(Severity.ERROR, ["error", "fatal"]) is True
    assert is_alertable(Severity.WARNING, ["error", "fatal"]) is False
    assert is_alertable(Severity.FATAL, None) is False


# schema_drift severity is categorical: a weighted change score plus a
# breaking_changes absolute guard (added=1, removed/type-changed=4 each).
SCHEMA_BANDS = [
    {"level": "fatal", "min_score": 8.0, "or_abs": {"metric": "breaking_changes", "gte": 2}},
    {"level": "error", "min_score": 4.0, "or_abs": {"metric": "breaking_changes", "gte": 1}},
    {"level": "warning", "min_score": 1.0},
]


def test_schema_drift_added_column_is_warning():
    # one added column: score 1.0, no breaking change
    assert map_severity(1.0, SCHEMA_BANDS, {"breaking_changes": 0}) == Severity.WARNING


def test_schema_drift_single_breaking_change_is_error():
    # one removed column: score 4.0 and breaking_changes 1 → error
    assert map_severity(4.0, SCHEMA_BANDS, {"breaking_changes": 1}) == Severity.ERROR


def test_schema_drift_two_breaking_changes_escalate_to_fatal():
    # score 8.0 clears fatal; the guard would also escalate on its own
    assert map_severity(8.0, SCHEMA_BANDS, {"breaking_changes": 2}) == Severity.FATAL
    assert map_severity(4.0, SCHEMA_BANDS, {"breaking_changes": 2}) == Severity.FATAL
