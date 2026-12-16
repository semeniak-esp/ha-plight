"""Turn generated icon artwork into Home Assistant brand icons.

Removes the plain background (flood-filled from the edges with the colour found
there, so the same colour inside the artwork stays), trims the empty border, pads to a square and saves
icon.png (256x256) and icon@2x.png (512x512) with transparency.

    python tools/finish_icon.py tools/icon_source.jpg custom_components/plight/brand

White areas enclosed by the artwork (not reachable from the edges) can be made
see-through too with --clear-white X0,Y0,X1,Y1 (source pixels, repeatable). Inside
that box white becomes transparent and pale colours (e.g. light beams) become
translucent, like GIMP's "colour to alpha".

Needs Pillow.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

TOLERANCE = 40  # how far from the edge colour still counts as background


def remove_background(img: Image.Image, tolerance: int = TOLERANCE) -> Image.Image:
    img = img.convert("RGBA")
    w, h = img.size
    # Flood-fill the background from every edge pixel into a marker colour.
    marker = (255, 0, 255, 255)
    work = img.copy()
    for x in range(w):
        for y in (0, h - 1):
            if work.getpixel((x, y))[:3] != marker[:3]:
                ImageDraw.floodfill(work, (x, y), marker, thresh=tolerance)
    for y in range(h):
        for x in (0, w - 1):
            if work.getpixel((x, y))[:3] != marker[:3]:
                ImageDraw.floodfill(work, (x, y), marker, thresh=tolerance)
    mask = Image.new("L", (w, h), 255)
    px_w, px_m = work.load(), mask.load()
    for y in range(h):
        for x in range(w):
            if px_w[x, y] == marker:
                px_m[x, y] = 0
    # Soften the cut edge a little.
    mask = mask.filter(ImageFilter.GaussianBlur(1.2))
    img.putalpha(mask)
    return img


def white_to_alpha(img: Image.Image, box: tuple[int, int, int, int]) -> None:
    """Colour-to-alpha against white inside ``box`` (in place)."""
    px = img.load()
    x0, y0, x1, y1 = box
    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b, a = px[x, y]
            alpha = max(255 - r, 255 - g, 255 - b) / 255
            if alpha <= 0.02:
                px[x, y] = (255, 255, 255, 0)
                continue
            # Un-blend from white: the colour that, at this alpha over white, gives (r, g, b).
            def unblend(c: int) -> int:
                return max(0, min(255, round((c - 255 * (1 - alpha)) / alpha)))
            px[x, y] = (unblend(r), unblend(g), unblend(b), round(a * alpha))


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--tolerance", type=int, default=TOLERANCE)
    ap.add_argument("--clear-white", action="append", default=[], metavar="X0,Y0,X1,Y1")
    args = ap.parse_args()
    src, out = args.src, args.out
    img = remove_background(Image.open(src), args.tolerance)
    for box in args.clear_white:
        white_to_alpha(img, tuple(int(v) for v in box.split(",")))
    img = img.crop(img.getbbox())
    side = max(img.size)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
    out.mkdir(parents=True, exist_ok=True)
    for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
        square.resize((size, size), Image.LANCZOS).save(out / name, optimize=True)
        print(f"saved {out / name}")


if __name__ == "__main__":
    main()
