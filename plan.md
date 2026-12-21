# Plan: search-jobs, a CLI that finds high-tech jobs on company websites

The repo contains only this plan. Python 3.10 is installed; Playwright and its browser are not.

## Command line
- `python search_jobs.py LOCATION [JOB_TYPE] [options]`; `JOB_TYPE` defaults to `software developer`.
- `--scan-only`: skip Google Maps and rescan the companies already stored for `LOCATION`.
- `--languages`: comma-separated local languages to look for on company sites, e.g. `--languages english,hebrew`. Default: `english`.
- Extras: `--output` (default `companies.json`), `--max-companies`, `--headless`. The browser is visible by default, so you can clear a Google consent page or CAPTCHA.

## Languages (`languages.py`)
- One word list per language: careers-link words, job-title synonyms and "no open positions" phrases.
- Start with English, Hebrew, German, French and Spanish; adding a language means adding one word list.
- Only the languages listed are used, so `--languages hebrew` leaves English out. An unknown language stops with an error listing the supported ones.
- The Maps query stays in English, as you wrote it. If a site offers several language versions, prefer the first listed language it has.

## Step 1: find companies (`maps.py`)
- Run your Maps query with `LOCATION` filled in, scroll to the end of the results, and read name, address and website.
- Maps may not honour `OR` and limits results per search. If the combined query returns few, run each term separately and merge.
- Skip companies with no website, or whose only link is a social media page.

## Step 2: find the open positions page (`careers.py`)
- Score homepage links by URL and by text, using the careers words of the selected languages.
- If none fits, try your six conventional paths in order. Accept a page only if it looks like a careers page, not a soft 404.
- Follow links to the company's own hosted listing (Greenhouse, Lever, Ashby, Workday, etc.). Never use aggregators such as LinkedIn or Indeed.

## Step 3: extract jobs (`jobs.py`)
- Try in order: the hosting provider's public job feed, `JobPosting` data embedded in the page, then job-like links and headings.
- Store only titles matching `JOB_TYPE`, using synonyms in the selected languages (developer/engineer/programmer, plus software specialties such as backend). No LLM or API key.
- A `JOB_TYPE` without a synonym entry is matched on its own words, so type it in the language of the postings.
- Job location is not filtered: a global company may list jobs outside `LOCATION`. Where known, the location goes in the description.

## Step 4: update `companies.json` (`store.py`)
- Use your record format plus one added field, `homepage`, which `--scan-only` needs. `is-active` is a real true/false.
- One record per company website and `location-query`; jobs are matched by URL, or by title if there is none.
- Reruns keep the original `scan-date`. Missing jobs become inactive only after a successful scan, judged against all openings found, so changing `JOB_TYPE` or `--languages` closes nothing by mistake. Active jobs sort first.
- Save after every company via a temporary file, so an interrupted run loses nothing. One failing site is logged and skipped.

## Build order and checks
1. Add `requirements.txt`, `README.md` and `.gitignore`; install Playwright with Chromium.
2. Build `store.py` and `languages.py`, then steps 2 and 3, with pytest tests on saved English and Hebrew sample pages, including reruns and closed jobs.
3. Build `maps.py` and the CLI, then do a live run capped at 5 companies, followed by `--scan-only` on the same data.

## Questions for you
- Which location should the live test use? I would otherwise use Tel Aviv, with `--languages english,hebrew`.
- Should jobs clearly located elsewhere be dropped? I plan to keep them.
- Risk: Google may block automated Maps use, and its terms restrict scraping. I will keep the pace slow and not bypass CAPTCHAs. Is that acceptable?
