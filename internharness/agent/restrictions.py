"""Extract and evaluate quote-grounded eligibility restrictions from posting text."""

from __future__ import annotations

import re

from ..tags import DEGREE_VALUES, MAX_EV_CHARS
from .demand import detect_non_english_language
from .requirement_scope import PREFERRED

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
    ("biology", r"biology|bioinformatics|computational\s+biology|life\s+sciences?"),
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
    ("engineering", r"engineering(?:\s+science)?"),
    ("history", r"\bhistory\b"),
    ("humanities", r"\b(?:english\s+literature|philosophy|political\s+science|sociology|anthropology|fine\s+arts|journalism|communications?)\b"),
    ("stem", r"\b(?-i:STEM)\b|quantitative|technical\s+(?:field|discipline|degree|major)|science\s+or\s+engineering"),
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

MAJOR_CLAUSE_CUE = re.compile(
    r"\b(?:pursuing|in\s+pursuit\s+of|enrolled\s+in|majoring\s+in|relevant\s+majors?|studying|working\s+towards?|graduating\s+with|"
    r"(?:bachelor['’]?s|master['’]?s|ph\.?d\.?|undergraduate|graduate|postgraduate|ba/bs|bs/ba|bs/ms|ms/phd)\s+"
    r"(?:or\s+[\w’'-]+\s+)?(?:degree|student|program)|degree\s+(?:program\s+)?in|student\s+(?:in|majoring\s+in))\b",
    re.I,
)
MAJOR_LENIENT = re.compile(
    r"\b(?:related|similar|equivalent|comparable|relevant|other|any\s+(?:quantitative|technical|relevant|related)|"
    r"such\s+as|e\.g\.|including|stem\s+(?:field|discipline|major|degree)|technical\s+(?:field|discipline|degree|major)|"
    r"quantitative\s+(?:field|discipline|degree|major))\b",
    re.I,
)

# --- Graduation windows & date helpers ---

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

GRAD_RANGE = re.compile(
    rf"\b(?:(?:expected\s+)?graduat(?:ing|ion)(?:\s+date)?[^.\n]{{0,50}}?|degree[^.\n]{{0,60}}?expected\s+)"
    rf"(?:between|from)\s+(?P<start>{DATE_TOKEN})\s*(?:and|to|through|[-–—])\s*(?P<end>{DATE_TOKEN})\b",
    re.I,
)
GRAD_MIN = re.compile(
    rf"\b(?:expected\s+)?graduat(?:ing|ion)(?:\s+date)?[^.\n]{{0,40}}?"
    rf"(?:(?P<op>in\s+or\s+after|on\s+or\s+after|no\s+(?:earlier|sooner)\s+than|after)\s+(?P<date>{DATE_TOKEN})"
    rf"|(?P<date2>{DATE_TOKEN})\s+or\s+later)\b",
    re.I,
)
GRAD_MAX = re.compile(
    rf"\b(?:expected\s+)?graduat(?:ing|ion)(?:\s+date)?[^.\n]{{0,40}}?"
    rf"(?:before|by|no\s+later\s+than)\s+(?P<date>{DATE_TOKEN})\b",
    re.I,
)
GRAD_LIST = re.compile(
    rf"\b(?:expected\s+)?graduat(?:ing|ion)(?:\s+date)?(?:\s+(?:for|in|of|with)[^.\n]{{0,35}}?)?"
    rf"(?:\s+(?:of|in|between)\s+)?(?P<items>(?:{MONTH_PAT}|{SEASON_PAT})\s+20\d\d"
    rf"(?:\s*(?:,|/|or|and)\s*(?:{MONTH_PAT}|{SEASON_PAT})\s+20\d\d)+)\b",
    re.I,
)
GRAD_EXACT_YEAR = re.compile(
    r"\b(?:expected\s+)?graduat(?:ing|ion)(?:\s+year)?\s+(?:of|in)\s+(?P<year>20\d\d)\b"
    r"(?!\s*(?:or|and|[-–—]|to|later|after|before))",
    re.I,
)
TERM_SEASON_YEAR = re.compile(rf"\b(?P<season>{SEASON_PAT})[\s_]+(?P<year>20\d\d)\b", re.I)
TERM_DATE_RANGE = re.compile(
    rf"\b(?P<m1>{MONTH_PAT})\s+\d{{1,2}}(?:,\s*(?P<y1>20\d\d))?\s*(?:[-–—]|to|through|until)\s*(?P<m2>{MONTH_PAT})\s+\d{{1,2}},?\s*(?P<y2>20\d\d)\b",
    re.I,
)

# --- Enrollment & year-in-school rules ---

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
ENTERING_FINAL_YEAR = re.compile(
    r"\b(?:entering\s+(?:their|your)\s+final\s+year|penultimate\s+year\s+of\s+study|"
    r"rising\s+(?:college\s+)?(?:sophomores?|juniors?|seniors?)(?:\s*(?:,|or|and)\s*(?:rising\s+)?(?:sophomores?|juniors?|seniors?))*|"
    r"at\s+least\s+(?:one|two|1|2)\s+years?\s+of\s+studies\s+remaining|"
    r"not\s+graduating\s+(?:with\s+your\s+\w+\s+degree\s+)?in\s+(?:Spring|May|June)\s+(20\d\d))\b",
    re.I,
)

