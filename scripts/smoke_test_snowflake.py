#!/usr/bin/env python3
"""Phase 0 fail-fast gate — prove read access to Snowflake metadata.

Run this BEFORE trusting the rest of the stack. It connects with the shipping
key-pair credentials and reads INFORMATION_SCHEMA.TABLES (ROW_COUNT, BYTES,
LAST_ALTERED) for the monitored schema — the exact metadata every downstream
anomaly depends on. If a role/grant surprises us, we find out here in seconds,
not on day 3.

Usage:
    # fill .env from .env.example, drop the private key at the path it names
    uv run python scripts/smoke_test_snowflake.py

Exits 0 on success (prints a table), non-zero with a clear message otherwise.
This is a throwaway diagnostic, not part of the service — no app imports.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader so this script stays dependency-light."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def load_private_key(path: str, passphrase: str | None) -> bytes:
    """Load a PEM/P8 private key and return DER bytes for snowflake-connector."""
    from cryptography.hazmat.backends import default_backend
    from cryptography.hazmat.primitives import serialization

    key_path = Path(path)
    if not key_path.exists():
        sys.exit(f"FAIL: private key not found at {path!r} "
                 f"(set SNOWFLAKE_PRIVATE_KEY_PATH). See README.")

    pk = serialization.load_pem_private_key(
        key_path.read_bytes(),
        password=passphrase.encode() if passphrase else None,
        backend=default_backend(),
    )
    return pk.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )


EXPECTED_TABLES = [
    "AGG_SESSIONS", "ATTRIBUTION_TOUCHES", "CPA_AND_ROAS", "MARKETING_ADS",
    "RAW_CUSTOMERS_TRAINING", "RAW_CUSTOMERS_VALIDATION",
    "RAW_ORDERS_TRAINING", "RAW_ORDERS_VALIDATION",
    "RAW_PAYMENTS_TRAINING", "RAW_PAYMENTS_VALIDATION",
    "RAW_SIGNUPS_TRAINING", "RAW_SIGNUPS_VALIDATION",
    "STG_APP_SESSIONS", "STG_FACEBOOK_ADS", "STG_GOOGLE_ADS",
    "STG_INSTAGRAM_ADS", "STG_WEBSITE_SESSIONS",
]


def main() -> int:
    load_dotenv()

    account = os.environ.get("SNOWFLAKE_ACCOUNT")
    user = os.environ.get("SNOWFLAKE_USER")
    role = os.environ.get("SNOWFLAKE_ROLE")
    warehouse = os.environ.get("SNOWFLAKE_WAREHOUSE")
    database = os.environ.get("SNOWFLAKE_DATABASE", "DEMO_DB")
    schema = os.environ.get("SNOWFLAKE_SCHEMA", "MIKA_JAFFLE_SHOP_ONLINE")
    key_path = os.environ.get("SNOWFLAKE_PRIVATE_KEY_PATH")
    passphrase = os.environ.get("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE") or None

    missing = [k for k, v in {
        "SNOWFLAKE_ACCOUNT": account, "SNOWFLAKE_USER": user,
        "SNOWFLAKE_ROLE": role, "SNOWFLAKE_WAREHOUSE": warehouse,
        "SNOWFLAKE_PRIVATE_KEY_PATH": key_path,
    }.items() if not v]
    if missing:
        sys.exit(f"FAIL: missing env vars: {', '.join(missing)}")

    import snowflake.connector

    print(f"Connecting: account={account} user={user} role={role} "
          f"warehouse={warehouse} db={database} schema={schema}")
    conn = snowflake.connector.connect(
        account=account,
        user=user,
        role=role,                       # pass role/warehouse explicitly (brief)
        warehouse=warehouse,
        database=database,
        schema=schema,
        private_key=load_private_key(key_path, passphrase),
        # snowflake_jwt is implied by private_key auth
    )
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT TABLE_NAME, ROW_COUNT, BYTES, LAST_ALTERED
            FROM IDENTIFIER(%s)
            WHERE TABLE_SCHEMA = %s
            ORDER BY TABLE_NAME
            """,
            (f"{database}.INFORMATION_SCHEMA.TABLES", schema),
        )
        rows = cur.fetchall()
    finally:
        conn.close()

    if not rows:
        sys.exit(f"FAIL: no rows in {database}.{schema} — check schema/grants.")

    print(f"\n{'TABLE_NAME':<28} {'ROW_COUNT':>12} {'BYTES':>14} LAST_ALTERED")
    print("-" * 80)
    found = set()
    for name, row_count, byts, last_altered in rows:
        found.add(name)
        print(f"{name:<28} {str(row_count):>12} {str(byts):>14} {last_altered}")

    missing_tables = [t for t in EXPECTED_TABLES if t not in found]
    print("-" * 80)
    print(f"OK: read {len(rows)} tables. "
          f"{len(found & set(EXPECTED_TABLES))}/{len(EXPECTED_TABLES)} expected present.")
    if missing_tables:
        print(f"WARN: expected tables not visible: {', '.join(missing_tables)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
