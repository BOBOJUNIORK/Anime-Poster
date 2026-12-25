"""
plugins/options.py — le bouton unique « ⚙️ Options » et ses sous-menus.

Accueil → ⚙️ Options → une option → ses choix. Les options à deux valeurs
(oui/non) se basculent directement d'un tap ; les autres ouvrent un sous-menu.
"""
from pyrogram import Client, filters

from core.session import get_db
from services import guard, tg, ui, usersettings


async def _show_menu(callback, db) -> None:
    settings = await usersettings.get_user_settings(db, callback.from_user.id)
    text, rows = ui.options_menu(settings)
    await tg.safe_edit(callback.message, text, rows)


@Client.on_callback_query(filters.regex(r"^o:"))
async def options_callback(client, callback):
    if not await guard.check_user(callback):
        return
    db = get_db()
    uid = callback.from_user.id
    parts = callback.data.split(":")
    action = parts[1]

    if action == "menu":
        await _show_menu(callback, db)

    elif action == "set" and len(parts) == 3 and usersettings.is_setting(parts[2]):
        key = parts[2]
        if len(usersettings.spec(key).choices) == 2:       # bascule directe
            await usersettings.cycle_user_setting(db, uid, key)
            await _show_menu(callback, db)
        else:                                              # sous-menu de choix
            settings = await usersettings.get_user_settings(db, uid)
            text, rows = ui.options_choice_menu(settings, key)
            await tg.safe_edit(callback.message, text, rows)

    elif action == "val" and len(parts) == 4 and usersettings.is_setting(parts[2]):
        try:
            await usersettings.set_user_setting(db, uid, parts[2], parts[3])
        except ValueError:
            await tg.safe_answer(callback, "Choix invalide.", alert=True)
            return
        await _show_menu(callback, db)

    elif action == "reset":
        await usersettings.reset_user_settings(db, uid)
        await _show_menu(callback, db)
        await tg.safe_answer(callback, "Options réinitialisées.")
        return

    await tg.safe_answer(callback)
