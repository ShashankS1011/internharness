import hashlib

import pytest

from internharness.agent.demand import FAMILIES, VOCABULARIES, build_index, evidenced_skills, safe_url
from internharness.classifiers import role


def posting(posting_id, family, employer="Example Employer", url="https://example.org/intern"):
    return {"id": posting_id, "role_family": family, "company": employer, "url": url}


def description(posting_id, text):
    return {"id": posting_id, "text": text, "sha256": hashlib.sha256(text.encode()).hexdigest()}


@pytest.fixture
def qualifications():
    texts = {
        "swe-1": (
            "Responsibilities\nWork with Docker and React to ship services.\n"
            "**Required Qualifications:**\n"
            "• Experience with Python and REST APIs.\n"
            "• Experience with Python and REST APIs.\n"
            "• Experience with JavaScript and writing unit tests.\n"
            "• Some experience with Python,\nJava, or C++.\n"
            "• Go or TypeScript is required.\n"
            "• Git is required, Linux is a plus.\n"
            "• No prior experience with Docker is required.\n"
            "Preferred Qualifications\nPython, React.js, Docker, and SQLite.\n"
            "Benefits\nExperience with SQL is required to do this other thing.\n"
        ),
        "data-1": (
            "What you’ll bring\n"
            "- Proficiency in SQL, R and Python.\n"
            "- Ability to excel at teamwork and work in R&D.\n"
            "- Experience with spreadsheets and Tableau.\n"
            "Nice to have: Microsoft Excel, Power BI, and applied statistics.\n"
            "How to apply\nExperience with Apache Spark is preferred.\n"
        ),
        "ml-1": (
            "Minimum Qualifications\n"
            "Experience with PyTorch, TensorFlow, or JAX.\n"
            "Python is required.\n"
            "Familiarity with scikit-learn and C++.\n"
            "Preferred\nExperience with Hugging Face and Docker.\n"
        ),
        "data-2": "Requisitos: experiencia en el análisis de datos con SQL y Python.",
        "ml-2": "応募資格：機械学習の経験があること。Pythonを使用した開発経験。",
        "swe-2": "This job requires familiarity with Linux.",
        "swe-3": "What we offer\nFree software testing tools and Java training.",
        "swe-4": "",
        "swe-closed": "Required qualifications\nDocker and Linux experience.",
        "other": "Required skills\nSQL and Excel.",
    }
    family = [
        ("swe-1", "CS"), ("data-1", "Data"), ("ml-1", "AI/ML"), ("data-2", "Data"),
        ("ml-2", "AI/ML"), ("swe-2", "CS"), ("swe-3", "CS"), ("swe-4", "CS"),
        ("swe-5", "CS"), ("other", "Other"),
    ]
    feed = {"postings": [posting(pid, label) for pid, label in family]}
    descriptions = {pid: description(pid, text) for pid, text in texts.items()}
    descriptions["swe-2"]["sha256"] = "0" * 64
    return feed, descriptions


def test_publisher_family_labels():
    assert FAMILIES == {
        "swe": role("Software Engineering Intern"),
        "data": role("Data Analytics Intern"),
        "ai_ml": role("Machine Learning Intern"),
    }
    assert [len(skills) for skills in VOCABULARIES.values()] == [12, 10, 10]


