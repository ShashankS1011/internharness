import pytest

from internharness.classifiers import (
    SITE_CATEGORIES,
    classify_geography,
    geography,
    site_category,
    term_values,
)


@pytest.mark.parametrize(("location", "result"), [
    # Existing disambiguation cases
    ("Dublin, OH / Hybrid", "US"),
    ("Paris, TX (Onsite)", "US"),
    ("Manchester, NH 03101", "US"),
    ("London, ON / Hybrid", "Non-US"),
    ("Toronto, CA", "Non-US"),
    ("Dublin, Ireland; Dublin, OH", "Mixed"),
    ("Paris, TX / Paris, France", "Mixed"),
    # US formats from live boards
    ("Torrance CA; Brighton MI", "US"),
    ("OH-Delta", "US"),
    ("WI-Milwaukee", "US"),
    ("Kalamazoo - Kilgore Road", "US"),
    ("Scotts Valley", "US"),
    ("US-CA-Santa Clara", "US"),
    ("Chicago; IL; us", "US"),
    ("Livermore; CA; us", "US"),
    ("Brea; California; United States", "US"),
    ("Remote - US", "US"),
    ("United States", "US"),
    ("USA", "US"),
    ("Washington, D.C.", "US"),
    ("La Crosse, Wisconsin", "US"),
    ("Albuquerque, New Mexico", "US"),
    ("US, New Mexico, Albuquerque", "US"),
    ("Vancouver, Washington, United States of America", "US"),
    ("New Berlin, Wisconsin, United States of America", "US"),
    ("Bridgewater, New Jersey, United States", "US"),
    ("USA - New York - Malta", "US"),
    ("Lebanon, OH", "US"),
    ("US.CO.Denver", "US"),
    ("VA, Portsmouth", "US"),
    ("Ontario, CA", "US"),
    ("McLean, Virginia", "US"),
    ("Remote-MO", "US"),
    # Foreign locations
    ("Bangkok", "Non-US"),
    ("Bangkok, Thailand", "Non-US"),
    ("Espoo", "Non-US"),
    ("Jena", "Non-US"),
    ("Medellin, Antioquia, Colombia", "Non-US"),
    ("Kuala Lumpur", "Non-US"),
    ("Penang", "Non-US"),
    ("Toulouse Area", "Non-US"),
    ("Brampton, Ontario, CA", "Non-US"),
    ("Costa Rica, San Jose", "Non-US"),
    ("CA-ON - Toronto - TOR", "Non-US"),
    ("CA-NS-HALIFAX-PLANT 41", "Non-US"),
    ("IN-KA-BENGALURU-NORTHGATE", "Non-US"),
    ("IN - Bangalore, India", "Non-US"),
    ("DE - Frankfurt, Germany", "Non-US"),
    ("DE-Berlin-Trion Building", "Non-US"),
    ("NLE-Apodaca", "Non-US"),
    ("Hemaraj Eastern Seaboard Industrial Estate; RAYONG; th", "Non-US"),
    ("Sparwood, BC; Elkford, BC", "Non-US"),
    ("Paris", "Non-US"),
    ("Amsterdam", "Non-US"),
    ("CH - Adliswil", "Non-US"),
    ("IT-FI-FLORENCE-VIA FELICE MATTEUCCI 2", "Non-US"),
    # Mixed US + foreign
    ("Berlin; New York; London", "Mixed"),
    ("Toronto, ON; Pittsburgh, PA; San Francisco, CA", "Mixed"),
    ("Sunnyvale, California; San Francisco, CA; Bengaluru, India", "Mixed"),
    ("London, NYC", "Mixed"),
    # Unknown (never guess)
    ("Remote", "Unknown"),
    ("2 Locations", "Unknown"),
    ("11 Locations", "Unknown"),
    ("", "Unknown"),
    ("Headquarters", "Unknown"),
    ("Newton Office", "Unknown"),
])
def test_geography_classification(location, result):
    assert geography([location]) == result


def test_explicit_country_still_applies_to_city_with_state_suffix():
    assert geography(["Paris, TX"], country="FR") == "Non-US"
    assert geography(["2 Locations"], country="US") == "US"


def test_classify_geography_extracts_us_locations_and_states():
    res = classify_geography(["Toronto, ON; Pittsburgh, PA; San Francisco, CA"])
    assert res.flag == "Mixed"
    assert res.us_locations == ("Pittsburgh, PA", "San Francisco, CA")
    assert res.states == ("CA", "PA")

    dc = classify_geography(["Washington, District of Columbia, United States of America"])
    assert dc.flag == "US"
    assert dc.states == ("DC",)

    multi = classify_geography(["Torrance CA; Brighton MI"])
    assert multi.flag == "US"
    assert multi.states == ("CA", "MI")


