"""Grammar check for Spanish, German and Japanese (phase 2, 2026-11-26). The same free model as Korean
(Qwen3-1.7B, Apache 2.0, coach/korean_grammar.py) corrects each sentence with a strict prompt in that language; then a
trust filter keeps only real grammar fixes, so a learner is not told a correct sentence is wrong:
  * accents, capitals and punctuation come from the speech recogniser, not from the speaker -> never a mistake
  * the content words (nouns, verbs, adjectives, adverbs) must stay the same: a fix changes forms, not the words
  * spoken style is not grammar: an added or dropped subject pronoun (yo / ich), tú <-> usted, du <-> Sie,
    Japanese plain <-> polite endings (だ / です, る / ます), は <-> が, a dropped Japanese particle put back
  * the model must not find the corrected sentence much less natural (its own log-probability, MIN_GAIN)
  * the model must accept its own correction: corrected once more, the sentence stays the same (a wrong
    "fix" such as "Letztes Jahr bin ich ... gearbeitet" gets changed again, so it is dropped)
Measured on evaluate/ml_grammar_testset.py (evaluate/ml_grammar_eval.py).
"""

import difflib
import os
import re
from collections import Counter

from coach import korean_grammar as kg
from coach.foreign_lex import sentences, strip_accents

SYSTEM = {
    "es": ("Eres profesor de español. Recibes una frase dicha por un estudiante de español. Corrige SOLO los errores "
           "de gramática (concordancia, género, artículos, preposiciones, tiempos y formas verbales, ser/estar). "
           "Si no hay errores, escribe la frase igual. No cambies las palabras ni el sentido. Escribe solo la frase."),
    "de": ("Du bist Deutschlehrer. Du bekommst einen Satz, den ein Deutschlerner gesagt hat. Korrigiere NUR "
           "Grammatikfehler (Artikel, Kasus, Endungen, Verbformen, Perfekt mit haben/sein, Wortstellung). Wenn es keine "
           "Fehler gibt, schreib den Satz unverändert. Ändere keine Wörter und nicht den Sinn. Schreib nur den Satz."),
    "ja": ("あなたは日本語の先生です。日本語学習者が話した文を受け取ったら、文法の間違い（助詞、活用、時制、"
           "敬語）だけを直した文を出力します。間違いがなければ、そのまま出力します。言葉と意味はできるだけ変えず、"
           "説明なしで文を一つだけ出力します。"),
}
SHOTS = {
    "es": [("Ayer yo voy al cine con mis amiga.", "Ayer yo fui al cine con mis amigas."),
           ("Mi hermana es muy cansada hoy.", "Mi hermana está muy cansada hoy."),
           ("Me gusta mucho leer libros.", "Me gusta mucho leer libros.")],
    "de": [("Gestern ich habe ins Kino gegangen.", "Gestern bin ich ins Kino gegangen."),
           ("Ich wohne mit meine Schwester.", "Ich wohne mit meiner Schwester."),
           ("Ich lese gern Bücher.", "Ich lese gern Bücher.")],
    "ja": [("昨日友達に映画を見ます。", "昨日友達と映画を見ました。"),
           ("この部屋は静かじゃないでした。", "この部屋は静かじゃなかったです。"),
           ("私はコーヒーが好きです。", "私はコーヒーが好きです。")],
}
REFUSE = {"es": ("lo siento", "no puedo", "como modelo"), "de": ("es tut mir leid", "ich kann nicht", "als ki"),
          "ja": ("申し訳", "できません", "AI")}
MAX_CHANGE = 0.5
MIN_GAIN = -3.0         # the correction may be at most this much less likely than what was said (like Korean)
STYLE_GAIN = 8.0        # a style-only change still counts when the original is clearly wrong
CONTENT = {"NOUN", "PROPN", "VERB", "ADJ", "ADV", "NUM"}
SUBJ = {"es": {"yo", "tú", "él", "ella", "nosotros", "nosotras", "vosotros", "ellos", "ellas", "usted", "ustedes"},
        "de": set(), "ja": {"私", "僕", "俺", "わたし", "私たち"}}
