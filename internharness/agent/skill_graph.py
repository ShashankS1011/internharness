"""Curated skill coverage rules for confirmed applicant evidence."""

from collections import defaultdict, deque
from fractions import Fraction

from .demand import ALL_SKILLS

# Direction matters. A specific tool can demonstrate a broader skill or its
# underlying language. The broader skill cannot establish use of that tool.
IMPLIES = (
    ("aws", "cloud"),
    ("azure", "cloud"),
    ("dbt", "data_pipelines"),
    ("deep_learning", "machine_learning"),
    ("gcp", "cloud"),
    ("linux", "operating_systems"),
    ("pandas", "data_analysis"),
    ("pandas", "python"),
    ("power_bi", "data_visualization"),
    ("pytorch", "deep_learning"),
    ("react", "javascript"),
    ("scikit_learn", "machine_learning"),
    ("scikit_learn", "python"),
    ("tableau", "data_visualization"),
    ("tensorflow", "deep_learning"),
    ("typescript", "javascript"),
)

# Skills here offer transferable experience. Store each symmetric edge once.
RELATED = (
    ("aws", "azure"),
    ("aws", "gcp"),
    ("azure", "gcp"),
    ("c", "cpp"),
    ("cpp", "rust"),
    ("csharp", "java"),
    ("javascript", "typescript"),
    ("jax", "pytorch"),
    ("jax", "tensorflow"),
    ("power_bi", "tableau"),
    ("pytorch", "tensorflow"),
)
RELATED_CREDIT = Fraction(1, 2)


def _adjacency(edges, *, symmetric=False):
    neighbors = defaultdict(list)
    for source, target in edges:
        neighbors[source].append(target)
        if symmetric:
            neighbors[target].append(source)
    return {skill: tuple(sorted(targets)) for skill, targets in neighbors.items()}


_IMPLIED = _adjacency(IMPLIES)
_RELATED = _adjacency(RELATED, symmetric=True)


def skill_coverage(skills):
    """Map each covered skill to (credit, method, demonstrated source skill)."""
    sources = sorted(ALL_SKILLS.intersection(skills))
    coverage = {skill: (1, "direct", skill) for skill in sources}
    frontier = deque(sources)
    while frontier:
        skill = frontier.popleft()
        _, _, source = coverage[skill]
        for target in _IMPLIED.get(skill, ()):
            if target not in coverage:
                coverage[target] = (1, "implied", source)
                frontier.append(target)

    # Begin related coverage directly from applicant evidence. Each edge gives
    # half credit once, even if several demonstrated skills reach the target.
    for source in sources:
        for target in _RELATED.get(source, ()):
            coverage.setdefault(target, (RELATED_CREDIT, "related", source))
    return coverage
