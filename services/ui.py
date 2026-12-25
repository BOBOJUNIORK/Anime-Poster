"""
services/ui.py
Tout ce que le bot AFFICHE : textes et claviers, sous forme de fonctions pures
(données en entrée, (texte, lignes de boutons) en sortie). Aucun appel Telegram
ici : les plugins s'occupent de l'envoi, et ces fonctions se testent seules.

Un clavier = liste de lignes ; un bouton = (libellé, callback_data).
Schéma des callback_data (≤ 64 octets, séparés par « : ») :
  h                          accueil
  o:menu · o:set:K · o:val:K:V · o:reset              options
  v:t:T:i                    choisir le titre n° i          (T = jeton du brouillon)
  v:p:T:i                    choisir le visuel n° i
  v:pg:T:n                   page n de la planche
  v:fq:T:Q · v:ft:T:V        changer qualité (4k|1080p|all) / type (poster|backdrop|both)
  v:m:T                      autre correspondance TMDB (quand la 1re est la mauvaise)
  v:b:T                      retour à la planche
  v:d:T:(c|h)                envoyer : canal / ici
  v:x:T                      annuler
  a:…                        panneau admin (plugins/admin.py)
"""
from __future__ import annotations

import html

from services import fr
from services import usersettings as us
from services import visuals as vs
from services.media import MediaInfo, Visual

Rows = list[list[tuple[str, str]]]
RULE = "━━━━━━━━━━━━━━━━━━━━━━"
CAPTION_LIMIT = 1024


# ── Petits utilitaires ────────────────────────────────────────────────────
def esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def chunk(buttons: list, size: int) -> list[list]:
    return [buttons[i:i + size] for i in range(0, len(buttons), size)]


def markup(rows: Rows):
    """Convertit nos lignes de boutons en InlineKeyboardMarkup pyrofork."""
    from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(
        [[InlineKeyboardButton(text, callback_data=data) for text, data in row] for row in rows]
    )


def fit_caption(text: str) -> str:
    """Une légende de photo est limitée à 1024 caractères."""
    return text if len(text) <= CAPTION_LIMIT else text[:CAPTION_LIMIT - 1] + "…"


# ── Accueil ───────────────────────────────────────────────────────────────
def home_menu(is_admin: bool) -> tuple[str, Rows]:
    text = (
        "🖼 <b>Visuels animes, séries &amp; films</b>\n"
        f"{RULE}\n"
        "Envoie le nom d'une œuvre :\n\n"
        "• <code>/visuel Ranma 1/2</code>\n"
        "• ou écris simplement le titre\n\n"
        "Je cherche les affiches en 4K / 1080p, tu choisis le numéro, "
        "puis je les publie avec la fiche."
    )
    rows: Rows = [[("⚙️ Options", "o:menu")]]
    if is_admin:
        rows.append([("🛠 Admin", "a:menu")])
    return text, rows


# ── Options ───────────────────────────────────────────────────────────────
_HELP = {
    "quality": "Résolution minimale des visuels proposés.\n"
               "• <b>4K</b> : 5 Mpx et plus (ex. 2000×3000, 3840×2160)\n"
               "• <b>1080p et plus</b> : 1,8 Mpx et plus (ex. 1920×1080), les 4K viennent en premier\n"
               "Si rien ne correspond, le bot propose la qualité du dessous et te le dit.",
    "vtype": "Affiches (portrait), fonds (paysage 16:9) ou les deux.",
    "lang": "Langue du texte écrit sur l'image. « Sans texte » = illustration seule.",
    "style": "Présentation du post publié :\n"
             "• <b>Classique</b> : libellés en gras, mots cliquables, légende = le titre\n"
             "• <b>Compact</b> : texte brut, lignes collées, légende « Titre VOSTFR #New_Crunchyroll »\n"
             "• <b>Aéré</b> : comme Compact avec une ligne vide entre chaque champ\n"
             "• <b>Mangas</b> : un seul message, fiche décorée sous l'image (paysage conseillé), synopsis repliable\n"
             "En Compact/Aéré la plateforme passe dans le hashtag (lignes streaming retirées) ; "
             "seul le site officiel reste cliquable.",
    "vostfr": "Ajoute « VOSTFR » à la légende de l'affiche (styles Compact, Aéré et Mangas). "
              "Le hashtag de plateforme reste, lui : #New_Crunchyroll > #New_Netflix > #AMZN > #AnimesDigitalNetwork.",
    "pick_mode": "« Je choisis » affiche la liste des titres puis la planche numérotée ; "
                 "« Auto » prend directement le premier titre et le meilleur visuel.",
    "send_info": "Ajoute la fiche (titres, genres, studio, synopsis…) sous l'affiche.",
    "send_file": "Telegram réduit les photos à ~2560 px. Cette option envoie aussi le fichier d'origine "
                 "(non compressé) pour garder la vraie 4K.",
}


def options_menu(settings: dict) -> tuple[str, Rows]:
    text = (
        "⚙️ <b>Options</b>\n"
        f"{RULE}\n"
        f"{esc(us.summary(settings))}\n\n"
        "Touche une option pour la modifier."
    )
    rows: Rows = [[(us.button_label(settings, s.key), f"o:set:{s.key}")] for s in us.SETTINGS]
    rows.append([("♻️ Réinitialiser", "o:reset"), ("🏠 Accueil", "h")])
    return text, rows


