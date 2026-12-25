import asyncio
import io
import json
import os
import re
import tempfile
import unittest

from tests import _stubs  # noqa: F401  (doit rester le premier import)

from services import anilist, drafts, fr, http, imaging, infocard, tmdb, ui, usersettings, visuals
from services import publisher
from services.media import BACKDROP, POSTER, TIER_1080, TIER_4K, TIER_SD, MediaInfo, Visual, tier_of
from services.publisher import PublishError


def run(coro):
    return asyncio.run(coro)


def vis(w, h, kind=POSTER, lang="fr", season=0, vote=5.0, key=None):
    key = key or f"/{kind}{w}x{h}{lang}{season}.jpg"
    return Visual(kind, key, f"https://i/{key}", f"https://p/{key}", f"https://t/{key}", w, h, lang, "TMDB", season, vote)


def ranma() -> MediaInfo:
    """La fiche de la capture (valeurs saisies à la main : ce n'est pas une réponse réelle d'AniList)."""
    return MediaInfo(
        provider="anilist", anilist_id=1, title_romaji="Ranma 1/2 Season 3", title_english="Ranma ½ Season 3",
        title_native="らんま1/2 第3期", title_fr="Ranma ½", format="TV", country="JP", source="MANGA",
        status="NOT_YET_RELEASED", season="FALL", season_year=2026, start=(2026, 10, 3),
        genres=["Comedy", "Romance", "Supernatural"],
        themes=["Arts martiaux", "Gender Bender", "Harem", "Malédiction", "Nostalgie"],
        studios=[(1, "MAPPA")], streaming=[("Netflix", "https://netflix.com/x")],
        official_sites=["https://ranma-anime.jp", "https://ranma.example/fr"], prequel_title="Ranma ½ (2024)",
        synopsis="Ranma n'a toujours pas trouvé de solution à son problème de transformation.", synopsis_lang="fr",
    )


