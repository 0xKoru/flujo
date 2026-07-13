"""Generate assets/flujo.ico — the gold dot that matches the tray icon.

Run: .venv\\Scripts\\python.exe scripts\\make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

GOLD = (212, 175, 55, 255)
GOLD_SOFT = (240, 215, 123, 255)
OUT = Path(__file__).resolve().parent.parent / "assets" / "flujo.ico"


def _lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(len(a)))


def render(size: int) -> Image.Image:
    # supersample for smooth edges, then downscale
    s = size * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # soft glow behind the dot
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse(
        [s * 0.17, s * 0.17, s * 0.83, s * 0.83], fill=(212, 175, 55, 120))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(s * 0.055)))

    # vertical gradient disc: brighter at the top, gold at the bottom
    grad = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    px = grad.load()
    pad = int(s * 0.2)
    top, bottom = pad, s - pad
    for y in range(top, bottom):
        t = (y - top) / (bottom - top)
        color = _lerp(GOLD_SOFT, GOLD, min(1.0, t * 1.15))
        for x in range(s):
            px[x, y] = color

    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).ellipse([pad, pad, s - pad, s - pad], fill=255)
    img.paste(grad, (0, 0), mask)

    # thin brighter rim for definition
    ImageDraw.Draw(img).ellipse(
        [pad, pad, s - pad, s - pad], outline=GOLD_SOFT, width=max(2, s // 130))

    return img.resize((size, size), Image.LANCZOS)


def main():
    OUT.parent.mkdir(exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    # Base must be the LARGEST image; Pillow downscales it to each size.
    # (Saving from a small base silently drops every larger size.)
    base = render(256)
    base.save(OUT, format="ICO", sizes=[(n, n) for n in sizes])
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, sizes {sizes})")


if __name__ == "__main__":
    main()
