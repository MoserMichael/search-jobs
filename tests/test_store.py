import json

import pytest

from searchjobs.jobs import Job
from searchjobs.store import Store, StoreError, update_postings


def always(_posting):
    return True


def never(_posting):
    return False


def titles(record, active=True):
    return [p["job-title"] for p in record["job-posting"] if p["is-active"] is active]


@pytest.fixture
def record(tmp_path):
    return Store(tmp_path / "c.json").add_company("Acme", "Haifa", "1 Main St", "https://acme.com")


DEV = Job("Developer", "https://acme.com/jobs/1", "Write code", "Haifa")
QA = Job("QA Engineer", "https://acme.com/jobs/2")


def test_record_format(record):
    update_postings(record, [DEV], [DEV], always, today="2026-01-01")
    assert record == {
        "company": "Acme", "location-query": "Haifa", "company-address": "1 Main St",
        "homepage": "https://acme.com", "job-board-url": "",
        "job-posting": [{
            "scan-date": "2026-01-01", "is-active": True, "job-title": "Developer",
            "job-description": "Location: Haifa\n\nWrite code",
            "url": "https://acme.com/jobs/1"}]}


def test_rerun_keeps_scan_date_and_adds_no_duplicate(record):
    update_postings(record, [DEV], [DEV], always, today="2026-01-01")
    again = Job("Developer II", "https://acme.com/jobs/1/?utm_source=x")
    assert update_postings(record, [again], [again], always, today="2026-02-01") == (0, 0)
    [posting] = record["job-posting"]
    assert posting["scan-date"] == "2026-01-01"
    assert posting["job-title"] == "Developer II"
    assert posting["job-description"].endswith("Write code")


def test_closed_jobs_sort_last_and_can_reopen(record):
    update_postings(record, [DEV, QA], [DEV, QA], always)
    assert update_postings(record, [QA], [QA], always) == (0, 1)
    assert [p["job-title"] for p in record["job-posting"]] == ["QA Engineer", "Developer"]
    assert titles(record, active=False) == ["Developer"]
    update_postings(record, [DEV, QA], [DEV], always)
    assert set(titles(record)) == {"Developer", "QA Engineer"}


def test_another_job_type_closes_nothing(record):
    update_postings(record, [DEV, QA], [DEV], always)
    update_postings(record, [DEV, QA], [QA], always)
    assert set(titles(record)) == {"Developer", "QA Engineer"}


def test_unseen_job_stays_open_unless_confirmed_closed(record):
    update_postings(record, [DEV], [DEV], always)
    update_postings(record, [], [], never)
    assert titles(record) == ["Developer"]


def test_jobs_without_url_match_by_title(record):
    job = Job("Developer")
    update_postings(record, [job], [job], always)
    assert update_postings(record, [Job("developer ")], [Job("developer ")], always) == (0, 0)


def test_same_title_at_other_url_is_another_job(record):
    other = Job("Developer", "https://acme.com/jobs/9")
    assert update_postings(record, [DEV, other], [DEV, other], always) == (2, 0)


def test_one_record_per_site(tmp_path):
    store = Store(tmp_path / "c.json")
    first = store.add_company("Acme", "Haifa", "", "https://www.acme.com/?utm_source=maps")
    assert first["homepage"] == "https://www.acme.com/"
    assert store.add_company("Acme Ltd", " haifa", "2 Side St", "http://acme.com") is first
    assert first["company-address"] == "2 Side St"
    assert store.add_company("Acme", "Eilat", "", "https://acme.com") is first
    assert first["location-query"] == "Haifa; Eilat"
    assert store.for_location("HAIFA") == store.for_location("eilat") == [first]
    assert store.for_location("Tel Aviv") == []


def job(title, day, active=True, url="", text=""):
    return {"scan-date": day, "is-active": active, "job-title": title,
            "job-description": text, "url": url}


def company(name, homepage, board="", jobs=(), location="Haifa"):
    return {"company": name, "location-query": location, "company-address": "",
            "homepage": homepage, "job-board-url": board, "job-posting": list(jobs)}


def load(tmp_path, *records):
    path = tmp_path / "c.json"
    path.write_text(json.dumps(records))
    return Store(path)


