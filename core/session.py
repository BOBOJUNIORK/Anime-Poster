"""
core/session.py
Point d'accès au client Telegram et à la base. main.py les renseigne avant que
Client.start() charge les plugins : un plugin peut donc appeler get_client()
et get_db() dans ses handlers sans import circulaire.
"""
from __future__ import annotations

from pyrogram import Client

from core.database import Database

_client: Client | None = None
_db: Database | None = None


def get_client() -> Client:
    if _client is None:
        raise RuntimeError("Le client Telegram n'est pas encore démarré.")
    return _client


def get_db() -> Database:
    if _db is None:
        raise RuntimeError("La base de données n'est pas encore ouverte.")
    return _db
