"""Pick the YouTube candidates that look like a non-native speaker talking Japanese themselves (not lessons, drills,
anime clips or native teachers), and guess a rough level from the title. Internal tuning only (like Korean,
evaluate/yt_korean_pick.py). Main goal: more BEGINNERS (NINJAL has few).

Usage: python evaluate/yt_japanese_pick.py D:/speakoff_samples/ja_yt
"""
import json
import re
import sys
from pathlib import Path

DROP = re.compile(
    r"lesson|learn japanese|how to|phrases?|vocab|grammar|文法|単語|listening|listen|repeat|shadowing|シャドーイング|"
    r"dialog|practice test|模擬|reading|読解|聴解|ielts|toeic|news|ニュース|nhk|anime|アニメ|song|歌|drama|ドラマ|"
    r"course|講座|授業|教材|chapter|verb|translation|teacher|先生|教師|tips|study plan|study with me|asmr|reaction|"
    r"travel|旅行|mukbang|モッパン|kanji|漢字|hiragana|katakana|ひらがな|カタカナ|app review|textbook|genki|"
    r"minna no nihongo|みんなの日本語|quiz|クイズ|interview with|street interview|街頭|英語|english speaking|"
    r"korean|韓国語|chinese|中国語を|cantonese|german|spanish|スペイン語|英会話|moto\b|podcast|module|kaiwa|jobs?\b|"
    r"business|greetings|words|for beginners|practice for|from scratch|learn |breed|poppy|nijisanji|切り抜き|昭和|"
    r"book|nora|告知|ゲストスピーチ|審査|発表会|集大成|basic japanese|why you|how i|taught me|reviving|"
    r"visa|ep \d|#\d", re.I)
KEEP = re.compile(
    r"外国人|foreigner|留学生|international student|my japanese|speaking japanese|speak japanese|japanese speaking|"
    r"自己紹介|self[- ]?introduc|スピーチ|speech|日本語で|in japanese|only japanese|話してみた|話す|しゃべ|"
    r"months? of|weeks? of|years? of|after \d|\d+\s*(ヶ月|か月|カ月|ヵ月|年|日)|jlpt|n[1-5]\b|"
    r"progress|challenge|level|beginner|初心者|初級|中級|上級", re.I)


def level_guess(title):
    t = title.lower()
    if re.search(r"beginner'?s award|初級の部|初級クラス|\(初級\)|（初級）", t):
        return {"cefr": "A1-A2", "basis": "beginner division"}
    m = re.search(r"(?<![a-z0-9])n\s?([1-5])(?![0-9])|jlpt\s*n?\s?([1-5])", t)
    if m:
        n = int(next(g for g in m.groups() if g))
        return {"cefr": {5: "A1", 4: "A2", 3: "B1", 2: "B2", 1: "C1"}[n], "basis": f"title JLPT N{n}"}
    for word, cefr in (("初級", "A1-A2"), ("初心者", "A1"), ("中級", "B1"), ("上級", "B2-C1")):
        if word in t:
            return {"cefr": cefr, "basis": f"title says {word}"}
    if re.search(r"実習生|特定技能|介護", t) and re.search(r"自己紹介|面接", t):
        return {"cefr": "A1-A2", "basis": "intern / care worker self-introduction (~N4-N5)"}
    if re.search(r"スピーチコンテスト|speech contest|弁論", t):
        return {"cefr": "B2-C1", "basis": "speech contest (often a prepared speech)"}
    if re.search(r"(\d+)\s*(day|days|日間|日目|week|weeks|週間)", t):
        return {"cefr": "A1", "basis": "days/weeks of study"}
    m = re.search(r"(\d+)\s*(month|months|ヶ月|か月|カ月|ヵ月)", t)
    if m:
        n = int(m.group(1))
        return {"cefr": "A1" if n <= 6 else "A2", "basis": f"{n} months of study"}
    m = re.search(r"(\d+)\s*(year|years|年間|年)", t)
    if m and int(m.group(1)) < 20:
        n = int(m.group(1))
        return {"cefr": "A2" if n <= 1 else "B1" if n <= 3 else "B2", "basis": f"{n} years of study"}
    if re.search(r"beginner|can't speak|cant speak|下手", t):
        return {"cefr": "A1-A2", "basis": "title says beginner"}
    if re.search(r"fluent|advanced|ペラペラ|流暢", t):
        return {"cefr": "C1", "basis": "title says fluent"}
    return {"cefr": None, "basis": "unknown"}


def main(folder):
    folder = Path(folder)
    cands, seen = [], set()
    for f in sorted(folder.glob("candidates*.json")):        # all search rounds, without duplicates
        for v in json.loads(f.read_text(encoding="utf-8")):
            if v["id"] not in seen:
                seen.add(v["id"])
                cands.append(v)
    picked = []
    for v in cands:
        title = v["title"] or ""
        if DROP.search(f"{title} {v.get('channel') or ''}") or not KEEP.search(title):
            continue
        lv = level_guess(title)
        if lv["cefr"] is None:                  # no level hint: useless for tuning
            continue
        picked.append({**v, "level": lv})
    (folder / "picked.json").write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf-8")
    counts = {}
    for p in picked:
        counts[p["level"]["cefr"]] = counts.get(p["level"]["cefr"], 0) + 1
    print(len(cands), "candidates ->", len(picked), "picked", counts)
    for p in picked:
        print(p["duration"], p["level"]["cefr"], "|", p["title"][:90])


if __name__ == "__main__":
    main(sys.argv[1])
