"""Score every analysed sample with the CURRENT code (coach/foreign.py, coach/korean.py, coach/fluency.py) and report
how well the level matches the known one; also searches the best level cut-offs for the current scores.

Fluency is rebuilt from the saved parts with today's SPEED / RUNS, grammar uses the first-minute check
(evaluate/grammar_pass.py). Usage: python evaluate/check_final.py es de ja ko
"""
import itertools
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evaluate"))
CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]


def rows_of(lang):
    from coach import fluency, foreign, korean
    from tune import level_num, spearman  # noqa: F401
    res = json.loads((ROOT / "evaluate" / "results" / f"samples_{lang}.json").read_text(encoding="utf-8"))
    rows = []
    for name, r in res.items():
        lv = level_num(r["level"].get("cefr"))
        d = r["data"]
        if lv is None or not d.get("text", "").strip() or not r.get("grammar_done"):
            continue
        f = d["fluency"]
        sp, ru = fluency.SPEED[lang], fluency.RUNS[lang]
        parts = dict(f["parts"], speed=25 * fluency.scale(f["syllables_per_sec"], *sp),
                     runs=20 * fluency.scale(f["mlr"], *ru))
        d = {**d, "fluency": {**f, "score": round(sum(parts.values()))}}
        if d.get("grammar_n_words"):
            d["n_words"] = d["grammar_n_words"]
        rep = (korean if lang == "ko" else foreign).report(d)
        rows.append({"name": name, "lv": lv, "overall": rep["overall"], "sec": rep["sections"]})
    return rows


def level(o, cuts):
    return sum(o >= c for c in cuts)


def acc(rows, cuts):
    import math
    e = w = 0
    for r in rows:
        p, lo, hi = level(r["overall"], cuts), math.floor(r["lv"]), math.ceil(r["lv"])
        e += lo <= p <= hi
        w += lo - 1 <= p <= hi + 1
    return e / len(rows), w / len(rows)


def best_cuts(rows, start):
    best = None
    for a2, b1, b2, c1, c2 in itertools.combinations(range(35, 97), 5):
        if b1 - a2 < 6 or b2 - b1 < 5 or c1 - b2 < 4 or c2 - c1 < 4:
            continue
        cuts = (25, a2, b1, b2, c1, c2)
        e, w = acc(rows, cuts)
        val = e + w - 0.003 * sum(abs(x - y) for x, y in zip(cuts, start))     # stay near the current cuts
        if best is None or val > best[0]:
            best = (val, cuts, e, w)
    return best[1:]


def main(langs):
    from coach import foreign, korean
    from tune import spearman
    for lang in langs:
        rows = rows_of(lang)
        if lang == "ko":
            cur = (25, 52, 71, 77, 86, 92)                       # coach/korean.py topik_level
        else:
            cur = tuple(sorted(c for c, _ in foreign.CEFR_CUTS_BY[lang]))
        e, w = acc(rows, cur)
        rho = spearman([r["overall"] for r in rows], [r["lv"] for r in rows])
        cuts, e2, w2 = best_cuts(rows, cur)
        print(f"{lang} n={len(rows)} rank corr {rho:.2f} | current cuts {cur}: exact {e:.0%} within one {w:.0%} | "
              f"best {cuts}: exact {e2:.0%} within one {w2:.0%}")
        for lv in sorted({r["lv"] for r in rows}):
            g = [r for r in rows if r["lv"] == lv]
            secs = {k: st.median([r["sec"][k] for r in g if r["sec"].get(k) is not None] or [0]) for k in g[0]["sec"]}
            print(f"   level {lv:>3} n={len(g):>2} overall {st.median(r['overall'] for r in g):5.1f}  "
                  + "  ".join(f"{k[:5]} {v:.0f}" for k, v in secs.items()))


if __name__ == "__main__":
    main(sys.argv[1:])
