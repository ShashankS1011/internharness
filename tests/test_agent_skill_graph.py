from fractions import Fraction

from internharness.agent.demand import ALL_SKILLS
from internharness.agent.skill_graph import IMPLIES, RELATED, skill_coverage


def test_graph_edges_use_canonical_ids_and_are_unique():
    assert 0 < len(IMPLIES) + len(RELATED) <= 80
    for edges, key in ((IMPLIES, tuple), (RELATED, frozenset)):
        assert all(a != b and a in ALL_SKILLS and b in ALL_SKILLS for a, b in edges)
        assert len(edges) == len({key(edge) for edge in edges})


def test_full_credit_retains_confirmed_source_through_implication_chain():
    covered = skill_coverage(["pytorch", "pandas", "react", "unrecognized"])
    assert covered["pytorch"] == (1, "direct", "pytorch")
    assert covered["deep_learning"] == (1, "implied", "pytorch")
    assert covered["machine_learning"] == (1, "implied", "pytorch")
    assert covered["data_analysis"] == (1, "implied", "pandas")
    assert covered["python"] == (1, "implied", "pandas")
    assert covered["javascript"] == (1, "implied", "react")
    assert "unrecognized" not in covered
    assert "pytorch" not in skill_coverage(["deep_learning"])


def test_partial_credit_is_symmetric_and_stops_after_one_edge():
    half = Fraction(1, 2)
    assert skill_coverage(["jax"])["pytorch"] == (half, "related", "jax")
    assert skill_coverage(["pytorch"])["jax"] == (half, "related", "pytorch")
    assert "deep_learning" not in skill_coverage(["jax"])
    assert "rust" not in skill_coverage(["c"])
    assert "typescript" not in skill_coverage(["react"])


def test_direct_then_implied_then_related_credit_and_stable_sources():
    half = Fraction(1, 2)
    covered = skill_coverage(["pytorch", "tensorflow", "aws", "gcp", "javascript", "typescript"])
    assert covered["javascript"] == (1, "direct", "javascript")
    assert covered["tensorflow"] == (1, "direct", "tensorflow")
    assert covered["deep_learning"] == (1, "implied", "pytorch")
    assert covered["jax"] == (half, "related", "pytorch")
    assert covered["cloud"] == (1, "implied", "aws")
    assert covered["azure"] == (half, "related", "aws")
    assert skill_coverage(["typescript"])["javascript"] == (1, "implied", "typescript")
    assert skill_coverage(["gcp", "aws"]) == skill_coverage(["aws", "gcp"])
