"""
services/tmdb.py
TMDB (The Movie Database) : la source des visuels en haute résolution, et du
titre / synopsis français.

  find_match(info)     rapproche une fiche AniList de la bonne série/film TMDB
  fetch_visuals(...)   affiches + fonds (+ affiches propres à la saison)
  search_titles(q)     recherche directe, pour les œuvres absentes d'AniList

Les URL d'images sont fabriquées à partir du chemin renvoyé par l'API :
  original  pleine résolution · w780 aperçu · w342 vignette
"""
from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass

from services import fr, http
from services.media import BACKDROP, POSTER, MediaInfo, Visual

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p"
IMAGE_LANGS = "fr,en,ja,null"
MIN_SIMILARITY = 0.75      # ressemblance minimale entre les titres (0 à 1)
MIN_SCORE = 6.0            # en dessous, on préfère « aucun rapprochement » à un mauvais
ANIMATION_GENRE = 16


@dataclass(slots=True)
class Match:
    kind: str                  # "tv" | "movie"
    id: int
    name: str                  # titre français
    original_name: str
    overview: str              # synopsis français (peut être vide)
    score: float = 0.0
    year: int = 0              # année de première diffusion / sortie (0 = inconnue)


def _auth(key: str) -> tuple[dict, dict]:
    """(paramètres, en-têtes) : clé v3 en paramètre, jeton v4 en Bearer."""
    if key.startswith("eyJ"):
        return {}, {"Authorization": f"Bearer {key}"}
    return {"api_key": key}, {}


async def _get(path: str, key: str, **params):
    base, headers = _auth(key)
    return await http.get_json(f"{API}{path}", {**base, **params}, headers, name="TMDB")


def _norm(text: str) -> str:
    text = (text or "").lower().replace("½", "1/2")
    return re.sub(r"[^0-9a-zà-ÿ\u3040-\u30ff\u4e00-\u9fff]+", " ", text).strip()


def _similarity(candidates: list[str], wanted: list[str]) -> float:
    best = 0.0
    for a in candidates:
        for b in wanted:
            if a and b:
                best = max(best, difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio())
    return best


def _year(result: dict) -> int:
    date = result.get("first_air_date") or result.get("release_date") or ""
    return int(date[:4]) if date[:4].isdigit() else 0


def score_result(result: dict, info: MediaInfo, kind: str) -> float:
    wanted = [fr.base_title(t) for t in (info.title_english, info.title_romaji, info.title_native) if t]
    wanted += [fr.base_title(s) for s in info.synonyms[:3]]
    names = [result.get("name") or result.get("title") or "",
             result.get("original_name") or result.get("original_title") or ""]
    similarity = _similarity(names, wanted)
    if similarity < MIN_SIMILARITY:
        return 0.0                       # titre trop différent : ni genre ni popularité n'y changent rien
    score = similarity * 10
    if ANIMATION_GENRE in (result.get("genre_ids") or []):
        score += 3
    if "JP" in (result.get("origin_country") or []) or result.get("original_language") == "ja":
        score += 2
    if kind == "movie" and info.year:
        released = (result.get("release_date") or "")[:4]
        if released.isdigit():
            score += 2 if abs(int(released) - info.year) <= 1 else -3
    if kind == "tv" and info.year and _year(result):
        # Une suite ne peut pas précéder la série ; plus la série est ancienne par rapport à cette saison,
        # moins elle est probable. Départage un remake (2024) de l'ancienne version (1989) du même nom.
        gap = info.year - _year(result)
        score -= 5 if gap < 0 else min(gap * 0.4, 6)
    score += min(math.log10(1 + (result.get("popularity") or 0)), 2) * 0.5
    return score


async def find_matches(info: MediaInfo, key: str, limit: int = 4) -> list[Match]:
    """Séries/films TMDB plausibles pour cette fiche, du meilleur au moins bon."""
    kind = "movie" if info.format == "MOVIE" else "tv"
    queries: list[str] = []
    for title in (info.title_english, info.title_romaji):
        base = fr.base_title(title)
        if base and base not in queries:
            queries.append(base)
    scored: dict[int, tuple[float, dict]] = {}
    for query in queries[:2]:
        data = await _get(f"/search/{kind}", key, query=query, language="fr-FR", include_adult="false")
        for result in (data or {}).get("results", [])[:8]:
            score = score_result(result, info, kind)
            rid = int(result["id"])
            if rid not in scored or score > scored[rid][0]:
                scored[rid] = (score, result)
    ranked = sorted((item for item in scored.values() if item[0] >= MIN_SCORE), key=lambda item: -item[0])
    return [Match(kind=kind, id=int(r["id"]), name=r.get("name") or r.get("title") or "",
                  original_name=r.get("original_name") or r.get("original_title") or "",
                  overview=r.get("overview") or "", score=score, year=_year(r))
            for score, r in ranked[:limit]]


