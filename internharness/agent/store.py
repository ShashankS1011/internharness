"""User-owned profile, evidence, plan, packets, and event history."""

import json
import os
import re
import shlex
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .demand import evidenced_skills
from .eligibility import validate_eligibility
from .local import (
    canonical_root, json_bytes, open_absolute_directory, open_directory, read_regular, replace_regular, writer_lock,
)

SCHEMA_VERSION = 1
TRACKER_STATUSES = ("saved", "prepared", "applied", "interview", "closed")
PROFILE_FIELDS = frozenset({"target_family", "weekly_hours", "eligibility", "source_locators"})
PLAN_FIELDS = frozenset({"selected_gap", "project", "dsa_cadence", "weekly_targets", "snapshot"})
DOCUMENTS = {"profile": "profile.json", "stories": "stories.json", "plan": "plan.json"}
TRACKER_FILE = "tracker.jsonl"
POSTING_FIELDS = frozenset({"title", "company", "url", "role_family"})
LOCK = ".private.lock"
LOCAL_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}")
PACKET_FINGERPRINT = re.compile(rb"<!-- stories-sha256: ([0-9a-f]{64}) -->")
MAX_PRIVATE_BYTES = 32 * 1024 * 1024
UNSPECIFIED = object()
STORY_STATUSES = ("pending", "confirmed", "revoked")
STORY_LEVELS = ("studied", "demonstrated")

# Register migrations by file name and input version when a prior format exists.
# Each migrator must preserve explicit claim status and return a new document.
MIGRATIONS = {}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _default(section):
    document = {"schema_version": SCHEMA_VERSION}
    if section == "stories":
        document["stories"] = []
    if section == "tracker":
        document["events"] = []
    return document


def _unique_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("Duplicate JSON key.")
        value[key] = item
    return value


def _reject_constant(_value):
    raise ValueError("Non-finite JSON number.")


