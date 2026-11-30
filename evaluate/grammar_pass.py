"""Pass 2 of 2: add grammar to the saved sample analyses (evaluate/results/samples_<lang>.json).

Runs in its own process with only the grammar model loaded, so it gets the fast float32 mode (~2 s a sentence)
instead of bfloat16 (~20 s). Every sample is (re)checked the same way, including ones analysed earlier with grammar.

Usage: python evaluate/grammar_pass.py es de ja ko
"""
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))




SCOPE = "first 60 s"


def first_minute(text, lang, duration):
    """The part of the transcript spoken in the first minute (all its sentences): the share of the text that matches
    60 s of the analysed clip, cut at the end of a sentence."""
    if not duration or duration <= 62:
        return text
    share = 60 / duration
    if lang == "ja":
        cut = int(len(text) * share)
    else:
        words = text.split()
        cut = len(" ".join(words[:int(len(words) * share)]))
    m = re.search(r"[.!?。？！]", text[cut:])                     # finish the sentence that is running at 60 s
    return text[:cut + (m.end() if m else len(text) - cut)].strip()


def count_words(text, lang):
    if lang == "ja":
        from coach import foreign_lex
        return len(foreign_lex.words(text, "ja"))
    return len(text.split())


def main(langs):
    from coach import foreign, foreign_grammar, korean, korean_grammar
    for lang in langs:
        path = ROOT / "evaluate" / "results" / f"samples_{lang}.json"
        if not path.exists():
            print(lang, "no results yet", flush=True)
            continue
        res = json.loads(path.read_text(encoding="utf-8"))
        todo = [k for k, v in res.items() if not v.get("grammar_done") or v.get("grammar_scope") != SCOPE]
        for i, name in enumerate(todo, 1):
            t, d = time.time(), res[name]["data"]
            part = first_minute(d["text"], lang, d.get("duration"))   # every sentence of the first minute
            if lang == "ko":
                d["grammar_results"] = korean_grammar.check_text(part)
            else:
                d["grammar_results"] = foreign_grammar.check_text(part, lang)
            d["grammar_n_words"] = count_words(part, lang)  # evaluate/tune.py scores grammar on this part only
            res[name]["grammar_done"] = True
            res[name]["grammar_scope"] = SCOPE
            r = (korean if lang == "ko" else foreign).report(d)
            print(f"[{i}/{len(todo)}] {lang} {name} {res[name]['level'].get('cefr') or res[name]['level']['group']:<8} "
                  f"overall {r['overall']:>3} {r['sections']} {time.time() - t:.0f}s", flush=True)
            path.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
        print("grammar done", lang, flush=True)
    model = (korean_grammar._m or {}).get("model")        # only loaded when Korean was checked
    print("mode:", "not loaded" if model is None else
          "float32" if str(model.dtype) == "torch.float32" else "bfloat16", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
