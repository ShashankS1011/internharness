"""Build a deterministic, quote-grounded demand index from a verified public snapshot."""

from collections import Counter
from hashlib import sha256
import re
from urllib.parse import urlsplit

from ..tags import MAX_DESCRIPTION_CHARS

# These are the exact v1 labels produced by classifiers.role.
FAMILIES = {"swe": "CS", "data": "Data", "ai_ml": "AI/ML"}
VOCABULARIES = {
    "swe": ("python", "java", "cpp", "javascript", "typescript", "sql", "git",
            "react", "rest_api", "docker", "linux", "testing"),
    "data": ("sql", "python", "excel", "r", "tableau", "power_bi", "pandas",
             "spark", "dbt", "statistics"),
    "ai_ml": ("python", "pytorch", "tensorflow", "jax", "scikit_learn", "sql",
              "cpp", "cuda", "huggingface", "docker"),
}

ALIASES = {
    "python": r"python(?:\s*3(?:\.\d+)?)?",
    "cpp": r"c\+\+|cpp",
    "javascript": r"javascript|(?-i:JS)",
    "typescript": r"typescript|(?-i:TS)",
    "react": r"react(?:\.js|js)?(?!\s+(?:to|quickly|effectively)\b)",
    "rest_api": r"rest(?:ful)?[ -]+(?:apis?|web services?)",
    "testing": r"(?:unit|integration|automated|software|end-to-end) tests?|testing",
    "excel": r"microsoft\s+excel|(?-i:Excel)(?!\s+(?:at|in)\b)",
    "r": r"(?-i:R)(?!\s*(?:&|[-–])\s*[a-z])",
    "power_bi": r"power\s*bi",
    "spark": r"apache\s+spark|pyspark|(?-i:Spark)",
    "scikit_learn": r"scikit[- ]learn|sklearn",
    "huggingface": r"hugging\s*face",
}
SKILLS = {
    family: re.compile(
        r"(?<!\w)(?:" + "|".join(f"(?P<{skill}>{ALIASES.get(skill, skill)})" for skill in skills)
        + r")(?!\w)", re.I,
    )
    for family, skills in VOCABULARIES.items()
}

