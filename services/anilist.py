"""
services/anilist.py
Recherche d'œuvres sur AniList (GraphQL, gratuit, sans clé) : une seule requête
renvoie déjà tout ce qu'il faut pour la fiche (titres, genres, studio, liens…).
Les contenus adultes sont exclus.
"""
from __future__ import annotations

from services import fr, http
from services.media import MediaInfo

URL = "https://graphql.anilist.co"

_QUERY = """
query ($search: String, $perPage: Int) {
  Page(perPage: $perPage) {
    media(search: $search, type: ANIME, isAdult: false, sort: SEARCH_MATCH) {
      id
      title { romaji english native }
      synonyms
      format status season seasonYear episodes duration source(version: 3) countryOfOrigin
      genres averageScore
      tags { name rank isMediaSpoiler isGeneralSpoiler }
      startDate { year month day }
      endDate { year month day }
      studios { edges { isMain node { id name isAnimationStudio } } }
      externalLinks { site url type language }
      description(asHtml: false)
      coverImage { extraLarge }
      bannerImage
      relations { edges { relationType node { id title { romaji english } } } }
    }
  }
}
"""

MAX_THEMES = 5
MIN_TAG_RANK = 50


def _date(d: dict | None) -> tuple[int, int, int]:
    d = d or {}
    return (d.get("year") or 0, d.get("month") or 0, d.get("day") or 0)


def _themes(tags: list[dict]) -> list[str]:
    usable = [t for t in tags or [] if not t.get("isMediaSpoiler") and not t.get("isGeneralSpoiler")
              and (t.get("rank") or 0) >= MIN_TAG_RANK]
    usable.sort(key=lambda t: -(t.get("rank") or 0))
    translated = [fr.THEMES[t["name"]] for t in usable if t["name"] in fr.THEMES]
    if translated:
        return translated[:MAX_THEMES]
    return [t["name"] for t in usable[:3]]          # rien de traduisible : on garde l'original


def parse_media(m: dict) -> MediaInfo:
    title = m.get("title") or {}
    studios = [(e["node"]["id"], e["node"]["name"]) for e in (m.get("studios") or {}).get("edges", [])
               if e.get("isMain") and e["node"].get("isAnimationStudio", True)]
    links = m.get("externalLinks") or []
    streaming, seen = [], set()
    for link in links:
        if link.get("type") == "STREAMING" and link.get("site") and link["site"] not in seen:
            seen.add(link["site"])
            streaming.append((link["site"], link["url"]))
    official = [l["url"] for l in links if l.get("type") == "INFO" and l.get("site") == "Official Site"]
    prequel = ""
    for edge in (m.get("relations") or {}).get("edges", []):
        if edge.get("relationType") == "PREQUEL":
            t = edge["node"].get("title") or {}
            prequel = t.get("english") or t.get("romaji") or ""
            break
    return MediaInfo(
        provider="anilist", anilist_id=int(m["id"]),
        title_romaji=title.get("romaji") or "", title_english=title.get("english") or "",
        title_native=title.get("native") or "", synonyms=list(m.get("synonyms") or [])[:6],
        format=m.get("format") or "", country=m.get("countryOfOrigin") or "",
        episodes=m.get("episodes") or 0, duration=m.get("duration") or 0, source=m.get("source") or "",
        status=m.get("status") or "", season=m.get("season") or "", season_year=m.get("seasonYear") or 0,
        start=_date(m.get("startDate")), end=_date(m.get("endDate")),
        genres=list(m.get("genres") or []), score=m.get("averageScore") or 0, themes=_themes(m.get("tags") or []),
        studios=studios, streaming=streaming, official_sites=official, prequel_title=prequel,
        synopsis=fr.clean_description(m.get("description") or ""), synopsis_lang="en",
        anilist_synopsis=fr.clean_description(m.get("description") or ""),
        cover_url=((m.get("coverImage") or {}).get("extraLarge")) or "", banner_url=m.get("bannerImage") or "",
    )


async def search(query: str, limit: int = 6) -> list[MediaInfo]:
    data = await http.post_json(URL, {"query": _QUERY, "variables": {"search": query, "perPage": limit}},
                                name="AniList")
    items = (((data or {}).get("data") or {}).get("Page") or {}).get("media") or []
    return [parse_media(m) for m in items]
