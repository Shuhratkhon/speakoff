"""Pronunciation for Spanish, German and Japanese (phase 4, built 2026-11-26; tuned 2026-11-29: scored in Spanish and
German with POINTS_BY; in Japanese the index did not rise with level, so it is shown but not scored).

Same method as Korean (coach/korean_pron.py):
1. What the words SHOULD sound like: rule-based pronunciation (below): Spanish spelling is almost regular; German
   uses common rules (sch, ch = ç/x, final devoicing, ei/eu/ie, st/sp, s+vowel = z, final -er = ɐ); Japanese
   uses the kana reading from MeCab/UniDic (映画 -> エーガ) and kana -> sounds.
2. What was REALLY said: the wav2vec2 phoneme model already used for English (facebook/wav2vec2-lv-60-espeak-cv-ft,
   trained on Common Voice including Spanish, German and Japanese, so it writes these sounds in IPA directly).
3. The expected sounds are force-aligned to the audio; each gets a goodness score (GOP). Every sound has a GROUP of
   accepted symbols (allophones and sounds the model mixes up: b/β, d/ð, ɾ/r, long/short vowels in German ...).
"""

import re

import numpy as np

# ---------------------------------------------------------------- Spanish
ES_GROUPS = {
    "a": "a aː ɐ ä", "e": "e e̞ ɛ eː", "i": "i iː ɪ j", "o": "o o̞ ɔ oː", "u": "u uː ʊ w",
    "b": "b β v", "d": "d ð t̪ d̪", "ɡ": "ɡ ɣ", "p": "p", "t": "t t̪", "k": "k", "f": "f", "θ": "θ s s̪", "s": "s s̪ z",
    "x": "x h χ", "tʃ": "tʃ", "ʝ": "ʝ j dʒ ʎ ʒ", "m": "m", "n": "n ŋ m", "ɲ": "ɲ nʲ", "l": "l", "ʎ": "ʎ ʝ j",
    "ɾ": "ɾ r ɹ", "r": "r ɾ", "w": "w u", "j": "j i",
}


def es_sounds(word):
    w = re.sub(r"[^a-záéíóúüñ]", "", word.lower())
    w = w.translate(str.maketrans("áéíóú", "aeiou"))
    out, i = [], 0
    vowels = "aeiouü"
    while i < len(w):
        c, nx = w[i], w[i + 1] if i + 1 < len(w) else ""
        two = w[i:i + 2]
        if two == "ch":
            out.append("tʃ"); i += 2; continue
        if two == "ll":
            out.append("ʝ"); i += 2; continue
        if two == "rr":
            out.append("r"); i += 2; continue
        if two == "qu":
            out.append("k"); i += 2; continue
        if two in ("gu",) and w[i + 2:i + 3] in ("e", "i"):
            out.append("ɡ"); i += 2; continue
        if two == "gü":
            out += ["ɡ", "w"]; i += 2; continue
        if c == "h":
            i += 1; continue
        if c in vowels:
            out.append("u" if c == "ü" else c)
        elif c in "bv":
            out.append("b")
        elif c == "c":
            out.append("θ" if nx in ("e", "i") else "k")
        elif c == "z":
            out.append("θ")
        elif c == "g":
            out.append("x" if nx in ("e", "i") else "ɡ")
        elif c == "j":
            out.append("x")
        elif c == "ñ":
            out.append("ɲ")
        elif c == "y":
            out.append("i" if not nx or nx not in vowels else "ʝ")
        elif c == "r":
            out.append("r" if i == 0 or w[i - 1] in "nls" else "ɾ")
        elif c == "x":
            out += ["k", "s"]
        elif c in "pdtkfslmnw":
            out.append(c)
        i += 1
    return out


