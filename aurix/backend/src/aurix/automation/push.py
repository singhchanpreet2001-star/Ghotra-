"""Web Push: notifications on the owner's phone or laptop, also when AURIX is not open (M5).

The browser (installed AURIX app on the phone, or a desktop browser) subscribes with the push service of
its maker (Apple, Google, Mozilla). AURIX signs each message with its own VAPID key (made on first start,
kept in the data folder) and encrypts the content for that browser (RFC 8291), so the push service only
relays ciphertext. On iPhone this needs iOS 16.4+, AURIX added to the home screen and an HTTPS address
(Tailscale gives one).
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from aurix.db import Database, Notification, PushSubscription

log = logging.getLogger("aurix.push")

KIND_ICON = {"approval": "◆", "reminder": "⏰", "task": "◎", "system": "✦"}


def load_or_create_key(path: Path) -> tuple[Any, str]:
    """The VAPID key pair: (Vapid object, public key as base64url for the browser)."""
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid02

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        v = Vapid02.from_file(str(path))
    else:
        v = Vapid02()
        v.generate_keys()
        v.save_key(str(path))
        try:
            path.chmod(0o600)
        except OSError:
            pass
    raw = v.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return v, base64.urlsafe_b64encode(raw).decode().rstrip("=")


def payload(n: Notification) -> dict[str, Any]:
    title = n.title if n.title[:1] in "◆⏰◎✦🔗👁🔎🗂✅" else f"{KIND_ICON.get(n.kind, '✦')} {n.title}"
    url = f"/?conversation={n.conversation_id}" if n.conversation_id else "/?open=planning"
    if n.kind == "approval":
        url = "/?open=approvals"
    return {"title": title[:120], "body": (n.body or "")[:300], "url": url, "tag": n.id, "kind": n.kind}


class PushService:
    def __init__(self, db: Database, key_file: Path, contact: str, enabled: bool = True, sender: Any = None) -> None:
        self.db = db
        self.key_file = key_file
        self.contact = contact
        self.enabled = enabled
        self._vapid: Any = None
        self.public_key: str | None = None
        self.error: str | None = None
        self._send = sender or self._webpush

    def start(self) -> None:
        if not self.enabled:
            return
        try:
            self._vapid, self.public_key = load_or_create_key(self.key_file)
        except Exception as e:  # push is optional; the rest of AURIX works without it
            self.error = f"{type(e).__name__}: {e}"
            log.warning("web push unavailable: %s", self.error)

    @property
    def ready(self) -> bool:
        return self.public_key is not None

    async def subscribe(self, sub: dict[str, Any], name: str, device_id: str | None) -> PushSubscription:
        endpoint = str(sub.get("endpoint", ""))
        keys = sub.get("keys") or {}
        if not endpoint.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
            raise ValueError("invalid push subscription")
        async with self.db.sessionmaker() as s:
            row = (
                await s.execute(select(PushSubscription).where(PushSubscription.endpoint == endpoint))
            ).scalar_one_or_none()
            if row is None:
                row = PushSubscription(endpoint=endpoint[:1000], keys={"p256dh": keys["p256dh"], "auth": keys["auth"]})
                s.add(row)
            row.name, row.device_id, row.failures = name[:100], device_id, 0
            await s.commit()
            await s.refresh(row)
            return row

    async def unsubscribe(self, endpoint: str | None = None, sub_id: str | None = None) -> bool:
        async with self.db.sessionmaker() as s:
            q = select(PushSubscription)
            q = q.where(PushSubscription.id == sub_id) if sub_id else q.where(PushSubscription.endpoint == endpoint)
            row = (await s.execute(q)).scalar_one_or_none()
            if row is None:
                return False
            await s.delete(row)
            await s.commit()
            return True

    async def subscriptions(self) -> list[PushSubscription]:
        async with self.db.sessionmaker() as s:
            return list((await s.execute(select(PushSubscription))).scalars().all())

    def _webpush(self, sub: PushSubscription, data: str) -> int:
        from pywebpush import WebPushException, webpush

        try:
            r = webpush(
                {"endpoint": sub.endpoint, "keys": sub.keys},
                data=data,
                vapid_private_key=self._vapid,
                vapid_claims={"sub": self.contact},
                ttl=24 * 3600,
                timeout=15,
            )
            return int(getattr(r, "status_code", 201))
        except WebPushException as e:
            return int(getattr(e.response, "status_code", 0) or 0)

    async def send(self, data: dict[str, Any], only: str | None = None) -> dict[str, int]:
        """Send to every subscription (or one). Gone subscriptions (404/410) are removed."""
        if not self.ready:
            return {"sent": 0, "failed": 0, "removed": 0}
        text = json.dumps(data, ensure_ascii=False)
        out = {"sent": 0, "failed": 0, "removed": 0}
        for sub in await self.subscriptions():
            if only and sub.id != only:
                continue
            code = await asyncio.to_thread(self._send, sub, text)
            async with self.db.sessionmaker() as s:
                row = await s.get(PushSubscription, sub.id)
                if row is None:
                    continue
                if 200 <= code < 300:
                    row.last_ok, row.failures = datetime.now(UTC), 0
                    out["sent"] += 1
                elif code in (404, 410) or row.failures >= 9:
                    await s.delete(row)
                    out["removed"] += 1
                else:
                    row.failures += 1
                    out["failed"] += 1
                await s.commit()
        return out

    async def on_notification(self, n: Notification) -> None:
        if self.ready:
            asyncio.create_task(self.send(payload(n)))
