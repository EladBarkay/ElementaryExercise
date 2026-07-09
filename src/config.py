"""Runtime config, all connection details from env vars (never hardcoded)."""
import os
from dataclasses import dataclass

# Monitored objects (from the exercise brief). Kept as a list so adding a table
# is a one-line change, no code. ponytail: a file/table-registry is the prod upgrade.
TABLES = [
    "AGG_SESSIONS", "ATTRIBUTION_TOUCHES", "CPA_AND_ROAS", "MARKETING_ADS",
    "RAW_CUSTOMERS_TRAINING", "RAW_CUSTOMERS_VALIDATION",
    "RAW_ORDERS_TRAINING", "RAW_ORDERS_VALIDATION",
    "RAW_PAYMENTS_TRAINING", "RAW_PAYMENTS_VALIDATION",
    "RAW_SIGNUPS_TRAINING", "RAW_SIGNUPS_VALIDATION",
    "STG_APP_SESSIONS", "STG_FACEBOOK_ADS", "STG_GOOGLE_ADS",
    "STG_INSTAGRAM_ADS", "STG_WEBSITE_SESSIONS",
]

_ENV_KEYS = ["ACCOUNT", "USER", "ROLE", "WAREHOUSE", "DATABASE", "SCHEMA", "PRIVATE_KEY_PATH"]


@dataclass(frozen=True)
class SnowflakeConfig:
    account: str
    user: str
    role: str
    warehouse: str
    database: str
    schema: str
    private_key_file: str

    @classmethod
    def from_env(cls):
        missing = [f"SNOWFLAKE_{k}" for k in _ENV_KEYS if not os.environ.get(f"SNOWFLAKE_{k}")]
        if missing:
            raise SystemExit(f"Missing env vars: {', '.join(missing)} (see .env.example)")
        return cls(*(os.environ[f"SNOWFLAKE_{k}"] for k in _ENV_KEYS))


@dataclass(frozen=True)
class DetectorParams:
    lookback_days: int = 30
    min_events: int = 3            # need this many load runs to learn a cadence
    session_gap_minutes: int = 60  # writes closer than this = one logical load run
    warn_score: float = 20.0       # % overdue
    error_score: float = 50.0

    @property
    def config_id(self) -> str:
        return (f"freshness:v1:lookback={self.lookback_days}d:session_gap={self.session_gap_minutes}m:"
                f"warn={self.warn_score}:error={self.error_score}:min_events={self.min_events}")
