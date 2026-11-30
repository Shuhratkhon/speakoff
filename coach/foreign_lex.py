"""Vocabulary level and grammar range for Spanish, German and Japanese (phase 2, 2026-11-26).

Words: spaCy small models for Spanish and German (es_core_news_sm, de_core_news_sm, MIT), MeCab + UniDic-lite for
Japanese (fugashi, BSD). Word level: there are no free official word lists for DELE / Goethe / JLPT speaking that can
be used in an app, so the level comes from how common the word is in each language (wordfreq, Apache-2.0 code, data
CC BY-SA 4.0; Zipf scale: 6 = "the", 3 = about once in a million words):
  1 beginner      Zipf >= 4.8   (casa, Haus, 家)
  2 intermediate  Zipf 4.0-4.8  (aprovechar, gemütlich, 懐かしい)
  3 advanced      Zipf 2.5-4.0
Rarer words, names and numbers are left out, like rare words and names in the English check.
Grammar range = share of sentences with a subordinate clause (porque, que, cuando / weil, dass, der... /
から, ので, けど, たら ...), like the English and Korean checks.
"""

import math
import re
import unicodedata

SPACY = {"es": "es_core_news_sm", "de": "de_core_news_sm"}
CONTENT = {"NOUN", "VERB", "ADJ", "ADV"}
BEGINNER, INTERMEDIATE, RARE = 4.8, 4.0, 2.5
# Japanese: UniDic part of speech -> the universal tags used above
JA_POS = {"名詞": "NOUN", "動詞": "VERB", "形容詞": "ADJ", "形状詞": "ADJ", "副詞": "ADV", "助詞": "ADP",
          "助動詞": "AUX", "代名詞": "PRON", "接続詞": "CCONJ", "連体詞": "DET", "感動詞": "INTJ", "補助記号": "PUNCT",
          "記号": "PUNCT", "接頭辞": "X", "接尾辞": "X", "空白": "SPACE"}
JA_LINKS = {"から", "ので", "けど", "けれど", "けれども", "のに", "たら", "ば", "ながら", "し", "と", "ても", "でも", "が"}
DE_SUB = {"KOUS", "KOUI", "PRELS", "PRELAT", "PWAV"}        # weil, dass, um...zu, der/die (relative), wo, wie

_nlp = {}
_freq = {}


def nlp(lang):
    if lang not in _nlp:
        import spacy
        _nlp[lang] = spacy.load(SPACY[lang], exclude=["ner"])
    return _nlp[lang]


class Tok:
    __slots__ = ("text", "lemma", "pos", "tag", "morph", "dep")

    def __init__(self, text, lemma, pos, tag="", morph="", dep=""):
        self.text, self.lemma, self.pos, self.tag, self.morph, self.dep = text, lemma, pos, tag, morph, dep

    def key(self):
        return (self.text.lower(), self.pos)


def _ja_tok(w):
    f = w.feature
    pos = JA_POS.get(f.pos1, "X")
    if f.pos1 == "名詞" and f.pos2 == "固有名詞":
        pos = "PROPN"
    elif f.pos1 == "名詞" and f.pos2 == "数詞":
        pos = "NUM"
    lemma = f.lemma if f.lemma and f.lemma != "*" else w.surface
    lemma = re.sub(r"-.*$", "", lemma)                   # UniDic: 行く-可能 -> 行く
    return Tok(w.surface, lemma, pos, f.pos2 or "", f.cType or "", "")


def sentences(text, lang):
    """[[Tok, ...], ...] one list per sentence."""
    if lang == "ja":
        from coach.foreign import tagger
        out = []
        for s in re.split(r"(?<=[。？！?!])", text):
            if s.strip():
                out.append([_ja_tok(w) for w in tagger()(s)])
        return out
    doc = nlp(lang)(text)
    return [[Tok(t.text, t.lemma_, t.pos_, t.tag_, str(t.morph), t.dep_) for t in s] for s in doc.sents]


def tokens(text, lang):
    return [t for s in sentences(text, lang) for t in s]


def words(text, lang):
    return [t for t in tokens(text, lang) if t.pos not in ("PUNCT", "SPACE")]


def zipf(word, lang):
    if lang not in _freq:
        import wordfreq
        _freq[lang] = wordfreq.get_frequency_dict(lang)
    f = _freq[lang].get(word.lower()) or _freq[lang].get(word)
    return math.log10(f) + 9 if f else 0.0


def level_of(t, lang):
    z = zipf(t.lemma, lang) or zipf(t.text, lang)
    if z < RARE:
        return None
    return 1 if z >= BEGINNER else 2 if z >= INTERMEDIATE else 3


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _shown(t, lang):
    """The word as shown to the player: the dictionary form when the small lemmatiser got it right
    (Spanish verbs end in -ar/-er/-ir, German ones in -n), else the word as said."""
    if lang == "ja":                      # UniDic lemmas look odd to learners (婆, 積り): show the word as said,
        return t.lemma if t.pos in ("VERB", "ADJ") and t.text != t.lemma else t.text   # verbs in dictionary form
    lem = t.lemma if lang == "de" and t.pos == "NOUN" else t.lemma.lower()
    if zipf(lem, lang) < zipf(t.text, lang) - 1:      # a lemmatiser slip (jugamos -> "jugamo")
        return t.text.lower() if not (lang == "de" and t.pos == "NOUN") else t.text
    if t.pos == "VERB" and ((lang == "es" and not lem.endswith(("ar", "er", "ir", "ír"))) or
                            (lang == "de" and not lem.endswith("n"))):
        return t.text.lower()
    return lem


def vocabulary_stats(text, lang):
    toks = [t for t in tokens(text, lang) if t.pos in CONTENT and len(t.text) > (0 if lang == "ja" else 1)]
    graded = [(_shown(t, lang), level_of(t, lang)) for t in toks]
    graded = [(w, lv) for w, lv in graded if lv]
    n = max(len(graded), 1)
    lemmas = [t.lemma.lower() for t in toks]
    from coach.level import mattr
    return {
        "b1_plus": round(100 * sum(lv >= 2 for _, lv in graded) / n, 1),
        "b2_plus": round(100 * sum(lv >= 3 for _, lv in graded) / n, 1),
        "variety": round(mattr(lemmas), 3) if lemmas else 0,
        "levels": {"beginner": sum(lv == 1 for _, lv in graded), "intermediate": sum(lv == 2 for _, lv in graded),
                   "advanced": sum(lv == 3 for _, lv in graded)},
        "advanced_words": sorted({w for w, lv in graded if lv >= 3}),
        "b1_words": sorted({w for w, lv in graded if lv == 2}),
    }


def _complex(sent, lang):
    if lang == "ja":
        if any(t.pos == "ADP" and t.tag == "接続助詞" and t.text in JA_LINKS for t in sent):
            return True
        pairs = {(x.text, y.text) for x, y in zip(sent, sent[1:])}
        return bool(pairs & {("の", "で"), ("の", "に"), ("ん", "で")})      # ので / のに (UniDic splits them)
    if lang == "de":
        return any(t.tag in DE_SUB for t in sent)
    return any(t.pos == "SCONJ" or "PronType=Rel" in t.morph or t.dep in ("advcl", "ccomp", "acl", "csubj")
               for t in sent)


def grammar_range(text, lang):
    sents = [s for s in sentences(text, lang) if any(t.pos not in ("PUNCT", "SPACE") for t in s)]
    n_complex = sum(_complex(s, lang) for s in sents)
    n = max(len(sents), 1)
    return {"sentences": len(sents), "complex": n_complex, "complex_percent": round(100 * n_complex / n, 1)}
