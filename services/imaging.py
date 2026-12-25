"""
services/imaging.py
Deux travaux d'image avec Pillow (tournent dans un thread, jamais dans la boucle) :

  make_contact_sheet   la planche numérotée « 1 2 3 4… » montrée avec les boutons
  prepare_photo        met un visuel aux normes des PHOTOS Telegram
                       (≤ 10 Mo, largeur + hauteur ≤ 10 000) sans toucher
                       au fichier d'origine
"""
from __future__ import annotations

import io
import os

from PIL import Image, ImageDraw, ImageFont, ImageOps

from services.media import BACKDROP, POSTER

BG = (16, 20, 36)
CELL_BG = (34, 40, 64)
ACCENT = (255, 168, 0)
PAD = 10
PHOTO_MAX_BYTES = 9_500_000
PHOTO_MAX_SUM = 10_000


def _font(size: int):
    for name in ("DejaVuSans-Bold.ttf", "Arial Bold.ttf", "arialbd.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)       # Pillow ≥ 10.1
    except TypeError:
        return ImageFont.load_default()


def _layout(kinds: list[str]) -> tuple[int, tuple[int, int]]:
    """(colonnes, taille d'une case) selon ce que contient la page."""
    if all(k == POSTER for k in kinds):
        return min(4, len(kinds)), (240, 360)
    if all(k == BACKDROP for k in kinds):
        return min(2, len(kinds)), (420, 236)
    return min(4, len(kinds)), (260, 260)


def _badge(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, size: int = 44) -> None:
    x, y = xy
    draw.ellipse((x, y, x + size, y + size), fill=ACCENT, outline=(0, 0, 0))
    font = _font(int(size * 0.6))
    box = draw.textbbox((0, 0), text, font=font)
    draw.text((x + (size - (box[2] - box[0])) / 2 - box[0], y + (size - (box[3] - box[1])) / 2 - box[1]),
              text, font=font, fill=(20, 20, 20))


def make_contact_sheet(images: list[bytes | None], kinds: list[str], tags: list[str],
                       first_number: int = 1) -> bytes:
    """Planche JPEG : chaque image dans sa case, un rond numéroté en haut à gauche
    et l'étiquette de qualité (« 4K », « 1080p ») en bas. Une image absente (None)
    devient une case grise : le numéro reste utilisable."""
    if not images:
        raise ValueError("Aucune image pour la planche.")
    cols, (cw, ch) = _layout(kinds)
    rows = -(-len(images) // cols)
    sheet = Image.new("RGB", (cols * (cw + PAD) + PAD, rows * (ch + PAD) + PAD), BG)
    draw = ImageDraw.Draw(sheet)
    tag_font = _font(20)
    for i, raw in enumerate(images):
        x = PAD + (i % cols) * (cw + PAD)
        y = PAD + (i // cols) * (ch + PAD)
        draw.rectangle((x, y, x + cw, y + ch), fill=CELL_BG)
        if raw:
            try:
                with Image.open(io.BytesIO(raw)) as im:
                    fitted = ImageOps.contain(im.convert("RGB"), (cw, ch))
                sheet.paste(fitted, (x + (cw - fitted.width) // 2, y + (ch - fitted.height) // 2))
            except OSError:
                raw = None
        if not raw:
            draw.text((x + cw // 2 - 8, y + ch // 2 - 16), "?", font=_font(32), fill=(120, 130, 160))
        _badge(draw, (x + 8, y + 8), str(first_number + i))
        tag = tags[i] if i < len(tags) else ""
        if tag:
            box = draw.textbbox((0, 0), tag, font=tag_font)
            tw, th = box[2] - box[0], box[3] - box[1]
            tx, ty = x + 8, y + ch - th - 18
            draw.rounded_rectangle((tx - 2, ty - 4, tx + tw + 10, ty + th + 8), radius=6, fill=(0, 0, 0))
            draw.text((tx + 4 - box[0], ty - box[1]), tag, font=tag_font, fill=(255, 255, 255))
    out = io.BytesIO()
    sheet.save(out, "JPEG", quality=88, optimize=True)
    return out.getvalue()


def prepare_photo(src: str, dst: str) -> str:
    """Chemin d'un fichier acceptable comme PHOTO Telegram : `src` s'il l'est déjà,
    sinon une copie recompressée / réduite écrite dans `dst`."""
    with Image.open(src) as probe:
        width, height = probe.size
        fmt = (probe.format or "").upper()
    size = os.path.getsize(src)
    if fmt in ("JPEG", "PNG") and size <= PHOTO_MAX_BYTES and width + height <= PHOTO_MAX_SUM:
        return src
    with Image.open(src) as im:
        img = im.convert("RGB")
    if width + height > PHOTO_MAX_SUM:
        factor = (PHOTO_MAX_SUM * 0.98) / (width + height)
        img = img.resize((int(width * factor), int(height * factor)), Image.LANCZOS)
    for _ in range(5):
        for quality in (95, 90, 85, 78):
            img.save(dst, "JPEG", quality=quality, optimize=True)
            if os.path.getsize(dst) <= PHOTO_MAX_BYTES:
                return dst
        img = img.resize((int(img.width * 0.85), int(img.height * 0.85)), Image.LANCZOS)
    return dst
