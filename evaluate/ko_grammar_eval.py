"""Measure the Korean grammar check on evaluate/ko_grammar_testset.py (2026-11-26): wrong sentences caught / fixed
exactly, and correct sentences wrongly changed (false alarms, must stay ~0). Keeps the model loaded for the run."""
import os

os.environ.setdefault("SC_KEEP_KO_GRAMMAR", "1")
from coach import korean_grammar as kg  # noqa: E402
from evaluate.ko_grammar_testset import ITEMS  # noqa: E402

caught = exact = false = n_wrong = n_right = 0
for said, want, kind in ITEMS:
    r = kg._check_text(said)
    m = [x for s in r for x in s["mistakes"]]
    got = " ".join(s["corrected"] for s in r)
    if said == want:
        n_right += 1
        false += bool(m)
        if m:
            print("  FALSE", said, "->", got, flush=True)
    else:
        n_wrong += 1
        caught += bool(m)
        exact += bool(m) and kg._norm(got) == kg._norm(want)
        print(f"  {'OK ' if m else '-- '}{said} -> {got}", flush=True)
print(f"ko: caught {caught}/{n_wrong}, exact {exact}, false alarms {false}/{n_right}")
