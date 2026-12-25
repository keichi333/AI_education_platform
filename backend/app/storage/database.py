import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite


class Database:
    """Share one instance across repositories, especially for :memory:."""

    def __init__(self, path: str, memory: aiosqlite.Connection | None = None):
        self.path = path
        self.memory = memory
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[aiosqlite.Connection]:
        if self.memory is not None:
            async with self._lock:
                yield self.memory
        else:
            async with connect_database(self.path) as conn:
                yield conn

    @asynccontextmanager
    async def write(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self.connection() as conn, short_transaction(conn):
            yield conn

    @asynccontextmanager
    async def read(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self.connection() as conn:
            await conn.execute("BEGIN")
            try:
                yield conn
            finally:
                await conn.rollback()


async def fetch_one(
    conn: aiosqlite.Connection, sql: str, *params
) -> aiosqlite.Row | None:
    async with conn.execute(sql, params) as cursor:
        return await cursor.fetchone()


@asynccontextmanager
async def connect_database(path: str | Path) -> AsyncIterator[aiosqlite.Connection]:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(path, isolation_level=None) as conn:
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA busy_timeout = 5000")
        if str(path) != ":memory:":
            await conn.execute("PRAGMA journal_mode = WAL")
            await conn.execute("PRAGMA synchronous = NORMAL")
        yield conn


@asynccontextmanager
async def short_transaction(
    conn: aiosqlite.Connection,
) -> AsyncIterator[aiosqlite.Connection]:
    """调用方独占连接。禁止在写事务内等待 LLM 或其他网络调用。"""
    await conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        await conn.commit()
    except BaseException:
        await conn.rollback()
        raise
