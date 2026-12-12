"""Encryption of off-site backups (M5).

Backups that leave the laptop (a OneDrive / Google Drive folder, a USB disk) are encrypted with a random
256-bit key that only the owner has: `AURIX_BACKUP_KEY` in `.env`, and a copy in their password manager.
Without the key nobody can read the backup, also not the cloud provider; and without the key the owner
cannot restore it either, so it must be kept somewhere safe besides the laptop.

Format (`.aurix`): magic `AURIXENC1`, 8-byte random nonce prefix, then chunks of at most 1 MiB, each
sealed with AES-256-GCM (nonce = prefix + chunk number, associated data = magic + chunk number + last flag),
so a chunk cannot be dropped, reordered or truncated without the decryption failing.

    python -m aurix.security.vault new-key --save     make a key and write it into .env
"""

from __future__ import annotations

import base64
import os
import secrets
import struct
import sys
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"AURIXENC1"
CHUNK = 1024 * 1024
TAG = 16


class VaultError(Exception):
    pass


def new_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


def parse_key(value: str) -> bytes:
    v = (value or "").strip().strip("\"'")
    try:
        raw = base64.urlsafe_b64decode(v + "=" * (-len(v) % 4))
    except ValueError as e:
        raise VaultError("AURIX_BACKUP_KEY is not a valid key") from e
    if len(raw) != 32:
        raise VaultError(
            "AURIX_BACKUP_KEY must be a 32-byte key (make one with: python -m aurix.security.vault new-key)"
        )
    return raw


def _aad(index: int, last: bool) -> bytes:
    return MAGIC + struct.pack(">I?", index, last)


def encrypt_file(src: Path, dst: Path, key: str) -> None:
    aes = AESGCM(parse_key(key))
    prefix = os.urandom(8)
    tmp = dst.with_name(dst.name + ".partial")
    with open(src, "rb") as f, open(tmp, "wb") as out:
        out.write(MAGIC + prefix)
        index = 0
        chunk = f.read(CHUNK)
        while True:
            nxt = f.read(CHUNK)
            last = not nxt
            out.write(aes.encrypt(prefix + struct.pack(">I", index), chunk, _aad(index, last)))
            if last:
                break
            chunk, index = nxt, index + 1
    tmp.replace(dst)


def decrypt_file(src: Path, dst: Path, key: str) -> None:
    aes = AESGCM(parse_key(key))
    with open(src, "rb") as f, open(dst, "wb") as out:
        head = f.read(len(MAGIC) + 8)
        if not head.startswith(MAGIC):
            raise VaultError(f"{src.name} is not an encrypted AURIX backup")
        prefix = head[len(MAGIC) :]
        index = 0
        block = f.read(CHUNK + TAG)
        while True:
            if not block:
                raise VaultError("the backup is cut off (incomplete file)")
            nxt = f.read(CHUNK + TAG)
            last = not nxt
            try:
                out.write(aes.decrypt(prefix + struct.pack(">I", index), block, _aad(index, last)))
            except InvalidTag as e:
                raise VaultError("wrong AURIX_BACKUP_KEY, or the file is damaged") from e
            if last:
                return
            block, index = nxt, index + 1


def _cli() -> int:
    if len(sys.argv) >= 2 and sys.argv[1] == "new-key":
        from aurix.security.auth import save_line

        env = Path(".env")
        text = env.read_text(encoding="utf-8-sig") if env.exists() else ""
        if "AURIX_BACKUP_KEY=" in text and "--force" not in sys.argv:
            print("Er staat al een AURIX_BACKUP_KEY in .env. Een nieuwe sleutel maakt oude back-ups onleesbaar")
            print("als je de oude sleutel niet bewaard hebt. Toch doorgaan? Voeg --force toe.")
            return 1
        key = new_key()
        if "--save" in sys.argv:
            save_line(env, "AURIX_BACKUP_KEY", key)
            print(f"De sleutel is opgeslagen in {env.resolve()}.")
        else:
            print("Zet dit in .env:  AURIX_BACKUP_KEY=" + key)
        print()
        print("BELANGRIJK: bewaar deze sleutel ook in je wachtwoordbeheerder (of op papier, op een veilige plek).")
        print("Zonder sleutel kan niemand de back-ups lezen, ook jij niet. Plak hem nooit in een chat.")
        print()
        print("    " + key)
        print()
        return 0
    print("usage: python -m aurix.security.vault new-key [--save] [--force]")
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
