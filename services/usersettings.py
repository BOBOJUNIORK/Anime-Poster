"""
services/usersettings.py
Préférences PAR UTILISATEUR (table user_settings, un blob JSON).

Même principe que le projet d'origine : toutes les options vivent dans la
liste SETTINGS ci-dessous. Le menu ⚙️ Options, la logique de changement et les
endroits qui lisent une valeur partagent cette liste, donc le menu et le
comportement ne peuvent pas diverger.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from core.database import Database

_ONOFF = {"on": "✅ Oui", "off": "❌ Non"}
_QUALITY = {"4k": "4K seulement", "1080p": "1080p et plus", "all": "Toutes"}
_TYPE = {"poster": "🖼 Affiches", "backdrop": "🌄 Fonds (paysage)", "both": "🖼🌄 Les deux"}
_LANG = {"any": "🌐 Toutes", "fr": "🇫🇷 Français", "en": "🇬🇧 Anglais", "ja": "🇯🇵 Japonais",
         "none": "✨ Sans texte"}
_STYLE = {"classic": "Classique (liens)", "compact": "Compact · VOSTFR", "spaced": "Aéré · VOSTFR", "manga": "📚 Mangas"}
_PICK = {"choose": "📋 Je choisis", "auto": "⚡ Auto (meilleur visuel)"}


@dataclass(frozen=True, slots=True)
class Setting:
    key: str
    label: str                        # emoji + nom court pour le bouton
    choices: tuple[str, ...]
    default: str
    display: Callable[[str], str]


SETTINGS: tuple[Setting, ...] = (
    Setting("quality", "🖥 Qualité", ("4k", "1080p", "all"), "1080p", lambda v: _QUALITY[v]),
    Setting("vtype", "🎞 Type de visuel", ("poster", "backdrop", "both"), "poster", lambda v: _TYPE[v]),
    Setting("lang", "🔤 Langue du visuel", ("any", "fr", "en", "ja", "none"), "any", lambda v: _LANG[v]),
    Setting("style", "🎨 Style d'affiche", ("classic", "compact", "spaced", "manga"), "classic", lambda v: _STYLE[v]),
    Setting("vostfr", "🏷 Tag VOSTFR", ("on", "off"), "on", lambda v: _ONOFF[v]),
    Setting("pick_mode", "🎯 Choix", ("choose", "auto"), "choose", lambda v: _PICK[v]),
    Setting("send_info", "📝 Fiche sous l'affiche", ("on", "off"), "on", lambda v: _ONOFF[v]),
    Setting("send_file", "📎 Fichier d'origine (qualité max)", ("on", "off"), "off", lambda v: _ONOFF[v]),
)

_BY_KEY = {s.key: s for s in SETTINGS}


def is_setting(key: str) -> bool:
    return key in _BY_KEY


def spec(key: str) -> Setting:
    try:
        return _BY_KEY[key]
    except KeyError:
        raise ValueError(f"Réglage inconnu : {key!r}") from None


# ── Lecture (sur un dict de réglages déjà chargé) ─────────────────────────
def value_of(settings: dict, key: str) -> str:
    s = spec(key)
    value = str(settings.get(key, s.default))
    return value if value in s.choices else s.default


def choice_label(key: str, choice: str) -> str:
    return spec(key).display(choice)


def button_label(settings: dict, key: str) -> str:
    s = spec(key)
    return f"{s.label} : {s.display(value_of(settings, key))}"


def next_value(settings: dict, key: str) -> str:
    s = spec(key)
    current = value_of(settings, key)
    return s.choices[(s.choices.index(current) + 1) % len(s.choices)]


def is_on(settings: dict, key: str) -> bool:
    return value_of(settings, key) == "on"


def summary(settings: dict) -> str:
    """Résumé d'une ligne, ex. « 1080p et plus · Affiches · Toutes · fiche »."""
    parts = [choice_label("quality", value_of(settings, "quality")),
             choice_label("vtype", value_of(settings, "vtype")).split(" ", 1)[1],
             choice_label("lang", value_of(settings, "lang")).split(" ", 1)[1]]
    if is_on(settings, "send_info"):
        parts.append("fiche")
    if is_on(settings, "send_file"):
        parts.append("fichier d'origine")
    return " · ".join(parts)


# ── Persistance ───────────────────────────────────────────────────────────
def _decode(raw: str | None) -> dict[str, Any]:
    try:
        data = json.loads(raw or "{}")
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


async def get_user_settings(db: Database, user_id: int) -> dict[str, Any]:
    row = await db.fetchone("SELECT settings FROM user_settings WHERE user_id = ?", (user_id,))
    return _decode(row["settings"]) if row else {}


async def _update(db: Database, user_id: int, change: Callable[[dict], None]) -> dict[str, Any]:
    """Lecture-modification-écriture dans UNE transaction : deux taps rapides
    ne s'écrasent pas."""
    async with db.transaction() as conn:
        async with conn.execute("SELECT settings FROM user_settings WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
        settings = _decode(row["settings"]) if row else {}
        change(settings)
        await conn.execute(
            "INSERT INTO user_settings (user_id, settings) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET settings = excluded.settings",
            (user_id, json.dumps(settings, ensure_ascii=False)),
        )
    return settings


async def set_user_setting(db: Database, user_id: int, key: str, value: str) -> dict[str, Any]:
    s = spec(key)
    value = str(value)
    if value not in s.choices:
        raise ValueError(f"Valeur invalide pour {key} : {value!r}")
    return await _update(db, user_id, lambda cur: cur.__setitem__(key, value))


async def cycle_user_setting(db: Database, user_id: int, key: str) -> dict[str, Any]:
    spec(key)
    return await _update(db, user_id, lambda cur: cur.__setitem__(key, next_value(cur, key)))


async def reset_user_settings(db: Database, user_id: int) -> None:
    await db.execute("DELETE FROM user_settings WHERE user_id = ?", (user_id,))
