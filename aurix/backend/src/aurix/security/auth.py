"""Owner authentication (milestone M1: single owner, bearer token).

Only the SHA-256 digest of the token is configured on the server. Multi-device sessions, roles and
WebAuthn/passkeys are planned for M5 (see ROADMAP.md).

Generate a token:  python -m aurix.security.auth new-token
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sys

from fastapi import Depends, HTTPException, Request, status

from aurix.config import Settings, get_settings


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify_token(token: str, expected_sha256: str) -> bool:
    if not expected_sha256 or not token:
        return False
    return hmac.compare_digest(hash_token(token), expected_sha256.lower())


async def require_owner(request: Request, settings: Settings = Depends(get_settings)) -> str:
    if not settings.owner_token_sha256:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Owner token not configured. Set AURIX_OWNER_TOKEN_SHA256 (see README).",
        )
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not verify_token(token.strip(), settings.owner_token_sha256):
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Invalid or missing token", headers={"WWW-Authenticate": "Bearer"}
        )
    return "owner"


def _cli() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "new-token":
        token = secrets.token_urlsafe(32)
        print("Owner token (give to your client; shown once):", token)
        print("Put this in .env:  AURIX_OWNER_TOKEN_SHA256=" + hash_token(token))
    else:
        print("usage: python -m aurix.security.auth new-token")


if __name__ == "__main__":
    _cli()
