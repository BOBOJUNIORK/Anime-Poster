"""
services/visuals.py
Filtrer et classer les visuels selon les options de la personne :

  qualité   « 4k » (4K seulement) · « 1080p » (1080p et plus) · « all » (tout)
  type      « poster » · « backdrop » · « both »
  langue    « any » · « fr » · « en » · « ja » · « none » (image sans texte)

Si rien ne correspond, on ASSOUPLIT (4K → 1080p → tout, langue → toutes) et on
le dit : mieux vaut un visuel un peu plus petit qu'une liste vide.
"""
from __future__ import annotations

from services.media import (BACKDROP, KIND_LABEL, POSTER, TIER_1080, TIER_4K, TIER_LABEL, TIER_RANK,
                            TIER_SD, Visual)

QUALITIES = ("4k", "1080p", "all")
TYPES = ("poster", "backdrop", "both")
LANGS = ("any", "fr", "en", "ja", "none")
LANG_ORDER = {"fr": 0, "ja": 1, "en": 2, "": 3}
_MIN_TIER = {"4k": TIER_4K, "1080p": TIER_1080, "all": TIER_SD}
_LOWER = {"4k": "1080p", "1080p": "all"}
_QUALITY_NAME = {"4k": "4K", "1080p": "1080p", "all": "toutes qualités"}


def _sort_key(v: Visual):
    return (-TIER_RANK[v.tier], 0 if v.season else 1, LANG_ORDER.get(v.lang, 3), -v.vote, -v.megapixels)


def _by_type(visuals: list[Visual], vtype: str) -> list[Visual]:
    if vtype == "poster":
        return [v for v in visuals if v.kind == POSTER]
    if vtype == "backdrop":
        return [v for v in visuals if v.kind == BACKDROP]
    return list(visuals)


def _by_lang(visuals: list[Visual], lang: str) -> list[Visual]:
    if lang == "any":
        return list(visuals)
    wanted = "" if lang == "none" else lang
    return [v for v in visuals if v.lang == wanted]


def _by_quality(visuals: list[Visual], quality: str) -> list[Visual]:
    floor = TIER_RANK[_MIN_TIER[quality]]
    return [v for v in visuals if TIER_RANK[v.tier] >= floor]


def select(visuals: list[Visual], *, quality: str = "1080p", vtype: str = "poster",
           lang: str = "any") -> tuple[list[Visual], str]:
    """(visuels triés, note à afficher si on a dû assouplir un critère)."""
    quality = quality if quality in QUALITIES else "1080p"
    vtype = vtype if vtype in TYPES else "poster"
    lang = lang if lang in LANGS else "any"
    notes: list[str] = []

    pool = _by_type(visuals, vtype)
    if lang != "any":
        narrowed = _by_lang(pool, lang)
        if narrowed:
            pool = narrowed
        else:
            notes.append("aucun visuel dans cette langue, toutes langues affichées")
    asked = quality
    while quality:
        found = _by_quality(pool, quality)
        if found:
            break
        quality = _LOWER.get(quality, "")
    else:
        found = []
    if found and quality != asked:
        notes.append(f"aucun visuel {_QUALITY_NAME[asked]}, voici du {_QUALITY_NAME[quality]}")
    found.sort(key=_sort_key)
    text = " · ".join(notes)
    note = f"⚠️ {text[:1].upper()}{text[1:]}." if notes and found else ""
    return found, note


def label(v: Visual) -> str:
    """« Affiche · 2000×3000 · 4K · FR » — une ligne par visuel dans la liste."""
    parts = [KIND_LABEL.get(v.kind, v.kind)]
    if v.season:
        parts[0] += f" saison {v.season}"
    if v.width and v.height:
        parts.append(f"{v.width}×{v.height}")
        parts.append(TIER_LABEL[v.tier])
    else:
        parts.append("taille inconnue")
    parts.append(v.lang.upper() if v.lang else "sans texte")
    return " · ".join(parts)


def page_of(items: list, page: int, per_page: int) -> tuple[list, int, int]:
    """(éléments de la page, page corrigée, nombre de pages)."""
    pages = max(1, -(-len(items) // per_page))
    page = max(0, min(page, pages - 1))
    return items[page * per_page:(page + 1) * per_page], page, pages
