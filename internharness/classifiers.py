"""Title, role family, tech scope, geography, and term rules."""

from __future__ import annotations

from dataclasses import dataclass
import re

from .places import (
    CANADIAN_PROVINCE_CODES,
    CANADIAN_PROVINCE_NAMES,
    FOREIGN_COUNTRY_NAMES,
    FOREIGN_ISO2_CODES,
    FOREIGN_ISO3_CODES,
    FOREIGN_MACRO_REGIONS,
    FOREIGN_REGION_NAMES,
    INDIAN_STATE_CODES,
    MAJOR_FOREIGN_CITIES,
    MEXICAN_STATE_PREFIXES,
    STATE_CODES_SET,
    STATE_NAME_TO_CODE,
    US_CITIES,
    US_TERRITORY_CODES_SET,
    WORLD_CITIES,
    city_key,
    normalize_state,
)

INTERN = re.compile(r"\b(?:intern(?:s|ship(?:s)?)?|co[\s–-]?op|cooperative education)\b", re.I)
NON_STUDENT = re.compile(
    r"\b(?:physician|medical|clinical) intern\b|\binternship\s+(?:program\s+)?(?:manager|coordinator|recruiter)\b",
    re.I,
)

FAMILIES = [
    ("Quant", r"\b(?:quant(?:itative)?|systematic trading|algorithmic trading|trading research)\b"),
    ("PM-tech", r"\b(?:product manag(?:er|ement)|product owner|technical program manag(?:er|ement)|technical product)\b"),
    ("AI/ML", r"\b(?:ml|ai|nlp|llms?|machine learning|deep learning|artificial intelligence|computer vision|generative ai|applied scientist|robot learning)\b"),
    ("Data", r"\b(?:data sci(?:ence|entist)|data analyst|data analytics|data eng(?:ineer(?:ing)?)?|analytics?|business intelligence|biostatistics|statistical programming)\b"),
    ("CS", r"\b(?:software|swe|full[ -]?stack|front[ -]?end|back[ -]?end|devops|site reliability|cyber(?:security)?|information (?:security|technology)|computer science|cloud (?:engineering|infrastructure)|systems? software|embedded (?:software|systems)|web (?:developer|development)|platform engineering|it intern(?:ship)?|security engineer|developer relations|firmware|gameplay (?:engineer|programming))\b"),
]
ROLE_RULES = [(label, re.compile(pattern, re.I)) for label, pattern in FAMILIES]

# Public site tech categories.
SITE_CATEGORIES = (
    "Software",
    "Data",
    "AI/ML",
    "Product",
    "Quant",
    "IT & Security",
    "Hardware & Embedded",
)

