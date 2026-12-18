"""Extract and evaluate quote-grounded eligibility restrictions from posting text."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from ..tags import DEGREE_ORDER
from .demand import BULLET, _heading, _line_spans
from .requirement_scope import CLAUSE_BOUNDARY, EXAMPLE, PREFERRED

# --- Canonical academic majors & symmetric relatedness map ---

MAJOR_ALIASES = (
    ("computer_science", r"computer\s+sciences?|\b(?-i:CS)\b"),
    ("software_engineering", r"software\s+engineering"),
    ("computer_engineering", r"computer\s+engineering|\b(?-i:CE|ECE)\b"),
    ("electrical_engineering", r"electrical(?:\s*(?:and|&|-|/)\s*electronics?)?\s+engineering|electrical\s*-\s*electronics?|\b(?-i:EE)\b"),
    ("data_science", r"data\s+sciences?"),
    ("analytics", r"(?:business\s+|data\s+|healthcare\s+)?analytics"),
    ("statistics", r"statistics|biostatistics"),
    ("mathematics", r"(?:applied\s+)?math(?:ematics)?"),
    ("machine_learning", r"machine\s+learning"),
    ("artificial_intelligence", r"artificial\s+intelligence"),
    ("information_systems", r"(?:management\s+)?information\s+systems?|\b(?-i:MIS)\b"),
    ("information_technology", r"information\s+technology|\b(?-i:IT)\b"),
    ("cybersecurity", r"cyber\s*security|information\s+security"),
    ("informatics", r"informatics|computing"),
    ("robotics", r"robotics|mechatronics|automation"),
    ("embedded_systems", r"embedded\s+systems?"),
    ("telecommunications", r"telecommunications?"),
    ("physics", r"physics"),
    ("operations_research", r"operations?\s+research"),
    ("industrial_engineering", r"industrial\s+engineering"),
    ("mechanical_engineering", r"mechanical\s+engineering"),
    ("aerospace_engineering", r"aerospace\s+engineering"),
    ("biomedical_engineering", r"biomedical\s+engineering|bioengineering"),
    ("chemical_engineering", r"chemical\s+engineering"),
    ("chemistry", r"chemistry"),
    ("biology", r"biology|bioinformatics|computational\s+biology|(?:biological|life)\s+sciences?"),
    ("fintech", r"fintech|financial\s+technology"),
    ("finance", r"finance|financial\s+engineering"),
    ("economics", r"economics|econometrics"),
    ("accounting", r"accounting"),
    ("business", r"business(?:\s+administration)?|management|mba"),
    ("marketing", r"marketing"),
    ("supply_chain", r"supply\s+chain"),
    ("human_computer_interaction", r"human[- ]computer\s+interaction|\b(?-i:HCI)\b"),
    ("cognitive_science", r"cognitive\s+science|neuroscience"),
    ("psychology", r"psychology"),
    ("construction_management", r"construction\s+management"),
    ("data_engineering", r"data\s+engineering"),
    ("environmental_science", r"environmental\s+sciences?"),
    ("biochemistry", r"biochemistry"),
    ("engineering", r"engineering(?:\s+science)?"),
    ("technology", r"technology"),
    ("science", r"science"),
    ("quantitative", r"quantitative"),
    ("technical", r"technical"),
    ("history", r"\bhistory\b"),
    ("humanities", r"\b(?:english\s+literature|philosophy|political\s+science|sociology|anthropology|fine\s+arts|journalism|communications?)\b"),
    ("stem", r"STEM"),
)
MAJOR_PATTERN = re.compile(
    r"(?<!\w)(?:" + "|".join(f"(?P<{name}>{pat})" for name, pat in MAJOR_ALIASES) + r")(?!\w)",
    re.I,
)

# Tight field relatedness for closed major lists.
RELATED_FIELDS: dict[str, frozenset[str]] = {
    "computer_science": frozenset({
        "software_engineering", "computer_engineering", "data_science", "machine_learning",
        "artificial_intelligence", "informatics", "information_systems", "information_technology",
        "cybersecurity", "robotics", "embedded_systems", "mathematics", "statistics",
        "human_computer_interaction", "engineering", "stem",
    }),
    "software_engineering": frozenset({
        "computer_science", "computer_engineering", "informatics", "information_systems",
        "information_technology", "cybersecurity", "engineering", "stem",
    }),
    "computer_engineering": frozenset({
        "computer_science", "software_engineering", "electrical_engineering", "embedded_systems",
        "robotics", "telecommunications", "engineering", "stem",
    }),
    "electrical_engineering": frozenset({
        "computer_engineering", "embedded_systems", "robotics", "telecommunications",
        "physics", "engineering", "stem",
    }),
    "data_science": frozenset({
        "statistics", "mathematics", "computer_science", "analytics", "machine_learning",
        "artificial_intelligence", "information_systems", "informatics", "operations_research",
        "economics", "stem",
    }),
    "statistics": frozenset({
        "data_science", "mathematics", "analytics", "operations_research", "economics",
        "computer_science", "machine_learning", "stem",
    }),
    "mathematics": frozenset({
        "data_science", "statistics", "computer_science", "physics", "operations_research",
        "economics", "finance", "machine_learning", "stem",
    }),
    "machine_learning": frozenset({
        "computer_science", "data_science", "artificial_intelligence", "statistics",
        "mathematics", "robotics", "stem",
    }),
    "artificial_intelligence": frozenset({
        "computer_science", "data_science", "machine_learning", "statistics", "mathematics",
        "robotics", "cognitive_science", "stem",
    }),
    "finance": frozenset({"fintech", "economics", "accounting", "business", "mathematics", "statistics"}),
    "fintech": frozenset({"finance", "economics", "business"}),
    "economics": frozenset({"finance", "fintech", "statistics", "mathematics", "data_science", "analytics", "business"}),
    "business": frozenset({"finance", "economics", "accounting", "marketing", "analytics", "information_systems", "supply_chain"}),
    "analytics": frozenset({"data_science", "statistics", "business", "information_systems", "economics", "mathematics"}),
    "information_systems": frozenset({"computer_science", "software_engineering", "data_science", "analytics", "information_technology", "business", "cybersecurity"}),
    "cybersecurity": frozenset({"computer_science", "software_engineering", "information_systems", "information_technology", "computer_engineering", "stem"}),
    "robotics": frozenset({"computer_science", "computer_engineering", "electrical_engineering", "mechanical_engineering", "machine_learning", "embedded_systems", "engineering", "stem"}),
    "mechanical_engineering": frozenset({"robotics", "aerospace_engineering", "industrial_engineering", "engineering", "physics", "stem"}),
    "physics": frozenset({"mathematics", "electrical_engineering", "computer_science", "engineering", "stem"}),
}

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
SEASONS = {
    "winter": (1, 3),
    "spring": (3, 6),
    "summer": (6, 9),
    "fall": (9, 12),
    "autumn": (9, 12),
}
MONTH_PAT = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
SEASON_PAT = r"(?:Winter|Spring|Summer|Fall|Autumn)"
DATE_TOKEN = rf"(?:(?:{MONTH_PAT}|{SEASON_PAT})\s+20\d\d|20\d\d)"

RETURN_TO_SCHOOL = re.compile(
    r"\b(?:must\s+|required\s+to\s+|ability\s+to\s+|will\s+be\s+)?(?:return(?:ing)?\s+to\s+"
    r"(?:school|university|college|classes|a\s+degree\s+program|full[- ]time\s+stud(?:y|ies)|academic\s+studies)"
    r"[^.\n]{0,80}(?:after|following|at\s+the\s+end\s+of)\s+(?:the\s+|completing\s+the\s+)?(?:internship|program)"
    r"|enrolled\s+in\s+(?:school|university|college|a\s+degree\s+program)[^.\n]{0,60}"
    r"(?:for\s+at\s+least\s+one\s+(?:semester|quarter|term)\s+)?(?:after|following)\s+(?:the\s+)?(?:internship|program)"
    r"|return(?:ing)?\s+to\s+school\s+(?:the\s+)?(?:semester|quarter|term)\s+following\s+(?:the\s+)?(?:internship|position|program)"
    r"|graduating\s+after\s+(?:the\s+)?(?:summer\s+20\d\d\s+)?(?:internship|position|program))\b",
    re.I,
)
ENROLLED_DURING = re.compile(
    r"\b(?:actively|currently)\s+enrolled[^.\n]{0,120}\bduring\s+(?:the\s+)?(?:(?:summer|fall|spring|winter)\s+20\d\d\s+)?(?:internship|program)\b",
    re.I,
)
GPA_PATTERN = re.compile(
    r"(?:\b(?:minimum|min\.?|cumulative|overall)\s+G\.?P\.?A\.?\s*(?:of\s*)?(?:at\s+least\s*)?(?:>=?\s*)?(?P<v1>\d{2}(?:\.\d)?|\d(?:\.\d{1,2})?)"
    r"|\bG\.?P\.?A\.?\s*(?:of\s*)?(?:at\s+least\s*)?(?:>=?\s*)?(?P<v2>\d{2}(?:\.\d)?|\d(?:\.\d{1,2})?)\s*(?:/\s*(?P<scale>\d(?:\.\d)?|100))?\s*(?:or\s+(?:higher|above|greater|better)|\+)"
    r"|\b(?P<v3>\d\.\d{1,2})\+?\s*(?:minimum|min\.?|cumulative|overall)?\s*G\.?P\.?A\.?)\b",
    re.I,
)
US_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california",
    "CO": "colorado", "CT": "connecticut", "DE": "delaware", "FL": "florida", "GA": "georgia",
    "HI": "hawaii", "ID": "idaho", "IL": "illinois", "IN": "indiana", "IA": "iowa",
    "KS": "kansas", "KY": "kentucky", "LA": "louisiana", "ME": "maine", "MD": "maryland",
    "MA": "massachusetts", "MI": "michigan", "MN": "minnesota", "MS": "mississippi", "MO": "missouri",
    "MT": "montana", "NE": "nebraska", "NV": "nevada", "NH": "new hampshire", "NJ": "new jersey",
    "NM": "new mexico", "NY": "new york", "NC": "north carolina", "ND": "north dakota", "OH": "ohio",
    "OK": "oklahoma", "OR": "oregon", "PA": "pennsylvania", "RI": "rhode island", "SC": "south carolina",
    "SD": "south dakota", "TN": "tennessee", "TX": "texas", "UT": "utah", "VT": "vermont",
    "VA": "virginia", "WA": "washington", "WV": "west virginia", "WI": "wisconsin", "WY": "wyoming",
    "DC": "district of columbia",
}
STATE_NAME_TO_CODE = {name: code for code, name in US_STATES.items()}
STATE_CODES_SET = frozenset(US_STATES)

COUNTRY_ALIASES = (
    ("US", r"United\s+States|(?-i:USA?)\b"),
    ("CA", r"Canada|Toronto|Vancouver|Montreal|Ottawa|Waterloo,\s*ON|Ontario"),
    ("GB", r"United\s+Kingdom|(?-i:UK)\b|London|Edinburgh|Manchester|Cambridge,\s*UK"),
    ("FR", r"France|Paris|Lille|Lyon"),
    ("DE", r"Germany|Berlin|Munich|Stuttgart|Frankfurt|Hamburg"),
    ("VN", r"Vietnam|Ho\s+Chi\s+Minh|Hanoi"),
    ("SG", r"Singapore"),
    ("IN", r"India|Bengaluru|Bangalore|Hyderabad|Mumbai|Pune"),
    ("IL", r"Israel|Tel\s+Aviv|Haifa"),
    ("PL", r"Poland|Warsaw|Krakow|Wroclaw"),
    ("NL", r"Netherlands|Amsterdam|Eindhoven|Enkhuizen"),
    ("IT", r"Italy|Milan|Milano|Rome|Roma"),
    ("BY", r"Belarus|Minsk"),
    ("MY", r"Malaysia|Penang|Kuala\s+Lumpur"),
    ("IE", r"Ireland|Dublin"),
    ("ES", r"Spain|Madrid|Barcelona"),
    ("CH", r"Switzerland|Zurich|Geneva"),
    ("SE", r"Sweden|Stockholm"),
    ("JP", r"Japan|Tokyo"),
    ("AU", r"Australia|Sydney|Melbourne"),
    ("KR", r"South\s+Korea|Seoul"),
    ("HK", r"Hong\s+Kong"),
    ("AT", r"Austria|Vienna|Linz"),
    ("BR", r"Brazil|S[aã]o\s+Paulo"),
    ("CO", r"Colombia|Bogot[aá]|Medell[ií]n"),
    ("MX", r"Mexico|Guadalajara|Monterrey"),
    ("PH", r"Philippines|Manila|Makati"),
    ("PT", r"Portugal|Lisbon|Braga|Porto"),
    ("TW", r"Taiwan|Taipei"),
    ("CZ", r"Czechia|Czech\s+Republic|Prague"),
    ("CN", r"China|Beijing|Shanghai|Shenzhen"),
)
COUNTRY_NAME_MAP = {
    "us": "US", "usa": "US", "united states": "US", "united states of america": "US",
    "ca": "CA", "canada": "CA", "uk": "GB", "gb": "GB", "united kingdom": "GB",
    "fr": "FR", "france": "FR", "de": "DE", "germany": "DE", "vn": "VN", "vietnam": "VN",
    "sg": "SG", "singapore": "SG", "in": "IN", "india": "IN", "il": "IL", "israel": "IL",
    "pl": "PL", "poland": "PL", "nl": "NL", "netherlands": "NL", "it": "IT", "italy": "IT",
    "by": "BY", "belarus": "BY", "my": "MY", "malaysia": "MY", "ie": "IE", "ireland": "IE",
    "es": "ES", "spain": "ES", "ch": "CH", "switzerland": "CH", "se": "SE", "sweden": "SE",
    "jp": "JP", "japan": "JP", "au": "AU", "australia": "AU", "kr": "KR", "south korea": "KR",
    "cn": "CN", "china": "CN", "hk": "HK", "hong kong": "HK",
    "at": "AT", "austria": "AT", "br": "BR", "brazil": "BR",
    "co": "CO", "colombia": "CO", "mx": "MX", "mexico": "MX",
    "ph": "PH", "philippines": "PH", "pt": "PT", "portugal": "PT",
    "tw": "TW", "taiwan": "TW", "cz": "CZ", "czechia": "CZ",
}
def _parse_date_token(token: str) -> tuple[int, int] | None:
    """Parse a date token into (min_ym_int, max_ym_int) where ym_int = year * 12 + month."""
    parts = token.strip().split()
    if len(parts) == 1 and parts[0].isdigit():
        y = int(parts[0])
        return y * 12 + 1, y * 12 + 12
    if len(parts) == 2 and parts[1].isdigit():
        label, y = parts[0].lower(), int(parts[1])
        if label in MONTHS:
            m = MONTHS[label]
            return y * 12 + m, y * 12 + m
        if label in SEASONS:
            m1, m2 = SEASONS[label]
            return y * 12 + m1, y * 12 + m2
    return None



# Category memberships are deliberately small and reflect common degree
# classifications, not an employer's definition of "related".
CATEGORY_MEMBERS = {
    "technology": frozenset({
        "computer_science", "software_engineering", "computer_engineering", "data_science",
        "data_engineering", "machine_learning", "artificial_intelligence", "informatics",
        "information_systems", "information_technology", "cybersecurity", "robotics",
        "embedded_systems", "telecommunications",
    }),
    "engineering": frozenset({
        "engineering", "software_engineering", "computer_engineering", "electrical_engineering",
        "industrial_engineering", "mechanical_engineering", "aerospace_engineering",
        "biomedical_engineering", "chemical_engineering", "data_engineering", "robotics",
    }),
    "science": frozenset({
        "science", "physics", "chemistry", "biology", "biochemistry", "environmental_science",
    }),
    "mathematics": frozenset({"mathematics", "statistics", "operations_research"}),
    "business": frozenset({
        "business", "finance", "fintech", "accounting", "marketing", "supply_chain", "economics",
    }),
}
CATEGORY_MEMBERS["stem"] = frozenset().union(*(
    CATEGORY_MEMBERS[field] for field in ("technology", "engineering", "science", "mathematics")
))
CATEGORY_MEMBERS["technical"] = CATEGORY_MEMBERS["technology"] | CATEGORY_MEMBERS["engineering"]
CATEGORY_MEMBERS["quantitative"] = CATEGORY_MEMBERS["stem"] | {"analytics", "economics", "finance"}

DEGREE_PATTERN = re.compile(
    r"(?<!\w)(?:(?P<phd>ph\.?\s*d\.?|doctor(?:al|ate))"
    r"|(?P<masters>master(?:['’]?s)?|(?-i:M\.?S\.?C?\.?|MBA|MTech)|m\.\s*sc\.)"
    r"|(?P<bachelors>bachelor(?:['’]?s)?|undergrad(?:uate)?s?|4[- ]year\s+degree|(?-i:B\.?S\.?C?\.?|B\.?A\.?))"
    r"|(?P<graduate>post[- ]?graduate|graduate[- ]level|graduate\s+(?:students?|programs?|curriculum|degrees?|school)))"
    r"(?!\w)", re.I,
)
DEGREE_CUE = re.compile(
    r"\b(?:pursu(?:ing|it\s+of)|enroll(?:ed|ment)|obtain(?:ing)?|working\s+toward|working\s+on|"
    r"completing|studying|student(?:s)?\b|candidat(?:e|es)\s+(?:in|for)|"
    r"degree(?:\s+(?:level|program))?\b|(?:last|final)\s+year|graduate[- ]level|graduate\s+school|required|mandatory|"
    r"education\s*:|school\s+year\s*:|education\s+level\s*:|minimum|requires?|qualifications?)\b", re.I,
)
DEGREE_CONSIDERATION = re.compile(
    r"\b(?P<exceptional>(?:exceptional|strong|selected|qualified|advanced)\s+)?"
    r"(?P<level>(?:undergrad(?:uate)?s?|bachelor(?:['’]?s)?|master(?:['’]?s)?|doctoral|ph\.?d\.?)"
    r"(?:\s+(?:degree\s+)?(?:students?|candidates?|applicants?))?)"
    r"(?P<condition>\s+(?:with|who|if|provided|having)\b[^().;\n]{0,110}?)?\s+"
    r"(?P<route>(?:may|will|might|could|can)\s+(?:also\s+)?(?:be\s+(?:considered|accepted|admitted)|apply|qualify)"
    r"|(?:are|is)\s+(?:also\s+)?(?:welcome(?:\s+to\s+apply)?|eligible))\b",
    re.I,
)
UNIVERSITY_YEAR_ROUTE = re.compile(
    r"\b(?:(?:first|second|third|fourth|[1-4](?:st|nd|rd|th))[- ]year\s+of\s+(?:a\s+)?"
    r"(?:university|college)|(?:university|college)\s+(?:coursework|studies)\b[^.\n]{0,30}"
    r"\b(?:year|years)\b)", re.I,
)
DEGREE_STUDENT = re.compile(
    r"^(?:\W|\b(?:must|be|a|an|current(?:ly)?|enrolled|pursuing|actively|academic|candidate|"
    r"successful|applicants?|students?|undergraduate|in|further|education|required|obtaining|towards?)\b)*$", re.I,
)
OPEN_ALTERNATIVE = re.compile(
    r"\bor\s+(?:(?:have|demonstrate|possess|offer|bring)\s+)?(?:an?\s+)?"
    r"(?:equivalent|comparable|commensurate|substantial|related\s+experience|relevant\s+experience|"
    r"work\s+experience|professional\s+experience|another|otherwise|(?:be|being)\s+eligible)"
    r"|\bequivalent\s+combination\s+of\s+(?:education|experience)\b", re.I,
)
OPEN_MAJOR = re.compile(
    r"\b(?:all|any|other|different|additional)\s+(?:academic\s+)?(?:majors?|disciplines?|"
    r"fields(?:\s+of\s+study)?)\b[^.\n]{0,75}\b(?:considered|accepted|welcome|eligible|apply|qualify)"
    r"|\bopen\s+to\s+(?:all|any|other)\s+(?:majors?|fields|disciplines)\b", re.I,
)
OPEN_CREDENTIALS = re.compile(
    r"\b(?:not\s+just\s+credentials|even\s+if\s+you\s+(?:do(?:n't|\s+not)\s+meet|"
    r"don't\s+match)|don['’]t\s+meet\s+(?:all|every)\s+(?:of\s+)?(?:the\s+)?(?:requirements|qualifications))\b",
    re.I,
)
MAJOR_CUE = re.compile(
    r"\b(?:(?:degree\s+program|degrees?|deg\.?|majors?|program|students?|studying|speciali[sz](?:e|ing|ation))\s+"
    r"(?:level\s+)?in|major\s*:|majoring\s+in|(?:qualifying\s+)?education\s+(?:should\s+be|must\s+be)\s+in|"
    r"(?:deg\.?|toward(?:s)?)\s+(?:in\s+)?|(?:M\.?S\.?|Ph\.?D\.?)\s+in)\s+", re.I,
)
MAJOR_TAIL = re.compile(
    r"\b(?:with\s+(?:at\s+least|a\s+minimum|\d|strong|excellent|a\s+GPA|experience)|"
    r"by\s+(?:spring|summer|winter|fall|autumn|20\d\d)|(?:and|or)\s+(?:be|have|demonstrate|possess)\b|"
    r"to\s+join\b|including\s+but\s+not\s+limited\s+to)\b", re.I,
)
RELATED_MAJOR = re.compile(
    r"\b(?:related|similar|equivalent|comparable|other\s+relevant)\s+(?:(?:academic|technical|quantitative|"
    r"degree|field\s+of\s+study)\s+)?(?:fields?|majors?|disciplines?|areas?|degrees?|programs?)\b"
    r"|\bor\s+(?:(?:something|anything|another)\s+|closely\s+|a\s+)?(?:related|similar|equivalent)\b", re.I,
)
EXPLICIT_MAJOR = re.compile(r"\bonly\b|\b(?:exactly|limited to|exclusively)\b", re.I)

ADDITIONAL_ENROLLMENT = re.compile(
    r"\b(?:must|required\s+to|need\s+to)\s+(?:be\s+)?(?:currently\s+)?"
    r"enrolled\b[^.\n]{0,180}\b(?:full[- ]time|part[- ]time|during|through|after|fall|summer|spring|winter)\b"
    r"|\b(?:expected|required|must)\s+to\s+continue\s+(?:enrollment|studies)\b"
    r"|\b(?:intend|intent|intention|plan|planning)\s+to\s+return\s+to\s+school\b", re.I,
)
STANDING_PATTERN = re.compile(
    r"\b(?:(?P<freshman>freshm[ae]n|first[- ]year)|(?P<sophomore>sophomores?|second[- ]year)|"
    r"(?P<junior>juniors?|third[- ]year)|(?P<senior>seniors?|fourth[- ]year)\b)", re.I,
)
STANDING_CUE = re.compile(
    r"\b(?:rising|entering\s+(?:(?:their|your|the)\s+)?(?:final|first|second|third|fourth)|school\s+year\s*:|class\s+standing\s*:|"
    r"(?:freshm[ae]n|sophomores?|juniors?|seniors?)\s+(?:college\s+)?(?:undergraduate\s+)?students?|"
    r"must\s+be\s+(?:(?:a|an)\s+)?(?:(?:college|undergraduate)\s+)?(?:freshm[ae]n|sophomores?|juniors?|seniors?))\b",
    re.I,
)
STANDING_YEARS_LEFT = {"freshman": 4, "sophomore": 3, "junior": 2, "senior": 1}
TERMS = re.compile(rf"\b(?P<season>{SEASON_PAT})[\s_]+(?P<year>20\d\d)\b", re.I)
TERM_DATES = re.compile(
    rf"\b(?P<m1>{MONTH_PAT})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,\s*(?P<y1>20\d\d))?\s*"
    rf"(?:[-–—]|to|through|until)\s*(?:\w+day,?\s+)?(?P<m2>{MONTH_PAT})\s+\d{{1,2}}"
    rf"(?:st|nd|rd|th)?,?\s*(?P<y2>20\d\d)\b", re.I,
)
TERM_CONTEXT = re.compile(r"\b(?:internship|program|co[- ]?op|term)\b[^\n.!?]{0,70}\b(?:runs?|dates?|period|from)\b|(?:\b(?:dates?|term|period)(?:\s+(?:are|of))?\s*[:–—-])|\b(?:the\s+)?dates?\s+(?:are|run)\b", re.I)
GRAD_CUE = re.compile(
    r"\b(?:graduat(?:e|es|ing|ion)(?:\s+(?:date|year))?|class\s+of)\s*"
    r"(?:(?:on|in|of|is|should\s+be|must\s+be|and/or)\s+|[:–—-]\s*)?"
    r"(?=\b(?:by|before|after|between|from|no|on|in|not|around|expected|must|should)\b|"
    rf"{DATE_TOKEN})", re.I,
)
DATE_RE = re.compile(rf"\b{DATE_TOKEN}\b", re.I)
SHARED_DATE_YEAR = re.compile(
    rf"\b(?P<first>{MONTH_PAT}|{SEASON_PAT})(?P<join>\s*/\s*|\s+or\s+|\s+and\s+)"
    rf"(?P<second>{MONTH_PAT}|{SEASON_PAT})\s+(?P<year>20\d\d)\b", re.I,
)
GRAD_PROHIBITED = re.compile(r"\b(?:must|should)\s+not\s+(?:be\s+)?graduat(?:e|ing)|\bnot\s+graduating\b", re.I)

EXPERIENCE_YEARS = re.compile(
    r"\b(?P<years>[0-9]{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?:\s*[-–]\s*\d+)?\s*\+?\s*(?:years?)\s*(?:['’]\s*)?(?:of\s+)?"
    r"(?:(?:full[- ]time|professional|post[- ]graduate|relevant|related|prior|previous|industry|"
    r"work|employment|commercial)\s+){0,4}(?:[\w-]+\s+){0,4}?experience\b", re.I,
)
FULLTIME_YEARS = re.compile(r"\b(?:full[- ]time|professional|post[- ]graduate|industry|work|employment|commercial)\b", re.I)

VISA_CLASS = re.compile(r"\b(?:H[- ]?1B|F[- ]?1|J[- ]?1|O[- ]?1|L[- ]?1|E[- ]?3|TN\s+visa|"
                       r"OPT|CPT|STEM\s+extension|(?:this|certain|some)\s+(?:visa|immigration)\s+(?:types?|categories))\b", re.I)
SPONSORSHIP = re.compile(r"\b(?:sponsor(?:ing|s|ship)?|sponsored)\b", re.I)
SPONSORSHIP_ALLOWED = re.compile(
    r"\b(?:with\s+or\s+without\b[^.\n]{0,55}\bsponsorship|(?:sponsorship|visa\s+sponsorship)\s+"
    r"(?:is\s+|will\s+be\s+)?(?:offered|available|provided|supported)|"
    r"(?:offer|provide|will|can)\s+(?:visa\s+|immigration\s+)?sponsor(?:ship)?\b)", re.I,
)
SPONSORSHIP_DENIAL = re.compile(
    r"\b(?:(?:visa\s+|immigration\s+|employment\s+)?sponsorship\s*:\s*(?:not\s+available|unavailable|no)"
    r"(?=\s*(?:[.!?;]|$))"
    r"|(?:sponsorship(?:\s+for\s+[^.\n]{0,45})?\s+(?:(?:is|will\s+be|are)\s+)?)"
    r"not\s+(?:available|offered|provided|eligible|supported|considered)"
    r"|sponsorship\s+will\s+not\s+be\s+(?:provided|offered|considered|available)"
    r"|(?:unable|cannot|will\s+not|do(?:es)?\s+not)\s+(?:to\s+)?(?:provide\s+|offer\s+|support\s+)?"
    r"(?:visa\s+|immigration\s+)?sponsor(?:ship)?\b"
    r"|\b(?:is|are)\s+not\s+eligible\s+for[^.\n]{0,65}\bsponsorship"
    r"|\b(?:must|requires?|required|need(?:s)?\s+to|eligibility)\b[^.\n]{0,165}"
    r"\b(?:does\s+not|do\s+not)\s+require\s+(?:[\w-]+\s+){0,5}sponsorship"
    r"|\b(?:must|requires?|required|need(?:s)?\s+to|eligibility)\b[^.\n]{0,165}"
    r"\bwithout\s+(?:requiring\s+)?(?:[\w-]+\s+){0,10}sponsorship"
    r"|\bmust\s+not\s+require\s+(?:[\w-]+\s+){0,5}sponsorship"
    r"|\bineligible\s+for\s+(?:[\w-]+\s+){0,3}sponsorship"
    r"|\b(?:and|or)\s+not\s+(?:to\s+)?(?:require|need)\s+(?:[\w-]+\s+){0,5}sponsorship"
    r"|\brequire\s+(?:[\w-]+\s+){0,7}sponsorship[^.\n]{0,70}\bnot\s+eligible"
    r"|\b(?:no|without)\s+(?:visa\s+|immigration\s+)?sponsorship\b)", re.I,
)
CITIZEN_TOKEN = r"U\.?\s*S\.?\s+(?:citizens?(?:hip)?|nationals?|persons?)"
CITIZENSHIP = re.compile(
    rf"\b(?:(?:must\s+be(?:\s+performed\s+by)?|requires?|required\s+to\s+be|only\s+open\s+to|eligible\s+to\s+apply\s+are)\s+"
    rf"(?:(?:an?|current)\s+){{0,2}}(?:{CITIZEN_TOKEN})"
    rf"|(?:{CITIZEN_TOKEN})\s+(?:is\s+|are\s+)?(?:required|only|mandatory|must\b)"
    rf"|(?:only\s+{CITIZEN_TOKEN})\b"
    rf"|\b(?:citizenship|immigration\s+status\s+requirements?)\s*:\s*{CITIZEN_TOKEN})\b", re.I,
)
CITIZEN_OR_PR = re.compile(
    rf"\b(?:{CITIZEN_TOKEN})\s*(?:,\s*(?:or\s+)?|/|\s+or\s+)\s*(?:an?\s+)?"
    r"(?:(?:U\.?\s*S\.?|lawful)\s+){0,2}(?:permanent\s+residen(?:ts?|ce|cy)|green\s+card\s+holders?)\b", re.I,
)
PR_STATUS = re.compile(r"\b(?:permanent\s+residen(?:t(?:s|\s+status)?|ce)|green\s+card\s+holder)\b", re.I)
NOT_SUFFICIENT = re.compile(r"\b(?:not\s+(?:sufficient|accepted|eligible|qualif(?:ies|y|ying))|does\s+not\s+qualify)\b", re.I)
AUTH_ROUTE = re.compile(r"\bor\s+[^.;]{0,90}\b(?:authorization|authorized|visa|eligible|license)\b", re.I)
CLEARANCE = re.compile(
    r"\b(?:(?:(?:active|current|existing|government(?:[- ]issued)?|security|top\s+secret|secret|confidential|TS/SCI|DoD)\s+){1,5}clearance"
    r"|clearance\s+(?:status|eligibility|is\s+required|required))\b", re.I,
)

LANGUAGES = (
    "english", "french", "german", "spanish", "italian", "dutch", "portuguese",
    "japanese", "mandarin", "cantonese", "chinese", "korean", "polish",
    "swedish", "hebrew", "vietnamese", "arabic", "russian", "turkish", "hindi",
)
LANG_ALT = "|".join(LANGUAGES)
LANG_RE = re.compile(rf"\b(?:{LANG_ALT})\b", re.I)
FRENCH_LANGUAGE_NAMES = {
    "anglais": "english", "français": "french", "allemand": "german",
    "espagnol": "spanish", "italien": "italian", "néerlandais": "dutch",
}
FRENCH_LANGUAGE_REQUIREMENT = re.compile(
    r"\b(?:vous\s+devez\s+(?:parler|ma[iî]triser)|ma[iî]trise\s+(?:du|de\s+l['’]))\s*"
    r"(?P<language>" + "|".join(FRENCH_LANGUAGE_NAMES) + r")\b",
    re.I,
)
LANG_CUE = re.compile(
    r"\b(?:fluen(?:t|cy)|proficien(?:t|cy)|native|bilingual|strong\s+command|business[- ]level|"
    r"professional\s+(?:working\s+)?proficiency|written\s+and\s+spoken|"
    r"(?:must|need\s+to)\s+speak|(?:excellent|strong)\s+(?:written|spoken|oral|verbal))\b", re.I,
)

REMOTE_US = re.compile(
    r"\b(?:(?:fully\s+)?remote\s*(?:\(|[-–—,]|\s+in\s+(?:the\s+)?)?\s*(?:U\.?S\.?A?\.?|United\s+States)\b"
    r"|(?:U\.?S\.?A?\.?|United\s+States)\s*[-–—,]?\s*(?:fully\s+)?remote\b)", re.I,
)
REMOTE_GLOBAL = re.compile(
    r"\b(?:remote\s*[-–—,(]?\s*(?:global|worldwide|anywhere)|work\s+from\s+anywhere)\b", re.I,
)
REMOTE_OPEN = re.compile(r"\b(?:fully\s+remote|work\s+from\s+home|remote\s+(?:position|internship|role|option))\b", re.I)
REMOTE_RESTRICTED = re.compile(r"\bremote\b[^.\n]{0,55}\b(?:in|within|only|based|restricted|eligible)\b|\b(?:remoto|remota)\b[^.\n]{0,50}\bsolo\b", re.I)
ONSITE_CUE = re.compile(
    r"\b(?:on[- ]?site|hybrid|in[- ]?person|in[- ]?office)\s+(?:work\s+)?(?:in|at|from)\b"
    r"|\b(?:role|internship|position|co[- ]?op)\s+(?:is|will\s+be)\s+(?:located|based)\s+in\b"
    r"|\b(?:location|format|ubicaci[oó]n)\s*:\s*|\b(?:require[ds]?|must|expected\s+to|ability\s+to)\b[^.!?]{0,100}"
    r"\b(?:work|report|commute)\b[^.!?]{0,65}\b(?:in\s+person|on[- ]?site|hybrid|office)\b"
    r"|\b(?:work|working)\s+(?:on[- ]?site|in[- ]?person)\b", re.I,
)
RESIDENCY_CUE = re.compile(
    r"\b(?:already|currently)\s+(?:live|living|reside|residing|located|based)\b"
    r"|\b(?:must|required\s+to|have\s+to|need\s+to)\s+(?:currently\s+|already\s+)?"
    r"(?:live|reside|be\s+(?:a\s+(?:(?:legal|permanent|current)\s+)?[\w .-]{2,40}\s+residents?\b|located\b|based\b))"
    r"|\b(?:live|living|reside|residing)\s+in\b|\bwithin\s+(?:a\s+)?(?:commut(?:ing|able)|driving)\s+distance\b"
    r"|\b(?:legal|permanent|current)\s+[\w .-]{2,40}\s+residents?\b"
    r"|\b(?:residency|residence)\s+in\b", re.I,
)
# Interstate commuting is plausible near a border. Opposite parts of the
# country provide clear evidence of a mismatch without calculating a radius.
PACIFIC_STATES = frozenset({"CA", "OR", "WA"})
CENTRAL_AND_EASTERN_STATES = frozenset({
    "ND", "SD", "NE", "KS", "OK", "TX", "MN", "IA", "MO", "AR", "LA", "WI", "IL",
    "MS", "MI", "IN", "KY", "TN", "AL", "OH", "WV", "GA", "FL", "SC", "NC",
    "PA", "VA", "VT", "NY", "ME", "NH", "MA", "RI", "CT", "NJ", "DE", "MD", "DC",
})
WORK_AUTH_LOCATION = re.compile(r"\b(?:right|authori[sz]ation|authori[sz]ed)\s+to\s+work\b|\bwork\s+authori[sz]ation\b", re.I)
COUNTRY_RE = re.compile(r"(?<!\w)(?:" + "|".join(
    f"(?P<{code}>{pattern})" for code, pattern in COUNTRY_ALIASES
) + r")(?!\w)", re.I)
STATE_CODE = "|".join(US_STATES)
STATE_NAMES = "|".join(r"\s+".join(name.split()) for name in sorted(STATE_NAME_TO_CODE, key=len, reverse=True))
STATE_RE = re.compile(rf"(?i:\b(?:{STATE_NAMES})\b)|(?<=[,; /\t-])(?:{STATE_CODE})(?![A-Za-z])")
CITY_CODE = re.compile(
    rf"\b(?P<city>[A-Z][A-Za-z.'’-]*(?:[ \t]+[A-Z][A-Za-z.'’-]*){{0,3}})[,; \t-]+"
    rf"(?P<state>{STATE_CODE})(?=\s*(?:\d{{5}}\b|[/;),.~-]|$))",
)
CANADA_REGION = re.compile(r"\b(?:ON|QC|BC|AB|MB|NB|NL|NS|NT|NU|PE|SK|YT)(?=\s*(?:[/;),-]|$))")
LOCATION_COUNTRY_CODES = re.compile(
    r"(?<![\w])(?:US|USA|CA|GB|UK|FR|DE|VN|SG|IN|IL|PL|NL|IT|BY|MY|IE|ES|CH|SE|JP|AU|KR|CN|HK|"
    r"AT|BR|CO|MX|PH|PT|TW|CZ)(?![\w])", re.I,
)
LOCATION_NONEMPTY = re.compile(r"[a-z]", re.I)
CONDITIONAL = re.compile(
    r"\b(?:may|might|could|can)\s+(?:also\s+)?(?:require|be\s+(?:required|necessary|expected|considered))"
    r"|\b(?:some|certain|select|particular)\s+(?:roles?|positions?|tracks?|projects?|assignments?)\b"
    r"|\b(?:role|position|track|project|assignment)[- ]dependent\b"
    r"|\b(?:mainly|primarily|ideally|typically|generally)\s+(?:for|targeted\s+at|looking\s+for|expected|required)\b"
    r"|\b(?:targeting|aimed\s+at)\s+(?:an?\s+)?(?:[\w-]+\s+){0,3}(?:students?|graduates?|applicants?)\b"
    r"|\b(?:if|unless|depending\s+on|contingent\s+on|subject\s+to|where\s+(?:applicable|required))\b"
    r"|\b(?:for\s+this\s+specific\s+(?:role|position|project)|for\s+(?:the\s+)?[\w-]+\s+project)\b"
    r"|\bfor\s+(?:[\w-]+\s+){0,3}(?:students|applicants|candidates|interns)\s+(?:graduat\w+|with|who|in)\b"
    r"|\b(?:eligible|qualif(?:y|ies))\s+only\s+if\b", re.I,
)
WAIVED = re.compile(
    r"\b(?:not|never)\s+(?:strictly\s+)?(?:required|mandatory|necessary|needed|a\s+requirement)"
    r"|\b(?:do(?:es)?\s+not|don['’]t|doesn['’]t|need\s+not)\s+(?:need\s+to\s+|require\s+|have\s+to\s+)?"
    r"(?:be\s+|have\s+|hold\s+|possess\s+|return\s+|work\s+|live\s+|reside\s+|speak\s+|need\s+|require\s+)"
    r"|\bneed\s+not\b|\bno\s+(?:(?:prior|previous|minimum|active|professional|work)\s+){0,3}"
    r"(?:experience|clearance|degree|residency)\s+(?:is\s+)?(?:required|needed|necessary)\b", re.I,
)
# Scope breaks must preserve alternatives and negations of sufficiency.
CONTRAST = re.compile(
    r"(?<!\w)(?:,?\s+|\s*;\s*)(?:but|however|whereas|while|as\s+well\s+as|plus)\s*,?\s+"
    r"(?!not\s+(?:required|necessary|mandatory)\b)", re.I,
)
ASSERTION_JOIN = re.compile(
    r"(?:,\s*|\s+and\s+)(?=(?:(?:an?\s+|the\s+)?"
    rf"(?:{LANG_ALT})\s+(?:is|are)\s+|(?:must|requires?|you\s+must|applicants\s+must)\b))", re.I,
)
ABBREVIATION_END = re.compile(r"(?:\b[A-Z]|\bPh\.D|\bM\.Sc|\bB\.Sc|\bU\.S)", re.I)
CANDIDATE_CUE = re.compile(
    r"\b(?:must|requires?|required|mandatory|eligib(?:le|ility)|only|need\s+to|minimum|"
    r"currently\s+(?:enrolled|pursuing)|school\s+year|candidates?|applicants?)\b", re.I,
)
RESTRICTION_HEADING = re.compile(
    r"^(?:(?:minimum\s+)?education(?:\s+(?:and|&)\s+experience)?(?:\s+requirements?)?"
    r"|eligibility(?:\s+requirements?)?|(?:internship|program)\s+eligibility"
    r"|qualifications\s*(?:&|and)\s*experience|qualifications\s+you\s+must\s+have"
    r"|what\s+you(?:['’]ll|\s+will)?\s+need\s+to\s+have(?:\s+for\s+the\s+role)?"
    r"|(?:what|which)\s+(?:are\s+the\s+)?(?:requirements|qualifications)\s+(?:that\s+)?"
    r"(?:you\s+must\s+meet|must\s+you\s+meet)[?]?"
    r"|minimum\s+education\s+and\s+experience\s+requirements"
    r"|(?:required|minimum)\s*(?:\(all\s+projects\))"
    r"|(?:qualifications|requirements)\s+(?:we\s+)?(?:prefer|desire))\s*:?\s*$", re.I,
)
ROLE_SCOPE = re.compile(r"^(?:project|track|role|team)\s*:\s*", re.I)
SECTION_RESET = re.compile(
    r"^(?:please\s+note\b|security\s+clearance\b|all\s+(?:candidates|applicants)\s+must\b|"
    r"equal\s+opportunity\b|(?:general\s+)?compensation\b|application\s+deadline\b|"
    r"pay\s+range\b|job\s+duties\b|duration\b)", re.I,
)


@dataclass(frozen=True)
class Clause:
    text: str
    section: str

    @property
    def mode(self):
        # A section-level preference applies even when a bullet has its own
        # "minimum" phrasing. A waived requirement is not a gate.
        if self.section == "preferred":
            return "optional"
        main = re.sub(
            r"\([^()]+\s+(?:is|are|would\s+be)\s+(?:an?\s+)?"
            r"(?:plus|preferred|optional|desirable)\b[^()]*\)", "", self.text, flags=re.I,
        )
        if PREFERRED.search(main) or re.search(r"\b(?:highly\s+)?encouraged\s+to\s+apply\b", main, re.I):
            return "optional"
        if WAIVED.search(self.text) and not SPONSORSHIP_DENIAL.search(self.text):
            return "waived"
        if CONDITIONAL.search(self.text) or self.section == "role":
            return "conditional"
        return "affirmative"


HEADING_SMALL_WORDS = frozenset({"a", "an", "and", "at", "for", "in", "of", "on", "the", "to", "with", "&", "/", "-"})
RESTRICTION_WORDS = re.compile(
    r"\b(?:gpa|citizen|sponsor|clearance|resident|residency|located|relocat|graduat|major|degree|students?|"
    r"undergrad|bachelor|master|ph\.?d|rising|sophomore|junior|senior|freshm[ae]n|authori[sz]ed|visa|language|"
    r"fluen|years?|onsite|on-site|remote|hybrid|only|must|required?)", re.I,
)


def _neutral_heading(line):
    """A short title-case line that names a new topic ends the previous section."""
    words = line.rstrip(":").split()
    if not 3 <= len(words) <= 7 or re.search(r"[.!?;,]$", line) or RESTRICTION_WORDS.search(line):
        return False
    return all(word[0].isupper() or word.casefold() in HEADING_SMALL_WORDS for word in words)


def _scoped_clauses(text):
    section = ""
    for raw in _line_spans(text):
        line = BULLET.sub("", raw).strip()
        if not line:
            continue
        heading = _heading(line)
        if RESTRICTION_HEADING.fullmatch(line):
            section = "preferred" if re.search(r"\b(?:prefer|desire)\b", line, re.I) else "core"
            continue
        if ROLE_SCOPE.search(line) and len(line) <= 100 and ":" in line:
            section = "role"
            continue
        if heading:
            kind, name, remainder = heading
            if kind != "other" or name.casefold() not in {"location", "primary location"}:
                section = kind
                line = remainder
                if not line:
                    continue
            else:
                section = kind
        if SECTION_RESET.search(line) or not heading and _neutral_heading(line):
            section = ""
            if _neutral_heading(line):
                continue
        parts = [line] if re.search(r";\s*or\b", line, re.I) else CLAUSE_BOUNDARY.split(line)
        joined = []
        for part in parts:
            if joined and ABBREVIATION_END.fullmatch(joined[-1].split()[-1].rstrip(".")):
                joined[-1] += " " + part
            elif part:
                joined.append(part)
        for part in joined:
            if SECTION_RESET.search(part):
                section = ""
            # Conditions at the start govern all subparts. Degree alternatives
            # and language lists stay together, including across wrapped lines.
            parts = [part] if CONDITIONAL.search(part) or SPONSORSHIP.search(part) else CONTRAST.split(part)
            for piece in parts:
                for clause in ASSERTION_JOIN.split(piece):
                    if clause.strip():
                        yield Clause(clause.strip(), section)


def _rule(gate, clause, **value):
    return {"type": gate, "value": value, "quote": clause.text.strip()[:320],
            "authority": clause.mode}


def _degree_levels(text, *, contextual=True):
    levels = set()
    previous = None
    for match in DEGREE_PATTERN.finditer(text):
        if match.lastgroup == "graduate":
            levels.update({"masters", "phd"})
        else:
            levels.add(match.lastgroup)
        previous = match
    if levels == {"masters"} and re.search(r"\b(?:at\s+least|minimum\s+of\s+(?:an?\s+)?)\b", text, re.I):
        levels.add("phd")
    # "a bachelor's program or higher" accepts every level from the lowest named one.
    if levels and re.search(r"\b(?:or|and)\s+(?:higher|above|greater|more\s+advanced)\b", text, re.I):
        lowest = min(DEGREE_ORDER.index(level) for level in levels)
        levels.update(DEGREE_ORDER[lowest:])
    if contextual and previous and levels == {"phd", "masters"} and re.search(
        r"graduate[- ]level\s+(?:curriculum|program)\s+leading\s+to\s+(?:an?\s+)?ph", text, re.I
    ):
        levels.discard("masters")
    return [level for level in DEGREE_ORDER if level in levels]


PRENOMINAL_MAJOR = re.compile(
    r"\b(?:enrolled\s+in|completed|completing|pursuing|working\s+toward)\b[^.\n]{0,40}?"
    r"\b(?:an?\s+)?(?:(?:four|4)[- ]year\s+|accredited\s+|undergraduate\s+)*"
    r"(?P<subject>(?:[A-Z][\w&/-]*\s+){1,4}?)(?:degree|major)\b"
)


def _academic_subject(clause):
    text = clause.text
    cue = MAJOR_CUE.search(text)
    if not cue or not MAJOR_PATTERN.search(text[cue.end():]):
        # Employers also use "BS or MS degree [field]" without a preposition.
        cue = next((m for m in re.finditer(r"\b(?:degrees?|deg\.?)\s+(?!in\s+)", text, re.I)
                    if MAJOR_PATTERN.match(text, m.end()) and DEGREE_PATTERN.search(text[:m.start()])), None)
        if cue is None:
            named = PRENOMINAL_MAJOR.search(text)
            if named and MAJOR_PATTERN.search(named["subject"]):
                return named["subject"].strip()
            return None
    subject = MAJOR_TAIL.split(text[cue.end():], maxsplit=1)[0]
    # A hard exclusion must include a positively stated academic requirement.
    # Generic prose like "studying trends" in a duty is not a major gate.
    credible = clause.section == "core" or bool(
        DEGREE_PATTERN.search(text[:cue.end()]) or CANDIDATE_CUE.search(text)
        or re.search(r"\b(?:pursuing|enrolled|majoring|degree|rising)\b", text[:cue.end()], re.I)
    )
    return subject if credible else None


def _top_level_alternatives(text):
    """Split an explicit choice while keeping parenthesized qualifiers with their branch."""
    depth = 0
    start = 0
    branches = []
    for token in re.finditer(r"\b(?:and/)?or\b|[()]", text, re.I):
        word = token[0]
        if word == "(":
            depth += 1
        elif word == ")":
            depth = max(depth - 1, 0)
        elif depth == 0:
            branches.append(text[start:token.start()])
            start = token.end()
    return [*branches, text[start:]]


def _untyped_academic_route(text):
    branches = _top_level_alternatives(text)
    return len(branches) > 1 and any(
        not DEGREE_PATTERN.search(branch) and (
            UNIVERSITY_YEAR_ROUTE.search(branch) or re.search(
                r"\b(?:(?:enrolled|enrollment)\s+in|pursuing|pursuit\s+of|"
                r"studying|earning|(?:be\s+)?a\s+student\s+in)\s+(?:an?\s+|the\s+)?"
                r"(?!(?:and|or|with|after|before)\b)[\w-]+", branch, re.I,
            )
        ) for branch in branches
    )


def _extract_academic(clause):
    text = clause.text
    if clause.mode in {"optional", "waived"}:
        return []
    result = []
    options = list(DEGREE_CONSIDERATION.finditer(text))
    degree_text = DEGREE_CONSIDERATION.sub("", text)
    for option in options:
        levels = _degree_levels(option["level"])
        candidate = Clause(option[0], clause.section)
        item = _rule("degree", candidate, allowed=levels, option_only=True)
        if clause.mode == "conditional":
            item["authority"] = "conditional"
            item["quote"] = text[:320]
        elif option["exceptional"] or option["condition"] or "considered" in option["route"].casefold():
            item["authority"] = "conditional"
        result.append(item)
    degree_hits = list(DEGREE_PATTERN.finditer(degree_text))
    cue = DEGREE_CUE.search(degree_text)
    degree_context = not re.search(
        r"\b(?:degree\s+candidacy|hourly\s+(?:pay|wage)|salary\b|compensation|graduate[- ]level\s+coursework)\b",
        text, re.I,
    )
    if degree_hits and cue and degree_context:
        first = degree_hits[0]
        head = degree_text[:first.start()]
        # Coursework, salary levels and staff biographies contain degree
        # words without making them requirements for applicants.
        candidate = (
            clause.section == "core" or CANDIDATE_CUE.search(head)
            or DEGREE_STUDENT.fullmatch(head)
            or re.search(
                r"\b(?:pursu(?:ing|it\s+of)|seek(?:ing|s)|working\s+toward|obtain(?:ing)?|"
                r"enroll(?:ed|ment)|completing|final\s+year|last\s+year|education\s*:|"
                r"school\s+year\s*:|hold(?:ing)?|(?:education|degree)\s+level)\b", head, re.I,
            )
        )
        if candidate and not (
            EXAMPLE.search(head) or re.search(r"\b(?:mentor|colleagues?|coworkers?|report\s+to|"
                                             r"high[- ]school|secondary\s+school)\b", head, re.I)
        ):
            # Include degree choices before the field or elsewhere as
            # explicit routes, but exclude e.g. unrelated named staff.
            exam = EXAMPLE.search(degree_text)
            degree_head = degree_text[:exam.start()] if exam else degree_text
            main = _rule("degree", Clause(degree_text, clause.section),
                         allowed=_degree_levels(degree_head), alternative=bool(
                OPEN_ALTERNATIVE.search(degree_text) or _untyped_academic_route(degree_text) or re.search(
                    r"\b(?:or\s+be\s+a\s+recent\s+graduate|or\s+other\s+qualifications)\b", degree_text, re.I
                )
            ))
            main["quote"] = text[:320]
            result.append(main)
    subject = _academic_subject(clause)
    if subject:
        examples = EXAMPLE.search(subject)
        head = subject[:examples.start()] if examples else subject
        fields = list(dict.fromkeys(m.lastgroup for m in MAJOR_PATTERN.finditer(subject)))
        if fields:
            strict = bool(EXPLICIT_MAJOR.search(head))
            category = re.search(r"\b(?:fields?|disciplines?|areas?|majors?|degrees?)\b", head, re.I)
            generic = {"stem", "quantitative", "technical", "technology"}
            if category:
                generic |= CATEGORY_MEMBERS.keys()
            categories = [m.lastgroup for m in MAJOR_PATTERN.finditer(head) if m.lastgroup in generic]
            categories = list(dict.fromkeys(categories))
            result.append(_rule(
                "major", clause, fields=fields, categories=categories, strict=strict,
                alternative=bool(OPEN_ALTERNATIVE.search(text) or OPEN_MAJOR.search(text)),
                related=bool(RELATED_MAJOR.search(head) or (examples and not categories)),
            ))
    return result


def _term_window(posting, text):
    for line in text.splitlines():
        dates = TERM_DATES.search(line)
        if dates and TERM_CONTEXT.search(line[:dates.start()]):
            m1, m2 = MONTHS[dates["m1"].lower()], MONTHS[dates["m2"].lower()]
            y2 = int(dates["y2"])
            y1 = int(dates["y1"]) if dates["y1"] else y2 - (m1 > m2)
            return y1 * 12 + m1, y2 * 12 + m2, True
    tag = (posting.get("tags") or {}).get("term", {}).get("v")
    for source in (posting.get("title"), tag, text[:700]):
        if not isinstance(source, str):
            continue
        season = TERMS.search(source)
        if season:
            m1, m2 = SEASONS[season["season"].lower()]
            return int(season["year"]) * 12 + m1, int(season["year"]) * 12 + m2, False
    return None


FALL_RETURN = re.compile(
    r"\breturn(?:ing)?\s+to\b[^.\n]{0,90}?\b(?:in|for|by)\s+(?:the\s+)?fall"
    r"(?:\s+(?:semester|term|quarter))?(?:\s+(?:of\s+)?(?P<year>20\d\d))?\b", re.I,
)


def _fall_year(match, term, posting):
    """The fall term a student must return for, from the text, the internship dates or the posting date."""
    if match["year"]:
        return int(match["year"])
    if term:
        end_year, end_month = (term[1] - 1) // 12, (term[1] - 1) % 12 + 1
        return end_year if end_month <= 9 else end_year + 1
    stamp = (posting or {}).get("ats_published_at") or (posting or {}).get("first_seen_at") or ""
    found = re.match(r"(20\d\d)-(\d\d)", str(stamp))
    if not found:
        return None
    year, month = int(found[1]), int(found[2])
    return year + 1 if month >= 8 else year


def _extract_dates(clause, term, posting=None):
    text = clause.text
    result = []
    grad = GRAD_CUE.search(text)
    grad_dates = []
    if grad:
        tail = SHARED_DATE_YEAR.sub(r"\g<first> \g<year>\g<join>\g<second> \g<year>", text[grad.end():])
        # One date clause must not borrow dates from independent assertions.
        tail = re.split(r"\s+(?:and|or)\s+(?=(?:be|have|must|currently|able)\b)", tail, maxsplit=1, flags=re.I)[0]
        for item in DATE_RE.finditer(tail):
            dates = _parse_date_token(item[0])
            if dates:
                grad_dates.append((item, dates))
        if grad_dates:
            windows = []
            first_match, (lo, hi) = grad_dates[0]
            prefix = tail[:first_match.start()].strip().lower()
            if len(grad_dates) == 2:
                second_match, (lo2, hi2) = grad_dates[1]
                between = tail[first_match.end():second_match.start()].strip().lower()
                if re.fullmatch(r"(?:[–—-]|to|through|until)", between) or re.search(r"\bbetween\s*$", prefix):
                    windows = [(lo, hi2)]
                elif "after" in prefix and "before" in between and re.search(r"\band\b", between):
                    windows = [(lo if "or after" in prefix else hi + 1, lo2 - 1)]
            if not windows:
                if len(grad_dates) > 1:
                    windows = [dates for _, dates in grad_dates]
                else:
                    suffix = tail[first_match.end():].strip()
                    if re.search(r"\b(?:no earlier than|in or after|on or after)\s*$", prefix) or re.match(r"or\s+(?:later|beyond|after)\b", suffix, re.I):
                        windows = [(lo, None)]
                    elif re.search(r"\bafter\s*$", prefix):
                        windows = [(hi + 1, None)]
                    elif re.search(r"\b(?:by|no later than)\s*$", prefix):
                        windows = [(None, hi)]
                    elif re.search(r"\bbefore\s*$", prefix):
                        windows = [(None, lo - 1)]
                    else:
                        windows = [(lo, hi)]
            # "Winter 2027" can refer to early 2027 or December 2027.
            # Preserve both interpretations for a named date, rather than
            # treating everything between them as that graduation season.
            for item, (start, end) in grad_dates:
                if item[0].casefold().startswith("winter ") and (start, end) in windows:
                    december = ((start - 1) // 12) * 12 + 12
                    windows.append((december, december))
            result.append(_rule("grad_window", clause, windows=windows, prohibited=bool(GRAD_PROHIBITED.search(text)),
                                alternative=bool(OPEN_ALTERNATIVE.search(text))))
    fall = FALL_RETURN.search(text)
    if fall:
        result.append(_rule(
            "enrollment", clause, term=term, return_after=True, recent_graduate=False,
            alternative=bool(OPEN_ALTERNATIVE.search(text)), fall_year=_fall_year(fall, term, posting),
        ))
    elif RETURN_TO_SCHOOL.search(text) or ENROLLED_DURING.search(text):
        result.append(_rule(
            "enrollment", clause, term=term, return_after=bool(RETURN_TO_SCHOOL.search(text)),
            recent_graduate=bool(re.search(r"\bor\s+(?:be\s+)?(?:an?\s+)?recent(?:ly\s+graduated|\s+graduates?)\b", text, re.I)),
            alternative=bool(OPEN_ALTERNATIVE.search(text)),
        ))
    elif ADDITIONAL_ENROLLMENT.search(text):
        result.append(_rule("enrollment", clause, term=None, return_after=False,
                            recent_graduate=False, alternative=False))
    if STANDING_CUE.search(text) and not re.search(r"\b(?:senior|junior)\s+(?:engineers?|developers?|researchers?|managers?|roles?)\b", text, re.I):
        standing = list(dict.fromkeys(m.lastgroup for m in STANDING_PATTERN.finditer(text)))
        if not standing and re.search(r"\bentering\s+(?:(?:their|your|the)\s+)?final\s+year\b", text, re.I):
            standing = ["senior"]
        if standing:
            result.append(_rule("year_in_school", clause, standing=standing, term=term,
                                alternative=bool(DEGREE_PATTERN.search(text) and re.search(r"\bor\b", text, re.I)
                                                 and not re.search(r"\bgraduating\b", text, re.I))))
    return result


def _normalize_country(value):
    if not isinstance(value, str) or not value.strip():
        return None
    key = " ".join(value.lower().split())
    return COUNTRY_NAME_MAP.get(key, key.upper() if len(key) == 2 else None)


def _normalize_state(value):
    if not isinstance(value, str) or not value.strip():
        return None
    key = " ".join(value.lower().split())
    return key.upper() if key.upper() in STATE_CODES_SET else STATE_NAME_TO_CODE.get(key)


WORLD_CITIES = json.loads((Path(__file__).parent / "data" / "world_cities.json").read_text(encoding="utf-8"))
STATE_PREFIX_CITY = re.compile(r"(?P<state>[A-Za-z]{2})\s*-\s*(?P<city>[A-Za-z][\w .'’-]*)")


def _city_key(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return " ".join(value.replace(".", "").split())


def _place(text, *, field=False, geography_hint=""):
    """Identify explicitly named countries, state codes after a city and locality text."""
    countries = {m.lastgroup for m in COUNTRY_RE.finditer(text)}
    state_hit = STATE_RE.finditer(text)
    states = {_normalize_state(m[0]) for m in state_hit if field or len(m[0]) > 2}
    states.discard(None)
    city_matches = list(CITY_CODE.finditer(text))
    explicit_country = any(
        _normalize_country(m[0]) == m.lastgroup and (len(m[0]) > 3 or m.lastgroup == "US")
        for m in COUNTRY_RE.finditer(text)
    )
    if re.search(rf",\s*(?:{STATE_NAMES})(?=\s*(?:[/;),.~-]|$))", text, re.I) and not explicit_country:
        countries = {"US"}
    elif city_matches and not explicit_country:
        qualified_states = {m["state"] for m in city_matches}
        # US state codes beat ambiguous city names (Dublin, OH). An
        # independently marked foreign posting ending in a shared ISO
        # country code (e.g. Montreal, CA) retains its country.
        if geography_hint != "non-us" or not countries or qualified_states - {"CA", "CO", "IL", "IN"}:
            countries = {"US"}
            states = qualified_states
    elif states and not countries:
        countries = {"US"}
    if CANADA_REGION.search(text) and countries <= {"CA"} and not city_matches:
        countries.add("CA")
    prefixed = STATE_PREFIX_CITY.fullmatch(text.strip()) if field else None
    if prefixed and prefixed["state"].upper() in STATE_CODES_SET and not explicit_country:
        place = _city_key(prefixed["city"])
        if not (prefixed["state"].upper() == "CA" and WORLD_CITIES.get(place) == "CA"):
            countries, states = {"US"}, {prefixed["state"].upper()}
    if field and not states:
        countries.update(
            _normalize_country(m[0]) for m in LOCATION_COUNTRY_CODES.finditer(text)
            if (
                m[0].isupper() and (m.start() == 0 or text[m.start() - 1] in " ,;–-")
                or re.search(r"(?:^|[,;])\s*$", text[:m.start()])
                and re.match(r"^\s*(?:$|[,;/])", text[m.end():])
            )
        )
    countries.discard(None)
    if field and not countries:
        for token in re.split(r"[,;/|()–]+|\s+-\s+", text):
            found = WORLD_CITIES.get(_city_key(token))
            if found:
                countries.add(found)
                break
    city = None
    if len(city_matches) == 1 and countries == {"US"}:
        city = city_matches[0]["city"]
        city = re.split(r"\b(?:in|of|at|near|within|from)\s+", city, flags=re.I)[-1].strip()
    return sorted(countries), sorted(states if "US" in countries else ()), city


def _extract_location(clause, row):
    text = clause.text
    if REMOTE_GLOBAL.search(text):
        return _rule("location", clause, kind="global")
    if REMOTE_US.search(text):
        item = _rule("location", clause, kind="onsite", countries=["US"], states=[])
        if re.search(r"\bnot\s+remote\b", text, re.I):
            item["authority"] = "waived"
        return item
    if re.match(r"\b(?:our|the)\s+(?:offices|team|employees|staff|colleagues)\b", text, re.I):
        return None
    residency = RESIDENCY_CUE.search(text)
    onsite = ONSITE_CUE.search(text)
    remote = REMOTE_RESTRICTED.search(text)
    if not (residency or onsite or remote):
        if REMOTE_OPEN.search(text) and not WORK_AUTH_LOCATION.search(text) and not re.search(
            r"\b(?:hybrid|flexibility|some\s+days|occasionally|when\s+needed)\b", text, re.I,
        ):
            return _rule("location", clause, kind="open_remote")
        return None
    if re.search(
        r"\b(?:interviews?|arrest|conviction|job\s+alerts?|previously\s+employed|"
        r"fair\s+chance|important\s+(?:additional\s+)?information)\b", text, re.I,
    ):
        return None
    if WORK_AUTH_LOCATION.search(text) and not (residency or remote or re.search(
        r"\b(?:on[- ]?site|hybrid|in[- ]?person|location\s*:)\b", text, re.I
    )):
        return None
    field = bool(re.match(r"\s*(?:location|format|ubicaci[oó]n)\s*:", text, re.I) and len(text.split()) <= 9)
    country, states, city = _place(text, field=field, geography_hint=row.get("us_flag", "").casefold())
    if not country and onsite and re.search(r"\b(?:office|headquarters|campus)\b", text, re.I):
        country, states, city = _place(row.get("location") or "", field=True,
                                       geography_hint=row.get("us_flag", "").casefold())
    if not country:
        return None
    if residency:
        # A location cue for the company ("currently based in") is not a
        # residency requirement for applicants.
        if re.search(r"\b(?:company|team|employer|office|headquarters)\b", text[:residency.start()], re.I) and not CANDIDATE_CUE.search(text[:residency.start()]):
            return None
        commute = bool(re.search(r"\b(?:commut(?:ing|able)|driving)\s+distance\b", text, re.I))
        return _rule("location", clause, kind="residency", countries=country, states=states, city=city,
                     commute=commute)
    item = _rule("location", clause, kind="onsite", countries=country, states=states, city=city)
    alternatives = re.split(r"\bor\b", text, flags=re.I)
    if len(alternatives) > 1 and any(not _place(part, field=field)[0] for part in alternatives):
        item["authority"] = "conditional"
    return item


def _field_location(row):
    value = row.get("location")
    if not isinstance(value, str) or not LOCATION_NONEMPTY.search(value):
        return None
    clause = Clause(value, "")
    if REMOTE_GLOBAL.search(value):
        return _rule("location", clause, kind="global")
    if REMOTE_US.search(value):
        return _rule("location", clause, kind="onsite", countries=["US"], states=[])
    flag = row.get("us_flag", "").casefold()
    country, states, city = _place(value, field=True, geography_hint=flag)
    # A foreign-source flag can identify a geography mismatch but does not
    # establish a worksite when the listing is remote or omits the country.
    if not country and flag != "non-us":
        return None
    item = _rule("location", clause, kind="field", countries=country, states=states, city=city)
    if not country or flag == "mixed":
        item["authority"] = "conditional"
    if re.search(r"\bremote\b", value, re.I) and not REMOTE_RESTRICTED.search(value):
        item["value"]["remote"] = True
    return item


def _language_routes(text):
    """Convert language choices to alternative sets of required languages."""
    names = list(LANG_RE.finditer(text))
    if len(names) < 2:
        return [[language[0].casefold()] for language in names]
    joins = [text[a.end():b.start()] for a, b in zip(names, names[1:])]
    alternative = re.compile(r"\b(?:and/)?or\b|/", re.I)
    if all(alternative.search(join) or "," in join for join in joins) and any(
        alternative.search(join) for join in joins
    ) and not any(re.search(r"(?<!/)\band\b(?!/)", join, re.I) for join in joins):
        return [[language[0].casefold()] for language in names]
    shared = []
    if re.search(r"\band\s+either\b", text, re.I):
        common, text = re.split(r"\band\s+either\b", text, maxsplit=1, flags=re.I)
        shared = [m[0].casefold() for m in LANG_RE.finditer(common)]
    clauses = _top_level_alternatives(text)
    return [shared + [m[0].casefold() for m in LANG_RE.finditer(branch)] for branch in clauses]


def _extract_other(clause):
    text = clause.text
    result = []
    if SPONSORSHIP.search(text) and not re.search(
        r"\b(?:marketing|advertising|event|conference|charity)\s+sponsor|"
        r"\bsponsored\s+(?:special\s+)?(?:events?|training|activities)", text, re.I,
    ):
        denied = bool(SPONSORSHIP_DENIAL.search(text))
        # Negative keywords alone do not mean a blanket denial.
        allowed = bool(SPONSORSHIP_ALLOWED.search(text)) and (
            not denied or bool(re.search(r"\bwith\s+or\s+without\b", text, re.I))
        )
        rule = "offered" if allowed else "not_offered" if denied else "ambiguous"
        classes = {re.sub(r"[\s-]", "", m[0]).upper() for m in VISA_CLASS.finditer(text)}
        # A denial that lists several classes ("CPT, H1B, OPT") is a blanket
        # denial; one named class or a stated alternative offer stays narrow.
        visa_specific = bool(classes) and (len(classes) == 1 or allowed or bool(re.search(r"\b(?:but|however)\b[^.\n]{0,40}\b(?:will|can|do)\s+sponsor", text, re.I)))
        result.append(_rule("sponsorship", clause, rule=rule, visa_specific=visa_specific))
    citizen = CITIZENSHIP.search(text)
    if not citizen and CITIZEN_OR_PR.search(text) and re.search(r"\b(?:required|mandatory|only)\b", text, re.I):
        citizen = CITIZEN_OR_PR.search(text)
    if citizen:
        unclassified_us_person = bool(re.search(r"\bUS\s+persons?\b|\bU\.S\.\s+persons?\b", citizen[0], re.I)
                                      and not PR_STATUS.search(text))
        accepted_pr = bool(CITIZEN_OR_PR.search(text) or (
            re.search(r"\bU\.?\s*S\.?\s+person\b", citizen[0], re.I) and PR_STATUS.search(text)
        )) and not NOT_SUFFICIENT.search(text)
        result.append(_rule("citizenship", clause, accepted_pr=accepted_pr,
                            alternative=bool(AUTH_ROUTE.search(text) or unclassified_us_person)))
    if CLEARANCE.search(text) and not re.search(
        r"\b(?:denied\s+clearance|clearance\s+process|no\s+(?:security\s+)?clearance)\b", text, re.I,
    ):
        if CANDIDATE_CUE.search(text) or clause.section == "core" or re.search(
            r"\b(?:ability|eligible|obtain|possess|hold|maintain|active|current|existing)\b", text, re.I,
        ):
            level = re.search(r"\b(top[ -]secret|secret|confidential)\b", text, re.I)
            level_name = level[0].casefold().replace(" ", "_").replace("-", "_") if level else None
            specialty = bool(re.search(r"\b(?:SCI|SAP|polygraph|NATO|Yankee\s+White)\b", text, re.I))
            result.append(_rule("clearance", clause, level=level_name, special=specialty))
    french_requirement = FRENCH_LANGUAGE_REQUIREMENT.search(text)
    if french_requirement:
        result.append(_rule("language", clause,
                            routes=[[FRENCH_LANGUAGE_NAMES[french_requirement["language"].casefold()]]]))
    language_scope = re.sub(
        r"\([^()]*\b(?:plus|preferred|optional|desirable|not\s+required)\b[^()]*\)", "", text, flags=re.I,
    )
    if LANG_RE.search(language_scope) and (LANG_CUE.search(language_scope) or re.search(
        rf"\b(?:{LANG_ALT})\s+(?:is\s+)?required\b", language_scope, re.I,
    )):
        example = EXAMPLE.search(language_scope)
        if example:
            language_scope = language_scope[:example.start()]
        routes = [route for route in _language_routes(language_scope) if route]
        if routes:
            nested_choice = any(re.search(r"\bor\b", group, re.I) and LANG_RE.search(group)
                                for group in re.findall(r"\([^()]+\)", language_scope))
            result.append(_rule("language", clause, routes=routes,
                                alternative=bool(OPEN_ALTERNATIVE.search(text) or nested_choice)))
    gpa = GPA_PATTERN.search(text)
    if gpa:
        minimum = float(gpa["v1"] or gpa["v2"] or gpa["v3"])
        scale = "100" if minimum >= 50 or gpa["scale"] == "100" else "4.0" if minimum <= 4.5 else "other"
        result.append(_rule("gpa", clause, minimum=minimum, scale=scale, alternative=bool(OPEN_ALTERNATIVE.search(text))))
    exp = EXPERIENCE_YEARS.search(text)
    if exp and exp["years"] not in {"0", "zero"} and (
        clause.section == "core" or CANDIDATE_CUE.search(text) or FULLTIME_YEARS.search(exp[0])
    ):
        # Work years are not in the profile. Keep this a manual check and
        # retain the education branch, if known, in the evidence quote.
        rest = re.split(r"\bor\b", text[exp.end():], maxsplit=1, flags=re.I)
        alternate_degrees = []
        if len(rest) == 2:
            alternative = EXPERIENCE_YEARS.search(rest[1])
            if not alternative or alternative["years"] == "0":
                alternate_degrees = _degree_levels(rest[1])
        result.append(_rule("experience", clause, alternate_degrees=alternate_degrees))
    return result


def extract_restrictions(posting: dict, description_text: str | None) -> list[dict]:
    """Extract scoped requirements from the description, title and location field."""
    text = description_text if isinstance(description_text, str) else ""
    term = _term_window(posting, text)
    clauses = list(_scoped_clauses(text))
    result = []
    for clause in clauses:
        if clause.mode in {"optional", "waived"}:
            continue
        result.extend(_extract_academic(clause))
        result.extend(_extract_dates(clause, term, posting))
        result.extend(_extract_other(clause))
        location = _extract_location(clause, posting)
        if location:
            result.append(location)

    title = posting.get("title", "")
    if title:
        title_clause = Clause(title, "")
        if title_clause.mode == "affirmative":
            levels = _degree_levels(title, contextual=False)
            titled_intern = re.search(r"\b(?:intern(?:ship)?|co[- ]?op|working\s+student)\b", title, re.I)
            if levels and titled_intern and not any(item["type"] == "degree" for item in result):
                result.append(_rule("degree", title_clause, allowed=levels, alternative=False))
            titled_rules = _extract_dates(title_clause, term)
            result.extend(titled_rules)

    if any(item["type"] == "experience" for item in result):
        for current, following in zip(clauses, clauses[1:]):
            work = EXPERIENCE_YEARS.search(following.text)
            if (
                re.search(r"\bor\s*[.!?]?\s*$", current.text, re.I)
                and (not work or work["years"] == "0") and DEGREE_PATTERN.search(following.text)
                and following.mode == "affirmative"
            ):
                for item in result:
                    if item["type"] == "experience" and item["quote"] == current.text[:320]:
                        item["value"]["alternate_degrees"] = _degree_levels(following.text)
    location_rules = [item for item in result if item["type"] == "location"
                      and item["authority"] not in {"optional", "waived"}]
    has_worksite = any(item["value"]["kind"] != "open_remote" and
                       item["authority"] == "affirmative" for item in location_rules)
    if not has_worksite:
        location = _field_location(posting)
        if location:
            countries = location["value"].get("countries", [])
            open_remote = any(item["value"]["kind"] == "open_remote" and
                              item["authority"] == "affirmative" for item in location_rules)
            if not open_remote:
                result.append(location)
            elif countries and countries != ["US"]:
                location["authority"] = "conditional"
                result.append(location)

    # Separate clauses can explicitly allow other fields or routes. Apply the
    # exception to academic requirements, with the exception itself as evidence.
    open_major = next((clause for clause in clauses if OPEN_MAJOR.search(clause.text)), None)
    open_credentials = next((clause for clause in clauses if OPEN_CREDENTIALS.search(clause.text)), None)
    for item in result:
        if item["type"] == "major" and open_major:
            item["value"]["alternative"] = True
            item["quote"] = open_major.text[:320]
        elif item["type"] in {"degree", "major"} and open_credentials:
            item["value"]["alternative"] = True
            if item["authority"] != "conditional":
                item["quote"] = open_credentials.text[:320]

    seen = set()
    unique = []
    for item in result:
        key = item["type"], item["quote"], item["value"].get("option_only", False)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _within(window, month):
    start, end = window
    return (start is None or month >= start) and (end is None or month <= end)


def _month_index(value):
    year, month = value.split("-")
    return int(year) * 12 + int(month)


def _major_outcome(value, profile):
    major = profile.get("major")
    if not major:
        return "unknown", "Applicant major is not specified."
    fields = {m.lastgroup for m in MAJOR_PATTERN.finditer(major)}
    if not fields:
        return "unknown", "Applicant major could not be matched. Ask which fields qualify."
    allowed = set(value["fields"])
    category_matches = any(CATEGORY_MEMBERS[c] & fields for c in value.get("categories", ()) if c in CATEGORY_MEMBERS)
    if fields & allowed or category_matches:
        return "passes", "Applicant major matches a listed field."
    if value.get("alternative") or value.get("related"):
        return "unknown", "Posting allows alternative or related fields. Check whether this major qualifies."
    if not value.get("strict") and not value.get("categories") and (
        any(RELATED_FIELDS.get(field, ()) and RELATED_FIELDS[field] & allowed for field in fields)
        or any(RELATED_FIELDS.get(field, ()) and RELATED_FIELDS[field] & fields for field in allowed)
    ):
        return "passes", "Applicant major aligns with the listed fields. Verify the employer's interpretation."
    return "conflict", "Applicant major is outside the stated list of accepted fields."


def _location_outcome(value, profile):
    loc = profile.get("location") or {}
    country = _normalize_country(loc.get("country"))
    state = _normalize_state(loc.get("state"))
    city = loc.get("city")
    if not country and state:
        country = "US"
    relocate = profile.get("relocate")
    kind = value["kind"]
    if kind == "global":
        return "passes", "Posting permits work from anywhere."
    if kind == "open_remote":
        return "passes", "Posting offers remote work without a stated worksite restriction."
    countries = value.get("countries", [])
    states = value.get("states", [])
    if not country or not countries:
        return "unknown", "Check which country the work location requires."
    if country not in countries:
        if kind == "residency":
            return "conflict", "Posting requires living in the listed location already."
        if value.get("remote"):
            return "unknown", "Check which countries the remote option covers."
        if relocate in {"none", "state"} or relocate == "us" and "US" not in countries:
            return "conflict", "Posting worksite is outside the applicant's relocation scope."
        if relocate == "us" and "US" in countries:
            return "passes", "A work location is within the applicant's stated US relocation scope."
        return "unknown", "Verify whether the applicant can work from the listed country."
    if country != "US" or not states:
        if value.get("commute"):
            return "unknown", "Verify whether the applicant lives within commuting distance."
        return "passes", "Applicant country matches the posting work location."
    if kind == "residency" and not state:
        return "unknown", "Applicant state is not specified. Verify current residency."
    if state and state not in states:
        if kind == "residency" and value.get("commute"):
            distant = (
                state in PACIFIC_STATES and set(states) <= CENTRAL_AND_EASTERN_STATES
                or state in CENTRAL_AND_EASTERN_STATES and set(states) <= PACIFIC_STATES
            )
            if distant:
                return "conflict", "Applicant already lives outside commuting distance of the required worksite."
            return "unknown", "Verify whether the applicant's current location is within commuting distance."
        if kind == "residency" or relocate in {"none", "state"}:
            return "conflict", "Posting requires a location outside the applicant's current state or relocation scope."
        if relocate == "us":
            return "passes", "Work location is within the applicant's stated US relocation scope."
        return "unknown", "Check the work location and whether relocation is possible."
    if kind == "residency" and value.get("commute"):
        return "unknown", "Verify whether the applicant lives within commuting distance."
    work_city = value.get("city")
    if state and work_city and city and work_city.casefold() != city.casefold() and relocate == "none":
        return "unknown", "Applicant and worksite cities differ. Check commuting distance."
    if state or relocate == "us":
        return "passes", "The work location matches the applicant's state or stated relocation scope."
    return "unknown", "Check whether the applicant meets the posting's location requirement."


def _date_outcome(gate, value, profile):
    graduation = profile.get("graduation")
    month = _month_index(graduation) if graduation else None
    year = profile.get("class_year")
    if gate == "grad_window":
        dates = value["windows"]
        if month is not None:
            possible = [month]
        elif year:
            possible = [year * 12 + month for month in range(1, 13)]
        else:
            return "unknown", "Applicant graduation date is not specified."
        accepts = {any(_within(window, month) for window in dates) != value["prohibited"] for month in possible}
        if accepts == {True}:
            return "passes", "Applicant graduation timing satisfies the stated requirement."
        if accepts == {False} and not value.get("alternative"):
            return "conflict", "Applicant graduation timing is outside the stated eligibility dates."
        return "unknown", "Check the exact graduation date or alternative eligibility route."

    term = value.get("term")
    if gate == "year_in_school":
        if not term or not (month or year) or value.get("alternative"):
            return "unknown", "Check the class standing needed at the start of the internship."
        if profile.get("degree") not in {None, "bachelors"}:
            return "unknown", "Verify how the undergraduate class standing applies to this program."
        term_year = (term[1] - 1) // 12
        # US rising-class labels describe the academic year after a summer
        # internship. December and spring completions can both be consistent
        # with the same standing, depending on credits and the academic calendar.
        grad_year = int(graduation[:4]) if graduation else year
        typical = {
            term_year + STANDING_YEARS_LEFT[s] for s in value["standing"]
        }
        if grad_year in typical or (month and grad_year + 1 in typical and month % 12 in (0, 8, 9, 10, 11)):
            return "passes", "Graduation timing is consistent with a listed class standing."
        return "unknown", "Graduation timing does not establish the listed class standing. Verify standing with the employer."

    if value.get("alternative"):
        return "unknown", "Check the alternative route to meeting the enrollment requirement."
    fall_year = value.get("fall_year")
    if fall_year and month is not None:
        if month >= fall_year * 12 + 9:
            return "passes", "Applicant remains enrolled for the fall term the posting requires."
        return "conflict", "Applicant graduates before the fall term the posting requires them to return for."
    if not term or month is None:
        return "unknown", "Check the additional enrollment condition with the employer."
    if month > term[1]:
        return "passes", "Applicant expects to remain enrolled after the internship ends."
    if value.get("recent_graduate"):
        if 0 <= term[0] - month <= 3:
            return "passes", "Applicant's graduation timing is consistent with the recent-graduate route."
        return "unknown", "Check how the employer defines a recent graduate."
    if not term[2] or month == term[1]:
        return "unknown", "Check the graduation date against the exact internship dates."
    return "conflict", "Applicant expects to graduate before the required enrollment period ends."


def _outcome(gate, value, profile):
    if gate == "major":
        return _major_outcome(value, profile)
    if gate == "location":
        return _location_outcome(value, profile)
    if gate in {"grad_window", "enrollment", "year_in_school"}:
        return _date_outcome(gate, value, profile)
    if gate == "language":
        languages = profile.get("languages")
        if languages is None:
            return "unknown", "Applicant languages are not specified."
        known = {language.strip().casefold() for language in languages}
        if {"mandarin", "cantonese"} & known:
            known.add("chinese")
        if any(known.issuperset(route) for route in value["routes"]):
            return "passes", "Applicant speaks the languages in a stated eligibility route."
        if value.get("alternative") or "chinese" in known and any(
            {"mandarin", "cantonese"}.intersection(route) for route in value["routes"]
        ) and not {"mandarin", "cantonese"}.intersection(known):
            return "unknown", "Check the language alternative or specific dialect required."
        return "conflict", "Applicant languages do not meet the stated language requirement."
    if gate == "gpa":
        gpa = profile.get("gpa")
        if gpa is None:
            return "unknown", "Applicant GPA is not specified."
        scale = value["scale"]
        if not (scale == "4.0" and gpa <= 4.5 or scale == "100" and gpa >= 50):
            return "unknown", "GPA scales differ. Verify the stated minimum."
        if gpa >= value["minimum"]:
            return "passes", "Applicant GPA meets the posted minimum."
        if value.get("alternative"):
            return "unknown", "Check the alternative route to meeting the GPA requirement."
        return "conflict", "Applicant GPA is below the posted minimum."
    if gate == "degree":
        degree = profile.get("degree")
        if not degree or not value["allowed"]:
            return "unknown", "Check the degree level against the stated requirement."
        if degree in value["allowed"]:
            return "passes", "Applicant degree level matches a listed level."
        if value.get("alternative"):
            return "unknown", "Check whether the alternative academic qualification applies."
        return "conflict", "Applicant degree level is outside the stated eligibility levels."
    if gate == "citizenship":
        citizenship = profile.get("citizenship")
        if citizenship == "us_citizen" or citizenship == "us_permanent_resident" and value["accepted_pr"]:
            return "passes", "Applicant status satisfies the stated citizenship requirement."
        if citizenship is None or value["alternative"]:
            return "unknown", "Verify the applicant's status or alternative work authorization route."
        return "conflict", "Applicant status is outside the stated citizenship requirement."
    if gate == "sponsorship":
        if value["visa_specific"]:
            return "unknown", "Check which visa classes the employer will sponsor."
        if profile.get("needs_sponsorship") is False or value["rule"] == "offered":
            return "passes", "Applicant meets the stated sponsorship check."
        if value["rule"] == "not_offered" and profile.get("needs_sponsorship") is True:
            return "conflict", "Posting states that sponsorship is unavailable."
        return "unknown", "Check whether the posting offers the sponsorship the applicant needs."
    if gate == "clearance":
        clearance = profile.get("clearance")
        if clearance and not value["special"] and value["level"] in {None, clearance}:
            return "passes", "Applicant reports holding the stated active security clearance."
        return "unknown", "Verify the required security clearance or eligibility to obtain it."
    if gate == "experience":
        if profile.get("degree") in value["alternate_degrees"]:
            return "passes", "Applicant degree matches the listed route without prior work experience."
        return "unknown", "Verify the stated work experience and any qualifying education route."
    raise ValueError(f"Unsupported restriction gate: {gate}")


def evaluate_restrictions(row: dict, restrictions: list[dict], eligibility: dict) -> list[dict]:
    """Compare independent requirements, preserving manual checks and verbatim evidence."""
    if not eligibility:
        return []
    mixed = row.get("us_flag", "").casefold() == "mixed"
    evidence = []
    degree_checks = []
    for item in restrictions:
        authority = item["authority"]
        if authority in {"optional", "waived"}:
            continue
        gate = item["type"]
        value = item["value"]
        if gate == "degree" and value.get("option_only") and eligibility.get("degree") not in value["allowed"]:
            continue
        if gate == "location" and value["kind"] == "field" and not (eligibility.get("location") or eligibility.get("relocate")):
            continue
        outcome, reason = _outcome(gate, value, eligibility)
        if authority == "conditional" or mixed and gate in {"location", "citizenship", "sponsorship", "clearance"}:
            outcome, reason = "unknown", "Check whether the quoted condition applies to this applicant."
        check = {"gate": "needs_sponsorship" if gate == "sponsorship" else gate, "outcome": outcome,
                 "quote": item["quote"], "reason": reason}
        if gate == "degree":
            degree_checks.append(check)
        else:
            evidence.append(check)

    if degree_checks:
        # Descriptions sometimes list requirements separately for multiple
        # degree tracks. Any positively matched track satisfies the degree
        # gate, while experience and other independent gates still apply.
        order = {"passes": 0, "unknown": 1, "conflict": 2}
        evidence.append(min(degree_checks, key=lambda check: order[check["outcome"]]))
    return evidence
