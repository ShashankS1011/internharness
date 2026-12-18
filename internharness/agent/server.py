"""Public and private tools over the local MCP stdio transport."""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from ..tags import DEGREE_ORDER, TAG_KEYS, TAG_SOURCES, TAG_STATUSES
from .applicant import ALL_APPLICANT_FIELDS, EEO_FIELDS
from .apply import KNOWN_ATS, prepare_apply
from .demand import ALL_SKILLS, FAMILIES, VOCABULARIES, safe_url
from .eligibility import CLEARANCE_VALUES
from .errors import error_message
from .exercises import exercise
from .fetch_details import load_local_description, match_with_details
from .matching import effective_date
from .snapshot import CacheError, Snapshot, active_snapshot
from .store import TRACKER_STATUSES, Store, confirmed_stories
from .workflow import POSTING_DATA_NOTICE as NOTICE, build_packet, posting_snapshot, tracker_summary

COMPACT_MATCH_LIMIT = 3
MAX_COMPACT_QUOTE = 65
MAX_ROLE_TEXT = 4000
MAX_ROLE_QUOTE = 300
ROLE_REQUIREMENTS_LIMIT = 12
ROLE_REVIEW_LIMIT = 8
GATE_LABELS = {"needs_sponsorship": "sponsorship"}
OUTCOME_RANK = {"conflict": 0, "unknown": 1, "passes": 2}

STRING = {"type": "string"}
NULLABLE_STRING = {"type": ["string", "null"]}
BOOLEAN = {"type": "boolean"}
COUNT = {"type": "integer", "minimum": 0}
FRACTION = {"type": "number", "minimum": 0, "maximum": 1}
NONEMPTY = {"type": "string", "minLength": 1}
VERSION = {"const": 1}


def array(member):
    return {"type": "array", "items": member}


def obj(fields, *, required=None):
    return {
        "type": "object", "properties": fields, "additionalProperties": False,
        "required": list(fields) if required is None else required,
    }


def enum(*values):
    return {"enum": list(values)}


def optional(fields):
    return obj(fields, required=[])


def nested_optional(fields):
    return {"type": "object", "properties": fields, "additionalProperties": False}