# ---------------------------------------------------------------- German
DE_GROUPS = {
    "a": "a aː ɐ ä", "e": "e eː ɛ ɛː e̞", "ə": "ə ɛ e ɐ", "i": "i iː ɪ", "o": "o oː ɔ o̞", "u": "u uː ʊ",
    "ɛ": "ɛ ɛː e eː", "ø": "ø øː œ œː", "y": "y yː ʏ i", "aɪ": "aɪ ai a", "aʊ": "aʊ au a", "ɔʏ": "ɔø ɔɪ ɔ oɪ",
    "ɐ": "ɐ ə a ʁ", "b": "b p", "d": "d t", "ɡ": "ɡ k", "p": "p pʰ b", "t": "t tʰ d", "k": "k kʰ ɡ",
    "f": "f v", "v": "v f w ʋ", "s": "s z", "z": "z s", "ʃ": "ʃ ʂ", "ç": "ç x ʃ ɕ", "x": "x χ ç h", "h": "h",
    "j": "j i", "l": "l ɫ", "m": "m", "n": "n", "ŋ": "ŋ n", "ʁ": "ʁ r ɾ ɹ χ ɐ", "ts": "ts tsʰ s", "pf": "pf f",
}
DE_VOWELS = "aeiouäöüy"


def de_sounds(word):
    w = re.sub(r"[^a-zäöüß]", "", word.lower())
    out, i = [], 0
    while i < len(w):
        rest = w[i:]
        prev = w[i - 1] if i else ""
        end = i + 1 == len(w)
        if rest.startswith("sch"):
            out.append("ʃ"); i += 3; continue
        if i == 0 and rest[:2] in ("st", "sp"):
            out += ["ʃ", rest[1]]; i += 2; continue
        if rest.startswith("tsch"):
            out += ["t", "ʃ"]; i += 4; continue
        if rest.startswith("ch"):
            out.append("x" if prev in ("a", "o", "u") or w[i - 2:i] == "au" else "ç"); i += 2; continue
        if rest.startswith("ig") and i + 2 == len(w):
            out += ["i", "ç"]; i += 2; continue
        if rest[:2] in ("ei", "ai"):
            out.append("aɪ"); i += 2; continue
        if rest[:2] in ("eu", "äu"):
            out.append("ɔʏ"); i += 2; continue
        if rest[:2] == "au":
            out.append("aʊ"); i += 2; continue
        if rest[:2] == "ie":
            out.append("i"); i += 2; continue
        if rest[:2] == "er" and i + 2 == len(w) and i > 0:
            out.append("ɐ"); i += 2; continue
        if rest[:2] == "ng":
            out.append("ŋ"); i += 2; continue
        if rest[:2] == "nk":
            out += ["ŋ", "k"]; i += 2; continue
        if rest[:2] in ("pf",):
            out.append("pf"); i += 2; continue
        if rest[:2] in ("ph",):
            out.append("f"); i += 2; continue
        if rest[:2] == "th":
            out.append("t"); i += 2; continue
        if rest[:2] == "qu":
            out += ["k", "v"]; i += 2; continue
        if rest[:2] in ("ck",):
            out.append("k"); i += 2; continue
        if rest[:2] == "dt":
            out.append("t"); i += 2; continue
        if rest[:2] == "tz":
            out.append("ts"); i += 2; continue
        if len(rest) > 1 and rest[0] == rest[1] and rest[0] not in DE_VOWELS:
            i += 1; continue                                  # double consonant = one sound
        c = rest[0]
        if c == "h" and prev and prev in DE_VOWELS:
            i += 1; continue                                  # silent h after a vowel (gehen, Bahn)
        if c in DE_VOWELS:
            if c == "e" and end and i > 0:
                out.append("ə")
            elif c == "e" and rest[:2] in ("en", "el") and i + 2 == len(w) and i > 0:
                out.append("ə")
            else:
                out.append({"ä": "ɛ", "ö": "ø", "ü": "y", "y": "y"}.get(c, c))
            if len(rest) > 1 and rest[1] == c:                # aa, ee, oo = one long vowel
                i += 1
        elif c == "s":
            out.append("z" if len(rest) > 1 and rest[1] in DE_VOWELS and (i == 0 or prev in DE_VOWELS + "lnmr") else "s")
        elif c == "e" and prev == "e":
            pass
        elif c == "ß":
            out.append("s")
        elif c == "z":
            out.append("ts")
        elif c == "w":
            out.append("v")
        elif c == "v":
            out.append("f")
        elif c == "j":
            out.append("j")
        elif c == "r":
            out.append("ɐ" if (end or (len(rest) > 1 and rest[1] not in DE_VOWELS)) and prev and prev in DE_VOWELS else "ʁ")
        elif c in "bdg" and (end or (len(rest) > 1 and rest[1] not in DE_VOWELS + "lr")):
            out.append({"b": "p", "d": "t", "g": "k"}[c])     # final devoicing: Hund = [hʊnt]
        elif c == "g":
            out.append("ɡ")
        elif c == "x":
            out += ["k", "s"]
        elif c in "bdpktfhlmn":
            out.append(c)
        elif c == "c":
            out.append("k")
        i += 1
    return out