def test_counts_and_exact_quotes(qualifications):
    feed, descriptions = qualifications
    result = build_index(feed, descriptions)
    reports = result["families"]
    swe = reports["swe"]
    assert [swe[k] for k in ("active", "analyzed", "missing", "unreadable", "non_english")] == [5, 2, 1, 2, 0]
    assert [swe[k] for k in ("employers", "employer_concentration", "coverage", "limited")] == [1, 1.0, 0.4, True]
    assert [reports[family]["non_english"] for family in ("data", "ai_ml")] == [1, 1]

    def counts(family, skill):
        entry = next(row for row in reports[family]["skills"] if row["skill"] == skill)
        return tuple(entry[k] for k in ("core", "preferred", "alternative", "core_rate"))

    assert counts("swe", "python") == (1, 0, 1, 0.5)
    assert counts("swe", "java") == (0, 0, 1, 0.0)
    assert counts("swe", "cpp") == (0, 0, 1, 0.0)
    assert counts("swe", "javascript") == (1, 0, 0, 0.5)
    assert counts("swe", "rest_api") == (1, 0, 0, 0.5)
    assert counts("swe", "testing") == (1, 0, 0, 0.5)
    assert counts("swe", "docker") == (0, 1, 0, 0.0)
    assert counts("swe", "react") == (0, 1, 0, 0.0)
    assert counts("swe", "git") == (1, 0, 0, 0.5)
    assert counts("swe", "linux") == (0, 1, 0, 0.0)
    assert counts("swe", "typescript") == (0, 0, 1, 0.0)
    assert counts("swe", "sql") == (0, 0, 0, 0.0)
    assert counts("data", "r") == counts("data", "tableau") == (1, 0, 0, 1.0)
    assert counts("data", "excel") == counts("data", "power_bi") == (0, 1, 0, 0.0)
    assert counts("data", "spark") == (0, 0, 0, 0.0)
    assert counts("ai_ml", "pytorch") == counts("ai_ml", "tensorflow") == counts("ai_ml", "jax") == (0, 0, 1, 0.0)
    assert counts("ai_ml", "scikit_learn") == (1, 0, 0, 1.0)
    assert counts("ai_ml", "huggingface") == (0, 1, 0, 0.0)
    assert set(result["requirements"]) == {"swe-1", "data-1", "ml-1"}

    choice = [ev for ev in result["requirements"]["swe-1"] if ev["alternative"]]
    assert len({ev["group_id"] for ev in choice}) == 2
    assert {ev["quote"] for ev in choice} == {
        "Some experience with Python,\nJava, or C++.",
        "Go or TypeScript is required.",
    }
    assert {ev["kind"] for ev in choice} == {"core"}
    assert "swe-1" not in result["review"]

    examples = [ev for family in reports.values() for skill in family["skills"] for ev in skill["examples"]]
    evidence = examples + [ev for rows in result["requirements"].values() for ev in rows]
    for entry in evidence:
        source = descriptions[entry["posting_id"]]
        assert entry["quote"] in source["text"]
        assert entry["description_sha256"] == source["sha256"]
    for posting_id, rows in result["review"].items():
        assert all(row["quote"] in descriptions[posting_id]["text"] for row in rows)


def test_independent_clauses_and_repeated_choices():
    text = (
        "Technical skills and experience — Python 3, Java, or C++ and familiarity with Git.\n"
        "Experience with Python/Java.\n"
        "Experience with CI/CD and Docker.\n"
        "Experience with Linux but no previous Python experience is required.\n"
        "Minimum qualifications: Experience with drug testing and automated testing."
    )
    result = build_index(
        {"postings": [posting("example", "CS")]},
        {"example": description("example", text)},
    )
    evidence = result["requirements"]["example"]
    assert all(entry["quote"] in text for entry in evidence)
    assert {ev["skill"] for ev in evidence if not ev["alternative"]} == {"git", "docker", "linux", "testing"}
    choices = [ev for ev in evidence if ev["skill"] == "python"]
    assert len(choices) == 2
    assert len({ev["group_id"] for ev in choices}) == 2
    skill = next(entry for entry in result["families"]["swe"]["skills"] if entry["skill"] == "python")
    assert skill["alternative"] == 1


def _data_index(text):
    return build_index(
        {"postings": [posting("example", "Data")]},
        {"example": description("example", text)},
    )


@pytest.mark.parametrize("quote", [
    "Experience with SQL is helpful to have.",
    "Experience with SQL is nice to have (optional).",
    "Bonus if you have experience with SQL.",
    "Experience with SQL is preferred (not required).",
    "Experience with SQL is preferred, but not required.",
])
def test_inline_optional_cues_override_core_scope(quote):
    text = f"Qualifications\n{quote}"
    result = _data_index(text)
    evidence = result["requirements"]["example"]
    assert [(row["skill"], row["kind"], row["quote"]) for row in evidence] == [
        ("sql", "preferred", quote),
    ]
    assert evidence[0]["quote"] in text


