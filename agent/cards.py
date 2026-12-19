"""Generates branded 1080x1080 post cards (ivory / espresso / brass)."""
import os
from PIL import Image, ImageDraw, ImageFont

IVORY, ESPRESSO, BRASS = "#FAF6F0", "#241711", "#B8863B"
SERIF = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"]
SANS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]


def _font(paths, size):
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _wrap(draw, text, font, max_w):
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if draw.textlength(t, font=font) <= max_w:
            cur = t
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def make_card(path, name, price, tagline="Warmth you can taste", dark=False, footer="Pre-order on WhatsApp  |  Link in bio"):
    bg, fg = (ESPRESSO, IVORY) if dark else (IVORY, ESPRESSO)
    W = 1080
    img = Image.new("RGB", (W, W), bg)
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, W - 40, W - 40], outline=BRASS, width=4)

    brand = _font(SANS, 34)
    d.text((W / 2, 120), "FLAME  &  FONDUE", font=brand, fill=BRASS, anchor="mm")

    # flame-ish brass dot divider
    d.ellipse([W / 2 - 8, 175, W / 2 + 8, 191], fill=BRASS)

    title_font = _font(SERIF, 84)
    lines = _wrap(d, name, title_font, W - 220)[:4]
    line_h = 106
    y = 520 - (len(lines) * line_h) / 2
    for ln in lines:
        d.text((W / 2, y), ln, font=title_font, fill=fg, anchor="mt")
        y += line_h

    if price:
        d.text((W / 2, y + 30), price, font=_font(SANS, 56), fill=BRASS, anchor="mt")

    d.text((W / 2, 880), tagline, font=_font(SERIF, 40), fill=fg, anchor="mm")
    d.text((W / 2, 960), footer, font=_font(SANS, 28), fill=BRASS, anchor="mm")

    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, "JPEG", quality=92)
    return path