# ---------------------------------------------------------------- Japanese
JA_GROUPS = {
    "a": "a aː ɑ ɐ", "i": "i iː ɪ", "u": "ɯ ɯᵝ u ɨ ʉ", "e": "e eː e̞ ɛ", "o": "o oː ɔ o̞",
    "k": "k kʲ ɡ", "ɡ": "ɡ ŋ ɣ k", "s": "s z", "ɕ": "ɕ ʃ s", "z": "z dz s", "dʑ": "dʑ dʒ ʑ ʒ", "t": "t d",
    "tɕ": "tɕ tʃ", "ts": "ts s", "d": "d t ɾ", "n": "n ɲ", "ɲ": "ɲ n nʲ", "h": "h x", "ç": "ç h ɕ", "ɸ": "ɸ h f",
    "b": "b β", "p": "p", "m": "m", "j": "j i", "ɾ": "ɾ r l d", "w": "w ɰ u", "ɴ": "ɴ n ŋ m ɲ",
}
_K = {"カ": "k a", "キ": "k i", "ク": "k u", "ケ": "k e", "コ": "k o", "ガ": "ɡ a", "ギ": "ɡ i", "グ": "ɡ u", "ゲ": "ɡ e",
      "ゴ": "ɡ o", "サ": "s a", "シ": "ɕ i", "ス": "s u", "セ": "s e", "ソ": "s o", "ザ": "z a", "ジ": "dʑ i", "ズ": "z u",
      "ゼ": "z e", "ゾ": "z o", "タ": "t a", "チ": "tɕ i", "ツ": "ts u", "テ": "t e", "ト": "t o", "ダ": "d a", "ヂ": "dʑ i",
      "ヅ": "z u", "デ": "d e", "ド": "d o", "ナ": "n a", "ニ": "ɲ i", "ヌ": "n u", "ネ": "n e", "ノ": "n o", "ハ": "h a",
      "ヒ": "ç i", "フ": "ɸ u", "ヘ": "h e", "ホ": "h o", "バ": "b a", "ビ": "b i", "ブ": "b u", "ベ": "b e", "ボ": "b o",
      "パ": "p a", "ピ": "p i", "プ": "p u", "ペ": "p e", "ポ": "p o", "マ": "m a", "ミ": "m i", "ム": "m u", "メ": "m e",
      "モ": "m o", "ヤ": "j a", "ユ": "j u", "ヨ": "j o", "ラ": "ɾ a", "リ": "ɾ i", "ル": "ɾ u", "レ": "ɾ e", "ロ": "ɾ o",
      "ワ": "w a", "ヲ": "o", "ア": "a", "イ": "i", "ウ": "u", "エ": "e", "オ": "o", "ン": "ɴ", "ヴ": "b u"}
_SMALL = {"ャ": "a", "ュ": "u", "ョ": "o"}


def ja_sounds(word):
    from coach.foreign import kana
    k = kana(word)
    out = []
    for i, ch in enumerate(k):
        if ch in _SMALL and out:                      # キャ = kʲa: drop the i, add the glide
            if out[-1] == "i":
                out.pop()
            if out and out[-1] not in ("ɕ", "tɕ", "dʑ"):
                out.append("j")
            out.append(_SMALL[ch])
        elif ch in ("ー", "ッ"):
            continue                                  # long vowel / doubled consonant: timing, not a new sound
        elif ch in _K:
            out += _K[ch].split()
    return out