# Readable table mapping title patterns to one of the 7 public site tech categories.
# Checked in order after non-tech exclusion guardrails.
SITE_CATEGORY_TABLE: tuple[tuple[str, str], ...] = (
    (
        "Quant",
        r"\b(?:quant(?:itative)?(?:\s+(?:research(?:er)?|dev(?:eloper)?|trad(?:er|ing)|analyst|eng(?:ineer(?:ing)?)?|software|strategist|modeling|finance))?"
        r"|systematic\s+trading|algorithmic\s+trading|trading\s+(?:research|systems?|technology|dev(?:eloper)?|eng(?:ineer(?:ing)?)?))\b",
    ),
    (
        "Product",
        r"\b(?:(?:associate\s+|technical\s+|ai\s+|data\s+|digital\s+|hardware\s+|software\s+|platform\s+)?product\s+manag(?:er|ement)"
        r"|product\s+owner|technical\s+(?:project|program)(?:\s*/\s*(?:project|program))?\s+manag(?:er|ement)|\b(?:apm|tpm)\b"
        r"|(?:product|ux|ui(?:/ux)?|ux/ui|user\s+experience|design\s+systems?)\s+(?:design(?:er)?|research(?:er)?|intern(?:ship)?|co[\s-]?op)"
        r"|interaction\s+design(?:er)?"
        r"|(?:ux|ui/ux|ux/ui)\b)",
    ),
    (
        "AI/ML",
        r"\b(?:machine\s+learning|deep\s+learning|artificial\s+intelligence|computer\s+vision|natural\s+language\s+processing"
        r"|generative\s+ai|genai|agentic\s+ai|applied\s+scientist|research\s+scientist|ml\s+research|ai\s+research"
        r"|robot\s+learning|reinforcement\s+learning|foundation\s+models?|speech\s+recognition|multimodal"
        r"|algorithms?\s+(?:eng(?:ineer(?:ing)?)?|dev(?:eloper|elopment)?|research(?:er)?|intern(?:ship)?|co[\s-]?op)"
        r"|post[\s-]?training|pre[\s-]?training|\brl\b|research\s+eng(?:ineer(?:ing)?)?|applied\s+science"
        r"|(?:ai|ml|nlp|llms?)\s*(?:/\s*(?:ai|ml))?\s*(?:eng(?:ineer(?:ing)?)?|dev(?:eloper)?|scientist|research(?:er)?|intern(?:ship)?|co[\s-]?op|infrastructure|systems?|platform|modeling|software|data|product\s+analyst|solution\s+engineer|performance)"
        r"|(?:intern(?:ship)?|co[\s-]?op)\s*[-–:,]\s*(?:ai(?:/ml)?|ml|nlp|llms?)\b"
        r"|\b(?:ai/ml|ml/ai)\b)",
    ),
    (
        "Data",
        r"\b(?:data\s+sci(?:ence|entist)|data\s+eng(?:ineer(?:ing)?)?|data\s+analyst|data\s+analytics?"
        r"|analytics?\s+eng(?:ineer(?:ing)?)?|business\s+intelligence|\bbi\s+(?:analyst|dev(?:eloper)?|eng(?:ineer(?:ing)?)?|intern)"
        r"|data\s+(?:platform|infrastructure|architecture|architect|modeling|warehouse|pipeline|governance|management|ops|operations|intern(?:ship)?|co[\s-]?op)"
        r"|biostatistics|statistical\s+programming|bioinformatics|computational\s+(?:biology|science|research|cognitive)"
        r"|product\s+analyst|decision\s+science|applied\s+analytics?)\b",
    ),
    (
        "IT & Security",
        r"\b(?:cyber\s*security|cyber\b|infosec|information\s+security|application\s+security|appsec|product\s+security|cloud\s+security"
        r"|network\s+security|security\s+(?:eng(?:ineer(?:ing)?)?|analyst|operations?|ops|research(?:er)?|architect(?:ure)?|intern(?:ship)?|co[\s-]?op)"
        r"|penetration\s+test(?:er|ing)|red\s+team|blue\s+team|soc\s+analyst|threat\s+(?:intel(?:ligence)?|detection|hunting)|identity\s+(?:and|&)\s+access|\biam\b"
        r"|devops|devsecops|site\s+reliability|\bsre\b|cloud\s+(?:eng(?:ineer(?:ing)?)?|infrastructure|architect(?:ure)?|operations?|ops|platform|systems?|intern(?:ship)?)"
        r"|network\s+(?:eng(?:ineer(?:ing)?)?|operations?|admin(?:istrator)?|architect|intern(?:ship)?)"
        r"|digital\s+transformation|technology\s+(?:intern(?:ship)?|co[\s-]?op|analyst)|tech\s+(?:intern(?:ship)?|incubation)"
        r"|\bit\s+contact\s+support|(?:intern(?:ship)?|co[\s-]?op)\s*[-–—,:]\s*technology\b|network(?:ing)?\s+technician|\bnetworking\b(?!\s+(?:event|strategy|reception|night|session))|digital\s+solutions"
        r"|information\s+technology|enterprise\s+technology|\bit\s+(?:intern(?:ship)?|co[\s-]?op|operations?|support|service\s+desk|help\s*desk|infrastructure|systems?|security|eng(?:ineer(?:ing)?)?|analyst|admin(?:istrator)?|applications?|architect(?:ure)?|networking|cloud|desktop)"
        r"|(?:help\s*desk|service\s+desk|desktop\s+support|tech(?:nical)?\s+support)\s+(?:intern(?:ship)?|co[\s-]?op|analyst|specialist|technician)"
        r"|systems?\s+admin(?:istrator|istration)?|sysadmin|database\s+admin(?:istrator|istration)?|\bdba\b|linux\s+admin"
        r"|infrastructure\s+(?:eng(?:ineer(?:ing)?)?|intern(?:ship)?|co[\s-]?op))\b",
    ),
    (
        "Hardware & Embedded",
        r"\b(?:embedded(?:\s+(?:software|systems?|eng(?:ineer(?:ing)?)?|linux|firmware|dev(?:eloper)?|intern(?:ship)?))?"
        r"|firmware|rtos|microcontroller|fpga|asic|vlsi|\brtl\b|verilog|systemverilog|soc\s+(?:design|verification|architecture)"
        r"|silicon(?:\s+(?:eng(?:ineer(?:ing)?)?|design|validation|verification|architect(?:ure)?|intern(?:ship)?))?"
        r"|semiconductor\s+(?:eng(?:ineer(?:ing)?)?|device|design|test|process|intern(?:ship)?)"
        r"|hardware(?:\s+(?:eng(?:ineer(?:ing)?)?|design|test|validation|verification|systems?|intern(?:ship)?|co[\s-]?op))?"
        r"|electrical\s+(?:&|and)?\s*(?:computer\s+)?eng(?:ineer(?:ing)?)?|computer\s+eng(?:ineer(?:ing)?)?"
        r"|electronics?\s+eng(?:ineer(?:ing)?)?|pcb\s+design|board\s+design|analog\s+(?:design|ic|circuit|eng(?:ineer(?:ing)?)?)"
        r"|digital\s+(?:design|ic|circuit)\s+eng(?:ineer(?:ing)?)?|mixed[\s-]signal|rf\s+(?:eng(?:ineer(?:ing)?)?|design|hardware|ic)"
        r"|physical\s+design|layout\s+design|design\s+verification|formal\s+verification|pre[\s-]?silicon|post[\s-]?silicon"
        r"|robotics?(?:\s+(?:eng(?:ineer(?:ing)?)?|software|systems?|perception|autonomy|intern(?:ship)?|co[\s-]?op))?"
        r"|mechatronics?|autonomy\s+eng(?:ineer(?:ing)?)?|autonomous\s+(?:systems?|vehicles?|driving)\s+eng(?:ineer(?:ing)?)?"
        r"|avionics?|gnc\s+eng(?:ineer(?:ing)?)?|photonics?\s+eng(?:ineer(?:ing)?)?|quantum\s+(?:hardware|computing|compilation|eng(?:ineer(?:ing)?)?)"
        r"|(?:test|validation|verification)\s+eng(?:ineer(?:ing)?)?"
        r"|(?:camera|imaging|vision)\s+systems?|systems?\s+eng(?:ineer(?:ing)?)?|power\s+electronics?"
        r"|chip\s+(?:architecture|design|eng(?:ineer(?:ing)?)?)|\bdft\b|design[\s-]for[\s-]test|\bams\s+(?:cad|design|circuit|eng(?:ineer(?:ing)?)?)"
        r"|\bgnc\b|\bhpc\b|\bcpu\b|\bgpu\b|risc[\s-]?v|\b5g\b|systems?\s+test(?:ing)?"
        r"|electrical(?:\s+[a-z]+)?\s+eng(?:ineer(?:ing)?)?|electrical\s+(?:intern(?:ship)?|co[\s-]?op)"
        r"|(?:instrumentation\s*(?:&|and)\s*)?controls?\s+eng(?:ineer(?:ing)?)?|autonomy|autonomous|perception)\b",
    ),
    (
        "Software",
        r"\b(?:software|\bswe\b|\bsde\b|full[\s-]?stack|front[\s-]?end|back[\s-]?end"
        r"|web\s+(?:dev(?:eloper|elopment)?|eng(?:ineer(?:ing)?)?)|mobile\s+(?:dev(?:eloper|elopment)?|eng(?:ineer(?:ing)?)?)"
        r"|(?:ios|android)\s+(?:dev(?:eloper|elopment)?|eng(?:ineer(?:ing)?)?|intern(?:ship)?)"
        r"|computer\s+science|platform\s+eng(?:ineer(?:ing)?)?|distributed\s+systems?|compiler\s+eng(?:ineer(?:ing)?)?"
        r"|graphics\s+(?:eng(?:ineer(?:ing)?)?|programmer|programming)|gameplay\s+(?:eng(?:ineer(?:ing)?)?|programmer|programming)"
        r"|game\s+(?:dev(?:eloper|elopment)?|eng(?:ineer(?:ing)?)?|programmer|programming|research\s*&\s*development)"
        r"|developer\s+(?:relations|experience|advocate|tools?|productivity)|devrel"
        r"|solutions?\s+eng(?:ineer(?:ing)?)?|forward\s+deployed\s+eng(?:ineer(?:ing)?)?|release\s+eng(?:ineer(?:ing)?)?"
        r"|build\s+eng(?:ineer(?:ing)?)?|automation\s+eng(?:ineer(?:ing)?)?|qa\s+(?:automation|eng(?:ineer(?:ing)?)?|intern(?:ship)?)"
        r"|quality\s+assurance\s+(?:eng(?:ineer(?:ing)?)?|analyst|intern(?:ship)?)|\bsdet\b"
        r"|applications?\s+(?:dev(?:eloper|elopment)?|eng(?:ineer(?:ing)?)?)|systems?\s+(?:software|dev(?:eloper|elopment)?|programmer)"
        r"|(?:intern\s+|student\s+|summer\s+|spring\s+|fall\s+)?(?:dev(?:eloper)?|programmer)\b"
        r"|programming\s+(?:intern|eng(?:ineer(?:ing)?)?)|website\s+dev(?:eloper|elopment)?|coding\s+intern|salesforce\s+dev(?:eloper)?|servicenow\s+dev(?:eloper)?|sap\s+dev(?:eloper)?)\b",
    ),
)
SITE_CATEGORY_RULES = tuple((cat, re.compile(pat, re.I)) for cat, pat in SITE_CATEGORY_TABLE)

