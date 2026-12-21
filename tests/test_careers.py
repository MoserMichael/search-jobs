import json

import pytest

from searchjobs.careers import CompanyScanner, ScanResult, is_foreign
from searchjobs.jobs import Job, Listing
from searchjobs.languages import parse_languages

HOME = "<title>Acme</title><h1>Acme</h1><nav>{}</nav>"
LISTING = """<title>Careers</title><nav><a href=/about>About</a></nav><main><h1>Open positions</h1>
<ul><li><a href=/careers/backend-engineer>Backend Engineer</a></li>
<li><a href=/careers/office-manager>Office Manager</a></li>
<li><a href=/careers/culture>Our culture</a></li></ul></main>"""


def scan(browser, site, languages="english", known=""):
    scanner = CompanyScanner(browser, parse_languages(languages), log=lambda message: None)
    return scanner, scanner.scan(site.url + "/", known)


def titles(result):
    return [job.title for job in result.listing.jobs]


def test_follows_careers_link_and_reads_jobs(browser, make_site):
    site = make_site({
        "/": HOME.format("<a href=/blog/jobs>Jobs of the future</a><a href=/work>Careers</a>"),
        "/work": LISTING,
        "/careers/backend-engineer": "<title>x</title><nav>Menu</nav><main><h1>Backend Engineer"
                                     "</h1><p>Write Go.</p></main>"})
    scanner, result = scan(browser, site)
    assert result.board_url == site.url + "/work"
    assert titles(result) == ["Backend Engineer", "Office Manager"]
    assert not result.listing.complete
    job = result.listing.jobs[0]
    scanner.describe(result, job)
    assert job.description == "Write Go."


def test_known_board_is_tried_first(browser, make_site):
    site = make_site({"/": HOME.format(""), "/work": LISTING})
    _, result = scan(browser, site, known=site.url + "/work")
    assert titles(result) == ["Backend Engineer", "Office Manager"]
    assert "/" not in site.requests


def test_moved_board_is_found_again(browser, make_site):
    site = make_site({"/": HOME.format("<a href=/work>Careers</a>"), "/work": LISTING})
    _, result = scan(browser, site, known=site.url + "/old")
    assert result.board_url == site.url + "/work"


@pytest.mark.parametrize("path", ["/careers", "/jobs", "/company/careers", "/about/careers",
                                  "/join-us", "/en/careers"])
def test_conventional_paths(browser, make_site, path):
    site = make_site({"/": HOME.format("<a href=https://www.linkedin.com/jobs/acme>Jobs</a>"),
                      path: LISTING})
    _, result = scan(browser, site)
    assert result.board_url == site.url + path


def test_soft_404_and_homepage_bounce_are_not_careers_pages(browser, make_site):
    site = make_site({"/": HOME.format("<a href=/careers>Careers</a>"),
                      "/careers": "<title>Careers</title><h1>Page not found</h1>"})
    site.redirects["/jobs"] = "/"
    _, result = scan(browser, site)
    assert result.board_url == "" and not result.listing.ok


def test_follows_one_more_link_to_the_positions(browser, make_site):
    site = make_site({
        "/": HOME.format("<a href=/careers>Careers</a>"),
        "/careers": "<title>Careers</title><h1>Life here</h1><a href=/all>See open positions</a>",
        "/all": LISTING})
    _, result = scan(browser, site)
    assert result.board_url == site.url + "/all"


def test_no_openings_is_an_answer_but_silence_is_not(browser, make_site):
    page = "<title>Careers</title><h1>Careers</h1><p>{}</p>"
    site = make_site({"/": HOME.format(""), "/careers": page.format("No open positions now")})
    assert scan(browser, site)[1].listing.ok
    site.pages["/careers"] = page.format("We are great")
    _, result = scan(browser, site)
    assert result.board_url == site.url + "/careers" and not result.listing.ok


def test_hebrew_site_needs_hebrew(browser, make_site):
    site = make_site({
        "/": "<html lang=he>" + HOME.format("<a href=/team>דרושים</a>"),
        "/team": "<title>דרושים</title><h1>משרות פתוחות</h1>"
                 "<li><h3>מפתח/ת תוכנה</h3><a href=/משרות/1234>לפרטים נוספים</a></li>"})
    assert scan(browser, site)[1].board_url == ""
    _, result = scan(browser, site, "english,hebrew")
    assert titles(result) == ["מפתח/ת תוכנה"]


def test_prefers_first_selected_language_version(browser, make_site):
    site = make_site({"/": "<html lang=he><title>א</title>"
                           "<link rel=alternate hreflang=en-US href=/en>",
                      "/en": HOME.format("<a href=/en/work>Careers</a>"), "/en/work": LISTING})
    assert scan(browser, site)[1].board_url == site.url + "/en/work"