class Tiers(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(tier_of(2000, 3000), TIER_4K)
        self.assertEqual(tier_of(3840, 2160), TIER_4K)
        self.assertEqual(tier_of(1920, 1080), TIER_1080)
        self.assertEqual(tier_of(1400, 2100), TIER_1080)
        self.assertEqual(tier_of(1000, 1500), TIER_SD)
        self.assertEqual(tier_of(0, 0), TIER_SD)


class Selection(unittest.TestCase):
    def setUp(self):
        self.items = [vis(1000, 1500), vis(2000, 3000), vis(1400, 2100, lang="ja"), vis(3840, 2160, BACKDROP),
                      vis(1920, 1080, BACKDROP), vis(2000, 3000, lang="", key="/clean.jpg")]

    def test_default_1080_includes_4k_first(self):
        shown, note = visuals.select(self.items, quality="1080p", vtype="poster")
        self.assertEqual(note, "")
        self.assertEqual([v.tier for v in shown], [TIER_4K, TIER_4K, TIER_1080])
        self.assertTrue(all(v.kind == POSTER for v in shown))

    def test_4k_only(self):
        shown, _ = visuals.select(self.items, quality="4k", vtype="both")
        self.assertEqual({v.tier for v in shown}, {TIER_4K})

    def test_fallback_when_no_4k(self):
        shown, note = visuals.select([vis(1920, 1080, BACKDROP)], quality="4k", vtype="backdrop")
        self.assertEqual(len(shown), 1)
        self.assertIn("Aucun visuel 4K, voici du 1080p", note)

    def test_nothing(self):
        shown, note = visuals.select([vis(3840, 2160, BACKDROP)], quality="1080p", vtype="poster")
        self.assertEqual((shown, note), ([], ""))

    def test_language_filter_and_fallback(self):
        shown, _ = visuals.select(self.items, quality="all", vtype="poster", lang="ja")
        self.assertEqual([v.lang for v in shown], ["ja"])
        shown, note = visuals.select(self.items, quality="all", vtype="poster", lang="en")
        self.assertTrue(shown and "langue" in note)
        shown, _ = visuals.select(self.items, quality="all", vtype="poster", lang="none")
        self.assertEqual([v.lang for v in shown], [""])

    def test_season_posters_first(self):
        items = [vis(2000, 3000, season=0), vis(2000, 3000, season=3, key="/s3.jpg")]
        shown, _ = visuals.select(items, quality="1080p", vtype="poster")
        self.assertEqual(shown[0].season, 3)

    def test_pages_and_labels(self):
        page, n, pages = visuals.page_of(list(range(19)), 99, 8)
        self.assertEqual((page, n, pages), ([16, 17, 18], 2, 3))
        self.assertEqual(visuals.label(vis(2000, 3000, season=3)), "Affiche saison 3 · 2000×3000 · 4K · FR")
        self.assertIn("taille inconnue", visuals.label(vis(0, 0)))


class Titles(unittest.TestCase):
    def test_season_number(self):
        self.assertEqual(fr.season_number("Ranma ½ Season 3"), 3)
        self.assertEqual(fr.season_number("Ranma 1/2 (2024) 3rd Season"), 3)
        self.assertEqual(fr.season_number("らんま1/2 第3期"), 3)
        self.assertEqual(fr.season_number("Re:Zero 2nd Season"), 2)
        self.assertEqual(fr.season_number("Mob Psycho 100 III"), 3)
        self.assertEqual(fr.season_number("Naruto"), 1)
        self.assertEqual(fr.season_number("", ""), 1)

    def test_base_title(self):
        self.assertEqual(fr.base_title("Ranma ½ Season 3"), "Ranma ½")
        self.assertEqual(fr.base_title("Ranma 1/2 (2024) 3rd Season"), "Ranma 1/2")
        self.assertEqual(fr.base_title("Attack on Titan: The Final Season Part 2"), "Attack on Titan")
        self.assertEqual(fr.base_title("Mob Psycho 100 III"), "Mob Psycho 100")
        self.assertEqual(fr.base_title("Bleach"), "Bleach")

    def test_dates_truncate_description(self):
        self.assertEqual(fr.fmt_date((2026, 10, 3)), "03/10/2026")
        self.assertEqual(fr.fmt_date((2026, 10, 0)), "10/2026")
        self.assertEqual(fr.fmt_date((2026, 0, 0)), "2026")
        self.assertEqual(fr.fmt_date((0, 0, 0)), "?")
        self.assertEqual(fr.clean_description("A<br>B <i>c</i> (Source: MAL)"), "A\nB c")
        self.assertTrue(fr.truncate("Phrase une. " * 100, 100).endswith("."))
        self.assertEqual(fr.truncate("court", 100), "court")


def plain(html_text: str) -> str:
    return re.sub(r"<[^>]+>", "", html_text).replace("&amp;", "&")


class InfoCard(unittest.TestCase):
    def test_matches_screenshot(self):
        text = plain(infocard.info_text(ranma()))
        expected = [
            "Titre alternatif : Ranma ½ Saison 3 / Ranma ½ Season 3",
            "Titre original : Ranma 1/2 Season 3 / らんま1/2 第3期",
            "Série · Japon · ? épisodes × ? min",
            "Origine : Manga",
            "Diffusion : du 03/10/2026 au ? (À venir) · Saison : automne 2026",
            "Début de diffusion en simulcast/streaming : 10/2026",
            "Genres : Comédie - Romance - Surnaturel",
            "Thèmes : Arts martiaux - Gender Bender - Harem - Malédiction - Nostalgie",
            "Studio d'animation : MAPPA",
            "Simulcast / streaming : Netflix",
            "Site web officiel : Lien / Lien 2",
            "Groupe : Ranma ½",
            "Synopsis",
            "Il s'agit de la suite de « Ranma ½ (2024) ».",
        ]
        lines = text.split("\n")
        for line in expected:
            self.assertIn(line, lines)
        self.assertEqual([l for l in lines if l in expected], expected)       # même ordre que la capture

    def test_caption(self):
        self.assertEqual(infocard.caption(ranma()), "Ranma ½ Saison 3")

    def test_escaping_and_limits(self):
        info = ranma()
        info.title_english = "<script>&"
        info.synopsis = "x" * 9000
        text = infocard.info_text(info)
        self.assertNotIn("<script>", text)
        self.assertLessEqual(len(text), 4096)
        self.assertEqual(infocard.link("a", 'http://x/"y'), '<a href="http://x/&quot;y">a</a>')

    def test_missing_data_lines_omitted(self):
        bare = MediaInfo(title_romaji="X", format="MOVIE", duration=95, country="JP")
        text = plain(infocard.info_text(bare))
        self.assertIn("Film · Japon · 95 min", text)
        self.assertNotIn("Genres", text)
        self.assertNotIn("Synopsis", text)

    def test_english_synopsis_flagged(self):
        info = ranma()
        info.synopsis_lang, info.prequel_title = "en", ""
        self.assertIn("Synopsis (en anglais)", plain(infocard.info_text(info)))


def hells_paradise() -> MediaInfo:
    """Fiche de la 2e capture (valeurs saisies à la main)."""
    return MediaInfo(
        provider="anilist", anilist_id=2, title_romaji="Jigokuraku 2nd Season", title_english="Jigoku Raku 2nd Season",
        title_native="地獄楽 第二期", title_fr="Hell's Paradise", format="TV", country="JP", source="MANGA",
        status="NOT_YET_RELEASED", season="WINTER", season_year=2026, start=(2026, 1, 11),
        genres=["Action", "Drama", "Fantasy", "Historical", "Supernatural"],
        themes=["Arts martiaux", "Combats", "Ninjas"], studios=[(1, "MAPPA")],
        streaming=[("Crunchyroll", "https://cr"), ("Netflix", "https://nf")],
        official_sites=["https://a", "https://b"],
    )


class Platforms(unittest.TestCase):
    def tag(self, *sites):
        info = hells_paradise()
        info.streaming = [(s, "u") for s in sites]
        return infocard.platform_tag(info)

    def test_priority(self):
        self.assertEqual(self.tag("Netflix", "Crunchyroll", "ADN"), "#New_Crunchyroll")
        self.assertEqual(self.tag("ADN", "Netflix"), "#New_Netflix")
        self.assertEqual(self.tag("Animation Digital Network"), "#AnimesDigitalNetwork")
        self.assertEqual(self.tag("ADN"), "#AnimesDigitalNetwork")
        self.assertEqual(self.tag("Amazon"), "#AMZN")
        self.assertEqual(self.tag("Amazon Prime Video", "ADN"), "#AMZN")
        self.assertEqual(self.tag("Hulu", "Tubi"), "")            # inconnue : pas de hashtag inventé
        self.assertEqual(self.tag(), "")

    def test_vostfr_toggle(self):
        info = hells_paradise()
        self.assertEqual(infocard.caption(info, "compact", vostfr=False), "Hell's Paradise Saison 2 #New_Crunchyroll")
        self.assertEqual(infocard.caption(info, "classic", vostfr=True), "Hell's Paradise Saison 2")
        info.streaming = []
        self.assertEqual(infocard.caption(info, "spaced", vostfr=False), "Hell's Paradise Saison 2")
        self.assertEqual(usersettings.value_of({}, "vostfr"), "on")


class Styles(unittest.TestCase):
    def test_caption_styles(self):
        info = hells_paradise()
        self.assertEqual(infocard.caption(info), "Hell's Paradise Saison 2")
        self.assertEqual(infocard.caption(info, "compact"), "Hell's Paradise Saison 2 VOSTFR #New_Crunchyroll")
        info.streaming = [("Netflix", "u")]
        self.assertEqual(infocard.caption(info, "spaced"), "Hell's Paradise Saison 2 VOSTFR #New_Netflix")
        info.streaming = []
        self.assertEqual(infocard.caption(info, "compact"), "Hell's Paradise Saison 2 VOSTFR")

    def test_compact_matches_screenshot(self):
        text = infocard.info_text(hells_paradise(), "compact")
        self.assertNotIn("<b>", text)
        self.assertNotIn("\n\n", text)
        self.assertEqual(plain(text).split("\n"), [
            "Titre alternatif : Hell's Paradise Saison 2 / Jigoku Raku 2nd Season",
            "Titre original : Jigokuraku 2nd Season / 地獄楽 第二期",
            "Série · Japon · ? épisodes × ? min",
            "Origine : Manga",
            "Diffusion : du 11/01/2026 au ? (À venir) · Saison : hiver 2026",
            "Genres : Action - Drame - Fantastique - Historique - Surnaturel",
            "Thèmes : Arts martiaux - Combats - Ninjas",
            "Studio d'animation : MAPPA",
            "Site web officiel : Lien / Lien 2",
            "Groupe : Jigokuraku",
            "Synopsis",
            "Il s'agit de la seconde saison de la série animée Jigokuraku.",
        ])
        self.assertIn('<a href="https://a">Lien</a>', text)          # le site officiel reste cliquable
        self.assertNotIn("anilist.co", text)                         # aucun autre lien

    def test_spaced_has_blank_lines(self):
        text = plain(infocard.info_text(hells_paradise(), "spaced"))
        blocks = text.split("\n\n")
        self.assertEqual(blocks[0], "Titre alternatif : Hell's Paradise Saison 2 / Jigoku Raku 2nd Season")
        self.assertEqual(blocks[-2:], ["Synopsis", "Il s'agit de la seconde saison de la série animée Jigokuraku."])
        self.assertTrue(all("\n" not in b for b in blocks))

    def test_first_season_has_no_sentence_and_real_synopsis_follows(self):
        info = hells_paradise()
        info.title_english = info.title_romaji = "Jigokuraku"
        info.synopsis, info.synopsis_lang = "Gabimaru est un ninja.", "fr"
        text = plain(infocard.info_text(info, "compact"))
        self.assertTrue(text.endswith("Synopsis\nGabimaru est un ninja."))
        info.title_english = info.title_romaji = "Jigokuraku 3rd Season"
        text = plain(infocard.info_text(info, "compact"))
        self.assertTrue(text.endswith("Synopsis\nIl s'agit de la troisième saison de la série animée Jigokuraku.\nGabimaru est un ninja."))

    def test_option_exists(self):
        self.assertEqual(usersettings.value_of({}, "style"), "classic")
        self.assertEqual(set(usersettings.spec("style").choices), set(infocard.STYLES))
        self.assertEqual(usersettings.next_value({}, "style"), "compact")


RAW = {
    "id": 178005, "title": {"romaji": "Ranma 1/2 Season 3", "english": "Ranma ½ Season 3", "native": "らんま1/2 第3期"},
    "synonyms": [], "format": "TV", "status": "NOT_YET_RELEASED", "season": "FALL", "seasonYear": 2026,
    "episodes": None, "duration": None, "source": "MANGA", "countryOfOrigin": "JP",
    "genres": ["Comedy", "Romance"], "tags": [
        {"name": "Martial Arts", "rank": 90, "isMediaSpoiler": False, "isGeneralSpoiler": False},
        {"name": "Harem", "rank": 80, "isMediaSpoiler": False, "isGeneralSpoiler": False},
        {"name": "Some Spoiler", "rank": 99, "isMediaSpoiler": True, "isGeneralSpoiler": False},
        {"name": "Nostalgia", "rank": 10, "isMediaSpoiler": False, "isGeneralSpoiler": False}],
    "startDate": {"year": 2026, "month": 10, "day": 3}, "endDate": {"year": None, "month": None, "day": None},
    "studios": {"edges": [{"isMain": True, "node": {"id": 7, "name": "MAPPA", "isAnimationStudio": True}},
                          {"isMain": False, "node": {"id": 8, "name": "Autre", "isAnimationStudio": True}}]},
    "externalLinks": [{"site": "Netflix", "url": "https://n", "type": "STREAMING", "language": None},
                      {"site": "Netflix", "url": "https://n2", "type": "STREAMING", "language": None},
                      {"site": "Official Site", "url": "https://o", "type": "INFO", "language": "Japanese"},
                      {"site": "Twitter", "url": "https://t", "type": "SOCIAL", "language": None}],
    "description": "Texte<br>suite (Source: MAL)", "coverImage": {"extraLarge": "https://c.jpg"}, "bannerImage": None,
    "relations": {"edges": [{"relationType": "PREQUEL", "node": {"id": 1, "title": {"romaji": "R2", "english": "Ranma ½ (2024)"}}}]},
}


class Fakes:
    """Remplace le réseau : toute requête passe par ce faux."""

    def __init__(self, routes=None, statuses=None):
        self.routes, self.statuses, self.calls = routes or {}, list(statuses or []), []

    def fetch(self, method, url, body, headers, timeout):
        self.calls.append((method, url))
        if self.statuses:
            status = self.statuses.pop(0)
            if status != 200:
                return status, {"Retry-After": "0"}, b"{}"
        for needle, payload in self.routes.items():
            if needle in url:
                return 200, {}, json.dumps(payload).encode()
        return 404, {}, b"{}"


class Net(unittest.TestCase):
    def setUp(self):
        http.clear_cache()
        self._fetch, self._sleep = http._fetch, http._sleep

        async def no_sleep(_):
            return None

        http._sleep = no_sleep

    def tearDown(self):
        http._fetch, http._sleep = self._fetch, self._sleep
        http.clear_cache()

    def use(self, fake):
        http._fetch = fake.fetch
        return fake


class AniListTests(Net):
    def test_parse(self):
        m = anilist.parse_media(RAW)
        self.assertEqual(m.anilist_id, 178005)
        self.assertEqual(m.themes, ["Arts martiaux", "Harem"])                  # spoiler et rang faible exclus
        self.assertEqual(m.studios, [(7, "MAPPA")])                              # studio principal seul
        self.assertEqual(m.streaming, [("Netflix", "https://n")])                # dédoublonné
        self.assertEqual(m.official_sites, ["https://o"])
        self.assertEqual(m.prequel_title, "Ranma ½ (2024)")
        self.assertEqual(m.synopsis, "Texte\nsuite")
        self.assertEqual(m.episodes, 0)

    def test_search(self):
        fake = self.use(Fakes({"anilist": {"data": {"Page": {"media": [RAW]}}}}))
        found = run(anilist.search("ranma", 6))
        self.assertEqual(len(found), 1)
        self.assertEqual(fake.calls[0][0], "POST")


TV_RESULTS = {"results": [
    {"id": 1, "name": "Ranma ½", "original_name": "らんま1/2", "genre_ids": [16, 35], "origin_country": ["JP"],
     "popularity": 40, "overview": "Résumé FR"},
    {"id": 2, "name": "Ranma Pizza", "original_name": "Ranma Pizza", "genre_ids": [99], "origin_country": ["US"],
     "popularity": 900}]}
IMAGES = {"posters": [{"file_path": "/a.jpg", "width": 2000, "height": 3000, "iso_639_1": "fr", "vote_average": 5.5},
                      {"file_path": "/b.jpg", "width": 0, "height": 0}],
          "backdrops": [{"file_path": "/c.jpg", "width": 3840, "height": 2160, "iso_639_1": None, "vote_average": 6}]}


class TmdbTests(Net):
    def test_match_and_visuals(self):
        fake = self.use(Fakes({"/search/tv": TV_RESULTS, "/season/3/images": {"posters": [
            {"file_path": "/s3.jpg", "width": 2000, "height": 3000, "iso_639_1": "fr"}]},
            "/season/3": {"name": "Saison 3", "overview": "Résumé saison 3"}, "/tv/1/images": IMAGES}))
        info = ranma()
        match = run(tmdb.find_match(info, "k" * 32))
        self.assertEqual((match.kind, match.id, match.name), ("tv", 1, "Ranma ½"))
        self.assertIn("api_key=", fake.calls[0][1])
        name, overview = run(tmdb.season_overview(match, 3, "k" * 32))
        self.assertEqual(overview, "Résumé saison 3")
        found = run(tmdb.fetch_visuals(match, "k" * 32, 3))
        self.assertEqual([v.key for v in found], ["tmdb/s3.jpg", "tmdb/a.jpg", "tmdb/c.jpg"])   # image sans taille ignorée
        self.assertEqual(found[0].season, 3)
        self.assertTrue(found[1].url.endswith("/original/a.jpg"))
        self.assertEqual(found[2].kind, BACKDROP)

    def test_no_confident_match(self):
        self.use(Fakes({"/search/tv": {"results": [TV_RESULTS["results"][1]]}}))
        self.assertIsNone(run(tmdb.find_match(ranma(), "k" * 32)))

    def test_remake_beats_original_with_same_name(self):
        old = {"id": 10, "name": "Ranma ½", "original_name": "らんま1/2", "genre_ids": [16], "origin_country": ["JP"],
               "popularity": 80, "first_air_date": "1989-04-15"}
        new = {"id": 20, "name": "Ranma ½", "original_name": "らんま1/2", "genre_ids": [16], "origin_country": ["JP"],
               "popularity": 30, "first_air_date": "2024-10-05"}
        self.use(Fakes({"/search/tv": {"results": [old, new]}}))
        matches = run(tmdb.find_matches(ranma(), "k" * 32))
        self.assertEqual([m.id for m in matches], [20, 10])        # le remake d'abord, l'ancien en 2e choix
        self.assertEqual([m.year for m in matches], [2024, 1989])
        # une série plus récente que la saison demandée est écartée au profit d'une plus ancienne
        info = ranma()
        info.season_year, info.start = 2000, (2000, 1, 1)
        self.assertEqual(run(tmdb.find_matches(info, "k" * 32))[0].id, 10)

    def test_resolve_alternate_match(self):
        from services import lookup

        old = {"id": 10, "name": "Ranma ½", "original_name": "らんま1/2", "genre_ids": [16], "origin_country": ["JP"],
               "first_air_date": "1989-04-15", "overview": "Ancien"}
        new = {"id": 20, "name": "Ranma ½", "original_name": "らんま1/2", "genre_ids": [16], "origin_country": ["JP"],
               "first_air_date": "2024-10-05", "overview": "Remake"}
        self.use(Fakes({"/search/tv": {"results": [old, new]}, "/season/3/images": {"posters": []},
                        "/season/3": {"overview": ""}, "/tv/20/images": IMAGES, "/tv/10/images": {"posters": [
                            {"file_path": "/old.jpg", "width": 2000, "height": 3000}]}}))

        class Cfg:
            tmdb_key = "k" * 32

        info = ranma()
        info.anilist_synopsis = "English synopsis"
        first = run(lookup.resolve(info, Cfg, 0))
        self.assertEqual((first.matches[0].id, info.synopsis), (20, "Remake"))
        second = run(lookup.resolve(info, Cfg, 1))
        self.assertEqual((second.match_index, info.synopsis), (1, "Ancien"))
        self.assertIn("tmdb/old.jpg", [v.key for v in second.visuals])
        self.assertEqual(run(lookup.resolve(info, Cfg, 2)).match_index, 0)          # tour complet : on revient au début

    def test_bearer_token(self):
        params, headers = tmdb._auth("eyJabc")
        self.assertEqual(params, {})
        self.assertEqual(headers["Authorization"], "Bearer eyJabc")

    def test_lookup_resolve(self):
        from services import lookup

        self.use(Fakes({"/search/tv": TV_RESULTS, "/season/3/images": {"posters": []},
                        "/season/3": {"overview": ""}, "/tv/1/images": IMAGES}))

        class Cfg:
            tmdb_key = "k" * 32

        info = ranma()
        info.title_fr, info.synopsis_lang = "", "en"
        info.cover_url = "https://c.jpg"
        res = run(lookup.resolve(info, Cfg))
        self.assertTrue(res.matched)
        self.assertEqual(info.title_fr, "Ranma ½")
        self.assertEqual((info.synopsis, info.synopsis_lang), ("Résumé FR", "fr"))
        self.assertEqual(res.visuals[-1].source, "AniList")

        Cfg.tmdb_key = ""
        res = run(lookup.resolve(ranma(), Cfg))
        self.assertIn("Pas de clé TMDB", res.warning)


class HttpTests(Net):
    def test_retry_then_success(self):
        fake = self.use(Fakes({"x": {"ok": 1}}, statuses=[429, 503, 200]))
        self.assertEqual(run(http.get_json("https://x/y", name="T")), {"ok": 1})
        self.assertEqual(len(fake.calls), 3)

    def test_errors(self):
        self.use(Fakes(statuses=[401]))
        with self.assertRaises(http.SourceError) as ctx:
            run(http.get_json("https://x/y", name="TMDB"))
        self.assertIn("clé API", str(ctx.exception))
        http.clear_cache()
        self.use(Fakes(statuses=[500, 500, 500]))
        with self.assertRaises(http.SourceError):
            run(http.get_json("https://x/y", name="TMDB"))

    def test_cache(self):
        fake = self.use(Fakes({"x": {"ok": 1}}))
        run(http.get_json("https://x/y"))
        run(http.get_json("https://x/y"))
        self.assertEqual(len(fake.calls), 1)


class UiTests(unittest.TestCase):
    def test_callback_data_within_telegram_limit(self):
        info = ranma()
        shown = [vis(2000, 3000, key=f"/{i}.jpg") for i in range(19)]
        token = "AbCdEfG"
        panels = [
            ui.home_menu(True), ui.options_menu({}), ui.titles_panel("q", [info] * 6, token),
            ui.visuals_panel(info, shown, shown[8:16], 8, 1, 3, "1080p", "poster", token, "note"),
            ui.destination_panel(info, shown[0], "Mon canal", True, token, True),
            ui.destination_panel(info, shown[0], None, False, token),
            ui.visuals_panel(info, shown, shown[:8], 0, 0, 3, "4k", "both", token, source="Source", can_switch=True),
        ] + [ui.options_choice_menu({}, s.key) for s in usersettings.SETTINGS]
        for text, rows in panels:
            for row in rows:
                for label, data in row:
                    self.assertLessEqual(len(data.encode()), 64, data)
                    self.assertTrue(label)

    def test_caption_fits_telegram(self):
        info = ranma()
        shown = [vis(2000, 3000, key=f"/{i}.jpg") for i in range(10)]
        text, _ = ui.visuals_panel(info, shown, shown[:10], 0, 0, 1, "4k", "both", "tok", "⚠️ " + "n" * 400)
        self.assertLessEqual(len(text), 1024)

    def test_page_buttons(self):
        shown = [vis(2000, 3000, key=f"/{i}.jpg") for i in range(19)]
        _, rows = ui.visuals_panel(ranma(), shown, shown[8:16], 8, 1, 3, "1080p", "poster", "t")
        flat = [d for row in rows for _, d in row]
        self.assertIn("v:p:t:8", flat)
        self.assertIn("v:p:t:15", flat)
        self.assertIn("v:pg:t:0", flat)
        self.assertIn("v:pg:t:2", flat)

    def test_settings(self):
        self.assertEqual(usersettings.value_of({}, "quality"), "1080p")
        self.assertEqual(usersettings.value_of({"quality": "bad"}, "quality"), "1080p")
        self.assertEqual(usersettings.next_value({"send_file": "off"}, "send_file"), "on")
        self.assertIn("1080p et plus", usersettings.summary({}))


class Drafts(unittest.TestCase):
    def test_ttl_and_limits(self):
        now = [0.0]
        store = drafts.DraftStore(now=lambda: now[0])
        d = store.create(1, "q", [])
        self.assertIs(store.get(d.token), d)
        now[0] += drafts.DRAFT_TTL_S + 1
        self.assertIsNone(store.get(d.token))
        made = []
        for i in range(5):
            now[0] += 1
            made.append(store.create(1, f"q{i}", []))
        alive = [m for m in made if store.get(m.token)]
        self.assertEqual(len(alive), drafts.MAX_DRAFTS_PER_USER)
        self.assertEqual(alive, made[-3:])


def png_bytes(w, h, color=(200, 50, 50)):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


class Imaging(unittest.TestCase):
    def test_contact_sheet(self):
        from PIL import Image

        data = [png_bytes(200, 300), None, png_bytes(300, 200)]
        out = imaging.make_contact_sheet(data, [POSTER, POSTER, BACKDROP], ["4K", "1080p", "SD"], 5)
        img = Image.open(io.BytesIO(out))
        self.assertEqual(img.format, "JPEG")
        self.assertGreater(img.width, 300)
        only_posters = Image.open(io.BytesIO(imaging.make_contact_sheet([png_bytes(10, 15)] * 8, [POSTER] * 8, [""] * 8)))
        self.assertEqual(only_posters.size, (4 * 250 + 10, 2 * 370 + 10))
        with self.assertRaises(ValueError):
            imaging.make_contact_sheet([], [], [])

    def test_prepare_photo(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            small = os.path.join(tmp, "a.png")
            with open(small, "wb") as fh:
                fh.write(png_bytes(400, 600))
            self.assertEqual(imaging.prepare_photo(small, os.path.join(tmp, "o.jpg")), small)   # déjà bon : intact
            huge = os.path.join(tmp, "b.png")
            Image.new("RGB", (6000, 5000), (10, 200, 10)).save(huge, "PNG")
            out = imaging.prepare_photo(huge, os.path.join(tmp, "p.jpg"))
            with Image.open(out) as result:
                w, h = result.size
            self.assertLessEqual(w + h, 10000)
            self.assertLessEqual(os.path.getsize(out), imaging.PHOTO_MAX_BYTES)
            self.assertTrue(os.path.exists(huge))                                                # original conservé


class FakeMsg:
    def __init__(self, i):
        self.id = i


class FakeClient:
    def __init__(self, fail_on=None, flood=0):
        self.sent, self.deleted, self.fail_on, self.flood = [], [], fail_on, flood

    async def send_photo(self, chat, path, caption=""):
        self.sent.append("photo")
        return FakeMsg(1)

    async def send_message(self, chat, text, **kw):
        if self.flood:
            self.flood -= 1
            raise publisher.FloodWait(1)
        if self.fail_on == "info":
            raise publisher.RPCError("boom")
        self.sent.append(("info", kw))
        return FakeMsg(2)

    async def send_document(self, chat, path, **kw):
        self.sent.append("doc")
        return FakeMsg(3)

    async def delete_messages(self, chat, ids):
        self.deleted.extend(ids)


class Publisher(unittest.TestCase):
    def setUp(self):
        async def no_sleep(_):
            return None

        self._sleep, publisher._sleep = publisher._sleep, no_sleep

    def tearDown(self):
        publisher._sleep = self._sleep

    def test_order_and_file(self):
        c = FakeClient()
        res = run(publisher.publish_post(c, 5, photo_path="p", caption="c", info_html="<b>i</b>",
                                         preview_url="https://n", file_path="/tmp/f.jpg"))
        self.assertEqual([s if isinstance(s, str) else s[0] for s in c.sent], ["photo", "info", "doc"])
        self.assertEqual(res.message_ids, [1, 2, 3])

    def test_preview_disabled_when_no_url(self):
        c = FakeClient()
        run(publisher.publish_post(c, 5, photo_path="p", caption="c", info_html="i", preview_url=""))
        self.assertEqual(c.sent[1][1], {"disable_web_page_preview": True})

    def test_rollback_on_failure(self):
        c = FakeClient(fail_on="info")
        with self.assertRaises(PublishError):
            run(publisher.publish_post(c, 5, photo_path="p", caption="c", info_html="i"))
        self.assertEqual(c.deleted, [1])                    # l'affiche seule n'est pas laissée dans le canal

    def test_floodwait_retry(self):
        c = FakeClient(flood=2)
        res = run(publisher.publish_post(c, 5, photo_path="p", caption="c", info_html="i"))
        self.assertEqual(res.message_ids, [1, 2])
        c = FakeClient(flood=5)
        with self.assertRaises(PublishError):
            run(publisher.publish_post(c, 5, photo_path="p", caption="c", info_html="i"))
        self.assertEqual(c.deleted, [1])


class Config(unittest.TestCase):
    def test_config_and_colab_env(self):
        from core.config import cfg

        self.assertEqual(cfg.owner_id, 42)
        self.assertTrue(cfg.is_allowed(7))
        self.assertTrue(cfg.preview_url.startswith("https://"))
        import colab_launcher

        env = colab_launcher.collect_env({"API_ID": 1, "API_HASH": "h", "BOT_TOKEN": "1:x", "OWNER_ID": 2,
                                          "TMDB_API_KEY": "k"}, secret=lambda n, d="": "")
        self.assertEqual(env["TMDB_API_KEY"], "k")
        self.assertEqual(colab_launcher.validate(env), [])
        self.assertEqual(colab_launcher.missing_files(__import__("pathlib").Path(".")), [])


if __name__ == "__main__":
    unittest.main()
