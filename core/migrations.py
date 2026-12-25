"""
core/migrations.py
Migrations de schéma versionnées : chaque entrée de MIGRATIONS s'exécute une
seule fois, dans l'ordre. Pour changer le schéma plus tard, on AJOUTE une
entrée à la fin, on ne modifie jamais une entrée déjà livrée.

La version est stockée dans PRAGMA user_version. Chaque migration tourne dans
une transaction avec la mise à jour de la version : si elle échoue, rien n'est
appliqué et la base reste exactement comme avant.
"""
from __future__ import annotations

import logging

import aiosqlite

log = logging.getLogger(__name__)

MIGRATIONS: list[str] = [
    # v1 — schéma initial
    """
    CREATE TABLE users (
        user_id     INTEGER PRIMARY KEY,
        username    TEXT NOT NULL DEFAULT '',
        first_name  TEXT NOT NULL DEFAULT '',
        first_seen  REAL NOT NULL,
        last_seen   REAL NOT NULL,
        requests    INTEGER NOT NULL DEFAULT 0
    );

    CREATE TABLE user_settings (
        user_id   INTEGER PRIMARY KEY,
        settings  TEXT NOT NULL DEFAULT '{}'
    );

    -- Réglages globaux du bot (mode d'accès, canal par défaut…)
    CREATE TABLE bot_settings (
        key    TEXT PRIMARY KEY,
        value  TEXT NOT NULL
    );

    CREATE TABLE admins (
        user_id   INTEGER PRIMARY KEY,
        added_by  INTEGER NOT NULL,
        added_at  REAL NOT NULL
    );

    CREATE TABLE allowed_users (
        user_id   INTEGER PRIMARY KEY,
        added_by  INTEGER NOT NULL,
        added_at  REAL NOT NULL
    );

    CREATE TABLE bans (
        user_id    INTEGER PRIMARY KEY,
        reason     TEXT NOT NULL DEFAULT '',
        banned_by  INTEGER NOT NULL,
        banned_at  REAL NOT NULL
    );

    -- Canaux de publication
    CREATE TABLE channels (
        chat_id   INTEGER PRIMARY KEY,
        title     TEXT NOT NULL DEFAULT '',
        username  TEXT NOT NULL DEFAULT '',
        added_by  INTEGER NOT NULL,
        added_at  REAL NOT NULL
    );

    -- Historique : stats, anti-doublon.
    -- video_id garde le nom de colonne du projet d'origine ; ici il contient
    -- « fournisseur:id_média:clé_image » (ex. al:178005:tmdb/abc.jpg).
    CREATE TABLE publications (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL,
        chat_id     INTEGER NOT NULL,
        kind        TEXT NOT NULL,
        video_id    TEXT NOT NULL,
        title       TEXT NOT NULL DEFAULT '',
        quality     TEXT NOT NULL DEFAULT '',
        encoding    TEXT NOT NULL DEFAULT '',
        created_at  REAL NOT NULL
    );
    CREATE INDEX idx_publications_video   ON publications(video_id, chat_id);
    CREATE INDEX idx_publications_created ON publications(created_at);
    CREATE INDEX idx_publications_user    ON publications(user_id);
    """,
]


async def apply_migrations(conn: aiosqlite.Connection, migrations: list[str] | None = None) -> int:
    """Applique les migrations manquantes. Retourne la version finale."""
    scripts = MIGRATIONS if migrations is None else migrations
    async with conn.execute("PRAGMA user_version") as cur:
        row = await cur.fetchone()
    current = int(row[0]) if row else 0
    if current > len(scripts):
        raise RuntimeError(
            f"La base est en version {current}, plus récente que ce code ({len(scripts)}). "
            "Mets le bot à jour avant de l'ouvrir."
        )
    for version, script in enumerate(scripts[current:], start=current + 1):
        try:
            # Tout dans une transaction : le DDL SQLite et user_version sont transactionnels.
            await conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;")
        except BaseException:
            await conn.rollback()
            raise
        log.info("Base de données migrée en v%d", version)
        current = version
    return current