FAMILY = enum(*FAMILIES)
KIND = enum("core", "preferred")
EVIDENCE = obj({
    "posting_id": STRING, "url": STRING, "skill": STRING, "kind": KIND,
    "alternative": BOOLEAN, "group_id": STRING, "heading": STRING, "quote": STRING,
    "description_sha256": STRING,
})
EVIDENCE["properties"]["minimum"] = {"type": "integer", "minimum": 2}
REVIEW = obj({"heading": STRING, "quote": STRING, "kind": KIND, "description_sha256": STRING})
SKILL_DEMAND = obj({
    "skill": STRING, "core": COUNT, "preferred": COUNT, "alternative": COUNT,
    "core_rate": FRACTION, "examples": array(EVIDENCE),
})
TAGS = obj({
    name: obj({
        "v": {
            "class_years": array({"type": "integer"}),
            "degree": array(STRING),
        }.get(name, STRING),
        "src": enum(*sorted(TAG_SOURCES)),
        "ev": STRING,
    })
    for name in TAG_KEYS
}, required=[])
LOCATION = {"type": ["object", "null"], "properties": {
    "country": NULLABLE_STRING, "state": NULLABLE_STRING, "city": NULLABLE_STRING,
}, "additionalProperties": False}
ELIGIBILITY = nested_optional({
    "citizenship": enum("us_citizen", "us_permanent_resident", "non_us_citizen", None),
    "needs_sponsorship": {"type": ["boolean", "null"]},
    "class_year": {"type": ["integer", "null"], "minimum": 1900, "maximum": 2200},
    "degree": enum(*DEGREE_ORDER, None),
    "major": NULLABLE_STRING,
    "graduation": {"type": ["string", "null"], "pattern": "^\\d{4}-(?:0[1-9]|1[0-2])$"},
    "location": LOCATION,
    "relocate": enum("us", "state", "none", None),
    "languages": {"type": ["array", "null"], "items": NONEMPTY},
    "gpa": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
    "clearance": enum(*CLEARANCE_VALUES, None),
})
ELIGIBILITY_INPUT = nested_optional({
    "citizenship": {}, "needs_sponsorship": {}, "class_year": {}, "degree": {},
    "major": {}, "graduation": {},
    "location": {"type": ["object", "null"], "properties": {"country": {}, "state": {}, "city": {}},
                 "additionalProperties": False},
    "relocate": {}, "languages": {}, "gpa": {}, "clearance": {},
})
# Compact closed schema for tools/list; validate_applicant enforces exact field types and formats.
APPLICANT_INPUT = nested_optional({
    **{name: {} for name in sorted(ALL_APPLICANT_FIELDS - {"eeo"})},
    "eeo": {"type": ["object", "null"], "properties": {k: {} for k in sorted(EEO_FIELDS)}, "additionalProperties": False},
})
APPLICANT_OUTPUT = nested_optional({
    "first_name": NULLABLE_STRING, "last_name": NULLABLE_STRING, "preferred_name": NULLABLE_STRING,
    "email": NULLABLE_STRING, "phone": NULLABLE_STRING, "phone_country_code": NULLABLE_STRING,
    "city": NULLABLE_STRING, "state": NULLABLE_STRING, "country": NULLABLE_STRING,
    "linkedin_url": NULLABLE_STRING, "github_url": NULLABLE_STRING, "portfolio_url": NULLABLE_STRING,
    "school": NULLABLE_STRING, "degree": NULLABLE_STRING, "major": NULLABLE_STRING,
    "graduation": NULLABLE_STRING, "gpa": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
    "allow_gpa": {"type": ["boolean", "null"]}, "work_authorized": {"type": ["boolean", "null"]},
    "over_18": {"type": ["boolean", "null"]},
    "prior_employers": {"type": ["array", "null"], "items": NONEMPTY},
    "start_availability": NULLABLE_STRING, "how_did_you_hear": NULLABLE_STRING,
    "eeo": {
        "type": ["object", "null"],
        "properties": {k: NULLABLE_STRING for k in sorted(EEO_FIELDS)},
        "additionalProperties": False,
    },
    "resume_path": NULLABLE_STRING,
})
PROFILE_FIELDS = {
    "target_family": FAMILY, "weekly_hours": {"type": "integer", "minimum": 0, "maximum": 168},
    "eligibility": ELIGIBILITY_INPUT, "applicant": APPLICANT_INPUT,
}
PROFILE = obj({
    "schema_version": VERSION, "updated_at": STRING, "source_locators": array(STRING),
    "target_family": FAMILY, "weekly_hours": {"type": "integer", "minimum": 0, "maximum": 168},
    "eligibility": ELIGIBILITY, "applicant": APPLICANT_OUTPUT,
}, required=["schema_version"])
LEVEL = enum("studied", "demonstrated")
SKILL_IDS = array(enum(*sorted(ALL_SKILLS)))
STORY_INPUT = obj({
    "source_locator": NONEMPTY, "title": STRING, "context": STRING, "action": STRING,
    "result": NULLABLE_STRING,
    "proposed_claims": {"type": "array", "items": {"type": "string", "pattern": "\\S"}, "minItems": 1},
    "skill_ids": array(NONEMPTY), "level": LEVEL,
})
PROPOSAL = obj({"proposal_id": STRING, "status": {"const": "pending"}, "confirm_command": STRING})
STORY = obj({
    "story_id": STRING, "status": enum("pending", "confirmed"), "source_locator": STRING,
    "title": STRING, "context": STRING, "action": STRING, "result": NULLABLE_STRING,
    "claims": array(obj({"claim_id": STRING, "text": STRING})),
    "skill_ids": SKILL_IDS, "level": LEVEL, "confirmed_at": NULLABLE_STRING,
})
PROJECT = nested_optional({
    "title": STRING, "minutes": {"type": "integer", "minimum": 1},
    "deliverable": STRING, "completion_test": STRING,
    "milestones": array(obj({"task": STRING, "completed": BOOLEAN})),
})
DSA_CADENCE = nested_optional({
    "sessions_per_week": COUNT, "missed_concepts": array(STRING), "next_practice_date": NULLABLE_STRING,
})
WEEKLY_TARGETS = nested_optional({"application": STRING, "practice": STRING, "build": STRING})
PLAN_FIELDS = {
    "selected_gap": STRING, "project": PROJECT, "dsa_cadence": DSA_CADENCE, "weekly_targets": WEEKLY_TARGETS,
}
PLAN = obj({
    "schema_version": VERSION, "updated_at": STRING, **PLAN_FIELDS,
    "snapshot": obj({"snapshot_sha": STRING, "as_of": STRING, "stale": BOOLEAN}),
}, required=["schema_version"])
TRACKER_STATUS = enum(*TRACKER_STATUSES)
TRACKER_COUNTS = obj(dict.fromkeys(TRACKER_STATUSES, COUNT))
TRACKER_POSTING = obj(dict.fromkeys(("title", "company", "url", "role_family"), STRING))
TRACKER_EVENT = obj({
    "schema_version": VERSION, "event_id": STRING, "posting_id": STRING, "status": TRACKER_STATUS,
    "ts": STRING, "note": NULLABLE_STRING, "posting": {"anyOf": [TRACKER_POSTING, {"type": "null"}]},
}, required=["schema_version", "event_id", "posting_id", "status", "ts"])
ELIGIBILITY_STATUS = enum("passes_selected_checks", "eligibility_unchecked", "check_eligibility", "excluded")
WORKSITE = obj({"posting_id": STRING, "location": STRING, "url": STRING})
MATCH_ENTRY = obj({
    "posting_id": STRING, "title": STRING, "company": STRING, "url": STRING,
    "eligibility_status": ELIGIBILITY_STATUS,
    "eligibility_quotes": array(obj({
        "gate": STRING, "outcome": enum("passes", "conflict", "unknown", "not_stated"),
        "quote": NULLABLE_STRING, "reason": STRING,
    })),
    "effective_date": NULLABLE_STRING, "date_basis": enum("ats", "first_seen_exact", "unknown"),
    "covered_core": COUNT, "total_core": COUNT, "score": {"type": ["integer", "null"], "minimum": 0, "maximum": 100},
    "score_basis": enum("core_shrinkage", "fallback_mentions", "insufficient_text"),
    "fit_basis": STRING,
    "matched_skills": array(STRING), "missing_skills": array(STRING),
    "fallback_matched": array(STRING), "fallback_missing": array(STRING),
})
MATCH_ENTRY["properties"]["worksites"] = array(WORKSITE)
COMPACT_MATCH_ENTRY = obj({
    "posting_id": STRING, "company": STRING, "title": STRING, "url": STRING,
    "eligibility_status": ELIGIBILITY_STATUS, "reason": STRING, "date": STRING,
    "covered_core": COUNT, "total_core": COUNT, "fit_basis": STRING,
    "missing_skills": array(STRING), "matched_skills": array(STRING), "worksites": array(WORKSITE),
}, required=[
    "posting_id", "company", "title", "url", "eligibility_status",
    "reason", "date", "covered_core", "total_core", "fit_basis", "missing_skills",
])


