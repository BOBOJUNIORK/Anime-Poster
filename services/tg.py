"""
services/tg.py
Petits gestes Telegram qui échouent pour des raisons banales : modifier un
message identique, FloodWait, message supprimé. Ils ne doivent jamais faire
planter un handler.

Deux sortes de messages cohabitent dans ce bot :
  • texte pur (liste des titres)            → safe_edit
  • photo avec légende (planche de visuels) → safe_edit_caption / safe_edit_photo
"""
from __future__ import annotations

import logging

from pyrogram.errors import FloodWait, MessageNotModified, RPCError

from services import ui

log = logging.getLogger(__name__)


async def safe_edit(message, text: str, rows: ui.Rows | None = None) -> None:
    """Modifie un message texte (texte + clavier). `rows` vide/None retire le clavier."""
    try:
        await message.edit_text(text, reply_markup=ui.markup(rows) if rows else None)
    except MessageNotModified:
        pass
    except FloodWait as wait:
        log.warning("FloodWait %s pendant une modification de message", getattr(wait, "value", "?"))
    except RPCError as exc:
        log.warning("Modification de message impossible : %s", exc)


async def safe_edit_caption(message, caption: str, rows: ui.Rows | None = None) -> None:
    """Modifie la légende (et le clavier) d'un message photo."""
    try:
        await message.edit_caption(caption, reply_markup=ui.markup(rows) if rows else None)
    except MessageNotModified:
        pass
    except FloodWait as wait:
        log.warning("FloodWait %s pendant une modification de légende", getattr(wait, "value", "?"))
    except RPCError as exc:
        log.warning("Modification de légende impossible : %s", exc)


async def safe_edit_photo(message, photo_path: str, caption: str, rows: ui.Rows | None = None) -> bool:
    """Remplace l'image d'un message photo. False si Telegram refuse (le message reste tel quel)."""
    from pyrogram.types import InputMediaPhoto

    try:
        await message.edit_media(InputMediaPhoto(photo_path, caption=caption),
                                 reply_markup=ui.markup(rows) if rows else None)
        return True
    except MessageNotModified:
        return True
    except FloodWait as wait:
        log.warning("FloodWait %s pendant un changement d'image", getattr(wait, "value", "?"))
    except RPCError as exc:
        log.warning("Changement d'image impossible : %s", exc)
    return False


async def safe_delete(message) -> None:
    try:
        await message.delete()
    except RPCError:
        pass


async def safe_answer(callback, text: str = "", *, alert: bool = False) -> None:
    try:
        await callback.answer(text, show_alert=alert)
    except RPCError:
        pass
