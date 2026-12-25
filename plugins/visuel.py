"""
plugins/visuel.py — la recherche de visuels, de bout en bout.

  /visuel Ranma 1/2   (ou /poster /affiche /v, ou simplement le titre en texte)
    1. liste des œuvres trouvées         → boutons 1-2-3…   (v:t)
    2. planche numérotée des visuels     → boutons 1-2-3…   (v:p), pages, filtres 4K/1080p
    3. « où l'envoyer ? » canal / ici    → publication      (v:d)

Le résultat publié : l'affiche avec son titre, puis la fiche (services/infocard.py).
Toute la logique de données est dans services/ (lookup, visuals, infocard…) : ce
fichier ne fait que dialoguer avec Telegram.
"""
import asyncio
import logging
import os
import shutil

from pyrogram import Client, filters
from pyrogram.errors import RPCError

from core.config import cfg
from core.session import get_db
from services import channels, guard, history, http, imaging, infocard, lookup, tg, ui, usersettings
from services import access
from services import visuals as vs
from services.drafts import awaiting, drafts
from services.errors import JobError
from services.media import TIER_LABEL
from services.publisher import publish_post

log = logging.getLogger(__name__)

COMMANDS = ["visuel", "visuels", "poster", "affiche", "v"]
MAX_QUERY = 100
ALLOWED_EXT = (".jpg", ".jpeg", ".png", ".webp")
MAX_ORIGINAL = 60 * 1024 * 1024
GENERIC_ERROR = "❌ Une erreur inattendue est survenue. Réessaie dans un instant."


# ── Affichage : texte ou photo ────────────────────────────────────────────
def _is_photo(message) -> bool:
    return getattr(message, "photo", None) is not None


async def _say(message, text: str, rows=None) -> None:
    """Modifie le message courant, qu'il soit un texte ou une photo."""
    if _is_photo(message):
        await tg.safe_edit_caption(message, ui.fit_caption(text), rows)
    else:
        await tg.safe_edit(message, text, rows)


async def _present(client, message, photo_path: str, caption: str, rows):
    """Montre `photo_path` avec ses boutons : on modifie la photo en place si possible,
    sinon on envoie un nouveau message et on supprime l'ancien. Retourne le message affiché."""
    caption = ui.fit_caption(caption)
    if _is_photo(message) and await tg.safe_edit_photo(message, photo_path, caption, rows):
        return message
    sent = await client.send_photo(message.chat.id, photo_path, caption=caption, reply_markup=ui.markup(rows))
    await tg.safe_delete(message)
    return sent


# ── Recherche ─────────────────────────────────────────────────────────────
@Client.on_message(filters.command(COMMANDS) & filters.private)
async def search_command(client, message):
    if not await guard.check_user(message):
        return
    query = " ".join(message.command[1:]).strip()
    if not query:
        await message.reply_text(
            "🖼 Envoie le nom après la commande, par exemple :\n<code>/visuel Ranma 1/2</code>\n"
            "Tu peux aussi écrire directement le titre.")
        return
    await _run_search(client, message, query)


@Client.on_message(filters.private & filters.incoming & filters.text, group=6)
async def free_text(client, message):
    """Un texte sans commande = une recherche (sauf si un admin est en train de saisir autre chose)."""
    user = message.from_user
    text = (message.text or "").strip()
    if user is None or not text or text.startswith("/") or awaiting.get(user.id) is not None:
        return
    if not await guard.check_user(message):
        return
    await _run_search(client, message, text)


