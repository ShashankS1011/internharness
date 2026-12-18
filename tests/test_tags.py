"""Unit tests for conservative eligibility rule tagging and HTML conversion."""

import pytest

from internharness.tags import MAX_DESCRIPTION_CHARS, MAX_EV_CHARS, html_to_text, model_tagger, tag_posting


def assert_valid_quotes(tags, title, text):
    for key, entry in tags.items():
        ev = entry["ev"]
        assert 1 <= len(ev) <= MAX_EV_CHARS, f"{key} ev too long: {len(ev)}"
        assert ev in text or ev in title, f"{key} ev not verbatim substring: {ev!r}"
        assert entry["src"] == "rules"


def test_html_to_text_unescapes_strips_scripts_and_caps_length():
    raw = "&lt;div&gt;&lt;script&gt;alert(1)&lt;/script&gt;&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;&lt;li&gt;Item 1&lt;/li&gt;&lt;/div&gt;"
    plain = html_to_text(raw)
    assert "alert" not in plain
    assert "Hello" in plain
    assert "Item 1" in plain

    huge = "<p>" + ("a" * (MAX_DESCRIPTION_CHARS + 5000)) + "</p>"
    assert len(html_to_text(huge)) == MAX_DESCRIPTION_CHARS


def test_citizenship_ignores_eeo_export_boilerplate_and_permanent_resident():
    eeo = (
        "Acme is an Equal Opportunity Employer without regard to race, color, religion, "
        "national origin, or citizenship status. Certain positions may require access to "
        "ITAR-controlled technologies; applicants may need to be U.S. Persons."
    )
    assert "citizenship" not in tag_posting("Software Intern", eeo)

    pr_text = "Must be a U.S. citizen or lawful permanent resident (green card holder)."
    assert "citizenship" not in tag_posting("Hardware Intern", pr_text)
    lpr_text = "Must be a U.S. citizen or Legal Permanent Resident at the time of application."
    assert "citizenship" not in tag_posting("Nuclear Intern", lpr_text)

    req_text = "Qualifications:\nUS citizenship required.\nAbility to obtain a clearance."
    tags = tag_posting("Aerospace Intern", req_text)
    assert tags["citizenship"]["v"] == "required"
    assert_valid_quotes(tags, "Aerospace Intern", req_text)


def test_sponsorship_rules_and_conservative_omissions():
    no_spo = "Applicants must be authorized to work in the U.S. without sponsorship now or in the future."
    tags = tag_posting("SWE Intern", no_spo)
    assert tags["sponsorship"]["v"] == "not_offered"
    assert_valid_quotes(tags, "SWE Intern", no_spo)

    perm = "Requirements: Unrestricted permanent US work authorization."
    tags2 = tag_posting("Data Intern", perm)
    assert tags2["sponsorship"]["v"] == "not_offered"
    assert_valid_quotes(tags2, "Data Intern", perm)

    yes_spo = "Visa sponsorship is available for this position."
    tags3 = tag_posting("ML Intern", yes_spo)
    assert tags3["sponsorship"]["v"] == "offered"
    assert_valid_quotes(tags3, "ML Intern", yes_spo)

    # Generic work authorization alone or CPT-only must be omitted.
    generic = "Legal authorization to work in the U.S. is required."
    assert "sponsorship" not in tag_posting("SWE Intern", generic)
    cpt_only = "This role will not be granting CPT support."
    assert "sponsorship" not in tag_posting("SWE Intern", cpt_only)


def test_class_years_degree_term_and_work_mode():
    title = "Software Engineering Intern - Summer 2027"
    text = (
        "Requirements:\n"
        "Currently pursuing a Bachelor's or Master's degree in Computer Science.\n"
        "Have a graduation date between December 2027 - June 2028.\n"
        "This is a hybrid role in Seattle, WA.\n"
    )
    tags = tag_posting(title, text)
    assert tags["term"]["v"] == "summer_2027"
    assert tags["degree"]["v"] == ["bachelors", "masters"]
    assert tags["class_years"]["v"] == [2027, 2028]
    assert tags["work_mode"]["v"] == "hybrid"
    assert_valid_quotes(tags, title, text)

    abbrev = "Currently pursuing a BS, MS or PhD in Computer Science."
    abbrev_tags = tag_posting("ML Intern", abbrev)
    assert abbrev_tags["degree"]["v"] == ["bachelors", "masters", "phd"]
    assert_valid_quotes(abbrev_tags, "ML Intern", abbrev)


