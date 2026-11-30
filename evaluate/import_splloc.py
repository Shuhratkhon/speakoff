"""Import Spanish learner recordings from SPLLOC1 (TalkBank SLABank, Loch Ness story task) into samples/.

Source: Mitchell, R., Domínguez, L., Arche, M., Myles, F., & Marsden, E. (2008). SPLLOC: A new database for Spanish
second language acquisition research. EuroSLA yearbook, 8(1), 287-304. doi:10.21415/T5TW27 (TalkBank, research use).
Only the learner's own turns are kept (interviewer cut out using the transcript timings), up to 4 minutes, 16 kHz mono.

Usage: python evaluate/import_splloc.py D:/speakoff_samples/es
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.media import to_audio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
# SPLLOC1 groups (from the file name): Year 9 school pupils, Year 13 (A-level) students, 4th-year undergraduates,
# and native Spanish speakers doing the same task. CEFR is the usual estimate for each group.
GROUPS = {"9": ("beginner", "A1-A2"), "13": ("intermediate", "B1"), "u": ("advanced", "B2-C1"), "n": ("native", "C2")}


def group_of(name):
    if name.endswith("n"):
        return "n"
    m = re.search(r"(9|13|u)$", name)
    return m.group(1)


def main(src):
    src = Path(src)
    levels = {}
    for wav in sorted(src.glob("*.wav")):
        name = wav.stem                                    # l01mps9
        num = re.match(r"l(\d+)", name).group(1)
        g = group_of(name)
        sample = f"splloc{num}_1"
        to_audio(wav, SAMPLES / f"{sample}.ogg", 240)
        levels[sample] = {"lang": "es", "group": GROUPS[g][0], "cefr": GROUPS[g][1], "source": f"SPLLOC1/LochNess/{name}"}
    (SAMPLES / "levels_es.json").write_text(json.dumps(levels, indent=1, ensure_ascii=False), encoding="utf-8")
    (SAMPLES / "splloc_CREDITS.txt").write_text(__doc__.split("Usage")[0].strip() + "\n", encoding="utf-8")
    counts = {}
    for v in levels.values():
        counts[v["group"]] = counts.get(v["group"], 0) + 1
    print(len(levels), "files", counts)


if __name__ == "__main__":
    main(sys.argv[1])
