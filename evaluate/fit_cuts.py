"""Search the level cut-offs (overall -> A1..C2) that best match the known levels in evaluate/results/tune_<lang>.json.

Score = exact matches + within-one-level matches (a level range like B2-C1 counts both ends as exact).
A1 stays at 25 (nobody who speaks a full answer should be "below A1"); cut-offs at least 5 apart.
Usage: python evaluate/fit_cuts.py ko [old|new]
"""
import itertools
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]


def level(o, cuts):
    lvl = 0
    for i, c in enumerate(cuts):
        if o >= c:
            lvl = i + 1
    return lvl


def score(rows, key, cuts):
    exact = within = 0
    for r in rows:
        p = level(r[key], cuts)
        lo, hi = math.floor(r["lv"]), math.ceil(r["lv"])
        exact += lo <= p <= hi
        within += lo - 1 <= p <= hi + 1
    return exact / len(rows), within / len(rows)


def main(lang, key="new"):
    rows = json.loads((ROOT / "evaluate" / "results" / f"tune_{lang}.json").read_text(encoding="utf-8"))["rows"]
    best = None
    grid = range(35, 96)
    for a2, b1, b2, c1, c2 in itertools.combinations(grid, 5):
        if b1 - a2 < 5 or b2 - b1 < 5 or c1 - b2 < 4 or c2 - c1 < 3:
            continue
        cuts = (25, a2, b1, b2, c1, c2)
        e, w = score(rows, key, cuts)
        val = e + w - 0.002 * sum(abs(x - y) for x, y in zip(cuts, (25, 38, 52, 65, 78, 90)))   # stay near old
        if best is None or val > best[0]:
            best = (val, cuts, e, w)
    old = (25, 38, 52, 65, 78, 90)
    e0, w0 = score(rows, key, old)
    print(f"{lang} ({key} overall, n={len(rows)})  old cuts {old}: exact {e0:.0%} within {w0:.0%}")
    print(f"  best cuts {best[1]}: exact {best[2]:.0%} within {best[3]:.0%}")
    return best[1]


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "new")
