"""Pick the YouTube candidates that look like a non-native speaker talking Korean themselves (not lessons, news,
listen-and-repeat drills or native teachers), and guess a rough level from the title. Internal tuning only.

Usage: python evaluate/yt_korean_pick.py D:/speakoff_samples/ko_yt
"""
import json
import re
import sys
from pathlib import Path

DROP = re.compile(
    r"lesson|learn korean|learn real|how to|phrases?|vocab|grammar|listening|listen|repeat|shadowing|dialog|"
    r"conversation practice|eps[ -]?topik|practice test|skill test|reading|ielts|toeic|토익|토스|오픽|아이엘츠|"
    r"뉴스|news|arirang|연합|kbs|ebs|kbc|ytn|mbc|sbs|jtbc|보도|시상식|winners|bts|kpop|k-pop|song|노래|drama|드라마|"
    r"for beginners|course|강의|수업|교재|과\b|챕터|chapter|day \d+|verb|translation|subtitles? only|story|"
    r"naturalization|귀화|teacher|선생님|tips|study plan|study with me|asmr|reaction|travel|여행|mukbang|먹방",
    re.I)
KEEP = re.compile(
    r"외국인|foreigner|유학생|international student|my korean|speaking korean|speak korean|korean speaking|"
    r"자기\s?소개|self[- ]?introduc|말하기 대회|speaking contest|speech contest|korean progress|months? of|"
    r"weeks? of|years? of|after \d|challenge|only korean|in korean|한국어로|한국말|topik|토픽", re.I)


def level_guess(title):
    t = title.lower()
    m = re.search(r"topik\s*(\d)\s*(급|level)?|토픽\s*(\d)\s*급|(\d)\s*급", t)
    if m:
        n = int(next(g for g in m.groups() if g and g.isdigit()))
        if 1 <= n <= 6:
            return {"topik": n, "basis": "title TOPIK"}
    for word, cefr in (("초급", "A2"), ("중급", "B1"), ("고급", "B2-C1")):     # contest divisions name the level
        if word in t:
            return {"cefr": cefr, "basis": f"title says {word}"}
    if re.search(r"말하기 대회|speaking contest|speech contest|대상|우수상|최우수", t):
        return {"cefr": "B2-C1", "basis": "speech contest (often a prepared speech)"}
    m = re.search(r"(\d+)\s*(day|days|일|week|weeks|주)", t)
    if m:
        return {"cefr": "A1", "basis": "days/weeks of study"}
    m = re.search(r"(\d+)\s*(month|months|개월|달)", t)
    if m:
        n = int(m.group(1))
        return {"cefr": "A1" if n <= 6 else "A2", "basis": f"{n} months of study"}
    m = re.search(r"(\d+)\s*(year|years|년)", t)
    if m and int(m.group(1)) < 20:
        n = int(m.group(1))
        return {"cefr": "A2" if n <= 1 else "B1" if n <= 3 else "B2", "basis": f"{n} years of study"}
    if re.search(r"beginner|초급|can't speak|cant speak", t):
        return {"cefr": "A1-A2", "basis": "title says beginner"}
    if re.search(r"fluent|advanced|고급|유창", t):
        return {"cefr": "C1", "basis": "title says fluent"}
    return {"cefr": None, "basis": "unknown"}


def main(folder):
    folder = Path(folder)
    cands = json.loads((folder / "candidates.json").read_text(encoding="utf-8"))
    picked = []
    for v in cands:
        title = v["title"] or ""
        text = f"{title} {v.get('channel') or ''}"
        if DROP.search(text) or not KEEP.search(title):
            continue
        picked.append({**v, "level": level_guess(title)})
    (folder / "picked.json").write_text(json.dumps(picked, ensure_ascii=False, indent=1), encoding="utf-8")
    known = sum(1 for p in picked if p["level"]["basis"] != "unknown")
    print(len(cands), "candidates ->", len(picked), "picked,", known, "with a level hint")
    for p in picked[:40]:
        print(p["duration"], p["level"].get("topik") or p["level"].get("cefr"), "|", p["title"][:80])


if __name__ == "__main__":
    main(sys.argv[1])
