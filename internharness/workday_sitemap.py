"""Safe streaming parser and provisional posting builder for Workday siteMap.xml."""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import unquote, urlsplit
from xml.parsers import expat

from .classifiers import geography, is_internship, role, term_values
from .registry import Board, extract_workday_req_key

SITEMAP_MAX_BYTES = 25 * 1024 * 1024  # 25 MiB uncompressed
SITEMAP_MAX_URLS = 60_000
SITEMAP_MAX_LOC_CHARS = 4_096

_LOCALE_SEGMENT_RE = re.compile(r"^[a-z]{2}(?:-[A-Za-z]{2,4})?$")
_MULTI_HYPHEN_RE = re.compile(r"-{2,}")
_NON_XML_MEDIA_TYPES = frozenset({
    "application/json",
    "text/html",
    "application/xhtml+xml",
    "application/javascript",
    "text/javascript",
    "text/css",
    "application/pdf",
})


class SitemapParseError(ValueError):
    """Raised when a Workday siteMap.xml response is invalid, unsafe, or oversized."""


def is_xml_content_type(content_type: str | None) -> bool:
    """Reject obvious non-XML Content-Type headers before streaming the body."""
    if not content_type:
        return True
    media_type = content_type.split(";", 1)[0].strip().lower()
    if not media_type:
        return True
    if media_type in _NON_XML_MEDIA_TYPES:
        return False
    if media_type.startswith(("image/", "audio/", "video/", "font/")):
        return False
    return True


def _local_name(tag: str) -> str:
    return tag.rsplit(" ", 1)[-1] if " " in tag else tag


class WorkdaySitemapParser:
    """Streaming Expat parser that extracts <loc> URLs without entity expansion."""

    def __init__(
        self,
        *,
        max_bytes: int = SITEMAP_MAX_BYTES,
        max_urls: int = SITEMAP_MAX_URLS,
        max_loc_chars: int = SITEMAP_MAX_LOC_CHARS,
    ) -> None:
        self.max_bytes = max_bytes
        self.max_urls = max_urls
        self.max_loc_chars = max_loc_chars
        self.bytes_read = 0
        self.urls: list[str] = []
        self._stack: list[str] = []
        self._root_seen = False
        self._in_loc = False
        self._loc_buf: list[str] = []
        self._loc_len = 0

        parser = expat.ParserCreate(namespace_separator=" ")
        # Belt-and-suspenders entity expansion guards alongside forbidding DOCTYPE/ENTITY.
        if hasattr(parser, "SetBillionLaughsAttackProtectionMaximumAmplification"):
            parser.SetBillionLaughsAttackProtectionMaximumAmplification(1.0)
        if hasattr(parser, "SetBillionLaughsAttackProtectionActivationThreshold"):
            parser.SetBillionLaughsAttackProtectionActivationThreshold(1024)
        parser.StartDoctypeDeclHandler = self._forbid_doctype
        parser.EntityDeclHandler = self._forbid_entity
        parser.UnparsedEntityDeclHandler = self._forbid_entity
        parser.ExternalEntityRefHandler = self._forbid_external_entity
        parser.NotationDeclHandler = self._forbid_entity
        parser.StartElementHandler = self._start_element
        parser.EndElementHandler = self._end_element
        parser.CharacterDataHandler = self._char_data
        self._parser = parser

    def _forbid_doctype(self, *args) -> None:
        raise SitemapParseError("DOCTYPE declarations are forbidden in sitemap XML")

    def _forbid_entity(self, *args) -> None:
        raise SitemapParseError("ENTITY declarations are forbidden in sitemap XML")

    def _forbid_external_entity(self, *args) -> int:
        raise SitemapParseError("external entities are forbidden in sitemap XML")

    def _start_element(self, name: str, attrs: dict) -> None:
        local = _local_name(name)
        if not self._root_seen:
            self._root_seen = True
            if local != "urlset":
                raise SitemapParseError(f"unexpected sitemap root element <{local}>")
        self._stack.append(local)
        if len(self._stack) == 3 and self._stack == ["urlset", "url", "loc"]:
            self._in_loc = True
            self._loc_buf = []
            self._loc_len = 0

    def _end_element(self, name: str) -> None:
        local = _local_name(name)
        if self._in_loc and local == "loc":
            self._in_loc = False
            loc = "".join(self._loc_buf).strip()
            self._loc_buf = []
            self._loc_len = 0
            if loc:
                if len(self.urls) >= self.max_urls:
                    raise SitemapParseError(f"sitemap exceeded URL limit ({self.max_urls})")
                self.urls.append(loc)
        if self._stack:
            self._stack.pop()

    def _char_data(self, data: str) -> None:
        if not self._in_loc:
            return
        self._loc_len += len(data)
        if self._loc_len > self.max_loc_chars:
            raise SitemapParseError(f"sitemap <loc> exceeded {self.max_loc_chars} chars")
        self._loc_buf.append(data)

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        self.bytes_read += len(chunk)
        if self.bytes_read > self.max_bytes:
            raise SitemapParseError(f"sitemap exceeded byte limit ({self.max_bytes} bytes)")
        try:
            self._parser.Parse(chunk, False)
        except SitemapParseError:
            raise
        except expat.ExpatError as error:
            raise SitemapParseError(f"invalid sitemap XML: {error}") from error

    def close(self) -> list[str]:
        try:
            self._parser.Parse(b"", True)
        except SitemapParseError:
            raise
        except expat.ExpatError as error:
            raise SitemapParseError(f"invalid sitemap XML: {error}") from error
        if not self._root_seen:
            raise SitemapParseError("empty sitemap XML")
        return self.urls


