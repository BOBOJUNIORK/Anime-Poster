"""
services/publisher.py
Envoi du post dans un chat (canal ou privé), dans l'ordre de ta capture :

  1. l'affiche avec sa légende (le titre)      → send_photo
  2. la fiche (genres, studio, synopsis…)      → send_message, avec l'aperçu de lien
  3. (option) le fichier d'origine, non compressé → send_document

Un post est tout ou rien : si un envoi échoue, les messages déjà envoyés sont
supprimés (pas d'affiche orpheline dans le canal). FloodWait : on attend le
temps demandé puis on réessaie (3 essais).
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from pyrogram.errors import FloodWait, RPCError

from services.errors import JobError

log = logging.getLogger(__name__)

MAX_FLOOD_WAIT = 300
_sleep = asyncio.sleep      # remplaçable dans les tests


class PublishError(JobError):
    """L'envoi vers Telegram a échoué."""


@dataclass(slots=True)
class PostResult:
    message_ids: list[int] = field(default_factory=list)
    note: str = ""


async def _retry(call):
    """Exécute `call()` ; sur FloodWait attend puis réessaie (3 essais)."""
    for attempt in (1, 2, 3):
        try:
            return await call()
        except FloodWait as wait:
            delay = int(getattr(wait, "value", 0) or 0) + 1
            if attempt == 3 or delay > MAX_FLOOD_WAIT:
                raise PublishError("Telegram demande de ralentir. Réessaie dans quelques minutes.") from wait
            log.warning("FloodWait %ds à l'envoi (essai %d/3)", delay, attempt)
            await _sleep(delay)


def _explain(exc: RPCError) -> str:
    code = getattr(exc, "ID", "") or type(exc).__name__
    if any(word in code for word in ("FORBIDDEN", "ADMIN", "CHANNEL_PRIVATE", "WRITE")):
        return "Le bot n'a pas le droit de publier ici (est-il admin du canal avec « Publier des messages » ?)."
    if "PHOTO" in code or "IMAGE" in code:
        return "Telegram a refusé cette image."
    return f"Telegram a refusé l'envoi ({code})."


async def _send_info(client, chat_id: int, text: str, preview_url: str):
    """Envoie la fiche. L'aperçu de lien montre `preview_url` (ou rien si vide)."""
    try:
        from pyrogram.types import LinkPreviewOptions
    except ImportError:
        LinkPreviewOptions = None  # noqa: N806 — pyrofork ancien
    if LinkPreviewOptions is not None:
        try:
            options = LinkPreviewOptions(url=preview_url) if preview_url else LinkPreviewOptions(is_disabled=True)
            return await client.send_message(chat_id, text, link_preview_options=options)
        except TypeError:
            pass                                   # version qui ne connaît pas ces arguments
    kwargs = {} if preview_url else {"disable_web_page_preview": True}
    return await client.send_message(chat_id, text, **kwargs)


async def publish_post(
    client, chat_id: int, *, photo_path: str, caption: str, info_html: str = "",
    preview_url: str = "", file_path: str | None = None,
) -> PostResult:
    sent: list[int] = []
    result = PostResult()
    try:
        photo = await _retry(lambda: client.send_photo(chat_id, photo_path, caption=caption))
        sent.append(photo.id)
        if info_html:
            info = await _retry(lambda: _send_info(client, chat_id, info_html, preview_url))
            sent.append(info.id)
        if file_path:
            doc = await _retry(lambda: client.send_document(chat_id, file_path, force_document=True,
                                                            file_name=_pretty_name(file_path)))
            sent.append(doc.id)
    except PublishError:
        await _rollback(client, chat_id, sent)
        raise
    except RPCError as exc:
        await _rollback(client, chat_id, sent)
        raise PublishError(_explain(exc)) from exc
    except BaseException:                    # annulation, bug : on ne laisse rien d'à moitié publié
        await _rollback(client, chat_id, sent)
        raise
    result.message_ids = sent
    return result


def _pretty_name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


async def _rollback(client, chat_id: int, message_ids: list[int]) -> None:
    if not message_ids:
        return
    try:
        await client.delete_messages(chat_id, message_ids)
    except Exception:  # noqa: BLE001 — au pire un message reste ; on ne masque pas l'erreur d'origine
        log.warning("Retour arrière impossible pour %s dans %s", message_ids, chat_id)