LANG = {"es": (es_sounds, ES_GROUPS), "de": (de_sounds, DE_GROUPS), "ja": (ja_sounds, JA_GROUPS)}
WRONG_GOP = -4.0
CLEAR_WORD = 0.80
INDEX_POINTS = ([0.0, 0.55, 0.70, 0.78, 0.80, 0.85, 0.92, 1.0], [10, 25, 50, 68, 78, 88, 96, 100])   # Korean, PROVISIONAL
# Tuned 2026-11-29 (evaluate/tune.py) on SPLLOC (es) and LeaP (de): beginners ~40, natives ~96.
POINTS_BY = {"es": ([0.622, 0.772, 0.819, 0.865, 1.0], [10, 40, 70, 96, 100]),
             "de": ([0.584, 0.734, 0.834, 0.935, 1.0], [10, 40, 70, 96, 100])}


def score_of(index, lang):
    return int(round(np.interp(index, *POINTS_BY.get(lang, INDEX_POINTS))))


def check(words, logprobs, lang):
    from coach import pronunciation as P
    from coach.fluency import FILLERS, clean
    sounds_of, groups = LANG[lang]
    cache = {}

    def ids(label):
        if label not in cache:
            cache[label] = [P._phone2id[s] for s in groups.get(label, label).split() if s in P._phone2id]
        return cache[label]
    back = {}
    for label, syms in groups.items():
        for s in syms.split():
            back.setdefault(s, label)
    lp_all = logprobs.numpy()
    segments, cur = [], []
    for w in words:
        labels = [] if clean(w["word"]) in FILLERS else [x for x in sounds_of(w["word"]) if ids(x)]
        if not labels:
            segments.append(cur); cur = []
            continue
        if cur and w["start"] - cur[-1][0]["end"] > 0.25:
            segments.append(cur); cur = []
        cur.append((w, labels))
    segments.append(cur)
    saved = P.group_ids
    P.group_ids = ids
    results = []
    try:
        for seg in filter(None, segments):
            a = max(0, int((seg[0][0]["start"] - 0.1) / P.FRAME))
            b = min(len(lp_all), int((seg[-1][0]["end"] + 0.1) / P.FRAME) + 1)
            labels = [x for _, lab in seg for x in lab]
            lp = lp_all[a:b]
            frames = P.force_align(lp, labels)
            if frames is None:
                continue
            sounds = []
            for lab, (f0, f1) in zip(labels, frames):
                seg_lp = lp[f0:f1 + 1]
                gid = ids(lab)
                gop = float(np.mean(np.logaddexp.reduce(seg_lp[:, gid], axis=1) - seg_lp[:, 1:].max(1)))
                best = int(seg_lp[:, 1:].sum(0).argmax()) + 1
                ok = best in gid or gop > WRONG_GOP
                sounds.append({"expected": lab, "heard": lab if ok else back.get(P._id2phone[best], P._id2phone[best]),
                               "ok": ok, "gop": round(gop, 2)})
            k = 0
            for w, lab in seg:
                results.append({"word": w["word"], "start": w["start"], "prob": w.get("probability"),
                                "sounds": sounds[k:k + len(lab)]})
                k += len(lab)
    finally:
        P.group_ids = saved
    return results


def analyse(path, words, lang):
    from coach import korean_pron as K
    from coach import pronunciation as P
    results = check(words, P.hear_phonemes(P.load_audio(path)), lang)
    m = K.raw_measures(results, words)
    if not m:
        return None
    index = 0.30 * m["right"] + 0.50 * m["clear"] + 0.20 * (1 + m["gop"] / 10)
    return {"score": score_of(index, lang), "index": round(index, 3), "measures": m,
            "mistakes": [{"expected": e, "heard": h, "words": list(dict.fromkeys(ws))[:4], "count": len(ws)}
                         for (e, h), ws in K.common_mistakes(results)],
            "words": [{"word": r["word"], "ok": all(s["ok"] for s in r["sounds"]),
                       "wrong": [s["expected"] for s in r["sounds"] if not s["ok"]]} for r in results]}
