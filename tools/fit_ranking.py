"""Fit and cross-validate the conditional Bradley–Terry ranker on development pairs.

From the repository, run PYTHONPATH=. python tools/fit_ranking.py SNAPSHOT_ROOT DATA_DIR.
"""

import argparse
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from internharness.agent.demand import evidenced_skills
from internharness.agent.matching import (
    Candidate,
    hand_rank_key,
    model_rank_key,
    rank_candidates,
    rank_prefix,
    ranking_features,
)
from internharness.agent.rank_model import FEATURE_NAMES
from internharness.agent.snapshot import active_snapshot

L2 = 0.05
FOLD_COUNT = 5
DATASETS = (
    ("dev", "dev", ("gemini",)),
    ("dev2", "dev", ("gemini",)),
    ("t1", "t1", ("gemini", "codex")),
)
TARGET = {"A": 1.0, "B": 0.0, "tie": 0.5}


@dataclass(frozen=True)
class Pair:
    dataset: str
    group: str
    a: Candidate
    b: Candidate
    picks: dict[str, str]
    delta: tuple[float, ...]
    fixed_prefix: bool


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _indexed_records(path):
    rows = read_json(path)
    by_id = {row["pair_id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError(f"{path}: duplicate pair IDs")
    return by_id


def _student_candidates(snapshot, student, family):
    stories = [{
        "status": "confirmed",
        "level": "demonstrated",
        "skill_ids": sorted(evidenced_skills([claim])),
        "claims": [{"claim_id": f"c{i}", "text": claim}],
    } for i, claim in enumerate(student["claims"])]
    rows = rank_candidates(snapshot, student["profile"], stories, family=family, days=3650)
    return {row.item["posting_id"]: row for row in rows}


def observations(snapshot, data):
    pairs = []
    candidates = {}
    group_names = {}
    student_slices = defaultdict(set)
    seen_pairs = set()
    posting_groups = defaultdict(set)
    files_for_group = defaultdict(set)
    for dataset, students_name, judges in DATASETS:
        students = read_json(data / f"students_{students_name}.json")
        rows = _indexed_records(data / f"pairs_{dataset}.json")
        labels = {
            judge: _indexed_records(data / f"labels_{dataset}_{judge}.json") for judge in judges
        }
        if any(rows.keys() != votes.keys() for votes in labels.values()):
            raise ValueError(f"{dataset}: pair and label IDs differ")
        for pair_id, record in rows.items():
            family = record["family"]
            student_slices[dataset, family].add(record["student"])
            student = students[family]
            identity = json.dumps(student, sort_keys=True)
            group = group_names.setdefault(identity, f"{students_name}/{family}")
            files_for_group[group].add(dataset)
            if group not in candidates:
                candidates[group] = _student_candidates(snapshot, student, family)
            ids = tuple(record[side]["posting_id"] for side in "AB")
            unordered_pair = frozenset(ids)
            if len(unordered_pair) != 2 or unordered_pair in seen_pairs:
                raise ValueError(f"{dataset}/{pair_id}: self-pair or repeated posting pair")
            seen_pairs.add(unordered_pair)
            for posting_id in ids:
                posting_groups[posting_id].add(group)
            try:
                a, b = (candidates[group][posting_id] for posting_id in ids)
            except KeyError as exc:
                raise ValueError(f"{dataset}/{pair_id}: posting unavailable in the runtime queue: {exc}") from exc
            picks = {judge: labels[judge][pair_id]["pick"] for judge in judges}
            if set(picks.values()) - TARGET.keys():
                raise ValueError(f"{dataset}/{pair_id}: invalid judge pick")

            fixed_prefix = rank_prefix(a) != rank_prefix(b)
            # The fixed comparison has constant likelihood, so its gradient is zero.
            delta = (0.0,) * len(FEATURE_NAMES) if fixed_prefix else tuple(
                x - y for x, y in zip(ranking_features(a), ranking_features(b), strict=True)
            )
            pairs.append(Pair(dataset, group, a, b, picks, delta, fixed_prefix))
    if any(len(summaries) != 1 for summaries in student_slices.values()):
        raise ValueError("Expected one student per pair-file family slice.")

    print("Profiles: " + ", ".join(
        f"{group} ({'+'.join(sorted(files))})" for group, files in sorted(files_for_group.items())
    ))
    overlap = sum(len(groups) > 1 for groups in posting_groups.values())
    print(f"{len(pairs)} unique pairs, {len(posting_groups)} posting IDs, {overlap} IDs shared across groups.")
    return pairs


def _probability(logit):
    tail = math.exp(-abs(logit))
    return 1 / (1 + tail) if logit >= 0 else tail / (1 + tail)


def fit(pairs):
    """Minimize mean cross-entropy plus L2/2 times squared coefficients."""
    votes = [(pair.delta, TARGET[pick]) for pair in pairs for pick in pair.picks.values()]
    n = len(votes)
    # The trace bounds the Hessian's largest eigenvalue, giving a fixed safe step.
    step = 1 / (L2 + sum(sum(value * value for value in row) for row, _ in votes) / (4 * n))
    weights = [0.0] * len(FEATURE_NAMES)
    for _ in range(20_000):
        gradient = [L2 * weight for weight in weights]
        for row, target in votes:
            logit = sum(weight * feature for weight, feature in zip(weights, row, strict=True))
            error = (_probability(logit) - target) / n
            for i, feature in enumerate(row):
                gradient[i] += error * feature
        if max(map(abs, gradient)) < 1e-9:
            return tuple(weights)
        weights = [weight - step * component for weight, component in zip(weights, gradient, strict=True)]
    raise RuntimeError("Bradley–Terry fit failed to converge")


def validation_folds(pairs):
    """Keep profiles intact, then balance fold sizes by number of judge votes."""
    grouped = defaultdict(list)
    for pair in pairs:
        grouped[pair.group].append(pair)
    if len(grouped) < FOLD_COUNT:
        raise ValueError(f"Need at least {FOLD_COUNT} distinct student groups")
    counts = {group: sum(len(pair.picks) for pair in rows) for group, rows in grouped.items()}
    folds = [[] for _ in range(FOLD_COUNT)]
    sizes = [0] * FOLD_COUNT
    for group in sorted(grouped, key=lambda name: (-counts[name], name)):
        index = min(range(FOLD_COUNT), key=sizes.__getitem__)
        folds[index].extend(grouped[group])
        sizes[index] += counts[group]
    return folds


def _predict(pair, rank_key):
    return "A" if rank_key(pair.a) < rank_key(pair.b) else "B"


def _cv_predictions(pairs):
    predictions = []
    for index, fold in enumerate(validation_folds(pairs), 1):
        held_out = {pair.group for pair in fold}
        train = [pair for pair in pairs if pair.group not in held_out]
        weights = fit(train)
        predicted = [
            (pair, _predict(pair, hand_rank_key), _predict(pair, lambda row: model_rank_key(row, weights)))
            for pair in fold
        ]
        print(f"Fold {index}, {', '.join(sorted(held_out))}:")
        show_scores(predicted, detailed=False)
        predictions.extend(predicted)
    return predictions


def show_scores(predictions, *, detailed=True):
    counts = defaultdict(Counter)

    def record(bucket, gold, hand, learned):
        count = counts[bucket]
        count["votes"] += 1
        count["hand"] += gold == hand
        count["learned"] += gold == learned

    for pair, hand, learned in predictions:
        for judge, gold in pair.picks.items():
            if gold == "tie":
                continue
            record("Overall", gold, hand, learned)
            if detailed and not pair.fixed_prefix:
                record("Equal prefix only", gold, hand, learned)
            if detailed:
                record(f"{pair.dataset}/{judge}", gold, hand, learned)
        picks = set(pair.picks.values())
        if detailed and len(pair.picks) > 1 and len(picks) == 1 and "tie" not in picks:
            record(f"{pair.dataset}/consensus", next(iter(picks)), hand, learned)

    for bucket, count in counts.items():
        n = count["votes"]
        print(f"  {bucket}: hand {count['hand']}/{n} ({count['hand'] / n:.1%}), "
              f"learned {count['learned']}/{n} ({count['learned'] / n:.1%})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot_root", type=Path)
    parser.add_argument("data", type=Path, help="Directory containing the Round 2 development datasets")
    args = parser.parse_args()

    snapshot = active_snapshot(args.snapshot_root)
    if snapshot is None:
        parser.error("No active snapshot was found")
    pairs = observations(snapshot, args.data)
    votes = sum(len(pair.picks) for pair in pairs)
    ties = sum(pick == "tie" for pair in pairs for pick in pair.picks.values())
    fixed = sum(pair.fixed_prefix for pair in pairs)
    print(f"{votes} judge votes, including {ties} ties in fitting and {fixed} prefix-decided pairs.")
    print(f"L2 = {L2} on mean vote cross-entropy. Ties are fit with target 0.5 and omitted from agreement.")
    predictions = _cv_predictions(pairs)
    print("Out-of-fold agreement:")
    show_scores(predictions)
    print("All-data weights:")
    for name, value in zip(FEATURE_NAMES, fit(pairs), strict=True):
        print(f"    {value:.12g},  # {name}")


if __name__ == "__main__":
    main()
