"""Map private watcher history CSV URLs into posting IDs and dates only."""

from __future__ import annotations

import csv
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from .registry import ATS, BOARD_TOKEN, WORKDAY_CLUSTER, WORKDAY_TENANT, extract_workday_req_key, load_registry

_GREENHOUSE_HOST_RE = re.compile(r"^(?:job-)?boards(?:\.[a-z0-9-]+)?\.greenhouse\.io$")
_WORKDAY_JOBS_HOST_RE = re.compile(r"^([a-z0-9][a-z0-9-]*)\.(wd[0-9]+)\.myworkdayjobs\.com$")
_WORKDAY_SITE_HOST_RE = re.compile(r"^(wd[0-9]+)\.myworkdaysite\.com$")
_UUID_PREFIX_RE = re.compile(r"^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:-|$)", re.I)
_DIGITS_PREFIX_RE = re.compile(r"^(\d+)(?:-|$)")


def _normalize_first_seen(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.isoformat().replace("+00:00", "Z")


def _normalize_posted_date(value: str | None) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    candidate = raw[:10]
    try:
        return date.fromisoformat(candidate).isoformat()
    except ValueError:
        return None


def map_url_to_posting_id(url: str) -> tuple[str | None, str | None]:
    """Return (ats, posting_id) matching poll.py's ID scheme, or (ats|None, None) if unmappable."""
    if not isinstance(url, str) or not url.strip():
        return None, None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None, None
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return None, None

    host = parts.hostname.lower()
    segs = [unquote(s).strip() for s in parts.path.split("/") if s.strip()]

    # Greenhouse
    if _GREENHOUSE_HOST_RE.fullmatch(host):
        if len(segs) >= 3 and segs[-2].lower() == "jobs":
            token, job_id = segs[-3], segs[-1]
            if token.lower() != "embed" and BOARD_TOKEN.fullmatch(token) and job_id.isdigit():
                return "greenhouse", f"greenhouse:{token.lower()}:{job_id}"
        if len(segs) >= 2 and segs[-2].lower() == "embed" and segs[-1].lower() == "job_app":
            qs = parse_qs(parts.query)
            token = (qs.get("for") or [""])[0].strip()
            job_id = (qs.get("token") or [""])[0].strip()
            if token and job_id.isdigit() and BOARD_TOKEN.fullmatch(token):
                return "greenhouse", f"greenhouse:{token.lower()}:{job_id}"
        return "greenhouse", None

    # Lever
    if host in {"jobs.lever.co", "jobs.eu.lever.co"}:
        cleaned = segs[:-1] if segs and segs[-1].lower() == "apply" else segs
        if len(cleaned) == 2:
            token, job_id = cleaned
            if BOARD_TOKEN.fullmatch(token) and job_id:
                board_key = f"lever:{token.lower()}/eu" if host == "jobs.eu.lever.co" else f"lever:{token.lower()}"
                return "lever", f"{board_key}:{job_id}"
        return "lever", None

    # Ashby
    if host == "jobs.ashbyhq.com":
        cleaned = segs[:-1] if len(segs) == 3 and segs[-1].lower() in {"application", "apply"} else segs
        if len(cleaned) == 2:
            token, job_id = cleaned
            if BOARD_TOKEN.fullmatch(token) and job_id:
                return "ashby", f"ashby:{token.lower()}:{job_id}"
        return "ashby", None

    # SmartRecruiters
    if host == "jobs.smartrecruiters.com":
        cleaned = list(segs)
        if cleaned and cleaned[-1].lower() == "apply":
            cleaned = cleaned[:-1]
        if len(cleaned) >= 3 and cleaned[0].lower() == "ni":
            cleaned = cleaned[1:]
        if len(cleaned) == 2:
            token, raw_id = cleaned
            if BOARD_TOKEN.fullmatch(token) and raw_id:
                m_uuid = _UUID_PREFIX_RE.match(raw_id)
                if m_uuid:
                    key = m_uuid.group(1)
                else:
                    m_num = _DIGITS_PREFIX_RE.match(raw_id)
                    key = m_num.group(1) if m_num else raw_id
                return "smartrecruiters", f"smartrecruiters:{token.lower()}:{key}"
        return "smartrecruiters", None

    # Workable
    if host in {"apply.workable.com", "jobs.workable.com"}:
        if host == "apply.workable.com":
            cleaned = segs[:-1] if segs and segs[-1].lower() == "apply" else segs
            if len(cleaned) == 3 and cleaned[1].lower() == "j":
                token, shortcode = cleaned[0], cleaned[2]
                if BOARD_TOKEN.fullmatch(token) and shortcode:
                    return "workable", f"workable:{token.lower()}:{shortcode}"
        return "workable", None

    # Workday
    m_wd_jobs = _WORKDAY_JOBS_HOST_RE.fullmatch(host)
    if m_wd_jobs:
        tenant, wd = m_wd_jobs.group(1), m_wd_jobs.group(2)
        cleaned = segs[:-1] if segs and segs[-1].lower() == "apply" else segs
        idx = next((i for i, s in enumerate(cleaned) if s.lower() in {"job", "details"}), None)
        if idx is not None and idx >= 1 and idx < len(cleaned) - 1:
            site = cleaned[idx - 1]
            slug = cleaned[-1]
            if WORKDAY_TENANT.fullmatch(tenant) and WORKDAY_CLUSTER.fullmatch(wd) and BOARD_TOKEN.fullmatch(site):
                key = extract_workday_req_key(slug, "/".join(cleaned[idx + 1:]))
                if key:
                    return "workday", f"workday:{tenant.lower()}/{wd.lower()}/{site.lower()}:{key}"
        return "workday", None

    m_wd_site = _WORKDAY_SITE_HOST_RE.fullmatch(host)
    if m_wd_site:
        wd = m_wd_site.group(1)
        cleaned = segs[:-1] if segs and segs[-1].lower() == "apply" else segs
        idx = next((i for i, s in enumerate(cleaned) if s.lower() in {"job", "details"}), None)
        if idx is not None and idx >= 3 and cleaned[idx - 3].lower() == "recruiting" and idx < len(cleaned) - 1:
            tenant, site = cleaned[idx - 2], cleaned[idx - 1]
            slug = cleaned[-1]
            if WORKDAY_TENANT.fullmatch(tenant) and WORKDAY_CLUSTER.fullmatch(wd) and BOARD_TOKEN.fullmatch(site):
                key = extract_workday_req_key(slug, "/".join(cleaned[idx + 1:]))
                if key:
                    return "workday", f"workday:{tenant.lower()}/{wd.lower()}/{site.lower()}:{key}"
        return "workday", None

    if "myworkday" in host:
        return "workday", None

    return None, None


def _earlier_iso(a: str, b: str) -> str:
    da = datetime.fromisoformat(a.replace("Z", "+00:00"))
    db = datetime.fromisoformat(b.replace("Z", "+00:00"))
    return a if da <= db else b


def build_seed_history(
    history_path: str | Path,
    *,
    registry_path: str | Path | None = None,
) -> tuple[dict[str, dict], dict]:
    """Read private history CSV and return ({posting_id: {first_seen_at, posted}}, report_stats).

    Restricts emitted posting IDs to boards present in the registry so non-registry
    URLs and unlisted boards are never exposed on the public data branch.
    """
    history_path = Path(history_path)
    allowed_boards = {board.key for board in load_registry(registry_path)}
    counts = {ats: {"mapped": 0, "unmapped": 0} for ats in ATS}
    counts["other"] = {"mapped": 0, "unmapped": 0}
    seed: dict[str, dict] = {}
    total_rows = 0

    with history_path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"url", "first_seen_at"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("history CSV must include url and first_seen_at columns")
        for row in reader:
            total_rows += 1
            ats, pid = map_url_to_posting_id(row.get("url") or "")
            bucket = ats if ats in counts else "other"
            first_seen = _normalize_first_seen(row.get("first_seen_at"))
            if pid is None or first_seen is None or pid.rsplit(":", 1)[0] not in allowed_boards:
                counts[bucket]["unmapped"] += 1
                continue
            counts[bucket]["mapped"] += 1
            posted = _normalize_posted_date(row.get("date_posted"))
            existing = seed.get(pid)
            if existing is None:
                seed[pid] = {"first_seen_at": first_seen, "posted": posted}
            else:
                existing["first_seen_at"] = _earlier_iso(existing["first_seen_at"], first_seen)
                if posted is not None and (existing["posted"] is None or posted < existing["posted"]):
                    existing["posted"] = posted

    sorted_seed = {pid: seed[pid] for pid in sorted(seed)}
    stats = {
        "total_rows": total_rows,
        "mapped_rows": sum(v["mapped"] for v in counts.values()),
        "unmapped_rows": sum(v["unmapped"] for v in counts.values()),
        "unique_ids": len(sorted_seed),
        "by_ats": counts,
    }
    return sorted_seed, stats


def load_seed_history(path: str | Path | None) -> dict[str, dict]:
    """Load seed_history.json if present; return {} if path is None or missing."""
    if path is None:
        return {}
    path = Path(path)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("invalid seed history: expected JSON object")
    out: dict[str, dict] = {}
    for pid, entry in data.items():
        if not isinstance(pid, str) or not isinstance(entry, dict):
            raise ValueError(f"invalid seed history record for {pid!r}")
        if set(entry) != {"first_seen_at", "posted"}:
            raise ValueError(f"seed history record for {pid!r} must have only first_seen_at and posted")
        fs = _normalize_first_seen(entry["first_seen_at"])
        if fs is None:
            raise ValueError(f"invalid seed first_seen_at for {pid!r}")
        posted = entry["posted"]
        if posted is not None:
            posted = _normalize_posted_date(posted)
            if posted is None:
                raise ValueError(f"invalid seed posted date for {pid!r}")
        out[pid] = {"first_seen_at": fs, "posted": posted}
    return out
