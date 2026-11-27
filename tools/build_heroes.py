"""Generate the default hero background pictures (one per page) in the brand palette.

These are illustrations meant to sit under the navy hero overlay until real photos are uploaded in
Website content -> Page heroes. Run:  python tools/build_heroes.py <project root>
"""
import math
import random
import subprocess
import sys
from pathlib import Path

W, H = 1920, 800
NAVY_DEEP, NAVY, DUSK, COPPER, AMBER, SKYBLUE = "#081427", "#102B50", "#1D4475", "#E7A94B", "#F7CF7E", "#5F9AD0"
SIL = "#07111F"


def sky(glow_x=0.7, glow=True):
    g = f"""<defs>
  <linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
    <stop offset="0" stop-color="{NAVY_DEEP}"/><stop offset=".55" stop-color="{DUSK}"/><stop offset=".82" stop-color="#C77B3A"/><stop offset="1" stop-color="{AMBER}"/>
  </linearGradient>
  <radialGradient id="sun" cx="{glow_x}" cy=".86" r=".35"><stop offset="0" stop-color="#FFE3A3" stop-opacity=".95"/><stop offset=".35" stop-color="{COPPER}" stop-opacity=".45"/><stop offset="1" stop-color="{COPPER}" stop-opacity="0"/></radialGradient>
  <linearGradient id="copperV" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#6E4012"/><stop offset=".35" stop-color="{AMBER}"/><stop offset=".6" stop-color="{COPPER}"/><stop offset="1" stop-color="#5A3410"/></linearGradient>
  <linearGradient id="copperH" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6E4012"/><stop offset=".35" stop-color="{AMBER}"/><stop offset=".6" stop-color="{COPPER}"/><stop offset="1" stop-color="#5A3410"/></linearGradient>
  <linearGradient id="panel" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2B5C9A"/><stop offset=".5" stop-color="#173B66"/><stop offset="1" stop-color="#0D2443"/></linearGradient>
</defs>
<rect width="{W}" height="{H}" fill="url(#sky)"/>"""
    if glow:
        g += f'<rect width="{W}" height="{H}" fill="url(#sun)"/>'
    return g


def stars(rng, n=90, ymax=0.45):
    return "".join(f'<circle cx="{rng.uniform(0, W):.0f}" cy="{rng.uniform(0, H * ymax):.0f}" r="{rng.uniform(.6, 1.8):.1f}" fill="#fff" opacity="{rng.uniform(.25, .8):.2f}"/>' for _ in range(n))


def hills(rng, base, amp, color, freq=(0.0025, 0.006, 0.013), opacity=1):
    phases = [rng.uniform(0, 6.28) for _ in freq]
    pts = []
    for x in range(0, W + 20, 20):
        y = base - sum(amp / (i + 1) * math.sin(x * f + p) for i, (f, p) in enumerate(zip(freq, phases)))
        pts.append(f"{x},{y:.1f}")
    return f'<polygon points="0,{H} {" ".join(pts)} {W},{H}" fill="{color}" opacity="{opacity}"/>'


def pylon(x, base, h, color=SIL):
    top = base - h
    w = h * 0.28
    s = f'<g stroke="{color}" stroke-width="{max(2, h / 90):.1f}" fill="none" stroke-linejoin="round">'
    s += f'<path d="M{x - w / 2},{base} L{x - w * .12},{top + h * .18} L{x},{top} L{x + w * .12},{top + h * .18} L{x + w / 2},{base}"/>'
    for f in (0.35, 0.55, 0.72, 0.86):
        yy = top + h * f
        half = w * .12 + (w / 2 - w * .12) * (f - .18) / .82
        s += f'<path d="M{x - half:.1f},{yy:.1f} L{x + half:.1f},{yy:.1f}"/>'
    for f1, f2 in ((0.35, 0.55), (0.55, 0.72), (0.72, 0.86), (0.86, 1.0)):
        y1, y2 = top + h * f1, top + h * f2
        h1 = w * .12 + (w / 2 - w * .12) * (f1 - .18) / .82
        h2 = w * .12 + (w / 2 - w * .12) * (f2 - .18) / .82
        s += f'<path d="M{x - h1:.1f},{y1:.1f} L{x + h2:.1f},{y2:.1f} M{x + h1:.1f},{y1:.1f} L{x - h2:.1f},{y2:.1f}"/>'
    for arm_y, arm_w in ((top + h * .18, w * .9), (top + h * .3, w * .75)):
        s += f'<path d="M{x - arm_w:.1f},{arm_y:.1f} L{x + arm_w:.1f},{arm_y:.1f}"/>'
    s += "</g>"
    return s, [(x - w * .9, top + h * .18), (x + w * .9, top + h * .18), (x - w * .75, top + h * .3), (x + w * .75, top + h * .3)]


