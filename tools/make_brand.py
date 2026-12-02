"""Build every logo/icon file from the original artwork (tools/brand/logo-source.jpg).

Run from the project folder:   python tools/make_brand.py        (first:  pip install -r requirements-tools.txt)

Produces
  static/img/logo-light.webp   full logo, transparent background, for LIGHT backgrounds
  static/img/logo-dark.webp    same, with the lettering recoloured so it is readable on DARK backgrounds
  static/img/logo-emblem.webp  the symbol only (square, transparent)
  static/pwa/*.png             app icons use the full logo; favicon uses the emblem
The artwork has a soft grey-white background. It is removed per pixel: each edge pixel's colour is taken from the nearest solid logo
pixel and only its coverage is estimated, so there is no pale halo on dark backgrounds.
"""
import sys
from pathlib import Path

try:
    import numpy as np
    import scipy.ndimage as ndi
    from PIL import Image, ImageDraw
except ImportError as error:                                       # these are developer-tool packages, not app requirements
    sys.exit(f"Missing package ({error.name}). Install the tool requirements first:  pip install -r requirements-tools.txt")

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "tools" / "brand" / "logo-source.jpg"
IMG, PWA = ROOT / "static" / "img", ROOT / "static" / "pwa"

INK = (11, 46, 36)                       # brand dark green (sidebar, theme colour)
DARK_PESA = (95, 211, 145)               # "pesa" on dark backgrounds
DARK_WISE = (226, 236, 246)              # "wise" on dark backgrounds
FULL_WIDTH = 720                         # px; shown at ~190-280 px wide, so this is crisp on 2x screens
MIN_SPECK = 60                           # pixels; smaller pieces in the cut-out are JPEG noise