ADDRESS = {"es": {"tú", "usted", "te", "le", "tu", "su", "ti"}, "de": {"du", "sie", "dir", "ihnen", "dich", "dein", "ihr"},
           "ja": set()}
JA_POLITE = {"です", "ます", "だ", "でし", "まし", "でしょ", "だろ"}
JA_TOPIC = {"は", "が"}
DEBUG = os.environ.get("SC_GRAMMAR_DEBUG") == "1"


def _norm(s):
    return re.sub(r"[\s.,!?¡¿;:…\"'«»„“”。、？！「」]", "", strip_accents(s).lower())


def _words(sent):
    return [t for t in sent if t.pos not in ("PUNCT", "SPACE")]


def _same_stems(extra_a, extra_b):
    """The leftover content words pair up by their first 3 letters (como / comí, vienes / vengas: the lemmatiser
    does not always know a learner's wrong form)."""
    def stem(w):                     # Japanese: the kanji of the verb (始まる / 始める: intransitive vs transitive)
        return w[:1] if "一" <= w[:1] <= "鿿" else strip_accents(w)[:3]
    left = [stem(w) for w in extra_a.elements()]
    right = [stem(w) for w in extra_b.elements()]
    return len(left) == len(right) and sorted(left) == sorted(right)


# a present -> past "fix" is only trusted when the sentence says it is about the past
PAST_WORDS = {
    "es": ("ayer", "anoche", "pasado", "pasada", "hace ", "cuando era", "de niño", "de pequeño", "una vez", "el otro día"),
    "de": ("gestern", "letzte", "letzten", "letztes", "vorgestern", "früher", "als ich", "damals", "vor "),
    "ja": ("昨日", "先週", "先月", "去年", "昨年", "前", "時", "ころ", "頃", "昔", "おととい"),
}


def _invented_past(a, b, said, lang):
    """True when the correction only moves verbs from the present into the past with no past word in the sentence
    ("El domingo preparo la comida" = a habit, correct)."""
    if any(w in said.lower() for w in PAST_WORDS[lang]):
        return False
    if lang == "ja":
        return any(t.lemma == "た" for t in b) and not any(t.lemma == "た" for t in a)
    # the small spaCy models mis-tag learner verbs (preparé = "future", preparo = an adjective), so any changed word
    # that is now tagged past / imperfect / future counts
    def tense(t):
        m = re.search(r"Tense=(\w+)", t.morph)
        return m.group(1) if m else None
    old = {t.text.lower() for t in a}
    new = [t for t in b if t.text.lower() not in old]
    gone = [t for t in a if t.text.lower() not in {x.text.lower() for x in b}]
    return any(tense(t) in ("Past", "Imp", "Fut") for t in new) and not any(tense(t) in ("Past", "Imp") for t in gone)


# German verbs that make the perfect tense with "sein" (movement / change of state); all others take "haben"
DE_SEIN = {"gehen", "fahren", "kommen", "fliegen", "laufen", "reisen", "sein", "werden", "bleiben", "passieren",
           "aufstehen", "einschlafen", "sterben", "wachsen", "umziehen", "ankommen", "abfahren", "schwimmen", "springen",
           "wandern", "fallen", "steigen", "aufwachen", "geschehen", "gelingen", "begegnen", "folgen", "rennen",
           "losfahren", "zurückkommen", "mitkommen", "einsteigen", "aussteigen", "aufwachsen", "spazieren", "joggen",
           "radeln", "segeln", "klettern", "ziehen", "erscheinen", "verschwinden", "landen", "starten", "hinfahren"}


