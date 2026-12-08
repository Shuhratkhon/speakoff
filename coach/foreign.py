"""Spanish, German and Japanese as learning languages (started 2026-11-26), one shared engine. Built like Korean
(coach/korean.py), in phases, and only the parts that are really built count in the score:
  phase 1  transcript (multilingual Whisper "small") + fluency (syllables; morae in Japanese; local fillers)   done
  phase 2  grammar (coach/foreign_grammar.py) + vocabulary and range (coach/foreign_lex.py)                  done
  phase 3  questions (server/question_bank_<lang>.py), mock tests, Ranked, daily question                    done
  phase 4  off-topic check (coach/topic_ko.py, multilingual)                                          done
           tuned 2026-11-29 on real recordings: Spanish SPLLOC (40), German LeaP (31), Japanese NINJAL (34):
           fluency limits, vocabulary, pronunciation (scored in es/de) and level cut-offs              done
Level: the CEFR level, shown with each language's own exam: DELE (Spanish), Goethe-Zertifikat (German),
JLPT (Japanese: N5-N1). Japanese is the least sure (labels from OPI interviews, few beginners).
"""

import re
from pathlib import Path

LANGS = {
    "es": {"exam": "dele", "too_short": 50},
    "de": {"exam": "goethe", "too_short": 45},
    "ja": {"exam": "jlpt", "too_short": 100},     # Japanese: counted in characters (no spaces between words)
}
# Pronunciation counts in Spanish and German (tuned 2026-11-29); in Japanese the index did not rise with level
# (NINJAL learners ~ natives), so it is shown but not scored there.
AVAILABLE_BY = {"es": ["fluency", "grammar", "vocabulary", "pronunciation"],
                "de": ["fluency", "grammar", "vocabulary", "pronunciation"],
                "ja": ["fluency", "grammar", "vocabulary"]}
AVAILABLE = ["fluency", "grammar", "vocabulary"]          # shared by all three (used where no language is known)
SECTIONS = ["fluency", "grammar", "vocabulary", "pronunciation"]
CEFR_CUTS_BY = {                                        # tuned 2026-11-29 (evaluate/check_final.py), A1 fixed at 25
    "es": ((86, "C2"), (78, "C1"), (69, "B2"), (54, "B1"), (38, "A2"), (25, "A1")),   # 40 SPLLOC: exact 80%, within one 100%
    "de": ((90, "C2"), (78, "C1"), (65, "B2"), (52, "B1"), (38, "A2"), (25, "A1")),   # 31 LeaP: exact 77%, within one 100%
    "ja": ((86, "C2"), (77, "C1"), (70, "B2"), (65, "B1"), (52, "A2"), (25, "A1")),   # 34 NINJAL: exact 47%, within one 82%
}
CEFR_CUTS = CEFR_CUTS_BY["es"]
JLPT = {"A1": "N5", "A2": "N4", "B1": "N3", "B2": "N2", "C1": "N1", "C2": "N1"}

_tagger = None
SMALL = set("ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ")


def tagger():
    global _tagger
    if _tagger is None:
        import fugashi
        _tagger = fugashi.Tagger()                 # MeCab + UniDic-lite (BSD), Japanese words and readings
    return _tagger


def kana(text):
    """Reading of a Japanese text in katakana (as it is said: 映画を -> エーガオ)."""
    out = []
    for w in tagger()(text):
        r = w.feature.pron if w.feature.pron and w.feature.pron != "*" else w.surface
        out.append(r)
    return "".join(out)


def morae(word):
    """Number of morae (Japanese beats): キョー = 2, ガッコー = 4."""
    k = kana(word)
    return max(sum(1 for c in k if ("぀" <= c <= "ヿ") and c not in SMALL and c != "・"), 1 if k else 0)


