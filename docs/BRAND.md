# PesaWise brand assets

The logo comes from `tools/brand/logo-source.jpg`. Everything else is generated from it by one script:

```bash
pip install -r requirements-tools.txt     # one-off: Pillow, numpy, scipy (NOT needed to run the app or its tests)
python tools/make_brand.py
```

| File | Use |
|---|---|
| `static/img/logo-light.webp` | Full logo for **light** backgrounds (sign-in pages in light mode, PDF reports, README on GitHub light theme) |
| `static/img/logo-dark.webp` | Same logo with the lettering recoloured for **dark** backgrounds (sidebar, sign-in pages in dark mode, README on GitHub dark theme) |
| `static/img/logo-emblem.webp` | The symbol only |
| `static/pwa/icon-192.png`, `icon-512.png` | App icons (emblem on the brand green, rounded) |
| `static/pwa/icon-maskable-512.png` | Full-bleed Android icon; the emblem stays inside the central 80% safe zone |
| `static/pwa/apple-touch-icon.png`, `favicon-32.png` | iPhone home-screen icon and browser tab icon |

## Why two logo files
The original lettering is dark green ("pesa") and navy ("wise"), which cannot be read on a dark background. The dark version keeps the
emblem unchanged and recolours only the lettering: "pesa" in light green, "wise" in near-white. The page swaps between them with the theme
(`.logo-light` / `.logo-dark` in `static/css/style.css`), and the sidebar, which is dark in both themes, always uses the dark version.

## How the background was removed
The artwork has a soft grey-white background, so a simple "make white transparent" would leave a pale halo around the edges on dark
backgrounds. Instead each edge pixel takes its colour from the nearest solid logo pixel and only its coverage is estimated. Stray
JPEG-noise specks are removed. `core/test_brand.py` checks transparency, stray pieces, contrast of the lettering on every background it
is used on, and the maskable icon's safe zone.

## Changing the logo
Replace `tools/brand/logo-source.jpg` (a logo on a plain light background works best), run `python tools/make_brand.py`, then
`python manage.py test`. Bump `PWA_VERSION` in `core/pwa.py` so installed apps refresh their icons.
