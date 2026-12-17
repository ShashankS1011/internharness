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
ALL_SKILLS = frozenset().union(*VOCABULARIES.values())

# Headings may be standalone lines or introduce text on the same line.
SECTION_TOPICS = r"education|qualifications?|requirements?|skills?(?:sets?)?|experiences?|knowledge|competencies|criteria"
SECTION_LIST = (
    rf"(?:{SECTION_TOPICS})(?:\s*,\s*(?:and\s+)?(?:{SECTION_TOPICS}))*"
    rf"(?:\s+(?:and|&|/)\s+(?:{SECTION_TOPICS}))?"
)
MUST_HAVES = r"must[- ]haves?"
CORE_HEADING = re.compile(
    rf"(?:(?:basic|minimum|core|key|required|essential|mandatory|technical|candidate|your) )*"
    rf"(?:{SECTION_LIST}|qual requirements)(?: required| for (?:this|the) (?:position|role))?"
    rf"(?:\s*\((?:{MUST_HAVES}|required)\))?"
    r"|(?:what|who) we(?:['’]re| are) looking for|who are we looking for"
    r"|what we (?:look for(?: in (?:a|our ideal) candidate)?|want from you|expect (?:from|of) you)"
    r"|what you(?: will|['’]ll)? (?:bring|need|(?:already )?have)"
    r"(?: (?:to the (?:table|team)|to succeed|to be successful|in this role))?"
    r"|what makes you a (?:good|great|strong) fit"
    r"|you(?:(?: might| would| could)(?: be)?|['’]d be| are|['’]re) a"
    r"(?: good| great| strong)? fit,? if(?: you(?: have)?)?"
    rf"|who you are|about you|your (?:background|profile|(?:present|current) skillset)"
    rf"|track[- ]specific skills|ideal candidates?|you|required|essentials|{MUST_HAVES}"
    r"|experience that matters most", re.I,
)
OPTIONAL_CUE = (
    r"preferred|desirable|nice[- ]to[- ]haves?|helpful(?: to have)?|"
    r"bonus(?: points)?(?: if you have)?|optional"
)
PREFERRED_HEADING = re.compile(
    rf"(?:(?:education and )?(?:{OPTIONAL_CUE}|desired|additional|ideal)\b"
    rf"(?:\s+(?:{SECTION_LIST}|to have))?"
    r"|(?:it would|it['’]d) be (?:nice|great) if(?: you)?|what sets you apart"
    r"|experience that(?: is|['’]s) (?:nice|great) to have"
    r"|(?:these skills|it) would be (?:amazing|a plus)|good to have)"
    r"(?:\s*\((?:optional|not required|nice[- ]to[- ]haves?|a plus)\)|,?\s+but not required)?", re.I,
)
OTHER_HEADING = re.compile(
    r"(?:[\w ]*\b(?:responsibilities|duties|benefits|perks|compensation|salary|pay range)"
    r"(?: and [\w ]+)?|(?:base )?salary range|what you(?: will|['’]ll) (?:actually )?"
    r"(?:do|be doing|be working on|be responsible for|learn(?: and achieve)?|gain|get(?: to work on)?|"
    r"work on|leave with|look forward to(?: at .+)?)"
    r"|(?:your )?day[- ]to[- ]day|in this role|a day in the life|what to expect"
    r"|what we (?:offer|do)|(?:more )?about (?:us|the role|the (?:company|team|position)|this role)"
    r"|(?:role|job|position) (?:description|overview|summary)|overview|"
    r"[-\w ]+ (?:overview|description)|"
    r"how (?:you(?: will|['’]ll) (?:make an impact|contribute)|to apply)"
    r"|(?:the )?impact you(?: will|['’]ll) (?:have|make)|the job|who we are"
    r"|(?:your )?day[- ]to[- ]day will include|(?:our |the )?(?:tech stack|technology|"
    r"(?:interview|hiring|application|recruitment) process)|the process|interviewing"
    r"|examples of (?:the )?(?:work|projects) you (?:may|will|might) work on(?: include)?"
    r"|equal opportunity(?: employer)?|(?:additional|other) information|"
    r"our commitment to (?:diversity|inclusion)(?: and inclusion)?|"
    r"life at .+|why (?:join|work with|work at) .+|why you(?: will|['’]ll) love it here"
    r"|(?:primary )?location|logistics|compliance)", re.I,
)
HEADINGS = ((PREFERRED_HEADING, "preferred"), (CORE_HEADING, "core"), (OTHER_HEADING, "other"))
BULLET = re.compile(r"^\s*(?:[•▪◦‣●○∙·►・※]\s*|[-*+–—]\s+|\d+\.\s+|\d+\)\s*)")
INLINE_BULLET = re.compile(r"(?<=\S)[ \t]*[•▪◦‣●○∙►・][ \t]*")
HEADING_SEPARATOR = re.compile(r"[:：]|\s+[—–|]\s+")
HEADING_MARKS = " \t#*_\u200b\u200e\u200f\ufeff"
CLAUSE_BOUNDARY = re.compile(r";\s*|(?<!\b[A-Z]\.)(?<!\b[eE]\.g\.)(?<!\b[iI]\.e\.)(?<=[.!?])\s+(?=[A-Z])")
MODAL_BREAK = re.compile(r"(?:,\s+(?:(?:and|but)\s+)?|\s+(?:and|but)\s+)(?:with\s+)?", re.I)
QUALIFIER = re.compile(
    r"^(?:(?:requires?|(?:this|the) (?:role|job|position) requires|we require|"
    r"(?:you|candidates|applicants) (?:must(?: have)?|(?:should|need to) have)|"
    r"must (?:have|demonstrate|know|be (?:proficient|familiar|fluent|skilled) (?:in|with|using)))\s+"
    r"|(?:you (?:have|bring) |have )?(?:an? )?(?:minimum(?: of)?\s+)?"
    r"(?:[\d+–-]+\s+(?:years?|months?)(?:\s+of)?\s+)?"
    r"(?:(?:(?:some|prior|hands-on|practical|professional|working|demonstrated|proven|"
    r"basic|good|deep|strong|solid) )*"
    r"(?:experience|knowledge|proficiency|fluency|familiarity|competence|expertise|skills?)"
    r"(?:\s+\w+ly)?\s+(?:working\s+)?"
    r"(?:with|in|of|using|writing|building|developing|programming|training|implementing)\b"
    r"|(?:demonstrated )?(?:ability|ability and willingness) to\b)"
    r"|(?:(?:a )?(?:strong|solid|basic|working|practical|good|deep) )?"
    r"(?:understanding|command|background|foundations?) (?:of|in)\b"
    r"|(?:proficient|fluent|familiar|skilled|comfortable) (?:in|with|using)\b)", re.I,
)
STRONG_SKILL = re.compile(r"^(?:you have |have )?(?:a )?(?:strong|solid)\s+", re.I)
SKILL_NOUN = re.compile(
    r"^(?:[\w-]+ ){0,7}(?:programming|coding|skills?|knowledge|experience|proficiency)\b", re.I,
)
REQUIRED = re.compile(
    r"\b(?:(?<!as )required|mandatory|must[- ]have|(?:is|are) a (?:must|requirement))\b", re.I,
)
REQUIRED_END = re.compile(
    r"\b(?:(?<!as )required|mandatory|(?:is|are) a (?:must|requirement))"
    r"[\s.!?)]*$", re.I,
)
PREFERRED = re.compile(
    rf"\b(?:{OPTIONAL_CUE}|prefer|preferably|"
    r"a (?:big |strong |definite |major )?plus|an? (?:added |distinct )?advantage)\b", re.I,
)
NOT_REQUIRED = re.compile(r"\bnot (?:strictly )?(?:required|mandatory|necessary)\b", re.I)
NO_REQUIREMENT = re.compile(r"^(?:there (?:is|are) )?no\b.*\b(?:required|needed|necessary|mandatory)\b", re.I)
NEGATED = re.compile(
    r"\b(?:not\b|(?:do|does)n['’]t\b|without\b|no\s+(?:prior |previous )?"
    r"(?:experience|knowledge|proficiency|familiarity|programming|coding|"
    r"requirements?|need|[\w+]+\s+(?:experience|knowledge)))", re.I,
)
DUTY = re.compile(
    r"^(?:you(?: will|['’]ll| would)\b|we (?:provide|offer|use|work|build)\b|"
    r"(?:our|the) (?:team|company|internship|program) (?:uses?|offers?|provides?|builds?|works?)\b|"
    r"(?:gain|receive|develop|build) (?:hands-on |practical )?(?:experience|skills)\b|"
    r"(?:an? )?(?:opportunity|chance) to\b|"
    r"(?:our |the )?(?:team|company) (?:has|have)\b|"
    r"(?:(?:we|this role|(?:our |the )?(?:interns?|teams?|engineers?)) (?:will |would )?)?"
    r"(?:build|develop|use|work|write|design|create|maintain|implement|support|manage|"
    r"collaborate|contribute|assist|help|learn|gain)s?\b|responsible for\b)", re.I,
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
EXPLICIT_CHOICE = re.compile(r"\b(?:at least\s+)?one\s+of\b(?:\s+the\s+following\b)?\s*:?\s*", re.I)
EXPLICIT_SEPARATOR = re.compile(r"\s*,\s*(?:(?:and/or|or|and)\s+)?|\s+(?:and/or|or|and)\s+", re.I)
COUNTED_EXAMPLES = re.compile(
    r"\b(?:at least\s+one|one\s+or\s+more|one|any|an?)\s+(?!of\b)[\w-]+(?:\s+[\w-]+)*"
    r"(?:\s*\((?P<parenthetical>[^()]+)\)|(?:\s*,\s*|\s+)such\s+as\s+(?P<examples>[^()]+))"
    r"\s*[.!?]*$", re.I,
)
EXAMPLE_TAIL = re.compile(r"(?:,\s*|\s+)(?:etc\.?|or similar|and the like)$", re.I)
EXAMPLE_INTRO = r"\s*(?:e\.g\.|for example\b)\s*[:,]?\s*"
PARENTHETICAL = re.compile(r"\s*\(([^()]+)\)\s*[.!?]*$")
ILLUSTRATION = re.compile(rf"\s*\({EXAMPLE_INTRO}(?P<examples>[^()]+)\)", re.I)
BEFORE_CHOICE = re.compile(r"(?:,\s*(?:and\s+)?|\s+and\s+)$", re.I)
CHOICE_JOIN = re.compile(r",\s*(?:(?:and|plus|as well as)\s+)?|\s+(?:and|plus|as well as)\s+", re.I)
EITHER = re.compile(r"\beither\b", re.I)
AFTER_CHOICE = re.compile(r",\s*(?:plus|as well as)\s+", re.I)
AFTER_EXAMPLE_CHOICE = re.compile(r",\s*and\s+(?=([^,]+?)\s*[.!?]*$)", re.I)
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
    # Markdown decorations are recognized without altering qualification quotes.
    separator = HEADING_SEPARATOR.search(line)
    name = line[:separator.start()] if separator else line
    rest = line[separator.end():] if separator else ""
    name = " ".join(name.strip(HEADING_MARKS).rstrip(".…!?").split())
    for pattern, kind in HEADINGS:
        if pattern.fullmatch(name):
            if line.startswith(("**", "__")) and rest.startswith(line[:2]):
                rest = rest[2:]
            return kind, name, rest.strip()
    if re.match(r"^#{1,6}\s", line):
        return "", name, rest.strip()
    return None


def _choice_list_intro(line: str) -> bool:
    choice = EXPLICIT_CHOICE.search(line)
    return choice is not None and not line[choice.end():].strip()


def _line_spans(text: str):
    """Keep wrapped lists and explicit choice blocks in their original wording."""
    pending = ""
    for line in text.splitlines(keepends=True):
        initial = line.strip()
        bullet = BULLET.match(initial)
        nested = len(line) - len(line.lstrip()) > len(pending) - len(pending.lstrip())
        choice_arm = bullet and _choice_list_intro(pending.partition("\n")[0]) and (
            not BULLET.match(pending) or nested
        )
        continuation = initial and not bullet and (
            pending.rstrip().endswith((",", " or", " and/or")) or initial.lower().startswith("or ")
        ) and _heading(initial) is None
        if choice_arm or continuation:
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
        contrast = delimiter.group().strip().lower().endswith(("with", "but"))
        independent = contrast or PREFERRED.match(right) or NO_REQUIREMENT.match(right)
        different_modes = right_has_kind and (
            left_has_kind or independent and QUALIFIER.match(left)
        )
        if qualifier or (different_modes and skills.search(left) and skills.search(right)):
            yield left
            start = delimiter.end()
    if clause[start:].strip():
        yield clause[start:].strip()


def _split_choice_clause(quote: str, skills: re.Pattern):
    """Keep independent requirements joined outside a choice list."""
    choice = EXPLICIT_CHOICE.search(quote)
    if choice:
        before = BEFORE_CHOICE.search(quote[:choice.start()])
        after = AFTER_CHOICE.search(quote, choice.end())
    else:
        before = after = None
        for join in reversed(list(CHOICE_JOIN.finditer(quote))):
            prefix = quote[:join.start()]
            if prefix.count("(") != prefix.count(")") or (
                EITHER.search(prefix) and not CHOICE_SEPARATOR.search(prefix)
            ):
                continue
            trailing = AFTER_CHOICE.search(quote, join.end())
            end = trailing.start() if trailing else len(quote)
            parenthetical = PARENTHETICAL.search(quote, join.end(), end)
            conjunction = join.group().strip(" ,\t\n")
            if (
                COUNTED_EXAMPLES.match(quote, join.end(), end)
                or EITHER.match(quote, join.end(), end) and CHOICE_SEPARATOR.search(quote, join.end(), end)
                or parenthetical and conjunction and not CHOICE_SEPARATOR.search(quote, 0, parenthetical.start())
                and (
                    CHOICE_SEPARATOR.search(parenthetical[1]) or SLASH_CHOICE.search(parenthetical[1])
                )
            ):
                before, after = join, trailing
                break
        if after is None:
            trailing = AFTER_EXAMPLE_CHOICE.search(quote)
            if trailing and skills.fullmatch(trailing[1]):
                counted = COUNTED_EXAMPLES.search(quote, 0, trailing.start())
                if counted and counted["examples"] and CHOICE_SEPARATOR.search(counted["examples"]):
                    after = trailing
    if before:
        yield quote[:before.start()].rstrip()
    start = before.end() if before else 0
    end = after.start() if after else len(quote)
    yield quote[start:end].rstrip()
    if after:
        yield quote[after.end():].strip()


def _qualifications(text: str, skills: re.Pattern):
    heading = scope = ""
    for line in _line_spans(text):
        for item in INLINE_BULLET.split(line):
            item = BULLET.sub("", item.lstrip(" \t\u200b\u200e\u200f\ufeff"), count=1)
            section = _heading(item)
            if section is not None:
                scope, heading, item = section
                item = BULLET.sub("", item, count=1)
            if not item or scope == "other":
                continue
            intro, newline, _ = item.partition("\n")
            quotes = (item,) if newline and _choice_list_intro(intro) else (
                quote for rough in CLAUSE_BOUNDARY.split(item) for quote in _split_modal_clauses(rough, skills)
            )
            for quote in quotes:
                preferred = PREFERRED.search(quote)
                # This concession negates the obligation while preserving the preference.
                assertion = NOT_REQUIRED.sub("", quote) if preferred else quote
                if NO_REQUIREMENT.match(quote) or NEGATED.search(assertion) or DUTY.match(quote):
                    continue
                if preferred:
                    kind = "preferred"
                elif REQUIRED.search(quote) and (
                    scope in {"core", "preferred"} or REQUIRED_END.search(quote)
                ):
                    kind = "core"
                elif scope in {"core", "preferred"} or _has_requirement_cue(quote, skills):
                    kind = scope or "core"
                else:
                    continue
                for evidence in _split_choice_clause(quote, skills):
                    yield kind, heading, evidence


def _hits(skills: re.Pattern, clause: str) -> list[re.Match]:
    unrelated_testing = tuple(match.span() for match in NON_SKILL_TESTING.finditer(clause))
    return [
        match for match in skills.finditer(clause)
        if (match.lastgroup != "testing"
            or not any(start <= match.start() < end for start, end in unrelated_testing))
        and (match.lastgroup != "r"
             or R_PREFIX.search(clause[:match.start()]) and R_SUFFIX.match(clause[match.end():]))
    ]


def evidenced_skills(claims) -> set[str]:
    """Return canonical skill IDs directly matched in the supplied claim texts."""
    found = set()
    for text in claims:
        for pattern in SKILLS.values():
            found.update(hit.lastgroup for hit in _hits(pattern, text))
    return found


def _has_requirement_cue(quote: str, skills: re.Pattern) -> bool:
    if QUALIFIER.match(quote):
        return True
    strong = STRONG_SKILL.match(quote)
    if not strong:
        return False
    rest = quote[strong.end():]
    return bool(_hits(skills, rest) and (skills.match(rest) or SKILL_NOUN.search(rest)))


def _choice_skills(clause: str, skills: re.Pattern, explicit: re.Match | None) -> tuple[str, ...] | None:
    """Return a fully mapped choice or None if an arm is unknown or ambiguous."""
    if explicit:
        body = clause[explicit.end():]
        lines = body.splitlines()
        if lines and all(BULLET.match(line) for line in lines):
            arms = [BULLET.sub("", line, count=1).strip() for line in lines]
        else:
            arms = EXPLICIT_SEPARATOR.split(body)
            # An "and" inside an arm can denote a combined requirement.
            joins = [match.group().strip().lower() for match in EXPLICIT_SEPARATOR.finditer(body)]
            if "and" in joins and (joins[-1] != "and" or any(not join.startswith(",") for join in joins[:-1])):
                return None
        if len(arms) == 1:
            arms = SLASH_CHOICE.split(body)
    else:
        arms = CHOICE_SEPARATOR.split(clause)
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
        if (index or explicit) and not CHOICE_PREFIX.fullmatch(before):
            return None
        if index < len(arms) - 1 and after.strip(".,;)* "):
            return None
        if index == len(arms) - 1 and not CHOICE_SUFFIX.match(after):
            return None
        choices.append(hit.lastgroup)
    return tuple(dict.fromkeys(choices)) if len(set(choices)) > 1 else None


def _example_skills(examples: str, skills: re.Pattern) -> tuple[str, ...]:
    """Map standalone list members and skip examples outside the family vocabulary."""
    body = re.sub(rf"^{EXAMPLE_INTRO}", "", examples, count=1, flags=re.I)
    body = EXAMPLE_TAIL.sub("", body.strip().rstrip(".!?"))
    choices = []
    for arm in EXPLICIT_SEPARATOR.split(body):
        arm = arm.strip()
        for hit in _hits(skills, arm):
            if hit.span() == (0, len(arm)):
                choices.append(hit.lastgroup)
    return tuple(dict.fromkeys(choices))


def _split_illustration(quote: str, skills: re.Pattern):
    """Preserve named prerequisites alongside an attached illustrative list."""
    illustration = ILLUSTRATION.search(quote)
    if illustration and not EXPLICIT_CHOICE.search(quote):
        prefix = quote[:illustration.start()].rstrip()
        if _hits(skills, prefix):
            yield prefix
            end = illustration.end() if quote[illustration.end():].strip(".!? ") else len(quote)
            yield quote[illustration.start():end].lstrip()
            return
    yield quote


def _extract(posting: dict, description: dict, family: str) -> tuple[list[dict], list[dict]]:
    skills = SKILLS[family]
    requirements = []
    review = []
    seen = set()
    url = safe_url(posting["url"])
    qualifications = (
        (kind, heading, quote)
        for kind, heading, qualification in _qualifications(description["text"], skills)
        for quote in _split_illustration(qualification, skills)
    )
    for kind, heading, quote in qualifications:
        # Keep examples compact and retain whole requirements.
        if len(quote) > 800:
            continue
        clause = quote
        hits = _hits(skills, clause)
        counted = COUNTED_EXAMPLES.search(clause)
        examples = (counted["parenthetical"] or counted["examples"]) if counted else None
        refinement = PARENTHETICAL.search(clause)
        if not examples:
            illustration = ILLUSTRATION.search(clause)
            if illustration:
                examples = illustration["examples"]
        if refinement and any(hit.end() == refinement.start() for hit in hits):
            examples = None
            if CHOICE_SEPARATOR.search(refinement[1]):
                # A choice of variants attached to a named skill qualifies that skill.
                clause = clause[:refinement.start()]
                hits = _hits(skills, clause)
        identity = (kind, " ".join(quote.split()).casefold())
        explicit = EXPLICIT_CHOICE.search(clause)
        if explicit:
            examples = None
        if (not hits and not explicit and not examples) or identity in seen:
            continue
        seen.add(identity)
        context = {"heading": heading, "quote": quote, "kind": kind, "description_sha256": description["sha256"]}
        alternative = bool(examples or explicit or CHOICE_SEPARATOR.search(clause)) or any(
            SLASH_CHOICE.match(clause, hit.end())
            or clause[:hit.start()].rstrip().endswith("/")
            for hit in hits
        )
        if examples:
            groups = (_example_skills(examples, skills),)
        elif alternative:
            choice = _choice_skills(clause, skills, explicit)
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