# Core technical role titles that remain in scope even when working on a business domain.
_CORE_TECH_ROLE_RE = re.compile(
    r"\b(?:software\s+(?:eng(?:ineer(?:ing)?)?|dev(?:eloper|elopment)?)"
    r"|machine\s+learning\s+(?:eng(?:ineer(?:ing)?)?|research(?:er)?|scientist|intern)"
    r"|deep\s+learning\s+(?:eng(?:ineer(?:ing)?)?|research(?:er)?|software|intern)"
    r"|ai\s+(?:eng(?:ineer(?:ing)?)?|dev(?:eloper)?|research(?:er)?|scientist|software|solution\s+engineer)"
    r"|data\s+(?:scientist|science|eng(?:ineer(?:ing)?)?)"
    r"|security\s+eng(?:ineer(?:ing)?)?|devops\s+eng(?:ineer(?:ing)?)?|site\s+reliability"
    r"|embedded\s+(?:software|systems?|eng(?:ineer(?:ing)?)?)|firmware\s+eng(?:ineer(?:ing)?)?"
    r"|robotics?\s+(?:eng(?:ineer(?:ing)?)?|software)|hardware\s+eng(?:ineer(?:ing)?)?"
    r"|electrical\s+eng(?:ineer(?:ing)?)?|computer\s+eng(?:ineer(?:ing)?)?"
    r"|quantitative\s+(?:research(?:er)?|dev(?:eloper)?|trad(?:er|ing)|analyst)"
    r"|product\s+design(?:er)?|ux\s+design(?:er)?|ux\s+research(?:er)?)\b",
    re.I,
)

# Non-tech roles that stay out of scope even if a tech keyword appears in the title or department.
_NON_TECH_EXCLUSION_RE = re.compile(
    r"\b(?:(?:product|digital|brand|growth|content|field|segment|influencer|technical|event|social\s+media|email|performance|channel|partner|integrated|demand\s+gen(?:eration)?)\s+marketing"
    r"|marketing\s+(?:intern(?:ship)?|co[\s-]?op|analytics?|analyst|data\s+analyst|operations?|specialist|coordinator|communications?|strategy)"
    r"|marketing\s*,\s*global\s+software"
    r"|social\s+media|public\s+relations|strategic\s+communications?|corporate\s+communications?"
    r"|(?:tech(?:nical)?|software|cyber\s*security|cloud|ai|inside|field|outbound|enterprise|commercial|solutions?)\s+sales"
    r"|sales\s+(?:intern(?:ship)?|co[\s-]?op|cyber\s*security|analytics?|analyst|operations?|enablement|engineering\s+sales|development|representative|associate)"
    r"|business\s+development|account\s+(?:executive|manager)|go[\s-]to[\s-]market|\bgtm\b"
    r"|human\s+resources|\bhr\s+(?:intern(?:ship)?|co[\s-]?op|operations?|generalist|analytics?|analyst|coordinator|partner)"
    r"|talent\s+acquisition|recruiting\s+intern|people\s+(?:operations?|analytics?)"
    r"|legal\s+(?:intern(?:ship)?|ai\s+enablement|counsel|operations?)|paralegal|attorney"
    r"|supply\s+chain|procurement|sourcing|purchasing|logistics|warehouse|inventory|freight|transportation\s+planning"
    r"|front[\s-]?end\s+materials|materials?\s+procurement"
    r"|pharmacy|pharmacist|nursing|nurse|clinical\s+(?:research|operations?|trial|intern)|medical\s+affairs|dental|veterinary"
    r"|retail\s+(?:intern|store|management|operations?)|store\s+(?:manager|operations?|intern)|merchandising|hospitality|culinary|food\s+service"
    r"|(?:accounting|audit|tax|treasury|corporate\s+finance|investment\s+banking|private\s+equity|wealth\s+management|actuarial|underwriting|financial\s+planning|fp&a|credit\s+risk)\b"
    r"|finance\s*(?:&|and)\s*(?:ai|analytics?|data|reporting|accounting)"
    r"|finance\s+reporting|energy\s*(?:&|and)\s*infrastructure|industrial\s*(?:&|and)\s*systems|business\s+systems"
    r"|(?:radiology|radiologic|surgical|pharmacy|lab(?:oratory)?|veterinary|vet|sterile\s+processing|patient\s+care|ultrasound|x[\s-]?ray|mri|ct)\s+tech(?:nician|nologist)?"
    r"|buildings?\s*(?:&|and)\s*systems"
    r"|financial\s+(?:analyst|data\s+analyst|reporting)"
    r"|(?:mechanical|civil|structural|chemical|environmental|geotechnical|mining|petroleum|metallurgical|agricultural|industrial|manufacturing|packaging|process|plant|construction|roadway|traffic|bridge|water\s+resources?|hvac|facilities|biomedical)\s+eng(?:ineer(?:ing)?)?"
    r"|field\s+eng(?:ineer(?:ing)?)?\s+intern.*(?:civil|construction|heavy)"
    r"|graphic\s+design|interior\s+design|fashion\s+design|photographer|videographer|journalism|editorial)\b",
    re.I,
)

_ROLE_FAMILY_FALLBACK = {
    "Quant": "Quant",
    "AI/ML": "AI/ML",
    "Data": "Data",
    "PM-tech": "Product",
    "CS": "Software",
}


def site_category(title: str, role_family: str = "") -> str | None:
    """Return one of the 7 public site tech categories, or None if out of scope."""
    if not isinstance(title, str) or not title.strip():
        return None
    if _NON_TECH_EXCLUSION_RE.search(title) and not _CORE_TECH_ROLE_RE.search(title):
        return None
    for category, rule in SITE_CATEGORY_RULES:
        if rule.search(title):
            return category
    if role_family in _ROLE_FAMILY_FALLBACK and not _NON_TECH_EXCLUSION_RE.search(title):
        return _ROLE_FAMILY_FALLBACK[role_family]
    return None


