"""Spanish, German and Japanese mock speaking tests (2026-11-26), built from each language's 1000-question bank, in
the same 3-part engine as the IELTS and TOPIK mocks (server/mock.py):
  Part 1  4 everyday questions (DELE: conversación / Goethe: Teil 1 / JLPT level: 質問に答える)
  Part 2  a "describe / tell about" task with points to cover: 1 minute to prepare, 1-2 minutes to speak
          (DELE: monólogo / Goethe: Teil 2 Präsentation / 説明する)
  Part 3  4 opinion questions (DELE: debate / Goethe: Teil 3 Diskussion / 意見を言う)
JLPT has no speaking part, so the Japanese test is a speaking test scored on the JLPT scale (N5-N1).
Every topic gives two different sets -> 100 sets per language, no question shared between a topic's two sets.
"""

import re

from server import question_bank_de, question_bank_es, question_bank_ja

BANKS = {"es": question_bank_es.TOPICS, "de": question_bank_de.TOPICS, "ja": question_bank_ja.TOPICS}
POINTS = {
    "es": {"story": ["cuándo y dónde fue", "con quién estabas", "qué hiciste", "y por qué lo recuerdas"],
           "intro": ["qué o quién es", "cómo lo conociste", "cómo es", "y por qué te gusta o es importante para ti"]},
    "de": {"story": ["wann und wo es war", "mit wem du dort warst", "was du gemacht hast", "und warum du dich daran erinnerst"],
           "intro": ["was oder wer es ist", "wie du es kennengelernt hast", "wie es ist", "und warum es dir gefällt oder wichtig ist"]},
    "ja": {"story": ["いつ、どこだったか", "誰と一緒だったか", "何をしたか", "そして、どうして覚えているか"],
           "intro": ["何か、誰か", "どうやって知ったか", "どんな特徴があるか", "そして、どうして好きか、大切か"]},
}
# what the examiner says before reading the points (server/app.py, mock voice)
SAY_POINTS = {"es": " Debes hablar de: ", "de": " Du solltest sagen: ", "ja": " 次のことを話してください。"}


def kind(q, lang):
    if lang == "es":
        if re.match(r"¿(Debería|Deberían|Crees|Es mejor|Es importante|Son|Está bien)", q) or re.search(r"opinas|piensas", q):
            return "opinion"
        return "task" if re.match(r"(Describe|Cuenta|Háblame)", q) else "simple"
    if lang == "de":
        if re.match(r"(Sollte|Sollten|Glaubst|Ist es|Sind|Was hältst|Was denkst|Haben|Können|Werden)\b", q):
            return "opinion"
        return "task" if re.match(r"(Beschreib|Erzähl)", q) else "simple"
    if q.endswith("と思いますか。"):
        return "opinion"
    return "task" if q.endswith(("話してください。", "紹介してください。")) else "simple"


def is_story(card, lang):
    if lang == "es":
        return card.startswith("Cuenta")
    if lang == "de":
        return card.startswith("Erzähl")
    return "ときのこと" in card


def _sets(lang):
    out = []
    for i, (topic, qs) in enumerate(BANKS[lang].items()):
        used = set()

        def take(cands, n):
            got = [q for q in cands if q not in used][:n]
            used.update(got)
            return got

        for half in (0, 1):
            by = {k: [q for q in qs if kind(q, lang) == k] for k in ("task", "opinion", "simple")}
            card = (take(by["task"], 1) or take(by["simple"], 1) or take(qs, 1))[0]
            p3 = take(by["opinion"], 4)
            p3 += take(by["simple"] + by["task"], 4 - len(p3))
            p1 = take(by["simple"], 4)
            p1 += take(qs, 4 - len(p1))
            points = POINTS[lang]["story" if is_story(card, lang) else "intro"]
            out.append({"id": f"{lang}_{i}_{half}", "lang": lang, "p1_topic": topic, "p1": p1,
                        "p2": {"title": card, "points": points}, "p3": p3})
    return out


SETS = {lang: _sets(lang) for lang in BANKS}
