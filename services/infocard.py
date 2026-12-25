"""
services/infocard.py
Le 2ᵉ message du post (la fiche) et la légende de l'affiche, d'après ta capture :

  Titre alternatif : Ranma ½ Saison 3 / Ranma ½ Season 3
  Titre original : Ranma 1/2 Season 3 / らんま1/2 第3期
  Série · Japon · ? épisodes × ? min
  Origine : Manga
  Diffusion : du 03/10/2026 au ? (À venir) · Saison : automne 2026
  Début de diffusion en simulcast/streaming : 10/2026
  Genres : … · Thèmes : … · Studio d'animation : …
  Simulcast / streaming : … · Site web officiel : Lien / Lien 2 · Groupe : …
  Synopsis …

Quatre styles (option « 🎨 Style d'affiche ») :

  classic  libellés en gras, mots cliquables (genres, studio, streaming…), pas de suffixe
  compact  texte brut, lignes collées, légende « Titre Saison 2 VOSTFR #New_Crunchyroll »
  spaced   comme compact, avec une ligne vide entre chaque champ
  manga    un seul message : toute la fiche en légende de l'image, synopsis repliable

Une ligne dont on n'a pas la donnée est simplement omise. Texte en HTML
(Telegram) : tout ce qui vient d'une source externe est échappé.
"""
from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse

from services import fr
from services.media import MediaInfo

MESSAGE_LIMIT = 4096
SYNOPSIS_LIMIT = 700
CAPTION_LIMIT = 1024
ANILIST_SEARCH = "https://anilist.co/search/anime"
STUDIO_URL = "https://anilist.co/studio/{}"

STYLES = ("classic", "compact", "spaced", "manga")
DEFAULT_STYLE = "classic"
_ORDINAL = {2: "seconde", 3: "troisième", 4: "quatrième", 5: "cinquième", 6: "sixième", 7: "septième"}


def esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def link(text: str, url: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}">{esc(text)}</a>'


def _search_url(**params) -> str:
    return f"{ANILIST_SEARCH}?{urllib.parse.urlencode(params)}"


def _rich(style: str) -> bool:
    """Style « classic » : gras et liens. Les autres styles : texte brut."""
    return style not in ("compact", "spaced")


def _field(label: str, value: str, rich: bool = True) -> str:
    return f"<b>{label} :</b> {value}" if rich else f"{label} : {value}"


def _lnk(text: str, url: str, rich: bool = True) -> str:
    """Lien cliquable en style classic ; texte simple sinon."""
    return link(text, url) if rich else esc(text)


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        key = (item or "").strip().casefold()
        if key and key not in seen:
            seen.add(key)
            out.append(item.strip())
    return out


# ── Titres ────────────────────────────────────────────────────────────────
def french_title(info: MediaInfo) -> str:
    """Titre français (TMDB) + « Saison N » quand l'œuvre est une suite."""
    base = (info.title_fr or "").strip()
    if not base:
        return ""
    n = fr.season_number(info.title_english, info.title_romaji)
    if n > 1 and "saison" not in base.lower() and not base.endswith(f" {n}"):
        return f"{base} Saison {n}"
    return base


def alt_titles(info: MediaInfo) -> list[str]:
    return _dedupe([french_title(info), info.title_english])


def original_titles(info: MediaInfo) -> list[str]:
    return _dedupe([info.title_romaji, info.title_native])


# Hashtag par plateforme, par ORDRE DE PRIORITÉ : la première trouvée gagne.
# Plateforme inconnue = pas de hashtag (on n'invente pas). Pour en ajouter une : une ligne ici.
PLATFORM_TAGS = (
    (re.compile(r"crunchyroll", re.I), "#New_Crunchyroll"),
    (re.compile(r"netflix", re.I), "#New_Netflix"),
    (re.compile(r"amazon|prime video|\bamzn\b", re.I), "#AMZN"),
    (re.compile(r"\badn\b|digital network", re.I), "#AnimesDigitalNetwork"),
)


