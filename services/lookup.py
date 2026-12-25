"""
services/lookup.py
Le « cerveau » de la recherche, sans Telegram :

  search_media(q)   trouver les œuvres (AniList d'abord ; TMDB si absente d'AniList)
  resolve(info)     pour l'œuvre choisie : rapprochement TMDB, titre/synopsis français,
                    puis TOUS les visuels candidats
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from services import anilist, fr, http, tmdb
from services.errors import JobError
from services.media import BACKDROP, POSTER, MediaInfo, Visual

log = logging.getLogger(__name__)

TRANSLATE_URL = "https://translate.googleapis.com/translate_a/single"   # gratuit, sans clé (non officiel)
TRANSLATE_LIMIT = 1500
_ASIAN = re.compile("[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")   # japonais, chinois, coréen


async def translate_fr(text: str) -> str:
    """Traduit de l'anglais vers le français ; "" si le service ne répond pas."""
    try:
        data = await http.get_json(
            TRANSLATE_URL, {"client": "gtx", "sl": "en", "tl": "fr", "dt": "t",
                            "q": fr.truncate(text, TRANSLATE_LIMIT)},
            name="Traduction", retries=2)
        return "".join(part[0] for part in data[0] if part and part[0]).strip()
    except Exception as exc:  # noqa: BLE001 — une traduction ratée ne doit rien bloquer
        log.warning("Traduction du synopsis impossible : %s", exc)
        return ""


async def _french_synopsis(info: MediaInfo) -> None:
    """Pas de synopsis français sur TMDB : on traduit l'anglais (sinon on le garde)."""
    if info.synopsis and info.synopsis_lang == "en":
        translated = await translate_fr(info.synopsis)
        if translated:
            info.synopsis, info.synopsis_lang = translated, "fr"


@dataclass(slots=True)
class Resolved:
    info: MediaInfo
    visuals: list[Visual] = field(default_factory=list)
    matched: bool = False                 # trouvé sur TMDB ?
    matches: list = field(default_factory=list)   # correspondances TMDB plausibles (meilleure en premier)
    match_index: int = 0                  # laquelle est utilisée
    warning: str = ""                     # à montrer si les visuels sont limités


async def search_media(query: str, config) -> list[MediaInfo]:
    """Œuvres correspondant à la recherche (liste vide si rien)."""
    found: list[MediaInfo] = []
    anilist_error: JobError | None = None
    try:
        found = await anilist.search(query, config.title_results)
    except JobError as exc:
        anilist_error = exc
        log.warning("AniList indisponible : %s", exc)
    if not found and config.tmdb_key:
        found = await tmdb.search_titles(query, config.tmdb_key, config.title_results)
    if not found and anilist_error is not None:
        raise anilist_error
    return found


def _anilist_visuals(info: MediaInfo) -> list[Visual]:
    out = []
    if info.cover_url:
        out.append(Visual(POSTER, info.cover_url, info.cover_url, info.cover_url, info.cover_url,
                          source="AniList"))
    if info.banner_url:
        out.append(Visual(BACKDROP, info.banner_url, info.banner_url, info.banner_url, info.banner_url,
                          source="AniList"))
    return out


async def resolve(info: MediaInfo, config, match_index: int = 0) -> Resolved:
    """Complète la fiche (titre et synopsis français) et rassemble les visuels.
    `match_index` choisit une autre correspondance TMDB quand la première est la mauvaise."""
    result = Resolved(info=info)
    info.age_rating = ""                       # propre à la correspondance TMDB choisie
    key = config.tmdb_key
    if not key:
        result.warning = "Pas de clé TMDB : seules les petites images d'AniList sont disponibles."
        await _french_synopsis(info)
        result.visuals = _anilist_visuals(info)
        return result

    if info.provider == "anilist":                 # on repart du synopsis d'origine à chaque changement de correspondance
        info.synopsis, info.synopsis_lang = info.anilist_synopsis, "en"
    match = None
    if info.provider == "tmdb":
        match = tmdb.Match(info.tmdb_kind, info.tmdb_id, info.title_fr, info.title_romaji, info.synopsis,
                           year=info.year)
        result.matches = [match]
    else:
        result.matches = await tmdb.find_matches(info, key)
        if result.matches:
            result.match_index = match_index % len(result.matches)
            match = result.matches[result.match_index]
    season = fr.season_number(info.title_english, info.title_romaji) if info.provider == "anilist" else 1

    if match is not None:
        result.matched = True
        info.tmdb_kind, info.tmdb_id = match.kind, match.id
        # Sans titre français, TMDB renvoie le titre japonais : on préfère alors l'anglais.
        name = match.name
        if _ASIAN.search(name or ""):
            name = "" if info.title_english else await tmdb.english_title(match, key)
        info.title_fr = name or ("" if info.title_english else match.name)
        info.age_rating = await tmdb.age_rating(match, key)
        _, season_text = await tmdb.season_overview(match, season, key)
        text = season_text or match.overview
        if text:
            info.synopsis, info.synopsis_lang = text, "fr"
        try:
            result.visuals = await tmdb.fetch_visuals(match, key, season)
        except http.SourceError as exc:
            result.warning = str(exc)
    else:
        result.warning = "Œuvre introuvable sur TMDB : seules les images d'AniList sont proposées."
    await _french_synopsis(info)
    result.visuals += _anilist_visuals(info)
    return result