APPLY_FIELD_INPUT = obj({
    "id": NONEMPTY, "label": STRING, "kind": STRING,
    "required": {}, "options": {}, "value": {}, "section": {},
}, required=["id", "label", "kind"])
APPLY_SHEET = obj({
    "mode": {"const": "sheet"},
    "posting_id": STRING, "url": STRING, "company": STRING, "title": STRING,
    "ats": enum(*KNOWN_ATS, "other"),
    "knockouts": array(obj({
        "gate": STRING, "outcome": enum("conflict", "unknown"),
        "reason": STRING, "quote": NULLABLE_STRING,
    })),
    "resume_path": NULLABLE_STRING,
    "draft_answers": array(obj({"heading": STRING, "text": STRING})),
    "missing_fields": array(STRING),
    "gemini_prompt_path": STRING,
    "rules": array(STRING),
})
APPLY_ANSWER = obj({
    "id": STRING, "value": NULLABLE_STRING,
    "reason": enum("ask_student", "essay", "consent", "attestation", "knockout", "unknown", "optional"),
}, required=["id", "value"])
APPLY_ANSWERS = obj({
    "mode": {"const": "answers"},
    "posting_id": STRING,
    "ats": enum(*KNOWN_ATS, "other"),
    "answers": array(APPLY_ANSWER),
    "answered_count": COUNT,
    "unanswered_count": COUNT,
})


