"""Turn the downloaded YouTube audio (Korean learners) into samples/yt<id>_1.ogg and write samples/levels_ko.json.
Internal tuning only: samples/ is not in git, and all yt* files are deleted after tuning.

Also lists the user's own Korean samples (no official level) and the native Zeroth-Korean clips (C2).
Levels from YouTube titles are rough guesses (see evaluate/yt_korean_pick.py).

Usage: python evaluate/import_yt_korean.py D:/speakoff_samples/ko_yt
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.media import to_audio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
TOPIK_CEFR = {1: "A1", 2: "A2", 3: "B1", 4: "B2", 5: "C1", 6: "C2"}
USER_KO = ["normurod_2", "sherzodbek_1", "rahimjon_2", "rahimjon_3"]


def main(folder):
    folder = Path(folder)
    picked = {p["id"]: p for p in json.loads((folder / "picked.json").read_text(encoding="utf-8"))}
    lv_path = SAMPLES / "levels_ko.json"                 # add to an earlier import instead of replacing it
    levels = json.loads(lv_path.read_text(encoding="utf-8")) if lv_path.exists() else {}
    for f in sorted((folder / "audio").glob("*.*")):
        if f.suffix in (".part", ".ytdl") or f.stem not in picked:
            continue
        p = picked[f.stem]
        sample = f"yt{f.stem.replace('-', '_')}_1"
        if sample in levels:
            continue
        try:
            to_audio(f, SAMPLES / f"{sample}.ogg", 240)
        except Exception as e:
            print("skip", f.name, e)
            continue
        lv = p["level"]
        cefr = TOPIK_CEFR.get(lv.get("topik")) or lv.get("cefr")
        levels[sample] = {"lang": "ko", "group": "youtube", "cefr": cefr, "level_basis": lv["basis"],
                          "title": p["title"], "seconds": p["duration"], "source": f"YouTube {p['id']}"}
    for name in USER_KO:
        if (SAMPLES / f"{name}.ogg").exists():
            levels[name] = {"lang": "ko", "group": "user", "cefr": None, "level_basis": "user's own sample"}
    for i in range(1, 7):
        if (SAMPLES / f"native_{i}.ogg").exists():
            levels[f"native_{i}"] = {"lang": "ko", "group": "native", "cefr": "C2", "level_basis": "native (read)"}
    (SAMPLES / "levels_ko.json").write_text(json.dumps(levels, indent=1, ensure_ascii=False), encoding="utf-8")
    counts = {}
    for v in levels.values():
        counts[v["cefr"]] = counts.get(v["cefr"], 0) + 1
    print(len(levels), "Korean samples", counts)


if __name__ == "__main__":
    main(sys.argv[1])
