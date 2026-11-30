"""Check the off-topic limits (coach/topic_ko.py) on Spanish, German and Japanese (evaluate/ml_topic_testset.py)."""
from coach import topic_ko
from evaluate.ml_topic_testset import ITEMS

for lang, items in ITEMS.items():
    right = 0
    for q, a, label in items:
        f = topic_ko.features(q, a, lang)
        v = topic_ko.check(q, a, lang)
        verdict = v["verdict"] if v else "short"
        right += verdict == label
        print(f"  {lang} {label:3} -> {verdict:5} sim {f['sim']:.3f} rank {f['rank']:4} better {f['better']:+.3f} tgap {f['topic_gap'] if f['topic_gap'] is None else round(f['topic_gap'], 3)}  {a[:40]}")
    print(f"{lang}: {right}/{len(items)} right")
