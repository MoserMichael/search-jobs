"""A thin layer over Playwright: open a page and describe what is on it."""

import os
import re
import sys
from dataclasses import dataclass, field

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

NAVIGATION_TIMEOUT = 25_000
SETTLE_TIMEOUT = 5_000  # sites with constant background traffic never become idle

SNAPSHOT_JS = r"""
() => {
  const text = e => ((e && (e.innerText || e.textContent)) || '').trim();
  const H = 'h1,h2,h3,h4,h5,h6';
  const BOX = 'li,article,tr,[class*=job i],[class*=position i],[class*=career i],[class*=opening i]';
  // Many cards hold an empty or "Apply" link next to the heading that names the job.
  const headingNear = a => {
    if (a.querySelector(H)) return text(a.querySelector(H));
    const label = document.getElementById((a.getAttribute('aria-labelledby') || '').split(' ')[0]);
    if (label) return text(label).split('\n')[0].trim();  // may label the whole card
    for (let e = a.parentElement, i = 0; e && e !== document.body && i < 8; e = e.parentElement, i++) {
      const found = e.querySelectorAll(H);
      if (found.length) return found.length === 1 || e.matches(BOX) ? text(found[0]) : '';
    }
    return '';
  };
  // The text of the largest box around a link that holds no link to anywhere else.
  const card = a => {
    let e = a;
    while (e.parentElement && e.parentElement !== document.body
           && [...e.parentElement.querySelectorAll('a[href]')].every(x => x.href === a.href))
      e = e.parentElement;
    return text(e).slice(0, 1000);
  };
  // The text that belongs to a heading: the largest box with no other heading of its level.
  const section = h => {
    let e = h;
    while (e.parentElement && e.parentElement !== document.body
           && e.parentElement.querySelectorAll(h.tagName).length === 1) e = e.parentElement;
    if (e !== h) return text(e);
    const parts = [];  // flat layout: collect siblings up to the next heading
    for (let n = h.nextElementSibling; n && !n.matches(H) && !n.querySelector(H);
         n = n.nextElementSibling) parts.push(text(n));
    return parts.join('\n');
  };
  const links = [...document.querySelectorAll('a[href]')].slice(0, 4000)
    .filter(a => typeof a.href === 'string' && /^https?:/.test(a.href))
    .map(a => ({
      href: a.href,
      text: text(a) || a.getAttribute('aria-label') || a.title || '',
      heading: headingNear(a),
      card: card(a),
      nav: !!a.closest('nav,header,footer'),
    }));
  const page = {
    title: document.title || '',
    lang: document.documentElement.lang || '',
    text: text(document.body),
    links,
    headings: [...document.querySelectorAll(H)].map(text).filter(Boolean),
    sections: [...document.querySelectorAll(H)].slice(0, 300)
      .map(h => ({heading: text(h), text: section(h)})),
    embeds: [...document.querySelectorAll('iframe[src],script[src]')].map(e => e.src),
    jsonld: [...document.querySelectorAll('script[type="application/ld+json"]')]
      .map(e => e.textContent),
    alternates: [...document.querySelectorAll('link[rel=alternate][hreflang]')]
      .map(e => ({lang: e.hreflang, href: e.href})),
  };
  // Last, because it changes the page for a moment: the text without menus, banners and forms.
  const hidden = [...document.querySelectorAll('body nav, body header, body footer, body form, '
    + 'body [role=navigation], body [role=dialog], body [class*=cookie i], body [id*=cookie i], '
    + 'body [class*=navbar i]')].map(e => [e, e.getAttribute('style')]);
  hidden.forEach(([e]) => e.style.setProperty('display', 'none', 'important'));
  page.main = text(document.querySelector('main,[role=main]') || document.body);
  hidden.forEach(([e, style]) =>
    style === null ? e.removeAttribute('style') : e.setAttribute('style', style));
  return page;
}
"""


@dataclass
class Snapshot:
    url: str
    status: int = 200
    title: str = ""
    lang: str = ""
    text: str = ""
    main: str = ""
    links: list = field(default_factory=list)
    headings: list = field(default_factory=list)
    sections: list = field(default_factory=list)
    embeds: list = field(default_factory=list)
    jsonld: list = field(default_factory=list)
    alternates: list = field(default_factory=list)


