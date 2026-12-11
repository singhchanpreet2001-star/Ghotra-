"""M2 part 2: semantic memory search and backups."""

from __future__ import annotations

import asyncio
import json
import os
import zipfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from aurix.backup import BackupScheduler, create_backup, list_backups, main, prune, restore_backup
from aurix.config import Settings
from aurix.db import Database
from aurix.main import create_app
from aurix.memory.embeddings import EmbeddingService, normalize
from aurix.memory.service import MemoryService

from .conftest import TOKEN, ScriptedProvider

# A toy embedder: each concept group is one dimension, so "mama" and "mother" land on the same axis.
CONCEPTS = [
    {"mother", "mama", "mom", "moeder", "ਮਾਤਾ", "birthday", "jarig", "verjaardag"},
    {"truck", "trucks", "vrachtwagens", "vrachtwagen"},
    {"database", "postgresql"},
]


class ToyEmbedder:
    model_name = "toy-v1"

    def __init__(self) -> None:
        self.calls: list[tuple[int, str]] = []

    def embed(self, texts: Sequence[str], kind: str) -> list[list[float]]:
        self.calls.append((len(texts), kind))
        out = []
        for t in texts:
            words = {w.strip(".,?!'").lower() for w in t.split()}
            out.append(normalize([1.0 if words & c else 0.0 for c in CONCEPTS] + [0.1]))
        return out


async def _db(tmp_path: Path) -> Database:
    db = Database(f"sqlite+aiosqlite:///{tmp_path}/m.db")
    await db.create_all()
    return db


async def test_semantic_search_finds_by_meaning(tmp_path: Path) -> None:
    db = await _db(tmp_path)
    emb = EmbeddingService("toy-v1", tmp_path, embedder=ToyEmbedder())
    async with db.sessionmaker() as s:
        svc = MemoryService(s, emb, min_similarity=0.5)
        await svc.add("fact", "My mother's birthday is 14 March.")
        await svc.add("fact", "We have three vrachtwagens.")
        await svc.add("decision", "We use PostgreSQL as the database.")
        hits = await svc.search_scored("wanneer is mama jarig")
        assert [i.content for i, _ in hits] == ["My mother's birthday is 14 March."]
        # keywords still count, and add to the score
        hits = await svc.search_scored("database")
        assert hits[0][0].content.startswith("We use PostgreSQL") and hits[0][1] > 1.0
        assert await svc.search("quantum physics") == []
    await db.dispose()


async def test_keyword_fallback_and_backfill(tmp_path: Path) -> None:
    db = await _db(tmp_path)
    async with db.sessionmaker() as s:
        plain = MemoryService(s)  # no embeddings: keyword search only
        await plain.add("fact", "My mother's birthday is 14 March.")
        assert await plain.search("wanneer is mama jarig") == []
        assert len(await plain.search("birthday")) == 1

        toy = ToyEmbedder()
        svc = MemoryService(s, EmbeddingService("toy-v1", tmp_path, embedder=toy), min_similarity=0.5)
        assert await svc.search("wanneer is mama jarig") == []  # not indexed yet
        assert await svc.backfill() == 1
        assert await svc.backfill() == 0  # idempotent
        assert len(await svc.search("wanneer is mama jarig")) == 1
        item = (await plain.list())[0]
        assert item.embedding_model == "toy-v1" and len(item.embedding) == 4
        # a correction is embedded too
        new = await svc.correct(item.id, "My mother's birthday is 15 March.")
        assert new.embedding_model == "toy-v1"
        assert [i.id for i in await svc.search("mama verjaardag")] == [new.id]  # the outdated one is excluded
    await db.dispose()


async def test_embedding_service_reports_missing_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    real_import = builtins.__import__

    def no_fastembed(name: str, *a, **k):
        if name == "fastembed":
            raise ImportError("no fastembed")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_fastembed)
    emb = EmbeddingService("any", tmp_path)
    assert emb.state == "loading"
    emb.start()
    await emb.wait_ready()
    assert emb.state == "unavailable" and "semantic" in emb.detail and not emb.ready
    assert await emb.embed(["x"], "query") is None
    assert EmbeddingService("any", tmp_path, enabled=False).state == "off"


def test_status_shows_memory_mode(client: TestClient) -> None:
    st = client.get("/api/status").json()
    assert st["semantic_memory"]["state"] == "off"
    assert "keyword search" in st["subsystems"]["memory"]


def test_api_uses_semantic_memory(settings: Settings, provider: ScriptedProvider) -> None:
    emb = EmbeddingService("toy-v1", settings.workspace_dir, embedder=ToyEmbedder())
    app = create_app(settings, provider=provider, embeddings=emb)
    with TestClient(app) as c:
        c.headers.update({"Authorization": f"Bearer {TOKEN}"})
        c.post("/api/memory", json={"kind": "fact", "content": "My mother's birthday is 14 March."})
        assert c.get("/api/memory", params={"q": "wanneer is mama jarig"}).json()[0]["content"].startswith("My")
        provider.reply("Op 14 maart.")
        c.post("/api/chat", json={"message": "Wanneer is mama jarig?"})
        context = provider.requests[0].messages[1]["content"][0]["text"]
        assert "14 March" in context
        assert c.get("/api/status").json()["semantic_memory"]["state"] == "ready"


