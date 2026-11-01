"""Build the MeelMate plate-monogram logo pack (SVG sources) into docs/v2/design/logo/.

Run from anywhere: `python3 docs/v2/design/logo/make_logo.py`, then `docs/v2/design/logo/render.sh`
for the PNGs. Needs fontTools + brotli and `web/node_modules` (IBM Plex Sans SemiBold for the name).
"""
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

REPO = Path(__file__).resolve().parents[4]
OUT = REPO / "docs/v2/design/logo"
FONT = REPO / "web/node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-600-normal.woff2"

INK, RED, CREAM = "#1F1D1A", "#B23A2E", "#F4EEE2"
RED_ON_DARK = "#E2584A"


def mark(ink=INK, red=RED, rim_opacity=".45"):
    """Fork · plate with M · knife, drawn on a 64 x 64 grid."""
    return f"""<g fill="none" stroke-linecap="round" stroke-linejoin="round">
  <circle cx="32" cy="32" r="18" stroke="{ink}" stroke-width="3.4"/>
  <circle cx="32" cy="32" r="13" stroke="{ink}" stroke-width="1.4" opacity="{rim_opacity}"/>
  <path d="M25.5 38V26.5l6.5 7 6.5-7V38" stroke="{red}" stroke-width="3.4"/>
  <path d="M4 10v9 M8 10v9 M12 10v9 M4 19a4 4 0 0 0 8 0 M8 23v31" stroke="{ink}" stroke-width="2.2"/>
  <path d="M56 26v28" stroke="{ink}" stroke-width="3"/>
</g>
<path d="M54.5 10c4.5 3 6 9 6 16h-6Z" fill="{ink}"/>"""


def small(ink=INK, red=RED, disc=CREAM):
    """Browser-tab version on a 32 x 32 grid: plate + a big M only, so it reads at 16 px."""
    return f"""<circle cx="16" cy="16" r="16" fill="{disc}"/>
<circle cx="16" cy="16" r="13.4" fill="none" stroke="{ink}" stroke-width="2.4"/>
<path d="M9.6 22.4V10.2l6.4 8.6 6.4-8.6v12.2" fill="none" stroke="{red}" stroke-width="2.7" stroke-linecap="square" stroke-linejoin="miter"/>"""


def text_path(text, size, tracking, x0=0.0, baseline=0.0):
    """Outline `text` in IBM Plex Sans SemiBold; returns (svg path d, width)."""
    font = TTFont(FONT)
    gs = font.getGlyphSet()
    cmap = font.getBestCmap()
    scale = size / font["head"].unitsPerEm
    pen = SVGPathPen(gs)
    x = x0
    last_adv = 0.0
    for i, ch in enumerate(text):
        name = cmap[ord(ch)]
        g = gs[name]
        g.draw(TransformPen(pen, (scale, 0, 0, -scale, x, baseline)))
        last_adv = g.width * scale
        x += last_adv + (tracking * size if i < len(text) - 1 else 0)
    cap = font["OS/2"].sCapHeight * scale
    return pen.getCommands(), x - x0, cap


def wordmark(x, cy, ink, size=16.5, tracking=0.32, pad=5.0, line=1.4):
    """MEELMATE in spaced caps between two lines; returns (svg, width, height)."""
    _, w, cap = text_path("MEELMATE", size, tracking)
    top = cy - cap / 2
    d, w, cap = text_path("MEELMATE", size, tracking, x0=x, baseline=top + cap)
    h = cap + 2 * pad + 2 * line
    y1 = top - pad - line / 2
    y2 = top + cap + pad + line / 2
    svg = f"""<path d="{d}" fill="{ink}"/>
<path d="M{x:.2f} {y1:.2f}H{x + w:.2f} M{x:.2f} {y2:.2f}H{x + w:.2f}" stroke="{ink}" stroke-width="{line}"/>"""
    return svg, w, h


def doc(w, h, body, title):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.2f} {h:.2f}" '
        f'width="{w:.0f}" height="{h:.0f}" role="img" aria-label="{title}">\n'
        f"<title>{title}</title>\n{body}\n</svg>\n"
    )


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    files = {}
    files["meelmate-mark.svg"] = doc(64, 64, mark(), "MeelMate")
    files["meelmate-mark-dark.svg"] = doc(64, 64, mark(CREAM, RED_ON_DARK, ".5"), "MeelMate")
    files["meelmate-favicon.svg"] = doc(32, 32, small(), "MeelMate")

    # Horizontal lockup: mark + wordmark (website header, bills, letterhead).
    wm, ww, _ = wordmark(76, 32, INK, size=21, tracking=0.28)
    files["meelmate-logo-horizontal.svg"] = doc(76 + ww + 2, 64, mark() + "\n" + wm, "MeelMate")
    wm_d, ww_d, _ = wordmark(76, 32, CREAM, size=21, tracking=0.28)
    files["meelmate-logo-horizontal-dark.svg"] = doc(
        76 + ww_d + 2, 64, mark(CREAM, RED_ON_DARK, ".5") + "\n" + wm_d, "MeelMate"
    )

    # Stacked lockup: mark above wordmark (social profile, shop door sticker).
    _, sw, _ = text_path("MEELMATE", 16.5, 0.32)
    W = sw + 4
    mx = (W - 64) / 2
    wm_s, _, _ = wordmark(2, 82, INK)
    files["meelmate-logo-stacked.svg"] = doc(
        W, 100, f'<g transform="translate({mx:.2f} 0)">{mark()}</g>\n{wm_s}', "MeelMate"
    )

    # App icons (full-bleed cream square; the phone rounds the corners itself).
    def app_icon(scale):
        off = (100 - 64 * scale) / 2
        return doc(
            100, 100,
            f'<rect width="100" height="100" fill="{CREAM}"/>\n'
            f'<g transform="translate({off:.2f} {off:.2f}) scale({scale})">{mark()}</g>',
            "MeelMate",
        )

    files["meelmate-app-icon.svg"] = app_icon(1.3)  # iPhone / PWA "any"
    files["meelmate-app-icon-maskable.svg"] = app_icon(1.08)  # Android: inside the 80 % safe circle

    for name, svg in files.items():
        (OUT / name).write_text(svg)
        print("wrote", name)


if __name__ == "__main__":
    sys.exit(build())
