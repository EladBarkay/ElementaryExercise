"""DB-agnostic detection. Operates only on a normalized series — no Snowflake here."""
import statistics
import uuid
from dataclasses import dataclass, asdict
from datetime import datetime

from .config import DetectorParams

# Severity ENUM. OK below warn; ERROR at/above error; WARN between.
# Plus two non-scored states for tables we can't judge yet.
OK, WARN, ERROR = "OK", "WARN", "ERROR"
INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
NOT_APPLICABLE = "NOT_APPLICABLE"  # e.g. a view: no write events at all


@dataclass
class Finding:
    event_id: str        # this specific finding
    config_id: str       # the run configuration that produced it
    run_at: str
    anomaly_type: str
    table: str
    expected: str
    actual: str
    score: float | None
    severity: str

    def to_dict(self):
        return asdict(self)


def _humanize(seconds: float) -> str:
    h = seconds / 3600
    if h < 48:
        return f"{h:.1f}h"
    return f"{h / 24:.1f}d"


def collapse_runs(events: list[datetime], session_gap_seconds: float) -> list[datetime]:
    """Collapse write bursts into logical load runs.

    A daily batch load fires many INSERT/MERGE statements within seconds; those are
    ONE update, not many. Writes separated by less than the session gap belong to the
    same run; we keep each run's first timestamp. This is what turns "median gap =
    0.0h" (raw statements) into the real cadence (~24h).
    """
    if not events:
        return []
    ev = sorted(events)
    runs = [ev[0]]
    for prev, cur in zip(ev, ev[1:]):
        if (cur - prev).total_seconds() > session_gap_seconds:
            runs.append(cur)
    return runs


def _severity(score: float, p: DetectorParams) -> str:
    if score >= p.error_score:
        return ERROR
    if score >= p.warn_score:
        return WARN
    return OK


def detect_freshness(table: str, events: list[datetime], now: datetime,
                     p: DetectorParams) -> Finding:
    """Learn each table's cadence from its own history, flag an overdue OPEN gap.

    score = percent overdue vs the learned (median) gap:
        (elapsed / expected_gap - 1) * 100, floored at 0.
    Fires on the gap that hasn't closed yet (a table that stopped), not only after
    a late update lands.
    """
    def mk(expected, actual, score, severity):
        return Finding(uuid.uuid4().hex[:12], p.config_id, now.isoformat(),
                       "freshness", table, expected, actual, score, severity)

    if len(events) == 0:
        return mk("no write history in lookback", "no updates observed", None, NOT_APPLICABLE)

    runs = collapse_runs(events, p.session_gap_minutes * 60)
    if len(runs) < p.min_events:
        return mk(f"need >= {p.min_events} load runs to learn cadence",
                  f"only {len(runs)} load run(s) observed", None, INSUFFICIENT_HISTORY)

    gaps = [(b - a).total_seconds() for a, b in zip(runs, runs[1:])]
    expected_gap = statistics.median(gaps)
    elapsed = (now - max(events)).total_seconds()

    if expected_gap <= 0:  # degenerate (all events same instant); can't reason
        return mk("cadence indeterminate", f"last update {_humanize(elapsed)} ago",
                  None, INSUFFICIENT_HISTORY)

    score = max(0.0, (elapsed / expected_gap - 1) * 100)
    expected = f"update every ~{_humanize(expected_gap)} (median of {len(runs)} load runs / {p.lookback_days}d)"
    actual = f"last update {_humanize(elapsed)} ago"
    return mk(expected, actual, round(score, 1), _severity(score, p))