@pytest.mark.parametrize(("title", "role_family", "expected"), [
    # In-scope across all 7 categories
    ("Software Engineering Intern", "CS", "Software"),
    ("Backend Developer Intern", "Other", "Software"),
    ("QA Automation Intern", "Other", "Software"),
    ("Software Engineering Intern - HR Platform", "CS", "Software"),
    ("Manufacturing Software Engineering Intern", "CS", "Software"),
    ("Data Science Intern", "Data", "Data"),
    ("Data Analyst Intern", "Data", "Data"),
    ("Business Intelligence Intern", "Data", "Data"),
    ("Machine Learning Engineer Intern", "AI/ML", "AI/ML"),
    ("AI Research Intern (PhD)", "AI/ML", "AI/ML"),
    ("Computer Vision Intern", "AI/ML", "AI/ML"),
    ("Product Management Intern", "PM-tech", "Product"),
    ("Technical Program Manager Intern", "PM-tech", "Product"),
    ("Product Design Intern", "Other", "Product"),
    ("UX Research Intern", "Other", "Product"),
    ("Quantitative Researcher Intern", "Quant", "Quant"),
    ("Quantitative Developer Intern", "Quant", "Quant"),
    ("IT Intern", "CS", "IT & Security"),
    ("IT Service Desk Intern", "Other", "IT & Security"),
    ("Cybersecurity Intern", "CS", "IT & Security"),
    ("Cloud Infrastructure Intern", "CS", "IT & Security"),
    ("DevOps Engineer Intern", "CS", "IT & Security"),
    ("Site Reliability Engineering Intern", "CS", "IT & Security"),
    ("Network Engineer Intern", "Other", "IT & Security"),
    ("Embedded Software Engineer Intern", "CS", "Hardware & Embedded"),
    ("Firmware Engineering Intern", "CS", "Hardware & Embedded"),
    ("Electrical Engineering Intern", "Other", "Hardware & Embedded"),
    ("Hardware Engineering Intern", "Other", "Hardware & Embedded"),
    ("Robotics Engineering Intern", "Other", "Hardware & Embedded"),
    ("Design Verification Engineer Intern", "Other", "Hardware & Embedded"),
    ("Test Engineer Intern", "Other", "Hardware & Embedded"),
    # Out-of-scope roles
    ("Marketing Intern", "Other", None),
    ("Digital & AI Marketing Intern | US", "AI/ML", None),
    ("Product Marketing Intern - AI & Automation", "AI/ML", None),
    ("Marketing Intern – Lead Generation", "AI/ML", None),
    ("Summer Intern - Marketing, Global Software Solutions (GSS)", "CS", None),
    ("Human Resources Intern", "Other", None),
    ("Spring 2027: HR Operations & AI Intern", "AI/ML", None),
    ("Finance & Strategy Intern", "Other", None),
    ("Finance & AI Automation Intern", "AI/ML", None),
    ("Sales Intern", "Other", None),
    ("Technical Sales Intern - Controls", "Other", None),
    ("Sales Cyber Security Intern", "CS", None),
    ("Supply Chain Intern", "Other", None),
    ("Intern - Front-End Materials Procurement Operations", "CS", None),
    ("Pharmacy Intern", "Other", None),
    ("Retail Store Operations Intern", "Other", None),
    ("Mechanical Engineering Intern", "Other", None),
    ("Civil Engineering Intern", "Other", None),
    ("Chemical Engineering Intern", "Other", None),
    ("Manufacturing Engineering Intern", "Other", None),
    ("Legal AI Enablement Intern", "AI/ML", None),
    ("Engineering Intern", "Other", None),
])
def test_site_category_table(title, role_family, expected):
    result = site_category(title, role_family)
    assert result == expected
    if result is not None:
        assert result in SITE_CATEGORIES


