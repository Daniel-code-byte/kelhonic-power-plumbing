"""
Browser checks the server-side `site_audit` can't do: they need a real browser.

  * Colour contrast, missing labels, ARIA and other WCAG 2.1 A/AA rules (axe-core).
  * Horizontal scrolling at phone width (375 px) and desktop width (1280 px).
  * Keyboard use: Tab through the page and check every stop shows a visible focus ring,
    and that the mobile menu opens with the keyboard.

Usage (with the site running, e.g. `python manage.py runserver`):

    pip install playwright && python -m playwright install chromium
    python tools/browser_audit.py http://127.0.0.1:8000
    python tools/browser_audit.py http://127.0.0.1:8000 --dark

Pages come from /sitemap.xml plus the portal sign-in pages. Exit code 1 if anything fails.
Never point this at production while logged in: it only reads pages, but keep it to a test copy.
"""
import argparse
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

AXE = (Path(__file__).parent / "vendor" / "axe.min.js").read_text(encoding="utf-8")
EXTRA = ["/portal/login/", "/portal/register/", "/sw/portal/login/", "/privacy/request/", "/this-page-does-not-exist/"]

FOCUS_JS = """
() => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  const s = getComputedStyle(el);
  const ring = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) ||
               (s.boxShadow && s.boxShadow !== 'none') ||
               el.matches(':focus-visible') && (s.textDecorationLine.includes('underline'));
  const r = el.getBoundingClientRect();
  return {tag: el.tagName.toLowerCase(), text: (el.innerText || el.getAttribute('aria-label') || el.value || '').trim().slice(0, 40),
          ring: !!ring, visible: r.width > 0 && r.height > 0};
}
"""


def pages(base):
    xml = urllib.request.urlopen(base.rstrip("/") + "/sitemap.xml", timeout=30).read().decode()
    paths = {urlparse(u).path for u in re.findall(r"<loc>([^<]+)</loc>", xml)}
    return sorted(paths | set(EXTRA))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("base", help="Base URL of a running test copy, e.g. http://127.0.0.1:8000")
    ap.add_argument("--limit", type=int, default=0, help="Check only the first N pages")
    ap.add_argument("--tabs", type=int, default=25, help="Tab stops to check per page")
    ap.add_argument("--dark", action="store_true", help="Check the dark theme (as if the phone is set to dark mode)")
    a = ap.parse_args()
    base = a.base.rstrip("/")
    paths = pages(base)
    if a.limit:
        paths = paths[:a.limit]

    problems = {"contrast": [], "axe": [], "overflow": [], "focus": [], "menu": []}
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception:  # no bundled Chromium: use an installed Chrome
            browser = pw.chromium.launch(channel="chrome")
        for width, mobile in ((375, True), (1280, False)):
            ctx = browser.new_context(viewport={"width": width, "height": 800}, is_mobile=mobile, has_touch=mobile, bypass_csp=True, reduced_motion="reduce", color_scheme="dark" if a.dark else "light",
                                      extra_http_headers={"DNT": "1"})
            page = ctx.new_page()
            for path in paths:
                page.goto(base + path, wait_until="networkidle")
                over = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                if over > 1:
                    wide = page.evaluate(f"""() => [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > {width} + 1
                        && getComputedStyle(e).position !== 'fixed').slice(0, 3).map(e => e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.split(' ')[0] : ''))""")
                    problems["overflow"].append(f"{path} @{width}px: {over}px too wide ({', '.join(wide)})")
                if mobile:
                    continue
                page.add_script_tag(content=AXE)
                res = page.evaluate("""async () => (await axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']}})).violations
                    .map(v => ({id: v.id, impact: v.impact, help: v.help, n: v.nodes.length, target: v.nodes[0].target.join(' '),
                                detail: (v.nodes[0].any[0] || {}).message || ''}))""")
                for v in res:
                    key = "contrast" if v["id"] == "color-contrast" else "axe"
                    problems[key].append(f"{path}: {v['id']} ({v['impact']}) x{v['n']} — {v['target']} — {v['detail'][:140]}")
                page.mouse.click(1, 1)
                seen = set()
                for _ in range(a.tabs):
                    page.keyboard.press("Tab")
                    f = page.evaluate(FOCUS_JS)
                    if not f:
                        break
                    sig = (f["tag"], f["text"])
                    if f["visible"] and not f["ring"] and sig not in seen:
                        problems["focus"].append(f"{path}: <{f['tag']}> '{f['text']}' has no visible focus ring")
                    seen.add(sig)
            ctx.close()

        # Mobile menu opens with the keyboard
        ctx = browser.new_context(viewport={"width": 375, "height": 800})
        page = ctx.new_page()
        page.goto(base + "/", wait_until="networkidle")
        toggler = page.locator(".navbar-toggler").first
        if toggler.count():
            toggler.focus()
            page.keyboard.press("Enter")
            page.wait_for_timeout(500)
            if toggler.get_attribute("aria-expanded") != "true":
                problems["menu"].append("The mobile menu button does not open with Enter")
        else:
            problems["menu"].append("No mobile menu button found at 375px")
        ctx.close()
        browser.close()

    labels = {"contrast": "Colour contrast", "axe": "Other accessibility rules", "overflow": "Horizontal scrolling",
              "focus": "Keyboard focus", "menu": "Mobile menu"}
    print(f"Browser audit ({'dark' if a.dark else 'light'} theme) — {len(paths)} pages at 375px and 1280px")
    failed = 0
    for k, label in labels.items():
        items = sorted(set(problems[k]))
        if items:
            failed += 1
            print(f"  FAIL  {label}: {len(items)}")
            for i in items[:40]:
                print(f"        {i}")
            if len(items) > 40:
                print(f"        … and {len(items) - 40} more")
        else:
            print(f"  PASS  {label}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