def test_sections_without_links(browser, make_site):
    site = make_site({"/": HOME.format(""), "/careers": """<title>Careers</title><h1>Join us</h1>
        <div><h3>Full Stack Developer</h3><p>React and Go.</p></div>
        <div><h3>QA Engineer</h3><p>Test it.</p></div><a href=mailto:a@b.c>Apply now</a>"""})
    _, result = scan(browser, site)
    assert [(j.title, j.url, j.description) for j in result.listing.jobs] == [
        ("Full Stack Developer", "", "React and Go."), ("QA Engineer", "", "Test it.")]


def test_embedded_job_posting_data(browser, make_site):
    data = {"@graph": [{"@type": "JobPosting", "title": "Rust Developer", "url": "/jobs/7",
                        "description": "&lt;p&gt;Low level&lt;/p&gt;",
                        "jobLocation": {"address": {"addressLocality": "Haifa",
                                                    "addressCountry": "IL"}}}]}
    site = make_site({"/": HOME.format(""), "/careers":
                      "<title>Careers</title><script type=application/ld+json>{broken</script>"
                      f"<script type=application/ld+json>{json.dumps(data)}</script>"})
    [job] = scan(browser, site)[1].listing.jobs
    assert (job.title, job.url, job.description, job.location) == (
        "Rust Developer", site.url + "/jobs/7", "Low level", "Haifa, IL")


def test_shared_link_text_is_not_a_title(browser, make_site):
    cards = "".join(f"<div><p>{t}</p><a href=/job/{n}00 aria-label='Browse now'></a></div>"
                    for n, t in enumerate(["Java Developer", "Data Analyst", "Designer"], 1))
    site = make_site({"/": HOME.format(""), "/careers": f"<title>Careers</title>{cards}"})
    assert titles(scan(browser, site)[1]) == ["Java Developer", "Data Analyst", "Designer"]


def test_load_more_and_next_buttons(browser, make_site):
    script = """<title>Careers</title><h1>Careers</h1><button>Next</button>
      <div id=l></div>{button}<script>
      let n = 0; function show(add) {{ n++; if (n > 3) return;
        const html = `<p><a href=/jobs/${{n}}00>Developer ${{n}}</a></p>`;
        l.innerHTML = add ? l.innerHTML + html : html; }} show(true); </script>"""
    site = make_site({"/": HOME.format("")})
    for button in ("<button onclick=show(true)>Load more</button>",
                   "<button onclick=show(false)>Next</button>"):
        site.pages["/careers"] = script.format(button=button)
        assert titles(scan(browser, site)[1]) == ["Developer 1", "Developer 2", "Developer 3"]


def test_card_label_gives_only_its_first_line(browser, make_site):
    site = make_site({"/": HOME.format(""), "/careers": """<title>Careers</title>
        <div id=c><p>Java Developer</p><p>Mainz, Germany</p></div>
        <a href=/job/100 aria-labelledby=c></a>"""})
    assert titles(scan(browser, site)[1]) == ["Java Developer"]


def test_refusing_site_is_left_alone(browser, make_site):
    site = make_site({"/": (403, "Forbidden"), "/careers": LISTING})
    messages = []
    result = CompanyScanner(browser, parse_languages("english"),
                            log=messages.append).scan(site.url + "/", "")
    assert not result.listing.ok and "403" in messages[0]
    assert "/careers" not in site.requests


def test_unreachable_site(browser, make_site):
    site = make_site()
    site.close()
    result = CompanyScanner(browser, parse_languages("english"),
                            log=lambda message: None).scan(site.url)
    assert not result.listing.ok and result.board_url == ""


def test_is_closed(browser, make_site):
    site = make_site({"/jobs/open": "x", "/jobs/blocked": (403, "x"), "/jobs": "list"})
    site.redirects["/jobs/moved"] = "/jobs"
    scanner = CompanyScanner(browser, parse_languages("english"))
    partial = ScanResult(site.url, Listing([Job("x")]))

    def closed(path, result=partial):
        return scanner.is_closed(result, {"url": path and site.url + path})

    assert closed("/jobs/gone") and closed("/jobs/moved") and closed("")
    assert not closed("/jobs/open") and not closed("/jobs/blocked")
    assert closed("/jobs/open", ScanResult(site.url, Listing([], complete=True)))


def test_is_foreign():
    assert is_foreign("https://il.linkedin.com/company/a") and is_foreign("https://x.com/a")
    assert not is_foreign("https://netx.com/") and not is_foreign("https://sites.google.com/a")