def envelope(data):
    return obj({
        "schema_version": {"const": 1},
        "snapshot_sha": {"type": ["string", "null"], "pattern": "^[0-9a-f]{40}$"},
        "as_of": NULLABLE_STRING,
        "stale": BOOLEAN,
        "data": data,
    })


class ToolError(ValueError):
    def __init__(self, code, message):
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class ToolContext:
    root: Path
    snapshot: Snapshot | None

    def require_snapshot(self) -> Snapshot:
        if self.snapshot is None:
            raise ToolError("NO_SNAPSHOT", "Run ih sync to download a public snapshot.")
        return self.snapshot


def demand_result(context, family):
    snapshot = context.require_snapshot()
    data = {
        **snapshot.index()["families"][family],
        "analysis_available": snapshot.descriptions_available,
        "snapshot_age_seconds": snapshot.age_seconds,
    }
    label = "Limited coverage." if data["limited"] else "Coverage floor met."
    if not data["analysis_available"]:
        label = "Description cache unavailable. Run ih sync to retry."
    text = (
        f"{family}: {data['analyzed']}/{data['active']} analyzed "
        f"({data['coverage']:.0%}), {data['employers']} employers. {label}"
    )
    top = sorted(data["skills"], key=lambda item: (-item["core"], item["skill"]))[:3]
    counts = ", ".join(f"{item['skill']} ({item['core']})" for item in top if item["core"])
    if counts:
        text += f" Most common core requirements: {counts}."
    if any(item["examples"] for item in data["skills"]):
        text += f" {NOTICE}"
    return data, text


def role_result(context, posting_id, include_text=False):
    snapshot = context.require_snapshot()
    row = next((row for row in snapshot.feed()["postings"] if row["id"] == posting_id), None)
    if row is None:
        raise ToolError("NOT_FOUND", "Posting is absent from the active snapshot.")
    index = snapshot.index()
    date, basis = effective_date(row)
    posting_text = (
        (snapshot.description(posting_id) or load_local_description(context.root, posting_id) or "")
        if include_text else ""
    )
    requirements = index["requirements"].get(posting_id, [])
    review = index["review"].get(posting_id, [])
    bounded_requirements = [
        {**item, "quote": item["quote"][:MAX_ROLE_QUOTE]} for item in requirements[:ROLE_REQUIREMENTS_LIMIT]
    ]
    bounded_review = [{**item, "quote": item["quote"][:MAX_ROLE_QUOTE]} for item in review[:ROLE_REVIEW_LIMIT]]
    data = {
        "id": row["id"], "title": row["title"], "company": row["company"],
        "url": safe_url(row["url"]), "role_family": row["role_family"],
        "effective_date": date, "date_basis": basis, "tag_status": row["tag_status"],
        "tags": row["tags"], "requirements": bounded_requirements,
        "review": bounded_review,
        "text_available": posting_id in index.get("restriction_text_available", ())
        or bool(load_local_description(context.root, posting_id)),
        "references_truncated": (
            len(requirements) > ROLE_REQUIREMENTS_LIMIT or len(review) > ROLE_REVIEW_LIMIT
            or any(len(item["quote"]) > MAX_ROLE_QUOTE for item in requirements + review)
        ),
        "untrusted_data_notice": NOTICE,
        "posting_text": posting_text[:MAX_ROLE_TEXT],
        "text_truncated": len(posting_text) > MAX_ROLE_TEXT,
    }
    return data, f"{NOTICE}\nPosting found; {len(data['requirements'])} qualification evidence entries."


