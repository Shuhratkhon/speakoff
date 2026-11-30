"""Off-topic check for Korean (2026-11-26), and since 2026-11-26 also Spanish, German and Japanese: does the answer
talk about the question?

One free multilingual model, intfloat/multilingual-e5-small (MIT, CPU, ~470 MB), embeds the question, the answer,
and all 1000 bank questions of that language (server/question_bank_<lang>.py). Signals:
  sim     how close the answer is to its own question
  rank    how many bank questions the answer fits better than its own question
  better  how much closer the best other bank question is than its own question
An answer is "off" only when it is clearly about something else (low sim AND many other questions fit better), so a
short, simple or indirect learner answer is never punished. Calibrated on evaluate/ko_topic_testset.py
(evaluate/ko_topic_eval.py) and evaluate/ml_topic_testset.py (evaluate/ml_topic_eval.py). "repeated" (a memorised
speech) is checked in server/worker.py for every language.
"""

import importlib
import re
import threading

MODEL = "intfloat/multilingual-e5-small"
# shortest answer that is judged: Hangul syllables / letters / Japanese characters
MIN_CHARS = {"ko": 25, "es": 90, "de": 90, "ja": 40}
LETTERS = {"ko": r"[가-힣]", "es": r"[^\W\d_]", "de": r"[^\W\d_]", "ja": r"[぀-ヿ一-鿿]"}
OFF_RANK, OFF_BETTER = 100, 0.042   # evaluate/ko_topic_eval.py (2026-11-26): 39/40 right, no good answer called off;
                                     # good answers: rank <= 158 with gap <= 0.032, off answers: gap >= 0.049 from rank 170
TOPIC_GAP = 0.02                     # ... and another topic must fit clearly better than the question's own topic
                                     # with it: ko 38/40, es 13/13, de 12/13, ja 12/13, no good answer called off
LIMITS = {}                          # per-language (rank, better) from evaluate/ml_topic_eval.py, else the Korean ones

_lock = threading.Lock()
_m = {}


def _model():
    with _lock:
        if "model" not in _m:
            from sentence_transformers import SentenceTransformer
            _m["model"] = SentenceTransformer(MODEL, device="cpu")
    return _m["model"]


def _bank(lang):
    with _lock:
        if lang not in _m:
            topics = importlib.import_module(f"server.question_bank_{lang}").TOPICS
            bank = [q for qs in topics.values() for q in qs]
            _m[lang] = None
            _m[lang + "_topic"] = [t for t, qs in topics.items() for _ in qs]
    model = _model()
    with _lock:
        if _m[lang] is None:
            _m[lang] = model.encode(["query: " + q for q in bank], normalize_embeddings=True, batch_size=64)
    return _m[lang]


def features(question, text, lang="ko"):
    import numpy as np
    bank = _bank(lang)
    m = _model()
    a = m.encode(["passage: " + text], normalize_embeddings=True)[0]
    q = m.encode(["query: " + question], normalize_embeddings=True)[0]
    sim = float(a @ q)
    others = bank @ a
    rank = int((others > sim + 1e-6).sum())
    out = {"sim": sim, "rank": rank, "better": float(np.max(others) - sim), "topic_gap": None}
    import importlib
    bank_q = [q for qs in importlib.import_module(f"server.question_bank_{lang}").TOPICS.values() for q in qs]
    if question in bank_q:                   # how much better another topic fits than the question's own topic
        topic = _m[lang + "_topic"][bank_q.index(question)]
        own = max(float(others[i]) for i, t in enumerate(_m[lang + "_topic"]) if t == topic)
        out["topic_gap"] = float(np.max(others)) - max(own, sim)
    return out


def check(question, text, lang="ko"):
    """{"verdict": "ok"|"off", "off": bool, "sim", "rank"} or None when the answer is too short to judge."""
    if lang not in MIN_CHARS or not question or not text or len(re.findall(LETTERS[lang], text)) < MIN_CHARS[lang]:
        return None
    f = features(question, text, lang)
    off_rank, off_better = LIMITS.get(lang, (OFF_RANK, OFF_BETTER))
    off = f["rank"] >= off_rank and f["better"] >= off_better and (f["topic_gap"] is None or f["topic_gap"] >= TOPIC_GAP)
    return {"verdict": "off" if off else "ok", "off": off, "sim": round(f["sim"], 3), "rank": f["rank"]}