def platform_tag(info: MediaInfo) -> str:
    """Hashtag de la plateforme : Crunchyroll > Netflix > Amazon > ADN (voir PLATFORM_TAGS), sinon ''."""
    sites = [site for site, _ in info.streaming]
    for pattern, tag in PLATFORM_TAGS:
        if any(pattern.search(site) for site in sites):
            return tag
    return ""


# ── Style « manga » ───────────────────────────────────────────────────────
_MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
           "septembre", "octobre", "novembre", "décembre")
_VO = {"JP": "Japonais", "CN": "Chinois", "KR": "Coréen"}


def _fancy(text: str, upper: int, lower: int, digit: int = 0) -> str:
    """Lettres Unicode « grasses » ; les accents restent posés sur la lettre."""
    out = []
    for char in unicodedata.normalize("NFD", text):
        if "A" <= char <= "Z":
            char = chr(upper + ord(char) - ord("A"))
        elif "a" <= char <= "z":
            char = chr(lower + ord(char) - ord("a"))
        elif digit and "0" <= char <= "9":
            char = chr(digit + ord(char) - ord("0"))
        out.append(char)
    return unicodedata.normalize("NFC", "".join(out))


def _serif(text: str) -> str:
    return _fancy(text, 0x1D400, 0x1D41A)


def _label(text: str) -> str:
    return _fancy(text, 0x1D63C, 0x1D656)


def _long_date(date: tuple[int, int, int]) -> str:
    year, month, day = date
    if not month:
        return str(year)
    prefix = ("1er " if day == 1 else f"{day} ") if day else ""
    return f"{prefix}{_MONTHS[month - 1]} {year}"


