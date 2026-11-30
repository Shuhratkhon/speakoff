"""Import German learner recordings from the LeaP corpus (Learning Prosody in a Foreign Language) into samples/.

Source: Gut, U. (2009). Non-native speech. A corpus-based analysis of phonological and phonetic properties of L2
English and German. Frankfurt: Peter Lang. LeaP corpus, University of Bielefeld 2001-2003, free download from
https://sourceforge.net/projects/leapcorpus/ (used here only to tune Speakoff's scoring limits; not redistributed).
One recording per speaker: the interview (free speech) if there is one, else the story retelling. The interviewer's
turns ("int" on the phrase tier) and unannotated stretches are cut out; up to 4 minutes, mono.

LeaP has no CEFR level per speaker, only groups (file-name code):
  na  native speaker                          -> native   (C2)
  s1  "superlearner", hardly distinguishable  -> advanced (C1-C2)
  c1/c2/e1/e2/ot  course / study-abroad / other learners -> learner (mixed, roughly B1-B2)

Usage: python evaluate/import_leap.py D:/speakoff_samples/de_src/leap_german.zip
"""
import io
import json
import re
import sys
import tempfile
import wave
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.media import to_audio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
GROUPS = {"na": ("native", "C2"), "s1": ("advanced", "C1-C2")}
KEEP = {"p", "up", "hp", "e", "pause", "breath", "laughter"}       # the speaker's own phrases and pauses
MAX_SEC = 240


def phrase_intervals(textgrid):
    """[(start, end, label)] of the phrase tier."""
    i = textgrid.find('name = "phrase"')
    if i < 0:
        return []
    out = []
    for m in re.finditer(r'xmin = ([\d.]+)\s*\n\s*xmax = ([\d.]+)\s*\n\s*text = "([^"]*)"', textgrid[i:]):
        out.append((float(m.group(1)), float(m.group(2)), m.group(3).strip()))
    return out


def cut(wav_bytes, spans, dst):
    with wave.open(io.BytesIO(wav_bytes)) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    step = ch * sw
    out, total = bytearray(), 0.0
    for a, b in spans:
        if total >= MAX_SEC:
            break
        b = min(b, a + MAX_SEC - total)
        out += frames[int(a * sr) * step:int(b * sr) * step]
        total += b - a
    with wave.open(str(dst), "wb") as o:
        o.setnchannels(ch)
        o.setsampwidth(sw)
        o.setframerate(sr)
        o.writeframes(bytes(out))
    return total


def main(zip_path):
    z = zipfile.ZipFile(zip_path)
    names = z.namelist()
    wavs = {Path(n).stem: n for n in names if n.lower().endswith(".wav")}
    grids = {Path(n).stem: n for n in names if n.lower().endswith(".textgrid")}
    by_spk = {}
    for stem in wavs:
        p = stem.split("_")
        if len(p) >= 6 and p[2] == "ger" and p[4] in ("free", "tell") and stem in grids:
            by_spk.setdefault(p[0], []).append(stem)
    levels, skipped = {}, []
    with tempfile.TemporaryDirectory() as tmp:
        for spk, files in sorted(by_spk.items()):
            stem, merged = None, []
            for cand in [f for kind in ("free", "tell") for f in sorted(files) if f"_{kind}_" in f]:
                tg = z.read(grids[cand]).decode("utf-8", "replace")
                spans = [(a, b) for a, b, lab in phrase_intervals(tg) if lab in KEEP]
                runs = []                                # join neighbouring intervals into runs
                for a, b in spans:
                    if runs and a - runs[-1][1] < 0.05:
                        runs[-1] = (runs[-1][0], b)
                    else:
                        runs.append((a, b))
                if sum(b - a for a, b in runs) >= 60:    # first recording with at least 1 minute of speech
                    stem, merged = cand, runs
                    break
            if stem is None:
                skipped.append(spk)
                continue
            group = stem.split("_")[5]
            tmp_wav = Path(tmp) / f"{stem}.wav"
            sec = cut(z.read(wavs[stem]), merged, tmp_wav)
            sample = f"leap{spk}_1"
            to_audio(tmp_wav, SAMPLES / f"{sample}.ogg", MAX_SEC)
            g = GROUPS.get(group, ("learner", "B1-B2"))
            levels[sample] = {"lang": "de", "group": g[0], "cefr": g[1], "native_lang": stem.split("_")[1],
                              "seconds": round(sec), "source": f"LeaP/German/{stem}"}
            print(sample, g[0], round(sec), "s", flush=True)
    (SAMPLES / "levels_de.json").write_text(json.dumps(levels, indent=1, ensure_ascii=False), encoding="utf-8")
    (SAMPLES / "leap_CREDITS.txt").write_text(__doc__.split("Usage")[0].strip() + "\n", encoding="utf-8")
    counts = {}
    for v in levels.values():
        counts[v["group"]] = counts.get(v["group"], 0) + 1
    print(len(levels), "files", counts, "| skipped (<60 s of speech):", skipped)


if __name__ == "__main__":
    main(sys.argv[1])
