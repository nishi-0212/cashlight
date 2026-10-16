"""Runtime configuration, read from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader (no dependency). Existing environment variables win."""
    path = path or Path(__file__).resolve().parents[1] / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


load_dotenv()


@dataclass(frozen=True)
class ForecastConfig:
    # Customers with fewer paid invoices than this fall back to the org-wide prior.
    min_history: int = 3
    # Used when an organisation has no payment history at all (days after due date).
    default_median_delay: float = 7.0
    default_p80_delay: float = 21.0
    # Severe scenario = stressed delay plus this many extra days.
    severe_extra_days: int = 15
    # An invoice already past its expected date is assumed to pay this many days from today.
    overdue_grace_days: int = 7
    horizons: tuple[int, ...] = (30, 60, 90)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./cashflow.db")
    )
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt OAuth tokens at rest.
    token_encryption_key: str = field(default_factory=lambda: os.getenv("TOKEN_ENCRYPTION_KEY", ""))
    zoho_client_id: str = field(default_factory=lambda: os.getenv("ZOHO_CLIENT_ID", ""))
    zoho_client_secret: str = field(default_factory=lambda: os.getenv("ZOHO_CLIENT_SECRET", ""))
    zoho_redirect_uri: str = field(default_factory=lambda: os.getenv("ZOHO_REDIRECT_URI", "http://localhost:8000/api/connections/zoho/oauth/callback"))
    # India data centre by default; use "com" for the US data centre, "eu" for EU.
    zoho_dc: str = field(default_factory=lambda: os.getenv("ZOHO_DC", "in"))
    forecast: ForecastConfig = field(default_factory=ForecastConfig)


def get_settings() -> Settings:
    return Settings()