# Headings may be standalone lines or start a line followed by a colon.
CORE_HEADING = re.compile(
    r"(?:basic |minimum |required |essential |mandatory |technical )?"
    r"(?:qualifications?|requirements?|skills|experience|criteria)"
    r"(?:\s+(?:and|&|/)\s+(?:education|qualifications?|requirements?|skills|experience))?"
    r"|(?:what (?:you(?: will|['’]ll)? (?:bring|need|have)|we(?:['’]re| are) looking for)"
    r"(?: (?:to the table|to succeed|to be successful|in this role))?)"
    r"|(?:who you are|about you|your (?:background|profile|qualifications|skills)"
    r"|(?:minimum|required) (?:education|education and experience|education, [\w ,&]+))", re.I,
)
PREFERRED_HEADING = re.compile(
    r"(?:preferred|bonus|desired|additional|desirable|ideal|nice[- ]to[- ]have)\b"
    r"(?:[\s:]+(?:qualifications?|requirements?|skills?|experience|criteria|to have))?"
    r"|(?:nice to haves|(?:it would|it['’]d) be (?:nice|great) if(?: you)?)"
    r"|(?:bonus points(?: if you have)?|what sets you apart)", re.I,
)
OTHER_HEADING = re.compile(
    r"(?:[\w ]*\b(?:responsibilities|duties|benefits|perks|compensation|salary|pay range)"
    r"(?: and [\w ]+)?|what you(?: will|['’]ll) (?:do|learn|gain|get|work on)"
    r"|what we (?:offer|do)|(?:more )?about (?:us|the role|the (?:company|team|position)|this role)"
    r"|(?:role|job|position) (?:description|overview|summary)|overview|"
    r"[-\w ]+ (?:overview|description)|"
    r"how (?:you(?: will|['’]ll) (?:make an impact|contribute)|to apply)"
    r"|equal opportunity(?: employer)?|(?:additional|other) information|"
    r"life at .+|why (?:join|work with|work at) .+)", re.I,
)
HEADINGS = ((PREFERRED_HEADING, "preferred"), (CORE_HEADING, "core"), (OTHER_HEADING, "other"))
BULLET = re.compile(r"^\s*(?:[-*+•▪◦‣–—]\s+|\d+[.)]\s+)")
INLINE_BULLET = re.compile(r"\s+[•▪◦‣]\s+")
CLAUSE_BOUNDARY = re.compile(r";\s*|(?<!\b[A-Z]\.)(?<=[.!?])\s+(?=[A-Z])")
MODAL_BREAK = re.compile(r"(?:,\s+(?:(?:and|but)\s+)?|\s+(?:and|but)\s+)(?:with\s+)?", re.I)
QUALIFIER = re.compile(
    r"^(?:(?:requires?|we (?:require|seek|expect)|(?:you|candidates|applicants) "
    r"(?:must(?: have)?|(?:should|need to) have)|must have)\s+"
    r"|(?:minimum(?: of)?\s+)?(?:[\d+–-]+\s+(?:years?|months?)(?:\s+of)?\s+)?"
    r"(?:(?:prior |hands-on |practical |professional |working )?"
    r"(?:experience|knowledge|proficiency|fluency|familiarity|competence|expertise|skills?)"
    r"(?:\s+\w+ly)?\s+(?:with|in|of|using|writing|building|developing)\b"
    r"|(?:demonstrated )?(?:ability|ability and willingness) to\b)"
    r"|(?:(?:a )?(?:strong|solid|basic|working|practical|good) )?"
    r"(?:understanding|command|background) (?:of|in)\b"
    r"|(?:proficient|fluent|familiar|skilled|comfortable) (?:in|with|using)\b)", re.I,
)
REQUIRED = re.compile(
    r"\b(?:(?<!as )required|mandatory|must[- ]have|(?:is|are) a (?:must|requirement))\b", re.I,
)
PREFERRED = re.compile(
    r"\b(?:prefer(?:red|ably)?|nice[- ]to[- ]have|bonus(?: points)?|desirable|"
    r"a (?:big |strong |definite |major )?plus|an? (?:added |distinct )?advantage)\b", re.I,
)
NEGATED = re.compile(
    r"\b(?:not\b|(?:do|does)n['’]t\b|without\b|no\s+(?:prior |previous )?"
    r"(?:experience|knowledge|proficiency|familiarity|programming|coding|"
    r"requirements?|need|[\w+]+\s+(?:experience|knowledge)))", re.I,
)
DUTY = re.compile(
    r"^(?:you(?: will|['’]ll| would)\b|we (?:use|provide|offer|build|develop|work)\b|"
    r"(?:build|develop|use|work|write|design|create|maintain|implement|support|manage|"
    r"collaborate|contribute|assist|help|learn|gain)\b|responsible for\b)", re.I,
)
NON_SKILL_TESTING = re.compile(r"\b(?:drug|background|screening|medical|substance)\s+(?:tests?|testing)\b", re.I)
R_PREFIX = re.compile(
    r"(?:^|[,/]|\b(?:in|with|of|using|either|or|and|and/or|including|such as|one of|"
    r"(?:programming )?languages?|required:|preferred:|skills:)\s*)[(*\s]*$", re.I,
)
R_SUFFIX = re.compile(
    r"^\s*(?:$|[.!?]+$|[,/()]|\b(?:or|and|and/or|programming|language|"
    r"experience|proficiency|skills?|(?:is )?(?:required|preferred|mandatory|a plus)|"
    r"for (?:data|analysis|statistics|research|modelling|modeling))\b)", re.I,
)

