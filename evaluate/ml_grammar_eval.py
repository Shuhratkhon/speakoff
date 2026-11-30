"""Measure the Spanish / German / Japanese grammar check on evaluate/ml_grammar_testset.py (2026-11-26):
  caught     wrong sentences where at least one mistake is shown
  exact      ... and the shown correction equals the expected one (ignoring accents / punctuation)
  false      correct sentences where a mistake is shown (must stay ~0)
Usage: python -m evaluate.ml_grammar_eval [es de ja]   (keeps the model loaded for the whole run)
"""
import os
import sys

os.environ.setdefault("SC_KEEP_KO_GRAMMAR", "1")
from coach import foreign_grammar as fg  # noqa: E402
from evaluate.ml_grammar_testset import RIGHT, WRONG  # noqa: E402

langs = sys.argv[1:] or ["es", "de", "ja"]
for lang in langs:
    caught = exact = false = 0
    for said, want in WRONG[lang]:
        r = fg._check_text(said, lang)
        m = [x for s in r for x in s["mistakes"]]
        got = " ".join(s["corrected"] for s in r)
        caught += bool(m)
        exact += bool(m) and fg._norm(got) == fg._norm(want)
        print(f"  {'OK ' if m else '-- '}{said} -> {got} {[(x['wrong'], x['right'], x['category']) for x in m]}", flush=True)
    for said in RIGHT[lang]:
        r = fg._check_text(said, lang)
        m = [x for s in r for x in s["mistakes"]]
        false += bool(m)
        if m:
            print(f"  FALSE {said} -> {r[0]['corrected']} {[(x['wrong'], x['right']) for x in m]}", flush=True)
    print(f"{lang}: caught {caught}/{len(WRONG[lang])}, exact {exact}, false alarms {false}/{len(RIGHT[lang])}", flush=True)