def wires(a_pts, b_pts, sag=40, color=SIL):
    s = ""
    for (x1, y1), (x2, y2) in zip(a_pts, b_pts):
        mx, my = (x1 + x2) / 2, max(y1, y2) + sag
        s += f'<path d="M{x1:.1f},{y1:.1f} Q{mx:.1f},{my:.1f} {x2:.1f},{y2:.1f}" stroke="{color}" stroke-width="1.6" fill="none" opacity=".85"/>'
    return s


def solar_row(x0, y0, n, pw=120, ph=70, tilt=26):
    s = ""
    for i in range(n):
        x = x0 + i * (pw + 14)
        s += f'<g transform="translate({x},{y0}) skewX(-{tilt})">'
        s += f'<rect width="{pw}" height="{ph}" fill="url(#panel)" stroke="#9FB6CF" stroke-width="2"/>'
        for c in range(1, 4):
            s += f'<line x1="{pw * c / 4}" y1="0" x2="{pw * c / 4}" y2="{ph}" stroke="#9FB6CF" stroke-opacity=".5" stroke-width="1.2"/>'
        for r in range(1, 3):
            s += f'<line x1="0" y1="{ph * r / 3}" x2="{pw}" y2="{ph * r / 3}" stroke="#9FB6CF" stroke-opacity=".5" stroke-width="1.2"/>'
        s += f'<polygon points="{pw * .55},0 {pw * .8},0 {pw * .35},{ph} {pw * .1},{ph}" fill="#fff" opacity=".08"/>'
        s += "</g>"
        s += f'<line x1="{x + 10}" y1="{y0 + ph}" x2="{x + 18}" y2="{y0 + ph + 34}" stroke="{SIL}" stroke-width="5"/>'
        s += f'<line x1="{x + pw - 50}" y1="{y0 + ph}" x2="{x + pw - 44}" y2="{y0 + ph + 34}" stroke="{SIL}" stroke-width="5"/>'
    return s


def acacia(x, base, s=1.0, color=SIL):
    trunk = f'<path d="M{x},{base} C{x + 4 * s},{base - 40 * s} {x - 6 * s},{base - 70 * s} {x + 2 * s},{base - 95 * s} M{x + 2 * s},{base - 80 * s} L{x + 30 * s},{base - 105 * s} M{x},{base - 60 * s} L{x - 26 * s},{base - 92 * s}" stroke="{color}" stroke-width="{6 * s:.1f}" fill="none" stroke-linecap="round"/>'
    canopy = f'<ellipse cx="{x + 2 * s}" cy="{base - 108 * s}" rx="{78 * s}" ry="{16 * s}" fill="{color}"/><ellipse cx="{x - 30 * s}" cy="{base - 100 * s}" rx="{38 * s}" ry="{10 * s}" fill="{color}"/><ellipse cx="{x + 40 * s}" cy="{base - 102 * s}" rx="{36 * s}" ry="{10 * s}" fill="{color}"/>'
    return trunk + canopy


