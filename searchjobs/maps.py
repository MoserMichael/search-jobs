"""Find companies on Google Maps."""

from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlsplit

from playwright.sync_api import Error as PlaywrightError

from .careers import is_foreign
from .store import site_key

TERMS = ("software company", "software development company", "technology company",
         "cybersecurity company", "cloud computing company", "software")
SEARCH_URL = "https://www.google.com/maps/search/{}?hl=en"
FEW_RESULTS = 20  # below this, search for every term separately
SCROLL_PAUSE = 1_500
USER_WAIT = 180  # seconds to clear a consent page or CAPTCHA

CARDS_JS = r"""
() => [...document.querySelectorAll('div[role=feed] div[role=article]')].map(card => {
  const place = card.querySelector('a[href*="/maps/place/"]');
  const site = card.querySelector('a[data-value="Website"]');
  // The line "Software company · Yigal Alon St 114"
  const line = [...card.querySelectorAll('.W4Efsd .W4Efsd')].map(e => e.innerText)[0] || '';
  return {
    name: (place && place.getAttribute('aria-label')) || '',
    website: site ? site.href : '',
    line,
  };
})
"""
PLACE_JS = r"""
() => {
  const site = document.querySelector('a[data-item-id="authority"]');
  const address = document.querySelector('[data-item-id="address"]');
  return {
    name: ((document.querySelector('h1') || {}).innerText || '').trim(),
    website: site ? site.href : '',
    address: address ? (address.getAttribute('aria-label') || '').replace(/^Address:\s*/, '') : '',
  };
}
"""


class MapsError(Exception):
    pass


@dataclass
class Company:
    name: str
    address: str
    homepage: str


def full_query(location):
    return f"{' OR '.join(TERMS)} IN {location} area strict"


def parse_address(line):
    """The street part of "Category · (icon) · Street 1"; icons are private-use characters."""
    clean = "".join(c for c in line if not 0xE000 <= ord(c) <= 0xF8FF)
    parts = [p.strip() for p in clean.replace("\n", " ").split("·")]
    parts = [p for p in parts if p]
    return parts[-1] if len(parts) > 1 else ""


def real_website(url):
    """Undo Google's redirect links; empty if this is not a company's own site."""
    parts = urlsplit(url)
    if parts.path == "/url" and "google." in parts.netloc:
        query = parse_qs(parts.query)
        url = (query.get("q") or query.get("url") or [""])[0]
    if not url.startswith(("http://", "https://")) or is_foreign(url):
        return ""
    return url


class MapsSearch:
    def __init__(self, browser, log=print, search_url=SEARCH_URL):
        self.log = log
        self.search_url = search_url
        self.headless = browser.headless
        self.page = browser.new_page(locale="en-US", viewport={"width": 1280, "height": 900})

    def close(self):
        self.page.context.close()

    def find(self, location, limit=None):
        """Companies with a website of their own, one per website."""
        found = {}
        self._search(full_query(location), found, limit)
        if len(found) < FEW_RESULTS and not (limit and len(found) >= limit):
            self.log(f"  {len(found)} companies so far; searching term by term")
            for term in TERMS:
                try:
                    self._search(f"{term} in {location}", found, limit)
                except MapsError as err:
                    if not found:
                        raise
                    self.log(f"  stopping the Maps search early: {err}")
                    break
                if limit and len(found) >= limit:
                    break
        return list(found.values())[:limit]

    def _search(self, query, found, limit):
        try:
            self.page.goto(self.search_url.format(quote(query, safe="")),
                           wait_until="domcontentloaded")
            self._wait_for_results()
            if "/maps/place/" in self.page.url:  # a single hit opens directly
                place = self.page.evaluate(PLACE_JS)
                self._add(found, place["name"], place["address"], place["website"])
                return
            self._scroll(found, limit)
        except PlaywrightError as err:
            raise MapsError(f"Google Maps did not load: {str(err).splitlines()[0]}") from err

    def _blocked(self):
        parts = urlsplit(self.page.url)
        return (parts.hostname or "").startswith("consent.") or parts.path.startswith("/sorry")

    def _wait_for_results(self):
        if self._blocked():
            if self.headless:
                raise MapsError("Google asks for consent or a CAPTCHA; run without "
                                "--headless and answer it in the browser window")
            self.log("  Google asks for consent or a CAPTCHA: please answer it in the "
                     "browser window")
            if not self._wait_until(lambda: not self._blocked(), USER_WAIT):
                raise MapsError("the consent page or CAPTCHA was not answered")
        if not self._wait_until(self._has_results, 20):
            raise MapsError("no results appeared")

    def _wait_until(self, condition, seconds):
        for _ in range(seconds):
            if condition():
                return True
            self.page.wait_for_timeout(1_000)
        return condition()

    def _has_results(self):
        return bool(
            self.page.locator("div[role=feed]").count()
            or ("/maps/place/" in self.page.url and self.page.locator("h1").count())
            or "Google Maps can't find" in self.page.inner_text("body"))

    def _scroll(self, found, limit):
        """Scroll the result list until it stops growing."""
        size, idle = 0, 0
        while idle < 4:
            cards = self.page.evaluate(CARDS_JS)
            for card in cards:
                self._add(found, card["name"], parse_address(card["line"]), card["website"])
            if limit and len(found) >= limit:
                return
            idle = idle + 1 if len(cards) == size else 0
            size = len(cards)
            feed = self.page.locator("div[role=feed]")
            if not feed.count() or "reached the end of the list" in feed.first.inner_text():
                return
            feed.first.evaluate("e => e.scrollTo(0, e.scrollHeight)")
            self.page.wait_for_timeout(SCROLL_PAUSE)

    def _add(self, found, name, address, website):
        website = real_website(website)
        if name and website:
            found.setdefault(site_key(website), Company(name, address, website))