def exercise_result(context, family, skill, minutes):
    if skill not in VOCABULARIES[family]:
        raise ToolError("INVALID_INPUT", "Choose a canonical skill for the selected family.")
    examples = []
    if context.snapshot is not None:
        skills = context.snapshot.index()["families"][family]["skills"]
        examples = next(item["examples"] for item in skills if item["skill"] == skill)
    data = exercise(family, skill, minutes, examples)
    text = f"{data['title']} ({minutes} min). Deliverable: {data['deliverable']}"
    if data["examples"]:
        text += f" {NOTICE}"
    return data, text


def state_result(context, sections):
    data = {}
    for section, document in Store(context.root).read_sections(sections).items():
        if document["schema_version"] != 1:
            raise ToolError("INVALID_INPUT", "This private file uses a newer schema. Read it locally.")
        if section == "stories":
            data[section] = {
                "confirmed": confirmed_stories(document),
                "pending": [story for story in document["stories"] if story["status"] == "pending"],
            }
        elif section == "tracker":
            data["tracker_summary"] = tracker_summary(document)
        else:
            data[section] = document
    summary = "Read the requested local sections. Pending stories require student confirmation."
    if "tracker_summary" in data:
        summary += f" {NOTICE}"
    return data, summary


def update_result(context, section, arguments):
    document = Store(context.root).update(section, arguments)
    return {section: document, "updated_at": document["updated_at"]}, f"Saved {section} locally."


def profile_result(context, **arguments):
    story = arguments.pop("story", None)
    hours = arguments.get("weekly_hours")
    if isinstance(hours, float) and hours.is_integer():
        arguments["weekly_hours"] = int(hours)
    eligibility = arguments.get("eligibility", {})
    year = eligibility.get("class_year")
    if isinstance(year, float) and year.is_integer():
        arguments["eligibility"] = {**eligibility, "class_year": int(year)}
    if story is None:
        return update_result(context, "profile", arguments)
    profile, proposal = Store(context.root).save_profile_and_propose(arguments, story)
    return (
        {"profile": profile, "updated_at": profile["updated_at"], "proposal": proposal},
        f"Saved profile and pending proposal. Ask the student to review it and run {proposal['confirm_command']}.",
    )


def plan_result(context, **arguments):
    return update_result(context, "plan", arguments)


def propose_result(context, /, **arguments):
    data = Store(context.root).propose(**arguments)
    return data, f"Saved a pending proposal. Ask the student to review it and run {data['confirm_command']}."


def _compact_eligibility(quotes):
    parts = []
    no_rule = []
    for item in sorted(quotes, key=lambda entry: OUTCOME_RANK.get(entry["outcome"], 3)):
        gate = GATE_LABELS.get(item["gate"], item["gate"])
        outcome, quote, reason = item["outcome"], item["quote"], item["reason"]
        if outcome == "not_stated" and not quote:
            no_rule.append(gate)
        elif quote:
            short = quote if len(quote) <= MAX_COMPACT_QUOTE else quote[:MAX_COMPACT_QUOTE - 3].rstrip() + "..."
            parts.append(f"{gate}={outcome}: {short}")
        else:
            parts.append(f"{gate}={outcome}: {reason}")
    if no_rule:
        parts.append("not stated: " + ",".join(no_rule))
    return "; ".join(parts)


def _compact_match_entry(item):
    date = (item["effective_date"] or "")[:10]
    entry = {
        "posting_id": item["posting_id"],
        "company": item["company"],
        "title": item["title"],
        "url": item["url"],
        "eligibility_status": item["eligibility_status"],
        "reason": _compact_eligibility(item["eligibility_quotes"]),
        "date": f"{date}/{item['date_basis']}" if date else item["date_basis"],
        "covered_core": item["covered_core"],
        "total_core": item["total_core"],
        "fit_basis": item["fit_basis"],
        "missing_skills": item["missing_skills"],
    }
    if item["matched_skills"]:
        entry["matched_skills"] = item["matched_skills"]
    if item.get("worksites"):
        entry["worksites"] = item["worksites"]
    return entry


