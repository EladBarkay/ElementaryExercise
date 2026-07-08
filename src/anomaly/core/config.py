"""Application configuration via pydantic-settings.

All connection details come from the environment (never hardcoded). Secrets
(the Snowflake private key) are read from a *path*, never inlined.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # --- Snowflake (default source; matches the exercise brief) ------------
    snowflake_account: str = "AWFWPNZ-TESTS"
    snowflake_user: str = "MONITORING_SVC"
    snowflake_role: str = "MONITORING_RO"
    snowflake_warehouse: str = "DEV_WH"
    snowflake_database: str = "DEMO_DB"
    snowflake_schema: str = "MIKA_JAFFLE_SHOP_ONLINE"
    snowflake_private_key_path: Optional[str] = None
    snowflake_private_key_passphrase: Optional[str] = None

    # --- Oracle (freshness-only connector) ---------------------------------
    # dsn is an Easy Connect string or a tnsnames alias; wallet/config_dir are
    # only needed for mTLS (e.g. Autonomous DB). Thin mode is the default.
    oracle_user: Optional[str] = None
    oracle_password: Optional[str] = None
    oracle_dsn: Optional[str] = None
    oracle_config_dir: Optional[str] = None
    oracle_wallet_location: Optional[str] = None
    oracle_wallet_password: Optional[str] = None

    # --- TimescaleDB -------------------------------------------------------
    postgres_user: str = "anomaly"
    postgres_password: str = "anomaly"
    postgres_db: str = "anomaly"
    postgres_host: str = "timescaledb"
    postgres_port: int = 5432

    # --- Redis / Celery ----------------------------------------------------
    redis_url: str = "redis://redis:6379/0"

    # --- Kafka / Redpanda --------------------------------------------------
    kafka_bootstrap_servers: str = "redpanda:9092"
    kafka_alerts_topic: str = "anomaly.alerts"

    # --- Grafana -----------------------------------------------------------
    grafana_admin_user: str = "admin"
    grafana_admin_password: str = "admin"

    # --- App ---------------------------------------------------------------
    log_level: str = "INFO"
    # Demo profile widens nothing at prod scale; it tightens cadence/lookback so
    # real history accrues and anomalies fire within a live demo window.
    anomaly_demo_profile: bool = Field(default=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def load_snowflake_private_key(self) -> bytes:
        """Return DER-encoded PKCS8 private key bytes for snowflake-connector.

        Read from ``snowflake_private_key_path`` at call time — the secret is
        never held in settings or committed.
        """
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives import serialization

        if not self.snowflake_private_key_path:
            raise ValueError("SNOWFLAKE_PRIVATE_KEY_PATH is not set")
        path = Path(self.snowflake_private_key_path)
        if not path.exists():
            raise FileNotFoundError(f"private key not found: {path}")

        passphrase = (
            self.snowflake_private_key_passphrase.encode()
            if self.snowflake_private_key_passphrase
            else None
        )
        key = serialization.load_pem_private_key(
            path.read_bytes(), password=passphrase, backend=default_backend()
        )
        return key.private_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
