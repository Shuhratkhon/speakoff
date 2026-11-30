"""Import Japanese learner recordings from NINJAL's 日本語学習者会話データベース (Japanese Learners' Conversation
Database) into samples/.

Source: 国立国語研究所「日本語学習者会話データベース」 https://mmsrv.ninjal.ac.jp/kaiwa/ , CC BY-NC-ND 4.0
(https://creativecommons.org/licenses/by-nc-nd/4.0/). Used only to tune Speakoff's scoring limits; not redistributed.
Each recording is an OPI (ACTFL Oral Proficiency Interview) with a native tester; every learner has an OPI level.
Only the first ~10 minutes were downloaded. The tester's voice is separated out with a speaker-verification model
(microsoft/wavlm-base-plus-sv, the anti-cheat voice model): speech chunks are grouped into two voices, and the voice
that does not open the interview (the tester greets first) and talks more is the learner. Up to 4 minutes, mono.

OPI -> CEFR (common rough mapping) and JLPT:
  初級 (Novice)        -> A1  (N5)
  中級-下/中 (Int. L/M) -> A2  (N4)
  中級-上 (Int. High)  -> B1  (N3)
  上級-下/中 (Adv. L/M) -> B2  (N2)
  上級-上 (Adv. High)  -> C1  (N1)
  超級 (Superior)      -> C2  (N1)

Usage: python evaluate/import_ninjal.py D:/speakoff_samples/ja_src
"""
import json
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.media import to_audio  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
SR = 16000
MAX_SEC = 240
OPI_CEFR = {"初級-下": "A1", "初級-中": "A1", "初級-上": "A1", "中級-下": "A2", "中級-中": "A2", "中級-上": "B1",
            "上級-下": "B2", "上級-中": "B2", "上級-上": "C1", "超級": "C2"}
GROUP = {"A1": "beginner", "A2": "elementary", "B1": "intermediate", "B2": "upper-intermediate", "C1": "advanced",
         "C2": "superior"}


def load(path):
    import av
    out = []
    with av.open(str(path)) as c:
        rs = av.AudioResampler(format="flt", layout="mono", rate=SR)
        try:
            for fr in c.decode(c.streams.audio[0]):
                for f in rs.resample(fr):
                    out.append(f.to_ndarray().reshape(-1))
        except Exception:                     # the file was cut mid-frame on purpose (first ~10 minutes)
            pass
    return np.concatenate(out).astype("float32")


def chunks(wav, min_len=1.5, max_len=6.0):
    """Speech chunks [(start, end)] in samples, split at silences (energy threshold per 30 ms frame)."""
    hop = int(0.03 * SR)
    e = np.array([np.sqrt(np.mean(wav[i:i + hop] ** 2)) for i in range(0, len(wav) - hop, hop)])
    thr = max(np.percentile(e, 30) * 2.0, 1e-3)
    voiced = e > thr
    out, start, quiet = [], None, 0
    for i, v in enumerate(voiced):
        if v:
            if start is None:
                start = i
            quiet = 0
        elif start is not None:
            quiet += 1
            if quiet >= 10 or (i - start) * hop >= max_len * SR:   # 0.3 s of silence, or chunk long enough
                end = i - quiet + 1
                if (end - start) * hop >= min_len * SR:
                    out.append((start * hop, end * hop))
                start, quiet = None, 0
    return out


def embed(segs, wav):
    import torch
    from coach.anticheat import _load_sv
    sv = _load_sv()
    vecs = []
    for a, b in segs:
        x = sv["fx"](wav[a:b], sampling_rate=SR, return_tensors="pt")
        with torch.no_grad():
            v = sv["model"](**x).embeddings[0]
        vecs.append(torch.nn.functional.normalize(v, dim=-1).numpy())
    return np.array(vecs)


def two_voices(vecs, iters=20):
    """Labels 0/1 by 2-means on cosine similarity, started from the two least similar chunks."""
    sim = vecs @ vecs.T
    i, j = np.unravel_index(np.argmin(sim), sim.shape)
    cent = np.stack([vecs[i], vecs[j]])
    for _ in range(iters):
        lab = np.argmax(vecs @ cent.T, axis=1)
        for k in (0, 1):
            if np.any(lab == k):
                c = vecs[lab == k].mean(0)
                cent[k] = c / np.linalg.norm(c)
    return lab


def main(src):
    src = Path(src)
    pick = json.loads((src / "pick.json").read_text(encoding="utf-8"))
    levels = {}
    with tempfile.TemporaryDirectory() as tmp:
        for p in pick:
            mp3 = src / "mp3" / f"{p['id']}.mp3"
            if not mp3.exists() or mp3.stat().st_size < 100_000:
                print(p["id"], "missing", flush=True)
                continue
            wav = load(mp3)
            segs = chunks(wav)
            if len(segs) < 20:
                print(p["id"], "too few speech chunks", flush=True)
                continue
            lab = two_voices(embed(segs, wav))
            dur = [sum(b - a for (a, b), l in zip(segs, lab) if l == k) / SR for k in (0, 1)]
            first = lab[0]                                     # the tester opens the interview
            learner = 1 - first if dur[1 - first] >= 0.6 * dur[first] else int(np.argmax(dur))
            keep = [(a, b) for (a, b), l in zip(segs, lab) if l == learner]
            pieces, total = [], 0
            for a, b in keep:
                if total >= MAX_SEC * SR:
                    break
                b = min(b, a + MAX_SEC * SR - total)
                pieces += [wav[a:b], np.zeros(int(0.25 * SR), dtype="float32")]
                total += b - a
            clip = np.concatenate(pieces)
            if total < 60 * SR:
                print(p["id"], f"only {total / SR:.0f} s of learner speech", flush=True)
                continue
            tmp_wav = Path(tmp) / f"{p['id']}.wav"
            with wave.open(str(tmp_wav), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(SR)
                w.writeframes((np.clip(clip, -1, 1) * 32767).astype("<i2").tobytes())
            sample = f"ninjal{p['id']}_1"
            to_audio(tmp_wav, SAMPLES / f"{sample}.ogg", MAX_SEC)
            cefr = OPI_CEFR[p["opi"]]
            levels[sample] = {"lang": "ja", "group": GROUP[cefr], "cefr": cefr, "opi": p["opi"],
                              "native_lang": p["native"], "seconds": round(total / SR),
                              "voices_s": [round(d) for d in dur], "source": f"NINJAL kaiwa {p['id']}"}
            print(sample, p["opi"], cefr, f"{total / SR:.0f}s learner | voices {dur[0]:.0f}s/{dur[1]:.0f}s",
                  flush=True)
    (SAMPLES / "levels_ja.json").write_text(json.dumps(levels, indent=1, ensure_ascii=False), encoding="utf-8")
    (SAMPLES / "ninjal_CREDITS.txt").write_text(__doc__.split("Usage")[0].strip() + "\n", encoding="utf-8")
    counts = {}
    for v in levels.values():
        counts[v["cefr"]] = counts.get(v["cefr"], 0) + 1
    print(len(levels), "files", counts)


if __name__ == "__main__":
    main(sys.argv[1])
