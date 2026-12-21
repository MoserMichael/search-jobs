import pytest

from searchjobs.languages import (LANGUAGES, JobMatcher, looks_like_job_title,
                                  parse_languages)


def matches(title, job_type="software developer", languages="english"):
    return JobMatcher(job_type, parse_languages(languages)).matches(title)


@pytest.mark.parametrize("title", [
    "Software Developer", "Senior Software Engineer", "Backend Engineer", "Back-End Engineer",
    "Full Stack Developer", "C++ Developer", "Principal Engineer, GPU Kernel", "iOS Engineer",
    ".NET Engineer", "Java Programmer",
])
def test_software_titles_match(title):
    assert matches(title)


@pytest.mark.parametrize("title", [
    "Account Executive", "Sales Engineer", "Mechanical Engineer", "Business Developer",
    "Developer Relations Manager", "Product Manager, Software", "Support Engineer - Cloud",
    "Software Sales Manager", "",
])
def test_other_titles_do_not_match(title):
    assert not matches(title)


@pytest.mark.parametrize("language, title", [
    ("hebrew", "מפתח/ת תוכנה"), ("hebrew", "מהנדסת תוכנה"), ("hebrew", "דרושה מפתחת Backend"),
    ("german", "Softwareentwickler (m/w/d)"), ("german", "Backend-Entwicklerin"),
    ("german", "Softwareingenieur"), ("french", "Développeur Full Stack"),
    ("french", "Ingénieure logiciel"), ("spanish", "Desarrolladora Web"),
    ("spanish", "Ingeniero de software"),
])
def test_only_the_selected_languages_are_used(language, title):
    assert matches(title, languages=language)
    assert not matches(title, languages="english")


def test_several_languages_and_job_type_in_another_language():
    assert matches("Software Engineer", languages="english,hebrew")
    assert matches("מפתח תוכנה", languages="english,hebrew")
    assert not matches("Software Engineer", languages="hebrew")
    assert matches("Software Engineer", job_type="מפתח תוכנה", languages="english")


def test_other_job_types_match_on_their_words():
    assert matches("Senior Data Scientist", "data scientist")
    assert not matches("Data Analyst", "data scientist")
    assert matches("Backend Engineer", "backend developer")
    assert not matches("Frontend Engineer", "backend developer")
    assert matches("Site Manager, Product", "product manager")


def test_parse_languages():
    assert parse_languages("Hebrew, english,hebrew") == [LANGUAGES["hebrew"],
                                                         LANGUAGES["english"]]
    with pytest.raises(ValueError, match="klingon.*supported: english"):
        parse_languages("english,klingon")
    with pytest.raises(ValueError):
        parse_languages(" , ")


def test_looks_like_job_title():
    english = parse_languages("english")
    assert looks_like_job_title("QA Engineer", english)
    assert not looks_like_job_title("Our culture", english)
    assert not looks_like_job_title("Are you an engineer?", english)
