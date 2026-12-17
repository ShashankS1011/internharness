"""Clause-local assertion triggers for posting skill mentions."""

import re

OPTIONAL_CUE = (
    r"preferred|desirable|nice[- ]to[- ]haves?|helpful(?: to have)?|"
    r"bonus(?: points)?(?: if you have)?|optional"
)
EXAMPLE_INTRO = r"(?<!\w)(?:e\.g\.|for example\b|such as\b|like\b|including\b)\s*[:,]?\s*"
CLAUSE_BOUNDARY = re.compile(
    r"(?<!\bfollowing)(?<!\blanguages)(?<!\btools)(?<!\bskills);\s*"
    r"|(?<!\b[A-Z]\.)(?<!(?i:e\.g\.))(?<!(?i:i\.e\.))(?<=[.!?])\s+(?=[A-Z])",
)
MODAL_BREAK = re.compile(
    r"(?:,?\s+(?P<join>and|but|while|whereas|however|as well as|plus|except|rather than)\b[,]?\s+|,\s+)"
    r"(?:with\s+)?", re.I,
)
QUALIFIER = re.compile(
    r"^(?:(?:requires?|(?:this|the) (?:role|job|position) requires|we require|"
    r"(?:you|candidates|applicants) (?:must(?: have)?|(?:should|need to) have)|"
    r"you(?: will|['’]ll) (?:need(?: to have)?|have to|be required to)\s*|"
    r"must (?:have|demonstrate|know|be (?:proficient|familiar|fluent|skilled) (?:in|with|using)))\s+"
    r"|(?:you (?:have|bring) |have )?(?:an? )?(?:minimum(?: of)?\s+)?"
    r"(?:[\d+–-]+\s+(?:years?|months?)(?:\s+of)?\s+)?"
    r"(?:(?:(?:some|prior|hands-on|practical|professional|working|demonstrated|proven|research|project|"
    r"basic|foundational|good|deep|strong|solid|intermediate|advanced|relevant|applied|"
    r"programming|coding|scripting|technical|analytical) )*"
    r"(?:experience|knowledge|proficiency|fluency|familiarity|competence|expertise|skills?|exposure|coursework)"
    r"(?:\s+(?:or\s+(?:coursework|project\s+experience|applied\s+experience|experience|knowledge|working\s+knowledge|familiarity)))?"
    r"(?:\s+\w+ly)?\s+(?:working\s+|building\s+|using\s+)?"
    r"(?:with|in|of|to|for|using|working|handling|applying|reading|writing|building|developing|programming|training|implementing)\b"
    r"|(?:demonstrated )?(?:ability|ability and willingness) to\b)"
    r"|(?:(?:a )?(?:strong|solid|basic|foundational|working|practical|good|deep|advanced) )?"
    r"(?:understanding|command|background|grounding|foundations?|level\s+programming\s+ability) (?:of|in|using)\b"
    r"|(?:proficient|fluent|familiar|skilled|comfortable|expert) (?:in|with|using|working|writing)\b"
    r"|you (?:are familiar with|understand|can write|have already shipped)\b)", re.I,
)
STRONG_SKILL = re.compile(
    r"^(?:you have |have )?(?:a )?(?:strong|solid|basic|foundational|proficient|working|practical|good|intermediate(?: to advanced)?|advanced)\s+", re.I,
)
SKILL_NOUN = re.compile(
    r"^(?:[\w/+-]+ ){0,7}(?:programming|coding|scripting|usage|skills?|knowledge|experience|proficiency|foundations?|background)\b", re.I,
)
REQUIRED = re.compile(
    r"\b(?:(?<!as )required|mandatory|must[- ]have|(?:is|are) a (?:must|requirement))\b", re.I,
)
REQUIRED_END = re.compile(
    r"\b(?:(?<!as )required|mandatory|(?:is|are) a (?:must|requirement))"
    r"[\s.!?)]*$", re.I,
)
PREFERRED = re.compile(
    rf"\b(?:{OPTIONAL_CUE}|desired|prefer|preferably|preferr?able|or\s+interest\s+in|"
    r"a (?:big |strong |definite |major )?plus|an? (?:added |distinct )?(?:advantage|asset)|"
    r"may vary by team|may include|interest\s+or\s+experience)\b", re.I,
)
NOT_REQUIRED = re.compile(r"\bnot (?:strictly )?(?:required|mandatory|necessary|needed)\b", re.I)
NO_REQUIREMENT = re.compile(r"^(?:there (?:is|are) )?no\b.*\b(?:required|needed|necessary|mandatory)\b", re.I)
NEGATED = re.compile(
    r"\b(?:not\s+(?!only\b|limited to\b)(?:strictly\s+)?"
    r"(?:required|mandatory|necessary|needed|expected|need|require)\b|"
    r"(?:(?:do|does) not|(?:do|does)n['’]t)\s+(?:need|require)\b|"
    r"without\b|no\s+(?:prior |previous )?"
    r"(?:experience|knowledge|proficiency|familiarity|programming|coding|"
    r"requirements?|need|[\w+]+\s+(?:experience|knowledge)))", re.I,
)
SOFT_INTEREST = re.compile(
    r"^(?:(?:an?\s+)?(?:demonstrated\s+|strong\s+|genuine\s+|keen\s+)?(?:interest|curiosity|passion|enthusiasm|desire|willingness)\s+(?:in|for|about|to)\b|"
    r"(?:eager|excited|willing|passionate|interested)\s+(?:to|about|in)\b)", re.I,
)
DEGREE_ONLY_CLAUSE = re.compile(
    r"\b(?:pursuing|enrolled\s+in|studying(?:\s*\(or\s+have\s+studied\))?|majoring\s+in|"
    r"working\s+towards?|continuing\s+college|accredited\s+(?:institution|university|college)|"
    r"bachelor['’]?s|master['’]?s|ph\.?d\.?|(?:undergraduate|graduate|university|college)\s+degree|engineering\s+school|degree\s+program|"
    r"stem\s+discipline)\b", re.I,
)
EXPLICIT_SKILL_BRIDGE = re.compile(
    r"\b(?:experience|proficiency|familiarity|knowledge|skills?|coursework|research)\s+(?:in|with|using)\b", re.I,
)
DUTY = re.compile(
    r"^(?:you(?: will|['’]ll| would)\s+(?!"
    r"(?:need|have to|be required|be expected to have)\b)|"
    r"we (?:provide|offer|use|work|build)\b|"
    r"(?:our|the) (?:team|company|internship|program) (?:uses?|offers?|provides?|builds?|works?)\b|"
    r"(?:our|the)\s+[\w&/-]+\s+(?:team|group|department|org)\s+(?:is|are)\s+responsible\s+for\b|"
    r"(?:gain|receive|develop|build) (?:hands-on |practical )?(?:experience|skills)\b|"
    r"(?:an? )?(?:opportunity|chance) to\b|"
    r"(?:our |the )?(?:team|company) (?:has|have)\b|"
    r"(?:(?:we|this role|(?:our |the )?(?:interns?|teams?|engineers?)) (?:will |would )?)?"
    r"(?:build|develop|use|work|design|create|maintain|implement|support|manage|"
    r"collaborate|contribute|assist|help|learn|gain)s?\b|"
    r"(?:(?:we|this role|(?:our |the )?(?:interns?|teams?|engineers?)) (?:will |would )?)?write\b|"
    r"responsible for\b)", re.I,
)


