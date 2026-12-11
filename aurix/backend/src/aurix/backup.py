"""Backups of the AURIX database and workspace.

A backup is one zip file: the database (a consistent SQLite snapshot, or a `pg_dump` for PostgreSQL), every
workspace file, and a manifest. AURIX makes one automatically every `AURIX_BACKUP_INTERVAL_HOURS` and keeps the
newest `AURIX_BACKUP_KEEP`. Restoring is a command-line action while AURIX is stopped:

    python -m aurix.backup list
    python -m aurix.backup create
    python -m aurix.backup restore <file.zip> --yes

Restore first makes a safety backup of the current state, so a restore can itself be undone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import sqlite3
import subprocess  # noqa: S404 - only pg_dump, with fixed arguments
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from aurix import __version__
from aurix.config import Settings

log = logging.getLogger("aurix.backup")
PREFIX = "aurix-backup-"


class BackupError(Exception):
    pass


def sqlite_path(database_url: str) -> Path | None:
    if not database_url.startswith("sqlite") or ":memory:" in database_url or ":///" not in database_url:
        return None
    return Path(database_url.split(":///", 1)[1])


def _pg_dump(database_url: str, target: Path) -> None:
    exe = shutil.which("pg_dump")
    if exe is None:
        raise BackupError("PostgreSQL backups need the 'pg_dump' program on the PATH (it is not installed here)")
    url = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    proc = subprocess.run(  # noqa: S603 - fixed program, URL from the owner's own settings
        [exe, "--no-owner", "--format=plain", f"--file={target}", f"--dbname={url}"],
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        raise BackupError(f"pg_dump failed: {proc.stderr.strip()[:300]}")


def create_backup(settings: Settings, now: datetime | None = None) -> Path:
    now = now or datetime.now(UTC)
    out_dir = settings.backup_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{PREFIX}{now:%Y%m%d-%H%M%S}.zip"
    target = out_dir / name
    tmp = out_dir / (name + ".partial")
    manifest: dict[str, Any] = {"aurix_version": __version__, "created_at": now.isoformat(), "workspace_files": 0}
    with tempfile.TemporaryDirectory() as td:
        db_file = sqlite_path(settings.database_url)
        if db_file is not None:
            if not db_file.exists():
                raise BackupError(f"database file not found: {db_file}")
            snap = Path(td) / "aurix.db"
            src, dst = sqlite3.connect(db_file), sqlite3.connect(snap)
            try:
                src.backup(dst)  # consistent copy even while AURIX is writing
            finally:
                src.close()
                dst.close()
            manifest["database"] = "sqlite"
        else:
            snap = Path(td) / "aurix.sql"
            _pg_dump(settings.database_url, snap)
            manifest["database"] = "postgresql"
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.write(snap, snap.name)
            ws = settings.workspace_dir.resolve()
            skip = out_dir.resolve()
            if ws.is_dir():
                for f in sorted(ws.rglob("*")):
                    if f.is_file() and skip not in f.resolve().parents:
                        z.write(f, "workspace/" + f.relative_to(ws).as_posix())
                        manifest["workspace_files"] += 1
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
    tmp.replace(target)
    prune(out_dir, settings.backup_keep)
    return target


def list_backups(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f"{PREFIX}*.zip"), key=lambda p: p.name, reverse=True)


def prune(directory: Path, keep: int) -> list[Path]:
    removed = list_backups(directory)[max(keep, 1) :]
    for p in removed:
        p.unlink(missing_ok=True)
    return removed


def restore_backup(settings: Settings, archive: Path) -> Path:
    """Replace the database and workspace with the archive's. Run only while AURIX is stopped."""
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        manifest = json.loads(z.read("manifest.json")) if "manifest.json" in names else {}
        if manifest.get("database") != "sqlite" or "aurix.db" not in names:
            raise BackupError("only SQLite backups can be restored with this command (PostgreSQL: use psql)")
        db_file = sqlite_path(settings.database_url)
        if db_file is None:
            raise BackupError("the current AURIX_DATABASE_URL is not SQLite")
        safety = create_backup(settings) if db_file.exists() else None
        ws = settings.workspace_dir.resolve()
        with tempfile.TemporaryDirectory() as td:
            stage = Path(td)
            for n in names:
                if n != "aurix.db" and not n.startswith("workspace/"):
                    continue
                dest = (stage / n).resolve()
                if stage.resolve() not in dest.parents:  # zip-slip guard
                    raise BackupError(f"unsafe path in archive: {n}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
            db_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(stage / "aurix.db", db_file)
            if ws.exists():
                shutil.rmtree(ws)
            if (stage / "workspace").is_dir():
                shutil.copytree(stage / "workspace", ws)
            else:
                ws.mkdir(parents=True)
    return safety or archive


@dataclass
class BackupStatus:
    enabled: bool
    directory: str
    last_at: str | None = None
    last_error: str | None = None
    running: bool = False


class BackupScheduler:
    """Makes a backup when the newest one is older than the interval; checks every `check_seconds`."""

    def __init__(self, settings: Settings, on_event: Any = None, check_seconds: float = 3600) -> None:
        self.settings = settings
        self.on_event = on_event  # async callable(action, detail) for the audit log
        self.check_seconds = check_seconds
        self.status = BackupStatus(settings.backup_enabled, str(settings.backup_dir.resolve()))
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        newest = list_backups(settings.backup_dir)
        if newest:
            self.status.last_at = datetime.fromtimestamp(newest[0].stat().st_mtime, UTC).isoformat()

    def start(self) -> None:
        if self.settings.backup_enabled and self._task is None:
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def due(self, now: datetime | None = None) -> bool:
        newest = list_backups(self.settings.backup_dir)
        if not newest:
            return True
        age = (now or datetime.now(UTC)).timestamp() - newest[0].stat().st_mtime
        return age >= self.settings.backup_interval_hours * 3600

    async def run_now(self) -> Path:
        async with self._lock:
            self.status.running = True
            try:
                path = await asyncio.to_thread(create_backup, self.settings)
            except Exception as e:
                self.status.last_error = f"{type(e).__name__}: {e}"
                log.warning("backup failed: %s", self.status.last_error)
                if self.on_event:
                    await self.on_event("backup.failed", {"error": self.status.last_error})
                raise
            finally:
                self.status.running = False
            self.status.last_at, self.status.last_error = datetime.now(UTC).isoformat(), None
            if self.on_event:
                await self.on_event("backup.created", {"file": path.name, "bytes": path.stat().st_size})
            log.info("backup created: %s", path)
            return path

    async def _loop(self) -> None:
        while True:
            if self.due():
                try:
                    await self.run_now()
                except Exception:  # noqa: S110 - recorded in status and audit; try again next check
                    pass
            await asyncio.sleep(self.check_seconds)


def main(argv: list[str] | None = None) -> int:
    from aurix.config import get_settings

    args = sys.argv[1:] if argv is None else argv
    s = get_settings()
    if not args or args[0] not in ("list", "create", "restore"):
        print(__doc__)
        return 2
    if args[0] == "list":
        backups = list_backups(s.backup_dir)
        print(f"Backups in {s.backup_dir.resolve()}:" if backups else f"No backups in {s.backup_dir.resolve()}")
        for p in backups:
            print(f"  {p.name}  ({p.stat().st_size / 1e6:.1f} MB)")
        return 0
    if args[0] == "create":
        print(f"Backup created: {create_backup(s)}")
        return 0
    if len(args) < 2:
        print("Usage: python -m aurix.backup restore <file.zip> --yes")
        return 2
    archive = Path(args[1])
    if not archive.is_file():
        archive = s.backup_dir / args[1]
    if not archive.is_file():
        print(f"Not found: {args[1]}")
        return 1
    if "--yes" not in args:
        print("This replaces the current database and workspace with the backup.")
        print("Stop AURIX first (Ctrl+C), then run again with --yes.")
        return 2
    safety = restore_backup(s, archive)
    print(f"Restored {archive.name}.")
    if safety != archive:
        print(f"The previous state was saved first as {safety.name}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
