"""Mail over IMAP with an app password (0.15.0, ADR 0012).

AURIX can read the owner's mailbox and put drafts in the mailbox's Drafts folder. It has no SMTP and no send
function at all: the owner opens a draft in Gmail (or any mail app) and sends it. Messages are read with
BODY.PEEK, so reading never marks them as read. Mail content reaches the model wrapped as untrusted data.

    python -m aurix.integrations.mail test      log in once and count unread messages
"""

from __future__ import annotations

import asyncio
import email
import html
import imaplib
import re
import ssl
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage, Message
from email.policy import default as default_policy
from email.utils import format_datetime, getaddresses, make_msgid, parseaddr, parsedate_to_datetime
from typing import Any

MAX_FETCH = 5 * 1024 * 1024  # never pull more than 5 MB of one message
MAX_TEXT = 12_000


class MailError(RuntimeError):
    pass


@dataclass
class MailSummary:
    uid: str
    sender: str
    subject: str
    date: str
    unread: bool
    snippet: str = ""
    account: str = ""


@dataclass
class MailFull:
    uid: str
    sender: str
    to: str
    cc: str
    subject: str
    date: str
    message_id: str
    text: str
    attachments: list[str] = field(default_factory=list)


def _html_to_text(raw: str) -> str:
    t = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", raw)
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r"\n\s*\n\s*\n+", "\n\n", t).strip()


def body_text(msg: Message) -> tuple[str, list[str]]:
    """Plain text of a message (text/plain preferred, else HTML stripped) and the attachment names."""
    plain: list[str] = []
    htmls: list[str] = []
    names: list[str] = []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.is_multipart():
            continue
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            names.append(str(name or "bijlage"))
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except (LookupError, ValueError):
            continue
        (plain if ctype == "text/plain" else htmls).append(text)
    text = "\n".join(plain).strip() or _html_to_text("\n".join(htmls))
    return text, names


def _decoded(msg: Message, header: str) -> str:
    value = msg.get(header)
    return str(value).strip() if value is not None else ""


def _date(msg: Message) -> str:
    try:
        return parsedate_to_datetime(_decoded(msg, "Date")).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, IndexError):
        return _decoded(msg, "Date")[:40]


