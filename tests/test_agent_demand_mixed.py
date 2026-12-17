from hashlib import sha256

import pytest

from internharness.agent.demand import build_index


def _index(text):
    posting = {"id": "example", "role_family": "CS", "company": "Example", "url": "https://example.org"}
    description = {"id": "example", "text": text, "sha256": sha256(text.encode()).hexdigest()}
    return build_index({"postings": [posting]}, {"example": description})


@pytest.mark.parametrize(("fixed", "join", "choice", "options"), [
    ("Proficiency in SQL and Python", " and ",
     "at least one tool such as Java or C++.", ["java", "cpp"]),
    ("Proficiency in SQL and Python", ", and ",
     "one or more programming languages, such as Java, Go, or C++.", ["java", "go", "cpp"]),
    ("Proficiency in SQL and Python", " plus ",
     "a container tool (Docker, Podman, etc.).", ["docker"]),
    ("Proficiency in SQL and Python", " and ",
     "basic programming (Java or C++).", ["java", "cpp"]),
    ("Proficiency in SQL and Python", " and ",
     "either Java or C++.", ["java", "cpp"]),
])
def test_fixed_requirements_and_alternatives_retain_exact_quotes(fixed, join, choice, options):
    text = fixed + join + choice
    result = _index(text)
    evidence = result["requirements"]["example"]
    assert [(row["skill"], row["kind"], row["quote"]) for row in evidence if not row["alternative"]] == [
        ("sql", "core", fixed), ("python", "core", fixed),
    ]
    alternatives = [row for row in evidence if row["alternative"]]
    assert [(row["skill"], row["kind"], row["quote"]) for row in alternatives] == [
        (skill, "core", choice) for skill in options
    ]
    assert len({row["group_id"] for row in alternatives}) == 1
    assert all(row["quote"] in text for row in evidence)
    assert not result["review"]


def test_ambiguous_tail_limits_review_to_its_own_exact_quote():
    tail = "either Java or Go, or both."
    text = f"Qualifications\nProficiency in SQL and {tail}"
    result = _index(text)
    assert [(row["skill"], row["alternative"], row["quote"]) for row in result["requirements"]["example"]] == [
        ("sql", False, "Proficiency in SQL"),
    ]
    assert [row["quote"] for row in result["review"]["example"]] == [tail]
    assert all(row["quote"] in text for row in result["review"]["example"])


def test_parenthetical_refinement_preserves_the_disjunction():
    quote = "Experience with Python, Java, or C++ (GCC or clang)."
    text = f"Qualifications\n{quote}"
    result = _index(text)
    requirements = result["requirements"].get("example", [])
    assert [row["skill"] for row in requirements] == ["python", "java", "cpp"]
    assert all(row["alternative"] for row in requirements)
    assert all(row["quote"] == quote and row["quote"] in text for row in requirements)


def test_preferred_mixed_qualification_keeps_its_modality():
    fixed = "Experience with SQL"
    choice = "at least one tool, such as Java or C++."
    text = f"Preferred Qualifications\n{fixed} and {choice}"
    result = _index(text)
    assert [(row["skill"], row["kind"], row["alternative"], row["quote"])
            for row in result["requirements"]["example"]] == [
        ("sql", "preferred", False, fixed),
        ("java", "preferred", True, choice),
        ("cpp", "preferred", True, choice),
    ]


@pytest.mark.parametrize("intro", ["e.g.,", "e.g.", "for example,"])
def test_generic_technology_examples_do_not_become_core(intro):
    quote = f"Basic understanding of object-oriented programming languages ({intro} C++, Python, C#, Java)."
    text = f"Qualifications\n{quote}"
    evidence = _index(text)["requirements"]["example"]
    assert [(row["skill"], row["alternative"], row["quote"]) for row in evidence] == [
        (skill, True, quote) for skill in ("cpp", "python", "csharp", "java")
    ]
    assert len({row["group_id"] for row in evidence}) == 1
    assert all(row["quote"] in text for row in evidence)


def test_named_skills_survive_an_illustrative_list():
    prefix = "Familiarity with SQL and Python"
    illustration = "(e.g., Java, Docker)."
    text = f"Qualifications\n{prefix} {illustration}"
    evidence = _index(text)["requirements"]["example"]
    assert [(row["skill"], row["alternative"], row["quote"]) for row in evidence] == [
        ("sql", False, prefix), ("python", False, prefix), ("java", True, illustration),
        ("docker", True, illustration),
    ]
    assert all(row["quote"] in text for row in evidence)


def test_named_skill_survives_examples_followed_by_project_context():
    prefix = "Experience with Python and deployment tools"
    illustration = "(e.g. Docker, Podman)"
    text = f"Qualifications\n{prefix} {illustration} through projects or internships."
    evidence = _index(text)["requirements"]["example"]
    assert [(row["skill"], row["alternative"], row["quote"]) for row in evidence] == [
        ("python", False, prefix), ("docker", True, illustration),
    ]


def test_fixed_requirement_follows_a_counted_disjunction():
    choice = "Experience in one or more programming languages, such as Java or C++"
    text = f"Qualifications\n{choice}, and SQL."
    evidence = _index(text)["requirements"]["example"]
    assert [(row["skill"], row["alternative"], row["quote"]) for row in evidence] == [
        ("java", True, choice), ("cpp", True, choice), ("sql", False, "SQL."),
    ]
    assert evidence[0]["group_id"] == evidence[1]["group_id"] != evidence[2]["group_id"]
