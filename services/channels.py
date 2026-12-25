"""
services/channels.py
Canaux de publication gérés depuis le bot. Le @ de chaque canal sert à la
légende de la vidéo (« 🎬 MP4 @canal ») : publier dans un autre canal change
automatiquement le @, sans rien régler à la main.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.database import Database
from services import botsettings

if TYPE_CHECKING:
    from core.config import Config


@dataclass(slots=True)
class Channel:
    chat_id: int
    title: str = ""
    username: str = ""   # sans « @ »

    def tag(self, fallback: str = "") -> str:
        """@ à afficher : celui du canal, sinon le CHANNEL_TAG du .env."""
        return (self.username or fallback or "").lstrip("@")


def _row(r) -> Channel:
    return Channel(chat_id=int(r["chat_id"]), title=r["title"], username=r["username"])


async def add_channel(db: Database, chat_id: int, added_by: int, title: str = "", username: str = "") -> Channel:
    """Ajoute ou met à jour un canal."""
    await db.execute(
        "INSERT INTO channels (chat_id, title, username, added_by, added_at) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(chat_id) DO UPDATE SET title = excluded.title, username = excluded.username",
        (chat_id, title, (username or "").lstrip("@"), added_by, time.time()),
    )
    channel = await get_channel(db, chat_id)
    assert channel is not None
    return channel


async def remove_channel(db: Database, chat_id: int) -> bool:
    existed = await get_channel(db, chat_id)
    if existed:
        await db.execute("DELETE FROM channels WHERE chat_id = ?", (chat_id,))
        default = await botsettings.get_setting(db, botsettings.KEY_DEFAULT_CHANNEL)
        if default == str(chat_id):
            await botsettings.delete_setting(db, botsettings.KEY_DEFAULT_CHANNEL)
    return existed is not None


async def get_channel(db: Database, chat_id: int) -> Channel | None:
    row = await db.fetchone("SELECT * FROM channels WHERE chat_id = ?", (chat_id,))
    return _row(row) if row else None


async def list_channels(db: Database) -> list[Channel]:
    return [_row(r) for r in await db.fetchall("SELECT * FROM channels ORDER BY added_at")]


async def set_default_channel(db: Database, chat_id: int) -> None:
    if await get_channel(db, chat_id) is None:
        raise ValueError("Ce canal n'est pas dans la liste du bot.")
    await botsettings.set_setting(db, botsettings.KEY_DEFAULT_CHANNEL, str(chat_id))


async def get_default_channel(db: Database, cfg: "Config") -> Channel | None:
    """Canal de publication par défaut : celui choisi dans le bot, sinon
    CHANNEL_ID du .env (avec CHANNEL_TAG), sinon l'unique canal enregistré, sinon None."""
    stored = await botsettings.get_setting(db, botsettings.KEY_DEFAULT_CHANNEL)
    if stored.lstrip("-").isdigit():
        channel = await get_channel(db, int(stored))
        if channel:
            return channel
    if cfg.channel_id:
        return await get_channel(db, cfg.channel_id) or Channel(cfg.channel_id, "", cfg.channel_tag)
    known = await list_channels(db)
    return known[0] if len(known) == 1 else None  # un seul canal enregistré : évidemment le bon
