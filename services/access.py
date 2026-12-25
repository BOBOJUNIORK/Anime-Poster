"""
services/access.py
« Cet utilisateur a-t-il le droit ? » : admins, liste d'accès, bans, et le
registre des utilisateurs (pour les stats et le broadcast).

Ordre de décision de check_access :
  1. admin (propriétaire, ADMINS du .env, admins ajoutés dans le bot) → toujours autorisé
  2. banni                                                           → refusé
  3. mode « open »                                                   → autorisé
  4. mode « private » : liste ALLOWED_USERS du .env ou liste du bot   → autorisé, sinon refusé

Le mode vient du bouton admin ; tant qu'il n'a jamais été réglé, il est
« private » si ALLOWED_USERS est rempli dans le .env, sinon « open ». Ajouter
quelqu'un à la liste ne ferme donc JAMAIS le bot par surprise.

La config est passée en paramètre (pas d'import global) : ce module reste
testable sans variables d'environnement.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.database import Database
from services import botsettings

if TYPE_CHECKING:
    from core.config import Config

MODE_OPEN = "open"
MODE_PRIVATE = "private"


@dataclass(frozen=True, slots=True)
class AccessDecision:
    allowed: bool
    reason: str  # "ok" | "banned" | "private"


# ── Utilisateurs ──────────────────────────────────────────────────────────
async def touch_user(db: Database, user_id: int, username: str = "", first_name: str = "") -> bool:
    """Enregistre/actualise l'utilisateur. Retourne True si c'est un nouveau."""
    existing = await db.fetchone("SELECT 1 FROM users WHERE user_id = ?", (user_id,))
    now = time.time()
    await db.execute(
        "INSERT INTO users (user_id, username, first_name, first_seen, last_seen) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET username = excluded.username, "
        "first_name = excluded.first_name, last_seen = excluded.last_seen",
        (user_id, username or "", first_name or "", now, now),
    )
    return existing is None


async def bump_requests(db: Database, user_id: int) -> None:
    await db.execute("UPDATE users SET requests = requests + 1 WHERE user_id = ?", (user_id,))


async def count_users(db: Database) -> int:
    row = await db.fetchone("SELECT COUNT(*) AS n FROM users")
    return int(row["n"])


async def list_user_ids(db: Database) -> list[int]:
    """Destinataires du broadcast : tous les utilisateurs connus, bannis exclus."""
    rows = await db.fetchall(
        "SELECT user_id FROM users WHERE user_id NOT IN (SELECT user_id FROM bans) ORDER BY user_id"
    )
    return [int(r["user_id"]) for r in rows]


# ── Admins ────────────────────────────────────────────────────────────────
async def is_admin(db: Database, cfg: "Config", user_id: int) -> bool:
    if cfg.is_admin(user_id):
        return True
    return await db.fetchone("SELECT 1 FROM admins WHERE user_id = ?", (user_id,)) is not None


async def add_admin(db: Database, cfg: "Config", user_id: int, added_by: int) -> bool:
    """False si l'utilisateur est déjà admin."""
    if await is_admin(db, cfg, user_id):
        return False
    await db.execute(
        "INSERT INTO admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
        (user_id, added_by, time.time()),
    )
    return True


async def remove_admin(db: Database, user_id: int) -> bool:
    """Ne retire que les admins ajoutés dans le bot (ceux du .env se gèrent dans le .env)."""
    existed = await db.fetchone("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
    if existed:
        await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
    return existed is not None


async def list_admin_ids(db: Database, cfg: "Config") -> list[int]:
    ids = list(cfg.admins)
    for row in await db.fetchall("SELECT user_id FROM admins ORDER BY added_at"):
        if row["user_id"] not in ids:
            ids.append(int(row["user_id"]))
    return ids


# ── Liste d'accès (mode « private ») ──────────────────────────────────────
async def allow_user(db: Database, user_id: int, added_by: int) -> bool:
    """False si déjà dans la liste du bot."""
    if await db.fetchone("SELECT 1 FROM allowed_users WHERE user_id = ?", (user_id,)):
        return False
    await db.execute(
        "INSERT INTO allowed_users (user_id, added_by, added_at) VALUES (?, ?, ?)",
        (user_id, added_by, time.time()),
    )
    return True


async def disallow_user(db: Database, user_id: int) -> bool:
    existed = await db.fetchone("SELECT 1 FROM allowed_users WHERE user_id = ?", (user_id,))
    if existed:
        await db.execute("DELETE FROM allowed_users WHERE user_id = ?", (user_id,))
    return existed is not None


async def list_allowed_ids(db: Database, cfg: "Config") -> list[int]:
    ids = list(cfg.allowed_users)
    for row in await db.fetchall("SELECT user_id FROM allowed_users ORDER BY added_at"):
        if row["user_id"] not in ids:
            ids.append(int(row["user_id"]))
    return ids


# ── Bans ──────────────────────────────────────────────────────────────────
async def is_banned(db: Database, user_id: int) -> bool:
    return await db.fetchone("SELECT 1 FROM bans WHERE user_id = ?", (user_id,)) is not None


async def ban_user(db: Database, cfg: "Config", user_id: int, banned_by: int, reason: str = "") -> bool:
    """False si déjà banni. Un admin ne peut pas être banni : on retire d'abord
    ses droits d'admin (évite qu'un admin s'enferme dehors par erreur)."""
    if await is_admin(db, cfg, user_id):
        raise ValueError("Impossible de bannir un admin.")
    if await is_banned(db, user_id):
        return False
    await db.execute(
        "INSERT INTO bans (user_id, reason, banned_by, banned_at) VALUES (?, ?, ?, ?)",
        (user_id, reason.strip(), banned_by, time.time()),
    )
    return True


async def unban_user(db: Database, user_id: int) -> bool:
    existed = await is_banned(db, user_id)
    if existed:
        await db.execute("DELETE FROM bans WHERE user_id = ?", (user_id,))
    return existed


async def list_bans(db: Database) -> list[dict]:
    rows = await db.fetchall("SELECT user_id, reason, banned_by, banned_at FROM bans ORDER BY banned_at DESC")
    return [dict(r) for r in rows]


# ── Décision ──────────────────────────────────────────────────────────────
async def get_access_mode(db: Database, cfg: "Config") -> str:
    stored = await botsettings.get_setting(db, botsettings.KEY_ACCESS_MODE)
    if stored in (MODE_OPEN, MODE_PRIVATE):
        return stored
    return MODE_PRIVATE if cfg.allowed_users else MODE_OPEN


async def set_access_mode(db: Database, mode: str) -> None:
    if mode not in (MODE_OPEN, MODE_PRIVATE):
        raise ValueError(f"Mode d'accès invalide : {mode!r}")
    await botsettings.set_setting(db, botsettings.KEY_ACCESS_MODE, mode)


async def check_access(db: Database, cfg: "Config", user_id: int) -> AccessDecision:
    if await is_admin(db, cfg, user_id):
        return AccessDecision(True, "ok")
    if await is_banned(db, user_id):
        return AccessDecision(False, "banned")
    if await get_access_mode(db, cfg) == MODE_OPEN:
        return AccessDecision(True, "ok")
    if user_id in cfg.allowed_users:
        return AccessDecision(True, "ok")
    if await db.fetchone("SELECT 1 FROM allowed_users WHERE user_id = ?", (user_id,)):
        return AccessDecision(True, "ok")
    return AccessDecision(False, "private")
