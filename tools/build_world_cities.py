"""Rebuild internharness/agent/data/world_cities.json from a GeoNames cities15000.txt dump (CC BY 4.0).

usage: python tools/build_world_cities.py cities15000.txt internharness/agent/data/world_cities.json
"""
import collections
import json
import sys
import unicodedata


def norm(value):
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return " ".join(value.replace(".", "").split())


def main(source, target):
    us, foreign = set(), collections.defaultdict(collections.Counter)
    with open(source, encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\n").split("\t")
            names = {norm(fields[1]), norm(fields[2])} - {""}
            country, population = fields[8], int(fields[14] or 0)
            if country == "US":
                us |= names
            elif population >= 50000:
                for name in names:
                    foreign[name][country] = max(foreign[name][country], population)
    table = {}
    for name, counts in foreign.items():
        if name in us or len(name) < 4:
            continue
        top = counts.most_common(2)
        if len(top) == 1 or top[0][1] >= 3 * top[1][1]:
            table[name] = top[0][0]
    with open(target, "w", encoding="utf-8") as handle:
        json.dump(dict(sorted(table.items())), handle, separators=(",", ":"))


if __name__ == "__main__":
    main(*sys.argv[1:3])
