"""Background poller: checks each enabled integration on its own interval, collects its
summary (widget stats), and keeps an in-memory cache. The UI reads this cache, never live
calls, so pages stay fast and the apps are not hammered."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel

from ..connectors.base import TestResult
from ..db import Integration, SessionLocal
from .integrations import connection_config

log = logging.getLogger("arrhub.poller")

MIN_INTERVAL = 10
HISTORY_POINTS = 60  # speed history samples kept per download client


class StatusSnapshot(BaseModel):
    id: int
    state: str  # online | error | offline | disabled | pending
    version: str | None = None
    latency_ms: int | None = None
    error_kind: str | None = None
    message: str = ""
    hint: str = ""
    checked_at: datetime | None = None
    details: dict = {}


class Poller:
    def __init__(self) -> None:
        self.cache: dict[int, StatusSnapshot] = {}
        self.summaries: dict[int, dict[str, Any]] = {}
        self.summary_errors: dict[int, str | None] = {}
        self.history: dict[int, deque] = {}
        self.memo: dict[int, dict] = {}
        self._next_due: dict[int, float] = {}
        self._task: asyncio.Task | None = None
        self._inflight: dict[int, asyncio.Task] = {}
        self.on_cycle: list = []  # callbacks run after each batch of checks (alert engine)

    def snapshot(self, row: Integration) -> StatusSnapshot:
        if not row.enabled:
            return StatusSnapshot(id=row.id, state="disabled")
        return self.cache.get(row.id) or StatusSnapshot(id=row.id, state="pending")

    def forget(self, integration_id: int) -> None:
        for d in (self.cache, self.summaries, self.summary_errors, self.history, self.memo, self._next_due):
            d.pop(integration_id, None)

    def poke(self, integration_id: int) -> None:
        """Something changed in the app (e.g. a write from ArrHub): re-poll soon, keep cached data."""
        self._next_due[integration_id] = 0

    def invalidate(self, integration_id: int) -> None:
        """Settings changed: drop cached data and re-check on the next tick."""
        self.forget(integration_id)
        self._next_due[integration_id] = 0

    async def check(self, row: Integration) -> StatusSnapshot:
        existing = self._inflight.get(row.id)
        if existing and not existing.done():
            return await existing
        task = asyncio.create_task(self._check(row))
        self._inflight[row.id] = task
        try:
            return await task
        finally:
            self._inflight.pop(row.id, None)

    async def _check(self, row: Integration) -> StatusSnapshot:
        from ..connectors import get_connector_class
        try:
            connector = get_connector_class(row.type)(connection_config(row), memo=self.memo.setdefault(row.id, {}))
            res, summary, summary_error = await connector.poll()
        except Exception as e:  # noqa: BLE001 (e.g. undecryptable credentials)
            res, summary, summary_error = TestResult(ok=False, error_kind="config", message=str(e)), None, None
        state = "online" if res.ok else ("offline" if res.error_kind in ("unreachable", "timeout") else "error")
        now = datetime.now(timezone.utc)
        snap = StatusSnapshot(id=row.id, state=state, version=res.version, latency_ms=res.latency_ms,
                              error_kind=res.error_kind, message=res.message, hint=res.hint, checked_at=now, details=res.details)
        self.cache[row.id] = snap
        if res.ok:
            self.summary_errors[row.id] = summary_error
            if summary is not None:
                self.summaries[row.id] = summary
                if "dl_speed" in summary:
                    h = self.history.setdefault(row.id, deque(maxlen=HISTORY_POINTS))
                    h.append({"t": int(now.timestamp()), "dl": summary.get("dl_speed") or 0, "ul": summary.get("ul_speed") or 0})
        else:
            self.summaries.pop(row.id, None)  # never show stale stats for a broken app
        return snap

    def _rows(self) -> list[Integration]:
        with SessionLocal() as db:
            return db.query(Integration).filter(Integration.enabled.is_(True)).all()

    async def run_cycle(self, rows: list[Integration]) -> None:
        if rows:
            await asyncio.gather(*(self.check(r) for r in rows), return_exceptions=True)
        for cb in self.on_cycle:
            try:
                await cb()
            except Exception:  # noqa: BLE001
                log.exception("post-cycle callback failed")

    async def refresh_all(self, timeout: float = 20) -> None:
        rows = self._rows()
        now = time.monotonic()
        for r in rows:
            self._next_due[r.id] = now + max(MIN_INTERVAL, r.poll_interval or 30)
        try:
            await asyncio.wait_for(self.run_cycle(rows), timeout)
        except asyncio.TimeoutError:
            log.warning("refresh_all timed out after %ss", timeout)

    async def tick(self) -> None:
        rows = self._rows()
        live = {r.id for r in rows}
        for stale in set(self.cache) - live:
            self.forget(stale)
        now = time.monotonic()
        due = [r for r in rows if self._next_due.get(r.id, 0) <= now and r.id not in self._inflight]
        for r in due:
            self._next_due[r.id] = now + max(MIN_INTERVAL, r.poll_interval or 30)
        if due:
            await self.run_cycle(due)

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001
                log.exception("poller tick failed")
            await asyncio.sleep(2)

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run(), name="arrhub-poller")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None


poller = Poller()