async def _run_search(client, message, query: str) -> None:
    uid = message.from_user.id
    db = get_db()
    query = " ".join(query.split())[:MAX_QUERY]
    wait = await message.reply_text(f"🔎 Recherche de « {ui.esc(query)} »…")
    try:
        candidates = await lookup.search_media(query, cfg)
    except JobError as exc:
        await tg.safe_edit(wait, f"❌ {ui.esc(str(exc))}")
        return
    except Exception:  # noqa: BLE001
        log.exception("Recherche en erreur")
        await tg.safe_edit(wait, GENERIC_ERROR)
        return
    if not candidates:
        await tg.safe_edit(wait, f"😕 Rien trouvé pour « {ui.esc(query)} ».\n"
                                 "Essaie le titre en anglais ou en romaji (ex. <i>Shingeki no Kyojin</i>).")
        return

    await access.bump_requests(db, uid)
    settings = await usersettings.get_user_settings(db, uid)
    vtype = usersettings.value_of(settings, "vtype")
    if usersettings.value_of(settings, "style") == "manga" and "vtype" not in settings:
        vtype = "backdrop"                      # ce style est pensé pour une image en paysage
    draft = drafts.create(
        uid, query, candidates,
        quality=usersettings.value_of(settings, "quality"), vtype=vtype,
        lang=usersettings.value_of(settings, "lang"), send_info=usersettings.is_on(settings, "send_info"),
        send_file=usersettings.is_on(settings, "send_file"), style=usersettings.value_of(settings, "style"),
        vostfr=usersettings.is_on(settings, "vostfr"),
    )
    if usersettings.value_of(settings, "pick_mode") == "auto":
        async with draft.lock:
            await _open_title(client, wait, draft, 0, auto=True)
        return
    text, rows = ui.titles_panel(query, candidates, draft.token)
    await tg.safe_edit(wait, text, rows)


# ── Étape 1 → 2 : titre choisi, on cherche les visuels ────────────────────
async def _open_title(client, message, draft, index: int, *, auto: bool = False, match_index: int = 0) -> None:
    await _say(message, "🖼 Recherche des visuels…")
    resolved = await lookup.resolve(draft.candidates[index], cfg, match_index)
    draft.title_index = index
    draft.matches, draft.match_index = resolved.matches, resolved.match_index
    draft.info, draft.visuals = resolved.info, resolved.visuals
    draft.shown, note = vs.select(draft.visuals, quality=draft.quality, vtype=draft.vtype, lang=draft.lang)
    draft.note = " ".join(p for p in (resolved.warning, note) if p)
    draft.page, draft.chosen = 0, None
    if not draft.shown:
        hint = f"\n{ui.esc(resolved.warning)}" if resolved.warning else ""
        await _say(message, f"😕 Aucun visuel trouvé pour <b>{ui.esc(draft.info.display_title)}</b>.{hint}\n"
                            "Essaie un autre titre, ou change le type dans ⚙️ Options.",
                   [[("🏠 Accueil", "h")]])
        return
    if auto:
        draft.chosen = 0
        await _show_destination(client, message, draft)
    else:
        await _show_sheet(client, message, draft)


async def _thumb(draft, visual):
    if visual.thumb_url not in draft.thumbs:
        draft.thumbs[visual.thumb_url] = await http.fetch_bytes(visual.thumb_url, cfg.download_dir)
    return draft.thumbs[visual.thumb_url]


async def _show_sheet(client, message, draft):
    """Planche numérotée de la page courante + boutons."""
    per_page = cfg.visuals_per_page
    page_items, draft.page, pages = vs.page_of(draft.shown, draft.page, per_page)
    first = draft.page * per_page
    images = await asyncio.gather(*(_thumb(draft, v) for v in page_items))
    if not any(images):
        raise JobError("Impossible de charger les aperçus des visuels. Réessaie dans un instant.")
    tags = [TIER_LABEL[v.tier] if v.width else v.source for v in page_items]
    sheet = await asyncio.to_thread(imaging.make_contact_sheet, list(images), [v.kind for v in page_items],
                                    tags, first + 1)
    os.makedirs(cfg.download_dir, exist_ok=True)
    path = os.path.join(cfg.download_dir, f"{draft.token}_sheet.jpg")
    await asyncio.to_thread(lambda: open(path, "wb").write(sheet))
    source = ""
    if draft.matches:
        m = draft.matches[draft.match_index]
        source = f"Source : TMDB « {m.name} »" + (f" ({m.year})" if m.year else "")
        if len(draft.matches) > 1:
            source += f" · {draft.match_index + 1}/{len(draft.matches)}"
    text, rows = ui.visuals_panel(draft.info, draft.shown, page_items, first, draft.page, pages,
                                  draft.quality, draft.vtype, draft.token, draft.note,
                                  source=source, can_switch=len(draft.matches) > 1)
    return await _present(client, message, path, text, rows)


