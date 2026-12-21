"""Word lists per language, and matching of job titles against a job type.

To add a language, add one Language entry to LANGUAGES. Words are compared
case-insensitively and without accents, on word boundaries. A leading "*"
lets a word be the end of a compound ("*entwickler" fits "Webentwickler").
"""

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Language:
    code: str  # as used in <html lang> and hreflang
    careers: tuple  # text of links that lead to a careers page
    openings: tuple  # text of links that lead to the list of positions
    slugs: tuple  # careers words as they appear in URLs
    no_openings: tuple  # "we have no open positions"
    not_found: tuple  # titles of "page not found" pages served with status 200
    load_more: tuple  # buttons that reveal more positions
    next_page: tuple  # buttons that show the next page of a list
    apply: tuple  # link text that is not itself a job title
    developer: tuple  # nouns that mean "developer" on their own
    engineer: tuple  # nouns that mean "developer" only next to a specialty
    software: tuple  # words for "software"
    team_lead: tuple  # ways to say "team lead"
    other_roles: tuple  # other job nouns, to recognise a job title


LANGUAGES = {
    "english": Language(
        code="en",
        careers=("careers", "career", "jobs", "join us", "join our team", "join the team",
                 "work with us", "work for us", "we're hiring", "we are hiring", "hiring",
                 "vacancies"),
        openings=("open positions", "open roles", "open jobs", "job openings", "openings",
                  "current openings", "view jobs", "see jobs", "all jobs", "search jobs",
                  "browse jobs", "see all positions", "view all positions", "view positions",
                  "vacancies", "opportunities"),
        slugs=("careers", "career", "jobs", "join-us", "join", "work-with-us", "vacancies",
               "open-positions", "openings", "positions", "hiring"),
        no_openings=("no open positions", "no open roles", "no openings", "no current openings",
                     "no job openings", "no jobs available", "no vacancies", "no open jobs",
                     "no positions available", "no available positions",
                     "don't have any open positions", "currently not hiring",
                     "not currently hiring"),
        not_found=("page not found", "not found", "404", "page doesn't exist",
                   "page does not exist", "page can't be found"),
        next_page=("next", "next page"),
        load_more=("load more", "show more", "view more", "see more", "more jobs"),
        apply=("apply", "apply now", "apply here", "learn more", "read more", "view job",
               "view position", "view details", "details", "more", "see more", "view", "share",
               "more info", "see details", "job details", "view role", "see job"),
        developer=("developer", "programmer", "swe", "sde", "coder"),
        engineer=("engineer", "architect"),
        software=("software",),
        team_lead=("team lead", "team leader", "teamlead"),
        other_roles=("leader", "manager", "analyst", "designer", "scientist", "director", "specialist",
                     "lead", "head of", "consultant", "administrator", "recruiter", "accountant",
                     "representative", "coordinator", "technician", "researcher", "writer",
                     "intern", "tester", "executive", "assistant", "officer", "vp", "controller",
                     "associate", "student", "expert", "partner manager", "devops", "qa"),
    ),
    "hebrew": Language(
        code="he",
        careers=("קריירה", "דרושים", "משרות", "הצטרפו אלינו", "הצטרפות לצוות", "עבודה אצלנו",
                 "בואו לעבוד איתנו", "אנחנו מגייסים", "ג'ובים"),
        openings=("משרות פתוחות", "משרות פנויות", "לכל המשרות", "כל המשרות", "המשרות שלנו",
                  "משרות"),
        slugs=("קריירה", "דרושים", "משרות"),
        no_openings=("אין משרות פתוחות", "אין משרות פנויות", "אין כרגע משרות",
                     "לא נמצאו משרות"),
        not_found=("הדף לא נמצא", "העמוד לא נמצא", "דף לא נמצא", "עמוד לא נמצא"),
        next_page=("הבא", "לעמוד הבא", "העמוד הבא"),
        load_more=("טען עוד", "טענו עוד", "הצג עוד", "עוד משרות", "משרות נוספות"),
        apply=("הגש מועמדות", "הגשת מועמדות", "להגשת מועמדות", "הגישו מועמדות", "לפרטים",
               "לפרטים נוספים", "פרטים נוספים", "קרא עוד", "קראו עוד", "למשרה", "לצפייה במשרה",
               "שלח קורות חיים", "עוד"),
        developer=("מפתח", "מפתחת", "מפתחים", "מפתחי", "מתכנת", "מתכנתת", "מתכנתים",
                   "תוכניתן", "תוכניתנית", "תכניתן"),
        engineer=("מהנדס", "מהנדסת", "מהנדסים", "ארכיטקט", "ארכיטקטית"),
        software=("תוכנה", "תכנה"),
        team_lead=("ראש צוות", "ראשת צוות", "ראש/ת צוות", "ר\"צ", "ראש קבוצה"),
        other_roles=("ראש/ת צוות", "מנהל", "מנהלת", "אנליסט", "אנליסטית", "מעצב", "מעצבת", "ראש צוות",
                     "ראשת צוות", "מומחה", "מומחית", "יועץ", "יועצת", "טכנאי", "טכנאית",
                     "נציג", "נציגה", "נציגת", "רכז", "רכזת", "בודק", "בודקת", "מיישם",
                     "מיישמת", "סטודנט", "סטודנטית", "חוקר", "חוקרת", "איש", "אשת"),
    ),
    "german": Language(
        code="de",
        careers=("karriere", "jobs", "stellenangebote", "arbeiten bei uns", "wir stellen ein",
                 "werde teil des teams", "mitarbeiter gesucht"),
        openings=("offene stellen", "offene positionen", "stellenangebote", "alle jobs",
                  "aktuelle stellen", "zu den stellen", "stellenausschreibungen"),
        slugs=("karriere", "stellenangebote", "offene-stellen", "stellen"),
        no_openings=("keine offenen stellen", "keine offenen positionen",
                     "keine stellenangebote", "keine freien stellen"),
        not_found=("seite nicht gefunden", "nicht gefunden"),
        next_page=("weiter", "nächste", "nächste seite"),
        load_more=("mehr laden", "mehr anzeigen", "weitere stellen", "weitere jobs"),
        apply=("jetzt bewerben", "bewerben", "mehr erfahren", "zur stelle", "details", "mehr",
               "weiterlesen", "zum job"),
        developer=("*entwickler", "*entwicklerin", "programmierer", "programmiererin"),
        engineer=("*ingenieur", "*ingenieurin", "*architekt", "*architektin"),
        software=("software", "softwareingenieur", "softwareingenieurin", "softwarearchitekt",
                  "softwarearchitektin"),
        team_lead=("*teamleiter", "*teamleiterin", "teamlead", "team lead", "teamleitung"),
        other_roles=("teamleitung", "*manager", "*managerin", "*leiter", "*leiterin", "*berater", "*beraterin",
                     "*analyst", "*analystin", "*designer", "*designerin", "*spezialist",
                     "*spezialistin", "werkstudent", "werkstudentin", "praktikant",
                     "praktikantin", "*techniker", "*technikerin", "*administrator",
                     "sachbearbeiter", "sachbearbeiterin", "auszubildender", "teamlead"),
    ),
    "french": Language(
        code="fr",
        careers=("carrières", "carrière", "recrutement", "nous rejoindre", "rejoignez-nous",
                 "rejoindre l'équipe", "on recrute", "nous recrutons", "emplois",
                 "travailler chez nous"),
        openings=("offres d'emploi", "nos offres", "postes ouverts", "postes à pourvoir",
                  "voir les offres", "toutes les offres", "nos postes"),
        slugs=("carrieres", "carriere", "recrutement", "nous-rejoindre", "rejoignez-nous",
               "emplois", "emploi", "offres-emploi"),
        no_openings=("aucun poste ouvert", "aucune offre", "pas de poste ouvert",
                     "aucun poste disponible", "pas d'offre"),
        not_found=("page introuvable", "page non trouvée", "introuvable"),
        next_page=("suivant", "page suivante"),
        load_more=("voir plus", "afficher plus", "charger plus", "plus d'offres"),
        apply=("postuler", "en savoir plus", "voir l'offre", "lire la suite", "voir le poste",
               "détails", "voir plus"),
        developer=("développeur", "développeuse", "programmeur", "programmeuse"),
        engineer=("ingénieur", "ingénieure", "architecte"),
        software=("logiciel", "logiciels", "logicielle"),
        team_lead=("chef d'équipe", "cheffe d'équipe", "responsable d'équipe"),
        other_roles=("chef d'équipe", "cheffe d'équipe", "chef de projet", "cheffe de projet", "responsable", "directeur",
                     "directrice", "analyste", "consultant", "consultante", "technicien",
                     "technicienne", "chargé", "chargée", "stagiaire", "alternant", "alternante",
                     "commercial", "commerciale", "designer", "administrateur"),
    ),
    "spanish": Language(
        code="es",
        careers=("carreras", "empleo", "empleos", "trabaja con nosotros",
                 "trabajá con nosotros", "únete", "únete a nosotros", "únete al equipo",
                 "estamos contratando"),
        openings=("ofertas de empleo", "vacantes", "posiciones abiertas", "puestos disponibles",
                  "ver ofertas", "ver vacantes", "ofertas de trabajo"),
        slugs=("empleo", "empleos", "trabaja-con-nosotros", "unete", "carreras", "vacantes"),
        no_openings=("no hay vacantes", "no hay posiciones abiertas", "no hay ofertas",
                     "no tenemos vacantes"),
        not_found=("página no encontrada", "no encontrada"),
        next_page=("siguiente", "página siguiente"),
        load_more=("cargar más", "ver más", "mostrar más", "más ofertas"),
        apply=("aplicar", "solicitar", "postular", "más información", "ver oferta", "leer más",
               "ver detalles", "inscribirse", "ver más"),
        developer=("desarrollador", "desarrolladora", "programador", "programadora"),
        engineer=("ingeniero", "ingeniera", "arquitecto", "arquitecta"),
        software=("software",),
        team_lead=("jefe de equipo", "jefa de equipo", "líder de equipo"),
        other_roles=("líder", "gerente", "director", "directora", "analista", "consultor", "consultora",
                     "técnico", "técnica", "responsable", "jefe", "jefa", "diseñador",
                     "diseñadora", "becario", "becaria", "especialista", "administrador",
                     "administradora", "coordinador", "coordinadora"),
    ),
}

