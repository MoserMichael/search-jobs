"""Public job feeds of the services that host companies' own careers pages.

These are not job boards: each feed holds the openings of one company only.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass
from html import unescape
from urllib.parse import urlsplit

from .jobs import Job, Listing, html_to_text, tidy

SLUG = r"([\w.%-]+)"
PATTERNS = {
    "greenhouse": [
        r"//(?:job-)?boards\.greenhouse\.io/embed/job_(?:board|app)[^?]*\?(?:[^#]*&)?for=" + SLUG,
        r"//(?:job-)?boards\.greenhouse\.io/(?!embed\b)" + SLUG,
        r"//boards-api\.greenhouse\.io/v1/boards/" + SLUG,
    ],
    "lever": [r"//jobs\.(?:(eu)\.)?lever\.co/" + SLUG],
    "ashby": [r"//jobs\.ashbyhq\.com/" + SLUG],
    "smartrecruiters": [r"//(?:careers|jobs)\.smartrecruiters\.com/" + SLUG],
    "workable": [r"//apply\.workable\.com/(?!api/|j/)" + SLUG],
    "comeet": [r"//(?:www\.)?comeet\.com?/jobs/" + SLUG + r"/([\w.]+)"],
    "workday": [r"//([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?"
                r"(?!wday/)([\w-]+)"],
}
MAX_PAGES = 25


@dataclass(frozen=True)
class Board:
    provider: str
    key: tuple

    @property
    def url(self):
        k = self.key
        return {
            "greenhouse": lambda: f"https://job-boards.greenhouse.io/{k[0]}",
            "lever": lambda: f"https://jobs.{'eu.' if k[0] else ''}lever.co/{k[1]}",
            "ashby": lambda: f"https://jobs.ashbyhq.com/{k[0]}",
            "smartrecruiters": lambda: f"https://careers.smartrecruiters.com/{k[0]}",
            "workable": lambda: f"https://apply.workable.com/{k[0]}/",
            "comeet": lambda: f"https://www.comeet.com/jobs/{k[0]}/{k[1]}",
            "workday": lambda: f"https://{k[0]}.{k[1]}.myworkdayjobs.com/{k[2]}",
        }[self.provider]()

    def read(self, browser, job_types=("",)):
        """All openings, or None if the feed gives no usable answer."""
        try:
            return globals()[f"_read_{self.provider}"](browser, self.key, job_types)
        except (KeyError, TypeError, ValueError, AttributeError):
            return None  # the feed changed its format

    def describe(self, browser, job):
        """Fill in a description that the feed does not include."""
        if job.description:
            return
        try:
            if self.provider == "smartrecruiters":
                number = re.search(r"/(\d+)", urlsplit(job.url).path).group(1)
                data = browser.fetch_json(_SMART.format(self.key[0]) + "/" + number)
                sections = data["jobAd"]["sections"].values()
                job.description = "\n\n".join(
                    tidy(f"{s.get('title', '')}\n{html_to_text(s.get('text'))}")
                    for s in sections if s.get("text"))
            elif self.provider == "workday":
                data = browser.fetch_json(self._workday_api(job.url))
                job.description = html_to_text(data["jobPostingInfo"]["jobDescription"])
        except (KeyError, TypeError, AttributeError):
            pass

    def _workday_api(self, url):
        tenant, server, site = self.key
        path = urlsplit(url).path.split(f"/{site}", 1)[1]
        return f"https://{tenant}.{server}.myworkdayjobs.com/wday/cxs/{tenant}/{site}{path}"

    def check_url(self, url):
        """The address that tells whether a posting still exists."""
        # Workday answers 200 for every page, but its data interface does not.
        if self.provider == "workday" and f"/{self.key[2]}/" in url:
            return self._workday_api(url)
        return url


def board_of(url):
    """The hosted board a URL points to, or None."""
    for provider, patterns in PATTERNS.items():
        for pattern in patterns:
            match = re.search(pattern, url)
            if match:
                return Board(provider, match.groups())
    return None


def board_on(page):
    """The hosted board used by a page: its own address, an embed, or most links."""
    own = board_of(page.url)
    if own:
        return own
    for urls in (page.embeds, [link["href"] for link in page.links]):
        found = Counter(filter(None, map(board_of, urls)))
        if found:
            return found.most_common(1)[0][0]
    return None


def _read_greenhouse(browser, key, _):
    data = browser.fetch_json(
        f"https://boards-api.greenhouse.io/v1/boards/{key[0]}/jobs?content=true")
    return data and Listing([
        Job(j["title"].strip(), j["absolute_url"], html_to_text(unescape(j.get("content") or "")),
            (j.get("location") or {}).get("name") or "")
        for j in data["jobs"]], complete=True)


def _read_lever(browser, key, _):
    eu = "eu." if key[0] else ""
    data = browser.fetch_json(f"https://api.{eu}lever.co/v0/postings/{key[1]}?mode=json")
    if not isinstance(data, list):
        return None
    jobs = []
    for j in data:
        lists = [f"{x.get('text', '')}\n{html_to_text(x.get('content'))}"
                 for x in j.get("lists") or []]
        text = "\n\n".join([j.get("descriptionPlain") or "", *lists, j.get("additionalPlain") or ""])
        jobs.append(Job(j["text"].strip(), j["hostedUrl"], tidy(text),
                        (j.get("categories") or {}).get("location") or ""))
    return Listing(jobs, complete=True)


def _read_ashby(browser, key, _):
    data = browser.fetch_json(f"https://api.ashbyhq.com/posting-api/job-board/{key[0]}")
    return data and Listing([
        Job(j["title"].strip(), j["jobUrl"],
            tidy(j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml"))),
            j.get("location") or "")
        for j in data["jobs"] if j.get("isListed", True)], complete=True)


_SMART = "https://api.smartrecruiters.com/v1/companies/{}/postings"


def _read_smartrecruiters(browser, key, _):
    jobs, total = [], 0
    for number in range(MAX_PAGES):
        data = browser.fetch_json(f"{_SMART.format(key[0])}?limit=100&offset={number * 100}")
        if not data:
            break
        total = data["totalFound"]
        jobs += [Job(j["name"].strip(), f"https://jobs.smartrecruiters.com/{key[0]}/{j['id']}",
                     location=(j.get("location") or {}).get("fullLocation") or "")
                 for j in data["content"]]
        if len(jobs) >= total or not data["content"]:
            break
    # An unknown company also gets an empty list, so an empty answer proves nothing.
    return Listing(jobs, complete=len(jobs) >= total) if jobs else None


def _read_workable(browser, key, _):
    data = browser.fetch_json(
        f"https://apply.workable.com/api/v1/widget/accounts/{key[0]}?details=true")
    return data and Listing([
        Job(j["title"].strip(), j["url"], html_to_text(j.get("description")),
            ", ".join(p for p in (j.get("city"), j.get("country")) if p))
        for j in data["jobs"]], complete=True)


def _read_comeet(browser, key, _):
    text = browser.fetch_text(Board("comeet", key).url)
    match = re.search(r"COMPANY_POSITIONS_DATA\s*=\s*", text or "")
    if not match:
        return None
    data, _end = json.JSONDecoder().raw_decode(text, match.end())
    jobs = []
    for j in data:
        details = (j.get("custom_fields") or {}).get("details") or []
        body = "\n\n".join(tidy(f"{d.get('name') or ''}\n{html_to_text(d.get('value'))}")
                           for d in details if d.get("value"))
        jobs.append(Job(j["name"].strip(),
                        j.get("url_comeet_hosted_page") or j.get("url_active_page") or "",
                        body, (j.get("location") or {}).get("name") or ""))
    return Listing(jobs, complete=True)


def _read_workday(browser, key, job_types):
    """Workday boards can hold thousands of jobs, so ask only for the job types."""
    jobs = {}
    for job_type in job_types:
        found = _search_workday(browser, key, job_type)
        if found is None:
            return None
        for job in found:
            jobs.setdefault(job.url, job)
    return Listing(list(jobs.values()), complete=False)


def _search_workday(browser, key, job_type):
    tenant, server, site = key
    base = f"https://{tenant}.{server}.myworkdayjobs.com"
    jobs, total = [], None
    for number in range(MAX_PAGES):
        data = browser.fetch_json(
            f"{base}/wday/cxs/{tenant}/{site}/jobs",
            post={"appliedFacets": {}, "limit": 20, "offset": number * 20,
                  "searchText": job_type})
        if not data:
            if total is None:
                return None
            break
        total = data["total"] if total is None else total  # later pages may say 0
        jobs += [Job(j["title"].strip(), f"{base}/{site}{j['externalPath']}",
                     location=j.get("locationsText") or "")
                 for j in data["jobPostings"] if j.get("title") and j.get("externalPath")]
        if (number + 1) * 20 >= total or not data["jobPostings"]:
            break
    return jobs
