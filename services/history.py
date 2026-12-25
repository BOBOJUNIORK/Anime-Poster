"""
services/history.py
Historique des publications : anti-doublon, « publiés récemment » et stats du
panneau admin.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from core.database import Database

_DAY = 86400.0


@dataclass(slots=True)
class Publication:
    id: int
    user_id: int
    chat_id: int
    kind: str
    video_id: str
    title: str
    quality: str
    encoding: str
    created_at: float


def _row(r) -> Publication:
    return Publication(
        id=int(r["id"]), user_id=int(r["user_id"]), chat_id=int(r["chat_id"]), kind=r["kind"],
        video_id=r["video_id"], title=r["title"], quality=r["quality"], encoding=r["encoding"],
        created_at=float(r["created_at"]),
    )


async def record_publication(
    db: Database, *, user_id: int, chat_id: int, kind: str, video_id: str,
    title: str = "", quality: str = "", encoding: str = "",
) -> int:
    async with db.transaction() as conn:
        cur = await conn.execute(
            "INSERT INTO publications (user_id, chat_id, kind, video_id, title, quality, encoding, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, chat_id, kind, video_id, title, quality, encoding, time.time()),
        )
        return int(cur.lastrowid)


async def find_publication(db: Database, video_id: str, chat_id: int) -> Publication | None:
    """Dernière publication de cette vidéo dans ce canal (avertissement de doublon)."""
    row = await db.fetchone(
        "SELECT * FROM publications WHERE video_id = ? AND chat_id = ? ORDER BY created_at DESC LIMIT 1",
        (video_id, chat_id),
    )
    return _row(row) if row else None


async def recent(db: Database, limit: int = 10, chat_id: int | None = None) -> list[Publication]:
    if chat_id is None:
        rows = await db.fetchall("SELECT * FROM publications ORDER BY created_at DESC, id DESC LIMIT ?", (limit,))
    else:
        rows = await db.fetchall(
            "SELECT * FROM publications WHERE chat_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (chat_id, limit),
        )
    return [_row(r) for r in rows]


@dataclass(slots=True)
class Stats:
    users: int = 0
    banned: int = 0
    allowed: int = 0
    publications: int = 0
    last_24h: int = 0
    last_7d: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    top_users: list[tuple[int, int]] = field(default_factory=list)  # (user_id, publications)


async def get_stats(db: Database, top: int = 3) -> Stats:
    async def scalar(sql: str, params: tuple = ()) -> int:
        row = await db.fetchone(sql, params)
        return int(row[0]) if row else 0

    now = time.time()
    stats = Stats(
        users=await scalar("SELECT COUNT(*) FROM users"),
        banned=await scalar("SELECT COUNT(*) FROM bans"),
        allowed=await scalar("SELECT COUNT(*) FROM allowed_users"),
        publications=await scalar("SELECT COUNT(*) FROM publications"),
        last_24h=await scalar("SELECT COUNT(*) FROM publications WHERE created_at > ?", (now - _DAY,)),
        last_7d=await scalar("SELECT COUNT(*) FROM publications WHERE created_at > ?", (now - 7 * _DAY,)),
    )
    for row in await db.fetchall("SELECT kind, COUNT(*) AS n FROM publications GROUP BY kind ORDER BY n DESC"):
        stats.by_kind[row["kind"]] = int(row["n"])
    for row in await db.fetchall(
        "SELECT user_id, COUNT(*) AS n FROM publications GROUP BY user_id ORDER BY n DESC, user_id LIMIT ?", (top,)
    ):
        stats.top_users.append((int(row["user_id"]), int(row["n"])))
    return stats