# --- Geography classification ---

STATES = STATE_CODES_SET
NON_US_CODES = FOREIGN_ISO2_CODES

_PLACEHOLDER_LOC_RE = re.compile(r"^\s*(?:\d+\s+locations?|multiple\s+locations?|various\s+locations?)\s*$", re.I)
_GENERIC_UNKNOWN_RE = re.compile(
    r"^\s*(?:remote|hybrid|on[\s-]?site|onsite|in[\s-]?office|office|headquarters|hq|main\s+office|"
    r"corporate\s+office|flexible|tbd|n/?a|worldwide|global|international|anywhere)\s*$",
    re.I,
)
_EXPLICIT_US_RE = re.compile(
    r"\b(?:United\s+States(?:\s+of\s+America)?|U\.S\.A\.?|U\.S\.|Puerto\s+Rico|Guam|U\.S\.\s+Virgin\s+Islands)\b"
    r"|(?-i:\bUSA\b)|(?:\(USA\))|(?:\(US\))"
    r"|(?:^|[\s,;:/(|–-])(?-i:US)(?=[\s,;:/.)|–-]|$)"
    r"|\bremote\s*(?:[-–—:,/()]\s*)?(?:us|usa|u\.s\.a?\.?|united\s+states)\b"
    r"|\b(?:us|usa|u\.s\.a?\.?|united\s+states)\s*(?:[-–—:,/()]\s*)?remote\b",
    re.I,
)
_STATE_NAMES_PATTERN = "|".join(
    sorted((re.escape(name) for name in STATE_NAME_TO_CODE), key=len, reverse=True)
)
_STATE_NAME_RE = re.compile(rf"\b(?P<state>{_STATE_NAMES_PATTERN})\b", re.I)
_WASHINGTON_DC_RE = re.compile(r"\bwashington\s*,?\s*d\.?\s*c\.?\b", re.I)

_FOREIGN_COUNTRIES_PATTERN = "|".join(
    sorted(
        (
            r"(?<!new\s)mexico" if name == "mexico" else re.escape(name)
            for name in FOREIGN_COUNTRY_NAMES
            if len(name) > 2
        ),
        key=len,
        reverse=True,
    )
)
_FOREIGN_COUNTRY_RE = re.compile(rf"\b(?:{_FOREIGN_COUNTRIES_PATTERN})\b", re.I)


def _foreign_country_in(text: str) -> bool:
    """True when a foreign country name stands as its own place.

    A country word inside a name ("Beth Israel Lahey Health") does not count. The word
    must start the text, follow a separator, or end the text ("Kuala Lumpur Malaysia").
    """
    for m in _FOREIGN_COUNTRY_RE.finditer(text):
        before = text[: m.start()].rstrip()
        after = text[m.end():].lstrip()
        if not before or before[-1] in ",;/|(.-–—:" or not after or after[0] in ",;/|)-–—:":
            return True
    return False
_FOREIGN_UK_UAE_RE = re.compile(r"(?:^|[\s,;:/(|–-])(?-i:UK|UAE)(?=[\s,;:/)|–-]|$)")
_FOREIGN_ISO3_RE = re.compile(
    r"(?:^|[\s,;:/(|–-])(?P<iso3>" + "|".join(sorted(FOREIGN_ISO3_CODES)) + r")(?=[\s,;:/)|–-]|$)"
)
_FOREIGN_MACRO_RE = re.compile(
    r"\b(?:" + "|".join(sorted((re.escape(r) for r in FOREIGN_MACRO_REGIONS), key=len, reverse=True)) + r")\b",
    re.I,
)
_FOREIGN_REGION_RE = re.compile(
    r"\b(?:" + "|".join(sorted((re.escape(r) for r in FOREIGN_REGION_NAMES), key=len, reverse=True)) + r")\b",
    re.I,
)
_CANADIAN_PROVINCE_NAME_RE = re.compile(
    r"\b(?:" + "|".join(sorted((re.escape(p) for p in CANADIAN_PROVINCE_NAMES), key=len, reverse=True)) + r")\b",
    re.I,
)
_CANADIAN_PROVINCE_CODE_RE = re.compile(
    r"(?:,\s*|[-–—]\s*)(?P<prov>" + "|".join(sorted(CANADIAN_PROVINCE_CODES)) + r")(?=\s*(?:[,;/)|–-]|$|\bCanada\b))",
)
_CA_PROVINCE_PREFIX_RE = re.compile(
    r"^\s*CA\s*[-–—]\s*(?:" + "|".join(sorted(CANADIAN_PROVINCE_CODES)) + r"|Ontario\s*[-–—]\s*[A-Za-z])\b",
    re.I,
)
_IN_STATE_PREFIX_RE = re.compile(
    r"^\s*IN\s*[-–—]\s*(?:" + "|".join(sorted(INDIAN_STATE_CODES)) + r")\s*[-–—]",
)
_MX_STATE_PREFIX_RE = re.compile(
    r"^\s*(?:" + "|".join(sorted(MEXICAN_STATE_PREFIXES)) + r")\s*[-–—]\s*[A-Za-z]",
)
_GERMAN_STREET_RE = re.compile(r"\b(?:strasse|straße|str\.\s*\d+)\b", re.I)

