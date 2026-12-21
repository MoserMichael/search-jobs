"""Extract job openings from an ordinary web page."""

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import unquote, urljoin, urlsplit

from .languages import contains, equals, looks_like_job_title, words
from .store import clean_url


@dataclass
class Job:
    title: str
    url: str = ""
    description: str = ""
    location: str = ""

    def full_description(self):
        place = f"Location: {self.location}" if self.location else ""
        return "\n\n".join(part for part in (place, self.description) if part)


@dataclass
class Listing:
    """Openings read from one source."""
    jobs: list
    complete: bool = False  # True if the source certainly lists every opening
    ok: bool = True  # False if the page gave no usable answer


class _TextExtractor(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(markup):
    parser = _TextExtractor()
    parser.feed(markup or "")
    parser.close()
    return tidy("".join(parser.parts))


def tidy(text):
    lines = [" ".join(line.split()) for line in (text or "").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def after_title(text, title):
    """The text of a job page from its title on, without what comes before it."""
    lines = tidy(text).splitlines()
    for number, line in enumerate(lines):
        if line.casefold() == title.casefold():
            return "\n".join(lines[number + 1:]).strip()
    return "\n".join(lines)


# "/jobs/1234", "/careers/backend-engineer", "?gh_jid=1234"
JOB_PATH = re.compile(
    r"/(?:jobs?|careers?|positions?|openings?|vacanc(?:y|ies)|opportunit(?:y|ies)|roles?|"
    r"karriere|stellen\w*|emplois?|offres?[\w-]*|empleos?|vacantes?|recrutement|"
    r"קריירה|משרות|משרה|דרושים)/[^/?#]+", re.I)
JOB_ID = re.compile(
    r"/(?:jobs?|positions?|openings?|vacanc(?:y|ies)|stellen\w*)/(?:[^?#]*/)?[^/?#]*\d{3,}"
    r"|[?&](?:gh_jid|job_?id|jid|position_?id)=", re.I)


def extract_jobs(page, languages):
    """Openings on a page: embedded JobPosting data, then links, then headings."""
    jobs = _from_jsonld(page)
    jobs += _from_links(page, languages)
    if not jobs:
        jobs = _from_headings(page, languages)
    unique = {}
    for job in jobs:
        unique.setdefault(clean_url(job.url) or job.title.casefold(), job)
    empty = contains(page.text, words(languages, "no_openings"))
    return Listing(list(unique.values()), ok=bool(unique) or empty)


def _from_jsonld(page):
    jobs = []
    for block in page.jsonld:
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for item in _walk(data):
            kinds = item.get("@type")
            if "JobPosting" not in (kinds if isinstance(kinds, list) else [kinds]):
                continue
            title = item.get("title") or item.get("name")
            if not isinstance(title, str) or not title.strip():
                continue
            url = item.get("url")
            url = urljoin(page.url, url) if isinstance(url, str) else ""
            text = item.get("description")
            jobs.append(Job(html_to_text(title), url or page.url,
                            _description(text) if isinstance(text, str) else "",
                            _jsonld_location(item.get("jobLocation"))))
    # Several jobs without their own URL would all look like the same one.
    if sum(job.url == page.url for job in jobs) > 1:
        for job in jobs:
            job.url = "" if job.url == page.url else job.url
    return jobs


def _description(text):
    # Some feeds escape the markup once more.
    first = html_to_text(text)
    return html_to_text(first) if re.search(r"</?(p|div|li|br|ul|strong)\b", first) else first


def _walk(data):
    if isinstance(data, list):
        for item in data:
            yield from _walk(item)
    elif isinstance(data, dict):
        yield data
        for value in data.values():
            if isinstance(value, (dict, list)):
                yield from _walk(value)


def _jsonld_location(value):
    places = []
    for place in value if isinstance(value, list) else [value]:
        address = place.get("address") if isinstance(place, dict) else None
        if isinstance(address, str):
            places.append(address)
        elif isinstance(address, dict):
            country = address.get("addressCountry")
            country = country.get("name") if isinstance(country, dict) else country
            parts = [address.get("addressLocality"), country]
            places.append(", ".join(p for p in parts if isinstance(p, str) and p))
    return "; ".join(dict.fromkeys(p for p in places if p))


def _link_title(link, languages, repeated=()):
    """The job title in a link, which may be a whole card or just "Apply"."""
    generic = words(languages, "apply") + words(languages, "openings") + repeated
    lines = [" ".join(line.split()) for line in link["text"].splitlines()]
    lines = [line for line in lines if line and not equals(line, generic)]
    heading = " ".join(link["heading"].split())
    if heading and (not lines or heading in lines):
        return heading
    if not lines:  # the title is somewhere else in the card
        lines = [" ".join(line.split()) for line in link.get("card", "").splitlines()]
        lines = [line for line in lines if line and not equals(line, generic)]
    return next((l for l in lines if looks_like_job_title(l, languages)),
                lines[0] if lines else "")


def _from_links(page, languages):
    here = clean_url(page.url).split("#")[0].rstrip("/")
    # A text shared by several job links, such as "Browse positions", is not a title,
    # so the rest of the card is used instead.
    targets = {}
    for link in page.links:
        if JOB_ID.search(unquote(link["href"])):
            targets.setdefault(link["text"], set()).add(clean_url(link["href"]))
    repeated = tuple(text for text, urls in targets.items()
                     if len(urls) > 2 and text and not looks_like_job_title(text, languages))
    jobs = []
    for link in page.links:
        url = clean_url(link["href"])
        if link["nav"] or url.split("#")[0].rstrip("/") == here:
            continue
        title = _link_title(link, languages, repeated)
        if not title or len(title) > 120:
            continue
        address = unquote(url)
        is_title = looks_like_job_title(title, languages)
        below = url.startswith(here + "/") and urlsplit(here).path.strip("/")
        if JOB_ID.search(address) or (is_title and (JOB_PATH.search(address) or below)):
            jobs.append(Job(title, url))
    return jobs


def _from_headings(page, languages):
    """Some small companies list positions as plain sections, without links."""
    hints = words(languages, "openings") + tuple(
        w for w in words(languages, "apply") if contains(w, APPLY_WORDS))
    if not contains(page.text, hints):
        return []
    jobs = []
    for section in page.sections:
        title = " ".join(section["heading"].split())
        if looks_like_job_title(title, languages) and not title.endswith(".") \
                and not contains(title, words(languages, "careers")):
            jobs.append(Job(title, description=after_title(section["text"], title)))
    return jobs


APPLY_WORDS = ("apply", "bewerben", "postuler", "aplicar", "postular", "solicitar",
               "inscribirse", "מועמדות", "קורות חיים")
