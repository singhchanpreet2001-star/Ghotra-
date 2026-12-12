"""Owner authentication (milestone M1: single owner, bearer token).

Only the SHA-256 digest of the token is configured on the server. Since M5 a sign-in also creates a
per-device session token (aurix.security.devices), accepted here as well; the owner token keeps working.

Generate a token:  python -m aurix.security.auth new-token
Check the setup:   python -m aurix.security.auth check   (run in the folder that holds .env)
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import re
import secrets
import sys
from pathlib import Path

from fastapi import Depends, HTTPException, Request, status

from aurix.config import Settings, get_settings


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_digest(value: str) -> str:
    """Tolerate copy-paste noise around the configured digest: spaces, quotes, line breaks."""
    return re.sub(r"[\s\"']", "", value or "").lower()


def verify_token(token: str, expected_sha256: str) -> bool:
    expected = normalize_digest(expected_sha256)
    token = (token or "").strip()
    if not expected or not token:
        return False
    return hmac.compare_digest(hash_token(token), expected)


async def require_owner(request: Request, settings: Settings = Depends(get_settings)) -> str:
    if not settings.owner_token_sha256:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Owner token not configured. Set AURIX_OWNER_TOKEN_SHA256 (see README).",
        )
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    request.state.device_id = None
    if scheme.lower() == "bearer" and verify_token(token, settings.owner_token_sha256):
        return "owner"
    devices = getattr(request.app.state, "devices", None)
    if scheme.lower() == "bearer" and devices is not None:
        device_id = await devices.check(token)
        if device_id:
            request.state.device_id = device_id
            return "owner"
    raise HTTPException(
        status.HTTP_401_UNAUTHORIZED, "Invalid or missing token", headers={"WWW-Authenticate": "Bearer"}
    )


def check_setup() -> int:
    """Explain, without printing any secret, whether .env and the owner token line up."""
    env = Path(".env")
    print(f"Map: {Path.cwd()}")
    if not env.is_file():
        others = [p.name for p in Path.cwd().glob(".env*")]
        print("FOUT: geen bestand '.env' in deze map." + (f" Wel gevonden: {others}" if others else ""))
        print("      Ga naar de map aurix\\backend en maak .env daar aan (of hernoem .env.txt naar .env).")
        return 1
    settings = Settings()
    digest = normalize_digest(settings.owner_token_sha256)
    if not digest:
        print("FOUT: .env bevat geen regel AURIX_OWNER_TOKEN_SHA256=... (controleer de spelling).")
        return 1
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        print(f"FOUT: de hash in .env is {len(digest)} tekens; hij moet 64 tekens zijn (0-9 en a-f).")
        print("      Waarschijnlijk is hij niet volledig gekopieerd. Maak een nieuw token met 'new-token'.")
        return 1
    print("OK:   .env gevonden en de hash heeft het juiste formaat.")
    key = settings.anthropic_api_key.get_secret_value().strip() if settings.anthropic_api_key else ""
    if not key:
        print("LET OP: ANTHROPIC_API_KEY ontbreekt in .env (inloggen werkt wel, praten met AURIX nog niet).")
    elif not key.startswith("sk-ant-"):
        print("LET OP: ANTHROPIC_API_KEY begint niet met 'sk-ant-'; controleer de sleutel.")
    else:
        print("OK:   ANTHROPIC_API_KEY is ingevuld.")
    token = getpass.getpass("Plak je owner token en druk op Enter (je ziet niets verschijnen): ")
    if verify_token(token, digest):
        print("OK:   dit token past bij de hash in .env. Hiermee kun je inloggen.")
        return 0
    if normalize_digest(token) == digest:
        print("FOUT: je plakte de hash. Bij het inloggen hoort het token (de kortere code).")
    else:
        print("FOUT: dit token past niet bij de hash in .env. Maak een nieuw token met 'new-token'")
        print("      en zet de nieuwe hash in .env.")
    return 1


def save_line(env_path: Path, name: str, value: str) -> None:
    """Write NAME=value into .env, replacing an existing line and keeping everything else."""
    lines = env_path.read_text(encoding="utf-8-sig").splitlines() if env_path.exists() else []
    line = f"{name}={value}"
    for i, current in enumerate(lines):
        if current.strip().startswith(f"{name}="):
            lines[i] = line
            break
    else:
        lines.insert(0, line)
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def save_digest(env_path: Path, digest: str) -> None:
    """Write AURIX_OWNER_TOKEN_SHA256 into .env, replacing an existing line and keeping everything else."""
    save_line(env_path, "AURIX_OWNER_TOKEN_SHA256", digest)


def _cli() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "check":
        sys.exit(check_setup())
    if len(sys.argv) >= 2 and sys.argv[1] == "new-token":
        token = secrets.token_urlsafe(32)
        if "--save" in sys.argv[2:]:
            save_digest(Path(".env"), hash_token(token))
            print(f"De hash is opgeslagen in {Path('.env').resolve()}.")
            print("Je nieuwe owner token (hiermee log je in; bewaar het nu, het wordt niet nog eens getoond):")
            print()
            print("    " + token)
            print()
            print("Start AURIX daarna (opnieuw) met: aurix-server")
            return
        print("Owner token (give to your client; shown once):", token)
        print("Put this in .env:  AURIX_OWNER_TOKEN_SHA256=" + hash_token(token))
        print("Or run 'python -m aurix.security.auth new-token --save' to write it into .env for you.")
    else:
        print("usage: python -m aurix.security.auth new-token [--save] | check")


if __name__ == "__main__":
    _cli()
