"""Conservative eligibility rule tagger with verbatim evidence quotes."""

from __future__ import annotations

import html
import os
import re
from html.parser import HTMLParser

MAX_DESCRIPTION_CHARS = 20_000
MAX_EV_CHARS = 140
# Bump when the rules change, so enrich re-tags stored descriptions.
TAGS_VERSION = 3

TAG_KEYS = ("citizenship", "sponsorship", "class_years", "degree", "term", "work_mode")
TAG_SOURCES = frozenset({"rules", "model", "reviewed"})
TAG_STATUSES = frozenset({"pending", "rules", "model", "reviewed"})
CITIZENSHIP_VALUES = frozenset({"required", "us_person", "export_check", "not_required", "unknown"})
SPONSORSHIP_VALUES = frozenset({"offered", "not_offered", "opt_cpt", "unknown"})
DEGREE_ORDER = ("bachelors", "masters", "phd")
DEGREE_VALUES = frozenset(DEGREE_ORDER)
WORK_MODE_VALUES = frozenset({"remote", "hybrid", "onsite", "unknown"})
TERM_RE = re.compile(r"^(?:summer|fall|spring|winter)_20\d{2}$")

_BLOCK_TAGS = frozenset({
    "br", "p", "li", "div", "h1", "h2", "h3", "h4", "h5", "h6",
    "tr", "section", "article", "ul", "ol", "dt", "dd", "blockquote",
})
_CELL_TAGS = frozenset({"td", "th"})


class _DescriptionHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in {"script", "style"}:
            self.hidden += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        elif tag in _CELL_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def html_to_text(value: str | None, *, max_chars: int = MAX_DESCRIPTION_CHARS) -> str:
    """Convert HTML or plain text into normalized plain text capped at max_chars."""
    if not value:
        return ""
    text = str(value)
    # Greenhouse often HTML-escapes HTML tags (&lt;p&gt;...&lt;/p&gt;).
    unescaped = html.unescape(text)
    if re.search(r"</?[a-z][a-z0-9]*(?:\s[^>]*)?>", unescaped, re.I):
        parser = _DescriptionHTMLParser()
        parser.feed(unescaped)
        parser.close()
        text = "".join(parser.parts)
    else:
        text = unescaped
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()
    if len(text) > max_chars:
        text = text[:max_chars]
    return text