def analyse(path, lang, video=None, max_seconds=None):
    from coach import fluency
    from coach.transcribe import transcribe
    words = transcribe(path, lang=lang)
    fluency.LANG = lang
    fluency.transcribe = lambda _p: words
    try:
        stats = fluency.fluency_stats(path)
    finally:
        fluency.LANG = "en"
    f_score, f_parts = fluency.fluency_score(stats, lang=lang)
    kept, prev_filler = [], False
    for w in words:
        c = fluency.clean(w["word"])
        if c in fluency.FILLERS or (lang == "ja" and prev_filler and c in ("と", "っと", "ー", "ーと")):
            prev_filler = True                     # Whisper splits えーと into えー + と
            continue
        prev_filler = False
        kept.append(w)
    sep = "" if lang == "ja" else " "
    data = {
        "lang": lang, "mtime": Path(path).stat().st_mtime, "duration": stats["duration"], "n_words": len(words),
        "text": sep.join(w["word"] for w in kept).strip(),
        "fluency": {"score": f_score, "formula": f_score, "model": None, "parts": f_parts,
                    **{k: stats[k] for k in ("syllables_per_sec", "pause_percent", "mlr", "mid_phrase_pauses", "long_pauses", "speed_variation")},
                    "fillers": len(stats["fillers"]), "repairs": len(stats["repetitions"]) + len(stats["self_corrections"])},
        "grammar_results": [], "pronunciation": None, "delivery": None,
    }
    if lang == "ja":
        from coach import foreign_lex
        data["n_words"] = len(foreign_lex.words(data["text"], "ja"))     # real words, not Whisper's pieces
    from coach import foreign_grammar
    data["grammar_results"] = foreign_grammar.check_text(data["text"], lang)
    try:                     # scored in es/de, shown only in ja (see coach/foreign_pron.py)
        from coach import foreign_pron
        data["pronunciation"] = foreign_pron.analyse(path, kept, lang)
    except Exception:
        import traceback
        traceback.print_exc()
    if video:
        from coach import delivery
        data["delivery"] = delivery.analyse_video(video, words, max_seconds)
    return data


def cefr_of(score, lang="es"):
    for cut, lvl in CEFR_CUTS_BY.get(lang, CEFR_CUTS):
        if score >= cut:
            return lvl
    return None


def exam_level(lang, cefr):
    if cefr is None:
        return None
    return JLPT[cefr] if LANGS[lang]["exam"] == "jlpt" else cefr


# Vocabulary, tuned 2026-11-29 on the level medians (evaluate/tune.py). In Spanish and Japanese the share of less
# common words did NOT rise with level (learners use rare topic words, natives everyday ones), so only variety counts.
VOCAB = {
    "es": {"soph_w": 0.0, "var": ([0.53, 0.59, 0.67], [20, 40, 95])},
    "de": {"soph_w": 0.6, "b1": ([9.5, 13.6, 27.3, 41.1], [15, 35, 65, 95]), "var": ([0.64, 0.71, 0.77], [20, 40, 95])},
    "ja": {"soph_w": 0.0, "var": ([0.60, 0.66, 0.76], [20, 40, 95])},
}


def vocab_score(v, lang="es"):
    """0-100 from the share of less common words (wordfreq) and variety."""
    from coach.level import interp
    t = VOCAB.get(lang, VOCAB["de"])
    soph = interp(v["b1_plus"], *t["b1"]) if t["soph_w"] else 0
    var = interp(v["variety"], *t["var"])
    return round(min(100, t["soph_w"] * soph + (1 - t["soph_w"]) * var))


def scores(d):
    from coach import foreign_lex, grammar, level
    lang = d["lang"]
    acc, per100, clean = grammar.grammar_score(d["grammar_results"], d["n_words"])
    rng = foreign_lex.grammar_range(d["text"], lang)
    g_total, range_score = level.grammar_total(acc, rng)
    v = foreign_lex.vocabulary_stats(d["text"], lang)
    return {"grammar": g_total, "accuracy": acc, "per100": per100, "clean": clean, "range": range_score, "rng": rng,
            "vocabulary": vocab_score(v, lang), "vocab": v}


def too_short(d):
    n = len(re.sub(r"\s", "", d["text"])) if d["lang"] == "ja" else d["n_words"]
    return n < LANGS[d["lang"]]["too_short"]


def report(d, chosen=None):
    lang = d["lang"]
    avail = AVAILABLE_BY.get(lang, AVAILABLE)
    chosen = [s for s in (chosen or SECTIONS) if s in avail] or ["fluency"]
    x = scores(d)
    from coach import foreign_pron
    p = d.get("pronunciation") or {}
    pron = foreign_pron.score_of(p["index"], lang) if "pronunciation" in avail and p.get("index") is not None else None
    sec = {"fluency": d["fluency"]["score"], "grammar": x["grammar"], "vocabulary": x["vocabulary"], "pronunciation": pron}
    vals = [sec[s] for s in chosen if sec[s] is not None]
    from coach.level import round_half_down
    overall = round_half_down(sum(vals) / len(vals)) if vals else 0
    cefr = cefr_of(overall, lang)
    return {"overall": overall, "sections": sec, "on_camera": None,
            "level": {"exam": LANGS[lang]["exam"], "exam_level": exam_level(lang, cefr), "topik": None,
                      "cefr": cefr or "below A1", "ielts": None, "too_short": too_short(d),
                      "available": avail, "coming": [s for s in SECTIONS if s not in avail],
                      "pronunciation": {**p, "score": pron} if pron is not None else None, "vocabulary": x["vocab"], "grammar_range": x["rng"],
                      "lang_scores": x, "ko": x}}