def _format_compact_match(queue, excluded_count):
    lines = [f"{len(queue)} roles, {excluded_count} excluded. {NOTICE}"]
    for index, item in enumerate(queue, start=1):
        if item["total_core"]:
            miss = ",".join(item["missing_skills"]) or "none"
            cov = f"core {item['covered_core']}/{item['total_core']} missing:{miss}"
            if item.get("matched_skills"):
                cov += f" matched:{','.join(item['matched_skills'])}"
            _, _, coverage_notes = item["fit_basis"].partition(" | ")
            if coverage_notes:
                cov += f" ({coverage_notes})"
        else:
            cov = f"core 0/0 ({item['fit_basis']})"
        link = f" ({item['url']})" if item["url"] else ""
        elig = f"{item['eligibility_status']}: {item['reason']}" if item["reason"] else item["eligibility_status"]
        lines.append(
            f"{index}. {item['company']} — {item['title']}{link} [{item['date']}] {cov} | {elig}"
        )
        if item.get("worksites"):
            lines.append("   Worksites: " + ", ".join(site["location"] for site in item["worksites"]))
    return "\n".join(lines)


def match_result(context, family=None, days=30, limit=COMPACT_MATCH_LIMIT, detail=False, fetch_missing=True):
    snapshot = context.require_snapshot()
    store = Store(context.root)
    data = match_with_details(
        snapshot, store.read("profile"), confirmed_stories(store.read("stories")),
        family=family, days=days, limit=limit, fetch_missing=fetch_missing, cache_root=context.root,
    )
    fetched = data["descriptions_fetched"]
    missing = data["descriptions_missing"]
    fetch_note = f" Descriptions: {fetched} fetched, {missing} missing." if (fetched or missing) else ""
    if detail:
        return data, (
            f"{len(data['queue'])} postings returned. {data['excluded_count']} hard exclusions in the window."
            f"{fetch_note} "
            "Scores give half credit for related skills. Null means no core groups were detected. "
            f"Use ih_role for qualification quotes. {NOTICE}"
        )
    compact_queue = [_compact_match_entry(item) for item in data["queue"]]
    compact_data = {
        "queue": compact_queue,
        "excluded_count": data["excluded_count"],
        "descriptions_fetched": fetched,
        "descriptions_missing": missing,
    }
    text = _format_compact_match(compact_queue, data["excluded_count"])
    if fetch_note:
        text = text.replace(NOTICE, f"{fetch_note.strip()} {NOTICE}", 1)
    return compact_data, text


def packet_result(context, posting_id, claim_ids):
    data = build_packet(Store(context.root), context.snapshot, posting_id, claim_ids)
    return data, f"Saved a local draft with {len(data['cited_claims'])} confirmed claims."


def apply_prepare_result(context, posting_id, fields=None):
    data = prepare_apply(Store(context.root), context.require_snapshot(), posting_id, fields=fields)
    if data["mode"] == "sheet":
        text = (
            f"Prepared {data['ats']} apply sheet for {data['company']} "
            f"({len(data['knockouts'])} knockout warnings, {len(data['missing_fields'])} missing fields). {NOTICE}"
        )
    else:
        text = (
            f"Mapped {data['answered_count']} form fields "
            f"({data['unanswered_count']} need review or student input). {NOTICE}"
        )
    return data, text


def tracker_result(context, event_id, posting_id, status, note=None):
    data = Store(context.root).append_event(
        event_id, posting_id, status, note, posting_snapshot(context.snapshot, posting_id),
    )
    text = "Event already recorded." if data["deduplicated"] else "Recorded the event locally."
    return data, text


