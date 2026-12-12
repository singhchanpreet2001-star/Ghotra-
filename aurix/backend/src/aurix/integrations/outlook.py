"""Outlook / Microsoft 365 mail through Microsoft Graph (0.16.0, ADR 0012).

Microsoft no longer accepts app passwords for Outlook mail, so this uses a sign-in with a code ("device code"):
`python -m aurix.integrations.outlook login` shows a code, the owner signs in at microsoft.com/devicelogin, and
AURIX keeps a refresh token in ./data/outlook_token.json (only on this laptop).

AURIX asks only for Mail.ReadWrite (read, write drafts), User.Read and offline_access — never Mail.Send. So even
the token itself cannot send mail. Same interface as MailClient: inbox, search, read, draft, unseen.

    python -m aurix.integrations.outlook login     sign in once
    python -m aurix.integrations.outlook test      count unread mail
    python -m aurix.integrations.outlook logout    forget the sign-in
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from aurix.integrations.mail import MailError, MailFull, MailSummary, _html_to_text

AUTHORITY = "https://login.microsoftonline.com/common/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPES = "offline_access User.Read Mail.ReadWrite"  # deliberately no Mail.Send
MAX_TEXT = 12_000


def _addr(x: dict[str, Any] | None) -> str:
    e = (x or {}).get("emailAddress") or {}
    name, address = e.get("name") or "", e.get("address") or ""
    return f"{name} <{address}>" if name and name != address else address


def _when(s: str | None) -> str:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(s or "")[:16]


class OutlookClient:
    def __init__(self, client_id: str, token_file: Path, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.client_id = client_id
        self.token_file = token_file
        self.transport = transport
        self._access: tuple[str, float] | None = None
        self._lock = asyncio.Lock()
        self.user = ""
        tok = self._load()
        self.user = tok.get("user", "") if tok else ""

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.token_file.exists())

    # ------------------------------------------------------------ tokens

    def _load(self) -> dict[str, Any] | None:
        try:
            return json.loads(self.token_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _save(self, data: dict[str, Any]) -> None:
        self.token_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.token_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.token_file)

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=30, transport=self.transport)

    async def _token(self) -> str:
        async with self._lock:
            if self._access and self._access[1] > time.time() + 60:
                return self._access[0]
            tok = self._load()
            if not self.client_id or not tok or not tok.get("refresh_token"):
                raise MailError("Outlook is not connected: run 'python -m aurix.integrations.outlook login'")
            async with self._http() as http:
                r = await http.post(
                    f"{AUTHORITY}/token",
                    data={
                        "client_id": self.client_id,
                        "grant_type": "refresh_token",
                        "refresh_token": tok["refresh_token"],
                        "scope": SCOPES,
                    },
                )
            if r.status_code != 200:
                raise MailError("the Outlook sign-in expired or was revoked: sign in again with 'outlook login'")
            data = r.json()
            tok["refresh_token"] = data.get("refresh_token", tok["refresh_token"])  # Microsoft rotates it
            self._save(tok)
            self._access = (data["access_token"], time.time() + float(data.get("expires_in", 3600)))
            return self._access[0]

    async def _graph(self, method: str, path: str, **kw) -> Any:
        token = await self._token()
        headers = {"Authorization": f"Bearer {token}", **kw.pop("headers", {})}
        async with self._http() as http:
            try:
                r = await http.request(method, f"{GRAPH}{path}", headers=headers, **kw)
            except httpx.HTTPError as e:
                raise MailError(f"Microsoft Graph is not reachable ({type(e).__name__})") from e
        if r.status_code == 404:
            raise MailError("that Outlook message does not exist (any more)")
        if r.status_code >= 400:
            msg = ""
            try:
                msg = r.json().get("error", {}).get("message", "")
            except ValueError:
                pass
            raise MailError(f"Outlook refused (HTTP {r.status_code}) {msg[:160]}".strip())
        return r.json() if r.content else {}

    # ------------------------------------------------------------ device-code sign-in (CLI)

    async def login(self, show) -> str:
        async with self._http() as http:
            r = await http.post(f"{AUTHORITY}/devicecode", data={"client_id": self.client_id, "scope": SCOPES})
            if r.status_code != 200:
                raise MailError(f"Microsoft refused the sign-in request: {r.text[:300]}")
            dc = r.json()
            show(dc["verification_uri"], dc["user_code"])
            deadline = time.time() + float(dc.get("expires_in", 900))
            interval = float(dc.get("interval", 5))
            while time.time() < deadline:
                await asyncio.sleep(interval)
                t = await http.post(
                    f"{AUTHORITY}/token",
                    data={
                        "client_id": self.client_id,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                        "device_code": dc["device_code"],
                    },
                )
                data = t.json()
                if t.status_code == 200:
                    self._access = (data["access_token"], time.time() + float(data.get("expires_in", 3600)))
                    self._save({"refresh_token": data["refresh_token"]})
                    me = await self._graph("GET", "/me?$select=mail,userPrincipalName")
                    self.user = me.get("mail") or me.get("userPrincipalName") or ""
                    self._save({"refresh_token": self._load()["refresh_token"], "user": self.user})
                    return self.user
                err = data.get("error")
                if err == "slow_down":
                    interval += 5
                elif err != "authorization_pending":
                    raise MailError(f"sign-in stopped: {data.get('error_description', err)[:200]}")
        raise MailError("the code expired before you signed in; run login again")

    # ------------------------------------------------------------ mail

    _SUMMARY = "id,subject,from,receivedDateTime,isRead,bodyPreview"

    def _summary(self, m: dict[str, Any]) -> MailSummary:
        return MailSummary(
            uid=m["id"],
            sender=_addr(m.get("from"))[:200],
            subject=(m.get("subject") or "(geen onderwerp)")[:300],
            date=_when(m.get("receivedDateTime")),
            unread=not m.get("isRead", True),
            snippet=" ".join(str(m.get("bodyPreview") or "").split())[:240],
        )

    async def inbox(self, limit: int = 15, unread_only: bool = False, days: int = 7) -> list[MailSummary]:
        since = (datetime.now(UTC) - timedelta(days=max(1, min(days, 90)))).strftime("%Y-%m-%dT%H:%M:%SZ")
        flt = f"receivedDateTime ge {since}" + (" and isRead eq false" if unread_only else "")
        data = await self._graph(
            "GET",
            "/me/mailFolders/inbox/messages",
            params={
                "$top": str(max(1, min(limit, 40))),
                "$select": self._SUMMARY,
                "$filter": flt,
                "$orderby": "receivedDateTime desc",
            },
        )
        return [self._summary(m) for m in data.get("value", [])]

    async def search(self, query: str, limit: int = 15) -> list[MailSummary]:
        q = query.replace('"', "")
        data = await self._graph(
            "GET",
            "/me/messages",
            params={"$search": f'"{q}"', "$top": str(max(1, min(limit, 40))), "$select": self._SUMMARY},
        )
        return [self._summary(m) for m in data.get("value", [])]

    async def read(self, uid: str) -> MailFull:
        m = await self._graph(
            "GET",
            f"/me/messages/{uid}",
            params={
                "$select": "subject,from,toRecipients,ccRecipients,receivedDateTime,body,internetMessageId,"
                "hasAttachments"
            },
            headers={"Prefer": 'outlook.body-content-type="text"'},
        )
        body = m.get("body") or {}
        text = str(body.get("content") or "")
        if body.get("contentType") == "html":
            text = _html_to_text(text)
        names: list[str] = []
        if m.get("hasAttachments"):
            att = await self._graph("GET", f"/me/messages/{uid}/attachments", params={"$select": "name"})
            names = [a.get("name") or "bijlage" for a in att.get("value", [])]
        return MailFull(
            uid=uid,
            sender=_addr(m.get("from")),
            to=", ".join(_addr(x) for x in m.get("toRecipients") or []),
            cc=", ".join(_addr(x) for x in m.get("ccRecipients") or []),
            subject=m.get("subject") or "",
            date=_when(m.get("receivedDateTime")),
            message_id=m.get("internetMessageId") or "",
            text=text[:MAX_TEXT] + ("\n[… rest niet getoond]" if len(text) > MAX_TEXT else ""),
            attachments=names,
        )

    async def unseen(self) -> int:
        data = await self._graph("GET", "/me/mailFolders/inbox", params={"$select": "unreadItemCount"})
        return int(data.get("unreadItemCount", 0))

    async def draft(
        self, to: list[str], subject: str, body: str, cc: list[str] | None = None, reply_uid: str = ""
    ) -> dict[str, Any]:
        """A draft in the Drafts folder; Graph's createReply threads it under the original. Never sent."""
        recipients = [{"emailAddress": {"address": a}} for a in to if "@" in a]
        if reply_uid:
            d = await self._graph("POST", f"/me/messages/{reply_uid}/createReply", json={"comment": body})
            patch: dict[str, Any] = {}
            if recipients:
                patch["toRecipients"] = recipients
            if cc:
                patch["ccRecipients"] = [{"emailAddress": {"address": a}} for a in cc if "@" in a]
            if subject:
                patch["subject"] = subject
            if patch:
                d = await self._graph("PATCH", f"/me/messages/{d['id']}", json=patch)
        else:
            if not recipients:
                raise MailError("a draft needs at least one valid address")
            d = await self._graph(
                "POST",
                "/me/messages",
                json={
                    "subject": subject or "(geen onderwerp)",
                    "body": {"contentType": "Text", "content": body},
                    "toRecipients": recipients,
                    "ccRecipients": [{"emailAddress": {"address": a}} for a in (cc or []) if "@" in a],
                },
            )
        return {
            "folder": "Concepten (Outlook)",
            "to": [_addr(x) for x in d.get("toRecipients") or []] or to,
            "subject": d.get("subject") or subject,
        }


