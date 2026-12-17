"""Generate the app icon (.ico/.png) and Inno Setup wizard images.

Run:  python installer/make_icons.py
Outputs:
  assets/app.ico               multi-size Windows icon (16–256 px)
  frontend/app_icon.png        256 px PNG used as the window/taskbar favicon
  installer/wizard_large*.bmp  welcome/finish page side image (100% / 200%)
  installer/wizard_small*.bmp  top-right header image (100% / 200%)
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]

C_TOP = (37, 99, 235)      # blue
C_BOTTOM = (20, 184, 166)  # teal
C_NAVY = (12, 35, 64)
C_NAVY2 = (22, 74, 122)


def font(size: int) -> ImageFont.FreeTypeFont:
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def gradient(size: tuple[int, int], c1, c2, diagonal: bool = True) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size)
    px = img.load()
    for y in range(h):
        for x in range(w):
            t = ((x / max(w - 1, 1)) + (y / max(h - 1, 1))) / 2 if diagonal else y / max(h - 1, 1)
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    return img


def draw_mark(size: int) -> Image.Image:
    """Rounded-square badge with a stylised road and the character 路."""
    s = size * 4  # supersample
    base = gradient((s, s), C_TOP, C_BOTTOM).convert("RGBA")
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=255)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(base, (0, 0), mask)

    if size >= 32:
        # subtle road perspective at the bottom (blended overlay, clipped to the badge)
        ov = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        road = [(s * 0.30, s), (s * 0.44, s * 0.70), (s * 0.56, s * 0.70), (s * 0.70, s)]
        od.polygon(road, fill=(12, 35, 64, 70))
        for i in range(3):
            y0 = s * (0.74 + i * 0.09)
            od.rectangle([s * 0.49, y0, s * 0.51, y0 + s * 0.05], fill=(255, 255, 255, 170))
        clip = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        clip.paste(ov, (0, 0), mask)
        out = Image.alpha_composite(out, clip)
        f = font(int(s * 0.56))
        cy = s * 0.42
    else:
        f = font(int(s * 0.74))
        cy = s * 0.50
    d = ImageDraw.Draw(out)
    d.text((s / 2, cy), "路", font=f, fill=(255, 255, 255, 255), anchor="mm")
    return out.resize((size, size), Image.LANCZOS)


def make_ico() -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [draw_mark(sz) for sz in sizes]
    ico = ROOT / "assets" / "app.ico"
    imgs[-1].save(ico, format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    imgs[-1].save(ROOT / "frontend" / "app_icon.png")
    print("wrote", ico)


def make_wizard_large(scale: int) -> None:
    w, h = 164 * scale, 314 * scale
    img = gradient((w, h), C_NAVY, C_NAVY2, diagonal=False).convert("RGBA")
    d = ImageDraw.Draw(img)
    # soft glow
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([w * 0.1, -h * 0.2, w * 1.4, h * 0.42], fill=(20, 184, 166, 55))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(18 * scale)))
    d = ImageDraw.Draw(img)
    # road lines in perspective
    for i in range(6):
        y0 = h * (0.62 + i * 0.065)
        half = w * (0.04 + i * 0.012)
        d.rectangle([w / 2 - half / 6, y0, w / 2 + half / 6, y0 + h * 0.03], fill=(255, 255, 255, 90))
    d.line([(w * 0.5, h * 0.58), (-w * 0.1, h)], fill=(255, 255, 255, 70), width=2 * scale)
    d.line([(w * 0.5, h * 0.58), (w * 1.1, h)], fill=(255, 255, 255, 70), width=2 * scale)
    mark = draw_mark(84 * scale)
    img.alpha_composite(mark, (int((w - mark.width) / 2), int(h * 0.12)))
    d.text((w / 2, h * 0.47), "李渡路政整治", font=font(15 * scale), fill="white", anchor="mm")
    d.text((w / 2, h * 0.53), "方案智能编制系统", font=font(12 * scale), fill=(190, 214, 240), anchor="mm")
    img.convert("RGB").save(ROOT / "installer" / f"wizard_large{'' if scale == 1 else '@2x'}.bmp")


def make_wizard_small(scale: int) -> None:
    sz = 55 * scale
    bg = Image.new("RGBA", (sz, sz), (255, 255, 255, 255))
    mark = draw_mark(int(sz * 0.9))
    off = (sz - mark.width) // 2
    bg.alpha_composite(mark, (off, off))
    bg.convert("RGB").save(ROOT / "installer" / f"wizard_small{'' if scale == 1 else '@2x'}.bmp")


if __name__ == "__main__":
    make_ico()
    for sc in (1, 2):
        make_wizard_large(sc)
        make_wizard_small(sc)
    print("done")