def test_inline_optional_cue_only_changes_its_own_clause():
    text = "Qualifications\nExperience with Python and helpful to have SQL."
    result = _data_index(text)
    assert [(row["skill"], row["kind"], row["quote"]) for row in result["requirements"]["example"]] == [
        ("python", "core", "Experience with Python"),
        ("sql", "preferred", "helpful to have SQL."),
    ]


@pytest.mark.parametrize("heading", [
    "Helpful to have",
    "Nice to have (optional)",
    "Bonus if you have",
    "Preferred (not required)",
])
def test_optional_heading_resets_core_scope(heading):
    text = f"Minimum Qualifications\n- Excel\n{heading}\n- Experience with SQL."
    result = _data_index(text)
    evidence = result["requirements"]["example"]
    assert [(row["skill"], row["kind"], row["quote"]) for row in evidence] == [
        ("excel", "core", "Excel"),
        ("sql", "preferred", "Experience with SQL."),
    ]
    assert evidence[1]["heading"] == heading
    assert all(row["quote"] in text for row in evidence)


@pytest.mark.parametrize("negated", ["No SQL required.", "No SQL, Python, or Excel required."])
def test_no_skill_required_does_not_create_evidence(negated):
    text = f"Minimum Qualifications\n{negated} Experience with Tableau."
    result = _data_index(text)
    assert [(row["skill"], row["kind"], row["quote"]) for row in result["requirements"]["example"]] == [
        ("tableau", "core", "Experience with Tableau."),
    ]


@pytest.mark.parametrize("heading", ["What You'll Be Doing", "What You Will Be Doing", "Day-to-day"])
def test_duty_heading_resets_core_scope(heading):
    text = f"Minimum Qualifications\nSQL\n{heading}\nOur interns build data dashboards with Tableau.\nPython"
    result = _data_index(text)
    assert [(row["skill"], row["kind"], row["quote"]) for row in result["requirements"]["example"]] == [
        ("sql", "core", "SQL"),
    ]


def test_duty_subject_under_qualifications_is_not_a_prerequisite():
    text = "Minimum Qualifications\nExperience with SQL. Our interns build data dashboards with Tableau."
    result = _data_index(text)
    assert [(row["skill"], row["quote"]) for row in result["requirements"]["example"]] == [
        ("sql", "Experience with SQL."),
    ]


def test_unrecognized_markdown_section_requires_affirmative_qualification():
    text = "Minimum Qualifications\nSQL\n## Inside the program\nTableau\nExperience with Python."
    result = _data_index(text)
    assert [(row["skill"], row["quote"]) for row in result["requirements"]["example"]] == [
        ("sql", "SQL"),
        ("python", "Experience with Python."),
    ]


@pytest.mark.parametrize("quote", [
    "Experience in at least one of Python, SQL, and Excel.",
    "Experience with one of the following: Python, SQL, or Excel.",
    "Experience with one of the following:\n  - Python\n  - SQL\n  - Excel",
])
def test_explicit_choice_counts_as_one_group(quote):
    text = f"Qualifications\n{quote}\nProficiency in Tableau."
    result = _data_index(text)
    evidence = result["requirements"]["example"]
    choices = [row for row in evidence if row["alternative"]]
    assert [row["skill"] for row in choices] == ["python", "sql", "excel"]
    assert len({row["group_id"] for row in choices}) == 1
    assert all(row["quote"] == quote and row["quote"] in text for row in choices)
    assert [(row["skill"], row["kind"], row["quote"]) for row in evidence if not row["alternative"]] == [
        ("tableau", "core", "Proficiency in Tableau."),
    ]
    assert not result["review"]