def test_companies_with_the_same_job_board_are_merged(tmp_path):
    board = "https://careers.big.com/jobs"
    store = load(
        tmp_path,
        company("Bought", "https://bought.com", board + "/", [
            job("Dev", "2026-01-01", False, "https://big.com/1", "text"),
            job("QA", "2026-01-02", url="https://big.com/2")], "Eilat"),
        company("Else", "https://else.com", "https://else.com/jobs"),
        company("Big", "http://www.big.com/", board, [
            job("Dev", "2026-02-01", url="https://big.com/1")]))
    assert [r["company"] for r in store.records] == ["Big", "Else"]  # Big owns the board
    big = store.records[0]
    assert big["other-sites"] == ["https://bought.com"]
    assert big["location-query"] == "Haifa; Eilat"
    assert big["job-posting"] == [
        job("QA", "2026-01-02", url="https://big.com/2"),
        job("Dev", "2026-01-01", True, "https://big.com/1", "text")]
    # The bought company is recognised when Google Maps finds it again.
    assert store.add_company("Bought", "Haifa", "", "http://www.bought.com/") is big
    before = json.dumps(store.records)
    store.merge_duplicates()
    assert json.dumps(store.records) == before


def test_records_are_merged_in_a_chain(tmp_path):
    store = load(tmp_path,
                 company("A", "https://a.com", "https://b.com/jobs"),
                 company("B", "https://c.com", "https://d.com/jobs"),
                 {**company("C", "https://a.com", "https://d.com/jobs")})
    assert [r["company"] for r in store.records] == ["A"]
    assert store.records[0]["other-sites"] == ["https://c.com"]


def test_different_companies_are_not_merged(tmp_path):
    host = "https://jobs.example/list?company="
    store = load(tmp_path, company("A", "https://a.com", host + "a"),
                 company("B", "https://b.com", host + "b"),
                 company("C", "https://c.com"), company("D", "https://d.com"))
    assert len(store.records) == 4


def test_new_postings_come_before_older_ones(record):
    update_postings(record, [DEV], [DEV], always, today="2026-01-01")
    update_postings(record, [DEV, QA], [DEV, QA], always, today="2026-02-01")
    assert titles(record) == ["QA Engineer", "Developer"]


def test_order_of_companies_in_the_file(tmp_path):
    def entry(name, board="", *postings):
        return {"company": name, "job-board-url": board, "job-posting": [
            {"scan-date": day, "is-active": active} for day, active in postings]}

    store = Store(tmp_path / "c.json")
    store.records = [
        entry("nothing 1"), entry("board 1", "u1"),
        entry("old", "u2", ("2026-01-05", True)),
        entry("nothing 2"), entry("board 2", "u3"),
        entry("new, closed", "u4", ("2026-03-01", False)),
        entry("new", "u5", ("2026-01-01", True), ("2026-03-01", True)),
    ]
    store.save()
    assert [r["company"] for r in Store(store.path).records] == [
        "new", "new, closed", "old", "board 1", "board 2", "nothing 1", "nothing 2"]


def test_save_and_load(tmp_path):
    path = tmp_path / "c.json"
    store = Store(path)
    store.add_company("חברה", "תל אביב", "", "https://a.co.il")["note"] = "mine"
    store.save()
    assert "חברה" in path.read_text(encoding="utf-8")
    assert Store(path).records == store.records
    assert [p.name for p in tmp_path.iterdir()] == ["c.json"]


@pytest.mark.parametrize("content", ["[{", "{}", "[1]"])
def test_damaged_file_is_reported_and_kept(tmp_path, content):
    path = tmp_path / "c.json"
    path.write_text(content)
    with pytest.raises(StoreError):
        Store(path)
    assert path.read_text() == content


def test_failed_save_keeps_the_old_file(tmp_path):
    path = tmp_path / "c.json"
    store = Store(path)
    store.add_company("Acme", "Haifa", "", "https://acme.com")
    store.save()
    store.records.append({"bad": object()})
    with pytest.raises(TypeError):
        store.save()
    assert len(json.loads(path.read_text())) == 1