@pytest.mark.parametrize("text", [
    "You must not be graduating in 2027.",
    "Applicants must not graduate in 2028.",
    "Preferred Qualifications\nGraduation year 2027.",
    "Graduation year 2027 is preferred.",
])
def test_class_year_tag_omits_prohibited_or_preferred_years(text):
    assert "class_years" not in tag_posting("Software Engineering Intern", text)


def test_open_ended_graduation_and_tech_jargon_are_omitted():
    text = (
        "Graduating August 2027 or later.\n"
        "You will build hybrid cloud pipelines and remote sensing models.\n"
        "Bachelor's degree or equivalent practical experience.\n"
        "Must be enrolled full time in Fall 2027 after the internship.\n"
    )
    tags = tag_posting("Cloud Intern", text)
    assert "class_years" not in tags
    assert "work_mode" not in tags
    assert "degree" not in tags
    assert "term" not in tags


def test_model_tagger_hook_is_noop(monkeypatch):
    rows = [{"id": "a", "tags": {}}]
    monkeypatch.delenv("KNOCKOUT_URL", raising=False)
    assert model_tagger(rows) is rows
    monkeypatch.setenv("KNOCKOUT_URL", "https://example.invalid/tag")
    assert model_tagger(rows) is rows


def test_security_clearance_tags_citizenship_required():
    cases = [
        (
            "Active US security clearance, or eligibility and willingness to obtain.",
            "Active US security clearance, or eligibility and willingness to obtain.",
        ),
        (
            "Requirements:\nMust be able to obtain and maintain a Secret clearance.",
            "Must be able to obtain and maintain a Secret clearance.",
        ),
        (
            "Qualifications:\nActive Top Secret clearance or ability to obtain one.",
            "Active Top Secret clearance or ability to obtain one.",
        ),
        (
            "Must hold an active TS/SCI clearance.",
            "Must hold an active TS/SCI clearance.",
        ),
        (
            "Ability to obtain a clearance.",
            "Ability to obtain a clearance.",
        ),
        (
            "Candidates must be clearable for a DoD program.",
            "Candidates must be clearable for a DoD program.",
        ),
        (
            "Security clearance required for this position.",
            "Security clearance required for this position.",
        ),
    ]
    for text, expected_ev in cases:
        tags = tag_posting("Forward Deployed Software Engineer Intern", text)
        assert tags.get("citizenship", {}).get("v") == "required", f"missed: {text}"
        assert tags["citizenship"]["ev"] == expected_ev
        assert_valid_quotes(tags, "Forward Deployed Software Engineer Intern", text)


def test_clearance_preferred_negated_hedged_and_non_security_stay_untagged():
    non_required = [
        "Active Secret clearance preferred.",
        "Active US security clearance is a plus.",
        "TS/SCI clearance desired.",
        "Nice to have: active Top Secret clearance.",
        "Preferred Qualifications:\nActive US security clearance, or eligibility and willingness to obtain.",
        "Ways to stand out:\nAbility to obtain a security clearance.",
        "No security clearance required.",
        "A security clearance is not required for this internship.",
        "Some roles may require a security clearance.",
        "Certain positions may require access to ITAR-controlled data; applicants may need to be a U.S. person.",
        "Equal Opportunity Employer regardless of race, religion, or citizenship.",
        "Must pass a pre-employment medical clearance and customs clearance.",
    ]
    for text in non_required:
        tags = tag_posting("Software Engineering Intern", text)
        assert "citizenship" not in tags, f"false positive on: {text} -> {tags.get('citizenship')}"


def test_hedged_and_narrow_sponsorship_and_preferred_citizenship_stay_untagged():
    hedged_sponsorship = [
        "This position is not eligible for new H-1B visa sponsorship by ICF.",
        "We may not sponsor visas for this internship.",
        "Sponsorship is available for some roles.",
        "Sponsorship available for some roles depending on team.",
    ]
    for text in hedged_sponsorship:
        tags = tag_posting("Software Engineering Intern", text)
        assert tags.get("sponsorship", {}).get("v") != "not_offered", (
            f"false positive sponsorship on: {text} -> {tags.get('sponsorship')}"
        )

    preferred_cit = "Preferred Qualifications:\nU.S. citizenship required.\n"
    tags = tag_posting("Software Engineering Intern", preferred_cit)
    assert tags.get("citizenship", {}).get("v") != "required"
