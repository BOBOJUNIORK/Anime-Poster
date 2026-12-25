"""
plugins/line_up.py — publier toute une liste d'affiches d'un coup (admins).

  /line_up              puis la liste (un titre par ligne, un ou plusieurs messages)
  → résolution          demandée une seule fois (lu:q)
  → ✅ Done             toutes les affiches partent dans le canal par défaut (lu:go)

La liste en attente vit dans `awaiting` : /cancel l'annule, et elle expire
après 5 minutes sans activité.
"""
import asyncio
import logging
import secrets

from pyrogram import Client, filters

from core.config import cfg
from core.session import get_db
from services import channels, guard, lineup, tg, ui, usersettings
from services.cancel import CancelToken
from services.drafts import awaiting

log = logging.getLogger(__name__)

ACTION = "lineup"
_QUALITIES = (("4k", "4K"), ("1080p", "1080p+"), ("all", "Toutes"))
_running: dict = {"token": None, "id": "", "task": None}     # un seul line_up à la fois
MESSAGE_LIMIT = 4096


def _channel_name(channel) -> str:
    return channel.title or (f"@{channel.username}" if channel.username else str(channel.chat_id))


def _panel(data: dict) -> tuple[str, list]:
    titles, quality, token = data["titles"], data["quality"], data["token"]
    head = f"📋 <b>{len(titles)} titre{'s' if len(titles) > 1 else ''}</b>\n{ui.RULE}\n"
    foot = ("\n\nVérifie la liste puis touche <b>Done</b>." if quality
            else "\n\n🖥 <b>Quelle résolution ?</b> (pour toute la liste)")
    lines, used = [], len(head) + len(foot) + 60
    for i, title in enumerate(titles, 1):
        line = f"{i}. {ui.esc(title)}"
        used += len(line) + 1
        if used > MESSAGE_LIMIT:
            lines.append(f"… et {len(titles) - i + 1} autres")
            break
        lines.append(line)
    rows = [[(("✅ " if q == quality else "") + label, f"lu:q:{token}:{q}") for q, label in _QUALITIES]]
    if quality:
        rows.append([("✅ Done", f"lu:go:{token}")])
    rows.append([("❌ Annuler", f"lu:x:{token}")])
    return head + "\n".join(lines) + foot, rows


async def _add_titles(message, data: dict, text: str) -> None:
    """Ajoute les titres d'un message à la liste en attente et réaffiche le panneau."""
    new = lineup.parse_titles(text)
    if not new:
        await message.reply_text("⚠️ Je n'ai trouvé aucun titre. Envoie un titre par ligne (/cancel pour annuler).")
        return
    known = {t.casefold() for t in data["titles"]}
    titles = data["titles"] + [t for t in new if t.casefold() not in known]
    data = {**data, "titles": titles[:lineup.MAX_TITLES]}
    awaiting.set(message.from_user.id, ACTION, **data)     # aucun « await » avant : pas de liste perdue
    panel, rows = _panel(data)
    if len(titles) > lineup.MAX_TITLES:
        panel = f"⚠️ Limité aux {lineup.MAX_TITLES} premiers titres.\n\n" + panel[:MESSAGE_LIMIT - 60]
    await message.reply_text(panel, reply_markup=ui.markup(rows))


@Client.on_message(filters.command(["line_up", "lineup"]) & filters.private)
async def lineup_command(client, message):
    if not await guard.check_user(message):
        return
    uid = message.from_user.id
    if not await guard.is_admin(uid):
        await message.reply_text("🔒 Cette commande est réservée aux admins.")
        return
    if await channels.get_default_channel(get_db(), cfg) is None:
        await message.reply_text("⚠️ Aucun canal par défaut : /admin → 📢 Canaux.")
        return
    data = {"token": secrets.token_urlsafe(5), "titles": [], "quality": ""}
    awaiting.set(uid, ACTION, **data)
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1:                                      # liste collée avec la commande
        await _add_titles(message, data, parts[1])
    else:
        await message.reply_text("📋 Envoie la liste, un titre par ligne (/cancel pour annuler).")


@Client.on_message(filters.private & filters.incoming & (filters.text | filters.caption), group=7)
async def lineup_input(client, message):
    user = message.from_user
    text = message.text or message.caption or ""
    if user is None or text.startswith("/"):
        return
    pending = awaiting.get(user.id)
    if pending is None or pending.action != ACTION or not await guard.is_admin(user.id):
        return
    pending = awaiting.get(user.id)                         # relu après l'await
    if pending is not None and pending.action == ACTION:
        await _add_titles(message, pending.data, text)