@dataclass(frozen=True)
class Registration:
    name: str
    description: str
    inputs: dict
    output: dict
    handler: Callable
    read_only: bool = True
    snapshot_access: str = "none"

    def definition(self):
        return types.Tool(
            name=self.name, description=self.description, inputSchema=self.inputs,
            annotations=types.ToolAnnotations(
                readOnlyHint=self.read_only, openWorldHint=False,
            ),
        )

    def output_schema(self):
        return envelope(self.output)


PUBLIC_TOOLS = (
    Registration(
        "ih_demand", "Read qualification demand counts and source quotes.",
        obj({"family": FAMILY}),
        obj({
            "family": FAMILY, "active": COUNT, "analyzed": COUNT, "employers": COUNT,
            "coverage": FRACTION, "limited": BOOLEAN, "skills": array(SKILL_DEMAND),
            "missing": COUNT, "non_english": COUNT, "unreadable": COUNT,
            "employer_concentration": FRACTION, "analysis_available": BOOLEAN,
            "snapshot_age_seconds": COUNT,
        }),
        demand_result, snapshot_access="required",
    ),
    Registration(
        "ih_role", "Read bounded posting references. Set include_text for a description excerpt.",
        obj({"posting_id": NONEMPTY, "include_text": BOOLEAN}, required=["posting_id"]),
        obj({
            "id": STRING, "title": STRING, "company": STRING, "url": STRING, "role_family": STRING,
            "effective_date": NULLABLE_STRING, "date_basis": enum("ats", "first_seen_exact", "unknown"),
            "tag_status": enum(*sorted(TAG_STATUSES)), "tags": TAGS, "requirements": array(EVIDENCE),
            "review": array(REVIEW), "text_available": BOOLEAN, "untrusted_data_notice": STRING,
            "posting_text": STRING, "text_truncated": BOOLEAN, "references_truncated": BOOLEAN,
        }),
        role_result, snapshot_access="required",
    ),
    Registration(
        "ih_exercise", "Get a timeboxed project exercise for a family and skill.",
        obj({"family": FAMILY, "skill": NONEMPTY, "minutes": {"type": "integer", **enum(30, 60, 120)}}),
        obj({
            "family": FAMILY, "skill": STRING, "curated": BOOLEAN, "title": STRING,
            "objective": STRING, "steps": array(STRING), "deliverable": STRING,
            "acceptance": array(STRING), "recall": array(STRING), "examples": array(EVIDENCE),
        }),
        exercise_result, snapshot_access="optional",
    ),
)


