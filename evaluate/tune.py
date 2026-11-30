"""Tune one learning language's scoring limits on the analysed samples (evaluate/results/samples_<lang>.json).

What it tunes (and prints, for copying into the code):
  fluency SPEED / RUNS   (bad, good): bad ~ the slowest learner group, good ~ the native / top group
  vocabulary points      share of less common words and variety, from group medians
  pronunciation points   pronunciation index -> 0-100, natives ~96, beginners ~35
  level cut-offs         overall -> CEFR, placed between the group medians
and reports how well the level matches: exact, within one level, and rank correlation.

Usage: python evaluate/tune.py es [--apply-test]
"""
import json
import os
import statistics as st
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]


def level_num(cefr):
    """'B1' -> 3, 'A1-A2' -> 1.5, None -> None."""
    if not cefr:
        return None
    parts = [CEFR.index(p) + 1 for p in str(cefr).split("-") if p in CEFR]
    return sum(parts) / len(parts) if parts else None


def cefr_of_num(x):
    return CEFR[min(max(int(round(x)), 1), 6) - 1]


def spearman(a, b):
    ra, rb = np.argsort(np.argsort(a)), np.argsort(np.argsort(b))
    return float(np.corrcoef(ra, rb)[0, 1])


def load(lang):
    res = json.loads((ROOT / "evaluate" / "results" / f"samples_{lang}.json").read_text(encoding="utf-8"))
    rows = []
    for name, r in res.items():
        lv = level_num(r["level"].get("cefr"))
        if lv is None or not r["data"].get("text", "").strip() or not (r.get("grammar_done", True) or os.environ.get("TUNE_ANY")):
            continue
        rows.append({"name": name, "lv": lv, "group": r["level"].get("group"), "d": r["data"]})
    return rows


def section_values(lang, d):
    """Raw measures and the current section scores for one sample."""
    from coach import foreign, korean
    eng = korean if lang == "ko" else foreign
    if d.get("grammar_n_words"):                 # grammar was checked on the first sentences only
        d = {**d, "n_words": d["grammar_n_words"]}
    x = eng.scores(d)
    f = d["fluency"]
    p = d.get("pronunciation") or {}
    return {"sps": f["syllables_per_sec"], "mlr": f["mlr"], "parts": f["parts"], "fluency": f["score"],
            "grammar": x["grammar"], "b1": x["vocab"]["b1_plus"], "variety": x["vocab"]["variety"],
            "vocabulary": x["vocabulary"], "pron_index": p.get("index")}


def group_median(rows, key, lo, hi):
    vals = [r[key] for r in rows if lo <= r["lv"] <= hi and r.get(key) is not None]
    return st.median(vals) if vals else None