def _parse(raw: bytes) -> Message:
    return email.message_from_bytes(raw, policy=default_policy)


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class MailClient:
    def __init__(
        self,
        user: str,
        password: str,
        host: str = "imap.gmail.com",
        port: int = 993,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.user, self.password, self.host, self.port = user, password, host, port
        # imaplib's own default does not verify the server certificate: always verify
        self.ssl_context = ssl_context or ssl.create_default_context()
        self._drafts: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.user and self.password and self.host)

    @property
    def gmail(self) -> bool:
        return self.host.lower().endswith("gmail.com")

    # ------------------------------------------------------------ connection

    def _connect(self) -> imaplib.IMAP4:
        if not self.configured:
            raise MailError("mail is not connected (AURIX_MAIL_USER and AURIX_MAIL_PASSWORD in .env)")
        try:
            conn = imaplib.IMAP4_SSL(self.host, self.port, ssl_context=self.ssl_context, timeout=30)
        except ssl.SSLCertVerificationError as e:
            raise MailError(f"the certificate of {self.host} could not be verified: not connecting") from e
        except OSError as e:
            raise MailError(f"the mail server {self.host} is not reachable ({type(e).__name__})") from e
        try:
            conn.login(self.user, self.password)
        except imaplib.IMAP4.error as e:
            raise MailError(
                "logging in to the mailbox failed: check AURIX_MAIL_USER and the app password (not your normal "
                "password; Google: myaccount.google.com -> Security -> App passwords)"
            ) from e
        return conn

    def _run(self, fn):
        conn = self._connect()
        try:
            return fn(conn)
        except imaplib.IMAP4.error as e:
            raise MailError(f"the mail server refused: {str(e)[:200]}") from e
        except OSError as e:
            raise MailError(f"the connection to the mail server broke ({type(e).__name__})") from e
        finally:
            try:
                conn.logout()
            except (imaplib.IMAP4.error, OSError):
                pass

    async def call(self, fn, *args):
        return await asyncio.to_thread(self._run, lambda c: fn(c, *args))

    # ------------------------------------------------------------ reading

    def _uids(
        self, conn: imaplib.IMAP4, criteria: list[str], charset: str | None = None, literal: bytes | None = None
    ) -> list[bytes]:
        conn.select("INBOX", readonly=True)
        if literal is not None:
            conn.literal = literal  # sent with the next command only (the search text, any language)
        typ, data = conn.uid("SEARCH", *(["CHARSET", charset] if charset else []), *criteria)
        if typ != "OK":
            raise MailError("searching the mailbox failed")
        return (data[0] or b"").split()

    def _summaries(self, conn: imaplib.IMAP4, uids: list[bytes]) -> list[MailSummary]:
        out: list[MailSummary] = []
        for uid in reversed(uids):  # newest first
            typ, data = conn.uid("FETCH", uid, "(FLAGS BODY.PEEK[]<0.32768>)")
            if typ != "OK" or not data or not isinstance(data[0], tuple):
                continue
            meta, raw = data[0][0], data[0][1]
            msg = _parse(raw)
            text, _ = body_text(msg)
            out.append(
                MailSummary(
                    uid=uid.decode(),
                    sender=_decoded(msg, "From")[:200],
                    subject=_decoded(msg, "Subject")[:300] or "(geen onderwerp)",
                    date=_date(msg),
                    unread=b"\\Seen" not in meta,
                    snippet=" ".join(text.split())[:240],
                )
            )
        return out

    def _inbox(self, conn: imaplib.IMAP4, limit: int, unread_only: bool, days: int) -> list[MailSummary]:
        since = (datetime.now(UTC) - timedelta(days=days)).strftime("%d-%b-%Y")
        uids = self._uids(conn, ["SINCE", since, *(["UNSEEN"] if unread_only else [])])
        return self._summaries(conn, uids[-limit:])

    def _search(self, conn: imaplib.IMAP4, query: str, limit: int) -> list[MailSummary]:
        # Gmail's own search syntax: from:, subject:, after:2026/12/01, has:attachment …; elsewhere plain text
        key = "X-GM-RAW" if self.gmail else "TEXT"
        uids = self._uids(conn, [key], charset="UTF-8", literal=query.encode())
        return self._summaries(conn, uids[-limit:])

    def _read(self, conn: imaplib.IMAP4, uid: str) -> MailFull:
        if not uid.isdigit():
            raise MailError("a mail id is a number from mail_inbox or mail_search")
        conn.select("INBOX", readonly=True)
        typ, data = conn.uid("FETCH", uid, f"(BODY.PEEK[]<0.{MAX_FETCH}>)")
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            raise MailError(f"no mail with id {uid} in the inbox")
        msg = _parse(data[0][1])
        text, names = body_text(msg)
        return MailFull(
            uid=uid,
            sender=_decoded(msg, "From"),
            to=_decoded(msg, "To"),
            cc=_decoded(msg, "Cc"),
            subject=_decoded(msg, "Subject"),
            date=_date(msg),
            message_id=_decoded(msg, "Message-ID"),
            text=text[:MAX_TEXT] + ("\n[… rest niet getoond]" if len(text) > MAX_TEXT else ""),
            attachments=names,
        )

    def _unseen(self, conn: imaplib.IMAP4) -> int:
        return len(self._uids(conn, ["UNSEEN"]))

    async def inbox(self, limit: int = 15, unread_only: bool = False, days: int = 7) -> list[MailSummary]:
        return await self.call(self._inbox, max(1, min(limit, 40)), unread_only, max(1, min(days, 90)))

    async def search(self, query: str, limit: int = 15) -> list[MailSummary]:
        return await self.call(self._search, query, max(1, min(limit, 40)))

    async def read(self, uid: str) -> MailFull:
        return await self.call(self._read, str(uid))

    async def unseen(self) -> int:
        return await self.call(self._unseen)

    # ------------------------------------------------------------ drafts

    def _drafts_folder(self, conn: imaplib.IMAP4) -> str:
        if self._drafts:
            return self._drafts
        typ, data = conn.list()
        if typ == "OK":
            for line in data or []:
                text = line.decode(errors="replace") if isinstance(line, bytes) else str(line)
                if "\\Drafts" in text:
                    m = re.search(r'"([^"]+)"\s*$', text) or re.search(r"(\S+)\s*$", text)
                    if m:
                        self._drafts = m.group(1)
                        return self._drafts
        self._drafts = "[Gmail]/Drafts" if self.gmail else "Drafts"
        return self._drafts

    @staticmethod
    def build_draft(
        sender: str,
        to: list[str],
        subject: str,
        body: str,
        cc: list[str] | None = None,
        in_reply_to: str = "",
        references: str = "",
    ) -> EmailMessage:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        msg["Subject"] = subject
        msg["Date"] = format_datetime(datetime.now().astimezone())
        msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] if "@" in sender else None)
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
            msg["References"] = f"{references} {in_reply_to}".strip()
        msg["X-AURIX"] = "draft"
        msg.set_content(body)
        return msg

    def _draft(
        self, conn: imaplib.IMAP4, to: list[str], subject: str, body: str, cc: list[str], reply_uid: str
    ) -> dict[str, Any]:
        in_reply_to = references = ""
        if reply_uid:
            original = self._read(conn, reply_uid)
            conn.select("INBOX", readonly=True)
            typ, data = conn.uid("FETCH", reply_uid, "(BODY.PEEK[HEADER.FIELDS (REFERENCES REPLY-TO)])")
            head = _parse(data[0][1]) if typ == "OK" and data and isinstance(data[0], tuple) else EmailMessage()
            in_reply_to, references = original.message_id, _decoded(head, "References")
            if not to:
                to = [parseaddr(_decoded(head, "Reply-To") or original.sender)[1]]
            if not subject:
                subject = original.subject if original.subject.lower().startswith("re:") else f"Re: {original.subject}"
        to = [a for _, a in getaddresses(to) if "@" in a]
        if not to:
            raise MailError("a draft needs at least one valid address")
        msg = self.build_draft(self.user, to, subject or "(geen onderwerp)", body, cc, in_reply_to, references)
        folder = self._drafts_folder(conn)
        typ, data = conn.append(
            _quote(folder), "(\\Draft)", imaplib.Time2Internaldate(datetime.now().astimezone()), msg.as_bytes()
        )
        if typ != "OK":
            raise MailError(f"saving the draft failed: {data}")
        return {"folder": folder, "to": to, "subject": str(msg["Subject"])}

    async def draft(
        self, to: list[str], subject: str, body: str, cc: list[str] | None = None, reply_uid: str = ""
    ) -> dict[str, Any]:
        return await self.call(self._draft, to, subject, body, cc or [], reply_uid)


def _cli() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "test":
        from aurix.config import get_settings

        st = get_settings()
        client = MailClient(
            st.mail_user,
            st.mail_password.get_secret_value() if st.mail_password else "",
            st.mail_imap_host,
            st.mail_imap_port,
        )
        try:
            n = asyncio.run(client.unseen())
        except MailError as e:
            print("Niet gelukt: " + str(e))
            return 1
        print(f"Gelukt: AURIX kan je mailbox lezen ({n} ongelezen). Verzenden kan AURIX niet; concepten wel.")
        return 0
    print("usage: python -m aurix.integrations.mail test")
    return 2


if __name__ == "__main__":
    sys.exit(_cli())
