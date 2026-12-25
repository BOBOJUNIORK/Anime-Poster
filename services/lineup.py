"""
services/lineup.py
/line_up : une liste de titres → une affiche par titre, publiées dans le canal.

  parse_titles   nettoie la liste collée (puces, jours, horaires, drapeaux…)
  publish_one    un titre : recherche → meilleure affiche → publication
  run_lineup     toute la liste, avec pause, arrêt et bilan

Aucun dialogue Telegram ici : voir plugins/line_up.py.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field

from services import history, http, imaging, infocard, lookup, usersettings
from services import visuals as vs
from services.errors import JobError
from services.media import POSTER, TIER_LABEL
from services.publisher import PublishError, publish_post

log = logging.getLogger(__name__)

MAX_TITLES = 100
MAX_TITLE_LEN = 100
PAUSE_S = 4.0                 # Telegram (canal) et AniList limitent le débit
MAX_SEND_FAILURES = 3         # 3 refus d'envoi d'affilée = problème de canal : on arrête
MAX_ORIGINAL = 60 * 1024 * 1024
ALLOWED_EXT = (".jpg", ".jpeg", ".png", ".webp")
_sleep = asyncio.sleep        # remplaçable dans les tests

# ── Lecture de la liste ───────────────────────────────────────────────────
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2744\uFE0F\u200D]")
_BULLET = re.compile(r"^\s*[•●▪‣◦]\s*")
_NUMBER = re.compile(r"^\s*(?:[-*]\s+|\d{1,3}[.)]\s+)")
_SCHEDULE = re.compile(r"\s+[—–-]\s*(?:\d{1,2}\s*h(?:\s*\d{2})?(?!\w)|dès\s+le\b).*$", re.I)
_DAYS = {"lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"}


def _is_heading(line: str) -> bool:
    bare = _EMOJI.sub("", line).strip(" :*_❞\"")
    low = bare.casefold()
    return (not any(c.isalnum() for c in bare)            # « --- », emojis seuls
            or low in _DAYS
            or "nouveautés" in low
            or bool(re.search(r"(?:^|·\s*)\d+\s+animes?$", low)))


def parse_titles(text: str) -> list[str]:
    """Un titre par ligne. Si la liste a des puces « • », seules ces lignes comptent
    (le reste, ce sont les en-têtes du planning)."""
    lines = (text or "").splitlines()
    bulleted = [l for l in lines if _BULLET.match(l)]
    out: list[str] = []
    seen: set[str] = set()
    for line in bulleted or lines:
        if not bulleted and _is_heading(line):
            continue
        title = _BULLET.sub("", line) if bulleted else _NUMBER.sub("", line)
        title = _SCHEDULE.sub("", title)
        title = _EMOJI.sub("", title)
        title = re.sub(r"\s*[—–]\s*$", "", title.strip())
        title = re.sub(r"\s*(?:…|\.{3})$", "", title)       # titre coupé dans le planning
        title = " ".join(title.split())[:MAX_TITLE_LEN]
        key = title.casefold()
        if title and any(c.isalnum() for c in title) and key not in seen:
            seen.add(key)
            out.append(title)
    return out


def _norm(text: str) -> str:
    return "".join(c for c in (text or "").casefold() if c.isalnum())


def best_candidate(query: str, candidates: list):
    """Le titre exactement égal s'il existe, sinon le premier résultat."""
    wanted = _norm(query)
    for info in candidates:
        names = (info.title_english, info.title_romaji, info.title_fr)
        if wanted and any(_norm(n) == wanted for n in names):
            return info
    return candidates[0]


# ── Publication ───────────────────────────────────────────────────────────
@dataclass(slots=True)
class Report:
    total: int = 0
    done: int = 0
    published: list[tuple[str, str, str]] = field(default_factory=list)   # (demandé, trouvé, qualité)
    skipped: list[str] = field(default_factory=list)                      # déjà dans le canal
    failed: list[tuple[str, str]] = field(default_factory=list)           # (demandé, raison)
    stopped: str = ""


async def publish_one(client, db, config, *, title: str, chat_id: int, user_id: int,
                      quality: str, settings: dict) -> tuple[str, str] | None:
    """(titre trouvé, qualité publiée), ou None si l'affiche est déjà dans le canal."""
    candidates = await lookup.search_media(title, config)
    if not candidates:
        raise JobError("introuvable")
    resolved = await lookup.resolve(best_candidate(title, candidates), config)
    info = resolved.info
    shown, _ = vs.select(resolved.visuals, quality=quality, vtype=POSTER,
                         lang=usersettings.value_of(settings, "lang"))
    if not shown:
        raise JobError("aucune affiche")
    visual = shown[0]
    key = f"{info.history_key}:{visual.key}"
    if await history.find_publication(db, key, chat_id):
        return None

    os.makedirs(config.download_dir, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix="lineup_", dir=config.download_dir)
    try:
        ext = os.path.splitext(visual.url.split("?")[0])[1].lower()
        original = os.path.join(workdir, "visuel" + (ext if ext in ALLOWED_EXT else ".jpg"))
        await http.download(visual.url, original, max_bytes=MAX_ORIGINAL)
        photo = await asyncio.to_thread(imaging.prepare_photo, original, os.path.join(workdir, "photo.jpg"))
        style = usersettings.value_of(settings, "style")
        send_info = usersettings.is_on(settings, "send_info")
        await publish_post(
            client, chat_id, photo_path=photo,
            caption=infocard.caption(info, style, usersettings.is_on(settings, "vostfr"), send_info),
            info_html=infocard.info_text(info, style) if send_info else "",
            preview_url=config.preview_url,
            file_path=original if usersettings.is_on(settings, "send_file") else None,
        )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    label = TIER_LABEL[visual.tier] if visual.width else "?"
    await history.record_publication(db, user_id=user_id, chat_id=chat_id, kind="visuel", video_id=key,
                                     title=info.display_title, quality=label)
    return info.display_title, label


async def run_lineup(client, db, config, titles: list[str], *, chat_id: int, user_id: int, quality: str,
                     settings: dict, cancel_token, on_progress) -> Report:
    """Publie les titres dans l'ordre. Un titre en échec n'arrête pas les suivants."""
    report = Report(total=len(titles))
    send_failures = 0
    for index, title in enumerate(titles):
        if cancel_token.cancelled:
            report.stopped = "arrêté par toi"
            break
        await on_progress(report, title)
        try:
            result = await publish_one(client, db, config, title=title, chat_id=chat_id, user_id=user_id,
                                       quality=quality, settings=settings)
        except PublishError as exc:
            report.failed.append((title, str(exc)))
            send_failures += 1
        except JobError as exc:
            report.failed.append((title, str(exc)))
        except Exception:  # noqa: BLE001
            log.exception("line_up : « %s » en erreur", title)
            report.failed.append((title, "erreur inattendue"))
        else:
            if result is None:
                report.skipped.append(title)
            else:
                report.published.append((title, *result))
                send_failures = 0
        report.done += 1
        if send_failures >= MAX_SEND_FAILURES:
            report.stopped = "Telegram refuse les envois"
            break
        if index < len(titles) - 1 and not cancel_token.cancelled:
            await _sleep(PAUSE_S)
    return report
