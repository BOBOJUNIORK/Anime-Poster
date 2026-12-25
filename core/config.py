"""
core/config.py
Source unique de la configuration. Validée à l'import : le bot refuse de
démarrer avec des identifiants Telegram manquants au lieu d'échouer en plein usage.

load_dotenv(override=True) : les valeurs écrites dans .env par les lanceurs
(Colab…) gagnent toujours sur d'anciennes variables exportées.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Les tests mettent VBOT_SKIP_DOTENV=1 pour qu'un vrai .env ne s'y glisse pas.
if os.environ.get("VBOT_SKIP_DOTENV", "") != "1":
    try:
        from dotenv import load_dotenv

        load_dotenv(override=True)
    except ImportError:  # dotenv facultatif : les variables peuvent venir du shell
        pass


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"❌ Variable obligatoire manquante : {name}", file=sys.stderr)
        sys.exit(1)
    return value


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (ValueError, TypeError):
        return default


def _path_env(name: str, default: str) -> str:
    return os.path.abspath(os.path.expanduser(os.environ.get(name, default) or default))


def _id_tuple(name: str) -> tuple[int, ...]:
    raw = os.environ.get(name, "").replace(",", " ").split()
    return tuple(int(item) for item in raw if item.lstrip("-").isdigit())


@dataclass(frozen=True)
class Config:
    # ── Obligatoire ───────────────────────────────────────────
    api_id: int = field(default_factory=lambda: int(_require("API_ID")))
    api_hash: str = field(default_factory=lambda: _require("API_HASH"))
    bot_token: str = field(default_factory=lambda: _require("BOT_TOKEN"))
    owner_id: int = field(default_factory=lambda: int(_require("OWNER_ID")))

    # ── Visuels : clé TMDB (gratuite, https://www.themoviedb.org/settings/api) ──
    # Sans elle le bot ne trouve que les images d'AniList (petites) : il te le dit au démarrage.
    # Accepte la clé v3 (32 caractères) ou le « jeton d'accès v4 » (commence par eyJ).
    tmdb_key: str = field(default_factory=lambda: os.environ.get("TMDB_API_KEY", "").strip())

    # ── Accès ─────────────────────────────────────────────────
    # ALLOWED_USERS vide = bot ouvert à tous. Le propriétaire est toujours admin.
    allowed_users: tuple = field(default_factory=lambda: _id_tuple("ALLOWED_USERS"))
    extra_admins: tuple = field(default_factory=lambda: _id_tuple("ADMINS"))

    # ── Publication ───────────────────────────────────────────
    channel_id: int = field(default_factory=lambda: _int_env("CHANNEL_ID", 0))
    channel_tag: str = field(
        default_factory=lambda: os.environ.get("CHANNEL_TAG", "").strip().lstrip("@")
    )
    # Lien dont l'aperçu s'affiche sous la fiche (la carte « Nautiljon » de ta capture).
    # Mets-le à "none" pour ne pas avoir d'aperçu.
    info_preview_url: str = field(
        default_factory=lambda: os.environ.get("INFO_PREVIEW_URL", "https://www.nautiljon.com/animes/").strip()
    )

    # ── Chemins ───────────────────────────────────────────────
    data_dir: str = field(default_factory=lambda: _path_env("DATA_DIR", "data"))
    download_dir: str = field(default_factory=lambda: _path_env("DOWNLOAD_DIR", "downloads"))
    # Base SQLite (paramètres, accès, historique). Vide = DATA_DIR/visuelbot.db
    database_path: str = field(
        default_factory=lambda: _path_env(
            "DATABASE_PATH",
            os.path.join(_path_env("DATA_DIR", "data"), "visuelbot.db"),
        )
    )

    # ── Fonctionnement ────────────────────────────────────────
    title_results: int = field(default_factory=lambda: max(3, min(10, _int_env("TITLE_RESULTS", 6))))
    visuals_per_page: int = field(default_factory=lambda: max(4, min(10, _int_env("VISUALS_PER_PAGE", 8))))
    tg_concurrent: int = field(
        default_factory=lambda: max(1, min(16, _int_env("TG_CONCURRENT_TRANSMISSIONS", 4)))
    )

    # ── Droits ────────────────────────────────────────────────
    @property
    def admins(self) -> tuple[int, ...]:
        return (self.owner_id, *(a for a in self.extra_admins if a != self.owner_id))

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admins

    def is_allowed(self, user_id: int) -> bool:
        """Les admins passent toujours ; liste vide = ouvert à tous."""
        return self.is_admin(user_id) or not self.allowed_users or user_id in self.allowed_users

    @property
    def preview_url(self) -> str:
        """URL de l'aperçu sous la fiche, ou '' si désactivé."""
        url = self.info_preview_url
        return "" if url.lower() in ("", "none", "off", "0") else url

    def ensure_dirs(self) -> None:
        Path(self.data_dir).mkdir(parents=True, exist_ok=True)
        Path(self.download_dir).mkdir(parents=True, exist_ok=True)


def missing_setup() -> list[str]:
    """Ce qui manque pour un fonctionnement complet (affiché au propriétaire au démarrage)."""
    problems: list[str] = []
    if not cfg.tmdb_key:
        problems.append("TMDB_API_KEY (sans elle : pas de visuels 4K/1080p, seulement les petites images d'AniList)")
    return problems


cfg = Config()