# Structured City, ST (allows trailing street address, ZIP, parenthetical, or dash descriptor).
_CITY_COMMA_STATE_RE = re.compile(
    r"(?P<city>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ0-9.'’ -]{1,45}?),\s*(?P<state>[A-Z]{2})(?=[\s,;:/)|–-]|$)"
)
# Space-separated City ST (no comma): e.g. "Torrance CA", "Brighton MI", "Kansas City MO", "Plano TX 75024".
_CITY_SPACE_STATE_RE = re.compile(
    r"^(?:.*,\s*)?(?P<city>[A-Za-z][A-Za-z.'’-]+(?:\s+[A-Za-z][A-Za-z.'’-]+){0,3})\s+(?P<state>[A-Z]{2})"
    r"(?=\s*(?:\d{5}(?:-\d{4})?\b|\([^)]*\)\s*$|[-–—/]\s*(?i:hybrid|remote|on[\s-]?site|onsite)\s*$|$))"
)
# Prefix ST-City or ST - City or ST, City: e.g. "OH-Delta", "WI-Milwaukee", "VA, Portsmouth".
_STATE_PREFIX_RE = re.compile(
    r"^\s*(?:(?:US|USA)\s*[-–—:,]\s*)?(?P<state>[A-Z]{2})\s*(?:[-–—]\s*|,\s*)(?P<rest>[A-Za-z0-9][\w .'’()/,~&#-]*)\s*$"
)
# Prefix "ST City" where City is a known US city (e.g. "MA Boston - PanAgora").
_STATE_SPACE_CITY_RE = re.compile(
    r"^\s*(?P<state>[A-Z]{2})\s+(?P<rest>[A-Za-z][\w .'’-]+)"
)
_CITY_STATE_SUFFIX_RE = re.compile(r"^(?P<city>[A-Za-z][A-Za-z .'’]{2,40}?)\s*[-_ ]\s*(?P<state>[A-Z]{2})(?:\s*-\s*\d{1,4})?\s*$")
_STATE_ZIP_RE = re.compile(r"(?:^|[\s,])(?P<state>[A-Z]{2})\s*,?\s*\d{5}(?:-\d{4})?\b")
_REMOTE_STATE_RE = re.compile(r"^\s*remote\s*[-–—:,/\s]\s*(?P<state>[A-Z]{2})\s*$", re.I)
_US_PREFIX_STATE_RE = re.compile(r"\b(?:US|USA)\s*[-–—.]\s*(?P<state>[A-Z]{2})(?=\s*[-–—.,\s]|$)")
_FOREIGN_ISO2_PREFIX_RE = re.compile(r"^\s*(?P<cc>[A-Z]{2})\s*[-–—]\s*[A-Za-z]")

_US_CITY_WORD_RE = re.compile(
    r"\b(?P<city>" + "|".join(sorted((re.escape(c) for c in US_CITIES), key=len, reverse=True)) + r")\b",
    re.I,
)
_MAJOR_FOREIGN_CITY_RE = re.compile(
    r"\b(?P<city>" + "|".join(sorted((re.escape(c) for c in MAJOR_FOREIGN_CITIES), key=len, reverse=True)) + r")\b",
    re.I,
)

_AMBIGUOUS_STATE_COUNTRY_CODES = frozenset({"CA", "DE", "IN", "CO", "IL", "ID"})
_SPACE_STATE_STOPWORDS = frozenset({"OR", "IN", "ME", "HI", "OK", "ID", "LA", "DE"})
_NON_CITY_PREFIX_WORDS = frozenset({
    "remote", "hybrid", "onsite", "on-site", "office", "headquarters", "campus", "area",
    "region", "location", "locations", "multiple", "various", "any", "all", "flexible",
    "main", "corporate", "general", "building", "suite", "floor", "store", "branch",
})
_WORK_MODE_ONLY_RE = re.compile(r"^\s*(?:hybrid|remote|on[\s-]?site|onsite|in[\s-]?office)\s*$", re.I)
_TRAILING_NOISE_RE = re.compile(
    r"\s+(?:area|metro(?:\s+area)?|based|office|offices|general\s+offices|campus|headquarters|hq|site|city|hub)$",
    re.I,
)
_ONTARIO_CA_CITY_RE = re.compile(r"^(?:.*\s-\s+)?ontario,\s*CA\b", re.I)


@dataclass(frozen=True)
class GeographyResult:
    flag: str
    us_locations: tuple[str, ...]
    states: tuple[str, ...]


def is_placeholder_location(value: str | None) -> bool:
    if not isinstance(value, str) or not value.strip():
        return True
    return bool(_PLACEHOLDER_LOC_RE.fullmatch(value.strip()))


def _standalone_country_kind(token: str) -> str | None:
    """Return 'US' or 'Non-US' if token is strictly a standalone country code or country name."""
    raw = token.strip()
    if not raw:
        return None
    low = city_key(raw)
    if low in {"us", "usa", "u s", "u s a", "united states", "united states of america"}:
        return "US"
    if len(raw) == 2 and raw.isalpha():
        up = raw.upper()
        if up == "US":
            return "US"
        if up in FOREIGN_ISO2_CODES:
            return "Non-US"
        return None
    if len(raw) == 3 and raw.isalpha() and raw.upper() in FOREIGN_ISO3_CODES:
        return "Non-US"
    if low in FOREIGN_COUNTRY_NAMES:
        return "Non-US"
    return None


def _lookup_foreign_city(name: str) -> str | None:
    k = city_key(name)
    return WORLD_CITIES.get(k) or MAJOR_FOREIGN_CITIES.get(k)


def _find_foreign_city_in_text(text: str, *, include_major: bool = True) -> str | None:
    """Return foreign country code if any token in text is a world city (or major foreign city)."""
    tokens = re.split(r"[,;/|()–—]+|\s+-\s+|\s+-\s*(?=\d)", text)
    for raw_tok in tokens:
        tok = raw_tok.strip()
        if not tok:
            continue
        k = city_key(tok)
        if k in STATE_NAME_TO_CODE:
            continue
        if k in WORLD_CITIES:
            return WORLD_CITIES[k]
        if include_major and k in MAJOR_FOREIGN_CITIES:
            return MAJOR_FOREIGN_CITIES[k]
        stripped = _TRAILING_NOISE_RE.sub("", tok).strip()
        if stripped and stripped != tok:
            k2 = city_key(stripped)
            if k2 in WORLD_CITIES:
                return WORLD_CITIES[k2]
            if include_major and k2 in MAJOR_FOREIGN_CITIES:
                return MAJOR_FOREIGN_CITIES[k2]
        words = tok.split()
        if len(words) >= 2:
            for n in (2, 1):
                if len(words) >= n:
                    cand = city_key(" ".join(words[:n]))
                    if cand in WORLD_CITIES:
                        return WORLD_CITIES[cand]
                    if include_major and cand in MAJOR_FOREIGN_CITIES:
                        return MAJOR_FOREIGN_CITIES[cand]
    if include_major:
        m = _MAJOR_FOREIGN_CITY_RE.search(city_key(text))
        if m:
            return MAJOR_FOREIGN_CITIES[m.group("city")]
    return None


def _find_us_city(text: str) -> str | None:
    """Return US state code if text contains an unambiguous US city."""
    cleaned = re.sub(r"_\d{5}(?:-\d{4})?\b", "", text)
    folded = city_key(cleaned)
    m = _US_CITY_WORD_RE.search(folded)
    if m:
        return US_CITIES[m.group("city")]
    return None


