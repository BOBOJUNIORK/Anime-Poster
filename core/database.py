"""
core/database.py
Une seule connexion aiosqlite en mode WAL, avec un verrou d'écriture.

SQLite suffit largement ici (quelques écritures par seconde au maximum). Une
connexion partagée évite les « database is locked » ; les écritures passent
par un verrou asyncio pour que les transactions à plusieurs requêtes restent
atomiques. Ne JAMAIS appeler execute() ou transaction() à l'intérieur d'un
bloc `async with db.transaction()` : le verrou n'est pas réentrant.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from core.migrations import apply_migrations


class Database:
    def __init__(self, path: str | Path):
        self._path = Path(path)
        self._conn: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Base non connectée : appelle connect() d'abord.")
        return self._conn

    async def connect(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.execute("PRAGMA foreign_keys=ON")
        await self._conn.execute("PRAGMA busy_timeout=5000")
        await apply_migrations(self._conn)

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @asynccontextmanager
    async def transaction(self):
        """Transaction d'écriture sérialisée : commit si tout va bien, rollback sinon."""
        async with self._write_lock:
            try:
                yield self.conn
                await self.conn.commit()
            except BaseException:
                await self.conn.rollback()
                raise

    async def fetchone(self, sql: str, params: tuple = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, params) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: tuple = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, params) as cur:
            return list(await cur.fetchall())

    async def execute(self, sql: str, params: tuple = ()) -> None:
        async with self.transaction() as conn:
            await conn.execute(sql, params)