# --- GPA, clearance, citizenship, sponsorship, degree ---

GPA_PATTERN = re.compile(
    r"(?:\b(?:minimum|min\.?|cumulative|overall)\s+G\.?P\.?A\.?\s*(?:of\s*)?(?:at\s+least\s*)?(?:>=?\s*)?(?P<v1>\d(?:\.\d{1,2})?|\d{2}(?:\.\d)?)"
    r"|\bG\.?P\.?A\.?\s*(?:of\s*)?(?:at\s+least\s*)?(?:>=?\s*)?(?P<v2>\d(?:\.\d{1,2})?|\d{2}(?:\.\d)?)\s*(?:/\s*(?P<scale>\d(?:\.\d)?|100))?\s*(?:or\s+(?:higher|above|greater|better)|\+)"
    r"|\b(?P<v3>\d\.\d{1,2})\+?\s*(?:minimum|min\.?|cumulative|overall)?\s*G\.?P\.?A\.?)\b",
    re.I,
)
CLEARANCE_PATTERN = re.compile(
    r"\b(?:(?:ability|eligible|eligibility)\s+to\s+obtain(?:\s+and\s+maintain)?\s+(?:a\s+|an\s+)?"
    r"(?:U\.?S\.?\s+)?(?:government\s+)?(?:top\s+secret|secret|TS/SCI|DoD|security)\s+clearance"
    r"|(?:U\.?S\.?\s+)(?:security\s+)?clearance\s+(?:eligibility|is\s+required|required)"
    r"|security\s+clearance\s+issued\s+by\s+the\s+U\.?S\.?"
    r"|must\s+(?:hold|have|possess|obtain|qualify\s+for)\s+(?:an?\s+)?(?:active\s+)?(?:U\.?S\.?\s+)?(?:top\s+secret|secret|TS/SCI|security)\s+clearance)\b",
    re.I,
)
CITIZEN_OR_PR = re.compile(
    r"\b(?:U\.?S\.?\s+citizen(?:s)?[^.\n]{0,120}(?:permanent\s+residen(?:t|ce)|green\s+card|protected\s+individual)"
    r"|U\.?S\.?\s+person\b(?:\s*\([^)]*(?:citizen|permanent\s+residen)|[^.\n]{0,120}(?:export|ITAR|EAR|citizen|permanent\s+residen|controlled))"
    r"|(?:export[- ]controlled|ITAR)[^.\n]{0,120}U\.?S\.?\s+person)\b",
    re.I,
)
CITIZEN_ONLY = re.compile(
    r"\b(?:(?:must\s+be\s+a\s+|requires?\s+|only\s+open\s+to\s+)?U\.?S\.?\s+citizenship\s+(?:is\s+)?required"
    r"|must\s+be\s+a\s+U\.?S\.?\s+citizen\b(?!\s*(?:,|or)\s*(?:a\s+)?(?:U\.?S\.?\s+)?(?:lawful\s+)?(?:permanent\s+resident|green\s+card)))\b",
    re.I,
)
NO_SPONSORSHIP = re.compile(
    r"\b(?:(?:(?:visa|immigration|work\s+authorization|employment)\s+)?sponsorship(?:\s+for\s+[^.\n]{0,45})?[^.\n]{0,60}(?:is\s+)?not\s+(?:available|offered|provided|eligible|supported)"
    r"|(?:unable|cannot|will\s+not|do(?:es)?\s+not)\s+(?:to\s+)?(?:provide\s+|offer\s+|support\s+)?(?:visa\s+|immigration\s+)?sponsor(?:ship)?"
    r"|without\s+(?:requiring\s+)?(?:current\s+or\s+future\s+)?(?:visa\s+|immigration\s+|employer\s+|work\s+authorization\s+)?sponsorship"
    r"|must\s+not\s+require\s+(?:work\s+authorization\s+|visa\s+|immigration\s+)?sponsorship"
    r"|not\s+eligible\s+for\s+(?:visa\s+|immigration\s+)?sponsorship)\b",
    re.I,
)
PHD_ONLY = re.compile(
    r"\b(?:(?:currently\s+)?(?:pursuing|enrolled\s+in)\s+a\s+Ph\.?D\.?(?:\s+(?:degree|program))?"
    r"|Ph\.?D\.?\s+(?:student\s+intern|intern|candidate)\b|seeking\s+a\s+Ph\.?D\.?\s+student)\b",
    re.I,
)
MENTIONS_BACHELORS = re.compile(r"\b(?:bachelor['’]?s|undergraduate|bs\b|ba\b|b\.s\.|b\.a\.)\b", re.I)
MENTIONS_MASTERS = re.compile(r"\b(?:master['’]?s|m\.s\.|ms\b|m\.sc\.?|m\.tech\.?|graduate\s+student)\b", re.I)
GRAD_LEVEL_ONLY = re.compile(
    r"\b(?:graduate[- ]level\s+(?:training|internship|student)|must\s+be\s+(?:currently\s+)?enrolled\s+in\s+a\s+graduate\s+(?:degree\s+)?program"
    r"|currently\s+(?:pursuing|enrolled\s+in)\s+a\s+(?:master['’]?s|graduate)(?:\s+or\s+ph\.?d\.?)?\s+(?:degree|program))\b",
    re.I,
)

