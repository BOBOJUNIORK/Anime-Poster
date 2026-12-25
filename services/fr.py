"""
services/fr.py
Tout ce qui passe en français : formats, pays, saisons, statuts, genres, thèmes,
dates, et deux utilitaires de titres (numéro de saison, titre de base).
Un mot inconnu reste tel quel (en anglais) plutôt que d'être deviné.
"""
from __future__ import annotations

import re

FORMATS = {
    "TV": "Série", "TV_SHORT": "Série courte", "MOVIE": "Film", "SPECIAL": "Spécial",
    "OVA": "OAV", "ONA": "ONA", "MUSIC": "Clip",
}
COUNTRIES = {"JP": "Japon", "CN": "Chine", "KR": "Corée du Sud", "TW": "Taïwan", "US": "États-Unis",
             "FR": "France", "GB": "Royaume-Uni", "CA": "Canada", "HK": "Hong Kong"}
SOURCES = {
    "MANGA": "Manga", "LIGHT_NOVEL": "Light novel", "NOVEL": "Roman", "ORIGINAL": "Original",
    "VISUAL_NOVEL": "Visual novel", "VIDEO_GAME": "Jeu vidéo", "GAME": "Jeu", "WEB_NOVEL": "Web novel",
    "DOUJINSHI": "Doujinshi", "ANIME": "Anime", "LIVE_ACTION": "Live action", "COMIC": "Comics",
    "MULTIMEDIA_PROJECT": "Projet multimédia", "PICTURE_BOOK": "Album illustré", "OTHER": "Autre",
}
STATUS = {"FINISHED": "Terminé", "RELEASING": "En cours", "NOT_YET_RELEASED": "À venir",
          "CANCELLED": "Annulé", "HIATUS": "En pause"}
SEASONS = {"WINTER": "hiver", "SPRING": "printemps", "SUMMER": "été", "FALL": "automne"}

GENRES = {
    "Action": "Action", "Adventure": "Aventure", "Comedy": "Comédie", "Drama": "Drame", "Ecchi": "Ecchi",
    "Fantasy": "Fantastique", "Horror": "Horreur", "Mahou Shoujo": "Magical girl", "Mecha": "Mecha",
    "Music": "Musique", "Mystery": "Mystère", "Psychological": "Psychologique", "Romance": "Romance",
    "Sci-Fi": "Science-fiction", "Slice of Life": "Tranche de vie", "Sports": "Sport",
    "Supernatural": "Surnaturel", "Thriller": "Thriller", "Historical": "Historique",
}
# Thèmes = étiquettes (tags) d'AniList. Seules celles-ci sont affichées en priorité.
THEMES = {
    "Martial Arts": "Arts martiaux", "Gender Bending": "Gender Bender", "Harem": "Harem",
    "Nostalgia": "Nostalgie", "School": "École", "Isekai": "Isekai", "Time Travel": "Voyage dans le temps",
    "Magic": "Magie", "Military": "Militaire", "Post-Apocalyptic": "Post-apocalyptique",
    "Super Power": "Super-pouvoirs", "Superhero": "Super-héros", "Vampire": "Vampires", "Zombie": "Zombies",
    "Demons": "Démons", "Gods": "Dieux", "Ghost": "Fantômes", "Survival": "Survie", "Space": "Espace",
    "Cyberpunk": "Cyberpunk", "Steampunk": "Steampunk", "Samurai": "Samouraï", "Ninja": "Ninja",
    "Pirates": "Pirates", "Detective": "Détective", "Idol": "Idols", "Reincarnation": "Réincarnation",
    "Video Games": "Jeux vidéo", "Virtual World": "Monde virtuel", "Cooking": "Cuisine",
    "Medical": "Médical", "Police": "Police", "Politics": "Politique", "War": "Guerre", "Revenge": "Vengeance",
    "Tragedy": "Tragédie", "Coming of Age": "Passage à l'âge adulte", "Love Triangle": "Triangle amoureux",
    "Yuri": "Yuri", "Yaoi": "Yaoi", "Shounen": "Shônen", "Shoujo": "Shôjo", "Seinen": "Seinen",
    "Josei": "Josei", "Kids": "Enfants", "Iyashikei": "Iyashikei", "Otaku Culture": "Culture otaku",
    "Anthropomorphism": "Anthropomorphisme", "Delinquents": "Délinquants", "Dystopian": "Dystopie",
    "Dragons": "Dragons", "Monster Girl": "Filles monstres", "Gore": "Gore", "Philosophy": "Philosophie",
    "Mythology": "Mythologie", "Fugitive": "Fugitifs", "Parody": "Parodie", "Satire": "Satire",
    "Slapstick": "Slapstick", "Kingdom": "Royaume", "Female Harem": "Harem inversé",
    "Teens' Love": "Amour adolescent", "Cultivation": "Cultivation", "Boarding School": "Pensionnat",
    "Chibi": "Chibi", "Crossdressing": "Travestissement", "Curses": "Malédiction",
}


