"""Command line interface."""

import argparse
import sys

from playwright.sync_api import Error as PlaywrightError

from .browser import Browser
from .careers import CompanyScanner
from .languages import DEFAULT_JOB_TYPE, LANGUAGES, AnyJobMatcher, parse_languages
from .maps import MapsError, MapsSearch
from .store import Store, StoreError, same_job, update_postings


def _languages(value):
    try:
        return parse_languages(value)
    except ValueError as err:
        raise argparse.ArgumentTypeError(str(err)) from err


def _positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _text(value):
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return " ".join(value.split())


def _job_types(value):
    types = list(dict.fromkeys(" ".join(t.split()) for t in value.split(",") if t.strip()))
    if not types:
        raise argparse.ArgumentTypeError("must not be empty")
    return types


def build_parser():
    parser = argparse.ArgumentParser(
        prog="search_jobs.py",
        description="Find high-tech job openings directly on company websites.")
    parser.add_argument("location", type=_text, metavar="LOCATION",
                        help='where to look for companies, e.g. "Tel Aviv"')
    parser.add_argument("job_types", type=_job_types, nargs="?", default=DEFAULT_JOB_TYPE,
                        metavar="JOB_TYPES",
                        help='kind of job, or several separated by commas, e.g. '
                             '"team lead,backend" (default: %(default)s)')
    parser.add_argument("--scan-only", action="store_true",
                        help="do not query Google Maps; rescan the companies already stored "
                             "for LOCATION")
    parser.add_argument("--languages", type=_languages, default="english", metavar="LIST",
                        help="comma-separated languages to look for on company sites "
                             f"(default: english; supported: {', '.join(LANGUAGES)})")
    parser.add_argument("--output", default="companies.json", metavar="FILE",
                        help="data file to update (default: %(default)s)")
    parser.add_argument("--max-companies", type=_positive, metavar="N",
                        help="handle at most N companies")
    parser.add_argument("--headless", action="store_true",
                        help="do not show the browser window")
    return parser


def log(message):
    print(message, flush=True)


def scan_company(record, scanner, matcher):
    """Scan one company and update its record. Returns the number of new postings."""
    result = scanner.scan(record["homepage"], record.get("job-board-url", ""))
    if result.board_url:
        record["job-board-url"] = result.board_url
    if not result.board_url:
        log("    no open positions page found")
        return 0
    if not result.listing.ok:
        log(f"    could not read any positions on {result.board_url}")
        return 0
    openings = result.listing.jobs
    matching = [job for job in openings if matcher.matches(job.title)]
    for job in matching:
        known = next((p for p in record.setdefault("job-posting", []) if same_job(p, job)), None)
        if not (known and known.get("job-description")):
            scanner.describe(result, job)
    added, closed = update_postings(record, openings, matching,
                                    lambda posting: scanner.is_closed(result, posting))
    log(f"    {result.board_url}: {len(openings)} openings, {len(matching)} matching, "
        f"{added} new, {closed} closed")
    return added


def run(args, browser, search_factory=MapsSearch):
    store = Store(args.output)
    first = []
    if not args.scan_only:
        log(f"Searching Google Maps for companies in {args.location}")
        search = search_factory(browser, log=log)
        try:
            companies = search.find(args.location, args.max_companies)
        finally:
            search.close()
        log(f"Found {len(companies)} companies with a website")
        for c in companies:
            record = store.add_company(c.name, args.location, c.address, c.homepage)
            if not any(record is f for f in first):
                first.append(record)
        store.save()

    # Companies found now come first, then those known from earlier runs.
    records = first + [r for r in store.for_location(args.location)
                       if r.get("homepage") and not any(r is f for f in first)]
    if not records:
        log(f"No companies stored for {args.location!r}" if args.scan_only
            else "No companies found")
        return 1
    records = records[:args.max_companies]

    scanner = CompanyScanner(browser, args.languages, args.job_types, log)
    matcher = AnyJobMatcher(args.job_types, args.languages)
    new = 0
    for number, record in enumerate(records, 1):
        if record not in store:
            continue  # merged into another company with the same job board
        log(f"[{number}/{len(records)}] {record.get('company')} ({record['homepage']})")
        try:
            new += scan_company(record, scanner, matcher)
        except Exception as err:  # one odd site must not end the whole run
            log(f"    skipped: {type(err).__name__}: {err}")
        store.merge_duplicates()
        if record not in store:
            log("    same job board as another company: records merged")
        store.save()
    active = sum(bool(p.get("is-active")) for r in records if r in store
                 for p in r.get("job-posting", []))
    log(f"Done: {new} new postings, {active} active in total, saved in {args.output}")
    return 0


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        Store(args.output)  # report a damaged file before doing any work
        with Browser(headless=args.headless, log=log) as browser:
            return run(args, browser)
    except (StoreError, MapsError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    except PlaywrightError as err:
        print(f"error: the browser failed: {err}\n"
              "If it is not installed, run: playwright install chromium", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted; finished companies are saved.", file=sys.stderr)
        return 130
