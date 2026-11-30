"""Download the audio of the picked YouTube videos (internal tuning only; deleted after tuning).

Slow on purpose: a pause between videos, and a long wait if YouTube says the session is rate-limited
(we wait it out; no cookies, no tricks). Resumes: files already on disk are skipped.

Usage: python evaluate/yt_korean_download.py D:/speakoff_samples/ko_yt
"""
import json
import random
import sys
import time
from pathlib import Path

import yt_dlp


def main(folder):
    folder = Path(folder)
    picked = json.loads((folder / "picked.json").read_text(encoding="utf-8"))
    audio = folder / "audio"
    audio.mkdir(exist_ok=True)
    opts = {"quiet": True, "no_warnings": True, "format": "bestaudio[abr<=96]/bestaudio/worst",
            "outtmpl": str(audio / "%(id)s.%(ext)s"), "noplaylist": True}
    done = failed = 0
    for i, v in enumerate(picked, 1):
        if list(audio.glob(f"{v['id']}.*")):
            done += 1
            continue
        for attempt in range(3):
            try:
                with yt_dlp.YoutubeDL(opts) as y:
                    y.download([v["url"]])
                done += 1
                break
            except Exception as e:
                msg = str(e)
                if "rate-limited" in msg or "try again later" in msg:
                    print(f"[{i}] rate-limited, waiting 15 min", flush=True)
                    time.sleep(900)
                    continue
                print(f"[{i}] {v['id']} failed: {msg[:120]}", flush=True)
                failed += 1
                break
        if i % 10 == 0:
            print(f"[{i}/{len(picked)}] downloaded {done}, failed {failed}", flush=True)
        time.sleep(random.uniform(6, 12))
    print("done", done, "failed", failed, flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
