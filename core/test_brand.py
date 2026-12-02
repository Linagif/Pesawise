"""Brand asset tests. They use ONLY Pillow (already installed with ReportLab): no numpy or scipy, so they run anywhere
the app runs, including CI."""
import math
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from PIL import Image

BASE = Path(settings.BASE_DIR)
IMG, PWA = BASE / "static" / "img", BASE / "static" / "pwa"
SIDEBAR_GREEN, DARK_PAGE, LIGHT_PAGE, WHITE = (11, 46, 36), (15, 23, 20), (242, 245, 242), (255, 255, 255)


def lum(rgb):
    lin = [(c / 255) / 12.92 if c / 255 <= 0.03928 else (((c / 255) + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a, b):
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def alpha_values(im):
    return list(im.getchannel("A").getdata())


def piece_sizes(im):
    """Sizes (in pixels) of the separate connected pieces of the logo (8-connected, alpha > 0)."""
    w, h = im.size
    alpha = alpha_values(im)
    seen = bytearray(w * h)
    sizes = []
    for start in range(w * h):
        if not alpha[start] or seen[start]:
            continue
        seen[start] = 1
        stack, count = [start], 0
        while stack:
            i = stack.pop()
            count += 1
            y, x = divmod(i, w)
            for ny in (y - 1, y, y + 1):
                if 0 <= ny < h:
                    for nx in (x - 1, x, x + 1):
                        if 0 <= nx < w:
                            j = ny * w + nx
                            if alpha[j] and not seen[j]:
                                seen[j] = 1
                                stack.append(j)
        sizes.append(count)
    return sizes


def lettering_pixels(path):
    """Solid pixels of the wordmark (the right-hand part of the logo, where the lettering is)."""
    im = Image.open(path).convert("RGBA")
    right = im.crop((int(im.width * 0.45), 0, im.width, im.height))
    return [p[:3] for p in list(right.getdata())[::7] if p[3] > 200]


def worst_contrast(pixels, background, percentile=5):
    ratios = sorted(contrast(p, background) for p in pixels)
    return ratios[int(len(ratios) * percentile / 100)]


class LogoFileTests(TestCase):
    def test_files_exist_with_sensible_shape(self):
        for name in ("logo-light.webp", "logo-dark.webp"):
            im = Image.open(IMG / name)
            self.assertEqual((im.format, im.mode, im.width), ("WEBP", "RGBA", 720), name)
            self.assertTrue(3.0 < im.width / im.height < 4.0, name)
        emblem = Image.open(IMG / "logo-emblem.webp")
        self.assertEqual(emblem.size, (256, 256))

    def test_background_is_really_transparent(self):
        solid_range = {"logo-light.webp": (0.08, 0.6), "logo-dark.webp": (0.08, 0.6), "logo-emblem.webp": (0.01, 0.6)}   # emblem is a thin ring and arrow
        for name, (low, high) in solid_range.items():
            im = Image.open(IMG / name).convert("RGBA")
            for corner in ((0, 0), (im.width - 1, 0), (0, im.height - 1), (im.width - 1, im.height - 1)):
                self.assertEqual(im.getpixel(corner)[3], 0, name)
            alpha = alpha_values(im)
            share = alpha.count(255) / len(alpha)
            self.assertTrue(low < share < high, f"{name}: {share:.3f} of pixels opaque")      # content present, not a filled box

    def test_no_stray_specks_left_from_the_original_jpeg(self):
        for name in ("logo-light.webp", "logo-dark.webp"):
            sizes = piece_sizes(Image.open(IMG / name).convert("RGBA"))
            self.assertGreaterEqual(min(sizes), 100, name)
            self.assertLessEqual(len(sizes), 16, name)                                       # about a dozen real pieces

    def test_files_stay_small_for_fast_page_loads(self):
        for name in ("logo-light.webp", "logo-dark.webp"):
            self.assertLess((IMG / name).stat().st_size, 80 * 1024, name)

    def test_light_logo_is_readable_on_light_backgrounds(self):
        pixels = lettering_pixels(IMG / "logo-light.webp")
        for background in (LIGHT_PAGE, WHITE):
            self.assertGreaterEqual(worst_contrast(pixels, background), 4.5, background)

    def test_dark_logo_is_readable_on_dark_backgrounds(self):
        pixels = lettering_pixels(IMG / "logo-dark.webp")
        for background in (SIDEBAR_GREEN, DARK_PAGE):
            self.assertGreaterEqual(worst_contrast(pixels, background), 4.5, background)

    def test_this_is_why_two_variants_exist(self):
        """The original lettering is dark green and navy: unreadable on dark backgrounds."""
        self.assertLess(worst_contrast(lettering_pixels(IMG / "logo-light.webp"), DARK_PAGE, percentile=50), 3.0)


class IconFileTests(TestCase):
    def test_sizes(self):
        for name, size in {"icon-192.png": 192, "icon-512.png": 512, "icon-maskable-512.png": 512,
                           "apple-touch-icon.png": 180, "favicon-32.png": 32}.items():
            self.assertEqual(Image.open(PWA / name).size, (size, size), name)

    def test_app_icons_show_the_dashboard_wordmark(self):
        for name in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "apple-touch-icon.png"):
            im = Image.open(PWA / name).convert("RGBA")
            background = Image.new("RGBA", im.size, SIDEBAR_GREEN + (255,))
            background.alpha_composite(im)
            points = [
                (index % im.width, index // im.width)
                for index, (r, g, b, _) in enumerate(background.getdata())
                if abs(r - 11) + abs(g - 46) + abs(b - 36) > 24
            ]
            left, right = min(x for x, _ in points), max(x for x, _ in points)
            top, bottom = min(y for _, y in points), max(y for _, y in points)
            self.assertGreater((right - left) / (bottom - top), 3.0, name)

    def test_maskable_icon_keeps_the_wordmark_inside_the_safe_zone(self):
        """Android crops maskable icons to a circle; everything important must be inside the central 80%."""
        im = Image.open(PWA / "icon-maskable-512.png").convert("RGB")
        farthest, found = 0.0, False
        for index, (r, g, b) in enumerate(im.getdata()):
            if abs(r - 11) + abs(g - 46) + abs(b - 36) > 24:                                  # not the plain brand green
                y, x = divmod(index, im.width)
                farthest = max(farthest, math.hypot(y - 256, x - 256))
                found = True
        self.assertTrue(found)                                                                # the logo is actually there
        self.assertLessEqual(farthest, 0.40 * 512, f"content reaches radius {farthest:.0f}px")

    def test_maskable_and_apple_icons_are_full_bleed(self):
        for name in ("icon-maskable-512.png", "apple-touch-icon.png"):
            self.assertEqual(Image.open(PWA / name).convert("RGBA").getchannel("A").getextrema(), (255, 255), name)

    def test_regular_icons_have_rounded_transparent_corners(self):
        for name in ("icon-192.png", "icon-512.png"):
            im = Image.open(PWA / name).convert("RGBA")
            self.assertEqual(im.getpixel((0, 0))[3], 0, name)
            self.assertEqual(im.getpixel((im.width // 2, im.height // 2))[3], 255, name)


class LogoInPagesTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("logo", "l@example.com", "S3cure-pass-987")

    def test_sign_in_page_has_both_variants_with_hashed_urls_and_sizes(self):
        html = self.client.get(reverse("login")).content.decode()
        self.assertRegex(html, r'<img class="logo-light" src="/static/img/logo-light\.webp\?v=[0-9a-f]{8}" alt="PesaWise" width="720" height="203">')
        self.assertRegex(html, r'<img class="logo-dark" src="/static/img/logo-dark\.webp\?v=[0-9a-f]{8}" alt=""')
        self.assertNotIn("Pesa<span>Wise</span>", html)                                      # the old text logo is gone

    def test_every_account_page_shows_the_logo(self):
        for name in ("login", "accounts:register", "password_reset"):
            self.assertIn("logo-light.webp", self.client.get(reverse(name)).content.decode(), name)

    def test_sidebar_uses_the_dark_variant_with_alt_text(self):
        self.client.login(username="logo", password="S3cure-pass-987")
        html = self.client.get(reverse("dashboard:home")).content.decode()
        self.assertRegex(html, r'<img class="brand-logo" src="/static/img/logo-dark\.webp\?v=[0-9a-f]{8}" alt="PesaWise"')
        self.assertEqual(html.count('alt="PesaWise"'), 1)                                    # announced once, not twice

    def test_theme_swaps_the_variant(self):
        css = (BASE / "static" / "css" / "style.css").read_text()
        for rule in (r"\.logo-dark\{display:none\}", r'\[data-bs-theme="dark"\] \.logo-light\{display:none\}',
                     r'\[data-bs-theme="dark"\] \.logo-dark\{display:inline-block\}'):
            self.assertRegex(css, rule)

    def test_every_image_a_page_points_to_exists(self):
        html = self.client.get(reverse("login")).content.decode()
        for src in re.findall(r'src="(/static/[^"?]+)', html) + re.findall(r'href="(/static/pwa/[^"?]+)', html):
            self.assertTrue((BASE / src.lstrip("/")).exists(), src)

    def test_readme_logo_files_exist(self):
        readme = (BASE / "README.md").read_text()
        for path in re.findall(r'(?:srcset|src)="(static/img/[^"]+)"', readme):
            self.assertTrue((BASE / path).exists(), path)
        self.assertIn("prefers-color-scheme: dark", readme)

    def test_source_artwork_is_kept_so_assets_can_be_regenerated(self):
        self.assertTrue((BASE / "tools" / "brand" / "logo-source.jpg").exists())
        self.assertTrue((BASE / "tools" / "make_brand.py").exists())


class PdfLogoTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_user("pdf", "p@example.com", "S3cure-pass-987")
        self.client.login(username="pdf", password="S3cure-pass-987")

    def test_report_pdf_contains_the_logo_image(self):
        r = self.client.get(reverse("dashboard:report_pdf"), {"kind": "monthly"})
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"/Subtype /Image", r.content)

    def test_report_still_works_if_the_logo_cannot_be_read(self):
        with mock.patch("reportlab.platypus.Image", side_effect=OSError("missing")):
            r = self.client.get(reverse("dashboard:report_pdf"), {"kind": "monthly"})
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "application/pdf"))
        self.assertNotIn(b"/Subtype /Image", r.content)                                     # fell back to the text title
