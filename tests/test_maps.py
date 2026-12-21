import pytest

from searchjobs.maps import (TERMS, MapsError, MapsSearch, full_query, parse_address,
                             real_website)

CARD = """<div><div role=article><a href="/maps/place/{0}" aria-label="{0}"></a>
<div class=W4Efsd><div class=W4Efsd><span>Software company</span> · <span>\ue934</span> ·
<span>{1}</span></div><div class=W4Efsd>Open · 03-555</div></div>{2}</div></div>"""


def card(name, address="Main St 1", website=None):
    link = f'<a data-value=Website href="{website}">Website</a>' if website else ""
    return CARD.format(name, address, link)


def feed(*cards, end=True):
    tail = "<p>You've reached the end of the list.</p>" if end else ""
    return f"<title>Maps</title><div role=feed>{''.join(cards)}{tail}</div>"


@pytest.fixture
def search(browser, make_site):
    site = make_site()
    searches = []

    def make(**pages):
        site.pages.update({"/" + k.replace("_", " "): v for k, v in pages.items()})
        instance = MapsSearch(browser, log=lambda message: None, search_url=site.url + "/{}?hl=en")
        searches.append(instance)
        return instance

    make.site = site
    yield make
    for instance in searches:
        instance.close()


def test_query():
    assert full_query("Haifa") == (
        "software company OR software development company OR technology company OR "
        "cybersecurity company OR cloud computing company OR software IN Haifa area strict")


def test_reads_companies_with_own_website(search):
    maps = search()
    search.site.pages["/" + full_query("Haifa")] = feed(
        card("Acme", "Herzl St 5", "https://acme.example/"), card("NoSite"),
        card("Social", website="https://www.facebook.com/x"),
        card("Acme branch", website="https://www.acme.example/contact"),
        *[card(f"C{n}", website=f"https://c{n}.example/") for n in range(20)])
    found = maps.find("Haifa")
    assert len(found) == 21
    assert (found[0].name, found[0].address, found[0].homepage) == (
        "Acme", "Herzl St 5", "https://acme.example/")
    assert len(search.site.requests) == 1  # enough results: no search per term


def test_few_results_search_each_term(search):
    maps = search()
    pages = search.site.pages
    pages["/" + full_query("Haifa")] = feed(card("A", website="https://a.example/"))
    for number, term in enumerate(TERMS):
        pages[f"/{term} in Haifa"] = feed(card(f"T{number}", website=f"https://t{number}.example/"),
                                          card("A", website="https://a.example/"))
    assert [c.name for c in maps.find("Haifa")] == ["A", "T0", "T1", "T2", "T3", "T4", "T5"]
    assert len(maps.find("Haifa", limit=3)) == 3


def test_scrolls_for_more(search):
    maps = search()
    more = card("Late", website="https://late.example/")
    first = "".join(card(f"C{n}", website=f"https://c{n}.example/") for n in range(20))
    search.site.pages["/" + full_query("Haifa")] = (
        "<div role=feed style='height:200px;overflow:auto'>" + first
        + "<p style='height:900px'></p></div><template id=t>" + more
        + "<p>You've reached the end of the list.</p></template><script>"
        "const f=document.querySelector('[role=feed]');"
        "f.onscroll=()=>{f.onscroll=null;f.append(t.content)}</script>")
    assert maps.find("Haifa")[-1].name == "Late"


def test_consent_page_when_headless(search):
    maps = search()
    search.site.redirects["/" + full_query("Haifa")] = "/sorry/index"
    search.site.pages["/sorry/index"] = "captcha"
    with pytest.raises(MapsError, match="--headless"):
        maps.find("Haifa")


def test_parse_address():
    assert parse_address("Software company · \ue934 · Yigal Alon St 114") == "Yigal Alon St 114"
    assert parse_address("Software company") == ""


def test_real_website():
    assert real_website("https://www.google.com/url?q=https://a.example/&sa=1") \
        == "https://a.example/"
    assert real_website("https://www.instagram.com/a") == ""
    assert real_website("javascript:alert(1)") == ""
