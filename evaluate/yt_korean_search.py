"""Find YouTube videos of non-native speakers talking in Korean (or any language, with a queries file; tuning only).

Searches with YouTube's under-4-minutes filter, reads each video's metadata and keeps videos of 30 s - 5 min.
Writes the candidate list for review. Audio is used only to tune scoring, kept off GitHub, and deleted after.

Usage: python evaluate/yt_korean_search.py D:/speakoff_samples/ko_yt/candidates.json
"""
import json
import sys
from pathlib import Path
from urllib.parse import quote

import yt_dlp

QUERIES = [
    "외국인 한국어 말하기", "외국인 한국어 자기소개", "외국인 유학생 한국어 인터뷰", "한국어 말하기 대회 외국인",
    "외국인 한국어 스피킹", "한국어 학습자 말하기", "토픽 말하기 시험 답변", "TOPIK speaking test answer",
    "TOPIK speaking practice", "speaking Korean as a foreigner", "my Korean speaking level",
    "Korean learner speaking Korean", "learning Korean progress speaking", "only speaking Korean vlog",
    "Korean speaking practice self introduction", "foreigner speaks Korean", "외국인 한국어 브이로그",
    "외국인 한국 생활 한국어로", "한국어 공부 1년 말하기", "Korean language student presentation",
]
SP = "EgIYAQ%3D%3D"                 # YouTube filter: under 4 minutes (any license; internal tuning only, deleted after)
PER_QUERY = 60


def main(out):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ids = {}
    flat = {"quiet": True, "extract_flat": True, "playlistend": PER_QUERY, "skip_download": True}
    with yt_dlp.YoutubeDL(flat) as y:
        for q in QUERIES:
            try:
                r = y.extract_info(f"https://www.youtube.com/results?search_query={quote(q)}&sp={SP}", download=False)
            except Exception as e:
                print("search failed", q, e)
                continue
            n = 0
            for e in r.get("entries") or []:
                if e.get("id") and len(e["id"]) == 11:
                    ids.setdefault(e["id"], q)
                    n += 1
            print(f"{q}: {n}", flush=True)
    print("unique", len(ids), flush=True)
    keep = []
    full = {"quiet": True, "skip_download": True}
    with yt_dlp.YoutubeDL(full) as y:
        for vid, q in ids.items():
            try:
                m = y.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False)
            except Exception:
                continue
            lic = m.get("license") or ""
            dur = m.get("duration") or 0
            if not 30 <= dur <= 300:
                continue
            keep.append({"id": vid, "title": m.get("title"), "channel": m.get("channel"), "duration": dur,
                         "license": lic, "language": m.get("language"), "query": q,
                         "description": (m.get("description") or "")[:300], "url": m.get("webpage_url")})
            print(len(keep), vid, dur, m.get("title"), flush=True)
    out.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
    print("kept", len(keep))


if __name__ == "__main__":
    if len(sys.argv) > 2:                     # optional: a file with one search per line
        QUERIES[:] = [q.strip() for q in Path(sys.argv[2]).read_text(encoding="utf-8").splitlines() if q.strip()]
    main(sys.argv[1])
