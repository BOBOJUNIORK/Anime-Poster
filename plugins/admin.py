"""
plugins/admin.py — le panneau admin (un seul bouton « 🛠 Admin » → sous-menus).

  📊 Stats      👥 Accès (ouvert/privé, autoriser, bannir)
  📢 Canaux     📣 Broadcast       👑 Admins (propriétaire seulement)

Les actions qui demandent une saisie (un ID, un canal, un message) mettent
l'admin « en attente » : sa prochaine réponse est traitée ici. Les mêmes
actions existent en commandes : /stats /ban /unban /allow /disallow /addadmin
/rmadmin /broadcast /cancel.
"""
import asyncio
import logging
import re
import time

from pyrogram import Client, filters
from pyrogram.errors import RPCError

from core.config import cfg
from core.session import get_db
from services import access, adminops, channels, guard, history, tg, ui
from services.broadcast import broadcast
from services.drafts import awaiting, drafts
from services.cancel import CancelToken
from services.ui import RULE, esc

log = logging.getLogger(__name__)

BACK: ui.Rows = [[("🛠 Admin", "a:menu")]]
_active_broadcast: dict = {"token": None}

PROMPTS = {
    "allow": "➕ Envoie l'<b>ID</b> (ou @pseudo) de la personne à autoriser.",
    "disallow": "➖ Envoie l'<b>ID</b> (ou @pseudo) de la personne à retirer de la liste.",
    "ban": "🚫 Envoie l'<b>ID</b> (ou @pseudo) à bannir, suivi d'une raison si tu veux.\nEx. : <code>123456789 spam</code>",
    "unban": "♻️ Envoie l'<b>ID</b> (ou @pseudo) à débannir.",
    "addadm": "👑 Envoie l'<b>ID</b> (ou @pseudo) du nouvel admin.",
    "rmadm": "➖ Envoie l'<b>ID</b> (ou @pseudo) de l'admin à retirer.",
    "chan": "📢 Envoie le <b>@pseudo</b> ou l'<b>ID</b> du canal, ou transfère-moi un message du canal.\n"
            "Le bot doit être admin du canal avec le droit de publier.",
    "bc": "📣 Envoie le message à diffuser (texte, image, vidéo…). Il sera copié tel quel à tous les utilisateurs.",
}
USER_ACTIONS = {"allow", "disallow", "ban", "unban", "addadm", "rmadm"}
OWNER_ONLY = {"addadm", "rmadm"}


# ── Rendu des menus (fonctions pures ou lecture seule) ────────────────────
def admin_home(is_owner: bool) -> tuple[str, ui.Rows]:
    rows: ui.Rows = [
        [("📊 Stats", "a:stats"), ("👥 Accès", "a:access")],
        [("📢 Canaux", "a:chan"), ("📣 Broadcast", "a:in:bc")],
    ]
    if is_owner:
        rows.append([("👑 Admins", "a:adm")])
    rows.append([("🏠 Accueil", "h")])
    return f"🛠 <b>Panneau admin</b>\n{RULE}\nChoisis une section.", rows


async def stats_text(db, config) -> str:
    st = await history.get_stats(db)
    top = "\n".join(f"   {i}. <code>{uid}</code> — {n}" for i, (uid, n) in enumerate(st.top_users, 1)) or "   —"
    return (
        f"📊 <b>Statistiques</b>\n{RULE}\n"
        f"👥 Utilisateurs : <b>{st.users}</b> (bannis {st.banned} · liste d'accès {st.allowed})\n"
        f"🖼 Visuels publiés : <b>{st.publications}</b> (24 h : {st.last_24h} · 7 j : {st.last_7d})\n"
        f"🏆 Top demandeurs :\n{top}"
    )


async def access_menu(db, config) -> tuple[str, ui.Rows]:
    mode = await access.get_access_mode(db, config)
    other = access.MODE_PRIVATE if mode == access.MODE_OPEN else access.MODE_OPEN
    label = "🔓 Ouvert à tous" if mode == access.MODE_OPEN else "🔒 Privé (liste d'accès)"
    text = (
        f"👥 <b>Accès</b>\n{RULE}\nMode : <b>{label}</b>\n"
        f"Liste d'accès : {len(await access.list_allowed_ids(db, config))} · "
        f"Bannis : {len(await access.list_bans(db))}"
    )
    rows: ui.Rows = [
        [(f"Passer en {'🔒 privé' if other == access.MODE_PRIVATE else '🔓 ouvert'}", f"a:mode:{other}")],
        [("➕ Autoriser", "a:in:allow"), ("➖ Retirer", "a:in:disallow")],
        [("🚫 Bannir", "a:in:ban"), ("♻️ Débannir", "a:in:unban")],
        [("📋 Liste des bannis", "a:bans")],
        [("⬅️ Retour", "a:menu")],
    ]
    return text, rows