EXAMPLE = re.compile(EXAMPLE_INTRO, re.I)
NON_MODAL_NEGATION = re.compile(
    r"^(?:not (?!only\b|just\b|limited to\b|less than\b)|"
    r"no (?!fewer than\b|less than\b)|(?:except|rather than)\b)", re.I,
)
CONCESSION = re.compile(rf"^{NOT_REQUIRED.pattern}[\s.!?)]*$", re.I)
SHARED_SUFFIX = re.compile(r"\b(?:are|both are) (?:considered )?(?:an? (?:advantage|asset|plus)|preferred|required)\b", re.I)
PARENS = re.compile(r"\([^()]*\)")
LEARNING_ALTERNATIVE = re.compile(
    r"\b(?:or\s+(?:a\s+)?(?:strong\s+)?(?:desire|willingness|eagerness)\s+to\s+learn)\b", re.I,
)


def has_assertion(text):
    return bool(REQUIRED.search(text) or PREFERRED.search(text) or NEGATED.search(text))


def starts_assertion(text):
    return bool(
        QUALIFIER.match(text) or PREFERRED.match(text) or NO_REQUIREMENT.match(text)
        or NON_MODAL_NEGATION.match(text) or NEGATED.match(text) or DUTY.match(text) or SOFT_INTEREST.match(text)
    )