class Browser:
    def __init__(self, headless=False, log=print):
        self.log = log
        self._playwright = sync_playwright().start()
        try:
            self._browser = self._launch(headless)
        except BaseException:
            self._playwright.stop()
            raise
        self.headless = self._headless
        # Company sites get a context without images, to load faster.
        self._context = self._browser.new_context()
        self._context.set_default_timeout(NAVIGATION_TIMEOUT)
        self._context.route(
            "**/*", lambda route: route.abort()
            if route.request.resource_type in ("image", "media", "font") else route.fallback())
        self._page = None

    def _launch(self, headless):
        chromium = self._playwright.chromium
        if not headless:
            attempts = [[]]
            if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
                attempts.append(["--ozone-platform=wayland"])  # needed on some WSL setups
            for args in attempts:
                try:
                    browser = chromium.launch(headless=False, args=args)
                    self._headless = False
                    return browser
                except PlaywrightError as err:
                    if "Executable doesn't exist" in str(err):
                        raise
            self.log("Cannot show a browser window here; continuing headless.")
        self._headless = True
        return chromium.launch(headless=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self._browser.close()
        except PlaywrightError:
            pass
        self._playwright.stop()

    def new_page(self, **options):
        """A page in its own context, with images; used for Google Maps."""
        return self._browser.new_context(**options).new_page()

    def open(self, url, expand=()):
        """Load a page and return a Snapshot, or None if it cannot be loaded.

        expand: texts of buttons to click ("load more") before looking at the page.
        """
        if self._page is None or self._page.is_closed():
            self._page = self._context.new_page()
        page = self._page
        try:
            response = page.goto(url, wait_until="domcontentloaded")
            self._settle(page)
            if expand:
                self._expand(page, expand)
            data = page.evaluate(SNAPSHOT_JS)
        except PlaywrightError as err:
            self.log(f"    cannot open {url}: {str(err).splitlines()[0]}")
            # A page stuck in a failed navigation can spoil the next one.
            try:
                page.close()
            except PlaywrightError:
                pass
            self._page = None
            return None
        return Snapshot(url=page.url, status=response.status if response else 200, **data)

    @staticmethod
    def _settle(page):
        try:
            page.wait_for_load_state("networkidle", timeout=SETTLE_TIMEOUT)
        except PlaywrightError:
            pass

    def _expand(self, page, texts, clicks=10):
        name = re.compile(r"^\W*(" + "|".join(re.escape(t) for t in texts) + r")\W*$", re.I)
        for _ in range(clicks):
            button = page.get_by_role("button", name=name).first
            try:
                if not button.is_visible():
                    return
                before = page.evaluate("document.body.innerText.length")
                button.click(timeout=3_000)
                self._settle(page)
                if page.evaluate("document.body.innerText.length") <= before:
                    return
            except PlaywrightError:
                return

    def following_links(self, texts, clicks=30):
        """Links that appear when paging through the open page with its "next" buttons."""
        page = self._page
        name = re.compile(
            r"^\W*(" + "|".join(re.escape(t) for t in texts) + r")\W*$|^\s*[›»>→]\s*$", re.I)
        links = {}
        try:
            seen = {link["href"] for link in page.evaluate(SNAPSHOT_JS)["links"]}
            # Sliders have such buttons too, so drop a button that brings nothing new.
            # The list of jobs is usually below them: start from the last button.
            for index in range(min(self._pagers(page, name).count(), 8)):
                for _ in range(clicks):
                    pagers = self._pagers(page, name)
                    if index >= pagers.count():
                        break
                    button = pagers.nth(pagers.count() - 1 - index)
                    if not button.is_visible() or not button.is_enabled():
                        break
                    button.click(timeout=3_000)
                    page.wait_for_timeout(500)
                    self._settle(page)
                    new = [link for link in page.evaluate(SNAPSHOT_JS)["links"]
                           if link["href"] not in seen]
                    if not new:
                        break
                    seen.update(link["href"] for link in new)
                    links.update((link["href"], link) for link in new)
                if links:
                    break
        except PlaywrightError:
            pass  # keep what was collected
        return list(links.values())

    @staticmethod
    def _pagers(page, name):
        return page.get_by_role("button", name=name).or_(page.get_by_role("link", name=name))

    def status(self, url):
        """HTTP status and final URL of a plain request, or (None, None)."""
        try:
            response = self._context.request.get(url, timeout=NAVIGATION_TIMEOUT)
            result = response.status, response.url
            response.dispose()
            return result
        except PlaywrightError:
            return None, None

    def fetch_text(self, url):
        try:
            response = self._context.request.get(url, timeout=NAVIGATION_TIMEOUT)
            return response.text() if response.ok else None
        except (PlaywrightError, UnicodeDecodeError):
            return None

    def fetch_json(self, url, post=None):
        """Parsed JSON from a job feed, or None."""
        request = self._context.request
        headers = {"Accept": "application/json"}  # Workday refuses requests without it
        try:
            if post is None:
                response = request.get(url, headers=headers, timeout=NAVIGATION_TIMEOUT)
            else:
                response = request.post(url, data=post, headers=headers, timeout=NAVIGATION_TIMEOUT)
            return response.json() if response.ok else None
        except (PlaywrightError, ValueError):
            return None
