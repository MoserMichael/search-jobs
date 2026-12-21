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


def _locations(record):
    """A company found by searches for several places has them separated by ";"."""
    return [p.strip() for p in record.get("location-query", "").split(";") if p.strip()]


def _add_location(record, location):
    known = _locations(record)
    if _title_key(location) not in map(_title_key, known):
        record["location-query"] = "; ".join([*known, location])


def _sites(record):
    """Every website known to belong to this company."""
    urls = [record.get("homepage"), *record.get("other-sites", [])]
    return {site_key(url) for url in urls if url}


def _board_key(record):
    key = _url_key(record.get("job-board-url") or "")
    return key[4:] if key.startswith("www.") else key


def _owns_board(record):
    """Whether the job board is on the company's own website."""
    host = urlsplit(record.get("job-board-url") or "").netloc.lower()
    site = site_key(record.get("homepage") or "")
    return bool(site) and (host == site or host.endswith("." + site))


def _merge(kept, other):
    """Move everything the duplicate record knows into the kept one."""
    for location in _locations(other):
        _add_location(kept, location)
    for name in ("company-address", "homepage", "job-board-url"):
        if other.get(name) and not kept.get(name):
            kept[name] = other[name]
    sites = kept.get("other-sites", [])
    for url in [other.get("homepage"), *other.get("other-sites", [])]:
        if url and site_key(url) not in _sites({**kept, "other-sites": sites}):
            sites.append(url)
    if sites:
        kept["other-sites"] = sites
    postings = kept.setdefault("job-posting", [])
    own = list(postings)  # compare with these only: one board can repeat a title
    for posting in other.get("job-posting") or []:
        same = next((p for p in own if _same_posting(p, posting)), None)
        if same is None:
            postings.append(posting)
            continue
        same["scan-date"] = min(filter(None, (_scan_date(same), _scan_date(posting))), default="")
        same["is-active"] = bool(same.get("is-active") or posting.get("is-active"))
        if not same.get("job-description"):
            same["job-description"] = posting.get("job-description", "")
    _sort_postings(postings)


def _url_key(url):
    parts = urlsplit(clean_url(url))
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    query = f"?{parts.query}" if parts.query else ""
    return parts.netloc.lower() + parts.path.rstrip("/") + query + fragment


def _title_key(title):
    return " ".join((title or "").casefold().split())


def _same_posting(a, b):
    if a.get("url") and b.get("url"):
        return _url_key(a["url"]) == _url_key(b["url"])
    return _title_key(a.get("job-title")) == _title_key(b.get("job-title"))


def same_job(posting, job):
    """A stored posting and a scanned job match by URL, else by title."""
    return _same_posting(posting, {"url": job.url, "job-title": job.title})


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
        self.merge_duplicates()

    def merge_duplicates(self):
        """Keep one record per website and per job board.

        Companies that were bought or renamed often send visitors to the same job board
        from different websites. The record whose website holds the board is kept.
        """
        merged = []
        for record in self.records:
            same = [r for r in merged if self._is_duplicate(r, record)] + [record]
            kept = next((r for r in same if _owns_board(r)), same[0])
            for other in same:
                if other is not kept:
                    _merge(kept, other)
            if len(same) == 1:
                merged.append(record)
            else:  # the kept record takes the place of the first one
                merged = [kept if r is same[0] else r for r in merged
                          if r is same[0] or not any(r is s for s in same)]
        self.records = merged

    @staticmethod
    def _is_duplicate(a, b):
        return bool(_sites(a) & _sites(b)) or bool(
            _board_key(a) and _board_key(a) == _board_key(b))

    def __contains__(self, record):
        return any(r is record for r in self.records)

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
        return [r for r in self.records
                if _title_key(location) in map(_title_key, _locations(r))]

    def add_company(self, name, location, address, homepage):
        """Return the record of this company's website, creating it if needed."""
        homepage = clean_url(homepage)
        for record in self.records:
            if site_key(homepage) in _sites(record):
                _add_location(record, location)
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