def _de_perfect_ok(a, b):
    """The model likes to put "bin ... gearbeitet" or to turn the present into the perfect: both are wrong fixes."""
    part_a = [t for t in a if "VerbForm=Part" in t.morph]
    part_b = [t for t in b if "VerbForm=Part" in t.morph]
    if part_b and not part_a:
        return False                                  # a new perfect tense the speaker did not use
    aux_a = {t.lemma for t in a if t.pos == "AUX"}
    aux_b = {t.lemma for t in b if t.pos == "AUX"}
    if "sein" in aux_b - aux_a:                        # haben -> sein: only for a verb that takes sein
        return all(t.lemma in DE_SEIN for t in part_b)
    return True


def trusted(said, fixed, lang):
    if any(w.lower() in fixed.lower() for w in REFUSE[lang]):
        return False
    a = _words([t for s in sentences(said, lang) for t in s])
    b = _words([t for s in sentences(fixed, lang) for t in s])
    ca = Counter(t.lemma.lower() for t in a if t.pos in CONTENT)
    cb = Counter(t.lemma.lower() for t in b if t.pos in CONTENT)
    if ca != cb and not _same_stems(ca - cb, cb - ca):   # the model changed the words, not the grammar
        return False

    def style(ts):
        out = []
        # Japanese: the sentence ending after the last verb / adjective / noun (食べる・食べます, だ・です, ね・よ)
        last = max([i for i, t in enumerate(ts) if t.pos in ("VERB", "ADJ", "NOUN", "PROPN", "PRON")] or [-1])
        for i, t in enumerate(ts):
            w = t.text.lower()
            if w in SUBJ[lang] or w in ADDRESS[lang]:
                continue                               # yo fui / fui, tú / usted: style, not grammar
            if lang == "ja" and i > last and (t.lemma in JA_POLITE or t.text in JA_POLITE or t.tag == "終助詞"
                                              or t.text in ("ん", "の")):
                continue                               # plain / polite ending, ね / よ, んです
            if lang == "ja" and t.text in JA_TOPIC and t.pos == "ADP":
                w = "は"
            if lang == "ja" and t.pos == "VERB":
                w = t.lemma                            # 食べ(る) / 食べ(ます): same verb, other style
            out.append(w)
        return out
    if lang == "de" and not _de_perfect_ok(a, b):
        return False
    if _invented_past(a, b, said, lang):
        return False
    gain = kg.logprob(fixed) - kg.logprob(said)
    if style(a) == style(b):
        return gain >= STYLE_GAIN
    wa, wb = Counter(t.text.lower() for t in a), Counter(t.text.lower() for t in b)
    added, removed = wb - wa, wa - wb
    if lang == "ja" and added and not removed and all(t.pos == "ADP" for t in b if t.text.lower() in added):
        return False                                   # a dropped particle put back: normal in spoken Japanese
    return gain >= MIN_GAIN


def category(wrong, right, lang):
    """English category name (translated by coach/feedback.category_name)."""
    a = _words([t for s in sentences(wrong, lang) for t in s]) if wrong.strip() else []
    b = _words([t for s in sentences(right, lang) for t in s]) if right.strip() else []
    if a and b and sorted(t.text.lower() for t in a) == sorted(t.text.lower() for t in b):
        return "word order"
    da = [t for t in a if t.key() not in {x.key() for x in b}]
    db = [t for t in b if t.key() not in {x.key() for x in a}]
    pos = {t.pos for t in da + db}
    if lang == "ja":
        if pos and pos <= {"ADP"}:
            return "particle"
        if any(t.lemma == "た" for t in da + db):
            return "verb tense"
        if pos & {"VERB", "AUX", "ADJ"}:
            return "verb form"
        return "particle" if "ADP" in pos else "word choice"
    if "ADP" in pos:
        return "preposition"
    if "DET" in pos:
        return "article / determiner"
    if "PRON" in pos:
        return "pronoun"
    verbs_a = {t.lemma: t.morph for t in da if t.pos in ("VERB", "AUX")}
    verbs_b = {t.lemma: t.morph for t in db if t.pos in ("VERB", "AUX")}
    if verbs_a or verbs_b:
        same = set(verbs_a) & set(verbs_b)
        if not same:
            return "wrong verb"                       # ser / estar, haben / sein
        lem = next(iter(same))

        def feat(m, name):
            x = re.search(name + r"=\w+", m or "")
            return x.group() if x else None
        ma, mb = verbs_a[lem], verbs_b[lem]
        if feat(ma, "VerbForm") == feat(mb, "VerbForm") == "VerbForm=Fin":
            if feat(ma, "Person") != feat(mb, "Person") or feat(ma, "Number") != feat(mb, "Number"):
                return "subject-verb agreement"
            if feat(ma, "Tense") != feat(mb, "Tense"):
                return "verb tense"
        return "verb form"
    if "NOUN" in pos:
        return "singular/plural"
    if "ADJ" in pos:
        return "adjective form"
    return "word choice"


