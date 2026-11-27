"""Kelhonic Power & Plumbing logo generator.

Concept: a hex-nut badge (the fitting common to electrical and plumbing trades).
Inside it, a "K": the stem is a copper pipe with flanges and a coupling, the upper
arm is a lightning bolt (power) and the lower arm is a pipe run ending in a water
drop (plumbing). Wordmark text is converted to outlines with fontTools.
"""
import io
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(sys.argv[1])
FONTS = ROOT / "static/vendor/fonts"
OUT = ROOT / "static/images"

NAVY, NAVY_DEEP, COPPER, COPPER_DARK, AMBER = "#102B50", "#0A1A31", "#E7A94B", "#B26E22", "#F7CF7E"


def text_path(text, font_file, size, x, y, tracking=0.0):
    """Return (svg path d, advance width) for text set at baseline (x, y)."""
    font = TTFont(io.BytesIO((FONTS / font_file).read_bytes()))
    gs, cmap = font.getGlyphSet(), font.getBestCmap()
    upm = font["head"].unitsPerEm
    scale = size / upm
    hmtx = font["hmtx"]
    parts, cursor = [], 0.0
    for ch in text:
        name = cmap.get(ord(ch))
        if name is None:
            continue
        pen = SVGPathPen(gs)
        gs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, x + cursor, y)))
        d = pen.getCommands()
        if d:
            parts.append(d)
        cursor += hmtx[name][0] * scale + tracking
    return " ".join(parts), cursor - tracking


DEFS = f"""
  <defs>
    <linearGradient id="kpRim" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{AMBER}"/><stop offset=".45" stop-color="{COPPER}"/><stop offset="1" stop-color="{COPPER_DARK}"/>
    </linearGradient>
    <radialGradient id="kpFace" cx=".38" cy=".32" r=".8">
      <stop offset="0" stop-color="#1D4475"/><stop offset=".55" stop-color="{NAVY}"/><stop offset="1" stop-color="{NAVY_DEEP}"/>
    </radialGradient>
    <linearGradient id="kpPipeV" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" stop-color="#7A4A16"/><stop offset=".3" stop-color="{AMBER}"/><stop offset=".55" stop-color="{COPPER}"/><stop offset="1" stop-color="#6E4012"/>
    </linearGradient>
    <linearGradient id="kpPipeD" gradientUnits="userSpaceOnUse" x1="54" y1="75.75" x2="48" y2="83.75">
      <stop offset="0" stop-color="#7A4A16"/><stop offset=".3" stop-color="{AMBER}"/><stop offset=".55" stop-color="{COPPER}"/><stop offset="1" stop-color="#6E4012"/>
    </linearGradient>
    <linearGradient id="kpBolt" x1="1" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#FFE3A3"/><stop offset=".4" stop-color="{AMBER}"/><stop offset="1" stop-color="{COPPER}"/>
    </linearGradient>
    <linearGradient id="kpDrop" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#BFE6FF"/><stop offset="1" stop-color="#3D9BE0"/>
    </linearGradient>
  </defs>"""


def hexagon(r, cx=60, cy=60):
    import math
    pts = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(-90, 270, 60)]
    return " ".join(f"{x:.2f},{y:.2f}" for x, y in pts), pts