def main(lang):
    from coach import fluency
    from coach.level import interp
    rows = load(lang)
    for r in rows:
        r.update(section_values(lang, r["d"]))
    lows = [r for r in rows if r["lv"] <= 2]
    tops = [r for r in rows if r["lv"] >= 5.5]
    if not tops:
        tops = [r for r in rows if r["lv"] >= max(x["lv"] for x in rows)]
    print(f"{lang}: {len(rows)} samples with a level; low group {len(lows)}, top group {len(tops)}")

    def med(group, key):
        v = [r[key] for r in group if r.get(key) is not None]
        return st.median(v) if v else None

    def fit(key):
        """Straight line measure ~ level over the group medians; returns (value at A1, value at C2, slope).
        Works when a corpus lacks the lowest levels (LeaP has no beginners): the line is extended."""
        pts = [(lv, med([r for r in rows if r["lv"] == lv], key)) for lv in sorted({r["lv"] for r in rows})]
        pts = [(x, y) for x, y in pts if y is not None]
        if len(pts) < 2:
            return None, None, 0.0
        a, b = np.polyfit([x for x, _ in pts], [y for _, y in pts], 1)
        nat = med([r for r in rows if r["lv"] >= 6], key)          # real natives beat the line when present
        return a * 1 + b, (nat if nat is not None else a * 6 + b), a

    # fluency speed / runs: bad = the A1 value of the line, good = natives (or the line at C2)
    s1, s6, _ = fit("sps")
    m1, m6, _ = fit("mlr")
    sp_bad, sp_good = round(max(s1, 0.5), 2), round(s6, 2)
    ru_bad, ru_good = round(max(m1, 1.0), 1), round(m6, 1)
    # vocabulary: A1 -> 35, C2 -> 95 (a measure that does not rise with level gets no weight)
    b1_lo, b1_hi, b1_slope = fit("b1")
    va_lo, va_hi, va_slope = fit("variety")
    b1_lo, va_lo = max(b1_lo, 1.0), max(va_lo, 0.3)          # a fitted line can go below zero at A1
    soph_w = 0.6 if b1_slope > 0 and va_slope > 0 else (1.0 if b1_slope > 0 else 0.0)
    # pronunciation index: A1 -> 40, C2 -> 96
    pr_lo, pr_hi, _ = fit("pron_index")

    def fluency_new(r):
        p = dict(r["parts"])
        p["speed"] = 25 * fluency.scale(r["sps"], sp_bad, sp_good)
        p["runs"] = 20 * fluency.scale(r["mlr"], ru_bad, ru_good)
        return round(sum(p.values()))

    def vocab_new(r):
        soph = interp(r["b1"], [b1_lo * 0.7, b1_lo, (b1_lo + b1_hi) / 2, b1_hi], [15, 35, 65, 95]) if b1_hi > b1_lo else 60
        var = interp(r["variety"], [va_lo * 0.9, va_lo, va_hi], [20, 40, 95]) if va_hi > va_lo else 60
        return round(min(100, soph_w * soph + (1 - soph_w) * var))

    def pron_new(r):
        if r["pron_index"] is None or pr_lo is None or pr_hi is None or pr_hi <= pr_lo:
            return None
        return round(interp(r["pron_index"], [pr_lo - 0.15, pr_lo, (pr_lo + pr_hi) / 2, pr_hi, 1.0],
                            [10, 40, 70, 96, 100]))

    use_pron = lang != "ko" and pr_lo is not None and pr_hi is not None and pr_hi > pr_lo
    for r in rows:
        secs = [fluency_new(r), r["grammar"], vocab_new(r)]
        r["pron_new"] = pron_new(r)
        if use_pron and r["pron_new"] is not None:
            secs.append(r["pron_new"])
        if lang == "ko" and (r["d"].get("pronunciation") or {}).get("score") is not None:
            secs.append(r["d"]["pronunciation"]["score"])
        secs = [x for x in secs if x is not None]
        r["overall_new"] = sum(secs) / len(secs)
        old = [r["fluency"], r["grammar"], r["vocabulary"]] + ([r["d"]["pronunciation"]["score"]]
               if lang == "ko" and (r["d"].get("pronunciation") or {}).get("score") is not None else [])
        r["overall_old"] = sum(old) / len(old)

    # level cut-offs: for each CEFR step, the midpoint between neighbouring level medians of the new overall
    levels = sorted({r["lv"] for r in rows})
    meds = {lv: st.median([r["overall_new"] for r in rows if r["lv"] == lv]) for lv in levels}
    pts_x = [meds[lv] for lv in levels]
    pts_y = levels
    for i in range(1, len(pts_x)):                       # keep it monotone
        pts_x[i] = max(pts_x[i], pts_x[i - 1] + 1)

    def level_from_overall(o):
        return float(np.interp(o, pts_x, pts_y)) if len(pts_x) > 1 else pts_y[0]

    cuts = {}
    for k in range(1, 7):                                # overall where the predicted level reaches k - 0.5
        target = k - 0.5
        if target <= pts_y[0]:
            cuts[CEFR[k - 1]] = round(pts_x[0] - (pts_y[0] - target) * 8)
        elif target >= pts_y[-1]:
            cuts[CEFR[k - 1]] = round(pts_x[-1] + (target - pts_y[-1]) * 8)
        else:
            cuts[CEFR[k - 1]] = round(float(np.interp(target, pts_y, pts_x)))
    for k in range(1, 6):                                # strictly increasing
        cuts[CEFR[k]] = max(cuts[CEFR[k]], cuts[CEFR[k - 1]] + 3)

    def cefr_from_cuts(o):
        lvl = 0
        for i, c in enumerate(CEFR):
            if o >= cuts[c]:
                lvl = i + 1
        return lvl

    def acc(key, cut_fn):
        exact = within = 0
        for r in rows:
            pred = cut_fn(r[key])
            lo, hi = int(np.floor(r["lv"])), int(np.ceil(r["lv"]))
            exact += lo <= pred <= hi
            within += lo - 1 <= pred <= hi + 1
        return exact / len(rows), within / len(rows)

    old_cuts = [(90, 6), (78, 5), (65, 4), (52, 3), (38, 2), (25, 1)]

    def old_level(o):
        for c, l in old_cuts:
            if o >= c:
                return l
        return 0

    e0, w0 = acc("overall_old", old_level)
    e1, w1 = acc("overall_new", cefr_from_cuts)
    s0 = spearman([r["overall_old"] for r in rows], [r["lv"] for r in rows])
    s1 = spearman([r["overall_new"] for r in rows], [r["lv"] for r in rows])
    print(f"BEFORE: exact {e0:.0%}  within one level {w0:.0%}  rank corr {s0:.2f}")
    print(f"AFTER : exact {e1:.0%}  within one level {w1:.0%}  rank corr {s1:.2f}")
    print("by level (median overall old -> new):")
    for lv in levels:
        g = [r for r in rows if r["lv"] == lv]
        print(f"  {lv:>4} n={len(g):>2}  old {st.median(r['overall_old'] for r in g):5.1f}  "
              f"new {st.median(r['overall_new'] for r in g):5.1f}  sps {st.median(r['sps'] for r in g):.2f}  "
              f"mlr {st.median(r['mlr'] for r in g):.1f}  b1 {st.median(r['b1'] for r in g):.1f}  "
              f"var {st.median(r['variety'] for r in g):.2f}  gram {st.median(r['grammar'] for r in g):.0f}  "
              f"pron_idx {st.median([r['pron_index'] for r in g if r['pron_index'] is not None] or [0]):.3f}")
    params = {"SPEED": (sp_bad, sp_good), "RUNS": (ru_bad, ru_good),
              "VOCAB_B1": [round(b1_lo * 0.7, 1), round(b1_lo, 1), round((b1_lo + b1_hi) / 2, 1), round(b1_hi, 1)],
              "VOCAB_VAR": [round(va_lo * 0.9, 3), round(va_lo, 3), round(va_hi, 3)], "VOCAB_SOPH_W": soph_w,
              "PRON_INDEX": None if not use_pron else [round(pr_lo - 0.15, 3), round(pr_lo, 3),
                                                        round((pr_lo + pr_hi) / 2, 3), round(pr_hi, 3), 1.0],
              "CUTS": cuts, "use_pron": bool(use_pron),
              "accuracy": {"before": [e0, w0, s0], "after": [e1, w1, s1]}, "n": len(rows),
              "rows": [{"name": r["name"], "lv": r["lv"], "old": round(r["overall_old"], 1),
                        "new": round(r["overall_new"], 1), "sps": r["sps"]} for r in rows]}
    out = ROOT / "evaluate" / "results" / f"tune_{lang}.json"
    out.write_text(json.dumps(params, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in params.items() if k not in ("accuracy", "rows")}))


if __name__ == "__main__":
    main(sys.argv[1])