def _extract_verbatim_quote(source: str, start: int, end: int, max_len: int = MAX_EV_CHARS) -> str:
    """Return a <= max_len verbatim substring of source containing source[start:end]."""
    # Trim leading/trailing whitespace from the match span itself.
    while start < end and source[start].isspace():
        start += 1
    while end > start and source[end - 1].isspace():
        end -= 1
    if start >= end:
        return ""

    # If the match itself exceeds max_len, trim cleanly at a word boundary.
    if end - start > max_len:
        cut = start + max_len
        space = source.rfind(" ", start + max_len // 2, cut)
        hi = space if space > start else cut
        return source[start:hi].strip()

    # Bound expansion to the enclosing line (avoid crossing paragraph breaks).
    line_start = source.rfind("\n", 0, start) + 1
    line_end = source.find("\n", end)
    if line_end == -1:
        line_end = len(source)

    # Prefer the enclosing sentence within the line if it fits in max_len.
    sent_lo = line_start
    for m in re.finditer(r"[.!?]\s+", source[line_start:start]):
        sent_lo = line_start + m.end()
    sent_hi = line_end
    after_sent = re.search(r"[.!?](?:\s|$)", source[end:line_end])
    if after_sent:
        sent_hi = end + after_sent.start() + 1

    # Strip leading/trailing whitespace inside [sent_lo, sent_hi].
    while sent_lo < start and source[sent_lo].isspace():
        sent_lo += 1
    while sent_hi > end and source[sent_hi - 1].isspace():
        sent_hi -= 1

    if sent_hi - sent_lo <= max_len:
        quote = source[sent_lo:sent_hi]
        if quote:
            return quote

    # Otherwise expand symmetrically around [start, end] within [sent_lo, sent_hi].
    budget = max_len - (end - start)
    left_target = max(sent_lo, start - budget // 2)
    right_target = min(sent_hi, left_target + max_len)
    left_target = max(sent_lo, right_target - max_len)

    # Snap left_target forward to a word boundary if we cut mid-word.
    if left_target > sent_lo and not source[left_target - 1].isspace():
        nxt = source.find(" ", left_target, start)
        if nxt != -1:
            left_target = nxt + 1
    # Snap right_target backward to a word boundary if we cut mid-word.
    if right_target < sent_hi and not source[right_target].isspace():
        prv = source.rfind(" ", end, right_target)
        if prv != -1:
            right_target = prv

    # Strip whitespace edges without losing the match.
    while left_target < start and source[left_target].isspace():
        left_target += 1
    while right_target > end and source[right_target - 1].isspace():
        right_target -= 1

    quote = source[left_target:right_target]
    if len(quote) > max_len:
        quote = source[start:min(end, start + max_len)].strip()
    return quote


_ABBREV_END_RE = re.compile(
    r"(?:\b[A-Za-z]\.|(?:Ph|Dr|Mr|Mrs|Ms|Jr|Sr|Inc|Corp|Dept|Gov|St)\.)\s*$",
    re.I,
)


def _split_line_segments(line: str):
    """Yield (offset_in_line, segment) without splitting after initialisms like U.S. or Ph.D."""
    cursor = 0
    for split_match in re.finditer(r"(?<=[.!?])\s+(?=[A-Z\"'(\[])", line):
        if _ABBREV_END_RE.search(line[:split_match.start()]):
            continue
        seg = line[cursor:split_match.start()]
        if seg.strip():
            yield cursor, seg
        cursor = split_match.end()
    tail = line[cursor:]
    if tail.strip():
        yield cursor, tail


def _iter_segments(text: str):
    """Yield (offset, segment_text) sentence-like slices preserving exact offsets into text."""
    for line_match in re.finditer(r"[^\n]+", text):
        line_start = line_match.start()
        line = line_match.group(0)
        for rel_off, seg in _split_line_segments(line):
            yield line_start + rel_off, seg


# ---------------------------------------------------------------------------
# Boilerplate filters
# ---------------------------------------------------------------------------

_EEO_RE = re.compile(
    r"\b(?:equal\s+(?:employment\s+)?opportunity|without\s+regard\s+to\b|"
    r"does\s+not\s+discriminate|non-?discrimination|affirmative\s+action|"
    r"protected\s+(?:veteran|characteristic|class|status)|"
    r"regardless\s+of\s+(?:race|color|religion|sex|gender|national\s+origin|citizenship|age))\b",
    re.I,
)

_EXPORT_BOILERPLATE_RE = re.compile(
    r"\b(?:ITAR|EAR|International\s+Traffic\s+in\s+Arms|Export\s+Administration\s+Regulations|"
    r"export[- ]control(?:led)?|U\.?S\.?\s+Person(?:s)?)\b",
    re.I,
)

_HEDGED_SCOPE_RE = re.compile(
    r"\b(?:certain\s+positions|some\s+positions|certain\s+roles|some\s+roles|"
    r"(?:for|in)\s+(?:some|certain)\s+(?:roles|positions)|"
    r"may\s+(?:require|need\s+to\s+be)|could\s+require|"
    r"may\s+not\s+(?:be\s+able\s+to\s+|provide|offer|sponsor))\b",
    re.I,
)

_PREFERRED_HEADING_RE = re.compile(
    r"^\s*[#*>+_-]*\s*(?:preferred|desired|nice\s+to\s+have|bonus|ideal\s+candidate|"
    r"what\s+sets\s+you\s+apart|ways\s+to\s+stand\s+out|we['’]?re\s+excited\s+if\s+you\s+have|"
    r"additional\s+qualifications|plus(?:es)?)\b",
    re.I,
)

_REQUIRED_HEADING_RE = re.compile(
    r"^\s*[#*>+_-]*\s*(?:required|requirements|minimum|basic\s+qualifications|"
    r"qualifications|what\s+you['’]?ll\s+bring|you\s+have|we['’]?re\s+looking\s+for|"
    r"eligibility|who\s+you\s+are|must\s+have|education)\b",
    re.I,
)

# ---------------------------------------------------------------------------
# Citizenship rules
# ---------------------------------------------------------------------------

_CITIZEN_OR_PR_RE = re.compile(
    r"\bcitizen(?:s|ship)?\s*(?:,|or|and|/|&)\s*(?:a\s+|an\s+)?"
    r"(?:(?:U\.?S\.?|United\s+States)\s+)?"
    r"(?:(?:lawful|legal|legally)\s+)?"
    r"(?:permanent\s+residen(?:t|ts|ce|cy)|green\s+card|u\.?s\.?\s+national|national|"
    r"refugee|asylee|u\.?s\.?\s+person|protected\s+individual|"
    r"(?:authorized|eligible)\s+to\s+work|(?:valid\s+)?(?:work\s+)?(?:visa|authorization))\b",
    re.I,
)

_STUDENT_VISA_CONTEXT_RE = re.compile(
    r"\b(?:F-?1|CPT|OPT|international\s+student\s+office)\b",
    re.I,
)

_NON_US_CLEARANCE_RE = re.compile(
    r"\b(?:UK|United\s+Kingdom|British|Canadian|Canada|Australian|Australia|NATO|BPSS|NV[12]|Baseline\s+Vetting)\b",
    re.I,
)

_NEGATION_BEFORE_RE = re.compile(
    r"\b(?:not|no|never|don['’]t|doesn['’]t|do\s+not|does\s+not|without|neither|nor)\b",
    re.I,
)

_CLAUSE_BREAK_RE = re.compile(r"[;]|,\s+(?:but|however|though|although|yet)\b", re.I)


def _has_preceding_negation(seg: str, pos: int) -> bool:
    window = seg[max(0, pos - 35):pos]
    parts = _CLAUSE_BREAK_RE.split(window)
    return bool(_NEGATION_BEFORE_RE.search(parts[-1]))


_CITIZEN_NOT_REQUIRED_RE = re.compile(
    r"\b(?:(?:U\.?S\.?|United\s+States)\s+)?citizenship\s+(?:is\s+)?not\s+required\b|"
    r"\bno\s+(?:U\.?S\.?|United\s+States)?\s*citizenship\s+required\b|"
    r"\b(?:does|do)\s+not\s+require\s+(?:(?:U\.?S\.?|United\s+States)\s+)?citizenship\b|"
    r"\b(?:do|does)\s+not\s+need\s+to\s+be\s+(?:an?\s+)?(?:U\.?S\.?|United\s+States)\s+citizen(?:s)?\b|"
    r"\bnot\s+(?:restricted|limited)\s+to\s+(?:U\.?S\.?|United\s+States)\s+citizens\b",
    re.I,
)

_CITIZEN_REQUIRED_RES = [
    re.compile(
        r"\b(?:U\.?S\.?|United\s+States)\s+citizenship\s+(?:is\s+)?(?:required|mandatory|needed|"
        r"a\s+(?:pre-?requisite|requirement|condition\s+of\s+employment))\b",
        re.I,
    ),
    re.compile(
        r"\b(?:must|required\s+to|need\s+to)\s+be\s+(?:an?\s+)?(?:U\.?S\.?|United\s+States)\s+citizen(?:s)?\b",
        re.I,
    ),
    re.compile(
        r"\b(?:open\s+only\s+to|limited\s+to|restricted\s+to|only\s+available\s+to|only)\s+"
        r"(?:U\.?S\.?|United\s+States)\s+citizens\b",
        re.I,
    ),
    re.compile(
        r"\b(?:requires?|requiring)\s+(?:U\.?S\.?|United\s+States)\s+citizenship\b",
        re.I,
    ),
    re.compile(
        r"\b(?:U\.?S\.?|United\s+States)\s+citizen(?:s|ship)?\s+only\b",
        re.I,
    ),
    re.compile(
        r"\b(?:U\.?S\.?|United\s+States)\s+citizenship\s+required\b",
        re.I,
    ),
]

_CLEARANCE_PREFERRED_RE = re.compile(
    r"\b(?:preferred|prefer(?:s|red)?|a\s+plus|is\s+a\s+plus|plus\b|desired|desirable|"
    r"nice\s+to\s+have|bonus|helpful|advantageous|ideal\s+candidate|strongly\s+preferred)\b",
    re.I,
)

_CLEARANCE_NEGATED_RE = re.compile(
    r"\b(?:no\s+(?:active\s+)?(?:(?:U\.?S\.?|DoD|federal|government)\s+)?(?:(?:Top\s+)?Secret\s+|TS\s*/\s*SCI\s+)?(?:security\s+)?clearance\s+(?:is\s+)?(?:required|needed|necessary)|"
    r"(?:security\s+|(?:Top\s+)?Secret\s+|TS\s*/\s*SCI\s+)?clearance\s+(?:is\s+)?not\s+(?:required|needed|necessary)|"
    r"(?:not\s+required|(?:do|does)\s+not\s+need|don['’]t\s+need|doesn['’]t\s+need)\s+to\s+(?:hold|have|possess|obtain|maintain)\s+(?:a\s+|an\s+)?(?:(?:Top\s+)?Secret\s+|TS\s*/\s*SCI\s+)?(?:security\s+)?clearance|"
    r"without\s+(?:a\s+|an\s+)?(?:security\s+)?clearance)\b",
    re.I,
)

_NON_SECURITY_CLEARANCE_RE = re.compile(
    r"\b(?:medical|health|tb|tuberculosis|customs|ground|height|overhead|safety|"
    r"building|physical|background(?:\s+check)?|child\s+abuse|criminal|fingerprint|export)\s+clearance\b|"
    r"\bclearance\s+from\s+(?:their|your|the|an?)\s+(?:[\w-]+\s+){0,3}(?:office|school|university|college|advisor|doctor|physician)\b",
    re.I,
)

_CLEARANCE_REQUIRED_RES = [
    re.compile(
        r"\bactive\s+(?:(?:U\.?S\.?|United\s+States|DoD|federal|government|national)\s+)?"
        r"(?:(?:Top\s+)?Secret(?:\s+security)?|TS\s*/\s*SCI|security)\s+clearance\b|\bactive\s+TS\s*/\s*SCI\b",
        re.I,
    ),
    re.compile(
        r"\b(?:(?:U\.?S\.?|United\s+States|DoD|federal|government|national)\s+)?"
        r"(?:(?:Top\s+)?Secret|TS\s*/\s*SCI|security)\s+clearance\s*,?\s*or\s+"
        r"(?:the\s+)?(?:ability|eligib(?:le|ility)|willing(?:ness)?)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:ability|able|eligib(?:le|ility)|willing(?:ness)?|qualify|"
        r"must\s+be\s+able\s+to)\s+"
        r"(?:[\w,'-]+\s+){0,5}(?:obtain|hold|have|possess|maintain|receive|acquire)\s+"
        r"(?:and\s+maintain\s+)?(?:a\s+|an\s+|the\s+)?"
        r"(?:(?:U\.?S\.?|United\s+States|DoD|federal|government|national)\s+)?"
        r"(?:(?:Top\s+)?Secret\s+|TS\s*/\s*SCI\s+)?(?:security\s+)?clearance\b",
        re.I,
    ),
    re.compile(
        r"\b(?:obtain|obtaining|must\s+(?:hold|have|possess|obtain|maintain)|"
        r"required\s+to\s+(?:hold|have|obtain|maintain))\s+"
        r"(?:and\s+maintain(?:ing)?\s+)?(?:a\s+|an\s+|the\s+)?"
        r"(?:(?:U\.?S\.?|United\s+States|DoD|federal|government|national)\s+)?"
        r"(?:(?:Top\s+)?Secret|TS\s*/\s*SCI|security)\s+clearances?\b",
        re.I,
    ),
    re.compile(
        r"\b(?:(?:(?:U\.?S\.?|United\s+States|DoD|federal|government)\s+)?"
        r"(?:(?:Top\s+)?Secret|TS\s*/\s*SCI|security)\s+clearance|TS\s*/\s*SCI)\s+"
        r"(?:is\s+)?(?:required|mandatory|necessary|needed|"
        r"a\s+(?:requirement|condition\s+of\s+employment|pre-?requisite))\b",
        re.I,
    ),
    re.compile(
        r"\b(?:requires?|requiring|must\s+(?:hold|have|possess|obtain|maintain)|"
        r"need\s+to\s+(?:hold|have|obtain|maintain))\s+(?:an?\s+)?(?:active\s+)?"
        r"(?:(?:(?:U\.?S\.?|United\s+States|DoD|federal|government)\s+)?"
        r"(?:(?:Top\s+)?Secret|TS\s*/\s*SCI|security)\s+clearance|TS\s*/\s*SCI)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:(?:must\s+be|be|are|candidates?\s+must\s+be|U\.?S\.?)\s+clearable|"
        r"clearable\s+(?:to|for)\s+(?:a\s+|an\s+)?(?:(?:Top\s+)?Secret|TS\s*/\s*SCI|security|DoD|government|U\.?S\.?))\b",
        re.I,
    ),
]

# ---------------------------------------------------------------------------
# Sponsorship rules
# ---------------------------------------------------------------------------

_SPONSORSHIP_NOT_OFFERED_RES = [
    re.compile(
        r"\bwithout\s+(?:the\s+need\s+for\s+|need\s+for\s+|requiring\s+|"
        r"restrictions\s+or\s+(?:the\s+)?need\s+for\s+|[\w-]+\s+){0,4}"
        r"(?:future\s+|current\s+|employer\s+|company\s+|visa\s+|work\s+|employment\s+|immigration\s+){0,3}"
        r"sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\b(?:not|do\s+not|does\s+not|don['’]t|doesn['’]t|no\s+need\s+to)\s+require\s+"
        r"(?:[\w-]+\s+){0,3}(?:visa\s+|work\s+|employment\s+|immigration\s+)?sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\b(?:cannot|can\s+not|will\s+not|won['’]t|do\s+not|don['’]t|does\s+not|doesn['’]t|"
        r"unable\s+to|not\s+able\s+to|not\s+currently\s+able\s+to)\s+"
        r"(?:[\w-]+\s+){0,5}(?:"
        r"sponsor(?:ing)?\s+(?:(?:applicants|candidates|individuals|students|interns|employees)\s+(?:for\s+)?)?"
        r"(?:(?:a|an|any)\s+)?(?:(?:work|employment|immigration|U\.?S\.?|non[- ]?immigrant)\s+){0,2}"
        r"(?:visas?|immigration|work\s+authori[sz]ation)\b|"
        r"provide\s+(?:[\w-]+\s+){0,3}sponsorship\b|"
        r"offer\s+(?:[\w-]+\s+){0,5}sponsorship\b|"
        r"support\s+(?:[\w-]+\s+){0,3}sponsorship\b|"
        r"take\s+over\s+sponsorship\b|"
        r"consider\s+(?:candidates|applicants)\s+who\s+(?:may\s+|will\s+)?(?:require|need)\s+"
        r"(?:[\w-]+\s+){0,4}sponsorship\b)",
        re.I,
    ),
    re.compile(
        r"\b(?:is|are)\s+not\s+(?:currently\s+)?(?:eligible\s+for|offering|providing|supporting)\s+"
        r"(?:[\w-]+\s+){0,3}(?:visa\s+|work\s+|employment\s+|immigration(?:-related)?\s+)?sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\bnot\s+currently\s+hiring\s+(?:candidates|applicants)[\w\s/-]{0,45}"
        r"who\s+(?:will\s+|may\s+)?(?:need|require)[\w\s,-]{0,50}sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\b(?:visa\s+|work\s+|employment\s+|immigration(?:-related)?\s+)?sponsorship\s+"
        r"(?:is\s+|will\s+)?(?:not\s+(?:be\s+)?(?:available|provided|offered|supported|considered)|unavailable)\b",
        re.I,
    ),
    re.compile(
        r"\bno\s+(?:visa|work|employment|immigration)(?:\s+(?:or\s+)?(?:visa|work|employment|immigration))?\s+sponsorship\b|"
        r"\bno\s+sponsorship\s+(?:is\s+|will\s+be\s+)?(?:available|offered|provided)\b",
        re.I,
    ),
    re.compile(
        r"\bdo\s+not\s+apply[\w\s]{0,35}if\s+you\s+(?:will\s+)?(?:need|require)[\w\s]{0,30}sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\b(?:unrestricted|permanent(?:ly)?|indefinite(?:ly)?)\s+(?:[\w-]+\s+){0,3}"
        r"(?:U\.?S\.?\s+|United\s+States\s+)?(?:work\s+authori[sz]ation|authori[sz]ed\s+to\s+work)\b",
        re.I,
    ),
    re.compile(
        r"\bauthori[sz]ed\s+to\s+work\s+(?:in\s+the\s+(?:U\.?S\.?|United\s+States)\s+)?"
        r"(?:permanently|indefinitely|without\s+restrictions?)\b",
        re.I,
    ),
]

_SPONSORSHIP_NOT_OFFERED_RES += [
    # "Sponsorship: Not Available" written as a field
    re.compile(
        r"\b(?:visa\s+|immigration\s+)?sponsorship\s*[:\u2013-]\s*(?:not\s+(?:available|offered|provided)|unavailable|none)\b",
        re.I,
    ),
    re.compile(r"^\W*no\s+(?:visa\s+)?sponsorship\W*$", re.I),
    # "Individuals who now or in the future require visa sponsorship are not eligible"
    re.compile(
        r"\b(?:individuals|candidates|applicants|students|those|persons)\s+(?:who\s+)?"
        r"(?:will\s+|may\s+|currently\s+)?(?:now\s+or\s+in\s+the\s+future\s+)?(?:need|require|needing|requiring)\s+"
        r"(?:[\w-]+\s+){0,4}sponsorship\b[\w\s,()/-]{0,60}?\b(?:are|is|will\s+be)\s+not\s+(?:be\s+)?eligible\b",
        re.I,
    ),
    # "not considering applicants who require any form of immigration sponsorship"
    re.compile(
        r"\bnot\s+(?:currently\s+|presently\s+)?(?:hiring|considering|accepting(?:\s+applications\s+from)?)\s+"
        r"(?:candidates|applicants|individuals|students)\b[\w\s/,-]{0,60}?\bwho\s+"
        r"(?:will\s+|may\s+|currently\s+)?(?:now\s+or\s+in\s+the\s+future\s+)?(?:need|require)[\w\s,-]{0,60}sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\bunable\s+to\s+(?:provide|offer)\s+(?:internships?|positions?|employment)\s+to\s+"
        r"(?:students|candidates|applicants|individuals)\s+(?:who|that)\s+(?:require|need)[\w\s-]{0,30}sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\bno\s+relocation(?:\s+assistance)?\s+(?:or|and|nor)\s+(?:visa\s+)?sponsorship\s+(?:is|will\s+be)\s+"
        r"(?:provided|offered|available)\b",
        re.I,
    ),
    # "Future sponsorship for work authorization unavailable"
    re.compile(
        r"\bsponsorship\s+for\s+(?:U\.?S\.?\s+)?(?:work|employment)\s+authori[sz]ation\s+(?:is\s+)?"
        r"(?:not\s+available|unavailable)\b",
        re.I,
    ),
    re.compile(r"\bnot\s+a\s+position\s+for\s+which\s+(?:[\w-]+\s+)?sponsorship\b", re.I),
    re.compile(
        r"\b(?:will\s+not|won['\u2019]t|cannot|can\s?not|do\s+not|does\s+not|doesn['\u2019]t|don['\u2019]t|"
        r"unable\s+to|not\s+able\s+to|is\s+not|are\s+not)\s+(?:currently\s+|presently\s+)?sponsor(?:ing)?\s+"
        r"(?:a\s+new\s+applicant\s+for\s+employment\s+authori[sz]ation|for\s+work\s+authori[sz]ation|"
        r"(?:current\s+or\s+future\s+)?work\s+authori[sz]ation|or\s+obtain\s+export\s+licenses)\b",
        re.I,
    ),
    re.compile(r"\bunable\s+to\s+accommodate\s+(?:temporary\s+)?(?:student\s+)?work\s+authori[sz]ations?\b", re.I),
    re.compile(
        r"\b(?:immigration|visa)\s+sponsorship\s*\([^;]{0,140}?\)\s*(?:is\s+)?not\s+(?:currently\s+)?"
        r"(?:available|offered|provided)\b",
        re.I,
    ),
    re.compile(r"\b(?:does|do|will)\s+not\s+sponsor(?:\s*/\s*support)?\s+H-?1B\s+petitions\b", re.I),
    re.compile(
        r"\bwill\s+not\s+consider\s+this\s+(?:[\w-]+\s+){0,2}position\s+for\s+(?:immigration|visa)\s+sponsorship\b",
        re.I,
    ),
    re.compile(
        r"\bauthori[sz]ed\s+to\s+work\s+(?:for\s+any\s+employer\s+)?in\s+the\s+(?:U\.?S\.?|United\s+States)\s+"
        r"now\s+and\s+in\s+the\s+future\b",
        re.I,
    ),
    re.compile(r"\bwithout\s+needing\s+(?:us|the\s+company)\s+to\s+sponsor\b", re.I),
    re.compile(
        r"\bwithout\s+the\s+need\s+for\s+current\s+or\s+future\s+[\w\s]{0,40}?sponsorship\b",
        re.I,
    ),
    re.compile(r"\bwill\s+not\s+be\s+providing\s+(?:OPT|CPT|visa)\s+support\b", re.I),
    re.compile(
        r"\bwithout\s+(?:current,?\s+or\s+future,?\s+)?need\s+(?:of|for)\s+(?:visa\s+)?sponsorship\b",
        re.I,
    ),
]

_SPONSORSHIP_OFFERED_RES = [
    re.compile(
        r"\b(?:visa|employment|work|immigration)\s+sponsorship\s+(?:is|will\s+be)\s+"
        r"(?:available|provided|offered)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:we|the\s+company|employer)\s+(?:do|will|can)\s+(?:provide|offer)\s+"
        r"(?:[\w-]+\s+){0,2}(?:visa|employment|work|immigration)\s+sponsorship\b",
        re.I,
    ),
]

_SPONSORSHIP_OFFERED_RES += [
    re.compile(
        r"\b(?:we|the\s+company)(?:\s+|['’])(?:do|will|can|also|(?:are|re)\s+(?:happy|able|glad)\s+to)\s+(?:also\s+)?sponsor\s+"
        r"(?:and\s+take\s+over\s+sponsorship\s+of\s+)?(?:(?:U\.?S\.?|work|employment)\s+)?"
        r"(?:visas?|international\s+candidates)\b",
        re.I,
    ),
    re.compile(r"\bwe\s+sponsor\s+(?:U\.?S\.?\s+)?(?:work\s+)?visas\b", re.I),
    re.compile(r"\bsponsor\s+visa['\u2019]?s\s+if\s+needed\b", re.I),
    re.compile(r"\bsponsorship\s+is\s+available\s+for\s+this\s+(?:position|role)\b", re.I),
    re.compile(r"\bH-?1B\s+sponsorship\s+(?:is\s+)?available\b", re.I),
    re.compile(r"\b(?:offer|provide)\s+(?:CPT,?\s+)?(?:OPT,?\s+)?(?:and\s+)?H-?1B\s+sponsorship\b", re.I),
    re.compile(r"\bcandidates\s+requiring\s+visa\s+sponsorship\s+are\s+welcome\s+to\s+apply\b", re.I),
    re.compile(r"\bvisa\s+sponsorship\s+for\s+(?:eligible|qualified)\s+candidates\b", re.I),
    re.compile(r"\bU\.?S\.?\s+visa\s+sponsorship\s*:\s*if\s+you\s+are\s+exceptional,\s+we\s+will\s+sponsor\b", re.I),
]

# OPT/CPT accepted, with no word on longer-term sponsorship.
_SPONSORSHIP_OPT_CPT_RES = [
    re.compile(r"\bwelcome\s+applicants\s+eligible\s+under\s+(?:CPT|OPT)(?:\s+or\s+(?:CPT|OPT))?\b", re.I),
    re.compile(r"\b(?:OPT\s*/\s*CPT|CPT\s*/\s*OPT)\s+candidates\s+(?:are\s+)?welcome\b", re.I),
    re.compile(r"\b(?:we\s+)?(?:accept|welcome)\s+students\s+eligible\s+for\s+(?:CPT|OPT)\b", re.I),
    re.compile(r"\bF-?1\s+students\s+are\s+eligible\s+if\s+they\s+are\s+using\s+(?:Curricular\s+Practical\s+Training|CPT|OPT)\b", re.I),
    re.compile(r"\b(?:and|we)\s+support\s+(?:CPT|OPT)\b", re.I),
    re.compile(r"\bability\s+to\s+use\s+OPT\b", re.I),
]

_NEGATIVE_PREFIX_RE = re.compile(r"\b(?:not|no|never|unable|cannot|can't|won't|don't|doesn't)\s*$", re.I)
_INCLUSIVE_SPONSORSHIP_PREFIX_RE = re.compile(r"\b(?:with\s+or|whether\s+or\s+not|require\s+or|need\s+or)\s*$", re.I)
_NARROW_VISA_CAVEAT_RE = re.compile(r"\b(?:new\s+H-?1B|J-?1(?:\s+visas?)?)\b", re.I)

# ---------------------------------------------------------------------------
# Graduation window -> class_years rules
# ---------------------------------------------------------------------------

_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)

_GRAD_RANGE_RE = re.compile(
    rf"\b(?:graduat(?:e|es|ing|ion)(?:\s+date)?|degree\s+completion)"
    rf"(?:\s+(?:is|must\s+be|of|date\s+is))?\s+(?:between|from)\s+"
    rf"{_MONTH}\.?\s+(?:\d{{1,2}},?\s+)?(?P<y1>20[2-3]\d)\s*"
    rf"(?:and|to|through|thru|or|[-–—])\s*"
    rf"{_MONTH}\.?\s+(?:\d{{1,2}},?\s+)?(?P<y2>20[2-3]\d)\b",
    re.I,
)

_GRAD_YEAR_LIST_RE = re.compile(
    r"\b(?:(?:target|expected|anticipated)\s+)?graduat(?:e|es|ing|ion)\s+"
    r"(?:date|year|years|class)?\s*(?:of|in|:)?\s*"
    r"(?P<years>20[2-3]\d(?:\s*(?:,|/|or|and|[-–—])\s*(?:or\s+)?20[2-3]\d){0,3})(?![0-9])",
    re.I,
)

_CLASS_OF_RE = re.compile(
    r"\bclass\s+of\s+(?P<years>20[2-3]\d(?:\s*(?:,|/|or|and|[-–—])\s*(?:or\s+)?20[2-3]\d){0,3})(?![0-9])",
    re.I,
)

_OPEN_BOUND_AFTER_RE = re.compile(
    r"^\s*(?:or\s+(?:later|after|earlier|before|beyond)|and\s+(?:later|after|beyond)|\+|onwards?)\b",
    re.I,
)

_OPEN_BOUND_BEFORE_RE = re.compile(
    r"\b(?:after|before|by|prior\s+to|no\s+(?:later|earlier)\s+than|on\s+or\s+(?:after|before)|through)\s*$",
    re.I,
)

# ---------------------------------------------------------------------------
# Degree rules
# ---------------------------------------------------------------------------

_DEGREE_CONTEXT_RE = re.compile(
    r"\b(?:pursuing|enrolled(?:\s+full[- ]?time)?\s+in|working\s+towards?|studying\s+(?:for|towards?)|"
    r"degree[- ]seeking|scheduled\s+to\s+obtain|remaining\s+in|"
    r"must\s+(?:hold|have|be\s+enrolled\s+in)|currently\s+enrolled|"
    r"active(?:ly)?\s+enrolled|student\s+(?:working|pursuing|in)|"
    r"(?:bachelor['’]?s|master['’]?s|ph\.?d\.?|doctorate|undergraduate|B\.S\.|B\.A\.|M\.S\.|M\.A\.)\s+degree\b)",
    re.I,
)

_DEGREE_EQUIV_RE = re.compile(
    r"\b(?:equivalent\s+(?:practical\s+|work\s+|professional\s+)?experience|"
    r"regardless\s+of\s+educational\s+background|"
    r"high\s+school\s+diploma|GED\b)\b",
    re.I,
)

_DEGREE_ASSOCIATE_RE = re.compile(r"\bassociate(?:['’]s)?\b", re.I)

_DEGREE_LEVEL_RES = {
    "bachelors": re.compile(
        r"\b(?:bachelor(?:['’]s|s['’]?)?|undergraduate|undergrad|baccalaureate|B\.S\.|B\.A\.|BS/MS|BA/BS)\b",
        re.I,
    ),
    "masters": re.compile(
        r"\b(?:master(?:['’]s|s['’]?)?|M\.S\.|M\.A\.|MBA|MS/PhD|BS/MS)\b",
        re.I,
    ),
    "phd": re.compile(
        r"\b(?:Ph\.?D\.?|doctorate|doctoral|MS/PhD)\b",
        re.I,
    ),
}

_DEGREE_ABBREV_CASE_RES = {
    "bachelors": re.compile(r"\b(?:BS|BA|BSc|BE|BEng)\b"),
    "masters": re.compile(r"\b(?:MS|MA|MSc|MEng)\b"),
}

_GRADUATE_DEGREE_RE = re.compile(
    r"\bgraduate\s+(?:degree|student|program|level)\b",
    re.I,
)

_GENERIC_DEGREE_ONLY_RE = re.compile(
    r"\b(?:pursuing|working\s+towards?|enrolled\s+in)\s+(?:a\s+|an\s+)?(?:college\s+|university\s+)?degree\b",
    re.I,
)

# ---------------------------------------------------------------------------
# Term rules
# ---------------------------------------------------------------------------

_SEASON_YEAR_RE = re.compile(
    r"\b(?P<season>summer|spring|fall|autumn|winter)\s*(?:of\s+)?(?P<year>20[2-3]\d)\b|"
    r"\b(?P<year2>20[2-3]\d)\s+(?P<season2>summer|spring|fall|autumn|winter)\b",
    re.I,
)

_MONTH_RANGE_TERM_RES = [
    (
        "summer",
        re.compile(
            r"\b(?:June|Jun\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?(?:\s+20[2-3]\d)?\s*"
            r"(?:[-–—]|\b(?:to|through|thru)\b)\s*(?:August|Aug\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?\s+(?P<year>20[2-3]\d)\b",
            re.I,
        ),
    ),
    (
        "spring",
        re.compile(
            r"\b(?:January|Jan\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?(?:\s+20[2-3]\d)?\s*"
            r"(?:[-–—]|\b(?:to|through|thru)\b)\s*(?:May|April|Apr\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?\s+(?P<year>20[2-3]\d)\b",
            re.I,
        ),
    ),
    (
        "spring",
        re.compile(
            r"\b(?:February|Feb\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?(?:\s+20[2-3]\d)?\s*"
            r"(?:[-–—]|\b(?:to|through|thru)\b)\s*(?:April|Apr\.?|May)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?\s+(?P<year>20[2-3]\d)\b",
            re.I,
        ),
    ),
    (
        "fall",
        re.compile(
            r"\b(?:September|Sep\.?|Sept\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?(?:\s+20[2-3]\d)?\s*"
            r"(?:[-–—]|\b(?:to|through|thru)\b)\s*(?:December|Dec\.?|November|Nov\.?)(?:\s+\d{1,2}(?:st|nd|rd|th)?,?)?\s+(?P<year>20[2-3]\d)\b",
            re.I,
        ),
    ),
]

_TERM_EXCLUDE_CONTEXT_RE = re.compile(
    r"\b(?:graduat(?:e|es|ing|ion)|degree\s+completion|class\s+of|"
    r"enrolled\s+(?:full[- ]?time\s+)?in\s+(?:fall|spring|summer|winter)|"
    r"return(?:ing)?\s+to\s+(?:school|university|college|classes)|"
    r"post[- ]internship|after\s+the\s+internship)\b",
    re.I,
)

# ---------------------------------------------------------------------------
# Work mode rules
# ---------------------------------------------------------------------------

_WORK_MODE_HYBRID_RE = re.compile(
    r"\bhybrid\s+(?:role|position|internship|co-?op|work(?:place|ing)?|schedule|environment|"
    r"model|arrangement|opportunity|in\s+[A-Z]|at\s+our|from\b|\d+[- ]?week)\b|"
    r"\b(?:work|working|operates?|based)\s+(?:in\s+a\s+|on\s+a\s+)?hybrid\b|"
    r"\bfull[- ]?time,\s*hybrid\b|"
    r"\(\s*hybrid\s*\)|"
    r"\bwork\s*(?:mode|type|arrangement|location)\s*[:–-]\s*hybrid\b",
    re.I,
)

_WORK_MODE_HYBRID_TECH_RE = re.compile(
    r"\bhybrid\s+(?:cloud|electric|vehicle|propulsion|power|energy|architecture|engine|systems?|learning|ai|ml)\b",
    re.I,
)

_WORK_MODE_REMOTE_RE = re.compile(
    r"\b(?:100%\s+|fully\s+|entirely\s+)?remote\s+(?:role|position|internship|co-?op|workplace|"
    r"opportunity|job|eligible|friendly|arrangement|work\s+(?:arrangement|environment|option|available|is\s+being\s+considered))\b|"
    r"\b(?:100%|fully|entirely)\s+remote\s+work\b|"
    r"\bwork(?:ing)?\s+(?:100%|fully|entirely)\s+remotely\b|"
    r"\bthis\s+(?:role|position|internship)\s+is\s+(?:100%\s+|fully\s+|entirely\s+)?remote\b|"
    r"\(\s*(?:100%\s+|fully\s+)?remote\s*\)|"
    r"\bwork\s*(?:mode|type|arrangement|location)\s*[:–-]\s*(?:100%\s+|fully\s+)?remote\b",
    re.I,
)

_WORK_MODE_REMOTE_NEG_RE = re.compile(
    r"\b(?:not\s+(?:a\s+)?remote|no\s+remote|unable\s+to\s+offer\s+remote|"
    r"remote\s+(?:sensing|control|access|desktop|server|site|locations?|monitoring|work\s+is\s+not)|"
    r"on-?site|in-?office|in\s+office|hybrid)\b",
    re.I,
)

_WORK_MODE_MIXED_RE = re.compile(
    r"\b(?:in[- ]?office\s+or\s+hybrid|on-?site\s+or\s+hybrid|hybrid\s+or\s+(?:in[- ]?office|on-?site|remote)|"
    r"remote\s+or\s+(?:hybrid|on-?site|in[- ]?office))\b",
    re.I,
)

_WORK_MODE_ONSITE_RE = re.compile(
    r"\b(?:100%\s+|fully\s+)?(?:on-?site|in-?person|in-?office)\s+"
    r"(?:role|position|internship|co-?op|work(?:place)?|experience|program|at\s+our|in\s+our|\d+\s+days)\b|"
    r"\bthis\s+(?:role|position|internship)\s+is\s+(?:100%\s+|fully\s+)?(?:on-?site|in-?person|in-?office)\b|"
    r"\b(?:required|expected)\s+to\s+work\s+(?:on-?site|in-?person|in\s+(?:the\s+)?office)\b|"
    r"\(\s*(?:on-?site|in-?person|in-?office)\s*\)|"
    r"\bwork\s*(?:mode|type|arrangement|location)\s*[:–-]\s*(?:on-?site|in-?person|in-?office)\b",
    re.I,
)

# A location field states the work mode directly ("Remote", "Remote - US",
# "Austin, TX (Remote)", "Dublin, OH / Hybrid"), so the mode word must anchor a
# location segment: at its start or end, in parentheses, or next to a separator.
# That keeps facility and place names such as "Remote Sensing Lab",
# "Remote Operations Center", and "123 Remote Road" from counting as remote work.
_LOCATION_SEGMENT_SPLIT_RE = re.compile(r"[;|•·\n]+")
_LOCATION_MODE_TOKENS = {
    "remote": r"(?:(?:100%|fully|entirely)\s+)?remote(?:\s+work)?|work\s+from\s+home|wfh",
    "hybrid": r"hybrid",
    "onsite": r"on[-\s]?site|onsite|in[-\s]office|in[-\s]person",
}
_LOCATION_MODE_FALSE_FOLLOWERS = (
    r"sensing|control|access|desktop|server|monitoring|operations?|road|street|avenue|"
    r"drive|lane|creek|village|lab|center|centre|facility|cloud|electric|vehicle|"
    r"propulsion|power|energy|architecture|engine|systems?|learning|parking|gym|cafeteria"
)


def _location_mode_re(token: str) -> re.Pattern:
    return re.compile(
        # Segment starts with the mode: "Remote", "Remote - US", "Remote, California",
        # "Remote in the US", "Hybrid or Remote", "Onsite in Austin".
        rf"^\s*(?:{token})(?:\s*(?:$|[)\].,;:!?]|[-–—/:,(])"
        rf"|\s+(?:in|within|from|based|or|and|only|first|eligible|friendly|options?|role|position|"
        rf"internship|job|us|usa|u\.s\.a?\.?|united\s+states|global|worldwide|anywhere)\b"
        # "Remote California" / "Remote CA", but not "Remote Sensing".
        rf"|\s+(?!{_LOCATION_MODE_FALSE_FOLLOWERS}\b)"
        rf"(?-i:[A-Z]{{2}}\b|[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?"
        rf"(?:\s*,\s*(?:[A-Z]{{2}}|US|USA))?\s*$))"
        # Parenthetical marker anywhere: "San Francisco, CA (Remote)".
        rf"|\(\s*(?:{token})\s*\)"
        # Segment ends with the mode after a separator or choice word:
        # "Austin, TX / Remote", "US - Remote", "Hybrid or Remote".
        rf"|(?:[-–—/:,]\s*|\b(?:or|and)\s+)(?:{token})\s*[)\].]*\s*$"
        # Geographic scope before the mode: "US Remote", "California Remote".
        rf"|^\s*(?:us|usa|u\.s\.a?\.?|united\s+states|global|worldwide|"
        rf"(?-i:[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?|[A-Z]{{2,}}))\s+(?:{token})\s*$",
        re.I,
    )


_LOCATION_WORK_MODE_RES = {
    mode: _location_mode_re(token) for mode, token in _LOCATION_MODE_TOKENS.items()
}
_LOCATION_MODE_NEG_RES = {
    mode: re.compile(
        rf"\b(?:not|no|never|non)[-\s]+(?:a\s+)?(?:{token})\b"
        rf"|\b(?:{token})\s+(?:work\s+)?(?:is\s+)?not\s+(?:available|offered|an?\s+option)\b",
        re.I,
    )
    for mode, token in _LOCATION_MODE_TOKENS.items()
}


def _iter_sectioned_segments(text: str):
    """Yield (section, offset, segment_text) tracking preferred/required headings."""
    section = "neutral"
    for line_match in re.finditer(r"[^\n]+", text):
        line_start = line_match.start()
        line = line_match.group(0)
        stripped = line.strip()
        if len(stripped) <= 70:
            if _PREFERRED_HEADING_RE.match(stripped):
                section = "preferred"
                continue
            if _REQUIRED_HEADING_RE.match(stripped):
                section = "required"
                continue
        for rel_off, seg in _split_line_segments(line):
            yield section, line_start + rel_off, seg


def _match_clearance_required(seg: str, section: str):
    if section == "preferred":
        return None
    if (
        _CLEARANCE_PREFERRED_RE.search(seg)
        or _CLEARANCE_NEGATED_RE.search(seg)
        or _NON_SECURITY_CLEARANCE_RE.search(seg)
        or _NON_US_CLEARANCE_RE.search(seg)
        or _STUDENT_VISA_CONTEXT_RE.search(seg)
    ):
        return None
    for pat in _CLEARANCE_REQUIRED_RES:
        m = pat.search(seg)
        if m and not _has_preceding_negation(seg, m.start()):
            return m
    return None


_US = r"(?:U\.?S\.?|United\s+States)"
_Q = r"[\"“”']?"

# Export-control rules that limit a role to US persons: citizens, green card holders,
# refugees and asylees. F-1 and H-1B holders are not US persons.
_US_PERSON_RES = [
    re.compile(
        rf"\b(?:must|required\s+to|need\s+to|have\s+to)\s+(?:either\s+)?(?:be|qualify\s+as)\s+(?:an?\s+)?{_Q}{_US}\s+persons?\b",
        re.I,
    ),
    re.compile(rf"\b{_Q}{_US}\s+persons?{_Q}(?:\s+status)?\s+(?:is\s+)?required\b", re.I),
    re.compile(rf"\brequires?\s+(?:an?\s+)?{_Q}{_US}\s+persons?{_Q}(?:\s+status)?", re.I),
    re.compile(rf"\bonly\s+(?:hire\s+)?{_Q}{_US}\s+persons{_Q}", re.I),
    re.compile(rf"\bonly\s+{_US}\s+persons\s+will\s+be\s+considered\b", re.I),
    re.compile(rf"\b{_Q}{_US}\s+persons?{_Q}\s+(?:status\s+)?(?:is\s+)?required\b", re.I),
    re.compile(
        rf"\bmust\s+(?:either\s+)?be\s+(?:an?\s+)?(?:{_US}\s+)?citizens?(?:\s+or\s+nationals?)?\s*(?:,|or)\s*(?:an?\s+)?"
        rf"(?:{_US}\s+)?(?:lawful\s+|legal\s+)?(?:{_US}\s+)?(?:permanent\s+resident|green\s+card)",
        re.I,
    ),
    re.compile(rf"\b{_US}\s+Citizenship\s+or\s+(?:Green\s+Card|Permanent\s+Resident)\b", re.I),
    re.compile(rf"\bproof\s+of\s+{_US}\s+Person\s+Status\b", re.I),
    re.compile(r"\bcitizen\s+or\s+green\s+card\s+holder\b", re.I),
]

# Another way in (an export license or other authorization), or a hedge ("may need to be").
_US_PERSON_ALTERNATIVE_RE = re.compile(
    r"\bor\b[^.;]{0,80}?(?:export\s+licen[cs]|deemed\s+export|eligible\s+to\s+obtain\s+the\s+required\s+authori[sz]ation|"
    r"approved\s+for\s+an\s+export|eligible\s+for\s+(?:an?\s+)?(?:export\s+)?licen[cs]|\w+\s+student\s+with\s+work\s+authori[sz]ation)|"
    r"\b(?:may|might)\s+(?:need|have|be\s+required)\s+to\b|\bmay\s+be\s+contingent\b|"
    r"\b(?:where|if|when)\s+(?:the|this|a)\s+(?:position|role)\s+requires\b|\bif\s+(?:the|this)\s+(?:position|role)\s+is\s+so\s+designated\b",
    re.I,
)


def _match_us_person(seg: str, section: str):
    """Return ("us_person" | "export_check", match) for an export-control US-person rule.

    Every pattern says must, required or only, so a "Nice to have" heading above it does not apply.
    """
    for pat in _US_PERSON_RES:
        m = pat.search(seg)
        if m and not _has_preceding_negation(seg, m.start()):
            if _US_PERSON_ALTERNATIVE_RE.search(seg):
                return "export_check", m
            return "us_person", m
    return None


def _tag_citizenship(title: str, text: str) -> dict | None:
    hits: list[tuple[str, str]] = []
    sources = (
        (title, (("neutral", off, seg) for off, seg in _iter_segments(title)) if title else ()),
        (text, _iter_sectioned_segments(text) if text else ()),
    )
    for source, segments in sources:
        if not source:
            continue
        for section, seg_off, seg in segments:
            if _EEO_RE.search(seg):
                continue
            us_person = None if _HEDGED_SCOPE_RE.search(seg) else _match_us_person(seg, section)
            if us_person:
                val, m_up = us_person
                ev = _extract_verbatim_quote(source, seg_off + m_up.start(), seg_off + m_up.end())
                if ev:
                    hits.append((val, ev))
                continue
            if _CITIZEN_OR_PR_RE.search(seg):
                continue
            if _HEDGED_SCOPE_RE.search(seg):
                continue
            m_clear = _match_clearance_required(seg, section)
            # Ignore generic export-control / ITAR U.S. Person boilerplate unless explicit citizenship or clearance is required.
            if _EXPORT_BOILERPLATE_RE.search(seg) and not m_clear and not re.search(
                r"\b(?:U\.?S\.?|United\s+States)\s+citizenship\s+(?:is\s+)?(?:required|a\s+pre-?requisite)\b",
                seg,
                re.I,
            ):
                continue
            m_not = _CITIZEN_NOT_REQUIRED_RE.search(seg)
            if m_not:
                ev = _extract_verbatim_quote(source, seg_off + m_not.start(), seg_off + m_not.end())
                if ev:
                    hits.append(("not_required", ev))
                continue
            if section == "preferred" or _CLEARANCE_PREFERRED_RE.search(seg) or _STUDENT_VISA_CONTEXT_RE.search(seg):
                continue
            matched = False
            for pat in _CITIZEN_REQUIRED_RES:
                m = pat.search(seg)
                if m and not _has_preceding_negation(seg, m.start()):
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        hits.append(("required", ev))
                        matched = True
                    break
            if not matched and m_clear:
                ev = _extract_verbatim_quote(source, seg_off + m_clear.start(), seg_off + m_clear.end())
                if ev:
                    hits.append(("required", ev))
    values = {v for v, _ in hits}
    if "not_required" in values and len(values) > 1:
        return None
    # Strictest rule wins: citizens only > US persons only > export-control review.
    for val in ("required", "us_person", "export_check", "not_required"):
        if val in values:
            ev = next(e for v, e in hits if v == val)
            return {"v": val, "src": "rules", "ev": ev}
    return None


_SPONSORSHIP_FIELD_NO_RE = re.compile(
    r"^[ \t]*(?:visa\s+)?sponsorship[ \t]*:?[ \t]*\n[ \t]*(?:no|not\s+available|none)[ \t]*$",
    re.I | re.M,
)


def _tag_sponsorship(title: str, text: str) -> dict | None:
    hits: list[tuple[str, str]] = []
    if text:
        m_field = _SPONSORSHIP_FIELD_NO_RE.search(text)
        if m_field:
            hits.append(("not_offered", m_field.group(0).strip()))
    for source in (title, text):
        if not source:
            continue
        for seg_off, seg in _iter_segments(source):
            if _EEO_RE.search(seg) or _HEDGED_SCOPE_RE.search(seg):
                continue
            for pat in _SPONSORSHIP_NOT_OFFERED_RES:
                m = pat.search(seg)
                if not m:
                    continue
                prefix = seg[max(0, m.start() - 30):m.start()]
                if _INCLUSIVE_SPONSORSHIP_PREFIX_RE.search(prefix):
                    continue
                if _NARROW_VISA_CAVEAT_RE.search(m.group(0)):
                    continue
                ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                if ev:
                    hits.append(("not_offered", ev))
                break
            for pat in _SPONSORSHIP_OFFERED_RES:
                m = pat.search(seg)
                if m:
                    prefix = seg[max(0, m.start() - 25):m.start()]
                    if _NEGATIVE_PREFIX_RE.search(prefix):
                        continue
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        hits.append(("offered", ev))
                    break
            for pat in _SPONSORSHIP_OPT_CPT_RES:
                m = pat.search(seg)
                if m:
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        hits.append(("opt_cpt", ev))
                    break
    values = {v for v, _ in hits}
    if {"offered", "not_offered"} <= values:
        return None
    # OPT/CPT acceptance is the weakest statement: an explicit yes or no on sponsorship wins.
    for val in ("not_offered", "offered", "opt_cpt"):
        if val in values:
            ev = next(e for v, e in hits if v == val)
            return {"v": val, "src": "rules", "ev": ev}
    return None


def _tag_class_years(title: str, text: str) -> dict | None:
    candidates: list[tuple[tuple[int, ...], str]] = []
    for source in (title, text):
        if not source:
            continue
        for section, seg_off, seg in _iter_sectioned_segments(source):
            if section == "preferred" or _EEO_RE.search(seg) or _HEDGED_SCOPE_RE.search(seg):
                continue
            if re.search(
                r"\b(?:preferred|optional|not\s+required|need\s+not|"
                r"not\s+(?:be\s+)?graduat\w*|exclude[sd]?|ineligible)\b",
                seg, re.I,
            ):
                continue
            # 1. Bounded month-year range: "graduation date between September 2027 to August 2028"
            m = _GRAD_RANGE_RE.search(seg)
            if m:
                y1, y2 = int(m.group("y1")), int(m.group("y2"))
                if 2024 <= y1 <= y2 <= 2035 and (y2 - y1) <= 4:
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        candidates.append((tuple(range(y1, y2 + 1)), ev))
                    continue

            # 2. Explicit year list: "target graduation date of 2027 or 2028", "Graduation year 2026, 2027, or 2028", "Class of 2028"
            for pat in (_GRAD_YEAR_LIST_RE, _CLASS_OF_RE):
                m = pat.search(seg)
                if not m:
                    continue
                before = seg[max(0, m.start() - 25):m.start()]
                after = seg[m.end():m.end() + 25]
                if _OPEN_BOUND_BEFORE_RE.search(before) or _OPEN_BOUND_AFTER_RE.search(after):
                    continue
                raw_years = [int(y) for y in re.findall(r"20[2-3]\d", m.group("years"))]
                if not raw_years:
                    continue
                # If separated by a dash (e.g., 2027-2029), expand inclusive range.
                if re.search(r"20[2-3]\d\s*[-–—]\s*20[2-3]\d", m.group("years")) and len(raw_years) == 2:
                    y1, y2 = raw_years
                    if 2024 <= y1 <= y2 <= 2035 and (y2 - y1) <= 4:
                        years = tuple(range(y1, y2 + 1))
                    else:
                        continue
                else:
                    years = tuple(sorted(set(raw_years)))
                if years and all(2024 <= y <= 2035 for y in years) and len(years) <= 5:
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        candidates.append((years, ev))
                    break

    if not candidates:
        return None
    distinct = {yrs for yrs, _ in candidates}
    if len(distinct) != 1:
        return None
    years, ev = candidates[0]
    return {"v": list(years), "src": "rules", "ev": ev}


def _extract_degree_levels(clause: str) -> list[str]:
    found: set[str] = set()
    for level, pat in _DEGREE_LEVEL_RES.items():
        if pat.search(clause):
            found.add(level)
    for level, pat in _DEGREE_ABBREV_CASE_RES.items():
        if pat.search(clause):
            found.add(level)
    if _GRADUATE_DEGREE_RE.search(clause):
        found.add("masters")
        found.add("phd")
    return [lvl for lvl in DEGREE_ORDER if lvl in found]


def _tag_degree(title: str, text: str) -> dict | None:
    # Check title first for explicit student-track degree titles like "PhD Intern", "Master's Intern".
    title_hits: list[tuple[list[str], str]] = []
    if title:
        for pat in (
            re.compile(r"\b(Ph\.?D\.?)\s+(?:intern|co-?op)\b", re.I),
            re.compile(r"\b(Master['’]?s|MBA)\s+(?:intern|co-?op)\b", re.I),
            re.compile(r"\b(Undergrad(?:uate)?|Bachelor['’]?s)\s+(?:intern|co-?op)\b", re.I),
        ):
            m = pat.search(title)
            if m:
                levels = _extract_degree_levels(m.group(0))
                if levels:
                    ev = _extract_verbatim_quote(title, m.start(), m.end())
                    if ev:
                        title_hits.append((levels, ev))

    required_hits: list[tuple[list[str], str]] = []
    preferred_hits: list[tuple[list[str], str]] = []
    has_required_generic_only = False
    has_floor_waiver = False

    section = "neutral"
    for line_match in re.finditer(r"[^\n]+", text or ""):
        line_start = line_match.start()
        line = line_match.group(0)
        stripped = line.strip()
        if len(stripped) <= 70:
            if _PREFERRED_HEADING_RE.match(stripped):
                section = "preferred"
                continue
            if _REQUIRED_HEADING_RE.match(stripped):
                section = "required"
                continue

        for rel_off, seg in _split_line_segments(line):
            seg_off = line_start + rel_off
            if not seg.strip() or _EEO_RE.search(seg):
                continue

            is_pref = section == "preferred" or bool(
                re.search(r"\b(?:preferred|nice\s+to\s+have|ideal\s+candidate|a\s+plus|desired)\b", seg, re.I)
            )
            if _DEGREE_EQUIV_RE.search(seg):
                if not is_pref:
                    has_floor_waiver = True
                continue
            if not _DEGREE_CONTEXT_RE.search(seg):
                continue
            if _DEGREE_ASSOCIATE_RE.search(seg):
                if not is_pref:
                    has_floor_waiver = True
                continue

            levels = _extract_degree_levels(seg)
            if not levels:
                if not is_pref and _GENERIC_DEGREE_ONLY_RE.search(seg):
                    has_required_generic_only = True
                continue

            m_ctx = _DEGREE_CONTEXT_RE.search(seg)
            ev = _extract_verbatim_quote(text, seg_off + m_ctx.start(), seg_off + m_ctx.end())
            if not ev:
                continue
            if is_pref:
                preferred_hits.append((levels, ev))
            else:
                required_hits.append((levels, ev))

    if has_floor_waiver:
        return None
    if required_hits:
        # Union levels if all required hits agree on minimum level; if ambiguous, take the lowest floor or omit?
        # Keep precision high: union all explicitly accepted levels across required statements if consistent floor.
        min_levels = {h[0][0] for h in required_hits}
        if len(min_levels) > 1:
            return None
        merged = [lvl for lvl in DEGREE_ORDER if any(lvl in h[0] for h in required_hits)]
        return {"v": merged, "src": "rules", "ev": required_hits[0][1]}
    if title_hits:
        return {"v": title_hits[0][0], "src": "rules", "ev": title_hits[0][1]}
    if has_required_generic_only:
        return None
    return None


def _find_terms_in_source(source: str, *, skip_grad_context: bool) -> list[tuple[str, str]]:
    hits: list[tuple[str, str]] = []
    if not source:
        return hits
    for seg_off, seg in _iter_segments(source):
        if skip_grad_context and _TERM_EXCLUDE_CONTEXT_RE.search(seg):
            continue
        for m in _SEASON_YEAR_RE.finditer(seg):
            season = (m.group("season") or m.group("season2")).lower().replace("autumn", "fall")
            year = m.group("year") or m.group("year2")
            ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
            if ev:
                hits.append((f"{season}_{year}", ev))
        for season, pat in _MONTH_RANGE_TERM_RES:
            for m in pat.finditer(seg):
                year = m.group("year")
                ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                if ev:
                    hits.append((f"{season}_{year}", ev))
    return hits


def _tag_term(title: str, text: str) -> dict | None:
    title_hits = _find_terms_in_source(title, skip_grad_context=False)
    title_vals = {v for v, _ in title_hits}
    if len(title_vals) == 1:
        val, ev = title_hits[0]
        return {"v": val, "src": "rules", "ev": ev}
    if len(title_vals) > 1:
        return None

    body_hits = _find_terms_in_source(text, skip_grad_context=True)
    body_vals = {v for v, _ in body_hits}
    if len(body_vals) == 1:
        val, ev = body_hits[0]
        return {"v": val, "src": "rules", "ev": ev}
    return None


def _normalize_locations(location) -> tuple[str, ...]:
    if isinstance(location, str):
        return (location,) if location.strip() else ()
    if isinstance(location, (list, tuple)):
        return tuple(item for item in location if isinstance(item, str) and item.strip())
    return ()


def _location_work_mode_hits(location) -> list[tuple[str, str]]:
    """Work mode hits stated by the location field itself, with verbatim evidence."""
    hits: list[tuple[str, str]] = []
    for raw in _normalize_locations(location):
        for segment in _LOCATION_SEGMENT_SPLIT_RE.split(raw):
            segment = segment.strip()
            if not segment:
                continue
            for mode, pattern in _LOCATION_WORK_MODE_RES.items():
                if _LOCATION_MODE_NEG_RES[mode].search(segment):
                    continue
                match = pattern.search(segment)
                if not match:
                    continue
                evidence = segment if len(segment) <= MAX_EV_CHARS else match.group(0).strip()
                if evidence and len(evidence) <= MAX_EV_CHARS:
                    hits.append((mode, evidence))
    return hits


def _tag_work_mode(title: str, text: str, location="") -> dict | None:
    # Location evidence comes first so an agreeing description keeps the
    # shorter location quote, while a conflicting mode still cancels the tag.
    hits: list[tuple[str, str]] = _location_work_mode_hits(location)
    for source in (title, text):
        if not source:
            continue
        for seg_off, seg in _iter_segments(source):
            if _EEO_RE.search(seg) or _WORK_MODE_MIXED_RE.search(seg):
                continue
            if not _WORK_MODE_HYBRID_TECH_RE.search(seg):
                m = _WORK_MODE_HYBRID_RE.search(seg)
                if m:
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        hits.append(("hybrid", ev))
            if not _WORK_MODE_REMOTE_NEG_RE.search(seg):
                m = _WORK_MODE_REMOTE_RE.search(seg)
                if m:
                    ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                    if ev:
                        hits.append(("remote", ev))
            m = _WORK_MODE_ONSITE_RE.search(seg)
            if m:
                ev = _extract_verbatim_quote(source, seg_off + m.start(), seg_off + m.end())
                if ev:
                    hits.append(("onsite", ev))
    values = {v for v, _ in hits}
    if len(values) != 1:
        return None
    val, ev = hits[0]
    return {"v": val, "src": "rules", "ev": ev}


def tag_posting(title: str, description: str, location="") -> dict:
    """Produce feed-shaped rule tags with <= 140-char verbatim quotes.

    Quotes come from the title or description, except work mode, which may
    also quote the location field when the location states the mode.
    """
    title = title or ""
    text = description or ""
    locations = _normalize_locations(location)
    tags: dict = {}
    extractors = (
        ("citizenship", _tag_citizenship),
        ("sponsorship", _tag_sponsorship),
        ("class_years", _tag_class_years),
        ("degree", _tag_degree),
        ("term", _tag_term),
    )
    for key, fn in extractors:
        entry = fn(title, text)
        if entry is None:
            continue
        ev = entry["ev"]
        if not ev or len(ev) > MAX_EV_CHARS or (ev not in text and ev not in title):
            continue
        tags[key] = entry
    work_mode = _tag_work_mode(title, text, locations)
    if work_mode is not None:
        ev = work_mode["ev"]
        if ev and len(ev) <= MAX_EV_CHARS and (
            ev in text or ev in title or any(ev in item for item in locations)
        ):
            tags["work_mode"] = work_mode
    return tags


def model_tagger(rows: list[dict]) -> list[dict]:
    """Extension hook for optional external tagger. No-op unless KNOCKOUT_URL is set."""
    if not os.environ.get("KNOCKOUT_URL", "").strip():
        return rows
    return rows