CHOICE_SEPARATOR = re.compile(r"\s*[,/]?\s+\b(?:and/or|or)\b\s+", re.I)
SLASH_CHOICE = re.compile(r"(?<=[\w+])\s*/\s*(?=\w)")
CHOICE_SUFFIX = re.compile(
    r"^\s*(?:[.!?)]|$|(?:experience|proficiency|knowledge|familiarity|skills?|"
    r"for|to|in|is|are|required|preferred|(?:a )?plus)\b)", re.I,
)
CHOICE_PREFIX = re.compile(
    r"^(?:(?:(?:experience|knowledge|familiarity|proficiency)\s+(?:in|with|of)|"
    r"(?:working|programming)\s+(?:in|with)|(?:in|with|using)|(?:at least )?one of|"
    r"either)\s+)*[(*\s]*$", re.I,
)

# A small local lexical filter. Unknown prose is reported separately from identified
# non-English prose. Skill names and company names are poor language signals.
WORDS = re.compile(r"[^\W\d_]+")
ENGLISH = frozenset((
    "a an and applicants are as at be basic benefits bring by candidate candidates company "
    "degree desired education essential experience familiarity for from graduate has have "
    "internship is it join knowledge learn looking minimum must need of on one or our "
    "preferred proficiency qualifications qualification required requirements requirement "
    "responsibilities role skills strong team that the their this to use we what who will "
    "with work working would years you your"
).split())
OTHER_LANGUAGES = tuple(frozenset(words.split()) for words in (
    "años buscamos conocimientos con del desarrollar el en es experiencia las los manejo o para "
    "puesto requisitos requeridos se sus una un uso habilidades prácticas y",
    "avec compétences connaissances dans de des du en et expérience les maîtrise ou pour poste "
    "qualifications requis requise souhaitée sur une vous votre",
    "anforderungen auf aus bei das dem den der die durch du ein eine erfahrung fähigkeiten für gute "
    "kenntnisse mit oder sein sind sowie über und von voraussetzungen wir",
    "anos com conhecimentos das dos em experiência habilidades ou para pelo práticas requisitos "
    "sobre suas uma você",
    "anni con conoscenza dei della delle esperienza gli la nel nella per più requisiti sul una",
    "aan bij deze een ervaring het kennis met opleiding of onze vaardigheden voor wordt",
    "do doświadczenie jest lub nas od oraz pracy wymagania znajomość",
    "bir deneyim eşit için ile nitelikler olan sahibi veya yıllık",
))
NON_LATIN = re.compile(r"[\u0370-\u052f\u0590-\u08ff\u0900-\u109f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def safe_url(value: str) -> str:
    """Return an absolute HTTP(S) posting URL or an empty string."""
    if not isinstance(value, str) or any(ord(char) < 33 or char.isspace() for char in value):
        return ""
    try:
        parts = urlsplit(value)
        if parts.scheme in {"http", "https"} and parts.hostname and parts.username is None:
            return value
    except ValueError:
        pass
    return ""


def _language(text: str) -> str:
    words = WORDS.findall(text[:4_000].casefold())
    letters = sum(map(len, words))
    if not letters:
        return "unknown"
    if len(NON_LATIN.findall("".join(words))) * 3 > letters:
        return "non_english"
    unique = set(words)
    english = len(unique & ENGLISH)
    other = max(len(unique & lexicon) for lexicon in OTHER_LANGUAGES)
    if other >= 2 and other > english:
        return "non_english"
    return "english" if english else "unknown"


def _heading(line: str) -> tuple[str, str, str] | None:
    name, separator, rest = line.partition(":")
    if not separator:
        name, separator, rest = line.partition(" — ")
    # Markdown decorations are recognized without altering qualification quotes.
    name = name.strip().strip("#* _").strip()
    for pattern, kind in HEADINGS:
        if pattern.fullmatch(name):
            if separator == ":" and line.startswith("**") and rest.startswith("**"):
                rest = rest[2:]
            return kind, name, rest.strip()
    return None


def _line_spans(text: str):
    """Join only clear unbulleted continuations while preserving original quoting."""
    pending = ""
    for line in text.splitlines(keepends=True):
        initial = line.strip()
        continuation = initial and (
            pending.rstrip().endswith((",", " or", " and/or")) or initial.lower().startswith("or ")
        ) and not BULLET.match(initial) and _heading(initial) is None
        if continuation:
            pending += line
        else:
            if pending.strip():
                yield pending.strip()
            pending = line
    if pending.strip():
        yield pending.strip()


def _split_modal_clauses(clause: str, skills: re.Pattern):
    """Split independently qualified clauses such as 'SQL required, Python is a plus'."""
    start = 0
    for delimiter in MODAL_BREAK.finditer(clause):
        left = clause[start:delimiter.start()].strip()
        right = clause[delimiter.end():].strip()
        if not left or not right:
            continue
        left_has_kind = REQUIRED.search(left) or PREFERRED.search(left) or NEGATED.search(left)
        right_has_kind = REQUIRED.search(right) or PREFERRED.search(right) or NEGATED.search(right)
        qualifier = QUALIFIER.match(right)
        clear_delimiter = delimiter.group().strip().lower().endswith(("with", "but"))
        different_modes = right_has_kind and (left_has_kind or clear_delimiter and QUALIFIER.match(left))
        if qualifier or (different_modes and skills.search(left) and skills.search(right)):
            yield left
            start = delimiter.end()
    if clause[start:].strip():
        yield clause[start:].strip()


def _qualifications(text: str, skills: re.Pattern):
    heading = scope = ""
    for line in _line_spans(text):
        for item in INLINE_BULLET.split(line):
            item = BULLET.sub("", item, count=1)
            section = _heading(item)
            if section is not None:
                scope, heading, item = section
            if not item or scope == "other":
                continue
            for rough in CLAUSE_BOUNDARY.split(item):
                for quote in _split_modal_clauses(rough, skills):
                    if NEGATED.search(quote) or DUTY.match(quote):
                        continue
                    if PREFERRED.search(quote):
                        yield "preferred", heading, quote
                    elif scope == "core" or REQUIRED.search(quote) or QUALIFIER.match(quote):
                        # An explicit prerequisite takes precedence over its section.
                        kind = "preferred" if scope == "preferred" and not REQUIRED.search(quote) else "core"
                        yield kind, heading, quote
                    elif scope == "preferred":
                        yield "preferred", heading, quote


def _hits(skills: re.Pattern, clause: str) -> list[re.Match]:
    unrelated_testing = tuple(match.span() for match in NON_SKILL_TESTING.finditer(clause))
    return [
        match for match in skills.finditer(clause)
        if (match.lastgroup != "testing"
            or not any(start <= match.start() < end for start, end in unrelated_testing))
        and (match.lastgroup != "r"
             or R_PREFIX.search(clause[:match.start()]) and R_SUFFIX.match(clause[match.end():]))
    ]


def _choice_skills(clause: str, skills: re.Pattern) -> tuple[str, ...] | None:
    """Return a fully mapped choice or None if an arm is unknown or ambiguous."""
    arms = CHOICE_SEPARATOR.split(clause)
    # Slashes between known/unknown tool names are also ambiguous alternatives.
    if len(arms) == 1:
        arms = SLASH_CHOICE.split(clause)
    arms = [arm.strip() for part in arms for arm in part.split(",") if arm.strip()]
    choices = []
    for index, arm in enumerate(arms):
        hits = _hits(skills, arm)
        if len(hits) != 1:
            return None
        hit = hits[0]
        before, after = arm[:hit.start()], arm[hit.end():]
        if index and not CHOICE_PREFIX.fullmatch(before):
            return None
        if index < len(arms) - 1 and after.strip(".)* "):
            return None
        if index == len(arms) - 1 and not CHOICE_SUFFIX.match(after):
            return None
        choices.append(hit.lastgroup)
    return tuple(dict.fromkeys(choices)) if len(set(choices)) > 1 else None


def _extract(posting: dict, description: dict, family: str) -> tuple[list[dict], list[dict]]:
    skills = SKILLS[family]
    requirements = []
    review = []
    seen = set()
    url = safe_url(posting["url"])
    for kind, heading, quote in _qualifications(description["text"], skills):
        # Keep examples compact and retain whole requirements.
        if len(quote) > 800:
            continue
        hits = _hits(skills, quote)
        identity = (kind, " ".join(quote.split()).casefold())
        if not hits or identity in seen:
            continue
        seen.add(identity)
        context = {"heading": heading, "quote": quote, "kind": kind, "description_sha256": description["sha256"]}
        alternative = bool(CHOICE_SEPARATOR.search(quote)) or any(
            SLASH_CHOICE.match(quote, hit.end())
            or quote[:hit.start()].rstrip().endswith("/")
            for hit in hits
        )
        if alternative:
            choice = _choice_skills(quote, skills)
            if choice is None:
                review.append(context)
                continue
            groups = (choice,)
        else:
            groups = tuple((skill,) for skill in dict.fromkeys(hit.lastgroup for hit in hits))
        for group in groups:
            group_id = f'{posting["id"]}:{len(requirements) + 1}'
            requirements.extend({
                **context,
                "posting_id": posting["id"],
                "url": url,
                "skill": skill,
                "alternative": alternative,
                "group_id": group_id,
            } for skill in group)

    core = {entry["skill"] for entry in requirements if entry["kind"] == "core" and not entry["alternative"]}
    selected = []
    singleton = set()
    for entry in requirements:
        skill, kind = entry["skill"], entry["kind"]
        if not entry["alternative"]:
            if (kind == "preferred" and skill in core) or (skill, kind) in singleton:
                continue
            singleton.add((skill, kind))
        selected.append(entry)
    return selected, review


def _description_state(description: object, posting_id: str) -> str:
    if description is None:
        return "missing"
    if not isinstance(description, dict) or description.get("id") != posting_id:
        return "unreadable"
    text = description.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_DESCRIPTION_CHARS:
        return "unreadable"
    try:
        digest = sha256(text.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        return "unreadable"
    if digest != description.get("sha256"):
        return "unreadable"
    language = _language(text)
    return {"english": "analyzed", "non_english": "non_english", "unknown": "unreadable"}[language]


def build_index(feed: dict, descriptions: dict) -> dict:
    """Join open IDs and derive all three families in one pass over their postings."""
    families = {
        family: {
            "family": family, "active": 0, "analyzed": 0, "missing": 0,
            "non_english": 0, "unreadable": 0,
        }
        for family in FAMILIES
    }
    family_by_role = {label: family for family, label in FAMILIES.items()}
    employers = {family: Counter() for family in FAMILIES}
    tallies = {family: Counter() for family in FAMILIES}
    examples = {family: {} for family in FAMILIES}
    requirements = {}
    review = {}
    for posting in feed["postings"]:
        family = family_by_role.get(posting["role_family"])
        if family is None:
            continue
        summary = families[family]
        summary["active"] += 1
        posting_id = posting["id"]
        description = descriptions.get(posting_id)
        state = _description_state(description, posting_id)
        summary[state] += 1
        if state != "analyzed":
            continue
        employers[family][" ".join(posting["company"].split()).casefold()] += 1
        evidence, manual = _extract(posting, description, family)
        if manual:
            review[posting_id] = manual
        if evidence:
            requirements[posting_id] = evidence

        counted = set()
        for entry in evidence:
            category = "alternative" if entry["alternative"] else entry["kind"]
            key = entry["skill"], category
            if key in counted:
                continue
            counted.add(key)
            tallies[family][key] += 1
            examples[family].setdefault(key, entry)

    categories = ("core", "preferred", "alternative")
    for family, summary in families.items():
        analyzed = summary["analyzed"]
        active = summary["active"]
        companies = employers[family]
        coverage = analyzed / active if active else 0.0
        summary.update(
            employers=len(companies),
            employer_concentration=max(companies.values()) / analyzed if analyzed else 0.0,
            coverage=coverage,
            limited=analyzed < 20 or len(companies) < 5 or coverage < 0.4,
            skills=[
                {
                    "skill": skill,
                    **{category: tallies[family][skill, category] for category in categories},
                    "core_rate": tallies[family][skill, "core"] / analyzed if analyzed else 0.0,
                    "examples": [
                        examples[family][skill, category] for category in categories
                        if (skill, category) in examples[family]
                    ],
                }
                for skill in VOCABULARIES[family]
            ],
        )
    return {"families": families, "requirements": requirements, "review": review}