def _decode(raw, name):
    try:
        document = json.loads(raw, object_pairs_hook=_unique_keys, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise ValueError(f"INVALID_INPUT: {name} contains invalid JSON.") from None
    if not isinstance(document, dict) or type(document.get("schema_version")) is not int:
        raise ValueError(f"INVALID_INPUT: {name} needs an integer schema_version.")
    return document


def _unsupported(name, version):
    return ValueError(f"UNSUPPORTED_SCHEMA: {name} uses schema version {version}. It is read-only.")


def _encode(value):
    # Keep private JSON documents easy to review and edit outside the CLI.
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()


def _checked_file(directory, name):
    try:
        metadata = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    _check_file_metadata(metadata, name)
    return True


def _check_file_metadata(metadata, name):
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise ValueError(f"INVALID_INPUT: {name} must be a private regular file.")
    if metadata.st_uid != os.geteuid() or stat.S_IMODE(metadata.st_mode) & 0o077:
        raise ValueError(f"INVALID_INPUT: {name} must be owner-only (chmod 600).")


def _read_file(directory, name):
    if not _checked_file(directory, name):
        raise FileNotFoundError(name)
    return read_regular(directory, name, limit=MAX_PRIVATE_BYTES)


def _write_file(directory, name, raw):
    if len(raw) > MAX_PRIVATE_BYTES:
        raise ValueError("INVALID_INPUT: Private file exceeds the size limit.")
    _checked_file(directory, name)
    replace_regular(directory, name, raw)
    os.fsync(directory)


@contextmanager
def _private_directory(parent, name, *, create=False):
    with open_directory(parent, (name,), create=create) as directory:
        metadata = os.fstat(directory)
        if metadata.st_uid != os.geteuid() or stat.S_IMODE(metadata.st_mode) & 0o077:
            raise ValueError(f"INVALID_INPUT: {name} must be an owner-only directory (chmod 700).")
        yield directory


def _committed_events(raw):
    end = raw.rfind(b"\n") + 1
    events = [_decode(line, TRACKER_FILE) for line in raw[:end].splitlines()]
    for event in events:
        if event["schema_version"] == SCHEMA_VERSION:
            _validate_event(event)
    return events, end


def _validate_event(event):
    if (
        any(not isinstance(event.get(key), str) or not event[key].strip() for key in ("event_id", "posting_id"))
        or event.get("status") not in TRACKER_STATUSES
    ):
        raise ValueError("INVALID_INPUT: Supply an event ID, posting ID, and valid tracking status.")
    try:
        timestamp = datetime.fromisoformat(event.get("ts"))
    except (TypeError, ValueError):
        raise ValueError("INVALID_INPUT: Tracker event needs a timezone-aware timestamp.") from None
    if timestamp.tzinfo is None:
        raise ValueError("INVALID_INPUT: Tracker event needs a timezone-aware timestamp.")


def _event_result(event, *, deduplicated):
    return {
        "event_id": event["event_id"], "posting_id": event["posting_id"],
        "status": event["status"], "deduplicated": deduplicated,
    }


def _register_id(value, seen):
    if not isinstance(value, str) or not LOCAL_ID.fullmatch(value) or value in seen:
        raise ValueError("INVALID_INPUT: Story and claim IDs must be safe and unique.")
    seen.add(value)


def _stories(document):
    if document["schema_version"] != SCHEMA_VERSION:
        raise _unsupported("stories.json", document["schema_version"])
    records = document.get("stories")
    if not isinstance(records, list):
        raise ValueError("INVALID_INPUT: stories.json needs a list of story records.")
    story_ids, claim_ids = set(), set()
    for record in records:
        if not isinstance(record, dict) or not {"result", "confirmed_at"} <= record.keys():
            raise ValueError("INVALID_INPUT: stories.json contains an invalid story record.")
        _register_id(record.get("story_id"), story_ids)
        claims, skills = record.get("claims"), record.get("skill_ids")
        if (
            record.get("status") not in STORY_STATUSES or record.get("level") not in STORY_LEVELS
            or any(not isinstance(record.get(key), str) for key in ("source_locator", "title", "context", "action"))
            or any(record[key] is not None and not isinstance(record[key], str) for key in ("result", "confirmed_at"))
            or not isinstance(skills, list) or any(not isinstance(skill, str) for skill in skills)
            or not isinstance(claims, list) or not claims
        ):
            raise ValueError("INVALID_INPUT: stories.json contains an invalid story record.")
        for claim in claims:
            if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim["text"].strip():
                raise ValueError("INVALID_INPUT: Each story claim needs nonempty text.")
            _register_id(claim.get("claim_id"), claim_ids)
    return records


def confirmed_stories(document):
    return [record for record in _stories(document) if record.get("status") == "confirmed"]


def stories_digest(document):
    records = json.dumps(confirmed_stories(document), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(records.encode()).hexdigest()


class Store:
    def __init__(self, root: Path):
        self.root = canonical_root(root)

    @contextmanager
    def _directory(self, *, create=False):
        with open_absolute_directory(self.root, create=create) as directory:
            metadata = os.fstat(directory)
            if metadata.st_uid != os.geteuid() or stat.S_IMODE(metadata.st_mode) & 0o022:
                raise ValueError("INVALID_INPUT: The student folder must be owned and writable only by you.")
            yield directory

    @contextmanager
    def _write(self):
        with self._directory(create=True) as directory:
            _checked_file(directory, LOCK)
            with writer_lock(directory, LOCK):
                yield directory

    def _read_document(self, directory, section, *, writable=False, expected=UNSPECIFIED):
        name = DOCUMENTS[section]
        try:
            raw = _read_file(directory, name)
        except FileNotFoundError:
            document = _default(section)
        else:
            document = _decode(raw, name)
        if expected is not UNSPECIFIED and document != expected:
            raise ValueError("LOCK_TIMEOUT: The private file changed. Retry with current state.")
        version = document["schema_version"]
        if not writable or version == SCHEMA_VERSION:
            return document
        migration = MIGRATIONS.get((name, version))
        if migration is None or version > SCHEMA_VERSION:
            raise _unsupported(name, version)
        migrated = migration(document)
        if migrated.get("schema_version") != SCHEMA_VERSION:
            raise _unsupported(name, version)
        backup = f"{name}.v{version}.backup"
        if not _checked_file(directory, backup):
            _write_file(directory, backup, raw)
        return migrated

    def read(self, section):
        if section not in {*DOCUMENTS, "tracker"}:
            raise ValueError("INVALID_INPUT: Unknown private state section.")
        try:
            with self._directory() as directory:
                if section == "tracker":
                    events, _ = _committed_events(_read_file(directory, TRACKER_FILE))
                    return {"schema_version": SCHEMA_VERSION, "events": events}
                return self._read_document(directory, section)
        except FileNotFoundError:
            return _default(section)

    def _prepare_update(self, directory, section, fields, *, expected=UNSPECIFIED):
        document = self._read_document(directory, section, writable=True, expected=expected)
        if "eligibility" in fields:
            current = validate_eligibility(document.get("eligibility", {}))
            updates = validate_eligibility(fields["eligibility"])
            fields = {**fields, "eligibility": {**current, **updates}}
        elif section == "profile" and "eligibility" in document:
            validate_eligibility(document["eligibility"])
        if "source_locators" in fields:
            previous = document.get("source_locators", [])
            fields = {**fields, "source_locators": list(dict.fromkeys(previous + fields["source_locators"]))}
        document.update(fields, updated_at=_now())
        return document, _encode(document)

    def _build_story(self, source_locator, title, context, action, result, proposed_claims, skill_ids, level):
        if not proposed_claims or any(not text.strip() for text in proposed_claims):
            raise ValueError("INVALID_INPUT: Provide at least one nonempty proposed claim.")
        story_id = uuid4().hex
        return {
            "story_id": story_id, "status": "pending", "source_locator": source_locator,
            "title": title, "context": context, "action": action, "result": result,
            "claims": [{"claim_id": uuid4().hex, "text": text} for text in proposed_claims],
            "skill_ids": list(skill_ids) or sorted(evidenced_skills(proposed_claims)),
            "level": level, "confirmed_at": None,
        }

    def _prepare_propose(self, directory, story):
        document = self._read_document(directory, "stories", writable=True)
        if not isinstance(document.get("stories"), list):
            raise ValueError("INVALID_INPUT: stories.json needs a list of story records.")
        document["stories"].append(story)
        _stories(document)
        return document, _encode(document)

    def _proposal_summary(self, story_id):
        return {
            "proposal_id": story_id, "status": "pending",
            "confirm_command": shlex.join(["ih", "--root", str(self.root), "confirm", story_id]),
        }

    def update(self, section, fields, *, expected=UNSPECIFIED):
        allowed = {"profile": PROFILE_FIELDS, "plan": PLAN_FIELDS}.get(section, frozenset())
        if not allowed or fields.keys() - allowed:
            raise ValueError("INVALID_INPUT: Unsupported fields for this state section.")
        with self._write() as directory:
            document, raw = self._prepare_update(directory, section, fields, expected=expected)
            _write_file(directory, DOCUMENTS[section], raw)
            return document

    def save_source(self, text):
        name = f"source-{uuid4().hex}.txt"
        with self._write() as directory, _private_directory(directory, "sources", create=True) as sources:
            _write_file(sources, name, text.encode())
        return f"sources/{name}"

    def propose(self, source_locator, title, context, action, result, proposed_claims, skill_ids, level):
        story = self._build_story(
            source_locator, title, context, action, result, proposed_claims, skill_ids, level,
        )
        with self._write() as directory:
            _, raw = self._prepare_propose(directory, story)
            _write_file(directory, DOCUMENTS["stories"], raw)
        return self._proposal_summary(story["story_id"])

    def save_profile_and_propose(self, fields, story_args):
        if fields.keys() - PROFILE_FIELDS:
            raise ValueError("INVALID_INPUT: Unsupported fields for this state section.")
        story = self._build_story(**story_args)
        with self._write() as directory:
            profile, profile_raw = self._prepare_update(directory, "profile", fields)
            _, stories_raw = self._prepare_propose(directory, story)
            if len(profile_raw) > MAX_PRIVATE_BYTES or len(stories_raw) > MAX_PRIVATE_BYTES:
                raise ValueError("INVALID_INPUT: Private file exceeds the size limit.")
            _write_file(directory, DOCUMENTS["profile"], profile_raw)
            _write_file(directory, DOCUMENTS["stories"], stories_raw)
        return profile, self._proposal_summary(story["story_id"])

    def confirm(self, proposal_id):
        """Promote a proposal after explicit invocation of the CLI command."""
        with self._write() as directory:
            document = self._read_document(directory, "stories", writable=True)
            matches = [story for story in _stories(document) if story.get("story_id") == proposal_id]
            if len(matches) != 1 or matches[0].get("status") not in {"pending", "confirmed"}:
                raise ValueError("NOT_FOUND: No pending story has that proposal ID.")
            story = matches[0]
            if story["status"] == "pending":
                story.update(status="confirmed", confirmed_at=_now())
                _write_file(directory, DOCUMENTS["stories"], _encode(document))
            return story

    def append_event(self, event_id, posting_id, status, note=None, posting=None):
        event = {
            "schema_version": SCHEMA_VERSION, "event_id": event_id, "posting_id": posting_id,
            "ts": _now(), "status": status,
        }
        _validate_event(event)
        if note is not None:
            event["note"] = note
        if posting is not None:
            if posting.keys() != POSTING_FIELDS or any(not isinstance(value, str) for value in posting.values()):
                raise ValueError("INVALID_INPUT: Invalid compact posting snapshot.")
            event["posting"] = posting
        record = json_bytes(event)
        with self._write() as directory:
            _checked_file(directory, TRACKER_FILE)
            flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open(TRACKER_FILE, flags, 0o600, dir_fd=directory)
            with os.fdopen(fd, "rb") as stream:
                _check_file_metadata(os.fstat(fd), TRACKER_FILE)
                raw = stream.read(MAX_PRIVATE_BYTES + 1)
                if len(raw) > MAX_PRIVATE_BYTES:
                    raise ValueError("INVALID_INPUT: Tracker history exceeds the size limit.")
                events, end = _committed_events(raw)
                for existing in events:
                    if existing["schema_version"] != SCHEMA_VERSION:
                        raise _unsupported(TRACKER_FILE, existing["schema_version"])
                for existing in events:
                    if existing["event_id"] == event_id:
                        os.fsync(fd)
                        os.fsync(directory)
                        return _event_result(existing, deduplicated=True)
                if end + len(record) > MAX_PRIVATE_BYTES:
                    raise ValueError("INVALID_INPUT: Tracker history exceeds the size limit.")
                if end < len(raw):
                    # A missing newline marks a partial, uncommitted append. Preserve all committed rows.
                    os.ftruncate(fd, end)
                if os.write(fd, record) != len(record):
                    raise OSError("Incomplete tracker append. Retry using the same event ID.")
                os.fsync(fd)
                os.fsync(directory)
        return _event_result(event, deduplicated=False)

    def save_packet(self, local_id, draft, expected_stories):
        if not LOCAL_ID.fullmatch(local_id):
            raise ValueError("INVALID_INPUT: Invalid packet directory name.")
        with self._write() as directory:
            current = self._read_document(directory, "stories")
            if current != expected_stories:
                raise ValueError("UNCONFIRMED_CLAIM: Story bank changed. Rebuild the packet with current claims.")
            with _private_directory(directory, "packets", create=True) as packets:
                with _private_directory(packets, local_id, create=True) as packet:
                    _write_file(packet, "draft.md", draft.encode())
        return f"packets/{local_id}/draft.md"

    def packet_fingerprints(self):
        fingerprints = {}
        try:
            with self._directory() as directory, _private_directory(directory, "packets") as packets:
                for name in sorted(os.listdir(packets)):
                    if not LOCAL_ID.fullmatch(name):
                        continue
                    try:
                        with _private_directory(packets, name) as packet:
                            draft = _read_file(packet, "draft.md")
                    except (FileNotFoundError, NotADirectoryError):
                        continue
                    first_line = draft.partition(b"\n")[0]
                    match = PACKET_FINGERPRINT.fullmatch(first_line)
                    fingerprints[name] = match[1].decode() if match else None
        except FileNotFoundError:
            pass
        return fingerprints
