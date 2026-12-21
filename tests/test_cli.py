import json

import pytest

from searchjobs import cli
from searchjobs.maps import Company, MapsError


def posting(record, title):
    return next(p for p in record["job-posting"] if p["job-title"] == title)


def careers(*jobs):
    items = "".join(f"<li><a href=/jobs/{number}>{title}</a></li>" for number, title in jobs)
    return f"<title>Careers</title><main><h1>Open positions</h1><ul>{items}</ul></main>"


@pytest.fixture
def world(browser, make_site, tmp_path):
    site = make_site({"/": "<title>Acme</title><a href=/careers>Careers</a>",
                      "/careers": careers((101, "Backend Engineer"), (102, "Data Scientist")),
                      "/jobs/101": "<main><h1>Backend Engineer</h1><p>Go</p></main>",
                      "/jobs/102": "<main><h1>Data Scientist</h1><p>Math</p></main>"})

    class World:
        path = tmp_path / "companies.json"
        companies = [Company("Acme", "Main St 1", site.url + "/")]
        searches = []

        def run(self, *argv):
            world = self

            class FakeSearch:
                def __init__(self, browser, log):
                    pass

                def find(self, location, limit):
                    world.searches.append(location)
                    return world.companies

                def close(self):
                    pass

            args = cli.build_parser().parse_args([*argv, "--output", str(self.path)])
            return cli.run(args, browser, FakeSearch)

        @property
        def records(self):
            return json.loads(self.path.read_text(encoding="utf-8"))

    world = World()
    world.site = site
    world.searches = []
    return world


def test_first_run_then_scan_only(world):
    assert world.run("Haifa") == 0
    [record] = world.records
    assert record["job-board-url"] == world.site.url + "/careers"
    [job] = record["job-posting"]
    assert (job["job-title"], job["job-description"], job["is-active"]) == (
        "Backend Engineer", "Go", True)

    # Job 101 is taken down and 103 appears.
    del world.site.pages["/jobs/101"]
    world.site.pages["/careers"] = careers((102, "Data Scientist"), (103, "Java Developer"))
    assert world.run("haifa", "--scan-only") == 0
    [record] = world.records
    assert world.searches == ["Haifa"]
    assert [(p["job-title"], p["is-active"]) for p in record["job-posting"]] == [
        ("Java Developer", True), ("Backend Engineer", False)]


def test_other_job_type_keeps_earlier_jobs(world):
    world.run("Haifa")
    world.run("Haifa", "data scientist", "--scan-only")
    [record] = world.records
    assert posting(record, "Backend Engineer")["is-active"]
    assert posting(record, "Data Scientist")["is-active"]


def test_several_job_types_in_one_run(world):
    world.site.pages["/careers"] = careers((101, "Back-End Engineer"), (102, "Data Scientist"),
                                           (103, "QA Team Leader"))
    world.run("Haifa", "team lead, backend")
    [record] = world.records
    assert [p["job-title"] for p in record["job-posting"]] == [
        "Back-End Engineer", "QA Team Leader"]


def test_site_outage_closes_nothing(world):
    world.run("Haifa")
    world.site.pages.clear()
    assert world.run("Haifa", "--scan-only") == 0
    [record] = world.records
    assert posting(record, "Backend Engineer")["is-active"]
    assert record["job-board-url"].endswith("/careers")


def test_failing_company_is_skipped(world, monkeypatch):
    world.companies.insert(0, Company("Broken", "", "http://127.0.0.1:1/"))
    real = cli.CompanyScanner.scan
    monkeypatch.setattr(cli.CompanyScanner, "scan", lambda self, home, known: 1 / 0
                        if ":1/" in home else real(self, home, known))
    assert world.run("Haifa") == 0
    acme, broken = world.records  # companies with postings are saved first
    assert broken["job-posting"] == [] and len(acme["job-posting"]) == 1


def test_company_with_the_same_job_board_is_merged(world, make_site):
    alias = make_site()
    alias.pages["/"] = f"<title>Old</title><a href={world.site.url}/careers>Careers</a>"
    world.companies.insert(0, Company("Old name", "", alias.url + "/"))
    for _ in range(2):
        assert world.run("Haifa") == 0
        [record] = world.records
        assert (record["company"], record["other-sites"]) == ("Acme", [alias.url + "/"])
        assert len(record["job-posting"]) == 1


def test_max_companies(world):
    world.companies.append(Company("Other", "", "http://127.0.0.1:1/"))
    world.run("Haifa", "--max-companies", "1")
    assert world.records[1]["job-board-url"] == ""


def test_scan_only_without_data(world):
    assert world.run("Haifa", "--scan-only") == 1
    assert not world.path.exists()


def test_arguments(capsys):
    args = cli.build_parser().parse_args(["Tel Aviv"])
    assert (args.location, args.job_types, args.scan_only) == ("Tel Aviv", ["software developer"],
                                                              False)
    assert [language.code for language in args.languages] == ["en"]
    for bad in (["X", "--languages", "klingon"], ["X", "--max-companies", "0"], [" "], [], ["X", " , "]):
        with pytest.raises(SystemExit):
            cli.build_parser().parse_args(bad)
    assert "klingon" in capsys.readouterr().err


def test_main_reports_errors(tmp_path, monkeypatch, capsys):
    path = tmp_path / "c.json"
    path.write_text("{broken")
    assert cli.main(["X", "--output", str(path)]) == 2
    assert path.read_text() == "{broken"

    class NoBrowser:
        def __init__(self, **options):
            raise MapsError("blocked")

    monkeypatch.setattr(cli, "Browser", NoBrowser)
    assert cli.main(["X", "--output", str(tmp_path / "new.json")]) == 2
    assert "blocked" in capsys.readouterr().err