def _extract_us_states_from_text(text: str) -> set[str]:
    states: set[str] = set()
    dc_match = bool(_WASHINGTON_DC_RE.search(text) or re.search(r"\bdistrict\s+of\s+columbia\b", text, re.I))
    if dc_match:
        states.add("DC")
    for m in _STATE_NAME_RE.finditer(text):
        code = STATE_NAME_TO_CODE.get(m.group("state").lower())
        if code == "WA" and dc_match and not re.search(r"\bwashington\s+state\b", text, re.I):
            continue
        if code:
            states.add(code)
    for m in _US_PREFIX_STATE_RE.finditer(text):
        st = m.group("state")
        if st in STATE_CODES_SET:
            states.add(st)
    for m in _CITY_COMMA_STATE_RE.finditer(text):
        st = m.group("state")
        if st in STATE_CODES_SET:
            city_cc = _lookup_foreign_city(m.group("city"))
            if not (st in _AMBIGUOUS_STATE_COUNTRY_CODES and city_cc == st):
                states.add(st)
    m_pre = _STATE_PREFIX_RE.match(text)
    if m_pre and m_pre.group("state") in STATE_CODES_SET:
        st = m_pre.group("state")
        first_seg = re.split(r"[-–—,/]", m_pre.group("rest"))[0].strip()
        if not (st in _AMBIGUOUS_STATE_COUNTRY_CODES and _lookup_foreign_city(first_seg) == st):
            states.add(st)
    m_rem = _REMOTE_STATE_RE.match(text)
    if m_rem and m_rem.group("state").upper() in STATE_CODES_SET:
        states.add(m_rem.group("state").upper())
    m_sp = _CITY_SPACE_STATE_RE.match(text)
    if m_sp and m_sp.group("state") in STATE_CODES_SET:
        st = m_sp.group("state")
        city = m_sp.group("city").strip()
        has_zip = bool(re.search(rf"\b{st}\s+\d{{5}}\b", text))
        if has_zip or (st not in _SPACE_STATE_STOPWORDS and city.lower() not in _NON_CITY_PREFIX_WORDS):
            if not (st in _AMBIGUOUS_STATE_COUNTRY_CODES and _lookup_foreign_city(city) == st):
                states.add(st)
    return states


def _extract_us_subparts_from_mixed(text: str) -> tuple[list[str], set[str]]:
    """Split a comma/'or'-joined mixed string and return only the US subparts and states."""
    subparts = [p.strip() for p in re.split(r",|\bor\b", text, flags=re.I) if p.strip()]
    us_parts: list[str] = []
    states: set[str] = set()
    for sp in subparts:
        if _foreign_country_in(sp) or _FOREIGN_UK_UAE_RE.search(sp) or _FOREIGN_ISO3_RE.search(sp):
            continue
        if _find_foreign_city_in_text(sp):
            continue
        st = normalize_state(sp) or _find_us_city(sp)
        if st:
            us_parts.append(sp)
            states.add(st)
    return list(dict.fromkeys(us_parts)), states


