#!/usr/bin/env python3
"""Generate icon.png and preview.png for every plugin in plugins/.

Needs Pillow (pip install pillow). Run:
    python3 scripts/make_assets.py

The icon is a 288x288 RGBA PNG (the schema allows 96..512). The preview is a
1280x720 card the store shows when a plugin has no screenshots of its own.
"""

import json
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"

ICON_SIZE = 288
PREVIEW_SIZE = (1280, 720)

# One identity per plugin: background color and glyph style.
STYLE = {
    "bypass-pairip":      {"bg": (16, 185, 129), "dark": (4, 120, 87), "glyph": "shield"},
    "bypass-root-detect": {"bg": (139, 92, 246), "dark": (109, 40, 217), "glyph": "hash"},
    "bypass-ssl-pinning": {"bg": (14, 165, 233), "dark": (2, 132, 199), "glyph": "lock"},
    "apk-strings":        {"bg": (245, 158, 11), "dark": (217, 119, 6), "glyph": "text"},
    "text-tools":         {"bg": (244, 63, 94), "dark": (225, 29, 72), "glyph": "text"},
    "run-shell":          {"bg": (34, 197, 94), "dark": (21, 128, 61), "glyph": "prompt"},
    "app-id-editor":      {"bg": (59, 130, 246), "dark": (29, 78, 216), "glyph": "id"},
}

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/ariblk.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
]


def load_font(size):
    for candidate in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:  # Pillow older than 10.1
        return ImageFont.load_default()


def draw_glyph(draw, kind, bg):
    """White glyph in the center of the 288x288 icon."""
    c = (255, 255, 255, 255)
    if kind == "shield":
        draw.polygon([(144, 40), (224, 72), (224, 152), (144, 240), (64, 152), (64, 72)],
                     outline=c, width=14)
        font = load_font(96)
        draw.text((144, 140), "P", font=font, fill=c, anchor="mm")
    elif kind == "hash":
        font = load_font(190)
        draw.text((144, 144), "#", font=font, fill=c, anchor="mm")
    elif kind == "lock":
        draw.arc([84, 52, 204, 172], start=180, end=360, fill=c, width=18)
        draw.rounded_rectangle([64, 132, 224, 244], radius=24, fill=c)
        draw.ellipse([132, 168, 156, 192], fill=bg)
        draw.rounded_rectangle([138, 184, 150, 216], radius=6, fill=bg)
    elif kind == "prompt":
        font = load_font(120)
        draw.text((144, 144), ">_", font=font, fill=c, anchor="mm")
    elif kind == "id":
        font = load_font(100)
        draw.text((144, 144), "ID", font=font, fill=c, anchor="mm")
    else:  # text
        font = load_font(130)
        draw.text((144, 144), "Aa", font=font, fill=c, anchor="mm")


def make_icon(folder, style):
    img = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # A two-tone rounded square: lighter on top, darker band at the bottom.
    draw.rounded_rectangle([8, 8, ICON_SIZE - 8, ICON_SIZE - 8], radius=64, fill=style["bg"])
    draw.rounded_rectangle([8, 196, ICON_SIZE - 8, ICON_SIZE - 8], radius=64, fill=style["dark"])
    draw.rounded_rectangle([8, 8, ICON_SIZE - 8, 220], radius=64, fill=style["bg"])
    draw_glyph(draw, style["glyph"], style["bg"])
    img.save(folder / "icon.png")


def make_preview(folder, name, description, style):
    w, h = PREVIEW_SIZE
    img = Image.new("RGB", (w, h), (18, 20, 26))
    draw = ImageDraw.Draw(img)
    # Accent band on the left.
    draw.rectangle([0, 0, 16, h], fill=style["bg"])
    # Icon on the left.
    icon = Image.open(folder / "icon.png").resize((220, 220), Image.LANCZOS)
    img.paste(icon, (80, (h - 220) // 2), icon)
    # Name and description on the right.
    x = 360
    name_font = load_font(64)
    desc_font = load_font(34)
    draw.text((x, 180), name, font=name_font, fill=(240, 242, 245))
    lines = textwrap.wrap(description, width=52)[:5]
    y = 300
    for line in lines:
        draw.text((x, y), line, font=desc_font, fill=(160, 166, 176))
        y += 48
    footer_font = load_font(24)
    draw.text((x, h - 90), "OMREA · plugins for OpenManager · github.com/anhot11/OMREA-Plugins",
              font=footer_font, fill=(110, 116, 126))
    img.save(folder / "preview.png")


def main():
    for manifest_path in sorted(PLUGINS.glob("*/manifest.json")):
        folder = manifest_path.parent
        style = STYLE.get(folder.name)
        if style is None:
            print(f"skip {folder.name}: no style defined", flush=True)
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        make_icon(folder, style)
        make_preview(folder, manifest["name"], manifest["description"], style)
        print(f"assets for {folder.name}: icon.png + preview.png", flush=True)


if __name__ == "__main__":
    main()
