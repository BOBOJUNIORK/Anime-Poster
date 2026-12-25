"""
services/media.py
Les deux objets que tout le bot échange :

  MediaInfo  la fiche d'une œuvre (titres, genres, studio…), venue d'AniList
             ou, pour une œuvre hors anime, de TMDB.
  Visual     une image candidate (affiche ou fond), avec sa taille réelle.

Le classement 4K / 1080p se fait au MÉGAPIXEL, pas à la hauteur, pour traiter
pareil les affiches (portrait) et les fonds (paysage) :

    4K     ≥ 5,0 Mpx   (2000×3000 = 6,0 · 3840×2160 = 8,3)
    1080p  ≥ 1,8 Mpx   (1920×1080 = 2,07 · 1400×2100 = 2,9)
    SD     en dessous  (1000×1500 = 1,5)
"""
from __future__ import annotations

from dataclasses import dataclass, field

TIER_4K = "4k"
TIER_1080 = "1080p"
TIER_SD = "sd"
MP_4K = 5.0
MP_1080 = 1.8
TIER_RANK = {TIER_4K: 2, TIER_1080: 1, TIER_SD: 0}
TIER_LABEL = {TIER_4K: "4K", TIER_1080: "1080p", TIER_SD: "SD"}

POSTER = "poster"
BACKDROP = "backdrop"
KIND_LABEL = {POSTER: "Affiche", BACKDROP: "Fond"}


def tier_of(width: int, height: int) -> str:
    megapixels = (width * height) / 1_000_000
    if megapixels >= MP_4K:
        return TIER_4K
    if megapixels >= MP_1080:
        return TIER_1080
    return TIER_SD


@dataclass(frozen=True, slots=True)
class Visual:
    kind: str                 # POSTER | BACKDROP
    key: str                  # identifiant stable (chemin TMDB, URL AniList) : anti-doublon
    url: str                  # image d'origine, pleine résolution
    preview_url: str          # ~780 px : aperçu après le choix
    thumb_url: str            # ~340 px : planche numérotée
    width: int = 0
    height: int = 0
    lang: str = ""            # "fr" | "ja" | "en" … ; "" = sans texte
    source: str = "TMDB"      # affiché dans la liste
    season: int = 0           # >0 : affiche propre à cette saison
    vote: float = 0.0

    @property
    def tier(self) -> str:
        return tier_of(self.width, self.height)

    @property
    def megapixels(self) -> float:
        return (self.width * self.height) / 1_000_000


@dataclass(slots=True)
class MediaInfo:
    provider: str = "anilist"             # "anilist" | "tmdb"
    anilist_id: int = 0
    tmdb_kind: str = ""                   # "tv" | "movie" | ""
    tmdb_id: int = 0
    # titres
    title_romaji: str = ""
    title_english: str = ""
    title_native: str = ""
    title_fr: str = ""                    # rempli après le rapprochement TMDB
    synonyms: list[str] = field(default_factory=list)
    # fiche
    format: str = ""                      # TV, MOVIE, OVA, ONA, SPECIAL, TV_SHORT, MUSIC
    country: str = ""                     # JP, CN, KR…
    episodes: int = 0
    duration: int = 0                     # minutes
    source: str = ""                      # MANGA, ORIGINAL, LIGHT_NOVEL…
    score: int = 0                        # note AniList sur 100 (0 = inconnue)
    age_rating: str = ""                  # « 16+ » (TMDB), "" = inconnue
    status: str = ""                      # FINISHED, RELEASING, NOT_YET_RELEASED…
    season: str = ""                      # WINTER, SPRING, SUMMER, FALL
    season_year: int = 0
    start: tuple[int, int, int] = (0, 0, 0)
    end: tuple[int, int, int] = (0, 0, 0)
    genres: list[str] = field(default_factory=list)
    themes: list[str] = field(default_factory=list)
    studios: list[tuple[int, str]] = field(default_factory=list)       # (id AniList, nom)
    streaming: list[tuple[str, str]] = field(default_factory=list)     # (site, url)
    official_sites: list[str] = field(default_factory=list)
    prequel_title: str = ""
    synopsis: str = ""
    synopsis_lang: str = ""               # "fr" | "en"
    anilist_synopsis: str = ""            # synopsis AniList d'origine (repli quand TMDB change de correspondance)
    cover_url: str = ""                   # AniList : image de repli
    banner_url: str = ""

    # Titre court pour les listes et les boutons
    @property
    def display_title(self) -> str:
        return self.title_fr or self.title_english or self.title_romaji or self.title_native or "?"

    @property
    def year(self) -> int:
        return self.season_year or self.start[0]

    @property
    def history_key(self) -> str:
        if self.anilist_id:
            return f"al:{self.anilist_id}"
        return f"tm:{self.tmdb_kind}{self.tmdb_id}"