def _classify_single_part(part: str) -> tuple[str, set[str], str]:
    """Classify one location segment into ('US'|'Non-US'|'Mixed'|'Unknown', states, display_text)."""
    text = " ".join(part.split()).strip(" ,;-|/")
    if not text or is_placeholder_location(text) or _GENERIC_UNKNOWN_RE.fullmatch(text):
        return "Unknown", set(), ""

    # 1. Explicit US country markers (e.g. "United States", "USA", "US-CA-Santa Clara", "Remote - US").
    has_explicit_us = bool(_EXPLICIT_US_RE.search(text))
    has_foreign_country = bool(
        _foreign_country_in(text) or _FOREIGN_UK_UAE_RE.search(text) or _FOREIGN_ISO3_RE.search(text)
    )
    if has_explicit_us:
        if has_foreign_country:
            us_parts, states = _extract_us_subparts_from_mixed(text)
            if not states:
                states = _extract_us_states_from_text(text)
            display = "; ".join(us_parts) if us_parts else "United States"
            return "Mixed", states, display
        states = _extract_us_states_from_text(text)
        if not states:
            us_city_st = _find_us_city(text)
            if us_city_st:
                states.add(us_city_st)
        return "US", states, text

    # 2. Foreign country-subdivision prefixes (CA-ON, CA-BC, CA-NS, IN-KA, NLE-Apodaca).
    if _CA_PROVINCE_PREFIX_RE.match(text) or _IN_STATE_PREFIX_RE.match(text) or _MX_STATE_PREFIX_RE.match(text):
        return "Non-US", set(), ""

    # 3. Canadian provinces (e.g. "Brampton, Ontario, CA", "Toronto, ON, CA", "Sparwood, BC", "London, ON").
    has_canadian_prov_code = bool(_CANADIAN_PROVINCE_CODE_RE.search(text))
    has_canadian_prov_name = bool(_CANADIAN_PROVINCE_NAME_RE.search(text)) and not bool(
        _ONTARIO_CA_CITY_RE.match(text)
    )
    if has_canadian_prov_code or has_canadian_prov_name:
        return "Non-US", set(), ""

    # 4. Explicit foreign country, ISO-3 code, macro region, or foreign-only subdivision.
    # Unambiguous "City, ST" (e.g. "Lebanon, OH") is US when no foreign marker follows the state.
    m_unambig_us = _CITY_COMMA_STATE_RE.match(text)
    if (
        m_unambig_us
        and m_unambig_us.group("state") in STATE_CODES_SET - _AMBIGUOUS_STATE_COUNTRY_CODES
        and not _foreign_country_in(text[m_unambig_us.end():])
        and not _FOREIGN_ISO3_RE.search(text[m_unambig_us.end():])
    ):
        return "US", {m_unambig_us.group("state")}, text

    has_foreign_macro = bool(_FOREIGN_MACRO_RE.search(text))
    has_foreign_region = bool(_FOREIGN_REGION_RE.search(text))
    if has_foreign_country or has_foreign_macro or has_foreign_region:
        # Check for comma-joined mixed strings like "London, England, New York, New York".
        explicit_state_names = {
            STATE_NAME_TO_CODE[m.group("state").lower()]
            for m in _STATE_NAME_RE.finditer(text)
        }
        if explicit_state_names:
            us_parts, states = _extract_us_subparts_from_mixed(text)
            states |= explicit_state_names
            return "Mixed", states, "; ".join(us_parts) if us_parts else text
        return "Non-US", set(), ""

    # 5. Foreign ISO-2 prefix not colliding with US states (e.g. "IT-FI-FLORENCE", "CH - Adliswil").
    m_fpre = _FOREIGN_ISO2_PREFIX_RE.match(text)
    if m_fpre:
        cc = m_fpre.group("cc")
        if cc in FOREIGN_ISO2_CODES and cc not in STATE_CODES_SET:
            return "Non-US", set(), ""

    # 5a. "Bloomington-MN", "LosAltos_CA", "Newport Beach CA-700": a US state code glued to the city's end.
    m_suffix = _CITY_STATE_SUFFIX_RE.match(text)
    if m_suffix and m_suffix.group("state") in STATE_CODES_SET - _AMBIGUOUS_STATE_COUNTRY_CODES:
        if not _find_foreign_city_in_text(m_suffix.group("city")):
            return "US", {m_suffix.group("state")}, text

    # 5b. "City ST, 12345" or "City ST 12345": a US state code next to a 5-digit ZIP.
    m_zip = _STATE_ZIP_RE.search(text)
    if m_zip and m_zip.group("state") in STATE_CODES_SET - _AMBIGUOUS_STATE_COUNTRY_CODES:
        return "US", {m_zip.group("state")}, text

    # 6. Structured City, ST (comma before 2-letter code).
    comma_matches = list(_CITY_COMMA_STATE_RE.finditer(text))
    if comma_matches:
        us_st: set[str] = set()
        saw_foreign = False
        for m in comma_matches:
            st = m.group("state")
            city = m.group("city").strip()
            city_cc = _lookup_foreign_city(city)
            if st in STATE_CODES_SET or st in US_TERRITORY_CODES_SET:
                if st in _AMBIGUOUS_STATE_COUNTRY_CODES and city_cc == st:
                    saw_foreign = True
                else:
                    if st in STATE_CODES_SET:
                        us_st.add(st)
            elif st in FOREIGN_ISO2_CODES:
                saw_foreign = True
        if us_st and saw_foreign:
            return "Mixed", us_st, text
        if us_st:
            return "US", us_st, text
        if saw_foreign:
            return "Non-US", set(), ""

    # 7. Prefix ST-City / ST - City / ST, City (e.g. "OH-Delta", "WI-Milwaukee", "VA, Portsmouth").
    m_pre = _STATE_PREFIX_RE.match(text)
    if m_pre and m_pre.group("state") in STATE_CODES_SET:
        st = m_pre.group("state")
        rest = m_pre.group("rest").strip()
        if st in _AMBIGUOUS_STATE_COUNTRY_CODES:
            first_seg = re.split(r"[-–—,/]", rest)[0].strip()
            if _lookup_foreign_city(first_seg) == st or _find_foreign_city_in_text(rest) == st:
                return "Non-US", set(), ""
            if st == "DE" and _GERMAN_STREET_RE.search(rest):
                return "Non-US", set(), ""
            if st == "CA" and first_seg.lower() in {"clarkson", "ontario"} and "office" in rest.lower():
                return "Non-US", set(), ""
        return "US", {st}, text

    # 8. Prefix "ST City" where City is a known US city (e.g. "MA Boston - PanAgora").
    m_stsp = _STATE_SPACE_CITY_RE.match(text)
    if m_stsp and m_stsp.group("state") in STATE_CODES_SET:
        st = m_stsp.group("state")
        us_city_st = _find_us_city(m_stsp.group("rest"))
        if us_city_st == st:
            return "US", {st}, text

    # 9. Remote-ST (e.g. "Remote-MO").
    m_rem = _REMOTE_STATE_RE.match(text)
    if m_rem and m_rem.group("state").upper() in STATE_CODES_SET:
        return "US", {m_rem.group("state").upper()}, text

    # 10. Washington, D.C. / Washington D.C.
    if _WASHINGTON_DC_RE.search(text):
        return "US", {"DC"}, text

    # 11. Space-separated City ST (e.g. "Torrance CA", "Brighton MI", "Kansas City MO", "Vancouver WA").
    m_sp = _CITY_SPACE_STATE_RE.match(text)
    if m_sp and m_sp.group("state") in STATE_CODES_SET:
        st = m_sp.group("state")
        city = m_sp.group("city").strip()
        has_zip = bool(re.search(rf"\b{st}\s+\d{{5}}\b", text))
        first_word = city.split()[0].lower()
        if has_zip or (
            st not in _SPACE_STATE_STOPWORDS
            and city.lower() not in _NON_CITY_PREFIX_WORDS
            and first_word not in _NON_CITY_PREFIX_WORDS
        ):
            if st in _AMBIGUOUS_STATE_COUNTRY_CODES and _lookup_foreign_city(city) == st:
                return "Non-US", set(), ""
            return "US", {st}, text

    # 12. Full US state name (e.g. "La Crosse, Wisconsin", "Albuquerque, New Mexico").
    # Check whether a comma/'or'-joined list also includes foreign cities (e.g. "London, Paris, New York").
    dc_in_text = bool(_WASHINGTON_DC_RE.search(text) or re.search(r"\bdistrict\s+of\s+columbia\b", text, re.I))
    state_name_matches = [
        code
        for m in _STATE_NAME_RE.finditer(text)
        if (code := STATE_NAME_TO_CODE[m.group("state").lower()])
        and not (code == "WA" and dc_in_text and not re.search(r"\bwashington\s+state\b", text, re.I))
    ]
    if state_name_matches:
        if set(state_name_matches) == {"GA"} and _find_foreign_city_in_text(text) == "GE":
            # "Tbilisi, Georgia" names the country, not the US state.
            return "Non-US", set(), ""
        if ("," in text or " or " in text.lower()) and _find_foreign_city_in_text(text):
            us_parts, us_states = _extract_us_subparts_from_mixed(text)
            if us_parts:
                return "Mixed", us_states | set(state_name_matches), "; ".join(us_parts)
        return "US", set(state_name_matches), text

    # 13. Comma/'or'-separated multi-city lists without state/country (e.g. "London, NYC").
    if "," in text or " or " in text.lower():
        subparts = [p.strip() for p in re.split(r",|\bor\b", text, flags=re.I) if p.strip()]
        if len(subparts) >= 2:
            sub_us, sub_nonus = [], False
            sub_states: set[str] = set()
            for sp in subparts:
                if _find_foreign_city_in_text(sp):
                    sub_nonus = True
                elif (st := _find_us_city(sp)):
                    sub_us.append(sp)
                    sub_states.add(st)
            if sub_us and sub_nonus:
                return "Mixed", sub_states, "; ".join(sub_us)
            if sub_us:
                return "US", sub_states, "; ".join(sub_us)
            if sub_nonus:
                return "Non-US", set(), ""

    # 14. Foreign cities (GeoNames world_cities.json + major foreign cities) vs unambiguous US cities.
    world_cc = _find_foreign_city_in_text(text)
    us_city_st = _find_us_city(text)
    if world_cc and us_city_st:
        return "Mixed", {us_city_st}, text
    if world_cc:
        return "Non-US", set(), ""
    if us_city_st:
        return "US", {us_city_st}, text

    return "Unknown", set(), ""


