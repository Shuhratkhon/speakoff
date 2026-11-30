"""Turn the downloaded YouTube audio (Japanese learners) into samples/ytj<id>_1.ogg and add them to
samples/levels_ja.json (next to the NINJAL clips). Internal tuning only: samples/ is not in git, and all ytj* files
are deleted after tuning. Levels from titles are rough guesses (evaluate/yt_japanese_pick.py).

Usage: python evaluate/import_yt_japanese.py D:/speakoff_samples/ja_yt
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.media import to_audio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"


def japanese_share(path):
    """Share of 30-second windows (up to 4) that Whisper hears as Japanese: many 'my progress' videos are mostly
    English with a little Japanese, and those would be scored as bad Japanese."""
    from faster_whisper import decode_audio

    from coach.transcribe import _multilingual
    m = _multilingual()
    audio = decode_audio(str(path), sampling_rate=16000)
    wins = [audio[i:i + 16000 * 30] for i in range(0, len(audio), 16000 * 30)][:4]
    wins = [w for w in wins if len(w) > 16000 * 10]
    ja = 0
    for w in wins:
        _, info = m.transcribe(w, beam_size=1, without_timestamps=True)
        ja += info.language == "ja"
    return ja / len(wins) if wins else 0


def main(folder):
    folder = Path(folder)
    picked = {p["id"]: p for p in json.loads((folder / "picked.json").read_text(encoding="utf-8"))}
    lv_path = SAMPLES / "levels_ja.json"
    levels = json.loads(lv_path.read_text(encoding="utf-8"))
    added = 0
    for f in sorted((folder / "audio").glob("*.*")):
        if f.suffix in (".part", ".ytdl") or f.stem not in picked:
            continue
        p = picked[f.stem]
        sample = f"ytj{f.stem.replace('-', '_')}_1"
        if sample in levels:
            continue
        share = japanese_share(f)
        if share < 0.75:
            print(f"skip {f.stem} (Japanese in {share:.0%} of the windows) {p['title'][:60]}", flush=True)
            continue
        try:
            to_audio(f, SAMPLES / f"{sample}.ogg", 240)
        except Exception as e:
            print("skip", f.name, e)
            continue
        levels[sample] = {"lang": "ja", "group": "youtube", "cefr": p["level"]["cefr"],
                          "level_basis": p["level"]["basis"], "title": p["title"], "seconds": p["duration"],
                          "source": f"YouTube {p['id']}"}
        added += 1
    lv_path.write_text(json.dumps(levels, indent=1, ensure_ascii=False), encoding="utf-8")
    counts = {}
    for v in levels.values():
        counts[v["cefr"]] = counts.get(v["cefr"], 0) + 1
    print("added", added, "| all Japanese samples", len(levels), counts)


if __name__ == "__main__":
    main(sys.argv[1])
