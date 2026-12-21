import json

import pytest

from searchjobs.browser import Snapshot
from searchjobs.jobs import html_to_text
from searchjobs.providers import Board, board_of, board_on


class FakeBrowser:
    def __init__(self, answers):
        self.answers = answers
        self.posts = []

    def fetch_json(self, url, post=None):
        self.posts.append(post)
        answer = self.answers.get(url)
        return answer(post) if callable(answer) else answer

    fetch_text = fetch_json


@pytest.mark.parametrize("url, provider, key", [
    ("https://boards.greenhouse.io/acme/jobs/12", "greenhouse", ("acme",)),
    ("https://job-boards.greenhouse.io/acme", "greenhouse", ("acme",)),
    ("https://boards.greenhouse.io/embed/job_board/js?for=acme", "greenhouse", ("acme",)),
    ("https://boards.greenhouse.io/embed/job_app?token=1&for=acme", "greenhouse", ("acme",)),
    ("https://jobs.lever.co/acme/abc-def", "lever", (None, "acme")),
    ("https://jobs.eu.lever.co/acme", "lever", ("eu", "acme")),
    ("https://jobs.ashbyhq.com/acme", "ashby", ("acme",)),
    ("https://careers.smartrecruiters.com/Acme1", "smartrecruiters", ("Acme1",)),
    ("https://apply.workable.com/acme/", "workable", ("acme",)),
    ("https://www.comeet.com/jobs/acme/12.00A/dev/34.1B", "comeet", ("acme", "12.00A")),
    ("https://acme.wd5.myworkdayjobs.com/en-US/External", "workday", ("acme", "wd5", "External")),
])
def test_board_of(url, provider, key):
    assert board_of(url) == Board(provider, key)
    assert board_of(board_of(url).url) == Board(provider, key)


def test_board_of_ordinary_url():
    assert board_of("https://acme.com/careers") is None
    assert board_of("https://apply.workable.com/j/ABC") is None


def test_board_on_page_prefers_embed_then_most_links():
    links = [{"href": f"https://jobs.lever.co/{s}/1"} for s in ("partner", "acme", "acme")]
    assert board_on(Snapshot("https://acme.com", links=links)).key == (None, "acme")
    embed = ["https://boards.greenhouse.io/embed/job_board/js?for=acme"]
    assert board_on(Snapshot("https://acme.com", links=links, embeds=embed)).provider \
        == "greenhouse"


def test_greenhouse():
    listing = Board("greenhouse", ("a",)).read(FakeBrowser({
        "https://boards-api.greenhouse.io/v1/boards/a/jobs?content=true": {"jobs": [{
            "title": "Dev ", "absolute_url": "https://u/1", "location": {"name": "Haifa"},
            "content": "&lt;p&gt;Write &amp;amp; test&lt;/p&gt;"}]}}))
    [job] = listing.jobs
    assert listing.complete
    assert (job.title, job.url, job.description, job.location) == (
        "Dev", "https://u/1", "Write & test", "Haifa")


def test_lever_ashby_workable():
    browser = FakeBrowser({
        "https://api.eu.lever.co/v0/postings/a?mode=json": [{
            "text": "Dev", "hostedUrl": "u", "descriptionPlain": "Intro",
            "lists": [{"text": "Must", "content": "<li>Go</li>"}],
            "categories": {"location": "Haifa"}}],
        "https://api.ashbyhq.com/posting-api/job-board/a": {"jobs": [
            {"title": "Dev", "jobUrl": "u", "descriptionHtml": "<b>Hi</b>", "location": "X"},
            {"title": "Hidden", "jobUrl": "v", "isListed": False}]},
        "https://apply.workable.com/api/v1/widget/accounts/a?details=true": {"jobs": [
            {"title": "Dev", "url": "u", "description": "Hi", "city": "Paris", "country": "FR"}]},
    })
    [lever] = Board("lever", ("eu", "a")).read(browser).jobs
    assert "Intro" in lever.description and "- Go" in lever.description
    [ashby] = Board("ashby", ("a",)).read(browser).jobs
    assert ashby.description == "Hi"
    [workable] = Board("workable", ("a",)).read(browser).jobs
    assert workable.location == "Paris, FR"


def test_smartrecruiters_pages_and_description():
    base = "https://api.smartrecruiters.com/v1/companies/a/postings"

    def item(number):
        return {"id": str(number), "name": f"Dev {number}", "location": {"fullLocation": "X"}}

    browser = FakeBrowser({
        f"{base}?limit=100&offset=0": {"totalFound": 101, "content": list(map(item, range(100)))},
        f"{base}?limit=100&offset=100": {"totalFound": 101, "content": [item(100)]},
        f"{base}/100": {"jobAd": {"sections": {"d": {"title": "About", "text": "<p>Hi</p>"}}}},
        f"{base.replace('/a/', '/b/')}?limit=100&offset=0": {"totalFound": 0, "content": []},
    })
    board = Board("smartrecruiters", ("a",))
    listing = board.read(browser)
    assert len(listing.jobs) == 101 and listing.complete
    board.describe(browser, listing.jobs[-1])
    assert listing.jobs[-1].description == "About\nHi"
    # The service gives unknown companies an empty list too.
    assert Board("smartrecruiters", ("b",)).read(browser) is None


def test_comeet():
    data = [{"name": "Dev", "url_comeet_hosted_page": "u", "location": {"name": "Haifa"},
             "custom_fields": {"details": [{"name": "Role", "value": "<p>Code</p>"}]}}]
    page = f"<script>COMPANY_POSITIONS_DATA = {json.dumps(data)};\nPOSITION_DATA = null;</script>"
    board = Board("comeet", ("a", "1.2"))
    [job] = board.read(FakeBrowser({board.url: page})).jobs
    assert (job.title, job.url, job.location, job.description) == ("Dev", "u", "Haifa", "Role\nCode")
    assert board.read(FakeBrowser({board.url: "<html>moved</html>"})) is None


def test_workday():
    board = Board("workday", ("a", "wd5", "Ext"))
    api = "https://a.wd5.myworkdayjobs.com/wday/cxs/a/Ext"

    def search(post):
        numbers = range(post["offset"], min(post["offset"] + 20, 25))
        return {"total": 25 if post["offset"] == 0 else 0, "jobPostings": [
            {"title": f"Dev {n}", "externalPath": f"/job/X/{n}"} for n in numbers]}

    browser = FakeBrowser({f"{api}/jobs": search, f"{api}/job/X/0": {
        "jobPostingInfo": {"jobDescription": "<p>Hi</p>"}}})
    listing = board.read(browser, ["developer"])
    assert len(listing.jobs) == 25 and not listing.complete
    assert browser.posts[0]["searchText"] == "developer"
    assert len(board.read(browser, ["developer", "team lead"]).jobs) == 25  # no duplicates
    assert "team lead" in [post["searchText"] for post in browser.posts]
    board.describe(browser, listing.jobs[0])
    assert listing.jobs[0].description == "Hi"
    assert board.check_url(listing.jobs[0].url) == f"{api}/job/X/0"


@pytest.mark.parametrize("answer", [None, {}, {"jobs": [{"name": "new format"}]}, []])
def test_unusable_feed_gives_none_not_an_empty_list(answer):
    for provider in ("greenhouse", "ashby", "workable"):
        assert not Board(provider, ("a",)).read(
            type("B", (), {"fetch_json": lambda self, url: answer})())


def test_html_to_text():
    assert html_to_text("<style>x</style><p>A &amp; B</p><ul><li>c</li></ul>") == "A & B\n\n- c"