def split_modal_clauses(clause: str, skills: re.Pattern):
    """Split independently qualified clauses such as 'SQL required, Python is a plus'."""
    start = 0
    for delimiter in MODAL_BREAK.finditer(clause):
        left = clause[start:delimiter.start()].strip()
        right = clause[delimiter.end():].strip()
        if not left or not right or CONCESSION.fullmatch(right) or left.count("(") != left.count(")"):
            continue
        join = (delimiter["join"] or "").lower()
        if join in {"except", "rather than"} and skills.search(left):
            yield left
            start = delimiter.start("join")
            continue
        contrast = join in {"but", "while", "whereas", "however"}
        if SHARED_SUFFIX.search(right) and not (contrast or has_assertion(left)):
            continue
        if QUALIFIER.match(right) or (skills.search(left) and (
            starts_assertion(right) or skills.search(right) and (contrast or has_assertion(left) and has_assertion(right))
        )):
            yield left
            start = delimiter.end()
    if clause[start:].strip():
        yield clause[start:].strip()


def classify_mentions(clause, hits, section, qualification=False, choice_span=None):
    """Label skill spans after clause splitting, stopping local triggers at parentheses."""
    if section == "other":
        label = "duty" if DUTY.match(clause) else "other"
        return [(hit, label) for hit in hits]

    # Scoped modifiers inside parentheses must not change earlier mentions. A
    # skill-free trailing note like "(preferred)" qualifies the containing phrase.
    nested = [p for p in PARENS.finditer(clause) if any(p.start() < h.start() < p.end() for h in hits)]
    main = clause
    for parens in reversed(nested):
        main = main[:parens.start()] + " " * (parens.end() - parens.start()) + main[parens.end():]

    example = EXAMPLE.search(main)
    if example:
        # Following bare names are examples until the clause ends. Explicit
        # disjunctive lists are identified separately by the caller.
        head = main[:example.start()]
    else:
        head = main
    # A trailing modal may modify the criterion and its whole example list.
    base = _assertion(main, head, section, qualification)
    parent_kind = {
        p.start(): _assertion(p[0][1:-1].strip(), p[0][1:-1].strip(), base, False)
        for p in nested
    }
    results = []
    for hit in hits:
        subscope = next((p for p in nested if p.start() < hit.start() < p.end()), None)
        local = main
        offset = 0
        if subscope:
            offset = subscope.start() + 1
            local = clause[offset:subscope.end() - 1]
        intro = EXAMPLE.search(local)
        learning = LEARNING_ALTERNATIVE.search(local)
        in_choice = choice_span and choice_span[0] <= hit.start() < choice_span[1]
        label = parent_kind[subscope.start()] if subscope else base
        if learning and hit.start() >= offset + learning.start():
            label = "duty"
        elif label in {"required", "optional"} and not in_choice and (
            intro and hit.start() >= offset + intro.end()
            or subscope and re.search(r"\bAPIs?\s*$", clause[:subscope.start()], re.I)
        ):
            label = "example"
        results.append((hit, label))
    return results


def _assertion(text, head, default, qualification):
    if DUTY.match(head):
        return "duty"
    if SOFT_INTEREST.match(head):
        return "other"
    if DEGREE_ONLY_CLAUSE.search(head) and not EXPLICIT_SKILL_BRIDGE.search(head):
        return "other"
    # The same assertion can say that a skill is preferred but not required.
    preferred = PREFERRED.search(NOT_REQUIRED.sub("", text))
    assertion = NOT_REQUIRED.sub("", text) if preferred else text
    if NO_REQUIREMENT.match(head) or NON_MODAL_NEGATION.match(head) or NEGATED.search(assertion):
        return "negated"
    if preferred:
        return "optional"
    if REQUIRED.search(head) and (default in {"required", "optional"} or REQUIRED_END.search(head)):
        return "required"
    if default in {"required", "optional"}:
        return default
    return "required" if qualification else "other"
