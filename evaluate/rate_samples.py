"""Analyse the samples listed in samples/levels_<lang>.json once (their first SECONDS) and keep the raw analysis, so
the scoring limits can be tuned afterwards without running the models again.

Usage: python evaluate/rate_samples.py es [per_group] [seconds]
  per_group  at most this many speakers per level group (taken in turn from each group), default all
  seconds    how much of each recording to analyse, default 90
Resumes: samples already analysed are skipped. Samples marked split_ok=false (mixed voices) are skipped.
Output: evaluate/results/samples_<lang>.json  {sample: {"level": {...}, "data": <analyse output>}}
"""
import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server.media import to_audio  # noqa: E402

TMP = Path(tempfile.gettempdir()) / "speakoff_rate"
TMP.mkdir(exist_ok=True)


def order(levels, per_group):
    """Round-robin over level groups so every level is covered early; at most per_group each."""
    groups = {}
    for name, lv in levels.items():
        if lv.get("split_ok", True) and not (lv.get("group") == "youtube" and not lv.get("cefr")):
            groups.setdefault(lv.get("cefr") or lv["group"], []).append(name)
    out, i = [], 0
    while any(len(g) > i for g in groups.values()) and (per_group is None or i < per_group):
        out += [g[i] for g in groups.values() if len(g) > i]
        i += 1
    return out


def main(lang, per_group=None, seconds=90):
    from coach import foreign, foreign_grammar, korean, korean_grammar
    eng = korean if lang == "ko" else foreign
    # Pass 1 of 2: no grammar here. The grammar model alone needs ~7 GB in its fast (float32) mode; next to Whisper and
    # the pronunciation model it falls back to the 10x slower bfloat16 mode. evaluate/grammar_pass.py adds grammar
    # afterwards in a process of its own.
    korean_grammar.check_text = lambda text: []
    foreign_grammar.check_text = lambda text, lang: []
    levels = json.loads((ROOT / "samples" / f"levels_{lang}.json").read_text(encoding="utf-8"))
    names = order(levels, per_group)
    out_path = ROOT / "evaluate" / "results" / f"samples_{lang}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    for i, name in enumerate(names, 1):
        if name in done:
            continue
        lv, t = levels[name], time.time()
        try:
            clip = TMP / f"{name}.ogg"                 # the first seconds, like a normal app answer (and faster)
            to_audio(ROOT / "samples" / f"{name}.ogg", clip, seconds)
            d = korean.analyse(str(clip)) if lang == "ko" else foreign.analyse(str(clip), lang)
            done[name] = {"level": lv, "data": d, "seconds": seconds, "grammar_done": False}
            r = eng.report(d)
            print(f"[{i}/{len(names)}] {lang} {name} {lv.get('cefr') or lv['group']:<8} overall {r['overall']:>3} "
                  f"{r['sections']} {time.time() - t:.0f}s", flush=True)
        except Exception as e:                                  # keep going; note the failure
            print(f"[{i}/{len(names)}] {lang} {name} FAILED {e!r}", flush=True)
            continue
        out_path.write_text(json.dumps(done, ensure_ascii=False, default=float), encoding="utf-8")
    print("done", lang, len(done), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None, int(sys.argv[3]) if len(sys.argv) > 3 else 90)
