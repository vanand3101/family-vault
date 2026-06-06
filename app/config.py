"""Application configuration and runtime paths."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Resolved configuration for a running Family Vault instance."""

    data_dir: Path
    db_path: Path
    secret_key: str
    session_cookie: str = "familyvault_session"
    # Per-request upload cap (bytes). Default 2 GiB.
    max_upload_bytes: int = 2 * 1024 * 1024 * 1024

    @property
    def users_root(self) -> Path:
        """Root directory that holds one private folder per user."""
        return self.data_dir / "users"

    @property
    def shared_root(self) -> Path:
        """Directory shared by every family member."""
        return self.data_dir / "shared"


def _load_or_create_secret(data_dir: Path) -> str:
    """Return a stable signing secret, generating one on first run.

    Sessions must survive restarts, so the secret is persisted to disk unless
    one is supplied explicitly through ``FAMILYVAULT_SECRET_KEY``.
    """
    env_secret = os.environ.get("FAMILYVAULT_SECRET_KEY")
    if env_secret:
        return env_secret

    secret_file = data_dir / "secret.key"
    if secret_file.exists():
        return secret_file.read_text(encoding="utf-8").strip()

    secret = secrets.token_urlsafe(48)
    secret_file.write_text(secret, encoding="utf-8")
    secret_file.chmod(0o600)
    return secret


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Build (and cache) settings, creating the data directories if needed."""
    data_dir = Path(os.environ.get("FAMILYVAULT_DATA_DIR", "data")).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        data_dir=data_dir,
        db_path=data_dir / "familyvault.db",
        secret_key=_load_or_create_secret(data_dir),
    )

    settings.users_root.mkdir(parents=True, exist_ok=True)
    settings.shared_root.mkdir(parents=True, exist_ok=True)
    return settings
