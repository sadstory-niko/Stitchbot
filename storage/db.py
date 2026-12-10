"""SQLite storage of per-user settings only (never images)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import aiosqlite

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id    INTEGER PRIMARY KEY,
    lang       TEXT,
    params     TEXT NOT NULL DEFAULT '{}',
    output     TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


@dataclass
class UserSettings:
    user_id: int
    lang: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    output: dict[str, Any] = field(default_factory=dict)


class SettingsRepo:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._db: aiosqlite.Connection | None = None
        self._cache: dict[int, UserSettings] = {}

    async def open(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(self.path)
        await self._db.execute(_SCHEMA)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("SettingsRepo.open() was not called")
        return self._db

    async def get(self, user_id: int) -> UserSettings:
        if user_id in self._cache:
            return self._cache[user_id]
        async with self.db.execute(
            "SELECT lang, params, output FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        s = (
            UserSettings(user_id, row[0], json.loads(row[1]), json.loads(row[2]))
            if row
            else UserSettings(user_id)
        )
        self._cache[user_id] = s
        return s

    async def save(self, s: UserSettings) -> None:
        await self.db.execute(
            "INSERT INTO users (user_id, lang, params, output, updated_at) "
            "VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) "
            "ON CONFLICT(user_id) DO UPDATE SET lang = excluded.lang, "
            "params = excluded.params, output = excluded.output, updated_at = CURRENT_TIMESTAMP",
            (s.user_id, s.lang, json.dumps(s.params), json.dumps(s.output)),
        )
        await self.db.commit()
        self._cache[s.user_id] = s

    async def delete(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM users WHERE user_id = ?", (user_id,))
        await self.db.commit()
        self._cache.pop(user_id, None)
