"""Find the open positions of one company, starting from its homepage."""

from dataclasses import dataclass, field
from urllib.parse import unquote, urljoin, urlsplit

from . import providers
from .jobs import Listing, after_title, extract_jobs
from .languages import contains, equals, normalize, words

CONVENTIONAL_PATHS = ("/careers", "/jobs", "/company/careers", "/about/careers", "/join-us",
                      "/en/careers")

# Job boards and social networks: never a company's own site.
FOREIGN_SITES = (
    "linkedin.com", "indeed.com", "glassdoor.com", "facebook.com", "instagram.com", "x.com",
    "twitter.com", "youtube.com", "tiktok.com", "t.me", "wa.me", "whatsapp.com", "pinterest.com",
    "medium.com", "github.com", "monster.com", "ziprecruiter.com", "stepstone.de", "xing.com",
    "alljobs.co.il", "drushim.co.il", "jobmaster.co.il", "gotfriends.co.il", "wellfound.com",
    "google.com", "goo.gl", "linktr.ee", "crunchbase.com", "apple.com", "welcometothejungle.com",
    "infojobs.net", "jobs.ch",
)
# Companies on the list above that are employers too; only these hosts are theirs.
EMPLOYER_HOSTS = ("sites.google.com", "about.google", "careers.google.com")

MAX_LINKS = 4  # careers links to try per page


def is_foreign(url):
    host = (urlsplit(url).hostname or "").lower()
    if host in EMPLOYER_HOSTS:
        return False
    return any(host == site or host.endswith("." + site) for site in FOREIGN_SITES)


@dataclass
class ScanResult:
    board_url: str = ""
    listing: Listing = field(default_factory=lambda: Listing([], ok=False))
    board: providers.Board = None


class CompanyScanner:
    def __init__(self, browser, languages, job_types=("",), log=print):
        self.browser = browser
        self.languages = languages
        self.job_types = job_types
        self.log = log
        self.load_more = words(languages, "load_more")

    def scan(self, homepage, known_board=""):
        """Read a company's openings. A board found by an earlier run is tried first."""
        if known_board:
            result = self._read(known_board)
            if result and result.listing.jobs:
                return result
        home = self._open_homepage(homepage)
        if home is None:
            return ScanResult(known_board)
        if home.status in (401, 403, 429):
            self.log(f"    the site refuses automated visits (HTTP {home.status})")
            return ScanResult(known_board)
        best = None
        for url in self._candidates(home):
            result = self._read(url, home)
            if result and result.listing.ok:
                return result
            best = best or result
        return best or ScanResult(known_board)

    def _open_homepage(self, url):
        home = self.browser.open(url)
        if home is None or home.status >= 400:
            return home  # a broken homepage can still have a working /careers
        have = home.lang.lower()[:2]
        for language in self.languages:
            if have == language.code:
                break
            other = next((a["href"] for a in home.alternates
                          if a["lang"].lower()[:2] == language.code), None)
            if other and other.startswith("http"):
                return self.browser.open(other) or home
        return home

    def _candidates(self, home):
        """Pages to try: the best careers links, then the conventional addresses."""
        seen = set()
        for url in self._careers_links(home):
            seen.add(url.rstrip("/"))
            yield url
        for path in CONVENTIONAL_PATHS:
            url = urljoin(home.url, path)
            if url not in seen:
                yield url

    def _careers_links(self, page, fields=("careers", "openings")):
        here = page.url.split("#")[0].rstrip("/")
        scores = {}
        for link in page.links:
            url = link["href"].split("#")[0]
            if url.rstrip("/") == here or is_foreign(url):
                continue
            score = self._score(link["text"], url, fields)
            if score:
                scores[url] = max(score, scores.get(url, 0))
        return sorted(scores, key=lambda u: -scores[u])[:MAX_LINKS]

    def _score(self, text, url, fields):
        if providers.board_of(url):
            return 12
        score = 0
        phrases = sum((words(self.languages, f) for f in fields), ())
        if equals(text, phrases):
            score += 10
        elif len(text) <= 40 and contains(text, phrases):
            score += 6
        slugs = {normalize(s) for s in words(self.languages, "slugs")}
        parts = urlsplit(url)
        segments = [normalize(s) for s in unquote(parts.path).strip("/").split("/")]
        if segments[-1].rsplit(".", 1)[0] in slugs:
            score += 5
        elif (parts.hostname or "").split(".")[0] in slugs:
            score += 5
        if {"blog", "news", "press", "article", "articles"} & set(segments):
            score -= 6
        return max(score, 0)

    def _read(self, url, home=None, depth=1):
        """Read openings from a careers page, following one more link if needed."""
        board = providers.board_of(url)
        if board:
            listing = board.read(self.browser, self.job_types)
            if listing is not None:
                return ScanResult(board.url, listing, board)
        page = self.browser.open(url, expand=self.load_more)
        if page is None or is_foreign(page.url) or not self._is_careers_page(page, home):
            return None
        board = providers.board_on(page)
        if board:
            listing = board.read(self.browser, self.job_types)
            if listing is not None:
                return ScanResult(page.url, listing, board)
        listing = extract_jobs(page, self.languages)
        if any(job.url for job in listing.jobs):
            page.links += self.browser.following_links(words(self.languages, "next_page"))
            listing = extract_jobs(page, self.languages)
        result = ScanResult(page.url, listing)
        if not result.listing.jobs and depth:
            for link in self._careers_links(page, fields=("openings",)):
                if home and link.rstrip("/") == home.url.rstrip("/"):
                    continue
                deeper = self._read(link, home, depth - 1)
                if deeper and deeper.listing.jobs:
                    return deeper
        return result

    def _is_careers_page(self, page, home):
        """Reject errors, pages missing with status 200, and bounces to the homepage."""
        if page.status >= 400:
            return False
        top = [page.title, *page.headings[:2]]
        if any(contains(t, words(self.languages, "not_found")) for t in top):
            return False
        if home and (page.url.split("#")[0].rstrip("/") == home.url.split("#")[0].rstrip("/")
                     or (page.title == home.title and page.headings == home.headings
                         and page.text == home.text)):
            return False
        if providers.board_on(page) or extract_jobs(page, self.languages).jobs:
            return True
        phrases = words(self.languages, "careers") + words(self.languages, "openings")
        return any(contains(t, phrases) for t in [page.title, *page.headings]) or contains(
            page.text, words(self.languages, "no_openings"))

    def describe(self, result, job):
        """Add the description of a job, from its own page if necessary."""
        if job.description:
            return
        if result.board:
            result.board.describe(self.browser, job)
        if job.description or not job.url:
            return
        page = self.browser.open(job.url)
        if page is None or page.status >= 400:
            return
        own = [j for j in extract_jobs(page, self.languages).jobs
               if j.description and normalize(j.title) == normalize(job.title)]
        if own:
            job.description = own[0].description
            job.location = job.location or own[0].location
        else:
            job.description = after_title(page.main or page.text, job.title)

    def is_closed(self, result, posting):
        """Whether a stored posting that was not seen in this scan is really gone."""
        url = posting.get("url")
        if result.listing.complete or not url:
            return True
        # The list may be incomplete (paging, filters): ask for the job itself.
        target = result.board.check_url(url) if result.board else url
        status, final = self.browser.status(target)
        if status in (404, 410):
            return True
        if status != 200:
            return False  # blocked or offline: no evidence either way
        # Closed jobs often redirect to the careers page or the homepage; the final
        # address then no longer names the job.
        parts = urlsplit(target)
        name = parts.query or parts.path.rstrip("/").rsplit("/", 1)[-1]
        return name not in final
