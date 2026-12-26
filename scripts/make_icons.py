"""Generate app icons and the Android TV banner."""

from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
WIN_ASSETS = ROOT / "windows" / "assets"
ANDROID_RES = ROOT / "android" / "app" / "src" / "main" / "res"

FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_REGULAR = r"C:\Windows\Fonts\msyh.ttc"


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(size, top, bottom):
    img = Image.new("RGB", size)
    px = img.load()
    w, h = size
    for y in range(h):
        color = lerp(top, bottom, y / max(1, h - 1))
        for x in range(w):
            px[x, y] = color
    return img


def rounded_mask(size, radius):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def make_icon_master(size=1024):
    bg = gradient((size, size), (18, 38, 64), (7, 14, 26))
    mask = rounded_mask((size, size), int(size * 0.22))
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    img.paste(bg, (0, 0), mask)

    # Soft cyan glow behind the monitor.
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle((int(size * 0.16), int(size * 0.20), int(size * 0.84), int(size * 0.68)), radius=int(size * 0.07), fill=(56, 189, 248, 95))
    glow = glow.filter(ImageFilter.GaussianBlur(int(size * 0.045)))
    img = Image.alpha_composite(img, glow)

    draw = ImageDraw.Draw(img)
    s = size / 1024.0

    def r(*vals):
        return tuple(int(v * s) for v in vals)

    # Monitor body
    draw.rounded_rectangle(r(170, 205, 854, 660), radius=int(54 * s), fill=(9, 20, 36, 255), outline=(56, 189, 248, 255), width=int(28 * s))
    # Screen inner gradient
    screen = gradient((int(620 * s), int(380 * s)), (16, 48, 80), (8, 24, 44))
    smask = rounded_mask(screen.size, int(28 * s))
    img.paste(screen, (int(202 * s), int(237 * s)), smask)
    draw = ImageDraw.Draw(img)
    # Subtle screen grid lines
    for i in range(1, 4):
        y = int((237 + i * 76) * s)
        draw.line((int(230 * s), y, int(794 * s), y), fill=(56, 189, 248, 38), width=max(1, int(3 * s)))
    # Stand
    draw.rounded_rectangle(r(462, 660, 562, 742), radius=int(18 * s), fill=(56, 189, 248, 255))
    draw.rounded_rectangle(r(340, 730, 684, 782), radius=int(26 * s), fill=(56, 189, 248, 255))

    # Cursor arrow with shadow
    arrow = [(430, 330), (430, 610), (505, 540), (565, 680), (630, 650), (570, 515), (675, 515)]
    shadow = [(x + 16, y + 18) for x, y in arrow]
    shadow_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(shadow_layer).polygon([(int(x * s), int(y * s)) for x, y in shadow], fill=(0, 0, 0, 150))
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(int(10 * s)))
    img = Image.alpha_composite(img, shadow_layer)
    draw = ImageDraw.Draw(img)
    pts = [(int(x * s), int(y * s)) for x, y in arrow]
    draw.polygon(pts, fill=(248, 250, 252, 255))
    draw.line(pts + [pts[0]], fill=(8, 20, 36, 255), width=int(20 * s), joint="curve")

    # Online dot
    draw.ellipse(r(742, 620, 846, 724), fill=(11, 18, 32, 255))
    draw.ellipse(r(756, 634, 832, 710), fill=(34, 197, 94, 255))
    return img


def make_banner(icon, width=640, height=360):
    bg = gradient((width, height), (11, 24, 44), (6, 12, 24)).convert("RGBA")
    # Accent glow on the right
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((360, -120, 760, 280), fill=(56, 189, 248, 60))
    glow = glow.filter(ImageFilter.GaussianBlur(60))
    bg = Image.alpha_composite(bg, glow)
    icon_small = icon.resize((230, 230), Image.Resampling.LANCZOS)
    bg.alpha_composite(icon_small, (34, 65))
    draw = ImageDraw.Draw(bg)
    try:
        f_title = ImageFont.truetype(FONT_BOLD, 66)
        f_sub = ImageFont.truetype(FONT_BOLD, 32)
        f_small = ImageFont.truetype(FONT_REGULAR, 22)
    except OSError:
        f_title = f_sub = f_small = ImageFont.load_default()
    draw.text((286, 78), "LanDesk", font=f_title, fill=(248, 250, 252, 255))
    draw.text((290, 164), "局域网远程桌面", font=f_sub, fill=(125, 211, 252, 255))
    draw.text((290, 218), "Windows 被控 · 手机 / 电视控制", font=f_small, fill=(148, 163, 184, 255))
    draw.rounded_rectangle((290, 268, 590, 276), radius=4, fill=(56, 189, 248, 255))
    return bg.convert("RGB")


def main():
    WIN_ASSETS.mkdir(parents=True, exist_ok=True)
    master = make_icon_master(1024)
    master.resize((512, 512), Image.Resampling.LANCZOS).save(WIN_ASSETS / "landesk.png")
    master.save(WIN_ASSETS / "landesk.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("windows icon:", WIN_ASSETS / "landesk.ico")

    densities = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}
    for name, px in densities.items():
        folder = ANDROID_RES / f"mipmap-{name}"
        folder.mkdir(parents=True, exist_ok=True)
        master.resize((px, px), Image.Resampling.LANCZOS).save(folder / "ic_launcher.png")
    print("android icons written")

    banner_folder = ANDROID_RES / "drawable-xhdpi"
    banner_folder.mkdir(parents=True, exist_ok=True)
    make_banner(master).save(banner_folder / "tv_banner.png")
    print("tv banner:", banner_folder / "tv_banner.png")


if __name__ == "__main__":
    main()
