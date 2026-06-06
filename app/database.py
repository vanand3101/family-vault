"""SQLite-backed user store.

Kept intentionally small: one table, a handful of typed helpers, and no ORM so
the whole app stays dependency-light and easy to run locally.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .security import hash_password

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,31}$")


@dataclass(frozen=True)
class User:
    id: int
    username: str
    display_name: str
    password_hash: str
    is_admin: bool
    created_at: str


def _row_to_user(row: sqlite3.Row) -> User:
    return User(
        id=row["id"],
        username=row["username"],
        display_name=row["display_name"],
        password_hash=row["password_hash"],
        is_admin=bool(row["is_admin"]),
        created_at=row["created_at"],
    )


class Database:
    """Thin wrapper around a SQLite connection for user management."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE,
                display_name  TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                is_admin      INTEGER NOT NULL DEFAULT 0,
                created_at    TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    # -- queries -----------------------------------------------------------

    def count_users(self) -> int:
        cur = self._conn.execute("SELECT COUNT(*) AS n FROM users")
        return int(cur.fetchone()["n"])

    def list_users(self) -> list[User]:
        cur = self._conn.execute("SELECT * FROM users ORDER BY username")
        return [_row_to_user(row) for row in cur.fetchall()]

    def get_user_by_id(self, user_id: int) -> User | None:
        cur = self._conn.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        row = cur.fetchone()
        return _row_to_user(row) if row else None

    def get_user_by_username(self, username: str) -> User | None:
        cur = self._conn.execute(
            "SELECT * FROM users WHERE username = ?", (username.lower(),)
        )
        row = cur.fetchone()
        return _row_to_user(row) if row else None

    # -- mutations ---------------------------------------------------------

    def create_user(
        self,
        username: str,
        display_name: str,
        password: str,
        *,
        is_admin: bool = False,
    ) -> User:
        username = username.lower().strip()
        if not USERNAME_PATTERN.match(username):
            raise ValueError(
                "Username must be 2-32 characters: lowercase letters, digits, '-' or '_'."
            )
        if not password:
            raise ValueError("Password must not be empty.")
        display_name = display_name.strip() or username

        created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            cur = self._conn.execute(
                """
                INSERT INTO users (username, display_name, password_hash, is_admin, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (username, display_name, hash_password(password), int(is_admin), created_at),
            )
            self._conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"User '{username}' already exists.") from exc

        created = self.get_user_by_id(int(cur.lastrowid))
        assert created is not None  # just inserted
        return created

    def set_password(self, user_id: int, password: str) -> None:
        if not password:
            raise ValueError("Password must not be empty.")
        self._conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(password), user_id),
        )
        self._conn.commit()

    def delete_user(self, user_id: int) -> None:
        self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
