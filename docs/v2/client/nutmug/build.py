"""Build the Nut.Mug client story PDF.

    python3 docs/v2/client/nutmug/build.py

Fills story.template.html (icons, timeline, cover art, logo, sample QR), writes the
built HTML to a temp dir and prints it to meelmate-nutmug-story.pdf with headless Chrome.
"""
from __future__ import annotations

import base64
import math
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
TEMPLATE = HERE / "story.template.html"
OUT_PDF = HERE / "meelmate-nutmug-story.pdf"
LOGO = REPO / "brand" / "meelmate-logo.png"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def icon(body: str, color: str = "#3a312b", size: int = 22, sw: float = 1.8) -> str:
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{body}</svg>'
    )


CHECK = (
    '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="8" fill="#2f5e4f"/>'
    '<path d="M4.6 8.3l2.2 2.2 4.6-4.9" fill="none" stroke="#fff" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)
CHECK_G = icon('<path d="M5 12.5l4.5 4.5L19 7.5"/>', "#1f6a52", 13, 2.6)

ICONS = {
    "I_USER": icon('<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4.2 3.6-6.5 8-6.5s8 2.3 8 6.5"/>', "#7a3e1d"),
    "I_MONITOR": icon('<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', "#2f5e4f"),
    "I_PHONE": icon('<rect x="7" y="2" width="10" height="20" rx="2.5"/><path d="M11 18h2"/>', "#5b3d8f"),
    "I_FLAME": icon(
        '<path d="M12 22c4 0 7-2.8 7-6.8 0-4.6-4.2-6.6-5.2-11.2-2.8 1.8-4 4.6-4 7-1-.8-1.8-2-2-3.6C6.4 9.2 5 11.8 5 15.2 5 19.2 8 22 12 22z"/>',
        "#c9701c",
    ),
    "I_CUP": icon(
        '<path d="M4 9h13v5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V9z"/><path d="M17 11h1.5a2.5 2.5 0 0 1 0 5H17"/>'
        '<path d="M8 2.5c0 1.5 1 1.5 1 3M12 2.5c0 1.5 1 1.5 1 3"/>',
        "#8a5a2e",
    ),
    "I_CLIP": icon(
        '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4h6v3H9zM8.5 11.5h7M8.5 15.5h5"/>',
        "#2f5e4f",
        18,
    ),
    "I_WIFIOFF": icon(
        '<path d="M2 8.5a15 15 0 0 1 20 0M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0"/>'
        '<circle cx="12" cy="19" r="1" fill="#8a4b0f"/><path d="M3 3l18 18"/>',
        "#8a4b0f",
        13,
        2.2,
    ),
    "I_DEVICES": icon(
        '<rect x="2" y="4" width="14" height="10" rx="1.5"/><path d="M6 18h6M9 14v4"/>'
        '<rect x="17" y="8" width="5" height="11" rx="1.2"/>',
        "#2f5e4f",
    ),
    "I_LOCK": icon('<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7.5a4 4 0 0 1 8 0V11"/>', "#2f5e4f"),
    "I_CLOUD": icon(
        '<path d="M7 18.5h10a4.2 4.2 0 0 0 .6-8.4A6 6 0 0 0 6.2 9.3 4.6 4.6 0 0 0 7 18.5z"/><path d="M12 15.5v-5M9.8 12.6 12 10.4l2.2 2.2"/>',
        "#2f5e4f",
    ),
    "I_SHIELD": icon('<path d="M12 3l8 3v6c0 5-3.5 8.2-8 9.2C7.5 20.2 4 17 4 12V6l8-3z"/><path d="M8.8 12.2l2.2 2.2 4.2-4.4"/>', "#2f5e4f"),
    "I_CLIP2": icon('<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4h6v3H9zM8.5 11.5h7M8.5 15.5h5"/>', "#2f5e4f"),
    "I_USERS": icon(
        '<circle cx="9" cy="8" r="3.4"/><path d="M2.5 20c0-3.6 2.9-5.6 6.5-5.6s6.5 2 6.5 5.6"/>'
        '<circle cx="17" cy="9" r="2.6"/><path d="M17 14.6c2.6 0 4.5 1.6 4.5 4.4"/>',
        "#2f5e4f",
    ),
    "I_LOCKSM": icon('<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7.5a4 4 0 0 1 8 0V11"/>', "#532f1b", 10, 2.4),
}

STOPS = ["3:30 pm", "4:15", "7:00", "8:00", "9:00", "9:45", "Midnight", "Morning"]


def timeline(current: int) -> str:
    parts = ['<div class="tl" aria-label="Time of evening">']
    for i, label in enumerate(STOPS, start=1):
        cls = "now" if i == current else ("past" if i < current else "")
        parts.append(f'<div class="stop {cls}"><span class="d"></span>{label}</div>')
    parts.append("</div>")
    return "".join(parts)


def fake_qr(mm: float = 19) -> str:
    """Decorative QR-like pattern. Deliberately not a real code: sample bills must not pay anyone."""
    n = 25
    rnd = random.Random(14)
    grid = [[rnd.random() < 0.48 for _ in range(n)] for _ in range(n)]

    def finder(r0: int, c0: int) -> None:
        for r in range(-1, 8):
            for c in range(-1, 8):
                rr, cc = r0 + r, c0 + c
                if 0 <= rr < n and 0 <= cc < n:
                    on = 0 <= r <= 6 and 0 <= c <= 6 and (r in (0, 6) or c in (0, 6) or (2 <= r <= 4 and 2 <= c <= 4))
                    grid[rr][cc] = on

    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    d = "".join(f"M{c + 2} {r + 2}h1v1h-1z" for r in range(n) for c in range(n) if grid[r][c])
    s = n + 4
    return (
        f'<svg width="{mm}mm" height="{mm}mm" viewBox="0 0 {s} {s}" shape-rendering="crispEdges" aria-hidden="true">'
        f'<rect width="{s}" height="{s}" fill="#fff"/><path d="{d}" fill="#1d1d1d"/></svg>'
    )


def cover_lights() -> str:
    w, h = 1188, 290

    def strand(p0, p1, p2, count, r, glow, opacity):
        out = [
            f'<path d="M{p0[0]} {p0[1]} Q{p1[0]} {p1[1]} {p2[0]} {p2[1]}" fill="none" stroke="#5a4636" stroke-width="2" opacity="{opacity}"/>'
        ]
        for k in range(count):
            t = (k + 0.5) / count
            x = (1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t**2 * p2[0]
            y = (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t**2 * p2[1]
            out.append(
                f'<g opacity="{opacity}"><circle cx="{x:.1f}" cy="{y + r + 6:.1f}" r="{glow}" fill="url(#bulbglow)"/>'
                f'<rect x="{x - 2.5:.1f}" y="{y:.1f}" width="5" height="6" rx="1" fill="#5a4636"/>'
                f'<ellipse cx="{x:.1f}" cy="{y + r + 6:.1f}" rx="{r * 0.82:.1f}" ry="{r:.1f}" fill="#ffd88f"/>'
                f'<ellipse cx="{x - r * 0.25:.1f}" cy="{y + r + 4:.1f}" rx="{r * 0.25:.1f}" ry="{r * 0.4:.1f}" fill="#fff6dc"/></g>'
            )
        return "".join(out)

    back = strand((-30, -20), (594, 210), (1220, 0), 14, 4.2, 20, 0.55)
    front = strand((-30, 30), (560, 330), (1220, 40), 17, 6, 30, 1)
    moon = (
        '<circle cx="1080" cy="120" r="26" fill="#f6e7c8" opacity=".9"/>'
        '<circle cx="1094" cy="110" r="24" fill="#1d1510"/>'
    )
    stars = "".join(
        f'<circle cx="{x}" cy="{y}" r="{r}" fill="#f6ead9" opacity="{o}"/>'
        for x, y, r, o in [(820, 40, 1.4, .6), (930, 90, 1, .5), (1010, 30, 1.6, .7), (720, 120, 1, .4), (1150, 200, 1.2, .5), (880, 180, 1, .35)]
    )
    return (
        f'<svg class="lights" viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMin slice" aria-hidden="true">'
        '<defs><radialGradient id="bulbglow"><stop offset="0" stop-color="#ffc56b" stop-opacity=".55"/>'
        '<stop offset="1" stop-color="#ffc56b" stop-opacity="0"/></radialGradient></defs>'
        f"{stars}{moon}{back}{front}</svg>"
    )


def cover_leaves() -> str:
    rnd = random.Random(7)
    w, h = 1188, 240
    greens = ["#1d3328", "#22402f", "#284a37", "#18291f", "#2e5240"]
    leaves = []
    for _ in range(46):
        side = rnd.random()
        x = rnd.uniform(700, 1220) if side < 0.88 else rnd.uniform(-40, 120)
        y = rnd.uniform(150, 260) if x > 700 else rnd.uniform(235, 275)
        s = rnd.uniform(0.7, 1.5) if x > 700 else rnd.uniform(0.35, 0.6)
        ang = rnd.uniform(-160, -20)
        col = rnd.choice(greens)
        leaves.append(
            f'<g transform="translate({x:.0f} {y:.0f}) rotate({ang:.0f}) scale({s:.2f})">'
            f'<path d="M0 0C24-26 70-28 104 0 70 28 24 26 0 0z" fill="{col}"/>'
            f'<path d="M4 0H98" stroke="#0f1d15" stroke-width="1.6" opacity=".55"/></g>'
        )
    return f'<svg class="leaves" viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMax slice" aria-hidden="true">{"".join(leaves)}</svg>'


def top_items() -> str:
    items = [("Chaya", 214), ("Kilikkoodu", 88), ("Chicken mandi", 31), ("Kothu porotta", 24), ("Avil milk", 19)]
    top = items[0][1]
    rows = []
    for name, qty in items:
        pct = max(6, math.floor(qty / top * 100))
        rows.append(
            '<div style="display:flex;align-items:center;gap:1.4mm;font-size:5.8pt;color:#2a2420;padding:.5mm 0">'
            f'<span style="width:17mm">{name}</span>'
            f'<span style="flex:1;height:2mm;background:#f1e9de;border-radius:2px;overflow:hidden">'
            f'<span style="display:block;height:100%;width:{pct}%;background:#7a3e1d"></span></span>'
            f'<b style="width:5mm;text-align:right">{qty}</b></div>'
        )
    return "".join(rows)


def logo_data_uri() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        small = Path(tmp) / "logo.png"
        subprocess.run(["sips", "-Z", "256", str(LOGO), "--out", str(small)], check=True, capture_output=True)
        return "data:image/png;base64," + base64.b64encode(small.read_bytes()).decode()


def build_html() -> str:
    html = TEMPLATE.read_text(encoding="utf-8")
    subs = {
        "LOGO": logo_data_uri(),
        "QR": fake_qr(),
        "COVER_LIGHTS": cover_lights(),
        "COVER_LEAVES": cover_leaves(),
        "CHK": CHECK,
        "CHK_G": CHECK_G,
        "TOPITEMS": top_items(),
        **ICONS,
        **{f"TL{i}": timeline(i) for i in range(1, 9)},
    }
    for key, val in subs.items():
        html = html.replace("{{" + key + "}}", val)
    if "{{" in html:
        left = html[html.index("{{") : html.index("{{") + 40]
        sys.exit(f"unfilled placeholder near: {left}")
    return html


def main() -> None:
    out_html = Path(os.environ.get("STORY_HTML_OUT", tempfile.gettempdir())) / "meelmate-nutmug-story.html"
    out_html.write_text(build_html(), encoding="utf-8")
    OUT_PDF.unlink(missing_ok=True)
    # Chrome sometimes exits non-zero on teardown after writing the PDF, so judge by the file.
    with tempfile.TemporaryDirectory() as profile:
        run = subprocess.run(
            [
                CHROME,
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={profile}",
                "--virtual-time-budget=4000",
                f"--print-to-pdf={OUT_PDF}",
                out_html.as_uri(),
            ],
            capture_output=True,
            text=True,
        )
    if not OUT_PDF.exists() or OUT_PDF.stat().st_size == 0:
        sys.exit(f"Chrome did not write the PDF:\n{run.stderr[-2000:]}")
    print(f"HTML {out_html}\nPDF  {OUT_PDF}")


if __name__ == "__main__":
    main()
