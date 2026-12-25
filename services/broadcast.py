"""
services/broadcast.py
Diffusion d'un message à tous les utilisateurs. On COPIE le message de l'admin
(texte, image, vidéo… tel quel, sans « transféré de »), à un rythme sage pour
ne pas déclencher les limites de Telegram.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Awaitable, Callable

from pyrogram.errors import FloodWait

from services.cancel import CancelToken

log = logging.getLogger(__name__)

_sleep = asyncio.sleep  # remplaçable dans les tests


@dataclass(slots=True)
class BroadcastResult:
    total: int = 0
    sent: int = 0
    failed: int = 0       # a bloqué le bot, compte supprimé, etc.
    cancelled: bool = False


async def broadcast(
    client,
    user_ids: list[int],
    from_chat_id: int,
    message_id: int,
    *,
    cancel_token: CancelToken | None = None,
    on_progress: Callable[[BroadcastResult], Awaitable[None]] | None = None,
    delay: float = 0.06,
    progress_every: int = 20,
) -> BroadcastResult:
    result = BroadcastResult(total=len(user_ids))
    for index, user_id in enumerate(user_ids, start=1):
        if cancel_token is not None and cancel_token.cancelled:
            result.cancelled = True
            break
        for attempt in (1, 2):  # un seul réessai après un FloodWait
            try:
                await client.copy_message(user_id, from_chat_id, message_id)
                result.sent += 1
                break
            except FloodWait as wait:
                if attempt == 2:
                    result.failed += 1
                    break
                await _sleep(min(int(getattr(wait, "value", 0) or 0) + 1, 120))
            except Exception as exc:  # noqa: BLE001 — bot bloqué, utilisateur supprimé…
                log.debug("Broadcast : échec pour %s (%s)", user_id, exc)
                result.failed += 1
                break
        if on_progress is not None and (index % progress_every == 0):
            try:
                await on_progress(result)
            except Exception:  # noqa: BLE001
                log.exception("Callback de progression du broadcast en erreur")
        await _sleep(delay)
    return result
