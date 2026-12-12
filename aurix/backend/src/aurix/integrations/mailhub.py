"""All of the owner's mailboxes behind one interface (0.16.0): Gmail/IMAP accounts and Outlook.

Message ids carry their mailbox: "1:57" is message 57 in the first mailbox, "o:AAMk…" an Outlook message. A list
or search covers every mailbox unless one is named; a reply draft goes to the mailbox the original came from.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

from aurix.integrations.mail import MailError, MailFull, MailSummary


class MailHub:
    def __init__(self, accounts: list[tuple[str, Any]]) -> None:
        self.accounts = [(k, c) for k, c in accounts if c is not None]

    @property
    def configured(self) -> bool:
        return any(c.configured for _, c in self.accounts)

    @property
    def user(self) -> str:
        return ", ".join(self.addresses())

    def addresses(self) -> list[str]:
        return [c.user or k for k, c in self.accounts if c.configured]

    def _pick(self, account: str | None) -> list[tuple[str, Any]]:
        live = [(k, c) for k, c in self.accounts if c.configured]
        if not account:
            return live
        a = account.strip().lower()
        chosen = [(k, c) for k, c in live if a in (k, (c.user or "").lower())]
        if not chosen:
            raise MailError(f"no connected mailbox {account!r}; connected: {', '.join(self.addresses()) or 'none'}")
        return chosen

    def _split(self, mid: str) -> tuple[str, Any, str]:
        key, sep, uid = str(mid).partition(":")
        if not sep:
            live = [(k, c) for k, c in self.accounts if c.configured]
            if len(live) == 1:  # old-style id with a single mailbox
                return live[0][0], live[0][1], str(mid)
            raise MailError("a mail id looks like '1:57' or 'o:…' (from mail_inbox or mail_search)")
        for k, c in self.accounts:
            if k == key and c.configured:
                return k, c, uid
        raise MailError(f"mailbox {key!r} of this id is not connected")

    async def _gather(self, account: str | None, call) -> list[MailSummary]:
        chosen = self._pick(account)
        results = await asyncio.gather(*(call(c) for _, c in chosen), return_exceptions=True)
        out: list[MailSummary] = []
        errors: list[str] = []
        for (k, c), res in zip(chosen, results, strict=True):
            if isinstance(res, BaseException):
                errors.append(f"{c.user or k}: {res}")
                continue
            out += [replace(m, uid=f"{k}:{m.uid}", account=c.user or k) for m in res]
        if errors and not out:
            raise MailError("; ".join(errors))
        out.sort(key=lambda m: m.date, reverse=True)
        if errors:
            out.append(
                MailSummary("-", "AURIX", "Niet alle mailboxen konden gelezen worden", "", False, "; ".join(errors))
            )
        return out

    async def inbox(self, limit: int = 15, unread_only: bool = False, days: int = 7, account: str | None = None):
        return await self._gather(account, lambda c: c.inbox(limit, unread_only, days))

    async def search(self, query: str, limit: int = 15, account: str | None = None):
        return await self._gather(account, lambda c: c.search(query, limit))

    async def read(self, mid: str) -> MailFull:
        k, c, uid = self._split(mid)
        m = await c.read(uid)
        return replace(m, uid=f"{k}:{uid}")

    async def unseen(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for _, c in self._pick(None):
            out[c.user] = await c.unseen()
        return out

    async def draft(
        self,
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        reply_uid: str = "",
        account: str | None = None,
    ) -> dict[str, Any]:
        if reply_uid:
            k, c, uid = self._split(reply_uid)
            r = await c.draft(to, subject, body, cc, uid)
        else:
            chosen = self._pick(account)
            k, c = chosen[0]
            r = await c.draft(to, subject, body, cc, "")
        return {**r, "account": c.user or k}
