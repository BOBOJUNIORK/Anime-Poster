"""plugins/start.py — /start, /help et le retour à l'accueil."""
from pyrogram import Client, filters

from services import guard, tg, ui


@Client.on_message(filters.command(["start", "help"]) & filters.private)
async def start_command(client, message):
    if not await guard.check_user(message):
        return
    text, rows = ui.home_menu(await guard.is_admin(message.from_user.id))
    await message.reply_text(text, reply_markup=ui.markup(rows))


@Client.on_callback_query(filters.regex(r"^h$"))
async def home_callback(client, callback):
    if not await guard.check_user(callback):
        return
    text, rows = ui.home_menu(await guard.is_admin(callback.from_user.id))
    await tg.safe_edit(callback.message, text, rows)
    await tg.safe_answer(callback)
