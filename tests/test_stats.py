"""Unit tests for pure detection stats."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from anomaly.detection import stats


def test_mad_constant_is_zero():
    assert stats.mad([5, 5, 5, 5]) == 0.0


def test_mad_basic():
    # deviations from median(1,2,3,4,5)=3 → [2,1,0,1,2]; median = 1
    assert stats.mad([1, 2, 3, 4, 5]) == 1.0


def test_modified_z_score_flags_outlier():
    baseline = [100, 102, 98, 101, 99, 100]
    # a value far from the tight cluster should score high
    assert stats.modified_z_score(240, baseline) > 5
    # a value inside the cluster scores low
    assert abs(stats.modified_z_score(100, baseline)) < 1


def test_modified_z_score_empty():
    assert stats.modified_z_score(10, []) == 0.0


def test_modified_z_score_constant_baseline_flags_departure():
    # MAD is 0 for a constant baseline; a departure must still be flagged.
    assert stats.modified_z_score(500, [100, 100, 100, 100]) == float("inf")
    assert stats.modified_z_score(100, [100, 100, 100, 100]) == 0.0


def test_expected_range_contains_baseline():
    values = [100, 102, 98, 101, 99, 100]
    low, high = stats.expected_range(values, k=3.5)
    assert low < 100 < high
    # a clear drop lies outside the band
    assert not (low <= 40 <= high)


def test_expected_range_empty_is_none():
    assert stats.expected_range([]) is None


def test_robust_baseline_shape():
    b = stats.robust_baseline([1, 2, 3, 4, 5])
    assert b["n_samples"] == 5
    assert b["median"] == 3
    assert b["min"] == 1 and b["max"] == 5


def test_inter_event_gaps():
    base = datetime(2026, 7, 8, 12, 0, 0)
    ts = [base, base + timedelta(seconds=300), base + timedelta(seconds=660)]
    assert stats.inter_event_gaps(ts) == [300.0, 360.0]


def test_inter_event_gaps_unsorted_input():
    base = datetime(2026, 7, 8, 12, 0, 0)
    ts = [base + timedelta(seconds=600), base, base + timedelta(seconds=300)]
    assert stats.inter_event_gaps(ts) == [300.0, 300.0]