def cut_out(path):
    """Return an RGBA array: the logo without its background."""
    rgb = np.asarray(Image.open(path).convert("RGB")).astype(float)
    corners = np.concatenate([rgb[:20, :20].reshape(-1, 3), rgb[:20, -20:].reshape(-1, 3),
                              rgb[-20:, :20].reshape(-1, 3), rgb[-20:, -20:].reshape(-1, 3)])
    near_white = np.median(corners, axis=0)
    ys, xs = np.where(np.abs(rgb - near_white).sum(axis=2) > 90)
    pad = 30
    y0, y1, x0, x1 = max(ys.min() - pad, 0), ys.max() + pad, max(xs.min() - pad, 0), xs.max() + pad
    a = rgb[y0:y1, x0:x1]
    ring = np.concatenate([a[:8].reshape(-1, 3), a[-8:].reshape(-1, 3), a[:, :8].reshape(-1, 3), a[:, -8:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)                                   # local background colour around the logo
    dist = np.abs(a - bg).sum(axis=2)
    core = dist > 100                                              # certainly logo
    idx = ndi.distance_transform_edt(~core, return_distances=False, return_indices=True)
    nearest = a[idx[0], idx[1]]                                    # true logo colour next to each pixel
    d = bg - nearest
    cover = ((bg - a) * d).sum(axis=2) / np.maximum((d * d).sum(axis=2), 1)
    cover = np.clip((cover - 0.05) / 0.90, 0, 1)
    cover[core] = 1.0
    cover[dist < 16] = 0.0
    cover[cover < 0.10] = 0.0                                      # faint JPEG noise
    out = np.dstack([np.where(core[..., None], a, nearest), cover * 255]).round().clip(0, 255).astype(np.uint8)
    lab, n = ndi.label(out[..., 3] > 0, structure=np.ones((3, 3)))
    sizes = ndi.sum(out[..., 3] > 0, lab, range(1, n + 1))
    for i in np.where(sizes < MIN_SPECK)[0]:
        out[lab == i + 1] = 0
    return out


def split_parts(rgba):
    """Label the pieces. Emblem pieces are bright teal/green, lettering is dark; navy lettering has more blue than green."""
    lab, n = ndi.label(rgba[..., 3] > 30, structure=np.ones((3, 3)))
    emblem = np.zeros(lab.shape, bool)
    navy = np.zeros(lab.shape, bool)
    for i in range(1, n + 1):
        m = lab == i
        if not m.any():
            continue
        r, g, b = rgba[..., :3][m].mean(axis=0)
        if g > 120:
            emblem |= m
        elif b > g:
            navy |= m
    return lab, emblem, navy


def trim(rgba, pad=6):
    ys, xs = np.where(rgba[..., 3] > 8)
    return rgba[max(ys.min() - pad, 0):ys.max() + pad + 1, max(xs.min() - pad, 0):xs.max() + pad + 1]


def clean_alpha(im, floor=10, min_area=12):
    """Resizing with a sharpening filter leaves faint ripples in the transparency; zero them and drop tiny stray pieces."""
    a = np.asarray(im).copy()
    a[a[..., 3] < floor] = 0
    lab, n = ndi.label(a[..., 3] > 0, structure=np.ones((3, 3)))
    sizes = ndi.sum(a[..., 3] > 0, lab, range(1, n + 1))
    for i in np.where(sizes < min_area)[0]:
        a[lab == i + 1] = 0
    return Image.fromarray(a, "RGBA")


def to_width(arr, width):
    im = Image.fromarray(arr, "RGBA")
    # smallest real piece (the dot of the i) is ~300 px, so anything under 100 is a leftover
    return clean_alpha(im.resize((width, round(im.height * width / im.width)), Image.LANCZOS), min_area=100)


def emblem_square(emblem_rgba, size, scale):
    """Centre the emblem in a transparent square, using `scale` of the side."""
    im = Image.fromarray(emblem_rgba, "RGBA")
    k = size * scale / max(im.size)
    im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(im, ((size - im.width) // 2, (size - im.height) // 2), im)
    return clean_alpha(canvas)


def _icon_plate(size, rounded):
    big = 4
    s = size * big
    plate = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(plate)
    if rounded:
        d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=INK + (255,))
    else:
        d.rectangle([0, 0, s, s], fill=INK + (255,))
    return plate


def plate_icon(emblem_rgba, size, scale, rounded=True):
    """App icon: the emblem on the brand dark green."""
    s = size * 4
    plate = _icon_plate(size, rounded)
    plate.alpha_composite(emblem_square(emblem_rgba, s, scale))
    return plate.resize((size, size), Image.LANCZOS)


def plate_logo_icon(logo_rgba, size, scale, rounded=True):
    """App icon: the full dashboard logo on the brand dark green."""
    s = size * 4
    plate = _icon_plate(size, rounded)
    artwork = Image.fromarray(logo_rgba, "RGBA")
    k = s * scale / max(artwork.size)
    artwork = artwork.resize((round(artwork.width * k), round(artwork.height * k)), Image.LANCZOS)
    plate.alpha_composite(artwork, ((s - artwork.width) // 2, (s - artwork.height) // 2))
    return plate.resize((size, size), Image.LANCZOS)


def save_webp(im, path):
    im.save(path, "WEBP", quality=92, method=6, alpha_quality=100)       # ~4x smaller than PNG, transparency kept


def main():
    IMG.mkdir(parents=True, exist_ok=True)
    PWA.mkdir(parents=True, exist_ok=True)
    rgba = cut_out(SOURCE)
    lab, emblem_mask, navy_mask = split_parts(rgba)
    save_webp(to_width(trim(rgba), FULL_WIDTH), IMG / "logo-light.webp")

    dark = rgba.copy()
    word = (lab > 0) & ~emblem_mask
    dark[word & ~navy_mask, :3] = DARK_PESA
    dark[navy_mask, :3] = DARK_WISE
    dark_logo = to_width(trim(dark), FULL_WIDTH)
    save_webp(dark_logo, IMG / "logo-dark.webp")

    only_emblem = rgba.copy()
    only_emblem[~emblem_mask, 3] = 0
    emblem = trim(only_emblem, pad=4)
    save_webp(emblem_square(emblem, 256, 0.94), IMG / "logo-emblem.webp")

    app_logo = trim(np.asarray(dark_logo))
    plate_logo_icon(app_logo, 192, 0.78).save(PWA / "icon-192.png", optimize=True)
    plate_logo_icon(app_logo, 512, 0.78).save(PWA / "icon-512.png", optimize=True)
    plate_logo_icon(app_logo, 512, 0.78, rounded=False).save(PWA / "icon-maskable-512.png", optimize=True)
    plate_logo_icon(app_logo, 180, 0.78, rounded=False).save(PWA / "apple-touch-icon.png", optimize=True)
    plate_icon(emblem, 32, 0.72).save(PWA / "favicon-32.png", optimize=True)
    print("brand files written to", IMG, "and", PWA)


if __name__ == "__main__":
    main()
