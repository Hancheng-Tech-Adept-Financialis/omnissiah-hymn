"""Compose the app icon from open-licensed game-icons.net artwork.

Vendor artwork (Lorc, CC BY 3.0):
  - assets/vendor/lorc_cog.png
  - assets/vendor/lorc_omega.png
Only tinting, resizing and layering are done here, all with tiny Pillow images.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
VENDOR = ASSETS / "vendor"


def tinted(path: Path, size: int, stops: tuple[str, str]) -> Image.Image:
    src = Image.open(path).convert("RGBA")
    alpha = src.getchannel("A").resize((size, size), Image.Resampling.LANCZOS)
    grad = ImageOps.colorize(Image.linear_gradient("L"), black=stops[0], white=stops[1]).convert("RGBA")
    grad = grad.resize((size, size), Image.Resampling.BICUBIC)
    grad.putalpha(alpha)
    return grad


def paste_center(canvas: Image.Image, layer: Image.Image, cx: float, cy: float) -> None:
    x = int(round(cx - layer.width / 2))
    y = int(round(cy - layer.height / 2))
    # composite over the intersecting region, preserving transparency
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(canvas.width, x + layer.width), min(canvas.height, y + layer.height)
    region = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
    region.alpha_composite(layer.crop((x0 - x, y0 - y, x1 - x, y1 - y)))
    canvas.alpha_composite(region, (x0, y0))


def make_emblem(size: int = 512) -> Image.Image:
    emblem = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cog = tinted(VENDOR / "lorc_cog.png", int(size * 0.90), ("#735022", "#e0b35c"))
    # tiny drop shadow under the cog for depth on the dark UI
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    paste_center(shadow, cog, size / 2, size / 2 + size * 0.018)
    shadow = shadow.filter(ImageFilter.GaussianBlur(size * 0.018))
    r, g, b, a = shadow.split()
    shadow = Image.merge("RGBA", (r.point(lambda _: 0), g.point(lambda _: 0), b.point(lambda _: 0), a.point(lambda v: int(v * 0.72))))
    emblem.alpha_composite(shadow)
    paste_center(emblem, cog, size / 2, size / 2)
    omega = tinted(VENDOR / "lorc_omega.png", int(size * 0.435), ("#ffdf8f", "#fff0bd"))
    # Omega sits inside the cog's open centre, nudged down slightly for optical balance.
    paste_center(emblem, omega, size / 2, size / 2 + size * 0.018)
    return emblem


def make_icon(emblem: Image.Image, final: int = 256) -> Image.Image:
    hi = final * 3  # 768 px working canvas: small and fast
    # rounded dark iron plate with a subtle vertical gradient and warm centre glow
    grad = ImageOps.colorize(Image.linear_gradient("L"), black="#2a211a", white="#0b0908").resize((hi, hi), Image.Resampling.BICUBIC).convert("RGBA")
    glow = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse((hi * 0.16, hi * 0.12, hi * 0.84, hi * 0.88), fill=(118, 63, 31, 118))
    glow = glow.filter(ImageFilter.GaussianBlur(hi * 0.075))
    grad.alpha_composite(glow)
    mask = Image.new("L", (hi, hi), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, hi - 1, hi - 1), radius=int(hi * 0.215), fill=255)
    grad.putalpha(mask)
    scaled = emblem.resize((int(hi * 0.79), int(hi * 0.79)), Image.Resampling.LANCZOS)
    paste_center(grad, scaled, hi / 2, hi / 2)
    draw = ImageDraw.Draw(grad)
    inset = max(2, int(hi * 0.013))
    draw.rounded_rectangle((inset, inset, hi - 1 - inset, hi - 1 - inset), radius=int(hi * 0.203), outline=(186, 143, 75, 255), width=max(2, int(hi * 0.013)))
    return grad.resize((final, final), Image.Resampling.LANCZOS)


def main() -> None:
    emblem = make_emblem(512)
    emblem.save(ASSETS / "emblem.png")
    icon = make_icon(emblem, 256)
    icon.save(ASSETS / "icon.png")
    icon.save(ASSETS / "icon.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("composed:", (ASSETS / "emblem.png").stat().st_size, (ASSETS / "icon.png").stat().st_size, "bytes")


if __name__ == "__main__":
    main()