def building(rng, x, base, w, h, color=SIL, lit=0.35):
    s = f'<rect x="{x}" y="{base - h}" width="{w}" height="{h}" fill="{color}"/>'
    cols, rows = max(1, int(w // 22)), max(1, int(h // 30))
    for c in range(cols):
        for r in range(rows):
            if rng.random() < lit:
                s += f'<rect x="{x + 8 + c * 22}" y="{base - h + 10 + r * 30}" width="10" height="14" fill="{AMBER}" opacity="{rng.uniform(.5, .95):.2f}"/>'
    return s


def crane(x, base, h, color=SIL):
    top = base - h
    s = f'<g stroke="{color}" stroke-width="3" fill="none">'
    s += f'<path d="M{x - 10},{base} L{x - 10},{top} M{x + 10},{base} L{x + 10},{top}"/>'
    for y in range(int(top), int(base), 26):
        s += f'<path d="M{x - 10},{y} L{x + 10},{y + 26} M{x + 10},{y} L{x - 10},{y + 26}"/>'
    s += f'<path d="M{x - 120},{top} L{x + 360},{top} M{x - 120},{top + 16} L{x + 360},{top + 16}"/>'
    for xx in range(int(x - 120), int(x + 360), 30):
        s += f'<path d="M{xx},{top} L{xx + 15},{top + 16} L{xx + 30},{top}"/>'
    s += f'<path d="M{x},{top} L{x},{top - 50} L{x + 360},{top} M{x},{top - 50} L{x - 120},{top}"/>'
    s += f'<path d="M{x + 250},{top + 16} L{x + 250},{top + 150}"/></g>'
    s += f'<rect x="{x - 110}" y="{top + 16}" width="50" height="34" fill="{color}"/><rect x="{x + 236}" y="{top + 150}" width="28" height="20" fill="{color}"/>'
    return s


def svg(body):
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">{body}</svg>'


# ---------------------------------------------------------------- scenes
def scene_home(rng):
    b = sky(.72) + stars(rng)
    b += hills(rng, 560, 60, "#132C4F", opacity=.9) + hills(rng, 630, 40, "#0C1D36")
    pts_prev = None
    for i, x in enumerate([180, 620, 1060, 1500, 1940]):
        p, pts = pylon(x, 640 - i * 4, 360 - i * 30)
        if pts_prev:
            b += wires(pts_prev, pts, sag=55)
        b += p
        pts_prev = pts
    b += hills(rng, 720, 18, SIL)
    b += solar_row(520, 640, 9)
    return b


def scene_about(rng):
    b = sky(.3) + stars(rng, 70)
    b += hills(rng, 470, 110, "#16345C", freq=(0.0018, 0.004, 0.009)) + hills(rng, 560, 70, "#0F2647")
    b += hills(rng, 650, 30, "#0A1A31")
    for x, s in ((260, 1.4), (520, .9), (1480, 1.2), (1760, .8)):
        b += acacia(x, 660, s)
    x = 820
    for w, h in ((90, 70), (130, 110), (70, 60), (160, 90), (100, 130), (80, 70)):
        b += building(rng, x, 680, w, h, lit=.4)
        x += w + 6
    b += f'<rect x="0" y="680" width="{W}" height="{H - 680}" fill="{SIL}"/>'
    return b


def scene_team(rng):
    b = sky(.8) + stars(rng, 60)
    b += hills(rng, 640, 25, "#0C1D36")
    b += building(rng, 300, 700, 380, 420, color="#0A182C", lit=.0)
    for y in range(300, 700, 56):  # scaffolding
        b += f'<line x1="280" y1="{y}" x2="700" y2="{y}" stroke="{COPPER}" stroke-opacity=".55" stroke-width="3"/>'
    for x in range(280, 720, 70):
        b += f'<line x1="{x}" y1="280" x2="{x}" y2="700" stroke="{COPPER}" stroke-opacity=".55" stroke-width="3"/>'
    b += crane(1000, 700, 520)
    b += building(rng, 1380, 700, 260, 300, lit=.45) + building(rng, 1660, 700, 200, 380, lit=.4)
    b += f'<rect x="0" y="700" width="{W}" height="{H - 700}" fill="{SIL}"/>'
    return b


def scene_services(rng):
    b = f'<defs><linearGradient id="wall" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#1A3558"/><stop offset="1" stop-color="{NAVY_DEEP}"/></linearGradient>' \
        f'<linearGradient id="copperV" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#5A3410"/><stop offset=".35" stop-color="{AMBER}"/><stop offset=".6" stop-color="{COPPER}"/><stop offset="1" stop-color="#4A2A0C"/></linearGradient>' \
        f'<linearGradient id="copperH" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5A3410"/><stop offset=".35" stop-color="{AMBER}"/><stop offset=".6" stop-color="{COPPER}"/><stop offset="1" stop-color="#4A2A0C"/></linearGradient>' \
        f'<linearGradient id="steel" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8FA3BA"/><stop offset=".4" stop-color="#E3E9F0"/><stop offset="1" stop-color="#55677D"/></linearGradient></defs>'
    b += f'<rect width="{W}" height="{H}" fill="url(#wall)"/>'
    for y in range(0, H, 60):  # tiled wall
        off = 0 if (y // 60) % 2 == 0 else 60
        for x in range(-off, W, 120):
            b += f'<rect x="{x + 2}" y="{y + 2}" width="116" height="56" fill="none" stroke="#fff" stroke-opacity=".035"/>'

    def hpipe(x1, x2, y, d=34):
        return f'<rect x="{x1}" y="{y - d / 2}" width="{x2 - x1}" height="{d}" fill="url(#copperH)"/>'

    def vpipe(x, y1, y2, d=34):
        return f'<rect x="{x - d / 2}" y="{y1}" width="{d}" height="{y2 - y1}" fill="url(#copperV)"/>'

    def joint(x, y, d=34):
        return f'<rect x="{x - d * .75}" y="{y - d * .75}" width="{d * 1.5}" height="{d * 1.5}" rx="6" fill="url(#copperH)" stroke="#4A2A0C" stroke-width="2"/>'

    def clamp(x, y, vertical=False):
        return (f'<rect x="{x - 26}" y="{y - 8}" width="52" height="16" rx="3" fill="url(#steel)"/>' if vertical
                else f'<rect x="{x - 8}" y="{y - 26}" width="16" height="52" rx="3" fill="url(#steel)"/>')

    b += hpipe(700, 1920, 220) + hpipe(860, 1920, 330, 26) + vpipe(860, 330, 800, 26) + vpipe(1180, 220, 800)
    b += hpipe(1180, 1920, 560) + vpipe(1560, 560, 800, 28) + vpipe(1720, 0, 220, 30)
    for x, y in ((1180, 220), (860, 330), (1180, 560), (1560, 560), (1720, 220)):
        b += joint(x, y)
    for x in (980, 1400, 1650, 1850):
        b += clamp(x, 220)
    for y in (420, 680):
        b += clamp(1180, y, True) + clamp(860, y + 30, True)
    # valve
    b += f'<rect x="1380" y="530" width="70" height="60" rx="8" fill="url(#copperH)" stroke="#4A2A0C" stroke-width="2"/><rect x="1408" y="480" width="14" height="50" fill="url(#steel)"/><rect x="1355" y="466" width="120" height="22" rx="11" fill="#C0392B"/>'
    # pressure gauge
    b += f'<circle cx="1560" cy="440" r="58" fill="#EEF2F6" stroke="url(#steel)" stroke-width="10"/><path d="M1560,440 L1590,405" stroke="#C0392B" stroke-width="5" stroke-linecap="round"/><rect x="1550" y="498" width="20" height="62" fill="url(#steel)"/>'
    for a in range(-130, 140, 26):
        r = math.radians(a - 90)
        b += f'<line x1="{1560 + 42 * math.cos(r):.1f}" y1="{440 + 42 * math.sin(r):.1f}" x2="{1560 + 50 * math.cos(r):.1f}" y2="{440 + 50 * math.sin(r):.1f}" stroke="#17263C" stroke-width="3"/>'
    # cables tray (electrical)
    b += f'<rect x="700" y="80" width="1220" height="18" fill="#2A3B50"/>'
    for i, c in enumerate(("#1F1F1F", "#C0392B", "#2E6FB0", "#C9A227", "#2E8B57")):
        b += f'<path d="M700,{110 + i * 9} L1920,{110 + i * 9}" stroke="{c}" stroke-width="7"/>'
    return b


def scene_projects(rng):
    b = sky(.6) + stars(rng, 80)
    b += hills(rng, 650, 20, "#0C1D36")
    x = 560
    for _ in range(12):
        w, h = rng.randint(90, 180), rng.randint(160, 460)
        b += building(rng, x, 720, w, h, lit=.5)
        x += w + rng.randint(4, 18)
    b += crane(820, 720, 600) + crane(1500, 720, 520)
    b += f'<rect x="0" y="720" width="{W}" height="{H - 720}" fill="{SIL}"/>'
    return b


def scene_industries(rng):
    b = sky(.5) + stars(rng, 70)
    b += hills(rng, 640, 25, "#0C1D36")
    # factory with chimneys
    b += f'<path d="M520,720 L520,520 L600,470 L600,520 L680,470 L680,520 L760,470 L760,720 Z" fill="{SIL}"/>'
    for cx in (560, 640):
        b += f'<rect x="{cx}" y="330" width="26" height="190" fill="{SIL}"/>'
        b += f'<circle cx="{cx + 13}" cy="310" r="26" fill="#9FB6CF" opacity=".18"/><circle cx="{cx + 40}" cy="280" r="36" fill="#9FB6CF" opacity=".12"/>'
    # hospital
    b += building(rng, 820, 720, 220, 260, lit=.55) + f'<rect x="910" y="420" width="40" height="40" fill="#fff" opacity=".85"/><rect x="922" y="408" width="16" height="64" fill="#C0392B"/><rect x="898" y="432" width="64" height="16" fill="#C0392B"/>'
    # school with flag
    b += f'<path d="M1100,720 L1100,560 L1220,500 L1340,560 L1340,720 Z" fill="{SIL}"/><line x1="1220" y1="500" x2="1220" y2="420" stroke="{SIL}" stroke-width="4"/><rect x="1222" y="420" width="44" height="26" fill="{COPPER}"/>'
    for i in range(4):
        b += f'<rect x="{1125 + i * 52}" y="600" width="30" height="40" fill="{AMBER}" opacity=".8"/>'
    # offices + homes
    b += building(rng, 1400, 720, 160, 400, lit=.5) + building(rng, 1580, 720, 120, 300, lit=.45)
    for x in (1730, 1830):
        b += f'<path d="M{x},720 L{x},640 L{x + 40},600 L{x + 80},640 L{x + 80},720 Z" fill="{SIL}"/><rect x="{x + 28}" y="660" width="22" height="28" fill="{AMBER}" opacity=".85"/>'
    b += solar_row(1400, 300, 0)
    b += f'<rect x="0" y="720" width="{W}" height="{H - 720}" fill="{SIL}"/>'
    return b


def scene_careers(rng):
    b = f'<rect width="{W}" height="{H}" fill="{NAVY_DEEP}"/>'
    b += f'<defs><linearGradient id="bench" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#2B2016"/><stop offset="1" stop-color="#120D08"/></linearGradient>' \
         f'<linearGradient id="steel" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8FA3BA"/><stop offset=".45" stop-color="#E3E9F0"/><stop offset="1" stop-color="#55677D"/></linearGradient></defs>'
    b += f'<rect width="{W}" height="{H}" fill="url(#bench)"/>'
    for y in range(0, H, 34):
        b += f'<line x1="0" y1="{y}" x2="{W}" y2="{y + rng.randint(-6, 6)}" stroke="#000" stroke-opacity=".25" stroke-width="2"/>'
    # wrench
    b += f'<g transform="translate(1180,250) rotate(-28)"><rect x="0" y="-18" width="420" height="36" rx="18" fill="url(#steel)"/><path d="M-60,-60 a70,70 0 1,0 0.1,0 Z M-60,-30 L-10,-30 L-10,30 L-60,30 Z" fill="url(#steel)" fill-rule="evenodd"/><circle cx="430" cy="0" r="44" fill="url(#steel)"/><circle cx="430" cy="0" r="22" fill="#1A120B"/></g>'
    # screwdriver
    b += f'<g transform="translate(980,560) rotate(12)"><rect x="0" y="-26" width="220" height="52" rx="22" fill="{COPPER}"/><rect x="40" y="-26" width="16" height="52" fill="#000" opacity=".25"/><rect x="220" y="-8" width="260" height="16" fill="url(#steel)"/><path d="M480,-8 L520,-3 L520,3 L480,8 Z" fill="url(#steel)"/></g>'
    # pliers
    b += f'<g transform="translate(1560,560) rotate(-60)"><path d="M0,0 L160,-30 L180,-10 L20,20 Z" fill="url(#steel)"/><path d="M0,0 L160,30 L180,10 L20,-20 Z" fill="url(#steel)" opacity=".9"/><path d="M-10,-10 L-220,-60 L-230,-30 L-10,10 Z" fill="#C0392B"/><path d="M-10,10 L-220,60 L-230,30 L-10,-10 Z" fill="#C0392B" opacity=".9"/><circle cx="5" cy="0" r="14" fill="#55677D"/></g>'
    # voltage tester / multimeter
    b += f'<g transform="translate(1500,90)"><rect width="200" height="300" rx="24" fill="#C9A227"/><rect x="24" y="24" width="152" height="90" rx="8" fill="#1B2A1E"/><text x="100" y="86" font-family="monospace" font-size="52" fill="#9BE09B" text-anchor="middle">230</text><circle cx="100" cy="190" r="52" fill="#222"/><circle cx="100" cy="190" r="16" fill="#555"/><circle cx="60" cy="270" r="12" fill="#C0392B"/><circle cx="140" cy="270" r="12" fill="#111"/></g>'
    # cable coil
    b += "".join(f'<circle cx="760" cy="260" r="{r}" fill="none" stroke="#C0392B" stroke-width="10" opacity=".9"/>' for r in range(40, 150, 12))
    return b


def scene_contact(rng):
    b = f'<rect width="{W}" height="{H}" fill="#0E2442"/>'
    for i in range(18):  # contour lines
        cx, cy = 1320 + rng.randint(-40, 40), 420 + rng.randint(-30, 30)
        b += f'<ellipse cx="{cx}" cy="{cy}" rx="{90 + i * 55}" ry="{50 + i * 34}" fill="none" stroke="#5F9AD0" stroke-opacity="{.28 - i * .012:.3f}" stroke-width="2" transform="rotate({rng.randint(-12, 12)} {cx} {cy})"/>'
    for (x1, y1, x2, y2, w) in ((600, 120, 1920, 520, 14), (900, 800, 1500, 0, 10), (1100, 420, 1920, 700, 8), (600, 600, 1920, 380, 6)):
        b += f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#E3E9F0" stroke-opacity=".22" stroke-width="{w}"/>'
    b += f'<g transform="translate(1310,400)"><circle r="120" fill="{COPPER}" opacity=".12"/><circle r="70" fill="{COPPER}" opacity=".18"/><path d="M0,0 C-40,-50 -50,-80 -50,-100 A50,50 0 1,1 50,-100 C50,-80 40,-50 0,0 Z" fill="{COPPER}"/><circle cx="0" cy="-100" r="20" fill="{NAVY}"/></g>'
    return b


def scene_faq(rng):
    b = f'<rect width="{W}" height="{H}" fill="#1B2B40"/>'
    b += f'<rect x="760" y="60" width="1000" height="700" rx="14" fill="#C9D3DF"/><rect x="790" y="90" width="940" height="640" rx="8" fill="#2A3B50"/>'
    for row in range(3):
        y = 140 + row * 200
        b += f'<rect x="820" y="{y - 20}" width="880" height="12" fill="#8FA3BA"/>'
        for i in range(12):
            x = 840 + i * 72
            on = rng.random() > .2
            b += f'<rect x="{x}" y="{y}" width="52" height="130" rx="6" fill="#E9EEF4"/>'
            b += f'<rect x="{x + 14}" y="{y + (24 if on else 66)}" width="24" height="40" rx="4" fill="{COPPER if on else "#55677D"}"/>'
            b += f'<rect x="{x + 6}" y="{y + 108}" width="40" height="12" rx="2" fill="#fff" stroke="#8FA3BA"/>'
    for i, c in enumerate(("#C0392B", "#1F1F1F", "#2E6FB0", "#C9A227")):
        b += f'<path d="M{900 + i * 200},760 C{900 + i * 200},800 {860 + i * 200},800 {860 + i * 200},800" stroke="{c}" stroke-width="12" fill="none"/>'
    return b


def scene_blueprint(rng, label=""):
    b = f'<rect width="{W}" height="{H}" fill="#12345E"/>'
    for x in range(0, W, 40):
        b += f'<line x1="{x}" y1="0" x2="{x}" y2="{H}" stroke="#fff" stroke-opacity="{.12 if x % 200 == 0 else .05}"/>'
    for y in range(0, H, 40):
        b += f'<line x1="0" y1="{y}" x2="{W}" y2="{y}" stroke="#fff" stroke-opacity="{.12 if y % 200 == 0 else .05}"/>'
    st = 'stroke="#E3EEF9" stroke-width="5" fill="none"'
    b += f'<rect x="800" y="120" width="960" height="560" {st}/><line x1="1200" y1="120" x2="1200" y2="440" {st}/><line x1="800" y1="440" x2="1460" y2="440" {st}/><line x1="1460" y1="440" x2="1460" y2="680" {st}/>'
    b += f'<path d="M1200,300 A80,80 0 0,1 1280,380" stroke="#E3EEF9" stroke-width="2" fill="none"/><path d="M1000,440 A70,70 0 0,0 1070,510" stroke="#E3EEF9" stroke-width="2" fill="none"/>'
    for (x, y) in ((900, 220), (1100, 220), (1350, 250), (1600, 300), (950, 560), (1300, 560), (1600, 560)):  # sockets & lights
        b += f'<circle cx="{x}" cy="{y}" r="14" stroke="{AMBER}" stroke-width="3" fill="none"/><line x1="{x - 10}" y1="{y - 10}" x2="{x + 10}" y2="{y + 10}" stroke="{AMBER}" stroke-width="2"/><line x1="{x + 10}" y1="{y - 10}" x2="{x - 10}" y2="{y + 10}" stroke="{AMBER}" stroke-width="2"/>'
    b += f'<path d="M900,220 Q1000,180 1100,220 Q1220,260 1350,250 Q1480,250 1600,300" stroke="{AMBER}" stroke-width="2" stroke-dasharray="10 8" fill="none"/>'
    b += f'<path d="M820,660 L1180,660 L1180,600 L1440,600" stroke="{SKYBLUE}" stroke-width="6" fill="none"/>'  # water line
    b += f'<line x1="800" y1="90" x2="1760" y2="90" stroke="#E3EEF9" stroke-width="2"/><line x1="800" y1="80" x2="800" y2="100" stroke="#E3EEF9" stroke-width="2"/><line x1="1760" y1="80" x2="1760" y2="100" stroke="#E3EEF9" stroke-width="2"/>'
    b += f'<text x="1280" y="78" font-family="Arial, sans-serif" font-size="24" fill="#E3EEF9" text-anchor="middle">12 400</text>'
    return b


def scene_pay(rng):
    b = sky(.65, glow=True)
    b += hills(rng, 600, 30, "#0C1D36")
    for r in range(4):
        b += solar_row(380 + r * 60, 300 + r * 110, 11 - r, pw=150 + r * 10, ph=82 + r * 6)
    b += f'<rect x="0" y="760" width="{W}" height="40" fill="{SIL}"/>'
    return b


def scene_tips(rng):
    b = scene_blueprint(rng)
    cx, cy = 1520, 360  # lightbulb
    b += f'<circle cx="{cx}" cy="{cy}" r="190" fill="{COPPER}" opacity=".16"/><circle cx="{cx}" cy="{cy}" r="120" fill="{AMBER}" opacity=".9"/>'
    b += f'<path d="M{cx-60},{cy+95} L{cx+60},{cy+95} L{cx+50},{cy+150} L{cx-50},{cy+150} Z" fill="#E3E9F0"/>'
    for i in range(3):
        b += f'<rect x="{cx-52}" y="{cy+158+i*22}" width="104" height="14" rx="6" fill="#8FA3BA"/>'
    b += f'<path d="M{cx-35},{cy+90} L{cx-15},{cy-10} L{cx},{cy+30} L{cx+15},{cy-10} L{cx+35},{cy+90}" stroke="#7A4A16" stroke-width="6" fill="none"/>'
    for a in range(0, 360, 30):
        r = math.radians(a)
        b += f'<line x1="{cx+215*math.cos(r):.0f}" y1="{cy+215*math.sin(r):.0f}" x2="{cx+260*math.cos(r):.0f}" y2="{cy+260*math.sin(r):.0f}" stroke="{AMBER}" stroke-width="8" stroke-linecap="round"/>'
    return b


SCENES = {
    "home": scene_home, "about": scene_about, "team": scene_team, "services": scene_services,
    "projects": scene_projects, "industries": scene_industries, "careers": scene_careers,
    "contact": scene_contact, "faq": scene_faq, "quote": scene_blueprint, "pay": scene_pay,
    "legal": lambda rng: scene_blueprint(rng), "tips": scene_tips,
}


if __name__ == "__main__":
    out = Path(sys.argv[1]) / "static/images/hero"
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path("/tmp/heroes")
    tmp.mkdir(exist_ok=True)
    for i, (key, fn) in enumerate(SCENES.items()):
        rng = random.Random(1000 + i)
        svg_path = tmp / f"{key}.svg"
        svg_path.write_text(svg(fn(rng)))
        png = tmp / f"{key}.png"
        subprocess.run(["rsvg-convert", "-w", str(W), str(svg_path), "-o", str(png)], check=True)
        # film grain + slight softness so it reads as a picture under the overlay
        subprocess.run(["convert", str(png), "-attenuate", "0.35", "+noise", "Gaussian", "-blur", "0x0.6",
                        "-quality", "78", "-sampling-factor", "4:2:0", "-strip", str(out / f"{key}.jpg")], check=True)
        print(key, (out / f"{key}.jpg").stat().st_size // 1024, "KB")
