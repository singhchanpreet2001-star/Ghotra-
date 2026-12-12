"""M5: per-device sessions, passkeys (with a software authenticator), Level-3 second factor, Web Push."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import time

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from tests.conftest import TOKEN, ScriptedProvider

ORIGIN = "http://localhost:5173"


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class SoftAuthenticator:
    """Just enough of a platform authenticator (P-256, attestation 'none') to exercise the server."""

    def __init__(self, rp_id: str = "localhost") -> None:
        self.rp_id = rp_id
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.count = 0

    def _client_data(self, kind: str, challenge: str, origin: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()

    def create(self, options: dict, origin: str = ORIGIN) -> dict:
        nums = self.key.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")}
        attested = bytes(16) + struct.pack(">H", len(self.cred_id)) + self.cred_id + cbor2.dumps(cose)
        auth_data = hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x45]) + struct.pack(">I", 0) + attested
        cd = self._client_data("webauthn.create", options["challenge"], origin)
        att = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": b64u(self.cred_id),
            "rawId": b64u(self.cred_id),
            "type": "public-key",
            "response": {"clientDataJSON": b64u(cd), "attestationObject": b64u(att), "transports": ["internal"]},
        }

    def get(self, options: dict, origin: str = ORIGIN) -> dict:
        self.count += 1
        auth_data = hashlib.sha256(self.rp_id.encode()).digest() + bytes([0x05]) + struct.pack(">I", self.count)
        cd = self._client_data("webauthn.get", options["challenge"], origin)
        sig = self.key.sign(auth_data + hashlib.sha256(cd).digest(), ec.ECDSA(hashes.SHA256()))
        return {
            "id": b64u(self.cred_id),
            "rawId": b64u(self.cred_id),
            "type": "public-key",
            "response": {"clientDataJSON": b64u(cd), "authenticatorData": b64u(auth_data), "signature": b64u(sig)},
        }


def test_device_sessions_can_be_signed_out(client: TestClient) -> None:
    anon = {"Authorization": ""}
    assert client.post("/api/auth/login", json={"token": "wrong"}, headers=anon).status_code == 401
    r = client.post("/api/auth/login", json={"token": TOKEN, "device_name": "iPhone"}, headers=anon).json()
    phone = {"Authorization": f"Bearer {r['session_token']}"}
    assert r["session_token"] != TOKEN and r["device"]["name"] == "iPhone"
    assert client.get("/api/status", headers=phone).status_code == 200
    laptop_token = client.post("/api/auth/login", json={"token": TOKEN, "device_name": "Laptop"}, headers=anon).json()
    laptop = {"Authorization": f"Bearer {laptop_token['session_token']}"}
    listed = client.get("/api/devices", headers=laptop).json()
    names = {d["name"]: d for d in listed["devices"]}
    assert set(names) == {"iPhone", "Laptop"} and names["Laptop"]["current"] and not names["iPhone"]["current"]

    assert client.delete(f"/api/devices/{names['iPhone']['id']}", headers=laptop).status_code == 200
    assert client.get("/api/status", headers=phone).status_code == 401  # lost phone: signed out
    assert client.post("/api/auth/logout", headers=laptop).json() == {"ok": True}
    assert client.get("/api/status", headers=laptop).status_code == 401
    assert client.get("/api/status").status_code == 200  # the owner token itself still works
    actions = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert "auth.failed" in actions and "device.signin" in actions and "device.signout" in actions


def test_login_failures_are_rate_limited(client: TestClient) -> None:
    from aurix.api import routes

    routes._login_failures.clear()
    for _ in range(10):
        client.post("/api/auth/login", json={"token": "nope"}, headers={"Authorization": ""})
    assert client.post("/api/auth/login", json={"token": TOKEN}, headers={"Authorization": ""}).status_code == 429
    routes._login_failures.clear()


def test_passkey_register_and_sign_in(client: TestClient) -> None:
    o = {"Origin": ORIGIN}
    assert client.get("/api/auth/passkey/available", headers=o).json() == {"available": False, "rp_id": "localhost"}
    auth = SoftAuthenticator()
    opts = client.post("/api/passkeys/options", headers=o).json()
    assert opts["options"]["rp"]["id"] == "localhost"
    cred = auth.create(opts["options"])
    p = client.post(
        "/api/passkeys",
        json={"challenge_id": opts["challenge_id"], "credential": cred, "name": "iPhone Face ID"},
        headers=o,
    )
    assert p.status_code == 200 and p.json()["rp_id"] == "localhost"
    # the same challenge cannot be used twice
    again = client.post("/api/passkeys", json={"challenge_id": opts["challenge_id"], "credential": cred}, headers=o)
    assert again.status_code == 400

    anon = {"Origin": ORIGIN, "Authorization": ""}
    assert client.get("/api/auth/passkey/available", headers=anon).json()["available"]
    lo = client.post("/api/auth/passkey/login/options", headers=anon).json()
    r = client.post(
        "/api/auth/passkey/login",
        json={"challenge_id": lo["challenge_id"], "credential": auth.get(lo["options"]), "device_name": "iPhone"},
        headers=anon,
    ).json()
    assert r["device"]["method"] == "passkey"
    assert client.get("/api/status", headers={"Authorization": f"Bearer {r['session_token']}"}).status_code == 200

    # a passkey from another key pair, or for another site, is refused
    lo = client.post("/api/auth/passkey/login/options", headers=anon).json()
    fake = SoftAuthenticator()
    fake.cred_id = auth.cred_id
    bad = client.post(
        "/api/auth/passkey/login",
        json={"challenge_id": lo["challenge_id"], "credential": fake.get(lo["options"])},
        headers=anon,
    )
    assert bad.status_code == 401
    lo = client.post("/api/auth/passkey/login/options", headers=anon).json()
    phish = client.post(
        "/api/auth/passkey/login",
        json={"challenge_id": lo["challenge_id"], "credential": auth.get(lo["options"], origin="https://evil.example")},
        headers=anon,
    )
    assert phish.status_code == 401


def test_level3_needs_the_passkey_when_one_exists(client: TestClient, provider: ScriptedProvider) -> None:
    from aurix.security.permissions import PermissionLevel
    from aurix.tools.base import Tool

    async def wipe(inp: dict, ctx: object) -> str:
        return "wiped"

    client.app.state.tools.register(  # type: ignore[attr-defined]
        Tool(
            "wipe_all",
            "Wipe everything (test).",
            {"type": "object", "properties": {}, "additionalProperties": False},
            PermissionLevel.EXPLICIT_AUTHORIZATION,
            wipe,
        )
    )
    o = {"Origin": ORIGIN}
    auth = SoftAuthenticator()
    opts = client.post("/api/passkeys/options", headers=o).json()
    client.post(
        "/api/passkeys",
        json={"challenge_id": opts["challenge_id"], "credential": auth.create(opts["options"])},
        headers=o,
    )

    provider.tool_call("wipe_all", {}).reply("Done.")
    appr = client.post("/api/chat", json={"message": "wipe"}, headers=o).json()["approvals"][0]
    body = {"approve": True, "confirmation": "AUTHORIZE wipe_all"}
    r = client.post(f"/api/approvals/{appr['id']}/decision", json=body, headers=o)
    assert r.status_code == 428
    po = client.post(f"/api/approvals/{appr['id']}/passkey-options", headers=o).json()
    proof = {"challenge_id": po["challenge_id"], "credential": auth.get(po["options"])}
    r = client.post(f"/api/approvals/{appr['id']}/decision", json={**body, "passkey": proof}, headers=o)
    assert r.status_code == 200 and r.json()["reply"] == "Done."


def test_web_push_subscription_and_delivery(client: TestClient) -> None:
    push = client.app.state.push  # type: ignore[attr-defined]
    assert push.ready and len(unb64u(push.public_key)) == 65
    sent: list[tuple[str, dict]] = []
    codes = {"https://push.example/a": 201, "https://push.example/gone": 410}

    def fake(sub, data: str) -> int:
        sent.append((sub.endpoint, json.loads(data)))
        return codes[sub.endpoint]

    push._send = fake
    keys = {"p256dh": b64u(os.urandom(65)), "auth": b64u(os.urandom(16))}
    assert (
        client.post(
            "/api/push/subscribe", json={"subscription": {"endpoint": "http://insecure", "keys": keys}}
        ).status_code
        == 400
    )
    for ep in codes:
        assert (
            client.post(
                "/api/push/subscribe", json={"subscription": {"endpoint": ep, "keys": keys}, "name": "gsm"}
            ).status_code
            == 200
        )
    assert client.post("/api/push/test").json() == {"sent": 1, "failed": 0, "removed": 1}
    assert len(client.get("/api/devices").json()["push"]["subscriptions"]) == 1

    sent.clear()  # every new notification is pushed: here one from a webhook, raised inside the server
    h = client.post("/api/webhooks", json={"title": "Deurbel", "action": "notify"}).json()
    client.post(h["path"], json={"door": "voordeur"}, headers={"X-AURIX-Secret": h["secret"]})
    for _ in range(250):
        if sent:
            break
        time.sleep(0.02)
    assert sent and sent[0][1]["title"].endswith("Deurbel")
    assert "voordeur" in sent[0][1]["body"] and sent[0][1]["url"] == "/?open=planning"


def test_pairing_code_signs_in_a_phone_once(client: TestClient) -> None:
    from aurix.api import routes

    routes._login_failures.clear()
    anon = {"Authorization": ""}
    assert client.post("/api/auth/pair", json={"code": "123456"}, headers=anon).status_code == 401  # none issued
    code = client.post("/api/devices/pair").json()["code"]
    assert len(code) == 6 and code.isdigit()
    r = client.post("/api/auth/pair", json={"code": f"{code[:3]} {code[3:]}", "device_name": "iPhone"}, headers=anon)
    assert r.status_code == 200 and r.json()["device"]["method"] == "pairing"
    assert (
        client.get("/api/status", headers={"Authorization": f"Bearer {r.json()['session_token']}"}).status_code == 200
    )
    assert client.post("/api/auth/pair", json={"code": code}, headers=anon).status_code == 401  # used once

    code = client.post("/api/devices/pair").json()["code"]
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    for _ in range(5):
        assert client.post("/api/auth/pair", json={"code": wrong}, headers=anon).status_code == 401
    assert client.post("/api/auth/pair", json={"code": code}, headers=anon).status_code == 401  # burnt after 5 tries
    routes._login_failures.clear()
    actions = [e["action"] for e in client.get("/api/audit").json()["events"]]
    assert "device.pairing_code" in actions
