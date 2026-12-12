"""Per-device sessions and passkeys (M5).

Signing in with the owner token (or a passkey) creates a *device*: a random session token for that browser
or phone, of which only the SHA-256 hash is stored. Each device can be signed out on its own (lost phone),
without changing the owner token. The owner token itself keeps working for scripts and as the way back in.

Passkeys (WebAuthn) let the owner sign in with the phone's or laptop's fingerprint/face/PIN instead of
typing the token. A passkey belongs to the web address it was made on (the "RP ID": `localhost`, or the
Tailscale name `laptop.tailnet.ts.net`), so make one on each address you use. Only public keys are stored.
When the owner has a passkey for the address in use, Level-3 approvals also need it (second factor).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from aurix.db import Database, Device, Passkey
from aurix.security import audit

CHALLENGE_TTL = 300.0
PAIR_TTL = 300.0
PAIR_TRIES = 5
TOUCH_EVERY = timedelta(minutes=5)


class DeviceError(ValueError):
    pass


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt


def device_to_dict(d: Device, current: str | None = None) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "method": d.method,
        "user_agent": d.user_agent,
        "created_at": _aware(d.created_at),
        "last_seen": _aware(d.last_seen),
        "current": d.id == current,
    }


def passkey_to_dict(p: Passkey) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "rp_id": p.rp_id,
        "created_at": _aware(p.created_at),
        "last_used": _aware(p.last_used),
    }


@dataclass
class _Challenge:
    value: bytes
    rp_id: str
    purpose: str  # register | login | confirm:<approval id>
    expires: float


class DeviceService:
    def __init__(self, db: Database, rp_name: str = "AURIX") -> None:
        self.db = db
        self.rp_name = rp_name
        self._cache: dict[str, tuple[str, datetime]] = {}  # token hash -> (device id, last touch)
        self._challenges: dict[str, _Challenge] = {}
        self._pair: tuple[str, float, int] | None = None  # (code hash, expires, wrong tries left)

    # ---------------------------------------------------------------- sessions

    async def create(self, name: str, user_agent: str = "", method: str = "token") -> tuple[Device, str]:
        token = secrets.token_urlsafe(32)
        async with self.db.sessionmaker() as s:
            d = Device(
                name=(name.strip() or "Onbekend toestel")[:100],
                token_sha256=_hash(token),
                method=method,
                user_agent=user_agent[:300],
                last_seen=datetime.now(UTC),
            )
            s.add(d)
            await s.commit()
            await audit.record(s, "owner", "device.signin", d.id, {"name": d.name, "method": method})
            await s.refresh(d)
        return d, token

    async def check(self, token: str) -> str | None:
        """Device id of a valid session token, else None. Cheap: cached, last_seen written every few minutes."""
        if not token:
            return None
        h = _hash(token)
        now = datetime.now(UTC)
        hit = self._cache.get(h)
        if hit and now - hit[1] < TOUCH_EVERY:
            return hit[0]
        async with self.db.sessionmaker() as s:
            d = (await s.execute(select(Device).where(Device.token_sha256 == h))).scalar_one_or_none()
            if d is None or d.revoked_at is not None or not hmac.compare_digest(d.token_sha256, h):
                self._cache.pop(h, None)
                return None
            d.last_seen = now
            await s.commit()
            self._cache[h] = (d.id, now)
            return d.id

    # ---------------------------------------------------------------- pairing code

    def new_pairing_code(self) -> tuple[str, float]:
        """A 6-digit code to sign in a new device (phone) from a device that is already signed in.
        Valid 5 minutes, used once, invalid after 5 wrong tries; a new code replaces the old one."""
        code = f"{secrets.randbelow(1_000_000):06d}"
        self._pair = (_hash(code), time.monotonic() + PAIR_TTL, PAIR_TRIES)
        return code, PAIR_TTL

    def use_pairing_code(self, code: str) -> bool:
        p = self._pair
        code = "".join(ch for ch in code if ch.isdigit())
        if p is None or time.monotonic() > p[1]:
            self._pair = None
            return False
        if hmac.compare_digest(p[0], _hash(code)):
            self._pair = None
            return True
        self._pair = (p[0], p[1], p[2] - 1) if p[2] > 1 else None
        return False

    async def devices(self) -> list[Device]:
        async with self.db.sessionmaker() as s:
            q = select(Device).where(Device.revoked_at.is_(None)).order_by(Device.last_seen.desc())
            return list((await s.execute(q)).scalars().all())

    async def revoke(self, device_id: str) -> bool:
        async with self.db.sessionmaker() as s:
            d = await s.get(Device, device_id)
            if d is None or d.revoked_at is not None:
                return False
            d.revoked_at = datetime.now(UTC)
            await s.commit()
            await audit.record(s, "owner", "device.signout", device_id, {"name": d.name})
        self._cache = {h: v for h, v in self._cache.items() if v[0] != device_id}
        return True

    # ---------------------------------------------------------------- passkeys

    def _challenge(self, rp_id: str, purpose: str) -> tuple[str, bytes]:
        now = time.monotonic()
        self._challenges = {k: c for k, c in self._challenges.items() if c.expires > now}
        cid, value = secrets.token_urlsafe(16), secrets.token_bytes(32)
        self._challenges[cid] = _Challenge(value, rp_id, purpose, now + CHALLENGE_TTL)
        return cid, value

    def _take(self, challenge_id: str, purpose: str) -> _Challenge:
        c = self._challenges.pop(challenge_id, None)
        if c is None or c.expires < time.monotonic() or c.purpose != purpose:
            raise DeviceError("de passkey-vraag is verlopen; probeer opnieuw")
        return c

    async def passkeys(self, rp_id: str | None = None) -> list[Passkey]:
        async with self.db.sessionmaker() as s:
            q = select(Passkey).order_by(Passkey.created_at)
            if rp_id:
                q = q.where(Passkey.rp_id == rp_id)
            return list((await s.execute(q)).scalars().all())

    async def register_options(self, rp_id: str) -> dict[str, Any]:
        from webauthn import generate_registration_options, options_to_json
        from webauthn.helpers import base64url_to_bytes
        from webauthn.helpers.structs import (
            AuthenticatorSelectionCriteria,
            PublicKeyCredentialDescriptor,
            ResidentKeyRequirement,
            UserVerificationRequirement,
        )

        cid, challenge = self._challenge(rp_id, "register")
        existing = [
            PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.credential_id)) for p in await self.passkeys(rp_id)
        ]
        opts = generate_registration_options(
            rp_id=rp_id,
            rp_name=self.rp_name,
            user_name="owner",
            user_id=b"aurix-owner",
            user_display_name="AURIX eigenaar",
            challenge=challenge,
            exclude_credentials=existing,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.PREFERRED,
                user_verification=UserVerificationRequirement.REQUIRED,
            ),
        )
        import json

        return {"challenge_id": cid, "options": json.loads(options_to_json(opts))}

    async def register_verify(self, challenge_id: str, credential: dict[str, Any], origin: str, name: str) -> Passkey:
        from webauthn import verify_registration_response
        from webauthn.helpers import bytes_to_base64url

        c = self._take(challenge_id, "register")
        try:
            v = verify_registration_response(
                credential=credential,
                expected_challenge=c.value,
                expected_rp_id=c.rp_id,
                expected_origin=origin,
                require_user_verification=True,
            )
        except Exception as e:
            raise DeviceError(f"passkey niet aanvaard: {e}") from e
        async with self.db.sessionmaker() as s:
            p = Passkey(
                name=(name.strip() or "Passkey")[:100],
                credential_id=bytes_to_base64url(v.credential_id),
                public_key=bytes_to_base64url(v.credential_public_key),
                sign_count=v.sign_count,
                rp_id=c.rp_id,
                transports=list(credential.get("response", {}).get("transports") or []),
            )
            s.add(p)
            await s.commit()
            await audit.record(s, "owner", "passkey.add", p.id, {"name": p.name, "rp_id": p.rp_id})
            await s.refresh(p)
            return p

    async def assertion_options(self, rp_id: str, purpose: str) -> dict[str, Any]:
        import json

        from webauthn import generate_authentication_options, options_to_json
        from webauthn.helpers import base64url_to_bytes
        from webauthn.helpers.structs import PublicKeyCredentialDescriptor, UserVerificationRequirement

        keys = await self.passkeys(rp_id)
        if not keys:
            raise DeviceError("er is nog geen passkey voor dit adres")
        cid, challenge = self._challenge(rp_id, purpose)
        opts = generate_authentication_options(
            rp_id=rp_id,
            challenge=challenge,
            allow_credentials=[PublicKeyCredentialDescriptor(id=base64url_to_bytes(p.credential_id)) for p in keys],
            user_verification=UserVerificationRequirement.REQUIRED,
        )
        return {"challenge_id": cid, "options": json.loads(options_to_json(opts))}

    async def assertion_verify(
        self, challenge_id: str, credential: dict[str, Any], origin: str, purpose: str
    ) -> Passkey:
        from webauthn import verify_authentication_response
        from webauthn.helpers import base64url_to_bytes

        c = self._take(challenge_id, purpose)
        async with self.db.sessionmaker() as s:
            p = (
                await s.execute(select(Passkey).where(Passkey.credential_id == str(credential.get("id", ""))))
            ).scalar_one_or_none()
            if p is None or p.rp_id != c.rp_id:
                raise DeviceError("onbekende passkey")
            try:
                v = verify_authentication_response(
                    credential=credential,
                    expected_challenge=c.value,
                    expected_rp_id=c.rp_id,
                    expected_origin=origin,
                    credential_public_key=base64url_to_bytes(p.public_key),
                    credential_current_sign_count=p.sign_count,
                    require_user_verification=True,
                )
            except Exception as e:
                raise DeviceError(f"passkey niet aanvaard: {e}") from e
            p.sign_count, p.last_used = v.new_sign_count, datetime.now(UTC)
            await s.commit()
            await s.refresh(p)
            return p

    async def delete_passkey(self, passkey_id: str) -> bool:
        async with self.db.sessionmaker() as s:
            p = await s.get(Passkey, passkey_id)
            if p is None:
                return False
            await s.delete(p)
            await s.commit()
            await audit.record(s, "owner", "passkey.delete", passkey_id, {"name": p.name})
            return True
