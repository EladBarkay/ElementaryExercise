"""Freshness anomaly detection over Snowflake metadata (cycle 1).

Run: SNOWFLAKE_* env vars set (see .env.example), then `python main.py`.
"""
from datetime import datetime, timezone

from src.config import SnowflakeConfig, DetectorParams, TABLES
from src.connector import SnowflakeConnector
from src.detectors import detect_freshness
from src.report import to_console, to_json_file

OUT_JSON = "freshness_report.json"


def main():
    cfg = SnowflakeConfig.from_env()
    params = DetectorParams()
    now = datetime.now(timezone.utc)

    findings = []
    with SnowflakeConnector(cfg) as conn:
        for table in TABLES:
            events = conn.get_update_events(table, params.lookback_days)
            findings.append(detect_freshness(table, events, now, params))

    print(to_console(findings, params))
    to_json_file(findings, OUT_JSON)
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