def mark_body(detail=True):
    outer, _ = hexagon(56)
    inner, _ = hexagon(48.5)
    _, rivet_pts = hexagon(52.3)
    rivets = "".join(
        f'<circle cx="{x:.2f}" cy="{y:.2f}" r="1.9" fill="{COPPER_DARK}"/><circle cx="{x - .5:.2f}" cy="{y - .5:.2f}" r=".8" fill="#FFE3A3"/>'
        for x, y in rivet_pts) if detail else ""
    shine = (f'<path d="M24 40 L60 19 L96 40" fill="none" stroke="#FFFFFF" stroke-opacity=".07" stroke-width="10" stroke-linejoin="round"/>'
             if detail else "")
    # K artwork drawn in a 0–120 space, then fitted inside the hex face.
    k = f"""
    <g transform="translate(60 60) scale(.9) translate(-58.5 -60)">
      <!-- lower arm: pipe run with flange, ending in a drop -->
      <line x1="38" y1="70" x2="64" y2="89.5" stroke="url(#kpPipeD)" stroke-width="10"/>
      <line x1="69" y1="84.5" x2="60.6" y2="95.7" stroke="{COPPER_DARK}" stroke-width="4.2"/>
      <line x1="68.5" y1="84" x2="60.1" y2="95.2" stroke="{AMBER}" stroke-width="1.2" stroke-opacity=".8"/>
      <path d="M74 89.5 C74 89.5 69.6 95.3 69.6 98.2 A4.4 4.4 0 0 0 78.4 98.2 C78.4 95.3 74 89.5 74 89.5Z" fill="url(#kpDrop)"/>
      {'<ellipse cx="72.4" cy="97.4" rx="1" ry="1.7" fill="#fff" fill-opacity=".75"/>' if detail else ''}
      <!-- upper arm: lightning bolt -->
      <path d="M73 27 H85 L63 49 H72 L38 70 L54 46 H46 Z" fill="url(#kpBolt)" stroke="{COPPER_DARK}" stroke-width=".9" stroke-linejoin="round"/>
      {'<path d="M76 29.5 H81 L62 48" fill="none" stroke="#fff" stroke-opacity=".55" stroke-width="1"/>' if detail else ''}
      <!-- stem: vertical pipe with end flanges and a coupling -->
      <rect x="30" y="31" width="11" height="58" fill="url(#kpPipeV)"/>
      <rect x="26.5" y="28" width="18" height="5.5" rx="1" fill="url(#kpPipeV)" stroke="{COPPER_DARK}" stroke-width=".6"/>
      <rect x="26.5" y="86.5" width="18" height="5.5" rx="1" fill="url(#kpPipeV)" stroke="{COPPER_DARK}" stroke-width=".6"/>
      <rect x="27.5" y="62" width="16" height="12" rx="1.5" fill="url(#kpPipeV)" stroke="{COPPER_DARK}" stroke-width=".6"/>
      {'<line x1="27.5" y1="66" x2="43.5" y2="66" stroke="#6E4012" stroke-width=".6"/><line x1="27.5" y1="70" x2="43.5" y2="70" stroke="#6E4012" stroke-width=".6"/>' if detail else ''}
      {'<rect x="32.6" y="34" width="1.6" height="27" fill="#fff" fill-opacity=".35"/><rect x="32.6" y="75.5" width="1.6" height="10" fill="#fff" fill-opacity=".35"/>' if detail else ''}
    </g>"""
    return f"""
    <polygon points="{outer}" fill="url(#kpRim)"/>
    <polygon points="{inner}" fill="url(#kpFace)" stroke="{NAVY_DEEP}" stroke-width="1"/>
    {rivets}{shine}{k}"""


def mark_svg(detail=True, label="Kelhonic Power &amp; Plumbing Solutions"):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" role="img" aria-label="{label}">'
            f'{DEFS}{mark_body(detail)}</svg>\n')


def full_logo(dark_text=True):
    ink = NAVY if dark_text else "#FFFFFF"
    sub = "#4A5A6E" if dark_text else "#C9D3DF"
    name_d, name_w = text_path("KELHONIC", "barlow-condensed-latin-700-normal.woff2", 64, 136, 66, tracking=2.2)
    sub_d, sub_w = text_path("POWER & PLUMBING SOLUTIONS", "barlow-condensed-latin-600-normal.woff2", 19.5, 137, 98, tracking=2.6)
    width = 136 + max(name_w, sub_w) + 8
    rule_end = 136 + name_w
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} 120" role="img" '
            f'aria-label="Kelhonic Power &amp; Plumbing Solutions">{DEFS}'
            f'<g>{mark_body(True)}</g>'
            f'<path d="{name_d}" fill="{ink}"/>'
            f'<rect x="137" y="75" width="{rule_end - 137:.1f}" height="3" fill="{COPPER}"/>'
            f'<path d="{sub_d}" fill="{sub}"/></svg>\n'), width


def favicon():
    """Simplified for 16–32 px: no rivets, heavier shapes."""
    return mark_svg(detail=False, label="Kelhonic")


def maskable_svg():
    # Mark at 70% on a full-bleed navy square so Android's safe zone keeps it intact.
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">{DEFS}'
            f'<rect width="120" height="120" fill="{NAVY_DEEP}"/>'
            f'<g transform="translate(60 60) scale(.7) translate(-60 -60)">{mark_body(True)}</g></svg>\n')


def touch_svg():
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">{DEFS}'
            f'<rect width="120" height="120" fill="{NAVY_DEEP}"/>'
            f'<g transform="translate(60 60) scale(.86) translate(-60 -60)">{mark_body(True)}</g></svg>\n')


if __name__ == "__main__":
    (OUT / "mark.svg").write_text(mark_svg())
    (OUT / "favicon.svg").write_text(favicon())
    dark, w = full_logo(True)
    light, _ = full_logo(False)
    (OUT / "logo.svg").write_text(dark)
    (OUT / "logo-light.svg").write_text(light)
    (OUT / "icons").mkdir(exist_ok=True)
    (Path("/tmp") / "maskable.svg").write_text(maskable_svg())
    (Path("/tmp") / "touch.svg").write_text(touch_svg())
    print("logo width", round(w))
