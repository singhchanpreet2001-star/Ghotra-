"""Monitors (M4 part 2): AURIX checks a public web page on a schedule and tells the owner when it changes, or
when a watched word appears ("uitverkocht" disappears, a price, a new announcement).

No model call is made, so a check costs nothing. Page content is untrusted data: it is only compared and
quoted in notifications, never given to a model as instructions. Only public http(s) addresses are fetched;
private, loopback and link-local addresses are refused, also after redirects (SSRF guard).
"""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import ipaddress
import logging
import re
import socket
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from sqlalchemy import select

from aurix.db import Database, Monitor
from aurix.security import audit

log = logging.getLogger("aurix.monitors")

MAX_BYTES = 2_000_000
MAX_TEXT = 200_000
MIN_HOURS = 0.5
USER_AGENT = "AURIX-monitor/1.0 (personal page-change monitor)"


class MonitorError(ValueError):
    pass


# ------------------------------------------------------------------ fetching, safely


async def _public(host: str) -> None:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise MonitorError(f"cannot resolve {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global or ip.is_multicast:
            raise MonitorError(f"{host} is not a public internet address")


def check_url(url: str) -> str:
    url = url.strip()
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise MonitorError("only http(s) web addresses can be monitored")
    if u.username or u.password:
        raise MonitorError("addresses with a user name or password are not allowed")
    host = u.hostname.lower()
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        raise MonitorError(f"{host} is not a public internet address")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url  # a name: resolved and checked when it is fetched
    if not ip.is_global or ip.is_multicast:
        raise MonitorError(f"{host} is not a public internet address")
    return url


async def fetch_text(url: str, client: httpx.AsyncClient | None = None) -> str:
    """Fetch a public page (following at most 5 redirects, each checked) and return its readable text."""
    own = client is None
    c = client or httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT})
    try:
        for _ in range(6):
            check_url(url)
            await _public(urlparse(url).hostname or "")
            async with c.stream("GET", url, follow_redirects=False) as r:
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    url = urljoin(url, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise MonitorError(f"the page answered HTTP {r.status_code}")
                data = b""
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        break
                ctype = r.headers.get("content-type", "")
                charset = r.charset_encoding or "utf-8"
            raw = data.decode(charset, errors="replace")
            return html_to_text(raw) if "html" in ctype or raw.lstrip()[:1] == "<" else _squash(raw)
        raise MonitorError("too many redirects")
    except httpx.HTTPError as e:
        raise MonitorError(f"{type(e).__name__}: {e}") from e
    finally:
        if own:
            await c.aclose()


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template", "head"}
    BLOCK = {"p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "td", "th"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(data)


def html_to_text(html: str) -> str:
    p = _Text()
    try:
        p.feed(html)
    except Exception:  # noqa: S110 - broken HTML: keep what was parsed
        pass
    return _squash("".join(p.out))


def _squash(text: str) -> str:
    lines = [re.sub(r"[ \t\r\f\v\xa0]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)[:MAX_TEXT]


def changes(old: str, new: str, limit: int = 4) -> tuple[list[str], list[str]]:
    a, b = old.splitlines(), new.splitlines()
    added, removed = [], []
    for line in difflib.unified_diff(a, b, lineterm="", n=0):
        if line.startswith(("+++", "---", "@@")):
            continue
        if line.startswith("+") and len(added) < limit:
            added.append(line[1:][:200])
        elif line.startswith("-") and len(removed) < limit:
            removed.append(line[1:][:200])
    return added, removed


def monitor_to_dict(m: Monitor) -> dict[str, Any]:
    def aware(dt: datetime | None) -> datetime | None:
        return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt

    return {
        "id": m.id,
        "title": m.title,
        "url": m.url,
        "every_hours": m.every_hours,
        "watch_for": m.watch_for,
        "enabled": m.enabled,
        "created_by": m.created_by,
        "next_check": aware(m.next_check),
        "last_check": aware(m.last_check),
        "last_status": m.last_status,
        "last_error": m.last_error,
        "found": m.found,
        "changes": m.changes,
        "last_change": aware(m.last_change),
    }


# ------------------------------------------------------------------ service


class MonitorService:
    def __init__(
        self,
        db: Database,
        notify: Callable[[str, str, str], Awaitable[None]],
        enabled: bool = True,
        check_seconds: float = 60,
        fetch: Callable[[str], Awaitable[str]] = fetch_text,
    ) -> None:
        self.db = db
        self.notify = notify  # (kind, title, body)
        self.enabled = enabled
        self.check_seconds = check_seconds
        self.fetch = fetch
        self.last_error: str | None = None
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self.enabled and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
                self.last_error = None
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                log.exception("monitor tick failed")
            await asyncio.sleep(self.check_seconds)

    async def create(
        self, title: str, url: str, every_hours: float = 6.0, watch_for: str | None = None, created_by: str = "owner"
    ) -> Monitor:
        url = check_url(url)
        if not MIN_HOURS <= float(every_hours) <= 24 * 31:
            raise MonitorError(f"check every {MIN_HOURS} hours at least, and at most once a month")
        async with self.db.sessionmaker() as s:
            m = Monitor(
                title=(title or urlparse(url).hostname or url)[:200],
                url=url,
                every_hours=float(every_hours),
                watch_for=(watch_for or "").strip()[:200] or None,
                created_by=created_by[:64],
                next_check=datetime.now(UTC),
            )
            s.add(m)
            await s.commit()
            await audit.record(s, created_by, "monitor.created", m.id, {"url": url, "every_hours": every_hours})
            return m

    async def monitors(self) -> list[Monitor]:
        async with self.db.sessionmaker() as s:
            return list((await s.execute(select(Monitor).order_by(Monitor.created_at))).scalars().all())

    async def delete(self, monitor_id: str, actor: str = "owner") -> bool:
        async with self.db.sessionmaker() as s:
            m = await s.get(Monitor, monitor_id)
            if m is None:
                return False
            await s.delete(m)
            await s.commit()
            await audit.record(s, actor, "monitor.deleted", monitor_id, {"url": m.url})
            return True

    async def set_enabled(self, monitor_id: str, enabled: bool) -> Monitor | None:
        async with self.db.sessionmaker() as s:
            m = await s.get(Monitor, monitor_id)
            if m is None:
                return None
            m.enabled = enabled
            if enabled:
                m.next_check = datetime.now(UTC)
            await s.commit()
            return m

    async def tick(self, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        async with self.db.sessionmaker() as s:
            due = (
                (
                    await s.execute(
                        select(Monitor.id).where(Monitor.enabled.is_(True), Monitor.next_check <= now).limit(10)
                    )
                )
                .scalars()
                .all()
            )
        for mid in due:
            await self.check(mid, now)
        return len(due)

    async def check(self, monitor_id: str, now: datetime | None = None) -> str:
        """Check one page now. Returns ok | changed | found | first | error | missing."""
        now = now or datetime.now(UTC)
        async with self.db.sessionmaker() as s:
            m = await s.get(Monitor, monitor_id)
            if m is None:
                return "missing"
            m.next_check = now + timedelta(hours=m.every_hours)
            m.last_check = now
            await s.commit()
            url, title, watch, old, old_hash, was_found = (
                m.url,
                m.title,
                m.watch_for,
                m.content,
                m.content_hash,
                m.found,
            )
        try:
            text = await self.fetch(url)
        except MonitorError as e:
            await self._save(monitor_id, last_status="error", last_error=str(e)[:500])
            return "error"
        digest = hashlib.sha256(text.encode()).hexdigest()
        found = bool(watch) and watch.casefold() in text.casefold()
        if old_hash is None:
            await self._save(
                monitor_id, content=text, content_hash=digest, found=found, last_status="ok", last_error=None
            )
            if found:
                await self.notify("system", f"👁 {title}: “{watch}” staat op de pagina", url)
            return "first"
        status = "ok"
        if watch:
            if found and not was_found:
                status = "found"
                await self.notify(
                    "system", f"👁 {title}: “{watch}” staat nu op de pagina", _context(text, watch) + f"\n{url}"
                )
        elif digest != old_hash:
            added, removed = changes(old or "", text)
            if added or removed:
                status = "changed"
                body = "\n".join([*(f"+ {a}" for a in added), *(f"− {r}" for r in removed)]) + f"\n{url}"
                await self.notify("system", f"👁 {title} is veranderd", body[:1500])
        fields: dict[str, Any] = {
            "content": text,
            "content_hash": digest,
            "found": found,
            "last_status": status,
            "last_error": None,
        }
        if status in ("changed", "found"):
            async with self.db.sessionmaker() as s:
                m = await s.get(Monitor, monitor_id)
                changes_n = (m.changes if m else 0) + 1
            fields.update(changes=changes_n, last_change=now)
        await self._save(monitor_id, **fields)
        return status

    async def _save(self, monitor_id: str, **fields: Any) -> None:
        async with self.db.sessionmaker() as s:
            m = await s.get(Monitor, monitor_id)
            if m is None:
                return
            for k, v in fields.items():
                setattr(m, k, v)
            await s.commit()


def _context(text: str, word: str, width: int = 120) -> str:
    i = text.casefold().find(word.casefold())
    if i < 0:
        return ""
    return "…" + text[max(0, i - width // 2) : i + len(word) + width // 2].replace("\n", " ") + "…"