@pytest.mark.skipif(
    not os.environ.get("AURIX_TEST_EMBEDDING_CACHE"), reason="set AURIX_TEST_EMBEDDING_CACHE to a dir with the model"
)
async def test_real_multilingual_model(tmp_path: Path) -> None:
    """With the real model: Dutch, English, Gurmukhi and Romanized Punjabi queries find the right memory."""
    db = await _db(tmp_path)
    emb = EmbeddingService(Settings(_env_file=None).embedding_model, Path(os.environ["AURIX_TEST_EMBEDDING_CACHE"]))
    emb.start()
    await emb.wait_ready()
    assert emb.ready, emb.detail
    async with db.sessionmaker() as s:
        svc = MemoryService(s, emb, min_similarity=Settings(_env_file=None).memory_min_similarity)
        for text in [
            "De eigenaar heeft een transportbedrijf in België met drie vrachtwagens.",
            "ਮੇਰੀ ਮਾਤਾ ਜੀ ਦਾ ਜਨਮਦਿਨ 14 ਮਾਰਚ ਨੂੰ ਹੈ।",
            "Allergisch voor pinda's.",
            "The owner prefers research reports in English.",
        ]:
            await svc.add("fact", text)
        for query, expected in [
            ("Hoeveel trucks heb ik?", "vrachtwagens"),
            ("when is my mother's birthday", "ਜਨਮਦਿਨ"),
            ("mammi da birthday kadon aa", "ਜਨਮਦਿਨ"),
            ("nut allergy", "pinda"),
            ("in welke taal wil ik rapporten", "reports"),
        ]:
            hits = await svc.search(query, limit=1)
            assert hits and expected in hits[0].content, query
        assert await svc.search("wat is de hoofdstad van Frankrijk") == []
    await db.dispose()


# ------------------------------------------------------------------ backups


def _seed(settings: Settings) -> None:
    async def go() -> None:
        db = Database(settings.database_url)
        await db.create_all()
        async with db.sessionmaker() as s:
            await MemoryService(s).add("fact", "Original fact")
        await db.dispose()

    asyncio.run(go())
    (settings.workspace_dir / "reports").mkdir(parents=True, exist_ok=True)
    (settings.workspace_dir / "reports/r.md").write_text("report v1")


def _facts(settings: Settings) -> list[str]:
    async def go() -> list[str]:
        db = Database(settings.database_url)
        async with db.sessionmaker() as s:
            items = await MemoryService(s).list()
        await db.dispose()
        return [i.content for i in items]

    return asyncio.run(go())


def test_backup_create_restore_and_prune(settings: Settings) -> None:
    _seed(settings)
    path = create_backup(settings, now=datetime(2026, 12, 11, 20, 0, tzinfo=UTC))
    assert path.name == "aurix-backup-20261211-200000.zip"
    with zipfile.ZipFile(path) as z:
        assert set(z.namelist()) == {"aurix.db", "workspace/reports/r.md", "manifest.json"}
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["database"] == "sqlite" and manifest["workspace_files"] == 1

    # change everything, then restore
    async def change() -> None:
        db = Database(settings.database_url)
        async with db.sessionmaker() as s:
            await MemoryService(s).add("fact", "Added after the backup")
        await db.dispose()

    asyncio.run(change())
    (settings.workspace_dir / "reports/r.md").write_text("report v2")
    (settings.workspace_dir / "new.txt").write_text("new")
    safety = restore_backup(settings, path)
    assert _facts(settings) == ["Original fact"]
    assert (settings.workspace_dir / "reports/r.md").read_text() == "report v1"
    assert not (settings.workspace_dir / "new.txt").exists()
    with zipfile.ZipFile(safety) as z:  # the pre-restore state was kept
        assert z.read("workspace/new.txt") == b"new"

    for i in range(10):
        create_backup(settings, now=datetime(2026, 12, 1 + i, tzinfo=UTC))
    assert len(list_backups(settings.backup_dir)) == settings.backup_keep
    assert prune(settings.backup_dir, 2) and len(list_backups(settings.backup_dir)) == 2


def test_restore_rejects_unsafe_archives(settings: Settings, tmp_path: Path) -> None:
    _seed(settings)
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("manifest.json", json.dumps({"database": "sqlite"}))
        z.writestr("aurix.db", b"")
        z.writestr("workspace/../../escape.txt", "x")
    with pytest.raises(Exception, match="unsafe path"):
        restore_backup(settings, evil)
    assert not (tmp_path.parent / "escape.txt").exists()


def test_backup_cli(settings: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _seed(settings)
    monkeypatch.setattr("aurix.config.get_settings", lambda: settings)
    assert main(["create"]) == 0 and "Backup created" in capsys.readouterr().out
    assert main(["list"]) == 0 and "aurix-backup-" in capsys.readouterr().out
    name = list_backups(settings.backup_dir)[0].name
    assert main(["restore", name]) == 2 and "Stop AURIX first" in capsys.readouterr().out
    assert main(["restore", name, "--yes"]) == 0 and "Restored" in capsys.readouterr().out


async def test_scheduler_makes_backup_when_due(settings: Settings) -> None:
    settings.backup_enabled = True
    db = Database(settings.database_url)
    await db.create_all()
    await db.dispose()
    events: list[str] = []

    async def record(action: str, detail: dict) -> None:
        events.append(action)

    sched = BackupScheduler(settings, record, check_seconds=0.05)
    assert sched.due()
    sched.start()
    for _ in range(100):
        if list_backups(settings.backup_dir):
            break
        await asyncio.sleep(0.02)
    await sched.stop()
    assert len(list_backups(settings.backup_dir)) == 1 and events == ["backup.created"]
    assert not sched.due() and sched.status.last_at


def test_backup_api(client: TestClient, settings: Settings) -> None:
    assert client.get("/api/backups").json()["backups"] == []
    made = client.post("/api/backups").json()
    assert made["name"].startswith("aurix-backup-")
    listing = client.get("/api/backups").json()
    assert [b["name"] for b in listing["backups"]] == [made["name"]] and listing["last_error"] is None
    assert "backup.created" in [e["action"] for e in client.get("/api/audit").json()["events"]]
