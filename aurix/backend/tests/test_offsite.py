"""M5: encrypted off-site backups with a test restore, and the health panel."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from aurix.backup import BackupError, BackupScheduler, copy_offsite, create_backup, list_offsite, restore_backup
from aurix.config import Settings
from aurix.security.vault import MAGIC, VaultError, decrypt_file, encrypt_file, new_key, parse_key
from tests.test_memory_semantic_backup import _facts, _seed


def test_vault_roundtrip_and_tampering(tmp_path: Path) -> None:
    key = new_key()
    assert len(parse_key(key)) == 32
    src = tmp_path / "plain.bin"
    data = bytes(range(256)) * 9000  # > 2 chunks
    src.write_bytes(data)
    enc, out = tmp_path / "x.aurix", tmp_path / "back.bin"
    encrypt_file(src, enc, key)
    blob = enc.read_bytes()
    assert blob.startswith(MAGIC) and data[:1000] not in blob
    decrypt_file(enc, out, key)
    assert out.read_bytes() == data

    with pytest.raises(VaultError, match="wrong"):
        decrypt_file(enc, out, new_key())
    enc.write_bytes(blob[: len(blob) - 1000])  # truncated: the last chunk is missing or damaged
    with pytest.raises(VaultError):
        decrypt_file(enc, out, key)
    enc.write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
    with pytest.raises(VaultError):
        decrypt_file(enc, out, key)
    with pytest.raises(VaultError):
        parse_key("too-short")


def test_offsite_copy_is_encrypted_checked_and_restorable(settings: Settings, tmp_path: Path) -> None:
    _seed(settings)
    settings.offsite_dir = tmp_path / "OneDrive" / "AURIX"
    local = create_backup(settings)
    with pytest.raises(BackupError, match="AURIX_BACKUP_KEY"):
        copy_offsite(settings, local)
    settings.backup_key = SecretStr(new_key())
    settings.offsite_keep = 2
    copy = copy_offsite(settings, local)
    assert copy.name == local.name + ".aurix" and b"Original fact" not in copy.read_bytes()

    (settings.workspace_dir / "reports/r.md").write_text("changed")
    restore_backup(settings, copy)  # decrypts with the key, checks, restores
    assert _facts(settings) == ["Original fact"]
    assert (settings.workspace_dir / "reports/r.md").read_text() == "report v1"

    settings.backup_key = SecretStr(new_key())
    with pytest.raises(BackupError, match="wrong AURIX_BACKUP_KEY"):
        restore_backup(settings, copy)


def test_scheduler_writes_offsite_and_reports_problems(settings: Settings, tmp_path: Path) -> None:
    _seed(settings)
    settings.offsite_dir = tmp_path / "Drive"
    settings.backup_key = SecretStr(new_key())
    events: list[tuple[str, dict]] = []

    async def on_event(action: str, detail: dict) -> None:
        events.append((action, detail))

    sched = BackupScheduler(settings, on_event)
    asyncio.run(sched.run_now())
    assert sched.status.offsite_at and not sched.status.offsite_error
    assert len(list_offsite(settings.offsite_dir)) == 1
    assert [a for a, _ in events] == ["backup.created", "backup.offsite"] and events[1][1]["verified"]

    settings.offsite_dir = tmp_path / "file-not-dir"
    settings.offsite_dir.write_text("x")
    asyncio.run(sched.run_now())  # local backup still made; off-site problem reported
    assert sched.status.offsite_error and events[-1][0] == "backup.offsite_failed"


def test_health_details_and_backup_api(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    h = client.get("/api/health/details").json()
    states = {c["id"]: c["state"] for c in h["checks"]}
    assert states["offsite"] == "warn" and h["uptime_hours"] >= 0 and h["disk_free_gb"] > 0
    b = client.get("/api/backups").json()
    assert b["offsite_configured"] is False and b["key_configured"] is False and b["offsite"] == []

    settings.offsite_dir = tmp_path / "OneDrive"
    settings.backup_key = SecretStr(new_key())
    client.app.state.backups.settings = settings  # type: ignore[attr-defined]
    assert client.post("/api/backups").status_code == 200
    b = client.get("/api/backups").json()
    assert b["offsite_configured"] and b["key_configured"] and len(b["offsite"]) == 1 and b["offsite_at"]
    assert settings.backup_key.get_secret_value() not in str(b)
    states = {c["id"]: c["state"] for c in client.get("/api/health/details").json()["checks"]}
    assert states["offsite"] == "ok"  # (automatic backups are off in tests, so "backup" warns)
