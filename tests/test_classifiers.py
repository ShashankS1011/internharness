import pytest

from internharness.classifiers import (
    SITE_CATEGORIES,
    classify_geography,
    geography,
    site_category,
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
