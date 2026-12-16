"""Score internharness.tags rule tagger against human-adjudicated gold labels.

Splits gold rows into tuning (first half) and held-out (second half) by sorted id.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from internharness.tags import DEGREE_ORDER, MAX_EV_CHARS, tag_posting

DEFAULT_GOLD = ROOT.parent / "inputs" / "gold.jsonl"
DEFAULT_POOL = ROOT.parent / "inputs" / "gold_pool.jsonl"

GOLD_MIN_LEVEL = {
    "bachelor": "bachelors",
    "master": "masters",
    "phd": "phd",
}

FIELDS = ("citizenship", "sponsorship", "class_years", "degree", "term")


def map_gold_row(gold_row: dict) -> dict:
    """Map one gold.jsonl label object into the feed tag target space."""
    labels = gold_row["labels"]
    mapped: dict = {}

    # citizenship_or_clearance -> citizenship
    cit = labels["citizenship_or_clearance"]
    if cit["status"] == "stated" and isinstance(cit["value"], dict) and cit["value"].get("us_citizen_required") is True:
        mapped["citizenship"] = "required"
    else:
        mapped["citizenship"] = None

    # sponsorship -> sponsorship
    spo = labels["sponsorship"]
    if spo["status"] == "stated" and spo["value"] == "not_available":
        mapped["sponsorship"] = "not_offered"
    elif spo["status"] == "stated" and spo["value"] == "available":
        mapped["sponsorship"] = "offered"
    else:
        mapped["sponsorship"] = None

    # graduation_window -> class_years (closed year bounds only)
    grad = labels["graduation_window"]
    if (
        grad["status"] == "stated"
        and isinstance(grad["value"], dict)
        and grad["value"].get("earliest")
        and grad["value"].get("latest")
    ):
        y1 = int(grad["value"]["earliest"][:4])
        y2 = int(grad["value"]["latest"][:4])
        mapped["class_years"] = list(range(y1, y2 + 1)) if y1 <= y2 else None
    else:
        mapped["class_years"] = None

    # degree.min_level/kind -> minimum accepted degree level
    deg = labels["degree"]
    if deg["status"] == "stated" and isinstance(deg["value"], dict):
        min_lvl = deg["value"].get("min_level")
        mapped["degree"] = GOLD_MIN_LEVEL.get(min_lvl)
    else:
        mapped["degree"] = None

    # term season+year -> term
    term = labels["term"]
    if term["status"] == "stated" and isinstance(term["value"], dict):
        season = term["value"].get("season")
        year = term["value"].get("year")
        if season in {"summer", "fall", "spring", "winter"} and isinstance(year, int):
            mapped["term"] = f"{season}_{year}"
        else:
            mapped["term"] = None
    else:
        mapped["term"] = None

    return mapped


def matches_gold(field: str, pred_value, gold_value) -> bool:
    if gold_value is None:
        return False
    if field == "degree":
        if not isinstance(pred_value, list) or not pred_value:
            return False
        ordered = [lvl for lvl in DEGREE_ORDER if lvl in pred_value]
        return bool(ordered) and ordered[0] == gold_value
    return pred_value == gold_value


def evaluate_split(name: str, ids: list[str], gold_by_id: dict, pool_by_id: dict) -> dict:
    usable_ids = [pid for pid in ids if not gold_by_id[pid].get("unusable")]
    total = len(usable_ids)
    stats = {
        field: {
            "emitted": 0,
            "correct": 0,
            "gold_positive": 0,
            "gold_matched": 0,
            "errors": [],
            "false_restrictive": [],
        }
        for field in FIELDS
    }
    ev_violations = []

    for pid in usable_ids:
        posting = pool_by_id[pid]
        title = posting.get("title", "")
        text = posting.get("text", "")
        gold_mapped = map_gold_row(gold_by_id[pid])
        preds = tag_posting(title, text)

        for key, entry in preds.items():
            ev = entry.get("ev", "")
            if not ev or len(ev) > MAX_EV_CHARS or (ev not in text and ev not in title):
                ev_violations.append((pid, key, ev))

        for field in FIELDS:
            gold_val = gold_mapped[field]
            if gold_val is not None:
                stats[field]["gold_positive"] += 1
            if field not in preds:
                continue
            entry = preds[field]
            pred_val = entry["v"]
            ev = entry["ev"]
            stats[field]["emitted"] += 1
            if matches_gold(field, pred_val, gold_val):
                stats[field]["correct"] += 1
                stats[field]["gold_matched"] += 1
            else:
                err = {
                    "id": pid,
                    "company": posting.get("company", ""),
                    "title": title,
                    "pred": pred_val,
                    "gold": gold_val,
                    "ev": ev,
                }
                stats[field]["errors"].append(err)
                if (field == "citizenship" and pred_val == "required") or (
                    field == "sponsorship" and pred_val == "not_offered"
                ):
                    stats[field]["false_restrictive"].append(err)

    return {"name": name, "total": total, "fields": stats, "ev_violations": ev_violations}


def print_report(report: dict, *, verbose: bool = False) -> None:
    total = report["total"]
    print(f"=== {report['name']} (n={total}) ===")
    print(f"{'field':<14} {'emitted':>8} {'coverage':>9} {'correct':>8} {'precision':>10} {'gold_pos':>9} {'recall':>8}")
    for field in FIELDS:
        s = report["fields"][field]
        emitted = s["emitted"]
        correct = s["correct"]
        gold_pos = s["gold_positive"]
        cov = emitted / total if total else 0.0
        prec_str = f"{correct / emitted:.3f}" if emitted else "n/a"
        rec_str = f"{s['gold_matched'] / gold_pos:.3f}" if gold_pos else "n/a"
        print(f"{field:<14} {emitted:>8} {cov:>8.1%} {correct:>8} {prec_str:>10} {gold_pos:>9} {rec_str:>8}")

    if report["ev_violations"]:
        print(f"EV VIOLATIONS ({len(report['ev_violations'])}):")
        for pid, key, ev in report["ev_violations"]:
            print(f"  {pid} {key}: {ev!r}")

    for field in ("citizenship", "sponsorship"):
        false_res = report["fields"][field]["false_restrictive"]
        if false_res:
            print(f"False restrictive {field} ({len(false_res)}):")
            for item in false_res:
                print(f"  {item['id']} ({item['company']}): pred={item['pred']} gold={item['gold']} ev={item['ev']!r}")
        else:
            print(f"False restrictive {field}: none")

    if verbose:
        for field in FIELDS:
            errs = report["fields"][field]["errors"]
            if errs:
                print(f"Errors on {field} ({len(errs)}):")
                for item in errs:
                    print(f"  {item['id']}: pred={item['pred']} gold={item['gold']} ev={item['ev']!r}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--pool", type=Path, default=DEFAULT_POOL)
    parser.add_argument("--split", choices=("tune", "heldout", "both"), default="both")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    with args.gold.open(encoding="utf-8") as stream:
        gold_by_id = {row["id"]: row for row in (json.loads(line) for line in stream if line.strip())}
    with args.pool.open(encoding="utf-8") as stream:
        pool_by_id = {row["id"]: row for row in (json.loads(line) for line in stream if line.strip())}

    sorted_ids = sorted(gold_by_id)
    mid = len(sorted_ids) // 2
    tune_ids = sorted_ids[:mid]
    heldout_ids = sorted_ids[mid:]

    if args.split in ("tune", "both"):
        print_report(evaluate_split("tuning_half", tune_ids, gold_by_id, pool_by_id), verbose=args.verbose)
    if args.split == "both":
        print()
    if args.split in ("heldout", "both"):
        print_report(evaluate_split("heldout_half", heldout_ids, gold_by_id, pool_by_id), verbose=args.verbose)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