# ── Étape 2 → 3 : visuel choisi, où l'envoyer ? ───────────────────────────
async def _show_destination(client, message, draft):
    db, visual = get_db(), draft.visual
    uid = draft.user_id
    path = os.path.join(cfg.download_dir, f"{draft.token}_preview.jpg")
    os.makedirs(cfg.download_dir, exist_ok=True)
    await http.download(visual.preview_url, path, max_bytes=20 * 1024 * 1024)
    admin = await guard.is_admin(uid)
    channel = await channels.get_default_channel(db, cfg) if admin else None
    duplicate = bool(channel and await history.find_publication(db, _history_key(draft), channel.chat_id))
    channel_title = (channel.title or (f"@{channel.username}" if channel.username else str(channel.chat_id))) if channel else None
    text, rows = ui.destination_panel(draft.info, visual, channel_title, admin, draft.token, duplicate,
                                      can_go_back=len(draft.shown) > 1)
    return await _present(client, message, path, text, rows)


def _history_key(draft) -> str:
    return f"{draft.info.history_key}:{draft.visual.key}"


# ── Publication ───────────────────────────────────────────────────────────
async def _send(client, callback, draft, where: str) -> None:
    uid, db = draft.user_id, get_db()
    chat_id, where_label = uid, "ici"
    if where == "c":
        channel = await channels.get_default_channel(db, cfg) if await guard.is_admin(uid) else None
        if channel is None:
            await tg.safe_answer(callback, "Aucun canal par défaut (ou accès réservé aux admins).", alert=True)
            return
        chat_id = channel.chat_id
        where_label = f"dans le canal « {ui.esc(channel.title or str(channel.chat_id))} »"

    panel, visual = callback.message, draft.visual
    workdir = os.path.join(cfg.download_dir, draft.token)
    back = [[("🔁 Réessayer", f"v:d:{draft.token}:{where}")], [("❌ Annuler", f"v:x:{draft.token}")]]
    try:
        os.makedirs(workdir, exist_ok=True)
        await tg.safe_edit_caption(panel, "⏳ Téléchargement du visuel en pleine qualité…")
        ext = os.path.splitext(visual.url.split("?")[0])[1].lower()
        original = os.path.join(workdir, "visuel" + (ext if ext in ALLOWED_EXT else ".jpg"))
        await http.download(visual.url, original, max_bytes=MAX_ORIGINAL)
        photo = await asyncio.to_thread(imaging.prepare_photo, original, os.path.join(workdir, "photo.jpg"))
        await tg.safe_edit_caption(panel, "📤 Envoi…")
        await publish_post(
            client, chat_id, photo_path=photo, caption=infocard.caption(draft.info, draft.style, draft.vostfr, draft.send_info),
            info_html=infocard.info_text(draft.info, draft.style) if draft.send_info else "",
            preview_url=cfg.preview_url, file_path=original if draft.send_file else None,
        )
        await history.record_publication(
            db, user_id=uid, chat_id=chat_id, kind="visuel", video_id=_history_key(draft),
            title=draft.info.display_title, quality=TIER_LABEL[visual.tier] if visual.width else "?",
        )
        drafts.remove(draft.token)
        await tg.safe_edit_caption(panel, f"✅ Publié {where_label}.", [[("🏠 Accueil", "h")]])
    except JobError as exc:
        await tg.safe_edit_caption(panel, f"❌ {ui.esc(str(exc))}", back)
    except RPCError as exc:
        log.warning("Envoi refusé par Telegram : %s", exc)
        await tg.safe_edit_caption(panel, "❌ Telegram a refusé l'envoi.", back)
    except Exception:  # noqa: BLE001
        log.exception("Publication en erreur")
        await tg.safe_edit_caption(panel, GENERIC_ERROR, back)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


