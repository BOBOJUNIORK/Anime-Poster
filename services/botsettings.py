"""
services/botsettings.py
Réglages GLOBAUX du bot (les mêmes pour tout le monde), modifiables par les
admins depuis le bot : mode d'accès, canal par défaut. Les réglages PAR
UTILISATEUR sont dans usersettings.py.

Les clés sont listées ici : une faute de frappe dans un plugin lève une erreur
au lieu de créer silencieusement un réglage fantôme.
"""
from __future__ import annotations

from core.database import Database

KEY_ACCESS_MODE = "access_mode"              # "open" | "private" ; vide = selon .env
KEY_DEFAULT_CHANNEL = "default_channel_id"   # canal de publication par défaut

KNOWN_KEYS = frozenset({KEY_ACCESS_MODE, KEY_DEFAULT_CHANNEL})


def _check(key: str) -> None:
    if key not in KNOWN_KEYS:
        raise ValueError(f"Réglage global inconnu : {key!r}")


async def get_setting(db: Database, key: str, default: str = "") -> str:
    _check(key)
    row = await db.fetchone("SELECT value FROM bot_settings WHERE key = ?", (key,))
    return row["value"] if row else default


async def set_setting(db: Database, key: str, value: str) -> None:
    _check(key)
    await db.execute(
        "INSERT INTO bot_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


async def delete_setting(db: Database, key: str) -> bool:
    _check(key)
    existed = await db.fetchone("SELECT 1 FROM bot_settings WHERE key = ?", (key,))
    if existed:
        await db.execute("DELETE FROM bot_settings WHERE key = ?", (key,))
    return existed is not None


async def get_all(db: Database) -> dict[str, str]:
    rows = await db.fetchall("SELECT key, value FROM bot_settings")
    return {r["key"]: r["value"] for r in rows if r["key"] in KNOWN_KEYS}
