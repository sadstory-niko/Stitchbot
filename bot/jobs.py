"""Heavy work outside the event loop: a bounded process pool, a queue with
positions, per-user rate limiting and timeouts."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from collections.abc import Callable
from concurrent.futures import Executor, ProcessPoolExecutor
from dataclasses import dataclass
from typing import Any

from converter import Params, convert
from export import (
    PdfOptions,
    build_pdf,
    legend_text,
    render_chart,
    render_stitched,
    split_for_upload,
    to_jpeg_bytes,
    to_png_bytes,
    to_project_json,
)


@dataclass
class JobResult:
    stitched_jpg: bytes
    chart_png: bytes | None = None
    pdf_parts: list[bytes] | None = None
    project_json: bytes | None = None
    legend: str = ""
    width: int = 0
    height: int = 0
    colors: int = 0


def run_conversion(
    src: str, params: dict, output: dict, lang: str, preview: bool = False
) -> JobResult:
    """Runs in a worker process. Only plain data crosses the process boundary."""
    p = Params.from_dict(params)
    pattern = convert(src, p)
    res = JobResult(
        stitched_jpg=to_jpeg_bytes(render_stitched(pattern, max_px=800 if preview else 1600)),
        legend=legend_text(pattern, lang),
        width=pattern.width,
        height=pattern.height,
        colors=len(pattern.colors),
    )
    if preview:
        return res
    res.chart_png = to_png_bytes(render_chart(pattern))
    opts = PdfOptions(
        paper=output.get("paper", "A4"), mode=output.get("pdf_mode", "color_symbols"), lang=lang
    )
    res.pdf_parts = split_for_upload(build_pdf(pattern, opts))
    if output.get("json", False):
        res.project_json = to_project_json(pattern)
    return res


class QueueFull(Exception):
    pass


class RateLimited(Exception):
    def __init__(self, retry_in: int) -> None:
        super().__init__(retry_in)
        self.retry_in = retry_in


class RateLimiter:
    """Sliding-window limit: at most ``limit`` events per ``window`` seconds per key."""

    def __init__(self, limit: int, window: float = 60.0) -> None:
        self.limit = limit
        self.window = window
        self._events: dict[int, deque[float]] = defaultdict(deque)

    def check(self, key: int, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        q = self._events[key]
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise RateLimited(int(self.window - (now - q[0])) + 1)
        q.append(now)


class JobQueue:
    """Runs at most ``workers`` jobs at a time; others wait their turn.

    ``submit`` reports the queue position through ``on_queued`` when the job has
    to wait, and raises ``asyncio.TimeoutError`` if a job runs too long.
    """

    def __init__(
        self,
        workers: int,
        timeout: float,
        max_queue: int = 50,
        executor: Executor | None = None,
    ) -> None:
        self.workers = workers
        self.timeout = timeout
        self.max_queue = max_queue
        self._executor = executor or ProcessPoolExecutor(max_workers=workers)
        self._sem = asyncio.Semaphore(workers)
        self._waiting = 0
        self._running = 0

    @property
    def busy(self) -> int:
        return self._running + self._waiting

    async def submit(
        self,
        fn: Callable[..., Any],
        *args: Any,
        on_queued: Callable[[int], Any] | None = None,
    ) -> Any:
        if self._waiting >= self.max_queue:
            raise QueueFull()
        if self._running >= self.workers and on_queued is not None:
            res = on_queued(self._waiting + 1)
            if asyncio.iscoroutine(res):
                await res
        self._waiting += 1
        try:
            await self._sem.acquire()
        finally:
            self._waiting -= 1
        self._running += 1
        try:
            loop = asyncio.get_running_loop()
            fut = loop.run_in_executor(self._executor, fn, *args)
            return await asyncio.wait_for(fut, self.timeout)
        finally:
            self._running -= 1
            self._sem.release()

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
