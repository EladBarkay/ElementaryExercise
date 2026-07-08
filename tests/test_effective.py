"""Effective-config resolution (defaults ← row overrides)."""
from __future__ import annotations

from anomaly.detection.effective import resolve_effective

DEFAULTS = {
    "enabled": True,
    "schedule": {"kind": "interval", "interval_seconds": 3600},
    "params": {"method": "median_mad", "baseline": {"window": "P30D", "min_samples": 7},
               "direction": "both"},
    "severity_bands": [{"level": "error", "min_score": 5.0}],
    "alert_severities": ["error", "fatal"],
    "retention_days": 30,
}


def test_no_overrides_returns_defaults():
    eff = resolve_effective(DEFAULTS, {})
    assert eff["params"]["baseline"]["min_samples"] == 7
    assert eff["alert_severities"] == ["error", "fatal"]


def test_scalar_override_wins():
    eff = resolve_effective(DEFAULTS, {"retention_days": 7, "alert_severities": ["fatal"]})
    assert eff["retention_days"] == 7
    assert eff["alert_severities"] == ["fatal"]


def test_params_deep_merge_per_key():
    eff = resolve_effective(DEFAULTS, {"params": {"baseline": {"min_samples": 4}}})
    # overridden key changes...
    assert eff["params"]["baseline"]["min_samples"] == 4
    # ...siblings preserved from defaults
    assert eff["params"]["baseline"]["window"] == "P30D"
    assert eff["params"]["direction"] == "both"


def test_none_values_do_not_clobber_defaults():
    eff = resolve_effective(DEFAULTS, {"retention_days": None, "params": None})
    assert eff["retention_days"] == 30
    assert eff["params"]["method"] == "median_mad"
