"""
services/guard.py
Contrôle d'accès commun à tous les handlers : enregistre l'utilisateur, puis
applique la décision de services/access.py (admin → banni → mode ouvert/privé).
Fonctionne avec un message OU un clic de bouton.
"""
from __future__ import annotations

from services import access, tg


def _is_callback(event) -> bool:
    return hasattr(event, "data")


async def check_user(event, *, db=None, config=None) -> bool:
    """True si la personne peut utiliser le bot ; sinon elle reçoit une
    explication et on retourne False (le handler s'arrête là)."""
    if db is None:
        from core.session import get_db
        db = get_db()
    if config is None:
        from core.config import cfg
        config = cfg

    user = getattr(event, "from_user", None)
    if user is None:
        return False
    await access.touch_user(db, user.id, user.username or "", user.first_name or "")
    decision = await access.check_access(db, config, user.id)
    if decision.allowed:
        return True
    text = "🚫 Tu n'as pas accès à ce bot." if decision.reason == "banned" else "🔒 Ce bot est privé pour le moment."
    if _is_callback(event):
        await tg.safe_answer(event, text, alert=True)
    else:
        await event.reply_text(text)
    return False


async def is_admin(user_id: int, *, db=None, config=None) -> bool:
    if db is None:
        from core.session import get_db
        db = get_db()
    if config is None:
        from core.config import cfg
        config = cfg
    return await access.is_admin(db, config, user_id)
