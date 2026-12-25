"""
services/adminops.py
Les actions du panneau admin, sans Telegram : chacune fait le travail en base
et renvoie le texte à afficher. Les plugins (menus ET commandes /ban, /allow…)
appellent les mêmes fonctions, donc le comportement est identique partout.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from core.database import Database
from services import access

if TYPE_CHECKING:
    from core.config import Config

_ID = re.compile(r"^\d{1,15}$")
_USERNAME = re.compile(r"^@?([A-Za-z][A-Za-z0-9_]{3,31})$")


def parse_id(text: str) -> int | None:
    """« 123456789 » → 123456789 ; tout le reste → None."""
    text = (text or "").strip()
    return int(text) if _ID.match(text) else None


async def resolve_user_id(client, text: str) -> int | None:
    """Accepte un ID numérique ou un @pseudo (résolu via Telegram)."""
    text = (text or "").strip().split()[0] if (text or "").strip() else ""
    direct = parse_id(text)
    if direct is not None:
        return direct
    match = _USERNAME.match(text)
    if match:
        try:
            user = await client.get_users(match.group(1))
            return int(user.id)
        except Exception:  # noqa: BLE001 — pseudo inconnu : on répond « invalide »
            return None
    return None


async def do_ban(db: Database, config: "Config", target: int, by: int, reason: str = "") -> str:
    try:
        created = await access.ban_user(db, config, target, by, reason)
    except ValueError:
        return "⚠️ Impossible de bannir un admin."
    if not created:
        return f"ℹ️ <code>{target}</code> est déjà banni."
    return f"🚫 <code>{target}</code> est banni."


async def do_unban(db: Database, target: int) -> str:
    if await access.unban_user(db, target):
        return f"♻️ <code>{target}</code> est débanni."
    return f"ℹ️ <code>{target}</code> n'était pas banni."


async def do_allow(db: Database, target: int, by: int) -> str:
    if await access.allow_user(db, target, by):
        return f"✅ <code>{target}</code> a maintenant accès au bot (utile en mode privé)."
    return f"ℹ️ <code>{target}</code> est déjà dans la liste d'accès."


async def do_disallow(db: Database, target: int) -> str:
    if await access.disallow_user(db, target):
        return f"➖ <code>{target}</code> retiré de la liste d'accès."
    return f"ℹ️ <code>{target}</code> n'était pas dans la liste d'accès."


async def do_add_admin(db: Database, config: "Config", target: int, by: int) -> str:
    if await access.add_admin(db, config, target, by):
        return f"👑 <code>{target}</code> est maintenant admin."
    return f"ℹ️ <code>{target}</code> est déjà admin."


async def do_remove_admin(db: Database, config: "Config", target: int) -> str:
    if await access.remove_admin(db, target):
        return f"➖ <code>{target}</code> n'est plus admin."
    if config.is_admin(target):
        return "ℹ️ Cet admin vient du fichier .env : retire-le de ADMINS / OWNER_ID là-bas."
    return f"ℹ️ <code>{target}</code> n'était pas admin."