def test_choice_keeps_requirements_before_and_after_the_list():
    text = "Qualifications\nExperience with Tableau and at least one of Python, SQL, or Excel, plus Power BI."
    result = _data_index(text)
    evidence = result["requirements"]["example"]
    assert [(row["skill"], row["quote"]) for row in evidence if not row["alternative"]] == [
        ("tableau", "Experience with Tableau"),
        ("power_bi", "Power BI."),
    ]
    assert [row["skill"] for row in evidence if row["alternative"]] == ["python", "sql", "excel"]
    assert all(row["quote"] in text for row in evidence)


@pytest.mark.parametrize(("quote", "expected"), [
    ("Experience with at least one cloud provider (AWS, GCP, Azure, etc.)", ["aws", "gcp", "azure"]),
    ("Experience with at least one unmapped tool (Podman, Nomad, etc.)", []),
    ("Fluency in one or more programming languages (Java, Go, C++)", ["java", "go", "cpp"]),
    ("Knowledge of any modern frontend framework (React, Vue, or Svelte)", ["react"]),
    ("Proficiency in a scripting language such as Python, Ruby, or Bash", ["python", "bash"]),
    ("Experience with a container tool (Docker, Podman, etc.)", ["docker"]),
    ("Experience with a programming language (Java, Python or similar)", ["java", "python"]),
    ("Proficiency in a scripting language such as Python, Ruby, and the like", ["python"]),
])
def test_counted_examples_form_one_alternative_group(quote, expected):
    text = f"Qualifications\n- {quote}"
    result = build_index(
        {"postings": [posting("example", "CS")]},
        {"example": description("example", text)},
    )
    evidence = result["requirements"].get("example", [])
    assert [row["skill"] for row in evidence] == expected
    assert all(row["alternative"] and row["quote"] == quote and row["quote"] in text for row in evidence)
    assert len({row["group_id"] for row in evidence}) == bool(expected)
    assert not result["review"]
    for row in result["families"]["swe"]["skills"]:
        assert row["core"] == 0
        assert row["alternative"] == (row["skill"] in expected)


@pytest.mark.parametrize(("quote", "expected"), [
    ("Strong skills in Python (pandas, NumPy)", ["python", "pandas"]),
    ("Experience with SQL (PostgreSQL or MySQL)", ["sql"]),
    ("Experience with a strong foundation in Python (pandas, NumPy)", ["python", "pandas"]),
])
def test_skill_with_parenthetical_refinement_stays_core(quote, expected):
    text = f"Qualifications\n- {quote}"
    result = _data_index(text)
    evidence = result["requirements"].get("example", [])
    assert [(row["skill"], row["kind"], row["alternative"], row["quote"]) for row in evidence] == [
        (skill, "core", False, quote) for skill in expected
    ]
    assert all(row["quote"] in text for row in evidence)
    assert not result["review"]


@pytest.mark.parametrize("quote", [
    "Experience in at least one of Python, SQL, and SAS.",
    "Experience in at least one of SQL and Tableau, or Excel.",
    "Experience in at least one of SQL or Tableau and Excel.",
    "Experience with one of the following: SAS or Stata.",
])
def test_unmapped_or_ambiguous_explicit_choice_requires_review(quote):
    text = f"Qualifications\n{quote}"
    result = _data_index(text)
    assert not result["requirements"]
    assert [row["quote"] for row in result["review"]["example"]] == [quote]
    assert result["review"]["example"][0]["quote"] in text


def test_r_needs_language_or_qualification_context():
    text = (
        "Qualifications\n"
        "R. Doe is the hiring manager.\n"
        "R is the name of our team.\n"
        "Team R produces research.\n"
        "Our R&D team is responsible for unit testing.\n"
        "Use R to build dashboards.\n"
        "Working knowledge of R is required."
    )
    result = build_index(
        {"postings": [posting("example", "Data")]},
        {"example": description("example", text)},
    )
    assert [(ev["skill"], ev["quote"]) for ev in result["requirements"]["example"]] == [
        ("r", "Working knowledge of R is required.")
    ]