async def find_match(info: MediaInfo, key: str) -> Match | None:
    """La meilleure correspondance TMDB, ou None."""
    matches = await find_matches(info, key, limit=1)
    return matches[0] if matches else None


async def season_overview(match: Match, season: int, key: str) -> tuple[str, str]:
    """(nom, synopsis) français de la saison ; ('', '') si TMDB ne la connaît pas."""
    if match.kind != "tv" or season < 2:
        return "", ""
    try:
        data = await _get(f"/tv/{match.id}/season/{season}", key, language="fr-FR")
    except http.SourceError:
        return "", ""
    return (data or {}).get("name") or "", (data or {}).get("overview") or ""


async def english_title(match: Match, key: str) -> str:
    """Titre anglais de l'œuvre ; '' si TMDB n'en donne pas."""
    try:
        data = await _get(f"/{match.kind}/{match.id}", key, language="en-US")
    except http.SourceError:
        return ""
    return (data or {}).get("name") or (data or {}).get("title") or ""


async def age_rating(match: Match, key: str) -> str:
    """Classification d'âge (France, sinon États-Unis) ; '' si TMDB n'en donne pas."""
    path = "content_ratings" if match.kind == "tv" else "release_dates"
    try:
        data = await _get(f"/{match.kind}/{match.id}/{path}", key)
    except http.SourceError:
        return ""
    found = {}
    for item in (data or {}).get("results", []):
        values = [item.get("rating")] + [d.get("certification") for d in item.get("release_dates", [])]
        value = next((v for v in values if v), "")
        if value:
            found[item.get("iso_3166_1")] = value
    value = found.get("FR") or found.get("US") or ""
    return f"{value}+" if value.isdigit() else value


def _visuals_from(items: list[dict], kind: str, source: str, season: int = 0) -> list[Visual]:
    out = []
    for item in items or []:
        path = item.get("file_path")
        if not path or not item.get("width") or not item.get("height"):
            continue
        out.append(Visual(
            kind=kind, key=f"tmdb{path}", url=f"{IMG}/original{path}", preview_url=f"{IMG}/w780{path}",
            thumb_url=f"{IMG}/w342{path}", width=int(item["width"]), height=int(item["height"]),
            lang=item.get("iso_639_1") or "", source=source, season=season,
            vote=float(item.get("vote_average") or 0),
        ))
    return out


async def fetch_visuals(match: Match, key: str, season: int = 0) -> list[Visual]:
    """Toutes les images candidates : affiches de la saison, puis de l'œuvre, puis fonds."""
    visuals: list[Visual] = []
    if match.kind == "tv" and season >= 2:
        try:
            data = await _get(f"/tv/{match.id}/season/{season}/images", key, include_image_language=IMAGE_LANGS)
            visuals += _visuals_from((data or {}).get("posters"), POSTER, f"TMDB · Saison {season}", season)
        except http.SourceError:
            pass                      # saison inconnue de TMDB : on garde les visuels de l'œuvre
    data = await _get(f"/{match.kind}/{match.id}/images", key, include_image_language=IMAGE_LANGS)
    visuals += _visuals_from((data or {}).get("posters"), POSTER, "TMDB")
    visuals += _visuals_from((data or {}).get("backdrops"), BACKDROP, "TMDB")
    seen, unique = set(), []
    for v in visuals:
        if v.key not in seen:
            seen.add(v.key)
            unique.append(v)
    return unique


def info_from_result(result: dict, kind: str) -> MediaInfo:
    """Fiche minimale pour une œuvre hors AniList (séries et films occidentaux…)."""
    date = (result.get("first_air_date") or result.get("release_date") or "")
    y, m, d = (int(p) if p.isdigit() else 0 for p in (date.split("-") + ["", "", ""])[:3])
    return MediaInfo(
        provider="tmdb", tmdb_kind=kind, tmdb_id=int(result["id"]),
        title_fr=result.get("name") or result.get("title") or "",
        title_romaji=result.get("original_name") or result.get("original_title") or "",
        format="MOVIE" if kind == "movie" else "TV", start=(y, m, d), season_year=y,
        country=(result.get("origin_country") or [""])[0], synopsis=result.get("overview") or "",
        synopsis_lang="fr",
    )


async def search_titles(query: str, key: str, limit: int = 6) -> list[MediaInfo]:
    data = await _get("/search/multi", key, query=query, language="fr-FR", include_adult="false")
    out: list[MediaInfo] = []
    for result in (data or {}).get("results", []):
        if result.get("media_type") in ("tv", "movie"):
            out.append(info_from_result(result, result["media_type"]))
        if len(out) >= limit:
            break
    return out