def _split_structured_entry(entry: str) -> list[tuple[str, str | None]]:
    """Split a raw location entry into (segment, forced_country_kind) pairs.

    Recognizes single structured addresses joined by semicolons such as
    'Chicago; IL; us', 'Brea; California; United States', or 'Bangkok; th'
    without splitting them into separate locations.
    """
    if not isinstance(entry, str) or not entry.strip():
        return []
    semi_parts = [p.strip() for p in entry.split(";") if p.strip()]
    if 2 <= len(semi_parts) <= 3:
        tail_kind = _standalone_country_kind(semi_parts[-1])
        if tail_kind is not None:
            # A leading part containing an explicit multi-word country means multi-location
            # (e.g. "United States; Canada"), not a single "City; Region; country" triple.
            first_is_country = _standalone_country_kind(semi_parts[0]) is not None
            if not first_is_country:
                return [(" ; ".join(semi_parts), tail_kind)]
    out: list[tuple[str, str | None]] = []
    for chunk in re.split(r"[;|\n]|\s+[•·]\s+", entry):
        chunk = chunk.strip()
        if not chunk:
            continue
        slash_parts = [p.strip() for p in chunk.split("/") if p.strip()]
        if len(slash_parts) > 1:
            non_mode = [p for p in slash_parts if not _WORK_MODE_ONLY_RE.fullmatch(p)]
            for sp in (non_mode or slash_parts):
                out.append((sp, None))
        else:
            out.append((chunk, None))
    return out


def classify_geography(locations, country: str = "") -> GeographyResult:
    """Classify posting locations into US / Non-US / Mixed / Unknown plus US-only locations & states."""
    if isinstance(locations, str):
        locations = [locations]
    raw_list = [loc for loc in (locations or ()) if isinstance(loc, str) and loc.strip()]

    # Explicit country parameter takes precedence (e.g. ATS country field).
    c_kind = _standalone_country_kind(country) if isinstance(country, str) and country.strip() else None
    if c_kind == "Non-US":
        return GeographyResult("Non-US", (), ())
    if c_kind == "US":
        us_locs: list[str] = []
        states: set[str] = set()
        for loc in raw_list:
            if is_placeholder_location(loc):
                continue
            us_locs.append(loc.strip())
            states.update(_extract_us_states_from_text(loc))
            if not states:
                us_city_st = _find_us_city(loc)
                if us_city_st:
                    states.add(us_city_st)
        if not us_locs:
            us_locs.append("United States")
        return GeographyResult("US", tuple(dict.fromkeys(us_locs)), tuple(sorted(states)))

    seen: set[str] = set()
    us_locations: list[str] = []
    states: set[str] = set()

    for entry in raw_list:
        for seg, forced_kind in _split_structured_entry(entry):
            if forced_kind == "Non-US":
                seen.add("Non-US")
                continue
            if forced_kind == "US":
                seen.add("US")
                parts = [p.strip() for p in seg.split(" ; ") if p.strip()]
                body_parts = parts[:-1]
                for bp in body_parts:
                    st = normalize_state(bp)
                    if st:
                        states.add(st)
                    else:
                        states.update(_extract_us_states_from_text(bp))
                if not states and body_parts:
                    st = _find_us_city(body_parts[0])
                    if st:
                        states.add(st)
                display = ", ".join(body_parts) if body_parts else "United States"
                us_locations.append(display)
                continue

            kind, part_states, display = _classify_single_part(seg)
            if kind == "US":
                seen.add("US")
                states.update(part_states)
                if display:
                    us_locations.append(display)
            elif kind == "Non-US":
                seen.add("Non-US")
            elif kind == "Mixed":
                seen.add("US")
                seen.add("Non-US")
                states.update(part_states)
                if display:
                    us_locations.append(display)

    if len(seen) == 2:
        flag = "Mixed"
    else:
        flag = next(iter(seen), "Unknown")

    return GeographyResult(
        flag=flag,
        us_locations=tuple(dict.fromkeys(us_locations)),
        states=tuple(sorted(states)),
    )


def role(title, context=""):
    for text in (title, context):
        for label, rule in ROLE_RULES:
            if rule.search(text):
                return label
    return "Other"


def geography(locations, country=""):
    return classify_geography(locations, country).flag


def is_internship(title, employment=()):
    if NON_STUDENT.search(title):
        return False
    return any(INTERN.search(text) for text in (title, *employment) if isinstance(text, str))


_TERM_SEASON_NAMES = ("summer", "spring", "fall", "autumn", "winter")
_TERM_SEASON_RE = re.compile(r"\b(summer|spring|fall|autumn|winter)\b", re.I)
_TERM_YEAR_RE = re.compile(r"\b(20\d{2})\b")
_TERM_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_TERM_PAIR_PREFIX_RE = re.compile(
    r"^\s*(?:[/&,\-]|\band\b)\s*(?:summer|spring|fall|autumn|winter)\b",
    re.I,
)
_TERM_PAIR_SUFFIX_RE = re.compile(
    r"^\s*(?:(?:summer|spring|fall|autumn|winter)\b\s*(?:[/&,\-]|\band\b)\s*)+$",
    re.I,
)
_TERM_MAX_WORDS_BETWEEN = 4


def _season_before_year(between: str) -> bool:
    rest = between
    while match := _TERM_PAIR_PREFIX_RE.match(rest):
        rest = rest[match.end():]
    if re.search(r"[0-9.!?;\n]", rest):
        return False
    words = [word.lower() for word in _TERM_WORD_RE.findall(rest)]
    return len(words) <= _TERM_MAX_WORDS_BETWEEN and not any(
        word in _TERM_SEASON_NAMES for word in words
    )


def _year_before_season(between: str) -> bool:
    if _TERM_PAIR_SUFFIX_RE.match(between):
        return True
    return not _TERM_WORD_RE.search(between) and not re.search(r"[0-9.!?;\n]", between)


def term_values(text):
    """Return the season and year terms named in a title.

    A season may sit up to four words before its year, as in
    Summer Software Engineer Intern 2027. Wider gaps stay untagged so an
    unrelated year does not create a term.
    """
    if not isinstance(text, str):
        return []
    values = set()
    for season_match in _TERM_SEASON_RE.finditer(text):
        season = season_match.group(1).lower().replace("autumn", "fall")
        for year_match in _TERM_YEAR_RE.finditer(text):
            if season_match.end() <= year_match.start():
                between = text[season_match.end():year_match.start()]
                paired = _season_before_year(between)
            elif year_match.end() <= season_match.start():
                between = text[year_match.end():season_match.start()]
                paired = _year_before_season(between)
            else:
                paired = False
            if paired:
                values.add(f"{season} {year_match.group(1)}")
    return sorted(values)
