"""Runnable self-check: `python tests/test_detectors.py`. No Snowflake, no framework."""
import sys, os
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import DetectorParams
from src.detectors import (detect_freshness, OK, WARN, ERROR,
                           INSUFFICIENT_HISTORY, NOT_APPLICABLE)
from src.connector import writes_target

P = DetectorParams()
NOW = datetime(2026, 7, 9, 12, 0, tzinfo=timezone.utc)


def daily(n, last_offset_hours):
    """n daily events; most recent is `last_offset_hours` before NOW."""
    last = NOW - timedelta(hours=last_offset_hours)
    return [last - timedelta(days=i) for i in range(n)]


def test_freshness_scoring():
    # on time: ~24h cadence, last update 24h ago -> ~0% overdue -> OK
    f = detect_freshness("T", daily(10, 24), NOW, P)
    assert f.severity == OK and f.score < P.warn_score, f

    # 30% overdue (last ~31.2h ago vs 24h) -> WARN (>=20, <50)
    f = detect_freshness("T", daily(10, 31.2), NOW, P)
    assert f.severity == WARN and P.warn_score <= f.score < P.error_score, f

    # 60% overdue (~38.4h vs 24h) -> ERROR (>=50)
    f = detect_freshness("T", daily(10, 38.4), NOW, P)
    assert f.severity == ERROR and f.score >= P.error_score, f


def test_burst_collapse():
    # 10 daily loads, each firing 5 write statements within ~seconds (a burst).
    # Raw median gap would be ~0s -> nonsense score; collapsing -> ~24h cadence.
    events = []
    for day in range(10):
        base = NOW - timedelta(days=day, hours=24)  # last load ~24h ago
        events += [base + timedelta(seconds=s) for s in (0, 2, 5, 9, 14)]
    f = detect_freshness("BURSTY", events, NOW, P)
    assert f.severity == OK and f.score < P.warn_score, f
    assert "10 load runs" in f.expected, f


def test_guards():
    # no events -> NOT_APPLICABLE (e.g. a view), no score
    f = detect_freshness("V", [], NOW, P)
    assert f.severity == NOT_APPLICABLE and f.score is None, f

    # too few to learn -> INSUFFICIENT_HISTORY
    f = detect_freshness("T", daily(2, 100), NOW, P)
    assert f.severity == INSUFFICIENT_HISTORY and f.score is None, f

    # all events same instant -> cadence indeterminate, no crash
    same = [NOW - timedelta(days=1)] * 5
    f = detect_freshness("T", same, NOW, P)
    assert f.severity == INSUFFICIENT_HISTORY, f


def test_report_fields():
    f = detect_freshness("T", daily(10, 100), NOW, P)
    assert f.event_id and f.config_id == P.config_id and f.anomaly_type == "freshness"
    assert f.event_id != detect_freshness("T", daily(10, 100), NOW, P).event_id  # unique


def test_write_target_attribution():
    # writes the table -> counted
    assert writes_target("CREATE OR REPLACE TABLE DEMO.SCH.AGG_SESSIONS AS SELECT 1", "AGG_SESSIONS")
    assert writes_target("insert into AGG_SESSIONS (a) values (1)", "AGG_SESSIONS")
    assert writes_target("MERGE INTO agg_sessions t USING s ON t.id=s.id", "AGG_SESSIONS")
    assert writes_target('TRUNCATE TABLE "AGG_SESSIONS"', "AGG_SESSIONS")
    # only READS the table (feeds another target) -> NOT counted
    assert not writes_target("CREATE TABLE OTHER AS SELECT * FROM AGG_SESSIONS", "AGG_SESSIONS")
    assert not writes_target("INSERT INTO OTHER SELECT * FROM AGG_SESSIONS", "AGG_SESSIONS")
    # substring collision (RAW_ORDERS vs RAW_ORDERS_TRAINING) -> exact target only
    assert not writes_target("INSERT INTO RAW_ORDERS_TRAINING SELECT 1", "RAW_ORDERS")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("all passed")