def options_choice_menu(settings: dict, key: str) -> tuple[str, Rows]:
    spec = us.spec(key)
    current = us.value_of(settings, key)
    text = f"{spec.label}\n{RULE}\n{_HELP.get(key, '')}"
    buttons = [
        (("✅ " if choice == current else "") + us.choice_label(key, choice), f"o:val:{key}:{choice}")
        for choice in spec.choices
    ]
    rows = chunk(buttons, 2)
    rows.append([("⬅️ Retour", "o:menu")])
    return text, rows


# ── Étape 1 : quel titre ? ────────────────────────────────────────────────
def title_line(info: MediaInfo) -> str:
    kind = fr.FORMATS.get(info.format, "")
    year = info.year or ""
    meta = " · ".join(str(p) for p in (kind, year) if p)
    return f"<b>{esc(info.display_title)}</b>" + (f" · {esc(meta)}" if meta else "")


def titles_panel(query: str, candidates: list[MediaInfo], token: str) -> tuple[str, Rows]:
    lines = [f"🔎 « {esc(query)} »", RULE]
    for i, info in enumerate(candidates, 1):
        lines.append(f"{i}. {title_line(info)}")
        sub = info.title_romaji if info.title_romaji and info.title_romaji != info.display_title else ""
        if sub:
            lines.append(f"      <i>{esc(sub)}</i>")
    lines.append("\nQuelle œuvre ?")
    numbers = [(str(i), f"v:t:{token}:{i - 1}") for i in range(1, len(candidates) + 1)]
    rows = chunk(numbers, 4)
    rows.append([("❌ Annuler", f"v:x:{token}")])
    return "\n".join(lines), rows


# ── Étape 2 : quel visuel ? (légende de la planche + boutons) ─────────────
_QUALITY_BTN = (("4k", "4K"), ("1080p", "1080p+"), ("all", "Toutes"))
_TYPE_BTN = (("poster", "🖼 Affiches"), ("backdrop", "🌄 Fonds"), ("both", "🖼🌄 Tous"))


def visuals_panel(info: MediaInfo, shown: list[Visual], page_items: list[Visual], first_index: int,
                  page: int, pages: int, quality: str, vtype: str, token: str,
                  note: str = "", source: str = "", can_switch: bool = False) -> tuple[str, Rows]:
    head = f"🖼 <b>{esc(info.display_title)}</b> — {len(shown)} visuel{'s' if len(shown) > 1 else ''}"
    lines = [head]
    if source:
        lines.append(f"<i>{esc(source)}</i>")
    for offset, v in enumerate(page_items):
        lines.append(f"{first_index + offset + 1}. {esc(vs.label(v))}")
    if pages > 1:
        lines.append(f"Page {page + 1}/{pages}")
    if note:
        lines.append(esc(note))
    lines.append("Choisis un numéro 👇")

    numbers = [(str(first_index + i + 1), f"v:p:{token}:{first_index + i}") for i in range(len(page_items))]
    rows = chunk(numbers, 4)
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(("⬅️", f"v:pg:{token}:{page - 1}"))
        nav.append((f"{page + 1}/{pages}", f"v:pg:{token}:{page}"))
        if page < pages - 1:
            nav.append(("➡️", f"v:pg:{token}:{page + 1}"))
        rows.append(nav)
    rows.append([(("✅ " if q == quality else "") + label, f"v:fq:{token}:{q}") for q, label in _QUALITY_BTN])
    rows.append([(("✅ " if t == vtype else "") + label, f"v:ft:{token}:{t}") for t, label in _TYPE_BTN])
    if can_switch:
        rows.append([("🔄 Ce ne sont pas les bons visuels ?", f"v:m:{token}")])
    rows.append([("❌ Annuler", f"v:x:{token}")])
    return fit_caption("\n".join(lines)), rows


# ── Étape 3 : où l'envoyer ? ──────────────────────────────────────────────
def destination_panel(info: MediaInfo, visual: Visual, channel_title: str | None, is_admin: bool,
                      token: str, duplicate: bool = False, can_go_back: bool = True) -> tuple[str, Rows]:
    """Où envoyer ? Un admin choisit canal ou ici ; les autres confirment « ici »."""
    chosen = f"• {esc(info.display_title)}\n• {esc(vs.label(visual))}"
    back = [("↩️ Autre visuel", f"v:b:{token}")] if can_go_back else []
    if is_admin and channel_title:
        text = f"📍 <b>Où l'envoyer ?</b>\n{RULE}\n{chosen}"
        if duplicate:
            text += "\n\n⚠️ Ce visuel a déjà été publié dans ce canal."
        rows: Rows = [
            [(f"📢 Canal · {channel_title}", f"v:d:{token}:c")],
            [("📩 Ici, en privé", f"v:d:{token}:h")],
            back + [("❌ Annuler", f"v:x:{token}")],
        ]
        return fit_caption(text), rows
    text = f"📩 <b>L'envoyer ici ?</b>\n{RULE}\n{chosen}"
    rows = [[("✅ Oui, envoyer ici", f"v:d:{token}:h")], back + [("❌ Non", f"v:x:{token}")]]
    return fit_caption(text), rows
