"""Monitors: page-change detection, watched words, safe fetching, API."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aurix.automation.monitors import MonitorError, MonitorService, changes, check_url, fetch_text, html_to_text
from aurix.db import Database


def test_html_to_text_and_changes() -> None:
    html = "<html><head><title>x</title><script>var a=1</script></head><body><h1>Prijs</h1><p>€ 499</p></body></html>"
    assert html_to_text(html) == "Prijs\n€ 499"
    added, removed = changes("Prijs\n€ 499", "Prijs\n€ 449\nNieuw")
    assert added == ["€ 449", "Nieuw"] and removed == ["€ 499"]


def test_only_public_web_addresses() -> None:
    for bad in ["file:///etc/passwd", "ftp://example.com", "http://user:pw@example.com/", "javascript:alert(1)"]:
        with pytest.raises(MonitorError):
            check_url(bad)
    for internal in [
        "http://127.0.0.1/",
        "http://localhost:8400/api",
        "http://10.0.0.5/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
    ]:
        with pytest.raises(MonitorError):
            asyncio.run(fetch_text(internal))


def test_service_detects_changes_and_words(tmp_path: Path) -> None:
    pages = {"https://shop.example/x": "Product\nUitverkocht\n€ 499"}
    notes: list[tuple[str, str, str]] = []

    async def fetch(url: str) -> str:
        if url not in pages:
            raise MonitorError("the page answered HTTP 404")
        return pages[url]

    async def notify(kind: str, title: str, body: str) -> None:
        notes.append((kind, title, body))

    async def go() -> list[str]:
        db = Database(f"sqlite+aiosqlite:///{tmp_path}/m.db")
        await db.create_all()
        svc = MonitorService(db, notify, fetch=fetch)
        a = await svc.create("Prijs", "https://shop.example/x", 1)
        b = await svc.create("Voorraad", "https://shop.example/x", 1, watch_for="Op voorraad")
        c = await svc.create("Weg", "https://shop.example/gone", 1)
        out = [await svc.check(a.id), await svc.check(b.id), await svc.check(c.id)]
        out.append(await svc.check(a.id))  # unchanged
        pages["https://shop.example/x"] = "Product\nOp voorraad\n€ 449"
        out += [await svc.check(a.id), await svc.check(b.id), await svc.check(b.id)]
        ms = {m.id: m for m in await svc.monitors()}
        assert ms[a.id].changes == 1 and ms[b.id].found and ms[c.id].last_error.endswith("404")
        with pytest.raises(MonitorError):
            await svc.create("x", "https://e.example", every_hours=0.1)
        await db.dispose()
        return out

    assert asyncio.run(go()) == ["first", "first", "error", "ok", "changed", "found", "ok"]
    assert [t for _, t, _ in notes] == ["👁 Prijs is veranderd", "👁 Voorraad: “Op voorraad” staat nu op de pagina"]
    assert "+ Op voorraad" in notes[0][2] and "− Uitverkocht" in notes[0][2]


def test_monitor_api(client: TestClient) -> None:
    async def fetch(url: str) -> str:
        return "Hallo"

    client.app.state.monitors.fetch = fetch  # type: ignore[attr-defined]
    assert client.post("/api/monitors", json={"url": "http://127.0.0.1/admin", "title": "x"}).status_code == 400
    assert client.post("/api/monitors", json={"url": "http://router.lan/"}).status_code == 400
    assert client.post("/api/monitors", json={"url": "ftp://example.com/file"}).status_code == 400
    m = client.post("/api/monitors", json={"url": "https://example.org/nieuws", "title": "Nieuws"}).json()
    assert m["every_hours"] == 6 and m["enabled"]
    assert client.post(f"/api/monitors/{m['id']}/check").json() == {"status": "first"}
    assert client.patch(f"/api/monitors/{m['id']}", json={"enabled": False}).json()["enabled"] is False
    assert client.get("/api/monitors").json()[0]["last_status"] == "ok"
    assert client.get("/api/hud").json()["monitors"] >= 1
    assert client.delete(f"/api/monitors/{m['id']}").json() == {"deleted": m["id"]}
    audit = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert {"monitor.created", "monitor.deleted"} <= set(audit)