def _visible_length(text: str) -> int:
    """Longueur comptée par Telegram : le texte sans les balises HTML."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text)))


def manga_caption(info: MediaInfo, vostfr: bool = True, full: bool = True) -> str:
    title = fr.base_title(info.title_fr or info.title_english or info.title_romaji) or info.display_title
    head = ["━━━━【✧】━━━━━━", _serif(title.upper())]
    # Japonais / romaji entre parenthèses seulement s'il n'existe pas de titre anglais.
    english = fr.base_title(info.title_english)
    if english:
        originals = [english] if english.casefold() != title.casefold() else []
    else:
        originals = _dedupe([fr.base_title(info.title_native), fr.base_title(info.title_romaji)])
    if originals:
        head.append(f"({' / '.join(originals)})")
    if info.format == "MOVIE":
        season = _serif("FILM")
    else:
        season = f"{_serif('SAISON')} {fr.season_number(info.title_english, info.title_romaji)}"
    head.append(f"     {season}" + (f" ({info.year})" if info.year else ""))
    head.append("━━━━【★】━━━━━━")

    genres = _dedupe([fr.GENRES.get(g, g) for g in info.genres] + info.themes)
    fields = []
    if info.episodes and info.format != "MOVIE":
        plural = "s" if info.episodes > 1 else ""
        about = "" if info.status == "FINISHED" else " environ"
        fields.append(("EPIS", f"{info.episodes} épisode{plural}{about}"))
    audio = [f"{_VO[info.country]} (VO)"] if info.country in _VO else []
    if vostfr:
        audio.append("VOSTFR disponible selon la plateforme")
    if audio:
        fields.append(("AUD", " ; ".join(audio)))
    if info.start[0]:
        fields.append(("DIFF", _long_date(info.start)))
    if info.streaming:
        fields.append(("STREAM", " / ".join(_dedupe([s for s, _ in info.streaming])[:3])))
    if info.score:                              # pas de note avant diffusion : on n'en invente pas
        stars = min(5, max(1, int(info.score / 20 + 0.5)))
        extra = f" ({' / '.join(g.lower() for g in genres[:4])})" if genres else ""
        fields.append(("NOT", "★" * stars + "☆" * (5 - stars) + extra))
    if info.age_rating:
        fields.append(("AGE", info.age_rating))
    if genres:
        fields.append(("GER", " / ".join(genres[:6])))

    lines = head + [f"✦ {_label(name)} : {value}" for name, value in fields] + ["━━━━━━━━━━━━━━━━"]
    if not full:
        lines = head[:-1]
    card = "\n".join(esc(line) for line in lines)
    if not full or not info.synopsis:
        return card

    name = "SYNOPSIS" if info.synopsis_lang != "en" else "SYNOPSIS (EN)"
    heading = f"\n<blockquote>💫 {_label(name)} :</blockquote>\n"
    room = CAPTION_LIMIT - _visible_length(card + heading) - 5
    if room < 40:
        return card
    synopsis = fr.truncate(info.synopsis, room)
    return f"{card}{heading}<blockquote expandable>{esc(synopsis)}</blockquote>"


def caption(info: MediaInfo, style: str = DEFAULT_STYLE, vostfr: bool = True, full: bool = True) -> str:
    """Légende de l'affiche : le titre (« Ranma ½ Saison 3 »), et en styles compact/spaced
    « Hell's Paradise Saison 2 VOSTFR #New_Crunchyroll ». `vostfr=False` retire le mot VOSTFR.
    En style manga, la légende EST la fiche (`full=False` : titre seul)."""
    if style == "manga":
        return manga_caption(info, vostfr, full)
    title = french_title(info) or info.title_english or info.title_romaji or info.title_native
    if not _rich(style):
        tag = platform_tag(info)
        title = " ".join(part for part in (title, "VOSTFR" if vostfr else "", tag) if part)
    return esc(fr.truncate(title, CAPTION_LIMIT))


# ── Fiche ─────────────────────────────────────────────────────────────────
def _format_line(info: MediaInfo, rich: bool = True) -> str:
    parts = []
    fmt = fr.FORMATS.get(info.format)
    if fmt:
        parts.append(_lnk(fmt, _search_url(format=info.format), rich))
    country = fr.COUNTRIES.get(info.country, info.country)
    if country:
        parts.append(_lnk(country, _search_url(country=info.country), rich) if info.country in fr.COUNTRIES
                     else esc(country))
    if info.format == "MOVIE":
        parts.append(f"{info.duration} min" if info.duration else "? min")
    elif info.format or info.episodes or info.duration:
        eps = f"{info.episodes} épisode{'s' if info.episodes > 1 else ''}" if info.episodes else "? épisodes"
        parts.append(f"{eps} × {info.duration if info.duration else '?'} min")
    return " · ".join(parts)


def _broadcast_line(info: MediaInfo, rich: bool = True) -> str:
    if not info.start[0]:
        return ""
    status = fr.STATUS.get(info.status, "")
    if info.format == "MOVIE":
        text = f"le {fr.fmt_date(info.start)}"
    else:
        text = f"du {fr.fmt_date(info.start)} au {fr.fmt_date(info.end)}"
    if status:
        text += f" ({status})"
    line = _field("Diffusion", esc(text), rich)
    if info.season in fr.SEASONS and info.season_year:
        label = f"{fr.SEASONS[info.season]} {info.season_year}"
        line += " · " + _field("Saison", _lnk(label, _search_url(season=info.season, year=info.season_year), rich), rich)
    return line


def _group(info: MediaInfo, rich: bool = True) -> str:
    if rich:
        return fr.base_title(info.title_fr or info.title_english or info.title_romaji)
    return fr.base_title(info.title_romaji or info.title_english or info.title_fr)


def _season_sentence(info: MediaInfo, group: str) -> str:
    """« Il s'agit de la seconde saison de la série animée Jigokuraku. » (suites seulement)."""
    n = fr.season_number(info.title_english, info.title_romaji)
    if n < 2 or not group:
        return ""
    return f"Il s'agit de la {_ORDINAL.get(n, f'{n}ᵉ')} saison de la série animée {group}."


