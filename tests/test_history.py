"""Tests for private history URL-to-ID mapping and merge backfill rules."""

import json

import pytest

from internharness import cli
from internharness.history import build_seed_history, load_seed_history, map_url_to_posting_id
from internharness.state import apply_poll, empty_state


@pytest.mark.parametrize(
    "url,expected",
    [
        # Greenhouse (job-boards, boards, regional, embed, query-string noise)
        (
            "https://job-boards.greenhouse.io/armada/jobs/5164595008?utm_source=Simplify&ref=Simplify",
            ("greenhouse", "greenhouse:armada:5164595008"),
        ),
        (
            "https://boards.greenhouse.io/SpaceX/jobs/8190526002?gh_jid=8190526002&utm_medium=social",
            ("greenhouse", "greenhouse:spacex:8190526002"),
        ),
        (
            "https://job-boards.eu.greenhouse.io/imc/jobs/4580809101",
            ("greenhouse", "greenhouse:imc:4580809101"),
        ),
        (
            "https://job-boards.greenhouse.io/embed/job_app?for=point72&jr_id=6a07&token=7297613002",
            ("greenhouse", "greenhouse:point72:7297613002"),
        ),
        # Lever (US, EU, /apply, query noise)
        (
            "https://jobs.lever.co/Veeva/8fd7767d-b134-422c-890b-338ec2e79212/apply?utm_source=Simplify&ref=Simplify",
            ("lever", "lever:veeva:8fd7767d-b134-422c-890b-338ec2e79212"),
        ),
        (
            "https://jobs.eu.lever.co/Kaiko/08c1f591-5bcc-4f1e-b2b6-dddf40a8bdf9?lever-source=web",
            ("lever", "lever:kaiko/eu:08c1f591-5bcc-4f1e-b2b6-dddf40a8bdf9"),
        ),
        # Ashby (?embed=true, /application, Simplify/utm noise)
        (
            "https://jobs.ashbyhq.com/AeroVect/cb3ec12d-5f24-4047-bdc5-f262b60bd3ad/application?embed=true&utm_source=Simplify&ref=Simplify",
            ("ashby", "ashby:aerovect:cb3ec12d-5f24-4047-bdc5-f262b60bd3ad"),
        ),
        (
            "https://jobs.ashbyhq.com/farsight/096cdc49-06ae-4724-8f46-c58184e98334?embed=true",
            ("ashby", "ashby:farsight:096cdc49-06ae-4724-8f46-c58184e98334"),
        ),
        # SmartRecruiters (numeric, UUID, /ni/ prefix, slug, query noise)
        (
            "https://jobs.smartrecruiters.com/Wabtec/3743990012167326?utm_source=Simplify&ref=Simplify",
            ("smartrecruiters", "smartrecruiters:wabtec:3743990012167326"),
        ),
        (
            "https://jobs.smartrecruiters.com/ni/Solidigm/4a9d87fd-e7af-42bc-9a12-6d085428b40d-ai-software-engineering-intern",
            ("smartrecruiters", "smartrecruiters:solidigm:4a9d87fd-e7af-42bc-9a12-6d085428b40d"),
        ),
        # Workable (/apply, trailing slash, query noise)
        (
            "https://apply.workable.com/valsoft-corp/j/1A6B77BD9C/apply/?utm_source=Simplify&ref=Simplify",
            ("workable", "workable:valsoft-corp:1A6B77BD9C"),
        ),
        # Workday (myworkdayjobs with locale, /details/, /apply, myworkdaysite)
        (
            "https://jci.wd5.myworkdayjobs.com/en-US/jci/job/Milwaukee-WI/Software-Engineering-Intern_WD30264038?utm_source=Simplify&ref=Simplify",
            ("workday", "workday:jci/wd5/jci:WD30264038"),
        ),
        (
            "https://wd5.myworkdaysite.com/en-US/recruiting/guidewire/external/job/Philadelphia-PA/Tech-Intern_JR_14535?utm_source=Simplify",
            ("workday", "workday:guidewire/wd5/external:14535"),
        ),
        (
            "https://intel.wd1.myworkdayjobs.com/en-US/External/details/Software-Intern_JR0276773?q=intern",
            ("workday", "workday:intel/wd1/external:JR0276773"),
        ),
        (
            "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/Santa-Clara/GPU-Intern_JR2029779/apply",
            ("workday", "workday:nvidia/wd5/nvidiaexternalcareersite:JR2029779"),
        ),
        # Unmappable URLs
        ("https://www.linkedin.com/jobs/view/4392388016", (None, None)),
        ("https://job-boards.greenhouse.io/stockx?error=true", ("greenhouse", None)),
        ("https://apply.workable.com/j/8EE911D0D9", ("workable", None)),
    ],
)
def test_map_url_to_posting_id_all_ats_and_noise(url, expected):
    assert map_url_to_posting_id(url) == expected


