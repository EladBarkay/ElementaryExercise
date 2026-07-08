"""SnowflakeConnector — metadata-first, key-pair auth.

Implements SupportsFreshness + SupportsVolume. Metadata comes from
INFORMATION_SCHEMA (no customer data queried). The capability methods compute
their signals from the history the scanner already accumulated, reusing the
shared pure stats helpers — the DB-specific concern here is *how metadata is
read*, and the choice to stay metadata-only for security.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import isodate

from anomaly.connectors.base import Connector
from anomaly.connectors.registry import register_connector
from anomaly.core.config import get_settings
from anomaly.core.types import (
    DetectionSignal,
    Direction,
    HistoryView,
    ResultStatus,
    TableMetadata,
    TableRef,
)
from anomaly.detection import stats
from anomaly.detection.anomalies.freshness.interface import FreshnessParams
from anomaly.detection.anomalies.schema_drift.interface import SchemaDriftParams
from anomaly.detection.anomalies.volume.interface import VolumeParams


def _lookback_cutoff(now: datetime, iso_duration: str) -> datetime:
    return now - isodate.parse_duration(iso_duration)


def _require_metadata(method: str) -> None:
    """Only the metadata method is implemented today. table_scan/query_history
    are declared design seams (see the design doc) — fail loudly if requested."""
    if method != "metadata":
        raise NotImplementedError(
            f"detection_method {method!r} not implemented (only 'metadata')"
        )


@register_connector
class SnowflakeConnector(Connector):
    source_type = "snowflake"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self._conn = None

    # -- connection -----------------------------------------------------------
    def connect(self) -> None:
        if self._conn is not None:
            return
        import snowflake.connector

        s = get_settings()
        cfg = self.config
        self._conn = snowflake.connector.connect(
            account=cfg.get("account", s.snowflake_account),
            user=cfg.get("user", s.snowflake_user),
            role=cfg.get("role", s.snowflake_role),
            warehouse=cfg.get("warehouse", s.snowflake_warehouse),
            database=cfg.get("database", s.snowflake_database),
            schema=cfg.get("schema", s.snowflake_schema),
            private_key=s.load_snowflake_private_key(),
        )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def _cursor(self):
        if self._conn is None:
            self.connect()
        return self._conn.cursor()

    # -- metadata access ------------------------------------------------------
    def list_tables(self, database: str, schema: str) -> list[str]:
        cur = self._cursor()
        cur.execute(
            "SELECT TABLE_NAME FROM IDENTIFIER(%s) WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME",
            (f"{database}.INFORMATION_SCHEMA.TABLES", schema),
        )
        return [r[0] for r in cur.fetchall()]

    def get_metadata(self, table: TableRef) -> TableMetadata:
        cur = self._cursor()
        cur.execute(
            """
            SELECT ROW_COUNT, BYTES, LAST_ALTERED, CREATED, TABLE_TYPE, RETENTION_TIME
            FROM IDENTIFIER(%s)
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            """,
            (f"{table.database}.INFORMATION_SCHEMA.TABLES", table.schema, table.table_name),
        )
        row = cur.fetchone()
        if row is None:
            return TableMetadata(extra={"missing": True})
        row_count, byts, last_altered, created, table_type, retention = row
        return TableMetadata(
            row_count=row_count,
            size_bytes=byts,
            last_altered=last_altered,
            created=created,
            table_type=table_type,
            retention_time=retention,
        )

    def discover_metadata(self, table: TableRef) -> dict[str, Any]:
        """Probe higher-fidelity metadata sources; note what is/ isn't accessible
        under MONITORING_RO (see ROADMAP "Metadata discovery")."""
        findings: dict[str, Any] = {}
        probes = {
            "account_usage.copy_history": (
                "SELECT COUNT(*) FROM SNOWFLAKE.ACCOUNT_USAGE.COPY_HISTORY "
                "WHERE TABLE_NAME = %s"
            ),
        }
        for name, sql in probes.items():
            try:
                cur = self._cursor()
                cur.execute(sql, (table.table_name,))
                findings[name] = {"accessible": True, "sample_count": cur.fetchone()[0]}
            except Exception as exc:  # noqa: BLE001 — discovery is best-effort
                findings[name] = {"accessible": False, "error": str(exc)[:200]}
        return findings

    def get_schema_signature(self, table: TableRef) -> list[dict[str, Any]] | None:
        """Ordered column signature from INFORMATION_SCHEMA.COLUMNS (metadata
        only — no customer data). Returns ``[{"name","type"}, ...]`` in
        ORDINAL_POSITION order, or ``None`` if the table is not found."""
        cur = self._cursor()
        cur.execute(
            """
            SELECT COLUMN_NAME, DATA_TYPE
            FROM IDENTIFIER(%s)
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
            """,
            (f"{table.database}.INFORMATION_SCHEMA.COLUMNS", table.schema, table.table_name),
        )
        rows = cur.fetchall()
        if not rows:
            return None
        return [{"name": name, "type": dtype} for name, dtype in rows]

    # -- capability: freshness ------------------------------------------------
    def collect_freshness(
        self, table: TableRef, params: FreshnessParams, history: HistoryView
    ) -> DetectionSignal:
        _require_metadata(params.detection_method)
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
            details={"approach": "metadata:LAST_ALTERED transitions",
                     "staleness_hours": staleness_hours,
                     "grace_period_applied": grace_applied},
        )

    # -- capability: volume ---------------------------------------------------
    def collect_volume(
        self, table: TableRef, params: VolumeParams, history: HistoryView
    ) -> DetectionSignal:
        _require_metadata(params.detection_method)
        now = history.now or datetime.now(timezone.utc)
        cutoff = _lookback_cutoff(now, params.baseline.window)
        points = [p for p in history.series("row_count")
                  if p.observed_at >= cutoff and p.value is not None]

        if len(points) < params.baseline.min_samples + 1:
            return DetectionSignal(
                status=ResultStatus.INSUFFICIENT_DATA,
                metric="row_count",
                message=(f"{table.table_name}: {len(points)} row_count sample(s) in window "
                         f"(need {params.baseline.min_samples + 1})"),
                window_start=cutoff, window_end=now,
                baseline={"method": "median_mad", "n_samples": len(points)},
            )

        current = points[-1].value
        baseline_vals = [p.value for p in points[:-1]]
        expected = stats.median_or_none(baseline_vals)
        # Significance is the magnitude; sign is conveyed by `direction` so the
        # positive-threshold severity bands work for drops and spikes alike.
        score = abs(stats.modified_z_score(current, baseline_vals))
        rng = stats.expected_range(baseline_vals, params.z_threshold)

        raw_direction = Direction.DROP if current < (expected or 0) else Direction.SPIKE
        allowed = (
            params.direction == "both"
            or (params.direction == "drop" and raw_direction == Direction.DROP)
            or (params.direction == "spike" and raw_direction == Direction.SPIKE)
        )
        is_anomaly = allowed and score >= params.z_threshold
        status = ResultStatus.ANOMALY if is_anomaly else ResultStatus.OK
        direction = raw_direction if is_anomaly else Direction.NONE

        deviation = (current - expected) if expected is not None else None
        deviation_pct = (deviation / expected * 100.0) if expected else None
        base = stats.robust_baseline(baseline_vals)
        base["method"] = "median_mad"

        message = (
            f"{table.table_name} volume {raw_direction.value} to {current:g} rows "
            f"(expected ~{expected:g}"
            + (f", normal {rng[0]:.0f}-{rng[1]:.0f}" if rng else "")
            + (f"; {deviation_pct:+.0f}%" if deviation_pct is not None else "")
            + f"; {score:.1f}σ)"
        )
        return DetectionSignal(
            status=status,
            metric="row_count",
            score=score,
            observed_value=current,
            expected_value=expected,
            expected_low=rng[0] if rng else None,
            expected_high=rng[1] if rng else None,
            deviation=deviation,
            deviation_pct=deviation_pct,
            direction=direction,
            window_start=cutoff,
            window_end=now,
            baseline=base,
            message=message,
            details={"approach": "metadata:INFORMATION_SCHEMA.ROW_COUNT"},
        )

    # -- capability: schema drift ---------------------------------------------
    # Weight breaking changes (removed / type-changed columns) heavier than
    # additive ones so the score reflects downstream-break risk.
    _ADDED_WEIGHT = 1.0
    _BREAKING_WEIGHT = 4.0

    def collect_schema_drift(
        self, table: TableRef, params: SchemaDriftParams, history: HistoryView
    ) -> DetectionSignal:
        _require_metadata(params.detection_method)
        now = history.now or datetime.now(timezone.utc)
        snapshots = history.schema_snapshots

        if len(snapshots) < 2:
            return DetectionSignal(
                status=ResultStatus.INSUFFICIENT_DATA,
                metric="schema_changes",
                message=(f"{table.table_name}: {len(snapshots)} schema snapshot(s) "
                         f"(need 2 to diff)"),
                window_start=snapshots[0].observed_at if snapshots else None,
                window_end=now,
                baseline={"method": "column_signature_diff", "n_snapshots": len(snapshots)},
            )

        prev_snap, curr_snap = snapshots[-2], snapshots[-1]
        prev = {c["name"]: c.get("type") for c in prev_snap.columns}
        curr = {c["name"]: c.get("type") for c in curr_snap.columns}

        added = sorted(name for name in curr if name not in prev)
        removed = sorted(name for name in prev if name not in curr)
        changed = sorted(
            name for name in curr if name in prev and curr[name] != prev[name]
        )
        changed_detail = [
            {"name": name, "from": prev[name], "to": curr[name]}
            for name in changed
        ]

        # Only the kinds the config counts contribute to the score / breaking
        # guard; a kind can be silenced (e.g. additive-only rollouts) without
        # muting the others.
        n_added = len(added) if params.count_added else 0
        n_removed = len(removed) if params.count_removed else 0
        n_changed = len(changed) if params.count_type_changed else 0
        breaking_changes = n_removed + n_changed
        total_changes = n_added + n_removed + n_changed

        score = (n_added * self._ADDED_WEIGHT
                 + breaking_changes * self._BREAKING_WEIGHT)
        is_anomaly = total_changes > 0 and score >= params.min_score
        status = ResultStatus.ANOMALY if is_anomaly else ResultStatus.OK

        parts = []
        if added:
            parts.append(f"+{len(added)} added ({', '.join(added)})")
        if removed:
            parts.append(f"-{len(removed)} removed ({', '.join(removed)})")
        if changed:
            parts.append(f"~{len(changed)} type-changed ({', '.join(changed)})")
        summary = "; ".join(parts) if parts else "no structural change"
        message = f"{table.table_name} schema drift: {summary}"

        return DetectionSignal(
            status=status,
            metric="schema_changes",
            score=score,
            observed_value=float(total_changes),
            direction=Direction.NONE,
            window_start=prev_snap.observed_at,
            window_end=curr_snap.observed_at,
            baseline={"method": "column_signature_diff",
                      "previous": prev_snap.columns, "current": curr_snap.columns},
            message=message,
            details={"approach": "metadata:INFORMATION_SCHEMA.COLUMNS",
                     "added": added, "removed": removed, "type_changed": changed_detail,
                     "added_count": n_added, "removed_count": n_removed,
                     "type_changed_count": n_changed, "breaking_changes": breaking_changes},
        )