def fmt_date(date: tuple[int, int, int]) -> str:
    """(2026, 10, 3) → 03/10/2026 · (2026, 10, 0) → 10/2026 · (2026, 0, 0) → 2026 · vide → ?"""
    y, m, d = date
    if not y:
        return "?"
    if not m:
        return str(y)
    if not d:
        return f"{m:02d}/{y}"
    return f"{d:02d}/{m:02d}/{y}"


# ── Titres ────────────────────────────────────────────────────────────────
_ROMAN = {"II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8}
_SEASON_PATTERNS = (
    re.compile(r"(\d+)\s*(?:st|nd|rd|th)\s+season", re.I),
    re.compile(r"\bseason\s*(\d+)", re.I),
    re.compile(r"\bsaison\s*(\d+)", re.I),
    re.compile(r"第\s*(\d+)\s*期"),
    re.compile(r"\bS(\d{1,2})\b"),
)
_ROMAN_END = re.compile(r"\s(II|III|IV|V|VI|VII|VIII)$")
_STRIP = (
    re.compile(r"\(\s*\d{4}\s*\)"),                                   # (2024)
    re.compile(r"[:\-–]?\s*\d+\s*(?:st|nd|rd|th)\s+season", re.I),
    re.compile(r"[:\-–]?\s*the\s+final\s+season", re.I),
    re.compile(r"[:\-–]?\s*(?:season|saison)\s*\d+", re.I),
    re.compile(r"[:\-–]?\s*(?:part|cour|partie)\s*\d+", re.I),
    re.compile(r"\s*第\s*\d+\s*期"),
    re.compile(r"\bS\d{1,2}\b"),
)


def season_number(*titles: str) -> int:
    """Numéro de saison deviné d'après les titres (1 si rien n'indique une suite)."""
    for title in titles:
        for pattern in _SEASON_PATTERNS:
            match = pattern.search(title or "")
            if match and int(match.group(1)) > 0:
                return int(match.group(1))
        match = _ROMAN_END.search((title or "").strip())
        if match:
            return _ROMAN[match.group(1)]
    return 1


def base_title(title: str) -> str:
    """« Ranma 1/2 (2024) 3rd Season » → « Ranma 1/2 » (sert à chercher l'œuvre et à nommer le groupe)."""
    out = title or ""
    for pattern in _STRIP:
        out = pattern.sub("", out)
    out = _ROMAN_END.sub("", out.strip())
    return re.sub(r"\s+", " ", out).strip(" :-–")


def clean_description(raw: str) -> str:
    """Synopsis AniList (HTML léger, mentions de source) → texte brut."""
    text = re.sub(r"<br\s*/?>", "\n", raw or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\(Source:[^)]*\)|\[Written by[^\]]*\]|\[Source:[^\]]*\]", "", text, flags=re.I)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def truncate(text: str, limit: int) -> str:
    """Coupe proprement à une fin de phrase (ou de mot) avant `limit` caractères."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    if end >= limit * 0.6:
        return cut[: end + 1]
    return cut.rsplit(" ", 1)[0].rstrip(",;:") + "…"