def _cli() -> int:
    from aurix.config import get_settings

    st = get_settings()
    cmd = sys.argv[1] if len(sys.argv) >= 2 else ""
    client = OutlookClient(st.outlook_client_id, st.outlook_token_file)
    if cmd in ("login", "test") and not st.outlook_client_id:
        print("Zet eerst AURIX_OUTLOOK_CLIENT_ID in .env (zie de handleiding: Outlook koppelen).")
        return 1
    if cmd == "login":

        def show(url: str, code: str) -> None:
            print(f"1. Open {url} in je browser")
            print(f"2. Typ deze code: {code}")
            print("3. Log in met je Outlook-adres en klik op Accepteren. AURIX vraagt alleen: mail lezen en concepten")
            print("   schrijven. Verzenden kan AURIX niet.")
            print("Wachten tot je ingelogd bent…")

        try:
            user = asyncio.run(client.login(show))
        except MailError as e:
            print("Niet gelukt: " + str(e))
            return 1
        print(f"Gelukt: AURIX is gekoppeld met {user}. Herstart aurix-server.")
        return 0
    if cmd == "test":
        try:
            n = asyncio.run(client.unseen())
        except MailError as e:
            print("Niet gelukt: " + str(e))
            return 1
        print(f"Gelukt: AURIX kan je Outlook lezen ({n} ongelezen in je inbox).")
        return 0
    if cmd == "logout":
        st.outlook_token_file.unlink(missing_ok=True)
        print("AURIX is losgekoppeld van Outlook. Trek de toegang ook in op account.microsoft.com -> Privacy ->")
        print("Apps en services (of bij je werkaccount: myapps.microsoft.com).")
        return 0
    print("usage: python -m aurix.integrations.outlook login | test | logout")
    return 2


if __name__ == "__main__":
    sys.exit(_cli())