def info_text(info: MediaInfo, style: str = DEFAULT_STYLE) -> str:
    """La fiche complète, prête à envoyer en parse_mode HTML (≤ 4096 caractères).
    Vide en style manga : tout est déjà dans la légende."""
    if style == "manga":
        return ""
    rich = _rich(style)
    lines: list[str] = []
    alt = alt_titles(info)
    if alt:
        lines.append(_field("Titre alternatif", esc(" / ".join(alt)), rich))
    orig = original_titles(info)
    if orig:
        lines.append(_field("Titre original", esc(" / ".join(orig)), rich))
    fmt = _format_line(info, rich)
    if fmt:
        lines.append(fmt)
    if info.source in fr.SOURCES:
        lines.append(_field("Origine", _lnk(fr.SOURCES[info.source], _search_url(source=info.source), rich), rich))
    broadcast = _broadcast_line(info, rich)
    if broadcast:
        lines.append(broadcast)
    if rich and info.streaming and info.start[0]:        # compact/spaced : la plateforme est dans la légende
        lines.append(_field("Début de diffusion en simulcast/streaming",
                            esc(fr.fmt_date((info.start[0], info.start[1], 0)))))
    if info.genres:
        genres = [_lnk(fr.GENRES.get(g, g), _search_url(genres=g), rich) for g in info.genres]
        lines.append(_field("Genres", " - ".join(genres), rich))
    if info.themes:
        raw = {v: k for k, v in fr.THEMES.items()}
        themes = [_lnk(t, _search_url(tags=raw.get(t, t)), rich) for t in info.themes]
        lines.append(_field("Thèmes", " - ".join(themes), rich))
    if info.studios:
        label = "Studio d'animation" if len(info.studios) == 1 else "Studios d'animation"
        lines.append(_field(label, " - ".join(_lnk(n, STUDIO_URL.format(i), rich) for i, n in info.studios), rich))
    if rich and info.streaming:
        lines.append(_field("Simulcast / streaming", " - ".join(link(s, u) for s, u in info.streaming)))
    if info.official_sites:                              # les liens officiels restent cliquables dans tous les styles
        sites = [link("Lien" if i == 0 else f"Lien {i + 1}", u) for i, u in enumerate(info.official_sites[:4])]
        lines.append(_field("Site web officiel", " / ".join(sites), rich))
    group = _group(info, rich)
    if group:
        lines.append(_field("Groupe", _lnk(group, _search_url(search=group), rich), rich))

    sep = "\n\n" if style == "spaced" else "\n"
    label = "Synopsis" if info.synopsis_lang != "en" else "Synopsis (en anglais)"
    if rich:
        note = f"<i>Il s'agit de la suite de « {esc(info.prequel_title)} ».</i>\n\n" if info.prequel_title else ""
        intro = note
    else:
        sentence = _season_sentence(info, group)
        intro = f"{sentence}{sep}" if sentence and info.synopsis else sentence
    synopsis_limit = SYNOPSIS_LIMIT

    def assemble(limit: int) -> str:
        synopsis = fr.truncate(info.synopsis, limit) if info.synopsis and limit > 0 else ""
        body = f"{intro}{esc(synopsis)}"
        if not body.strip():
            return sep.join(lines)
        glue = "\n" if rich or style == "compact" else "\n\n"
        return sep.join(lines) + sep + label + glue + body.rstrip() if lines else label + glue + body.rstrip()

    text = assemble(synopsis_limit)
    if len(text) > MESSAGE_LIMIT:                        # filet de sécurité : on raccourcit le synopsis
        text = assemble(max(0, synopsis_limit - (len(text) - MESSAGE_LIMIT) - 50))
    return text[:MESSAGE_LIMIT]