# --- Required non-English languages ---

NON_ENGLISH_LANGUAGES = (
    "french", "german", "spanish", "italian", "dutch", "portuguese",
    "japanese", "mandarin", "cantonese", "chinese", "korean", "polish",
    "swedish", "hebrew", "vietnamese", "arabic", "russian", "turkish", "hindi",
)
LANG_ALT = "|".join(NON_ENGLISH_LANGUAGES)
LANG_REQUIRED = re.compile(
    rf"\b(?:(?:fluent|fluency|proficient|proficiency|native|perfect|bilingual|strong\s+command|working\s+proficiency|"
    rf"excellent\s+(?:written\s+and\s+verbal\s+)?|business[- ]level|professional\s+(?:working\s+)?proficiency)"
    rf"(?:\s+(?:in|of|with))?\s+(?:english\s+and\s+)?(?P<l1>{LANG_ALT})"
    rf"|(?P<l2>{LANG_ALT})\s+(?:fluency|proficiency|is\s+required|required|mandatory|speaker))\b",
    re.I,
)
LANG_OPTIONAL = re.compile(
    r"\b(?:plus|preferred|bonus|nice\s+to\s+have|optional|advantage|helpful|desired|or\s+english|english\s+or)\b",
    re.I,
)

# --- Location / residency / country ---

REMOTE_US = re.compile(
    r"\b(?:(?:fully\s+)?remote\s*(?:\(|[-–—,]|\s+in\s+(?:the\s+)?)?\s*(?:U\.?S\.?A?\.?|United\s+States)\b"
    r"|(?:U\.?S\.?A?\.?|United\s+States)\s*[-–—,]?\s*(?:fully\s+)?remote\b)",
    re.I,
)
REMOTE_GLOBAL = re.compile(
    r"\b(?:remote\s*[-–—,(]?\s*(?:global|worldwide|anywhere)|work\s+from\s+anywhere)\b",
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
    ("NL", r"Netherlands|Amsterdam"),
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
    "cn": "CN", "china": "CN",
}
NON_US_COUNTRY_PAT = "|".join(f"(?P<{code}>{pat})" for code, pat in COUNTRY_ALIASES if code != "US")
NON_US_COUNTRY_RE = re.compile(rf"(?<!\w)(?:{NON_US_COUNTRY_PAT})(?!\w)", re.I)

LOCATION_RESIDENCY_CUE = re.compile(
    r"\b(?:based\s+applicants?\s+only|located\s+(?:only\s+)?in|living\s+in|must\s+(?:live|reside|be\s+located|be\s+based)\s+in|"
    r"available\s+only\s+in|right\s+to\s+work\s+in|work\s+authorization\s+in|"
    r"(?:on[- ]?site|in[- ]?office|in[- ]?person|hybrid|based)\s+(?:in|at|from)\s+(?:our\s+)?|"
    r"within\s+(?:a\s+)?commutable\s+distance|location\s*:|office\s+in\s+(?:the\s+heart\s+of\s+)?|"
    r"visit\s+our\s+\w+\s+office|work\s+(?:out\s+of|from)\s+(?:our|the)\s+)\b",
    re.I,
)
ONSITE_US_STATE_RE = re.compile(
    r"(?:on[- ]?site|in[- ]?office|in[- ]?person|hybrid|office|commutable\s+distance|location\s*:)"
    r"[^.\n]{0,80}?,\s*(?P<state>" + "|".join(US_STATES) + r")\b",
    re.I,
)


