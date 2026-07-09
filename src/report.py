"""Render findings: console table + JSON file. Indicative, not just a flag."""
import json
from datetime import datetime

from .config import DetectorParams
from .detectors import Finding, OK, WARN, ERROR

_ORDER = {ERROR: 0, WARN: 1, "INSUFFICIENT_HISTORY": 2, "NOT_APPLICABLE": 3, OK: 4}


def to_console(findings: list[Finding], p: DetectorParams) -> str:
    lines = [
        f"Freshness anomaly report  ({datetime.now().isoformat(timespec='seconds')})",
        f"config: {p.config_id}",
        f"score = % overdue vs learned cadence   |   OK <{p.warn_score:g}  WARN <{p.error_score:g}  ERROR >={p.error_score:g}",
        "-" * 92,
    ]
    for f in sorted(findings, key=lambda f: (_ORDER.get(f.severity, 9), -(f.score or 0))):
        score = "   -  " if f.score is None else f"{f.score:5.1f}"
        lines.append(f"{f.severity:<20} {f.table:<26} score={score}")
        lines.append(f"{'':<20} expected: {f.expected}")
        lines.append(f"{'':<20} actual:   {f.actual}")
    counts = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
    lines.append("-" * 92)
    lines.append("summary: " + "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    return "\n".join(lines)


def to_json_file(findings: list[Finding], path: str) -> None:
    with open(path, "w") as fh:
        json.dump([f.to_dict() for f in findings], fh, indent=2)
