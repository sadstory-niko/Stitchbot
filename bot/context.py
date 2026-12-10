"""Shared services passed to handlers (as the ``app`` keyword argument) and FSM states."""

from __future__ import annotations

from dataclasses import dataclass, field

from aiogram.fsm.state import State, StatesGroup

from config import Settings
from storage.db import SettingsRepo
from storage.tempfiles import TempStore

from .jobs import JobQueue, RateLimiter


class Flow(StatesGroup):
    choosing = State()  # picture received, choosing parameters
    custom_input = State()  # waiting for a typed number


@dataclass
class App:
    settings: Settings
    repo: SettingsRepo
    temp: TempStore
    jobs: JobQueue
    limiter: RateLimiter
    preview_limiter: RateLimiter
    active_users: set[int] = field(default_factory=set)