@pytest.mark.parametrize(("title", "expected"), [
    # Tech roles a hand audit of hidden postings found missing.
    ("Algorithm Engineering Intern", "AI/ML"),
    ("Research Engineer Intern - Environments, Data and Post-Training", "AI/ML"),
    ("Research Internship — RL", "AI/ML"),
    ("Blizzard 2027 Summer Internships - Applied Science (PhD)", "AI/ML"),
    ("Technology Intern - Summer 2027", "IT & Security"),
    ("Intern - Technology, AMAIS", "IT & Security"),
    ("University, Digital Transformation Analyst - Spring Intern", "IT & Security"),
    ("Intern, Network Technician (On-Site - La Crosse, WI)", "IT & Security"),
    ("PhD Research Intern, Networking - 2027", "IT & Security"),
    ("IT Contact Support Intern, Pensacola, Florida - Onsite Opportunity", "IT & Security"),
    ("Autonomy Intern - Summer 2027", "Hardware & Embedded"),
    ("Camera Systems Engineering Intern - Summer 2027", "Hardware & Embedded"),
    ("Systems Engineering Intern (Commercial) (Summer)", "Hardware & Embedded"),
    ("Electrical Components Engineer Intern (Summer 2027) (Onsite)", "Hardware & Embedded"),
    ("Power Electronics Intern (Winter 2027)", "Hardware & Embedded"),
    ("Instrumentation & Controls Engineer Intern or Co-Op (Summer 2027)", "Hardware & Embedded"),
    ("Chip Architecture Intern – Summer 2027", "Hardware & Embedded"),
    ("DFT Engineering Intern", "Hardware & Embedded"),
    ("AMS CAD Engineer Intern", "Hardware & Embedded"),
    ("Space GNC Intern (Summer 2027)", "Hardware & Embedded"),
    ("Intern, RISC-V CPU (USA)", "Hardware & Embedded"),
    ("System Test Intern (Summer 2027)", "Hardware & Embedded"),
    ("Robotics Intern, Human-Machine Interaction Research", "Hardware & Embedded"),
    ("Extreme Programming Engineer Intern - Summer 2027", "Software"),
    ("Federal Work Study - Website Development Intern", "Software"),
    ("Summer 2027 Technical Project/Program Management Intern- Master's", "Product"),
    ("2027 Summer Internship - Data Management", "Data"),
    # Look-alikes that must stay hidden.
    ("Energy & Infrastructure Intern", None),
    ("Finance Reporting & Analytics Intern (Year-Round)", None),
    ("Radiology Tech Intern / Casual", None),
    ("2027 Buildings and Systems Engineering Summer Intern", None),
    ("Industrial & Systems Engineering Intern", None),
    ("Business Systems Analyst Intern", None),
    ("Inside Sales Engineer Intern", None),
    ("Design Engineering Intern - Networking Event with AECOM – Raleigh, NC", None),
    ("Networking Strategy and Execution Intern MBA", None),
])
def test_site_category_audit_cases(title, expected):
    assert site_category(title, "Other") == expected


@pytest.mark.parametrize(("location", "expected"), [
    ("Camp Hill PA, 17011, Center Street Building 2A", "US"),
    ("Plano TX 75024", "US"),
    ("The Woodlands", "US"),
    ("Bloomington-MN", "US"),
    ("Beth Israel Lahey Health", "Unknown"),
    ("Tbilisi, Georgia", "Non-US"),
    ("Atlanta, Georgia", "US"),
    ("Kuala Lumpur Malaysia", "Non-US"),
    ("Penang, Malaysia - Grande", "Non-US"),
    ("Munich-DE", "Non-US"),
    ("Lebanon, PA", "US"),
    ("Dublin, OH", "US"),
])
def test_geography_audit_cases(location, expected):
    assert geography([location]) == expected


@pytest.mark.parametrize(("title", "expected"), [
    ("Summer Software Engineer Intern 2027", ["summer 2027"]),
    ("Summer Internship 2027", ["summer 2027"]),
    ("Summer 2027 Software Engineer Intern", ["summer 2027"]),
    ("2027 Summer Software Engineer Intern", ["summer 2027"]),
    ("Fall 2026 Data Science Intern", ["fall 2026"]),
    ("Winter 2026 Product Management Intern", ["winter 2026"]),
    ("Fall/Winter 2026", ["fall 2026", "winter 2026"]),
    ("Fall/Winter Intern 2026", ["fall 2026", "winter 2026"]),
    ("Autumn 2026 Intern", ["fall 2026"]),
    ("Software Engineer Intern 2027", []),
    ("Summer Software Engineer Intern", []),
])
def test_term_values(title, expected):
    assert term_values(title) == expected


@pytest.mark.parametrize(("title", "expected"), [
    (
        "Summer intern program for students who will graduate from university in 2027",
        [],
    ),
    ("Summer intern, Fall 2027", ["fall 2027"]),
    ("Summer 2027 intern for the class of 2028", ["summer 2027"]),
])
def test_term_values_does_not_pair_a_season_with_a_distant_year(title, expected):
    assert term_values(title) == expected