def parse_sitemap_xml(
    data: bytes | Iterable[bytes],
    *,
    max_bytes: int = SITEMAP_MAX_BYTES,
    max_urls: int = SITEMAP_MAX_URLS,
) -> list[str]:
    """Parse sitemap XML bytes or byte chunks safely and return <loc> URLs."""
    parser = WorkdaySitemapParser(max_bytes=max_bytes, max_urls=max_urls)
    if isinstance(data, (bytes, bytearray, memoryview)):
        parser.feed(bytes(data))
    else:
        for chunk in data:
            parser.feed(bytes(chunk))
    return parser.close()


def slug_to_provisional_text(slug: str) -> str:
    """Convert a Workday URL slug into a provisional human-readable string.

    Maps '--' (or longer runs of hyphens) to ' - ' and single '-' to space while
    preserving original letter case.
    """
    if not isinstance(slug, str) or not slug:
        return ""
    decoded = unquote(slug)
    # Replace runs of 2+ hyphens with a placeholder first so single-hyphen replacement
    # does not erase the separator dash.
    placeholder = "\x00"
    text = _MULTI_HYPHEN_RE.sub(f" {placeholder} ", decoded)
    text = text.replace("-", " ").replace(placeholder, "-")
    text = " ".join(text.split())
    return text.strip(" -")


def extract_workday_sitemap_job(
    board: Board, loc: str, *, canonicalize_url=None
) -> tuple[str, str, str, str] | None:
    """Validate a <loc> URL for board and return (req_key, url, title_slug, location_slug)."""
    if not isinstance(loc, str) or not loc.strip():
        return None
    raw = loc.strip()
    if any(ord(ch) < 32 or ch.isspace() for ch in raw):
        return None
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme not in {"http", "https"}
        or parts.username is not None
        or port is not None
        or (parts.hostname or "").lower() != board.host.lower()
    ):
        return None

    segs = [seg for seg in parts.path.split("/") if seg]
    if any(unquote(seg) in {".", ".."} for seg in segs):
        return None

    site_low = board.site.lower()
    if len(segs) >= 3 and segs[0].lower() == site_low and segs[1] == "job":
        job_parts = segs[2:]
    elif (
        len(segs) >= 4
        and _LOCALE_SEGMENT_RE.fullmatch(segs[0])
        and segs[1].lower() == site_low
        and segs[2] == "job"
    ):
        job_parts = segs[3:]
    else:
        return None

    if not job_parts or not job_parts[-1]:
        return None

    external_path = "/job/" + "/".join(job_parts)
    slug = job_parts[-1]
    req_key = extract_workday_req_key(slug, external_path.removeprefix("/job/"))
    if not req_key:
        return None

    suffix = f"_{req_key}"
    if "_" in slug and slug.endswith(suffix):
        title_slug = slug[: -len(suffix)]
    else:
        title_slug = slug
    location_slug = job_parts[0] if len(job_parts) >= 2 else ""

    built_url = f"https://{board.host}/{board.site}{external_path}"
    if canonicalize_url is not None:
        built_url = canonicalize_url(built_url)
        if built_url is None:
            return None
    return req_key, built_url, title_slug, location_slug


def provisional_posting_from_sitemap_url(
    board: Board, loc: str, *, canonicalize_url=None
) -> tuple[bool, dict | None]:
    """Parse one sitemap <loc> URL.

    Returns (is_valid_board_job, posting_or_None). Non-intern jobs on the same
    board return (True, None); off-host or non-job URLs return (False, None).
    """
    extracted = extract_workday_sitemap_job(board, loc, canonicalize_url=canonicalize_url)
    if extracted is None:
        return False, None
    req_key, url, title_slug, location_slug = extracted
    title = slug_to_provisional_text(title_slug)
    if not title or not is_internship(title):
        return True, None
    location = slug_to_provisional_text(location_slug)
    locations = [location] if location else []
    terms = term_values(title)
    posting = {
        "id": f"{board.key}:{req_key}",
        "company": board.company,
        "title": title,
        "location": location,
        "url": url,
        "ats": "workday",
        "ats_published_at": None,
        "ats_updated_at": None,
        "term_guess": terms[0] if len(terms) == 1 else None,
        "role_family": role(title),
        "us_flag": geography(locations),
    }
    return True, posting
