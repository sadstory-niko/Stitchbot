"""Configuration from environment variables (a .env file is read for development)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Minimal .env reader: KEY=VALUE lines; real environment variables win."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        # Drop inline comments like "400   # explanation" (a '#' preceded by whitespace).
        for sep in (" #", "\t#"):
            if sep in value:
                value = value.split(sep, 1)[0]
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _int(name: str, default: int) -> int:
    value = os.environ.get(name, "").strip()
    return int(value) if value else default


@dataclass(frozen=True)
class Settings:
    bot_token: str
    max_width: int = 400
    max_file_mb: int = 20
    workers: int = max(1, (os.cpu_count() or 2) - 1)
    rate_limit_per_min: int = 5
    temp_ttl_min: int = 60
    job_timeout_sec: int = 60
    max_queue: int = 50
    log_level: str = "INFO"
    data_dir: Path = Path("var")
    temp_dir: Path = Path("var/tmp")
    webhook_url: str = ""
    webhook_secret: str = ""
    webhook_host: str = "0.0.0.0"
    webhook_port: int = 8080
    webhook_path: str = "/webhook"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "settings.sqlite3"


def load_settings(env_file: str | Path = ".env") -> Settings:
    _load_dotenv(Path(env_file))
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "BOT_TOKEN is not set. Put it in the environment or in a .env file "
            "(see .env.example). Never commit the token."
        )
    data_dir = Path(os.environ.get("DATA_DIR", "var"))
    return Settings(
        bot_token=token,
        max_width=max(10, min(_int("MAX_WIDTH", 400), 400)),
        max_file_mb=min(_int("MAX_FILE_MB", 20), 20),  # Bot API download limit is 20 MB
        workers=max(1, _int("WORKERS", Settings.workers)),
        rate_limit_per_min=max(1, _int("RATE_LIMIT_PER_MIN", 5)),
        temp_ttl_min=max(1, _int("TEMP_TTL_MIN", 60)),
        job_timeout_sec=max(5, _int("JOB_TIMEOUT_SEC", 60)),
        max_queue=max(1, _int("MAX_QUEUE", 50)),
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        data_dir=data_dir,
        temp_dir=Path(os.environ.get("TEMP_DIR", str(data_dir / "tmp"))),
        webhook_url=os.environ.get("WEBHOOK_URL", "").strip(),
        webhook_secret=os.environ.get("WEBHOOK_SECRET", "").strip(),
        webhook_host=os.environ.get("WEBHOOK_HOST", "0.0.0.0"),
        webhook_port=_int("WEBHOOK_PORT", 8080),
        webhook_path=os.environ.get("WEBHOOK_PATH", "/webhook"),
    )
