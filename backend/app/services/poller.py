"""Background poller: checks each enabled integration on its own interval and keeps an
in-memory status cache. The UI reads this cache, never live calls, so pages stay fast
and the apps are not hammered."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone

from pydantic import BaseModel

from ..db import Integration, SessionLocal
from .integrations import build_connector

log = logging.getLogger("arrhub.poller")

MIN_INTERVAL = 10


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
        self._next_due: dict[int, float] = {}
        self._task: asyncio.Task | None = None
        self._inflight: set[int] = set()

    def snapshot(self, row: Integration) -> StatusSnapshot:
        if not row.enabled:
            return StatusSnapshot(id=row.id, state="disabled")
        return self.cache.get(row.id) or StatusSnapshot(id=row.id, state="pending")

    def invalidate(self, integration_id: int) -> None:
        self.cache.pop(integration_id, None)
        self._next_due[integration_id] = 0

    async def check(self, row: Integration) -> StatusSnapshot:
        self._inflight.add(row.id)
        try:
            res = await build_connector(row).test_connection()
        except Exception as e:  # noqa: BLE001 (e.g. undecryptable credentials)
            from ..connectors.base import TestResult
            res = TestResult(ok=False, error_kind="config", message=str(e))
        finally:
            self._inflight.discard(row.id)
        state = "online" if res.ok else ("offline" if res.error_kind in ("unreachable", "timeout") else "error")
        snap = StatusSnapshot(id=row.id, state=state, version=res.version, latency_ms=res.latency_ms,
                              error_kind=res.error_kind, message=res.message, hint=res.hint,
                              checked_at=datetime.now(timezone.utc), details=res.details)
        self.cache[row.id] = snap
        return snap

    async def tick(self) -> None:
        with SessionLocal() as db:
            rows = db.query(Integration).filter(Integration.enabled.is_(True)).all()
        live = {r.id for r in rows}
        for stale in set(self.cache) - live:
            self.cache.pop(stale, None)
        now = time.monotonic()
        due = [r for r in rows if self._next_due.get(r.id, 0) <= now and r.id not in self._inflight]
        for r in due:
            self._next_due[r.id] = now + max(MIN_INTERVAL, r.poll_interval or 30)
        if due:
            await asyncio.gather(*(self.check(r) for r in due), return_exceptions=True)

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
