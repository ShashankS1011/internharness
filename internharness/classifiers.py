"""Title, role family, geography, and term rules adapted from the spike."""

import re

INTERN = re.compile(r"\b(?:intern(?:s|ship(?:s)?)?|co[\s–-]?op|cooperative education)\b", re.I)
NON_STUDENT = re.compile(r"\b(?:physician|medical|clinical) intern\b|\binternship\s+(?:program\s+)?(?:manager|coordinator|recruiter)\b", re.I)
FAMILIES = [
    ("Quant", r"\b(?:quant(?:itative)?|systematic trading|algorithmic trading|trading research)\b"),
    ("PM-tech", r"\b(?:product manag(?:er|ement)|product owner|technical program manag(?:er|ement)|technical product)\b"),
    ("AI/ML", r"\b(?:ml|ai|nlp|llms?|machine learning|deep learning|artificial intelligence|computer vision|generative ai|applied scientist|robot learning)\b"),
    ("Data", r"\b(?:data sci(?:ence|entist)|data analyst|data analytics|data eng(?:ineer(?:ing)?)?|analytics?|business intelligence|biostatistics|statistical programming)\b"),
    ("CS", r"\b(?:software|swe|full[ -]?stack|front[ -]?end|back[ -]?end|devops|site reliability|cyber(?:security)?|information (?:security|technology)|computer science|cloud (?:engineering|infrastructure)|systems? software|embedded (?:software|systems)|web (?:developer|development)|platform engineering|it intern(?:ship)?|security engineer|developer relations|firmware|gameplay (?:engineer|programming))\b"),
]
ROLE_RULES = [(label, re.compile(pattern, re.I)) for label, pattern in FAMILIES]
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())
US = re.compile(r"\b(?:United States(?: of America)?|USA|U\.S\.A\.?|U\.S\.|US(?=[ ,;:/-]|$)|Puerto Rico|Guam)\b|\b(?:New York|California|Texas|Massachusetts|Washington DC|Seattle|San Francisco|San Jose|Boston|Chicago|Los Angeles|Silicon Valley|Bay Area|Atlanta|Dallas|Austin|Denver|Houston|Pittsburgh|Detroit|Raleigh|Baltimore|Philadelphia|Minneapolis|New Jersey)\b", re.I)
NON_US = re.compile(r"\b(?:Canada|Toronto|Vancouver|Montr[eé]al|Ottawa|Qu[eé]bec|Waterloo, ON|India|Bangalore|Bengaluru|Hyderabad|Mumbai|Pune|Gurgaon|Chennai|United Kingdom|UK|London|Scotland|England|Ireland|Dublin|France|Paris|Germany|Munich|Berlin|Poland|Warsaw|Spain|Madrid|Netherlands|Amsterdam|Portugal|Lisbon|China|Shanghai|Beijing|Shenzhen|Taiwan|Taipei|Singapore|Japan|Tokyo|Israel|Tel Aviv|South Korea|Seoul|Australia|Sydney|Brazil|São Paulo|Mexico|Argentina|Czechia|Prague|Switzerland|Z[uü]rich|Sweden|Stockholm|Denmark|Copenhagen|Finland|Belgium|Austria|Italy|Milan|Hong Kong|Romania|Bucharest|Hungary|Budapest|Luxembourg|Malaysia|Philippines|Indonesia|Vietnam|UAE|Dubai|Egypt|South Africa|Pakistan|New Zealand)\b", re.I)
NON_US_CODES = set("CA GB UK IE FR DE PL ES NL PT CN TW SG JP IL IN KR AU BR MX AR CZ CH SE DK FI BE AT IT HK RO HU LU MY PH ID VN AE EG ZA PK NZ".split())
CITY_STATE_SUFFIX = re.compile(
    r"^\s*[\w.'’ -]+?,\s*(?P<state>[A-Z]{2})(?=\s*(?:\d{5}(?:-\d{4})?\b|\([^)]*\)\s*$|"
    r"[-–—]\s*(?i:hybrid|remote|on[- ]?site)\s*$|$))"
)


def role(title, context=""):
    for text in (title, context):
        for label, rule in ROLE_RULES:
            if rule.search(text):
                return label
    return "Other"


def geography(locations, country=""):
    if country.upper() in {"US", "USA"}:
        return "US"
    if country.upper() in NON_US_CODES:
        return "Non-US"
    seen = set()
    for place in locations:
        for part in re.split(r"[;|\n/]|\s+[•·]\s+", place):
            state_suffix = CITY_STATE_SUFFIX.match(part)
            if state_suffix and state_suffix["state"] in STATES - NON_US_CODES:
                # An unambiguous USPS code in a structured city/state label
                # takes precedence over an internationally shared city name.
                seen.add("US")
                continue
            foreign = bool(NON_US.search(part))
            state = any(code in STATES for code in re.findall(r",\s*([A-Z]{2})(?:$|\b)", part))
            explicit_us = bool(re.search(r"\b(?:United States|USA|US)\b|U\.S\.", part))
            if explicit_us or (not foreign and (state or US.search(part))):
                seen.add("US")
            if foreign:
                seen.add("Non-US")
    if len(seen) == 2:
        return "Mixed"
    return next(iter(seen), "Unknown")

def is_internship(title, employment=()):
    if NON_STUDENT.search(title):
        return False
    return any(INTERN.search(text) for text in (title, *employment) if isinstance(text, str))

def term_values(text):
    return sorted({f"{season.lower().replace('autumn', 'fall')} {year}" for season, year in
                   re.findall(r"\b(summer|spring|fall|autumn|winter)\s+(?:of\s+)?(20\d{2})\b", text, re.I)} |
                  {f"{season.lower().replace('autumn', 'fall')} {year}" for year, season in
                   re.findall(r"\b(20\d{2})\s+(summer|spring|fall|autumn|winter)\b", text, re.I)})
