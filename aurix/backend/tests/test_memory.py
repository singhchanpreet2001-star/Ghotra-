from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from aurix.db import Database
from aurix.memory.service import MemoryService


@pytest.fixture
async def svc(tmp_path: Path):
    db = Database(f"sqlite+aiosqlite:///{tmp_path}/m.db")
    await db.create_all()
    async with db.sessionmaker() as s:
        yield MemoryService(s)
    await db.dispose()


async def test_add_search_correct_delete(svc: MemoryService) -> None:
    a = await svc.add("assumption", "Owner probably prefers trains over planes", confidence=0.6)
    await svc.add("fact", "The transport company is based in Belgium")
    hits = await svc.search("which country is the company based in?")
    assert hits and "Belgium" in hits[0].content

    new = await svc.correct(a.id, "Owner prefers planes for trips over 800 km")
    assert new.kind == "fact" and new.supersedes_id == a.id
    assert (await svc.get(a.id)).status == "outdated"
    active = [i.id for i in await svc.list()]
    assert new.id in active and a.id not in active
    assert a.id in [i.id for i in await svc.list(include_outdated=True)]

    assert await svc.delete(new.id)
    assert await svc.get(new.id) is None
    assert not await svc.delete(new.id)


async def test_temporary_memory_expires(svc: MemoryService) -> None:
    with pytest.raises(ValueError):
        await svc.add("temporary", "no expiry given")
    past = await svc.add("temporary", "Meeting room code changed", expires_at=datetime.now(UTC) - timedelta(hours=1))
    future = await svc.add("temporary", "Parcel arrives Friday", expires_at=datetime.now(UTC) + timedelta(days=1))
    ids = [i.id for i in await svc.list()]
    assert future.id in ids and past.id not in ids
    assert "Parcel" in await svc.context_block("when does the parcel arrive")
    assert "Meeting room" not in await svc.context_block("meeting room code")


@pytest.mark.parametrize(
    "secret",
    [
        "my password: hunter2",
        "api_key=sk-ant-abcdefghijklmnopqrstu",
        "IBAN BE68 5390 0754 7034",
        "wachtwoord = geheim123",
    ],
)
async def test_refuses_to_store_secrets(svc: MemoryService, secret: str) -> None:
    with pytest.raises(ValueError):
        await svc.add("fact", secret)


async def test_context_marks_assumptions(svc: MemoryService) -> None:
    await svc.add("assumption", "Owner likely wants reports in Dutch", confidence=0.5)
    block = await svc.context_block("reports")
    assert "unconfirmed" in block and "50%" in block
