"""Temporary per-user storage of the source picture, with automatic expiry.

Only the latest source picture of each user is kept, so the pattern can be
re-generated with other parameters. Results are produced in memory and never
written here. A background task removes folders untouched for TTL minutes.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from pathlib import Path

log = logging.getLogger(__name__)


class TempStore:
    def __init__(self, root: str | Path, ttl_min: int = 60) -> None:
        self.root = Path(root)
        self.ttl = ttl_min * 60
        self.root.mkdir(parents=True, exist_ok=True)

    def user_dir(self, user_id: int) -> Path:
        return self.root / str(int(user_id))

    def new_source_path(self, user_id: int, suffix: str = "") -> Path:
        """Clear the user's previous picture and return a path for the new one."""
        self.clear_user(user_id)
        d = self.user_dir(user_id)
        d.mkdir(parents=True, exist_ok=True)
        return d / f"source{suffix}"

    def touch(self, path: Path) -> bool:
        """Mark a source as recently used. False if it has already expired."""
        if not path.exists():
            return False
        path.parent.touch()
        return True

    def clear_user(self, user_id: int) -> None:
        shutil.rmtree(self.user_dir(user_id), ignore_errors=True)

    def cleanup(self, now: float | None = None) -> int:
        """Remove expired user folders. Returns how many were removed."""
        now = now or time.time()
        removed = 0
        for d in self.root.iterdir():
            try:
                if d.is_dir() and now - d.stat().st_mtime > self.ttl:
                    shutil.rmtree(d, ignore_errors=True)
                    removed += 1
            except FileNotFoundError:
                continue
        return removed

    async def run_cleanup_loop(self, every_sec: int = 300) -> None:
        while True:
            try:
                n = await asyncio.to_thread(self.cleanup)
                if n:
                    log.info("temp cleanup", extra={"removed": n})
            except Exception:
                log.exception("temp cleanup failed")
            await asyncio.sleep(every_sec)