# ── Boutons ───────────────────────────────────────────────────────────────
def _int(value: str) -> int | None:
    return int(value) if value.lstrip("-").isdigit() else None


@Client.on_callback_query(filters.regex(r"^v:"))
async def visual_callback(client, callback):
    if not await guard.check_user(callback):
        return
    parts = callback.data.split(":")
    if len(parts) < 3:
        await tg.safe_answer(callback)
        return
    action, token, arg = parts[1], parts[2], (parts[3] if len(parts) > 3 else "")
    draft = drafts.get(token)
    if draft is None or draft.user_id != callback.from_user.id:
        await tg.safe_answer(callback, "Cette recherche a expiré : relance-la.", alert=True)
        return
    drafts.touch(token)
    message, answer = callback.message, ""

    if action == "x":
        drafts.remove(token)
        if _is_photo(message):
            await tg.safe_delete(message)
        else:
            await tg.safe_edit(message, "❌ Annulé.")
        await tg.safe_answer(callback)
        return
    if action == "d" and draft.sending:
        await tg.safe_answer(callback, "Déjà en cours…")
        return

    async with draft.lock:
        try:
            if action == "t":
                index = _int(arg)
                if index is None or not 0 <= index < len(draft.candidates):
                    answer = "Choix invalide."
                else:
                    await _open_title(client, message, draft, index)
            elif action == "p":
                index = _int(arg)
                if index is None or not 0 <= index < len(draft.shown):
                    answer = "Choix invalide."
                else:
                    draft.chosen = index
                    await _show_destination(client, message, draft)
            elif action == "pg":
                draft.page = _int(arg) or 0
                await _show_sheet(client, message, draft)
            elif action in ("fq", "ft"):
                quality = arg if action == "fq" else draft.quality
                vtype = arg if action == "ft" else draft.vtype
                if (action == "fq" and quality not in vs.QUALITIES) or (action == "ft" and vtype not in vs.TYPES):
                    answer = "Choix invalide."
                else:
                    shown, note = vs.select(draft.visuals, quality=quality, vtype=vtype, lang=draft.lang)
                    if not shown:
                        answer = "Aucun visuel avec ce filtre."
                    else:
                        draft.quality, draft.vtype, draft.shown, draft.page = quality, vtype, shown, 0
                        draft.note = note
                        await _show_sheet(client, message, draft)
            elif action == "m" and len(draft.matches) > 1:
                await _open_title(client, message, draft, draft.title_index,
                                  match_index=draft.match_index + 1)
            elif action == "b":
                await _show_sheet(client, message, draft)
            elif action == "d" and arg in ("c", "h") and draft.visual is not None:
                draft.sending = True
                try:
                    await _send(client, callback, draft, arg)
                finally:
                    draft.sending = False
            else:
                answer = "Action inconnue."
        except JobError as exc:
            await _say(message, f"❌ {ui.esc(str(exc))}", [[("🏠 Accueil", "h")]])
        except RPCError as exc:
            log.warning("Telegram a refusé une action de visuel : %s", exc)
            await _say(message, "❌ Telegram a refusé cette action. Réessaie.", [[("🏠 Accueil", "h")]])
        except Exception:  # noqa: BLE001
            log.exception("Action visuel en erreur (%s)", action)
            await _say(message, GENERIC_ERROR, [[("🏠 Accueil", "h")]])
    await tg.safe_answer(callback, answer)