@Client.on_callback_query(filters.regex(r"^lu:"))
async def lineup_callback(client, callback):
    if not await guard.check_user(callback):
        return
    uid = callback.from_user.id
    if not await guard.is_admin(uid):
        await tg.safe_answer(callback, "Réservé aux admins.", alert=True)
        return
    parts = callback.data.split(":")
    if len(parts) < 3:
        await tg.safe_answer(callback)
        return
    action, token = parts[1], parts[2]

    if action == "stop":
        if _running["token"] is not None and _running["id"] == token:
            _running["token"].cancel()
            await tg.safe_answer(callback, "Arrêt après l'affiche en cours…")
        else:
            await tg.safe_answer(callback, "Plus rien à arrêter.")
        return

    pending = awaiting.get(uid)
    if pending is None or pending.action != ACTION or pending.data["token"] != token:
        await tg.safe_answer(callback, "Liste expirée : relance /line_up.", alert=True)
        return
    data = pending.data

    if action == "x":
        awaiting.clear(uid)
        await tg.safe_edit(callback.message, "❌ Annulé.")
    elif action == "q" and len(parts) == 4 and parts[3] in dict(_QUALITIES):
        data = {**data, "quality": parts[3]}
        awaiting.set(uid, ACTION, **data)
        text, rows = _panel(data)
        await tg.safe_edit(callback.message, text, rows)
    elif action == "go" and data["quality"] and data["titles"]:
        if _running["token"] is not None:
            await tg.safe_answer(callback, "Un line_up est déjà en cours.", alert=True)
            return
        cancel = CancelToken()
        _running.update(token=cancel, id=token)             # réservé avant tout « await » (double tap)
        awaiting.clear(uid)
        try:
            await _start(client, callback, data, cancel)
        except BaseException:
            _running.update(token=None, id="")
            raise
    await tg.safe_answer(callback)


async def _start(client, callback, data: dict, cancel: CancelToken) -> None:
    uid, panel, db = callback.from_user.id, callback.message, get_db()
    channel = await channels.get_default_channel(db, cfg)
    if channel is None:
        _running.update(token=None, id="")
        await tg.safe_edit(panel, "⚠️ Aucun canal par défaut : /admin → 📢 Canaux.")
        return
    settings = await usersettings.get_user_settings(db, uid)
    stop = [[("⏹ Arrêter", f"lu:stop:{data['token']}")]]
    await tg.safe_edit(panel, f"📤 Publication de {len(data['titles'])} affiche(s)…", stop)

    async def on_progress(report, title):
        await tg.safe_edit(panel, f"📤 {report.done + 1}/{report.total} · {ui.esc(title)}\n"
                                  f"✅ {len(report.published)} · ❌ {len(report.failed)}", stop)

    async def run():
        try:
            report = await lineup.run_lineup(
                client, db, cfg, data["titles"], chat_id=channel.chat_id, user_id=uid,
                quality=data["quality"], settings=settings, cancel_token=cancel, on_progress=on_progress)
            await tg.safe_edit(panel, _summary(report, _channel_name(channel)))
            for chunk in _details(report):
                await panel.reply_text(chunk)
        except Exception:  # noqa: BLE001
            log.exception("line_up en erreur")
            await tg.safe_edit(panel, "❌ Le line_up a rencontré une erreur.")
        finally:
            _running.update(token=None, id="")

    _running["task"] = asyncio.create_task(run())


def _summary(report, channel_name: str) -> str:
    head = f"⏹ Interrompu ({report.stopped})" if report.stopped else "✅ Line-up terminé"
    text = (f"{head}\n{ui.RULE}\nPubliées dans « {ui.esc(channel_name)} » : <b>{len(report.published)}</b>"
            f"/{report.total}")
    if report.skipped:
        text += f"\nDéjà dans le canal (ignorées) : {len(report.skipped)}"
    if report.failed:
        text += f"\nÉchecs : {len(report.failed)}"
    left = report.total - report.done
    if left:
        text += f"\nNon traités : {left}"
    return text


def _details(report) -> list[str]:
    """Le détail demandé → trouvé, pour repérer une mauvaise affiche ; découpé en messages."""
    lines = [f"✅ {ui.esc(asked)} → <b>{ui.esc(found)}</b> ({q})" for asked, found, q in report.published]
    lines += [f"⏭ {ui.esc(asked)} (déjà publié)" for asked in report.skipped]
    lines += [f"❌ {ui.esc(asked)} : {ui.esc(reason)}" for asked, reason in report.failed]
    chunks, current = [], ""
    for line in lines:
        if current and len(current) + len(line) + 1 > MESSAGE_LIMIT:
            chunks.append(current)
            current = ""
        current += ("\n" if current else "") + line
    return chunks + ([current] if current else [])
