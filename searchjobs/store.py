"""The companies.json data set."""

import json
import os
from datetime import date
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Hosts where different companies live under different paths.
SHARED_HOSTS = {"sites.google.com"}


class StoreError(Exception):
    pass


def clean_url(url):
    """Drop tracking parameters, which change between visits."""
    parts = urlsplit((url or "").strip())
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("gclid", "fbclid")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def site_key(url):
    parts = urlsplit(url)
    host = parts.netloc.lower()
    host = host[4:] if host.startswith("www.") else host
    return host + parts.path.rstrip("/") if host in SHARED_HOSTS else host


def _same_location(a, b):
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


def _url_key(url):
    parts = urlsplit(clean_url(url))
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    query = f"?{parts.query}" if parts.query else ""
    return parts.netloc.lower() + parts.path.rstrip("/") + query + fragment


def _title_key(title):
    return " ".join((title or "").casefold().split())


def same_job(posting, job):
    """A stored posting and a scanned job match by URL, else by title."""
    if posting.get("url") and job.url:
        return _url_key(posting["url"]) == _url_key(job.url)
    return _title_key(posting.get("job-title")) == _title_key(job.title)


def _scan_date(posting):
    return posting.get("scan-date") or ""


def _sort_postings(postings):
    """Active postings first, and the newest first among each kind."""
    postings.sort(key=lambda p: (bool(p.get("is-active")), _scan_date(p)), reverse=True)


def _rank(record):
    """Sort key, highest first: companies with postings by their newest one (on the same
    day, those with an active posting lead), then those with a job board, then the rest."""
    postings = record.get("job-posting") or []
    return (bool(postings),
            max(map(_scan_date, postings), default=""),
            any(p.get("is-active") for p in postings),
            bool(record.get("job-board-url")))


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.records = []
        if self.path.exists():
            try:
                self.records = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as err:
                raise StoreError(f"cannot read {self.path}: {err}") from err
            if not (isinstance(self.records, list)
                    and all(isinstance(r, dict) for r in self.records)):
                raise StoreError(f"{self.path} is not a list of company records")

    def save(self):
        """Write to a temporary file first, so a crash never truncates the data."""
        self.records.sort(key=_rank, reverse=True)  # stable: equals keep their order
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.records, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)

    def for_location(self, location):
        return [r for r in self.records if _same_location(r.get("location-query", ""), location)]

    def add_company(self, name, location, address, homepage):
        """Return the record of this company and location, creating it if needed."""
        homepage = clean_url(homepage)
        for record in self.for_location(location):
            if site_key(record.get("homepage", "")) == site_key(homepage):
                if address and not record.get("company-address"):
                    record["company-address"] = address
                return record
        record = {
            "company": name,
            "location-query": location,
            "company-address": address or "",
            "homepage": homepage,
            "job-board-url": "",
            "job-posting": [],
        }
        self.records.append(record)
        return record


def update_postings(record, openings, matching, is_closed, today=None):
    """Merge one successful scan into a company record.

    openings:  every job seen, whatever its type. Stored jobs are judged against
               all of them, so another job type or language closes nothing.
    matching:  the jobs to store.
    is_closed: called with a stored posting that was not seen; tells if it is gone.
    Returns (number of new postings, number of postings closed now).
    """
    today = today or date.today().isoformat()
    postings = record.setdefault("job-posting", [])
    closed = 0
    for posting in postings:
        if any(same_job(posting, job) for job in openings):
            posting["is-active"] = True
        elif posting.get("is-active") and is_closed(posting):
            posting["is-active"] = False
            closed += 1
    added = 0
    for job in matching:
        known = next((p for p in postings if same_job(p, job)), None)
        if known is None:
            postings.append({
                "scan-date": today,
                "is-active": True,
                "job-title": job.title,
                "job-description": job.full_description(),
                "url": clean_url(job.url),
            })
            added += 1
        else:
            known["job-title"] = job.title
            if job.description:
                known["job-description"] = job.full_description()
    _sort_postings(postings)
    return added, closed