def _split(s, lang):
    if lang == "ja":
        from coach.foreign_lex import tokens
        return [t.text for t in tokens(s, lang) if t.pos not in ("PUNCT", "SPACE")]
    return s.split()


def mistakes(original, corrected, lang):
    a, b = _split(original, lang), _split(corrected, lang)
    sep = "" if lang == "ja" else " "
    out = []
    ops = [o for o in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes() if o[0] != "equal"]
    if len(ops) > 1 and sorted(map(_norm, a)) == sorted(map(_norm, b)):     # only the order changed (verb position)
        i1, i2, j1, j2 = ops[0][1], ops[-1][2], ops[0][3], ops[-1][4]
        return [{"wrong": sep.join(a[i1:i2]), "right": sep.join(b[j1:j2]), "category": "word order"}]
    for op, i1, i2, j1, j2 in ops:
        wrong, right = sep.join(a[i1:i2]), sep.join(b[j1:j2])
        if _norm(wrong) == _norm(right):
            continue
        out.append({"wrong": wrong, "right": right, "category": category(wrong, right, lang)})
    return out


def check_text(text, lang):
    try:
        return _check_text(text, lang)
    finally:
        if not kg.KEEP_LOADED:
            kg.unload()


def _sent_texts(text, lang):
    if lang == "ja":
        return [s.strip() for s in re.split(r"(?<=[。？！?!])", text) if s.strip()]
    from coach.foreign_lex import nlp
    return [s.text.strip() for s in nlp(lang)(text).sents]


def _check_text(text, lang):
    results = []
    sents = [x for x in _sent_texts(text, lang) if len(_norm(x)) >= (4 if lang == "ja" else 8)]
    fixes = kg.correct_many(sents, SYSTEM[lang], SHOTS[lang])         # all sentences at once (2026-12-09)
    cand = []
    for sent, fixed in zip(sents, fixes):
        if DEBUG and _norm(fixed) != _norm(sent):
            print(f"    [model] {fixed} | gain {kg.logprob(fixed) - kg.logprob(sent):.1f}", flush=True)
        ratio = difflib.SequenceMatcher(a=_norm(sent), b=_norm(fixed)).ratio()
        cand.append(_norm(fixed) != _norm(sent) and ratio >= 1 - MAX_CHANGE and trusted(sent, fixed, lang))
    todo = [f for f, c in zip(fixes, cand) if c]      # the model must accept its own correction (second pass)
    again = iter(kg.correct_many(todo, SYSTEM[lang], SHOTS[lang]))
    for sent, fixed, c in zip(sents, fixes, cand):
        ok = c and _norm(next(again)) == _norm(fixed)
        if not ok:
            results.append({"original": sent, "corrected": sent, "mistakes": []})
            continue
        m = mistakes(sent, fixed, lang)
        results.append({"original": sent, "corrected": fixed if m else sent, "mistakes": m})
    return results
