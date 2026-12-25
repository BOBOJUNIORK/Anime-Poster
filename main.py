"""
VisuelBot — main.py
Point d'entrée : charge la config, ouvre la base, construit le client pyrofork,
enregistre automatiquement chaque module de plugins/, puis attend.

Ordre de démarrage (il compte) :
  1. Verrou PID : une 2e copie ne doit pas se battre pour la même session.
  2. Journalisation + dossier de données, avant toute écriture sur disque.
  3. core.session._client / _db sont renseignés avant Client.start(), qui charge les plugins.
"""
from __future__ import annotations

import asyncio
import atexit
import glob
import inspect
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

# ── Garde d'instance unique ────────────────────────────────────────────────
_PID_FILE = os.path.join(tempfile.gettempdir(), "visuelbot.pid")


def _acquire_pid_lock() -> None:
    if os.path.exists(_PID_FILE):
        try:
            with open(_PID_FILE) as handle:
                old_pid = int(handle.read().strip())
            os.kill(old_pid, 0)
            print(f"❌ Une autre instance tourne déjà (PID {old_pid}).\n   Arrête-la d'abord.", file=sys.stderr)
            sys.exit(1)
        except (ValueError, OSError):
            pass  # verrou périmé ou illisible : on le reprend
    with open(_PID_FILE, "w") as handle:
        handle.write(str(os.getpid()))


def _release_pid_lock() -> None:
    try:
        os.remove(_PID_FILE)
    except OSError:
        pass


_acquire_pid_lock()
atexit.register(_release_pid_lock)

try:
    import uvloop

    uvloop.install()
    _UVLOOP = True
except ImportError:
    _UVLOOP = False

from core.config import cfg, missing_setup  # noqa: E402
from core.database import Database  # noqa: E402

cfg.ensure_dirs()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(cfg.data_dir, "visuelbot.log"), encoding="utf-8"),
    ],
)
logging.getLogger("pyrogram").setLevel(logging.WARNING)
log = logging.getLogger("visuelbot")
log.info("⚡ uvloop actif" if _UVLOOP else "⚠️  uvloop absent (ça marche quand même)")

# Un plantage peut laisser un journal SQLite qui bloque la connexion suivante.
for _stale in glob.glob(os.path.join(cfg.data_dir, "*.session-journal")) + glob.glob("*.session-journal"):
    try:
        os.remove(_stale)
        log.info("Résidu de session supprimé : %s", _stale)
    except OSError:
        pass

from pyrogram import Client, enums, idle  # noqa: E402
from pyrogram.errors import FloodWait  # noqa: E402


def build_client() -> Client:
    # Le fichier de session est une base SQLite : elle exige des verrous de
    # fichier que Google Drive (FUSE) ne sait pas fournir ("disk I/O error").
    # La session d'un bot est jetable : on la garde sur le disque local.
    on_colab = os.environ.get("VBOT_RUNTIME") == "colab"
    session_dir = str(Path(__file__).resolve().parent) if on_colab else cfg.data_dir

    kwargs: dict = dict(
        name="VisuelBot",
        api_id=cfg.api_id,
        api_hash=cfg.api_hash,
        bot_token=cfg.bot_token,
        plugins={"root": "plugins"},
        workdir=session_dir,
        parse_mode=enums.ParseMode.HTML,
    )
    # Envois en parallèle : protégé pour qu'un fork sans ce paramètre démarre quand même.
    try:
        if "max_concurrent_transmissions" in inspect.signature(Client.__init__).parameters:
            kwargs["max_concurrent_transmissions"] = cfg.tg_concurrent
    except Exception as exc:  # noqa: BLE001
        log.warning("Transmissions parallèles indisponibles : %s", exc)
    return Client(**kwargs)


async def _warn_setup(client: Client) -> None:
    problems = missing_setup()
    if not problems:
        log.info("🔑 Clés API OK")
        return
    log.warning("⚠️  Configuration incomplète : %s", ", ".join(problems))
    try:
        await client.send_message(
            cfg.owner_id,
            "⚠️ <b>Configuration incomplète</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "Il manque :\n" + "\n".join(f"• <code>{item}</code>" for item in problems),
        )
    except Exception:  # noqa: BLE001 — le propriétaire n'a peut-être pas encore écrit au bot
        pass


def _clean_scratch() -> None:
    """Les dossiers de travail d'un arrêt brutal précédent ne servent plus à rien."""
    for entry in Path(cfg.download_dir).glob("*"):
        try:
            shutil.rmtree(entry) if entry.is_dir() else entry.unlink()
        except OSError:
            pass


async def main() -> None:
    # La base s'ouvre AVANT le client : les migrations tournent d'abord, et les
    # plugins trouvent get_db() prêt dès leur chargement.
    db = Database(cfg.database_path)
    await db.connect()
    log.info("🗄  Base de données prête : %s", cfg.database_path)
    _clean_scratch()

    client = build_client()

    import core.session as session_module

    session_module._client = client
    session_module._db = db

    try:
        for attempt in range(1, 6):
            try:
                await client.start()
                break
            except FloodWait as wait:
                delay = int(getattr(wait, "value", 0) or 30)
                log.warning("🚦 FloodWait %ds à la connexion (essai %d/5)", delay, attempt)
                if attempt >= 5:
                    raise
                await asyncio.sleep(delay + 5)

        me = await client.get_me()
        log.info("✅ @%s (id=%d) démarré", me.username or me.first_name, me.id)
        await _warn_setup(client)

        log.info("📡 Le bot tourne. Ctrl+C pour arrêter.")
        await idle()

        log.info("👋 Arrêt…")
        await client.stop()
    finally:
        await db.close()
    log.info("✅ Arrêt terminé.")


if __name__ == "__main__":
    asyncio.run(main())