DEFAULT_JOB_TYPE = "software developer"

# Product and technology names are written the same way in every language.
SPECIALTIES = (
    "backend", "back end", "back-end", "frontend", "front end", "front-end", "full stack",
    "fullstack", "full-stack", "web", "mobile", "ios", "android", "embedded", "firmware",
    "devops", "platform", "infrastructure", "cloud", "data engineer", "machine learning", "ml",
    "ai", "deep learning", "computer vision", "algorithm", "algorithms", "java", "javascript",
    "typescript", "python", "c++", "c#", ".net", "node", "node.js", "nodejs", "react", "angular",
    "vue", "go", "golang", "rust", "ruby", "rails", "php", "scala", "kotlin", "swift", "kernel",
    "linux", "real time", "real-time", "rt", "big data", "site reliability", "game", "unity",
    "r&d",
)

# Titles that contain a developer word but are other jobs.
NOT_DEVELOPER = (
    "business developer", "developer relations", "developer advocate", "developer marketing",
    "developer evangelist", "sales engineer", "presales engineer", "pre-sales engineer",
    "support engineer", "customer engineer", "solutions engineer", "solution engineer", "sales",
    "recruiter", "technical writer", "real estate",
)


def normalize(text):
    """Lower-case, strip accents and unify spaces and quotes."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u05f3", "'")
    return " ".join(text.casefold().split())


@lru_cache(maxsize=None)
def _pattern(terms):
    # Longest first, so that alternatives never hide a longer phrase.
    parts = []
    for term in sorted(terms, key=len, reverse=True):
        compound = term.startswith("*")
        body = re.escape(normalize(term.lstrip("*")))
        parts.append((r"" if compound else r"(?<!\w)") + body + r"(?!\w)")
    return re.compile("|".join(parts) or r"(?!)")


def contains(text, terms):
    """True if any of the terms occurs in text as a whole word or phrase."""
    return bool(_pattern(tuple(terms)).search(normalize(text)))


def equals(text, terms):
    return normalize(text).strip(" .:!>→»›←<-") in {normalize(t) for t in terms}


def parse_languages(value):
    """Turn "english,hebrew" into Language objects, keeping the order."""
    names = [n.strip().lower() for n in value.split(",") if n.strip()]
    unknown = [n for n in names if n not in LANGUAGES]
    if unknown or not names:
        what = f"unknown language: {', '.join(unknown)}" if unknown else "no language given"
        raise ValueError(f"{what} (supported: {', '.join(LANGUAGES)})")
    return [LANGUAGES[n] for n in dict.fromkeys(names)]


def _canonical(text, languages):
    """Write equal terms one way: "Back-End Team Leader" becomes "backend team lead"."""
    text = _pattern(words(languages, "team_lead")).sub(" team lead ", normalize(text))
    text = re.sub(r"\b(back|front)[ -]end\b", r"\1end", text)
    return " ".join(re.sub(r"\bfull[ -]stack\b", "fullstack", text).replace("-", " ").split())


def words(languages, field):
    """All words of one field, over the given languages."""
    return tuple(dict.fromkeys(w for lang in languages for w in getattr(lang, field)))


def looks_like_job_title(title, languages):
    clean = normalize(title)
    if not 3 <= len(clean) <= 120 or len(clean.split()) > 14 or clean[-1] in "?!":
        return False
    nouns = sum((words(languages, f) for f in ("developer", "engineer", "other_roles")), ())
    return contains(clean, nouns)


class JobMatcher:
    """Decides whether a job title fits the requested job type."""

    def __init__(self, job_type, languages):
        self.job_type = job_type
        self.languages = languages
        self.developer = words(languages, "developer")
        self.engineer = words(languages, "engineer")
        self.software = words(languages, "software")
        everything = LANGUAGES.values()
        # The job type itself may be typed in any language.
        dev_words = words(everything, "developer") + words(everything, "engineer")
        soft_words = words(everything, "software")
        self.tokens = normalize(job_type).split()
        self.is_software = bool(self.tokens) and (
            contains(job_type, dev_words)
            and all(contains(t, dev_words + soft_words) for t in self.tokens)
            and (contains(job_type, soft_words)
                 or contains(job_type, words(everything, "developer")))
        )
        self.dev_words = dev_words

    def matches(self, title):
        if self.is_software:
            if contains(title, NOT_DEVELOPER):
                return False
            if contains(title, self.developer):
                return True
            return contains(title, self.engineer) and contains(
                title, self.software + SPECIALTIES)
        clean = _canonical(title, self.languages)
        wanted = _canonical(self.job_type, LANGUAGES.values()).split()
        return bool(wanted) and all(self._token_in(token, clean) for token in wanted)

    def _token_in(self, token, title):
        if contains(title, (token,)):
            return True
        # "backend developer" should also find "Backend Engineer".
        return contains(token, self.dev_words) and contains(title, self.developer + self.engineer)


class AnyJobMatcher:
    """Accepts a title that fits at least one of several job types."""

    def __init__(self, job_types, languages):
        self.matchers = [JobMatcher(job_type, languages) for job_type in job_types]

    def matches(self, title):
        return any(matcher.matches(title) for matcher in self.matchers)