PRIVATE_TOOLS = (
    Registration(
        "ih_state_read", "Read local profile, stories, plan, or tracker summary.",
        obj({"sections": array(enum("profile", "stories", "plan", "tracker"))}),
        optional({
            "profile": PROFILE, "stories": obj({"confirmed": array(STORY), "pending": array(STORY)}),
            "plan": PLAN, "tracker_summary": obj({
                "event_counts": TRACKER_COUNTS, "current_counts": TRACKER_COUNTS,
                "latest": array(TRACKER_EVENT), "untrusted_data_notice": STRING,
            }),
        }),
        state_result,
    ),
    Registration(
        "ih_profile_write", "Update local profile and optionally propose a pending story.",
        optional({**PROFILE_FIELDS, "story": STORY_INPUT}),
        obj({"profile": PROFILE, "updated_at": STRING, "proposal": PROPOSAL}, required=["profile", "updated_at"]),
        profile_result, read_only=False,
    ),
    Registration(
        "ih_story_propose", "Save exact proposed claims as pending for student review.",
        STORY_INPUT, PROPOSAL, propose_result, read_only=False,
    ),
    Registration(
        "ih_match", "Rank local postings (top 3 compact by default; set detail or limit for more).",
        optional({
            "family": FAMILY, "days": {"type": "integer", "minimum": 1},
            "limit": {"type": "integer", "minimum": 1}, "detail": BOOLEAN,
            "fetch_missing": BOOLEAN,
        }),
        obj({
            "queue": array({"anyOf": [COMPACT_MATCH_ENTRY, MATCH_ENTRY]}),
            "excluded_count": COUNT,
            "descriptions_fetched": COUNT,
            "descriptions_missing": COUNT,
        }),
        match_result, snapshot_access="required",
    ),
    Registration(
        "ih_packet_build", "Write a local Markdown draft from confirmed claims only.",
        obj({"posting_id": NONEMPTY, "claim_ids": array(NONEMPTY)}),
        obj({
            "local_id": STRING, "packet_path": STRING, "cited_claims": array(STRING),
            "missing_prompts": array(STRING),
        }),
        packet_result, read_only=False, snapshot_access="required",
    ),
    Registration(
        "ih_plan_write", "Update local project or practice plan.", optional(PLAN_FIELDS),
        obj({"plan": PLAN, "updated_at": STRING}), plan_result, read_only=False,
    ),
    Registration(
        "ih_tracker_append", "Record or deduplicate a local application event.",
        obj({"event_id": NONEMPTY, "posting_id": NONEMPTY, "status": TRACKER_STATUS, "note": STRING},
            required=["event_id", "posting_id", "status"]),
        obj({"event_id": STRING, "posting_id": STRING, "status": TRACKER_STATUS, "deduplicated": BOOLEAN}),
        tracker_result, read_only=False, snapshot_access="optional",
    ),
    Registration(
        "ih_apply_prepare", "Build an apply sheet and Gemini prompt, or map form fields to answers.",
        obj({"posting_id": NONEMPTY, "fields": array(APPLY_FIELD_INPUT)}, required=["posting_id"]),
        {"anyOf": [APPLY_SHEET, APPLY_ANSWERS]},
        apply_prepare_result, read_only=False, snapshot_access="required",
    ),
)


def create_server(root: Path, registrations=PUBLIC_TOOLS + PRIVATE_TOOLS):
    server = Server("internharness")
    tools = {tool.name: tool for tool in registrations}
    definitions = {name: tool.definition() for name, tool in tools.items()}
    validators = {
        name: Draft202012Validator(tool.inputs)
        for name, tool in tools.items()
    }
    output_validators = {
        name: Draft202012Validator(tool.output_schema())
        for name, tool in tools.items()
    }

    @server.list_tools()
    async def list_tools():
        return list(definitions.values())

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            if name not in tools:
                raise ToolError("NOT_FOUND", "Unknown tool.")
            if not validators[name].is_valid(arguments):
                raise ToolError("INVALID_INPUT", "Arguments do not match the tool input schema.")
            json.dumps(arguments, ensure_ascii=False).encode()
            tool = tools[name]
            snapshot = None
            if tool.snapshot_access != "none":
                try:
                    snapshot = active_snapshot(root)
                except CacheError:
                    if tool.snapshot_access == "required":
                        raise
            data, summary = tool.handler(ToolContext(root, snapshot), **arguments)
            structured = {
                "schema_version": 1,
                "snapshot_sha": snapshot.sha if snapshot else None,
                "as_of": snapshot.as_of if snapshot else None,
                "stale": snapshot.stale if snapshot else False,
                "data": data,
            }
            if snapshot:
                summary += f" Snapshot as of {snapshot.as_of}."
                if structured["stale"]:
                    summary += " Stale snapshot."
            # The SDK includes offending values in its validation errors.
            if not output_validators[name].is_valid(structured):
                raise ToolError("INVALID_INPUT", "Local data does not match the tool output schema.")
            json.dumps(structured, ensure_ascii=False).encode()
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=summary)], structuredContent=structured,
            )
        except Exception as exc:
            message = str(exc) if isinstance(exc, ToolError) else error_message(exc)
            return types.CallToolResult(content=[types.TextContent(type="text", text=message)], isError=True)

    return server


async def serve(root: Path):
    server = create_server(root)
    # The SDK can log raw request values and validation failures.
    logger = logging.getLogger(Server.__module__)
    disabled = logger.disabled
    logger.disabled = True
    try:
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())
    finally:
        logger.disabled = disabled
