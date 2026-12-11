from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "bharatops.sqlite3"
_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUTHY:
        return True
    if normalized in _FALSY:
        return False
    return default


def database_path() -> Path:
    configured = os.getenv("BHARATOPS_DATABASE_PATH")
    path = Path(configured) if configured else DEFAULT_DB_PATH
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def database_url() -> str | None:
    configured = (os.getenv("BHARATOPS_DATABASE_URL") or os.getenv("DATABASE_URL") or "").strip()
    if not configured:
        return None
    if configured.startswith("postgres://"):
        return "postgresql://" + configured[len("postgres://"):]
    return configured


def is_postgres() -> bool:
    return bool(database_url())


def public_demo_mode() -> bool:
    return _env_flag("BHARATOPS_PUBLIC_DEMO_MODE", False)


def auto_seed_enabled() -> bool:
    return _env_flag("BHARATOPS_AUTO_SEED", public_demo_mode())


def store_uploads_on_disk() -> bool:
    return _env_flag("BHARATOPS_STORE_UPLOADS_ON_DISK", not public_demo_mode())


def docs_enabled() -> bool:
    return _env_flag("BHARATOPS_ENABLE_DOCS", not public_demo_mode())


def cors_allowed_origins() -> list[str]:
    raw = os.getenv("BHARATOPS_CORS_ORIGINS", "")
    return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]


def rate_limit_per_minute() -> int:
    raw = os.getenv("BHARATOPS_RATE_LIMIT_PER_MINUTE")
    if raw is None or not raw.strip():
        return 60 if public_demo_mode() else 0
    return max(0, min(int(raw), 1000))


def upload_directory() -> Path:
    configured = os.getenv("BHARATOPS_UPLOAD_DIR")
    path = Path(configured) if configured else PROJECT_ROOT / "data" / "uploads"
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    path.mkdir(parents=True, exist_ok=True)
    return path


def approval_timeout_minutes() -> int:
    raw = int(os.getenv("BHARATOPS_APPROVAL_TIMEOUT_MINUTES", "30"))
    return min(max(raw, 1), 1440)
