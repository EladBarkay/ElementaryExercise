"""Effective-config resolution: deep-merge anomaly_type_defaults ← anomaly_config.

Only overrides are stored on a config row; the effective config used at scan
time is the per-type default with the row's non-null fields layered on top
(row wins per key). Pure dict logic — no DB — so it is directly unit-testable.
"""
from __future__ import annotations

from typing import Any


def _deep_merge(base: dict[str, Any] | None, over: dict[str, Any] | None) -> dict[str, Any]:
    result: dict[str, Any] = dict(base or {})
    for key, value in (over or {}).items():
        if value is None:
            continue
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


#: fields resolved with whole-value override (row wins if not None)
_SCALAR_FIELDS = ("enabled", "schedule", "severity_bands", "alert_severities", "retention_days")


def resolve_effective(defaults: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    """Merge a per-type defaults dict with a config-row dict.

    ``params`` is deep-merged (per-key); the other fields take the row value
    when present, else the default.
    """
    eff: dict[str, Any] = {}
    for f in _SCALAR_FIELDS:
        row_val = config.get(f)
        eff[f] = row_val if row_val is not None else defaults.get(f)
    eff["params"] = _deep_merge(defaults.get("params"), config.get("params"))
    return eff
