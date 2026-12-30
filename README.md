# search-jobs

Finds high-tech job openings directly on company websites, not on job boards.
It looks up companies on Google Maps, finds the careers page of each one, and
keeps the openings in `companies.json`. Run it again to update the same file.

## Motivation

Currently the job market is very tight. Any job offer on linked-in will get hundreds of applications. It is impossible to review this amount of applications effectively.
Some jobs are not listed on linked-in, so it might be useful to search for them.
This script is an attempt to address this problem.

## Install

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/playwright install chromium

## Use

    .venv/bin/python search_jobs.py "Tel Aviv" --languages english,hebrew
    .venv/bin/python search_jobs.py "Tel Aviv" "team lead,backend"
    .venv/bin/python search_jobs.py "Tel Aviv" --scan-only

- `LOCATION`: where to look for companies.
- `JOB_TYPES`: one kind of job, or several separated by commas; a job is kept if it
  fits any of them. Default `software developer`, which also finds titles such as
  "Backend Engineer". Other types are matched on their own words, except that "team
  lead" is also found in the other selected languages.
- `--scan-only`: do not query Google Maps; rescan the companies stored for `LOCATION`.
- `--languages`: languages to look for on the sites; default `english`. Supported:
  english, hebrew, german, french, spanish. Only the listed ones are used.
- `--max-companies N`, `--output FILE`, `--headless`.

The browser window is visible by default. If Google shows a consent page or a
CAPTCHA, answer it there within three minutes; the program does not bypass it.
Google's terms restrict automated use of Maps, so keep runs occasional.

## Data

`companies.json` has one record per company website. Companies whose sites lead to
the same job board, for example after an acquisition, are merged into one record
that lists the extra websites in `other-sites`. A company found for several
locations has them all in `location-query`, separated by `;`. Each posting
has `scan-date` (first seen), `is-active`, `job-title`, `job-description` and
`url`; active postings come first, then the newest. Companies with postings are
listed first, those with the newest posting on top, then companies with only a job
board URL, then the rest. A posting is marked inactive only when a
successful scan no longer shows it and, if the list may be partial, its own page
is gone too. The file is saved after every company.

## Limits

- Openings are not filtered by place; the location is in the description if known.
- Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Comeet and Workday boards
  are read through their public feeds. Other sites are read from their pages, so
  very large sites with their own search may give only part of their list.
- Some sites refuse automated browsers; they are logged and skipped.
- On sites that answer every address with a normal page, a closed job may stay
  marked active.

## Tests

    .venv/bin/pip install -r requirements-dev.txt
    .venv/bin/python -m pytest

They use a local fake website, not the internet. To add a language, add an entry
to `searchjobs/languages.py`.