def test_seed_history_cli_strips_urls_deduplicates_and_reports_counts(tmp_path, capsys):
    csv_path = tmp_path / "history.csv"
    csv_path.write_text(
        "url,first_seen_at,date_posted\n"
        "https://job-boards.greenhouse.io/armada/jobs/5164595008?utm_source=Simplify,2026-04-02T10:00:00,2026-04-01T12:00:00\n"
        "https://boards.greenhouse.io/armada/jobs/5164595008?ref=other,2026-03-31T08:00:00,\n"
        "https://jobs.ashbyhq.com/farsight/abc-123?embed=true,2026-05-01T09:00:00+00:00,\n"
        "https://www.linkedin.com/jobs/view/999,2026-03-30T18:00:00,\n"
        "https://job-boards.greenhouse.io/badboard?error=true,2026-03-30T18:00:00,\n",
        encoding="utf-8",
    )
    out_path = tmp_path / "data" / "seed_history.json"
    assert cli.main(["seed-history", "--history", str(csv_path), "--out", str(out_path)]) == 0
    stdout = capsys.readouterr().out
    assert "greenhouse: 2 mapped, 1 unmapped" in stdout
    assert "ashby: 1 mapped, 0 unmapped" in stdout
    assert "other: 0 mapped, 1 unmapped" in stdout

    raw_text = out_path.read_text(encoding="utf-8")
    assert "http" not in raw_text
    assert "linkedin" not in raw_text
    data = json.loads(raw_text)
    assert data == {
        "ashby:farsight:abc-123": {
            "first_seen_at": "2026-05-01T09:00:00Z",
            "posted": None,
        },
        "greenhouse:armada:5164595008": {
            "first_seen_at": "2026-03-31T08:00:00Z",
            "posted": "2026-04-01",
        },
    }
    assert load_seed_history(out_path) == data


def test_merge_applies_seed_min_first_seen_exact_and_fallback_posted_date(tmp_path):
    board = "workday:nvidia/wd5/nvidiaexternalcareersite"
    undated_row = {
        "id": f"{board}:JR1",
        "company": "NVIDIA",
        "title": "GPU Intern",
        "location": "Santa Clara, CA",
        "url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/Santa-Clara/GPU-Intern_JR1",
        "ats": "workday",
        "ats_published_at": None,
        "ats_updated_at": None,
        "term_guess": None,
        "role_family": "CS",
        "us_flag": "US",
    }
    dated_row = undated_row | {
        "id": f"{board}:JR2",
        "ats_published_at": "2026-12-10",
    }
    later_seed_row = undated_row | {
        "id": f"{board}:JR3",
        "ats_published_at": None,
    }
    seed = {
        undated_row["id"]: {"first_seen_at": "2026-04-10T15:00:00Z", "posted": "2026-04-08"},
        dated_row["id"]: {"first_seen_at": "2026-12-09T15:00:00Z", "posted": "2026-12-01"},
        later_seed_row["id"]: {"first_seen_at": "2026-12-20T00:00:00Z", "posted": None},
    }

    state = apply_poll(
        empty_state(),
        [{
            "board": board,
            "ats": "workday",
            "ok": True,
            "complete": False,
            "postings": [undated_row, dated_row, later_seed_row],
            "requests": 2,
        }],
        observed_at="2026-12-16T10:00:00Z",
        seed_history=seed,
    )

    # Undated row gets seed's earlier first_seen_at, first_seen_exact=True, and seed posted date.
    r1 = state["postings"][undated_row["id"]]
    assert r1["first_seen_at"] == "2026-04-10T15:00:00Z"
    assert r1["first_seen_exact"] is True
    assert r1["posting"]["ats_published_at"] == "2026-04-08"

    # Dated row keeps ATS ats_published_at (seed posted does NOT overwrite ATS date).
    r2 = state["postings"][dated_row["id"]]
    assert r2["first_seen_at"] == "2026-12-09T15:00:00Z"
    assert r2["first_seen_exact"] is True
    assert r2["posting"]["ats_published_at"] == "2026-12-10"

    # If observed_at is earlier than seed first_seen_at, min(seed, observed) picks observed_at.
    r3 = state["postings"][later_seed_row["id"]]
    assert r3["first_seen_at"] == "2026-12-16T10:00:00Z"
    assert r3["first_seen_exact"] is True
    assert r3["posting"]["ats_published_at"] is None

    # Subsequent poll where ATS still gives ats_published_at=None preserves seed posted date.
    state2 = apply_poll(
        state,
        [{
            "board": board,
            "ats": "workday",
            "ok": True,
            "complete": False,
            "postings": [undated_row],
            "requests": 2,
        }],
        observed_at="2026-12-16T10:10:00Z",
        seed_history=seed,
    )
    assert state2["postings"][undated_row["id"]]["posting"]["ats_published_at"] == "2026-04-08"