async def channels_menu(db, config) -> tuple[str, ui.Rows]:
    items = await channels.list_channels(db)
    default = await channels.get_default_channel(db, config)
    lines = [f"📢 <b>Canaux</b>\n{RULE}"]
    rows: ui.Rows = []
    for c in items:
        star = "⭐ " if default and default.chat_id == c.chat_id else ""
        name = c.title or (f"@{c.username}" if c.username else str(c.chat_id))
        lines.append(f"{star}{esc(name)}" + (f" · @{c.username}" if c.username else ""))
        rows.append([(f"⭐ {name[:22]}", f"a:cd:{c.chat_id}"), ("🗑", f"a:cr:{c.chat_id}")])
    if not items:
        lines.append("Aucun canal enregistré." + (f"\nPar défaut (.env) : <code>{config.channel_id}</code>" if config.channel_id else ""))
    lines.append("\n⭐ = canal par défaut · 🗑 = retirer")
    rows.append([("➕ Ajouter un canal", "a:in:chan")])
    rows.append([("⬅️ Retour", "a:menu")])
    return "\n".join(lines), rows


async def admins_menu(db, config) -> tuple[str, ui.Rows]:
    ids = await access.list_admin_ids(db, config)
    lines = [f"👑 <b>Admins</b>\n{RULE}"] + [f"• <code>{i}</code>" + (" (propriétaire)" if i == config.owner_id else "") for i in ids]
    rows: ui.Rows = [[("➕ Ajouter", "a:in:addadm"), ("➖ Retirer", "a:in:rmadm")], [("⬅️ Retour", "a:menu")]]
    return "\n".join(lines), rows


# ── Garde ─────────────────────────────────────────────────────────────────
async def _admin_only(event) -> bool:
    if not await guard.check_user(event):
        return False
    if await guard.is_admin(event.from_user.id):
        return True
    if hasattr(event, "data"):
        await tg.safe_answer(event, "Réservé aux admins.", alert=True)
    else:
        await event.reply_text("🔒 Réservé aux admins.")
    return False


# ── Commande /admin et boutons ────────────────────────────────────────────
@Client.on_message(filters.command("admin") & filters.private)
async def admin_command(client, message):
    if not await _admin_only(message):
        return
    text, rows = admin_home(message.from_user.id == cfg.owner_id)
    await message.reply_text(text, reply_markup=ui.markup(rows))


@Client.on_message(filters.command("stats") & filters.private)
async def stats_command(client, message):
    if await _admin_only(message):
        await message.reply_text(await stats_text(get_db(), cfg))


@Client.on_callback_query(filters.regex(r"^a:"))
async def admin_callback(client, callback):
    if not await _admin_only(callback):
        return
    db = get_db()
    uid = callback.from_user.id
    is_owner = uid == cfg.owner_id
    parts = callback.data.split(":")
    action = parts[1]
    msg = callback.message
    answer = ""

    if action == "menu":
        awaiting.clear(uid)
        await tg.safe_edit(msg, *admin_home(is_owner))
    elif action == "stats":
        await tg.safe_edit(msg, await stats_text(db, cfg), [[("🔄 Actualiser", "a:stats"), ("⬅️ Retour", "a:menu")]])
    elif action == "access":
        await tg.safe_edit(msg, *await access_menu(db, cfg))
    elif action == "mode" and len(parts) == 3 and parts[2] in (access.MODE_OPEN, access.MODE_PRIVATE):
        await access.set_access_mode(db, parts[2])
        await tg.safe_edit(msg, *await access_menu(db, cfg))
        answer = "Mode modifié."
    elif action == "bans":
        bans = await access.list_bans(db)
        lines = [f"📋 <b>Bannis</b>\n{RULE}"] + [
            f"• <code>{b['user_id']}</code>" + (f" — {esc(b['reason'])}" if b["reason"] else "") for b in bans[:30]
        ]
        if not bans:
            lines.append("Personne n'est banni.")
        await tg.safe_edit(msg, "\n".join(lines), [[("⬅️ Retour", "a:access")]])
    elif action == "chan":
        await tg.safe_edit(msg, *await channels_menu(db, cfg))
    elif action == "cd" and len(parts) == 3:
        try:
            await channels.set_default_channel(db, int(parts[2]))
            answer = "Canal par défaut modifié."
        except ValueError:
            answer = "Canal inconnu."
        await tg.safe_edit(msg, *await channels_menu(db, cfg))
    elif action == "cr" and len(parts) == 3:
        await channels.remove_channel(db, int(parts[2]))
        await tg.safe_edit(msg, *await channels_menu(db, cfg))
        answer = "Canal retiré."
    elif action == "adm":
        if not is_owner:
            answer = "Réservé au propriétaire."
        else:
            await tg.safe_edit(msg, *await admins_menu(db, cfg))
    elif action == "in" and len(parts) == 3:
        name = parts[2]
        if name in OWNER_ONLY and not is_owner:
            answer = "Réservé au propriétaire."
        elif name in PROMPTS:
            awaiting.set(uid, name)
            await tg.safe_edit(msg, f"{PROMPTS[name]}\n\n<i>/cancel pour annuler</i>", [[("❌ Annuler", "a:menu")]])
        else:
            answer = "Action inconnue."
    elif action == "bcgo":
        await _start_broadcast(client, callback)
        return
    elif action == "bcx":
        awaiting.clear(uid)
        await tg.safe_edit(msg, "❌ Broadcast annulé.", BACK)
    elif action == "bcstop":
        token = _active_broadcast["token"]
        if token is not None:
            token.cancel()
            answer = "Arrêt du broadcast…"
    await tg.safe_answer(callback, answer)