@pytest.mark.parametrize(
    ("analyzed", "employers", "limited"),
    [(20, 5, False), (19, 5, True), (20, 4, True)],
)
def test_coverage_floor_is_independent_per_family(analyzed, employers, limited):
    feed = {"postings": [
        posting(f"swe-{i}", "CS", f"Company {i % employers}") for i in range(50)
    ] + [
        posting(f"data-{i}", "Data", f"Company {i % employers}") for i in range(20)
    ]}
    descriptions = {
        p["id"]: description(p["id"], "Qualifications\nExperience with Python.")
        for p in feed["postings"][:analyzed] + feed["postings"][50:]
    }
    reports = build_index(feed, descriptions)["families"]
    assert reports["swe"]["analyzed"] == analyzed
    assert reports["swe"]["employers"] == employers
    assert reports["swe"]["limited"] is limited
    assert reports["data"]["limited"] is (employers < 5)
    assert reports["ai_ml"]["limited"] is True


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///tmp/hidden", "//example.com",
                                "http://[broken", "https://name@example.com", "https://exa\nmple.com"])
def test_unsafe_urls_not_displayed(url):
    assert safe_url(url) == ""
    feed = {"postings": [posting("one", "CS", url=url)]}
    records = {"one": description("one", "Qualifications\nPython is required.")}
    assert build_index(feed, records)["requirements"]["one"][0]["url"] == ""


def test_evidenced_skills_uses_existing_vocabulary_and_aliases():
    claim = (
        "In Spring 2026 I cleaned a 40,000-row city bike dataset in pandas "
        "and built a Tableau dashboard of weekday ridership for my stats class."
    )
    assert evidenced_skills([claim]) == {"pandas", "tableau"}
    assert "statistics" not in evidenced_skills([claim])
    assert evidenced_skills([
        "Built a C++ parser with unit tests and a scikit-learn classifier.",
        "Completed drug testing compliance training.",
    ]) == {"cpp", "testing", "scikit_learn"}


def test_claim_evidence_requires_affirmative_applicant_use():
    assert evidenced_skills([
        "I have never used Python.",
        "My colleague wrote the Java service.",
        "I plan to learn Docker.",
        "Built a dashboard without SQL or Excel.",
        "I never wrote C++ but deployed a service on Kubernetes.",
        "I implemented a REST API, but did not use AWS.",
    ]) == {"kubernetes", "rest_api"}


def test_assertion_scope_preserves_neighbors_and_source_quotes():
    text = (
        "Qualifications\n"
        "Experience with Python (SQL is preferred), but Java is not required.\n"
        "You'll use Tableau and learn Spark. Git is required.\n"
        "Experience with Docker, such as deployments on Kubernetes, is required.\n"
        "Familiarity with Linux, preferably with experience in Bash.\n"
        "You will need TypeScript and you'll work with React.\n"
        "Knowledge of Power BI rather than Excel, and proficiency in C++."
    )
    result = _data_index(text)
    evidence = result["requirements"]["example"]
    assert {(row["skill"], row["kind"]) for row in evidence} == {
        ("python", "core"), ("sql", "preferred"), ("git", "core"),
        ("docker", "core"), ("linux", "core"), ("bash", "preferred"), ("typescript", "core"),
        ("power_bi", "core"), ("cpp", "core"),
    }
    assert all(row["quote"] in text for row in evidence)


def test_assertion_labels_examples_separately_from_required_options():
    from internharness.agent.demand import SHARED_SKILLS
    from internharness.agent.requirement_scope import classify_mentions

    clauses = [
        ("Python experience.", "required", ["required"]),
        ("Python is an asset.", "required", ["optional"]),
        ("Python is not needed.", "required", ["negated"]),
        ("You'll work with Python.", "required", ["duty"]),
        ("Experience with Python (e.g., pandas).", "required", ["required", "example"]),
        ("Our preferred lunch is Java coffee.", "other", ["other"]),
    ]
    for clause, section, expected in clauses:
        labels = classify_mentions(clause, list(SHARED_SKILLS.finditer(clause)), section)
        assert [label for _, label in labels] == expected
