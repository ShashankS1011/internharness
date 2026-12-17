import pytest

from internharness.agent.demand import build_index
from internharness.tags import html_to_text

from test_agent_demand import description, posting


def _evidence(text):
    result = build_index(
        {"postings": [posting("example", "Data")]},
        {"example": description("example", text)},
    )
    return [
        (entry["skill"], entry["kind"], entry["heading"], entry["quote"])
        for entry in result["requirements"].get("example", [])
    ]


@pytest.mark.parametrize("heading", [
    "What we’re looking for",
    "Who you are",
    "You might be a fit if",
    "You’d be a great fit, if you have",
    "Requirements",
    "Skills",
    "Your profile",
    "About you",
    "Must-haves",
    "Your skills and experience",
    "Required Technical Skills",
    "Skills, Experience, and Qualifications Required",
    "What you'll bring to the team",
    "Minimum requirements for this position",
])
def test_core_heading_after_duties(heading):
    text = f"Responsibilities\nUse Tableau for weekly reports.\n{heading}: SQL\nPython."
    assert _evidence(text) == [
        ("sql", "core", heading, "SQL"),
        ("python", "core", heading, "Python."),
    ]


@pytest.mark.parametrize("quote", [
    "Proficiency in SQL.",
    "Familiarity with SQL.",
    "Strong knowledge of SQL.",
    "Experience with SQL.",
    "You have hands-on experience working with SQL.",
    "Solid SQL skills.",
    "Strong programming skills in SQL.",
    "SQL is required.",
    "Candidates must have SQL experience.",
    "Must be proficient in SQL.",
    "This role requires proficiency in SQL.",
])
def test_headingless_qualification_needs_affirmative_language(quote):
    text = (
        "Our team uses Python. We offer training in Excel.\n"
        "Our team has experience with Tableau. You will use Python.\n"
        "You’ll gain hands-on experience with Tableau.\n"
        "An opportunity to gain practical experience with Spark.\n"
        "Strong team culture, using Tableau for reports.\n"
        "We use Python for reporting when required.\n"
        f"{quote}"
    )
    assert _evidence(text) == [("sql", "core", "", quote)]


def test_other_and_preferred_sections_block_core_scope():
    text = (
        "Minimum requirements for this position:\nProficiency in SQL.\n"
        "These skills would be amazing:\nExperience with Excel.\n"
        "Our technology | A list of tools\nPython\n"
        "Examples of the projects you may work on include:\n"
        "Develop reports with Tableau.\n"
        "Benefits\nExperience with Microsoft Excel is offered as part of training."
    )
    assert _evidence(text) == [
        ("sql", "core", "Minimum requirements for this position", "Proficiency in SQL."),
        ("excel", "preferred", "These skills would be amazing", "Experience with Excel."),
    ]


def test_html_text_markers_preserve_original_skill_quotes():
    text = html_to_text(
        "<p>What you'll do...</p><p>Use Tableau for dashboards.</p>"
        "<p>\u200eMinimum&nbsp;Qualifications…</p>"
        "<p>・SQL skills ●Proficiency in Python</p><p>2)Microsoft Excel</p>"
        "<p>Preferred Qualifications...: · Familiarity with Power BI.</p>"
    )
    assert _evidence(text) == [
        ("sql", "core", "Minimum Qualifications", "SQL skills"),
        ("python", "core", "Minimum Qualifications", "Proficiency in Python"),
        ("excel", "core", "Minimum Qualifications", "Microsoft Excel"),
        ("power_bi", "preferred", "Preferred Qualifications", "Familiarity with Power BI."),
    ]