# ── Commandes rapides /ban /unban /allow … ────────────────────────────────
_QUICK = {"ban": "ban", "unban": "unban", "allow": "allow", "disallow": "disallow",
          "addadmin": "addadm", "rmadmin": "rmadm"}


async def _apply_user_action(client, message, action: str, target: int, reason: str = "") -> str:
    db, uid = get_db(), message.from_user.id
    if action in OWNER_ONLY and uid != cfg.owner_id:
        return "🔒 Réservé au propriétaire."
    if action == "ban":
        return await adminops.do_ban(db, cfg, target, uid, reason)
    if action == "unban":
        return await adminops.do_unban(db, target)
    if action == "allow":
        return await adminops.do_allow(db, target, uid)
    if action == "disallow":
        return await adminops.do_disallow(db, target)
    if action == "addadm":
        return await adminops.do_add_admin(db, cfg, target, uid)
    return await adminops.do_remove_admin(db, cfg, target)


@Client.on_message(filters.command(list(_QUICK)) & filters.private)
async def quick_user_command(client, message):
    if not await _admin_only(message):
        return
    action = _QUICK[message.command[0].lower().split("@")[0]]
    args = message.command[1:]
    target = None
    reply = getattr(message, "reply_to_message", None)
    if args:
        target = await adminops.resolve_user_id(client, args[0])
    elif reply is not None and getattr(reply, "from_user", None) is not None:
        target = reply.from_user.id
    if target is None:
        if action in OWNER_ONLY and message.from_user.id != cfg.owner_id:
            await message.reply_text("🔒 Réservé au propriétaire.")
            return
        awaiting.set(message.from_user.id, action)
        await message.reply_text(PROMPTS[action] + "\n\n<i>/cancel pour annuler</i>")
        return
    reason = " ".join(args[1:])
    await message.reply_text(await _apply_user_action(client, message, action, target, reason),
                             reply_markup=ui.markup(BACK))


@Client.on_message(filters.command("broadcast") & filters.private)
async def broadcast_command(client, message):
    if not await _admin_only(message):
        return
    reply = getattr(message, "reply_to_message", None)
    if reply is not None:  # /broadcast en réponse à un message : on le propose tout de suite
        await _confirm_broadcast(message, reply)
        return
    awaiting.set(message.from_user.id, "bc")
    await message.reply_text(PROMPTS["bc"] + "\n\n<i>/cancel pour annuler</i>")


@Client.on_message(filters.command("cancel") & filters.private)
async def cancel_command(client, message):
    awaiting.clear(message.from_user.id)
    drafts.clear_user(message.from_user.id)
    await message.reply_text("❌ Annulé.")


# ── Saisies attendues (groupe 5 : après les commandes) ────────────────────
def _forwarded_chat(message):
    chat = getattr(message, "forward_from_chat", None)
    if chat is None:
        origin = getattr(message, "forward_origin", None)
        chat = getattr(origin, "chat", None)
    return chat


async def _bot_can_post(client, chat_id: int) -> bool:
    try:
        member = await client.get_chat_member(chat_id, "me")
    except RPCError:
        return False
    status = str(getattr(getattr(member, "status", ""), "name", getattr(member, "status", ""))).upper()
    if status == "OWNER":
        return True
    if status != "ADMINISTRATOR":
        return False
    return getattr(getattr(member, "privileges", None), "can_post_messages", None) is not False


