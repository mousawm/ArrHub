"""Slow requests must not use up the database connections: that once froze the whole server (Discover's posters)."""
import asyncio

import httpx
from fastapi import Response

from app.db import init_db
from app.main import create_app
from app.routers import home
from app.services.poller import Poller

POSTERS = 40  # more than SQLAlchemy's default limit of 15 connections


async def test_many_slow_posters_leave_the_database_usable(tmp_path, monkeypatch):
    init_db(f"sqlite:///{tmp_path / 'arrhub.db'}")  # a real file: the in-memory database of the other tests has one shared connection
    waiting, all_waiting, answer = 0, asyncio.Event(), asyncio.Event()

    async def slow_tmdb(source: str, path: str) -> Response:
        nonlocal waiting
        waiting += 1
        if waiting == POSTERS:
            all_waiting.set()
        await answer.wait()
        return Response(b"x", media_type="image/jpeg")

    monkeypatch.setattr(home, "fetch_public_image", slow_tmdb)
    transport = httpx.ASGITransport(app=create_app(start_background=False))
    async with httpx.AsyncClient(transport=transport, base_url="http://arrhub", headers={"X-Requested-With": "ArrHub"}) as c:
        r = await c.post("/api/auth/setup", json={"username": "admin", "password": "correct-horse-battery"})
        assert r.status_code == 200, r.text
        posters = [asyncio.create_task(c.get("/api/discover/image", params={"path": f"/t/p/w300/p{i}.jpg"})) for i in range(POSTERS)]
        try:
            await asyncio.wait_for(all_waiting.wait(), 10)  # with a limited pool, only the first 15 get this far
            assert Poller()._rows() == []  # runs on the event loop, so it must never have to wait for a connection
            assert (await c.get("/api/home")).status_code == 200
        finally:
            answer.set()
            results = await asyncio.gather(*posters, return_exceptions=True)
    assert [getattr(r, "status_code", r) for r in results] == [200] * POSTERS