def _clip(text: str, start: int, end: int) -> str:
    """Return an exact verbatim substring of text covering [start, end], bounded to MAX_EV_CHARS."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end == -1:
        line_end = len(text)
    line = text[line_start:line_end].strip()
    if len(line) <= MAX_EV_CHARS:
        return line
    # Center around match within line, staying verbatim inside text
    span_len = end - start
    if span_len >= MAX_EV_CHARS:
        return text[start:start + MAX_EV_CHARS].strip()
    pad = (MAX_EV_CHARS - span_len) // 2
    s = max(line_start, start - pad)
    e = min(line_end, s + MAX_EV_CHARS)
    s = max(line_start, e - MAX_EV_CHARS)
    return text[s:e].strip()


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


def _ym_to_str(ym: int) -> str:
    year, month = divmod(ym - 1, 12)
    return f"{year:04d}-{month + 1:02d}"


def _str_to_ym(value: str) -> int:
    year, month = value.split("-")
    return int(year) * 12 + int(month)


def _extract_term_window(posting: dict, text: str) -> tuple[int, int] | None:
    """Return (start_ym, end_ym) of the internship term if explicitly stated."""
    tag_term = (posting.get("tags") or {}).get("term", {}).get("v")
    for source in (tag_term or "", posting.get("title", ""), text[:4000]):
        if not isinstance(source, str):
            continue
        m_range = TERM_DATE_RANGE.search(source)
        if m_range:
            m1 = MONTHS[m_range["m1"].lower()]
            m2 = MONTHS[m_range["m2"].lower()]
            y2 = int(m_range["y2"])
            y1 = int(m_range["y1"]) if m_range["y1"] else (y2 if m1 <= m2 else y2 - 1)
            return y1 * 12 + m1, y2 * 12 + m2
        m_season = TERM_SEASON_YEAR.search(source)
        if m_season:
            y = int(m_season["year"])
            s = m_season["season"].lower()
            if s == "summer":
                return y * 12 + 5, y * 12 + 8
            if s in ("fall", "autumn"):
                return y * 12 + 9, y * 12 + 12
            if s == "spring":
                return y * 12 + 1, y * 12 + 5
            if s == "winter":
                return y * 12 + 1, y * 12 + 4
    return None


def _extract_major(text: str) -> list[dict]:
    fields: list[str] = []
    lenient = False
    first_quote: str | None = None
    for line in text.splitlines():
        if not MAJOR_CLAUSE_CUE.search(line):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if not MAJOR_CLAUSE_CUE.search(sentence):
                continue
            matches = [m.lastgroup for m in MAJOR_PATTERN.finditer(sentence)]
            if not matches:
                continue
            if first_quote is None:
                idx = text.find(sentence.strip())
                first_quote = _clip(text, idx, idx + len(sentence.strip())) if idx != -1 else sentence.strip()[:MAX_EV_CHARS]
            for f in matches:
                if f not in fields:
                    fields.append(f)
            if MAJOR_LENIENT.search(sentence) or PREFERRED.search(sentence) or "stem" in matches:
                lenient = True
    if not fields or first_quote is None:
        return []
    return [{"type": "major", "value": {"fields": fields, "lenient": lenient}, "quote": first_quote}]


def _extract_grad_window(text: str) -> list[dict]:
    windows: list[tuple[int | None, int | None, str]] = []
    for m in GRAD_RANGE.finditer(text):
        s = _parse_date_token(m["start"])
        e = _parse_date_token(m["end"])
        if s and e and s[0] <= e[1]:
            windows.append((s[0], e[1], _clip(text, m.start("start"), m.end("end"))))
    for m in GRAD_LIST.finditer(text):
        tokens = re.findall(rf"(?:{MONTH_PAT}|{SEASON_PAT})\s+20\d\d", m["items"], re.I)
        parsed = [_parse_date_token(t) for t in tokens]
        parsed = [p for p in parsed if p is not None]
        if len(parsed) >= 2:
            windows.append((min(p[0] for p in parsed), max(p[1] for p in parsed), _clip(text, m.start(), m.end())))
    for m in GRAD_MIN.finditer(text):
        tok = m["date"] or m["date2"]
        p = _parse_date_token(tok)
        if p:
            op = (m["op"] or "").lower()
            min_ym = p[1] + 1 if op == "after" else p[0]
            windows.append((min_ym, None, _clip(text, m.start(), m.end())))
    for m in GRAD_MAX.finditer(text):
        p = _parse_date_token(m["date"])
        if p:
            windows.append((None, p[1], _clip(text, m.start(), m.end())))
    if not windows:
        for m in GRAD_EXACT_YEAR.finditer(text):
            y = int(m["year"])
            windows.append((y * 12 + 1, y * 12 + 12, _clip(text, m.start(), m.end())))
    if not windows:
        return []
    # Union multiple degree windows safely (widest min/max) to avoid false conflicts.
    mins = [w[0] for w in windows if w[0] is not None]
    maxs = [w[1] for w in windows if w[1] is not None]
    # Only apply an upper bound if every extracted window has one (otherwise open-ended).
    min_ym = min(mins) if mins and all(w[0] is not None for w in windows) else (min(mins) if mins and len(windows) == 1 else None)
    max_ym = max(maxs) if maxs and all(w[1] is not None for w in windows) else (max(maxs) if maxs and len(windows) == 1 else None)
    if min_ym is None and max_ym is None:
        return []
    return [{
        "type": "grad_window",
        "value": {
            "min_ym": _ym_to_str(min_ym) if min_ym is not None else None,
            "max_ym": _ym_to_str(max_ym) if max_ym is not None else None,
        },
        "quote": windows[0][2],
    }]


def _extract_enrollment_and_year(posting: dict, text: str) -> list[dict]:
    results = []
    term = _extract_term_window(posting, text)
    term_payload = {"term_start": _ym_to_str(term[0]), "term_end": _ym_to_str(term[1])} if term else {}

    m_ret = RETURN_TO_SCHOOL.search(text)
    if m_ret:
        results.append({
            "type": "enrollment",
            "value": {"rule": "must_return", **term_payload},
            "quote": _clip(text, m_ret.start(), m_ret.end()),
        })
    else:
        m_dur = ENROLLED_DURING.search(text)
        if m_dur:
            results.append({
                "type": "enrollment",
                "value": {"rule": "enrolled_during", **term_payload},
                "quote": _clip(text, m_dur.start(), m_dur.end()),
            })

    m_yr = ENTERING_FINAL_YEAR.search(text)
    if m_yr:
        # Exclude clauses that also accept final-year / graduate students
        quote = _clip(text, m_yr.start(), m_yr.end())
        if not re.search(r"\b(?:or\s+final[- ]year|or\s+graduate|or\s+recent\s+graduate)\b", quote, re.I):
            val = {"rule": "must_continue", **term_payload}
            if m_yr.lastindex and m_yr.group(1):
                val["not_graduating_spring"] = int(m_yr.group(1))
            results.append({"type": "year_in_school", "value": val, "quote": quote})
    return results


def _extract_location(posting: dict, text: str) -> list[dict]:
    if REMOTE_US.search(text):
        m = REMOTE_US.search(text)
        return [{"type": "location", "value": {"remote_us": True, "countries": ["US"]}, "quote": _clip(text, m.start(), m.end())}]
    if REMOTE_GLOBAL.search(text):
        m = REMOTE_GLOBAL.search(text)
        return [{"type": "location", "value": {"remote_global": True}, "quote": _clip(text, m.start(), m.end())}]

    non_us_countries: list[str] = []
    country_quote: str | None = None
    us_mentioned_in_loc = False
    for line in text.splitlines():
        if not LOCATION_RESIDENCY_CUE.search(line):
            continue
        if re.search(r"\b(?:colleagues|employees|team\s+members|staff|people|offices)\s+(?:are\s+)?based\s+in\b|in[- ]?person\s+interviews?", line, re.I):
            continue
        if re.search(r"\b(?:United\s+States|(?-i:USA?))\b", line):
            us_mentioned_in_loc = True
        for m in NON_US_COUNTRY_RE.finditer(line):
            code = m.lastgroup
            if code and code not in non_us_countries:
                non_us_countries.append(code)
            if country_quote is None:
                idx = text.find(line.strip())
                country_quote = _clip(text, idx, idx + len(line.strip())) if idx != -1 else line.strip()[:MAX_EV_CHARS]

    strict_non_us_cue = re.compile(
        r"\b(?:based\s+applicants?\s+only|located\s+only\s+in|living\s+in|available\s+only\s+in|"
        r"right\s+to\s+work\s+in|this\s+(?:role|internship|position)\s+is\s+(?:based|on[- ]?site|in[- ]?person)\s+in)\b",
        re.I,
    )
    us_flag_low = (posting.get("us_flag") or "").casefold()
    if (
        non_us_countries
        and not us_mentioned_in_loc
        and us_flag_low != "mixed"
        and (us_flag_low != "us" or (country_quote and strict_non_us_cue.search(country_quote)))
    ):
        return [{
            "type": "location",
            "value": {"countries": non_us_countries, "residency_required": True},
            "quote": country_quote or (posting.get("location") or ""),
        }]

    # Check explicit onsite/hybrid US states
    us_states: list[str] = []
    state_quote: str | None = None
    for m in ONSITE_US_STATE_RE.finditer(text):
        code = m["state"].upper()
        if code in STATE_CODES_SET and code not in us_states:
            us_states.append(code)
        if state_quote is None:
            state_quote = _clip(text, m.start(), m.end())
    if us_states:
        return [{
            "type": "location",
            "value": {"countries": ["US"], "us_states": us_states, "onsite": True},
            "quote": state_quote,
        }]
    return []


def _extract_language(text: str) -> list[dict]:
    results = []
    found: set[str] = set()
    non_en = detect_non_english_language(text)
    if non_en and non_en != "non_english":
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        if first_line:
            found.add(non_en)
            results.append({"type": "language", "value": {"language": non_en}, "quote": first_line[:MAX_EV_CHARS].strip()})
    for m in LANG_REQUIRED.finditer(text):
        quote = _clip(text, m.start(), m.end())
        if LANG_OPTIONAL.search(quote):
            continue
        lang = (m["l1"] or m["l2"]).lower()
        if lang not in found:
            found.add(lang)
            results.append({"type": "language", "value": {"language": lang}, "quote": quote})
    return results


def _extract_gpa(text: str) -> list[dict]:
    for m in GPA_PATTERN.finditer(text):
        quote = _clip(text, m.start(), m.end())
        if PREFERRED.search(quote) or re.search(r"\b(?:stand\s+out|impressive|recommended)\b", quote, re.I):
            continue
        raw = m["v1"] or m["v2"] or m["v3"]
        try:
            val = float(raw)
        except (TypeError, ValueError):
            continue
        scale_raw = m.groupdict().get("scale")
        if scale_raw == "100" or val >= 50:
            scale = "100"
        elif val <= 4.5:
            scale = "4.0"
        else:
            scale = "other"
        return [{"type": "gpa", "value": {"min_gpa": val, "scale": scale}, "quote": quote}]
    return []


def _extract_clearance_and_auth(posting: dict, text: str) -> list[dict]:
    results = []
    m_cl = CLEARANCE_PATTERN.search(text)
    if m_cl:
        quote = _clip(text, m_cl.start(), m_cl.end())
        # Ignore "Active security clearance" under preferred/stand-out headings
        if not re.search(r"\b(?:preferred|plus|bonus|impressive|stand\s+out|desired)\b", quote, re.I):
            if re.search(r"\b(?:U\.?S\.?|DoD|TS/SCI|top\s+secret)\b", quote, re.I) or posting.get("us_flag", "").casefold() == "us":
                results.append({"type": "clearance", "value": {"us_clearance": True}, "quote": quote})

    m_cpr = CITIZEN_OR_PR.search(text)
    if m_cpr:
        results.append({
            "type": "citizenship",
            "value": {"rule": "us_citizen_or_pr"},
            "quote": _clip(text, m_cpr.start(), m_cpr.end()),
        })
    else:
        m_co = CITIZEN_ONLY.search(text)
        if m_co:
            co_quote = _clip(text, m_co.start(), m_co.end())
            if re.search(r"\b(?:permanent\s+residen(?:t|ce)|green\s+card|protected\s+individual|u\.?s\.?\s+person)\b", co_quote, re.I):
                results.append({"type": "citizenship", "value": {"rule": "us_citizen_or_pr"}, "quote": co_quote})
            else:
                results.append({"type": "citizenship", "value": {"rule": "us_citizen_only"}, "quote": co_quote})

    m_sp = NO_SPONSORSHIP.search(text)
    if m_sp:
        results.append({
            "type": "sponsorship",
            "value": {"rule": "not_offered"},
            "quote": _clip(text, m_sp.start(), m_sp.end()),
        })

    # Backup degree-only extraction (PhD-only or graduate-only)
    title = posting.get("title", "")
    m_phd = PHD_ONLY.search(text)
    if m_phd:
        quote = _clip(text, m_phd.start(), m_phd.end())
        if not MENTIONS_BACHELORS.search(quote) and not MENTIONS_MASTERS.search(quote):
            results.append({"type": "degree", "value": {"allowed": ["phd"]}, "quote": quote})
    elif re.search(r"\bPh\.?D\.?\b", title, re.I) and not MENTIONS_BACHELORS.search(title) and not MENTIONS_MASTERS.search(title):
        results.append({"type": "degree", "value": {"allowed": ["phd"]}, "quote": title[:MAX_EV_CHARS]})
    else:
        m_grad = GRAD_LEVEL_ONLY.search(text)
        if m_grad:
            quote = _clip(text, m_grad.start(), m_grad.end())
            if not MENTIONS_BACHELORS.search(quote):
                results.append({"type": "degree", "value": {"allowed": ["masters", "phd"]}, "quote": quote})

    return results


def extract_restrictions(posting: dict, description_text: str | None) -> list[dict]:
    """Extract quote-grounded eligibility restrictions from posting text at sync time."""
    if not isinstance(description_text, str) or not description_text.strip():
        return []
    text = description_text
    restrictions: list[dict] = []
    restrictions.extend(_extract_major(text))
    restrictions.extend(_extract_grad_window(text))
    restrictions.extend(_extract_enrollment_and_year(posting, text))
    restrictions.extend(_extract_location(posting, text))
    restrictions.extend(_extract_language(text))
    restrictions.extend(_extract_gpa(text))
    restrictions.extend(_extract_clearance_and_auth(posting, text))
    return restrictions


# --- Evaluation helpers against student profile ---

def _normalize_country(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    key = " ".join(value.lower().split())
    return COUNTRY_NAME_MAP.get(key, value.strip().upper() if len(value.strip()) == 2 else None)


def _normalize_state(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    cleaned = " ".join(value.lower().split())
    if cleaned.upper() in STATE_CODES_SET:
        return cleaned.upper()
    return STATE_NAME_TO_CODE.get(cleaned)


def _normalize_language(lang: str) -> set[str]:
    low = lang.strip().lower()
    if low in ("chinese", "mandarin", "cantonese"):
        return {"chinese", "mandarin", "cantonese"}
    return {low} if low else set()


def _student_major_fields(major_text: str) -> set[str]:
    return {m.lastgroup for m in MAJOR_PATTERN.finditer(major_text) if m.lastgroup}


def _major_matches(student_fields: set[str], required_fields: list[str]) -> bool:
    req_set = set(required_fields)
    if student_fields & req_set:
        return True
    for sf in student_fields:
        if RELATED_FIELDS.get(sf, frozenset()) & req_set:
            return True
    for rf in req_set:
        if RELATED_FIELDS.get(rf, frozenset()) & student_fields:
            return True
    return False


def evaluate_restrictions(row: dict, restrictions: list[dict], eligibility: dict) -> list[dict]:
    """Evaluate extracted text restrictions and location metadata against optional profile fields."""
    if not eligibility:
        return []
    evidence: list[dict] = []
    by_type: dict[str, list[dict]] = {}
    for item in restrictions:
        by_type.setdefault(item["type"], []).append(item)

    mixed = row.get("us_flag", "").casefold() == "mixed"

    # 1. Major
    for item in by_type.get("major", ()):
        val = item["value"]
        student_major = eligibility.get("major")
        if not student_major or not student_major.strip():
            continue
        student_fields = _student_major_fields(student_major)
        if not student_fields:
            outcome, reason = "unknown", "Student major could not be matched automatically; verify with employer."
        elif _major_matches(student_fields, val["fields"]):
            outcome, reason = "passes", "Student major aligns with the listed academic fields."
        elif val.get("lenient"):
            outcome, reason = "unknown", "Posting allows related or technical fields; verify major fit."
        else:
            outcome, reason = "conflict", "Student major is outside the posting's closed list of accepted majors."
        evidence.append({"gate": "major", "outcome": outcome, "quote": item["quote"], "reason": reason})

    # 2. Location / residency / country
    student_loc = eligibility.get("location")
    student_relocate = eligibility.get("relocate")
    student_country = _normalize_country(student_loc.get("country")) if isinstance(student_loc, dict) else None
    student_state = _normalize_state(student_loc.get("state")) if isinstance(student_loc, dict) else None
    loc_items = by_type.get("location", [])
    remote_us = any(i["value"].get("remote_us") for i in loc_items)
    remote_global = any(i["value"].get("remote_global") for i in loc_items)
    us_flag = (row.get("us_flag") or "").casefold()

    if student_country or student_relocate:
        if remote_us:
            if student_country == "US" or student_relocate == "us":
                evidence.append({
                    "gate": "location", "outcome": "passes", "quote": loc_items[0]["quote"],
                    "reason": "Role is remote in the US.",
                })
        elif remote_global:
            evidence.append({
                "gate": "location", "outcome": "passes", "quote": loc_items[0]["quote"],
                "reason": "Role is remote globally.",
            })
        else:
            non_us_item = next(
                (i for i in loc_items if i["value"].get("countries") and "US" not in i["value"]["countries"]),
                None,
            )
            if non_us_item or (us_flag == "non-us"):
                quote = non_us_item["quote"] if non_us_item else (row.get("location") or None)
                countries = non_us_item["value"]["countries"] if non_us_item else []
                if student_country and countries and student_country in countries:
                    evidence.append({
                        "gate": "location", "outcome": "passes", "quote": quote,
                        "reason": "Posting country matches applicant location.",
                    })
                elif student_country == "US" and student_relocate in ("us", "state", "none"):
                    evidence.append({
                        "gate": "location", "outcome": "conflict", "quote": quote,
                        "reason": "Role is based outside the US and applicant relocation does not cover international roles.",
                    })
                elif student_country and countries and student_country not in countries and student_relocate in ("state", "none"):
                    evidence.append({
                        "gate": "location", "outcome": "conflict", "quote": quote,
                        "reason": "Role is based in another country outside applicant relocation scope.",
                    })
                else:
                    evidence.append({
                        "gate": "location", "outcome": "unknown", "quote": quote,
                        "reason": "Role is based outside the US; verify location and work authorization.",
                    })
            else:
                onsite_item = next((i for i in loc_items if i["value"].get("us_states")), None)
                if onsite_item:
                    states = onsite_item["value"]["us_states"]
                    if student_country == "US" and student_relocate == "us":
                        evidence.append({
                            "gate": "location", "outcome": "passes", "quote": onsite_item["quote"],
                            "reason": "US role is within applicant's US relocation scope.",
                        })
                    elif student_country == "US" and student_relocate in ("state", "none") and student_state:
                        if student_state in states:
                            outcome, reason = "passes", "Role state matches applicant location."
                        else:
                            outcome, reason = "conflict", "Onsite/hybrid role is outside applicant's state relocation scope."
                        evidence.append({"gate": "location", "outcome": outcome, "quote": onsite_item["quote"], "reason": reason})

    # 3. Language
    student_langs_raw = eligibility.get("languages")
    student_langs: set[str] = set()
    if isinstance(student_langs_raw, list):
        for lang in student_langs_raw:
            student_langs |= _normalize_language(lang)
    for item in by_type.get("language", ()):
        req_lang = item["value"]["language"]
        if student_langs_raw is None:
            outcome, reason = "unknown", f"Posting requires {req_lang}; applicant languages not specified."
        elif req_lang in student_langs:
            outcome, reason = "passes", f"Applicant speaks required language ({req_lang})."
        else:
            outcome, reason = "conflict", f"Posting requires {req_lang}, which is not in applicant languages."
        evidence.append({"gate": "language", "outcome": outcome, "quote": item["quote"], "reason": reason})

    # 4. GPA
    student_gpa = eligibility.get("gpa")
    for item in by_type.get("gpa", ()):
        min_gpa = item["value"]["min_gpa"]
        scale = item["value"]["scale"]
        if student_gpa is None:
            continue
        sg = float(student_gpa)
        same_scale = (scale == "4.0" and sg <= 4.5) or (scale == "100" and sg >= 50)
        if not same_scale:
            outcome, reason = "unknown", "GPA scales differ; verify minimum GPA requirement."
        elif sg < min_gpa:
            outcome, reason = "conflict", f"Applicant GPA ({sg}) is below stated minimum ({min_gpa})."
        else:
            outcome, reason = "passes", f"Applicant GPA ({sg}) meets stated minimum ({min_gpa})."
        evidence.append({"gate": "gpa", "outcome": outcome, "quote": item["quote"], "reason": reason})

    # 5. Grad window, enrollment return-to-school, year_in_school
    student_grad = eligibility.get("graduation")
    grad_ym = _str_to_ym(student_grad) if isinstance(student_grad, str) else None
    for item in by_type.get("grad_window", ()):
        if grad_ym is None:
            continue
        min_s = item["value"].get("min_ym")
        max_s = item["value"].get("max_ym")
        min_ym = _str_to_ym(min_s) if min_s else None
        max_ym = _str_to_ym(max_s) if max_s else None
        if (min_ym is not None and grad_ym < min_ym) or (max_ym is not None and grad_ym > max_ym):
            outcome, reason = "conflict", "Applicant graduation date falls outside the posting's graduation window."
        else:
            outcome, reason = "passes", "Applicant graduation date falls within the posting's graduation window."
        evidence.append({"gate": "grad_window", "outcome": outcome, "quote": item["quote"], "reason": reason})

    for item in by_type.get("enrollment", ()):
        val = item["value"]
        rule = val.get("rule")
        term_end = _str_to_ym(val["term_end"]) if val.get("term_end") else None
        if grad_ym is not None and term_end is not None:
            if rule == "must_return" and grad_ym <= term_end:
                outcome, reason = "conflict", "Applicant graduates before or at internship end and cannot return to school."
            elif rule == "enrolled_during" and grad_ym < term_end:
                outcome, reason = "conflict", "Applicant graduates before the internship ends."
            else:
                outcome, reason = "passes", "Applicant graduation date is after the internship term."
        else:
            outcome, reason = "unknown", "Check the additional enrollment condition with the employer."
        evidence.append({"gate": "enrollment", "outcome": outcome, "quote": item["quote"], "reason": reason})

    for item in by_type.get("year_in_school", ()):
        val = item["value"]
        term_end = _str_to_ym(val["term_end"]) if val.get("term_end") else None
        not_spring = val.get("not_graduating_spring")
        if grad_ym is not None:
            if not_spring and (not_spring * 12 + 3) <= grad_ym <= (not_spring * 12 + 6):
                outcome, reason = "conflict", f"Posting excludes Spring {not_spring} graduates."
            elif term_end is not None and grad_ym <= term_end:
                outcome, reason = "conflict", "Posting requires continuing students entering their final year after the internship."
            else:
                outcome, reason = "unknown", "Verify year-in-school requirement with employer."
            evidence.append({"gate": "year_in_school", "outcome": outcome, "quote": item["quote"], "reason": reason})

    # 6. Clearance
    citizenship = eligibility.get("citizenship")
    for item in by_type.get("clearance", ()):
        if citizenship is None:
            continue
        if mixed:
            outcome, reason = "unknown", "Check which location the security clearance rule applies to."
        elif citizenship == "us_citizen":
            outcome, reason = "passes", "US citizen satisfies US security clearance citizenship requirement."
        else:
            outcome, reason = "conflict", "US security clearance requires US citizenship."
        evidence.append({"gate": "clearance", "outcome": outcome, "quote": item["quote"], "reason": reason})

    # 7. Text-extracted citizenship, sponsorship, degree backups (only when feed tag didn't already conflict/resolve)
    tags = row.get("tags") or {}
    if citizenship is not None and "citizenship" not in tags:
        for item in by_type.get("citizenship", ()):
            rule = item["value"]["rule"]
            if mixed:
                outcome, reason = "unknown", "Check which location the citizenship rule applies to."
            elif rule == "us_citizen_or_pr":
                if citizenship in ("us_citizen", "us_permanent_resident"):
                    outcome, reason = "passes", "US citizen or permanent resident satisfies the quoted requirement."
                else:
                    outcome, reason = "conflict", "Posting requires US citizen or permanent resident status."
            else:
                if citizenship == "us_citizen":
                    outcome, reason = "passes", "US citizen satisfies the quoted requirement."
                else:
                    outcome, reason = "conflict", "Posting requires US citizenship."
            evidence.append({"gate": "citizenship", "outcome": outcome, "quote": item["quote"], "reason": reason})

    if eligibility.get("needs_sponsorship") is True and (
        "sponsorship" not in tags or tags["sponsorship"].get("v") == "unknown" or row.get("tag_status") == "pending"
    ):
        for item in by_type.get("sponsorship", ()):
            if mixed:
                outcome, reason = "unknown", "Check which location the sponsorship rule applies to."
            else:
                outcome, reason = "conflict", "Posting states visa sponsorship is not available."
            evidence.append({"gate": "needs_sponsorship", "outcome": outcome, "quote": item["quote"], "reason": reason})

    student_degree = eligibility.get("degree")
    if isinstance(student_degree, str) and student_degree in DEGREE_VALUES and (
        "degree" not in tags or tags["degree"].get("v") == "unknown" or row.get("tag_status") == "pending"
    ):
        for item in by_type.get("degree", ()):
            allowed = item["value"]["allowed"]
            if student_degree not in allowed:
                evidence.append({
                    "gate": "degree", "outcome": "conflict", "quote": item["quote"],
                    "reason": "Applicant degree conflicts with the quoted degree requirement.",
                })

    return evidence