async def _add_channel_from_input(client, message) -> str | None:
    """Retourne le texte de résultat, ou None si l'entrée est invalide (on redemande)."""
    chat = _forwarded_chat(message)
    ref = None
    if chat is None:
        text = (message.text or "").strip()
        match = re.search(r"(?:@|t\.me/)([A-Za-z][A-Za-z0-9_]{3,31})", text)
        ref = f"@{match.group(1)}" if match else (int(text) if re.fullmatch(r"-?\d{5,15}", text) else None)
        if ref is None:
            return None
        try:
            chat = await client.get_chat(ref)
        except RPCError:
            return "⚠️ Canal introuvable. Vérifie le @pseudo ou l'ID, et que le bot y est ajouté."
    if not await _bot_can_post(client, chat.id):
        return ("⚠️ Le bot n'est pas admin de ce canal, ou n'a pas le droit de publier.\n"
                "Ajoute-le comme admin (« Publier des messages ») puis réessaie.")
    saved = await channels.add_channel(get_db(), chat.id, message.from_user.id,
                                       getattr(chat, "title", "") or "", getattr(chat, "username", "") or "")
    first = len(await channels.list_channels(get_db())) == 1
    if first:
        await channels.set_default_channel(get_db(), saved.chat_id)
    return (f"📢 Canal ajouté : <b>{esc(saved.title or str(saved.chat_id))}</b>"
            + (f" (@{saved.username})" if saved.username else "") + (" ⭐ par défaut" if first else ""))


@Client.on_message(filters.private & filters.incoming, group=5)
async def input_handler(client, message):
    uid = message.from_user.id if message.from_user else 0
    if not uid or (message.text or "").startswith("/"):
        return
    pending = awaiting.get(uid)
    if pending is None:
        return                      # texte libre : c'est plugins/visuel.py qui le traite (recherche)
    if not await guard.is_admin(uid):
        awaiting.clear(uid)
        return
    db, action = get_db(), pending.action

    if action in USER_ACTIONS:
        text = (message.text or "").strip()
        fwd = getattr(message, "forward_from", None)
        target = fwd.id if fwd is not None else await adminops.resolve_user_id(client, text)
        if target is None:
            await message.reply_text("⚠️ ID invalide. Envoie un ID numérique ou un @pseudo (/cancel pour annuler).")
            return
        reason = " ".join(text.split()[1:]) if fwd is None else ""
        awaiting.clear(uid)
        await message.reply_text(await _apply_user_action(client, message, action, target, reason),
                                 reply_markup=ui.markup(BACK))
    elif action == "chan":
        result = await _add_channel_from_input(client, message)
        if result is None:
            await message.reply_text("⚠️ Envoie un @pseudo, un ID, ou transfère un message du canal (/cancel pour annuler).")
            return
        if result.startswith("📢"):
            awaiting.clear(uid)
        await message.reply_text(result, reply_markup=ui.markup(BACK))
    elif action == "bc":
        await _confirm_broadcast(message, message)


# ── Broadcast ─────────────────────────────────────────────────────────────
async def _confirm_broadcast(message, source) -> None:
    uid = message.from_user.id
    total = len(await access.list_user_ids(get_db()))
    awaiting.set(uid, "bc_ready", chat_id=source.chat.id, message_id=source.id)
    await message.reply_text(
        f"📣 <b>Confirmer le broadcast</b>\n{RULE}\nCe message sera copié à <b>{total}</b> personne(s).",
        reply_markup=ui.markup([[(f"✅ Envoyer à {total}", "a:bcgo"), ("❌ Annuler", "a:bcx")]]),
    )


async def _start_broadcast(client, callback) -> None:
    uid = callback.from_user.id
    pending = awaiting.get(uid)
    if pending is None or pending.action != "bc_ready":
        await tg.safe_answer(callback, "Rien à envoyer : relance /broadcast.", alert=True)
        return
    if _active_broadcast["token"] is not None:
        await tg.safe_answer(callback, "Un broadcast est déjà en cours.", alert=True)
        return
    awaiting.clear(uid)
    user_ids = await access.list_user_ids(get_db())
    token = CancelToken()
    _active_broadcast["token"] = token
    panel = callback.message
    await tg.safe_edit(panel, f"📣 Envoi à {len(user_ids)} personne(s)…", [[("⏹ Arrêter", "a:bcstop")]])
    await tg.safe_answer(callback)

    async def on_progress(result):
        await tg.safe_edit(panel, f"📣 Envoi… {result.sent + result.failed}/{result.total}", [[("⏹ Arrêter", "a:bcstop")]])

    async def run():
        try:
            result = await broadcast(client, user_ids, pending.data["chat_id"], pending.data["message_id"],
                                     cancel_token=token, on_progress=on_progress)
            head = "⏹ Broadcast arrêté" if result.cancelled else "✅ Broadcast terminé"
            await tg.safe_edit(panel, f"{head}\n{RULE}\nEnvoyés : <b>{result.sent}</b>\n"
                                      f"Échecs (bot bloqué…) : {result.failed}", BACK)
        except Exception:  # noqa: BLE001
            log.exception("Broadcast en erreur")
            await tg.safe_edit(panel, "❌ Le broadcast a rencontré une erreur.", BACK)
        finally:
            _active_broadcast["token"] = None

    asyncio.create_task(run())
