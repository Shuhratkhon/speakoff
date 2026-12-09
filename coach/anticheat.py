"""Anti-cheat checks (2026-11-25): is this answer really spoken, in the player's own words, by the player?

Signals (calibrated on the 13 real sample recordings and 6 AI-written answers read by AI voices, 2026-11-25):
  * ai_text     the transcript is very predictable for a small language model (Qwen2.5-0.5B, already used by
                coach/topic.py): perplexity < AI_PPL. AI answers 6-9.5, real spoken answers 18-68.
  * too_smooth  almost no fillers / self-corrections (< 0.5 per minute) AND faster than 4.2 syllables a second.
                AI voices 4.5-5.7 syll/s with 0 fillers; real learners 2.5-3.5 syll/s.
  * voice       a voice fingerprint (microsoft/wavlm-base-plus-sv, CC BY-SA 3.0, used only on our server) compared
                with the player's earlier recordings (needs MIN_PRINTS). Same person >= 0.938; AI voices <= 0.82.
                Two similar human voices can look alike, so only a clearly different voice is flagged (< VOICE_MIN).
  * jump        the overall score is JUMP points above the player's usual level (needs MIN_HISTORY answers).
Verdict: "cheat" (overall capped like an off-topic answer) when the voice is clearly not the player's, or the text is
AI-written AND too smooth, or a big jump comes with either of those signs. "tip" when only one sign shows. A jump alone
is never punished: people do improve. A tested AI-voice detector (Deepfake-audio-detection-V2) was dropped: it called
every AI voice "real" and 3 real video recordings "fake".
"""

import json
import math
import statistics
import threading

AI_PPL = {"en": 12.0, "ko": 13.0, "es": 11.0, "de": 15.0, "ja": 14.0}            # ko (2026-11-26, evaluate/ko_cheat_eval.py): AI answers 5-10, real speech 16-57
# es/de/ja (2026-11-29, evaluate/foreign_cheat_eval.py, 5 AI answers each vs the tuning samples):
#   es AI 6.3-12.3, real 10.3 then 14+ (40) | de AI 10.3-15.8, real 15.3 then 21+ (31) | ja AI 7.9-11.0, real 17.3+ (34)
SMOOTH_FILLERS_PM = 0.5
SCRIPT_CHECK_MIN = 80        # overall score from which "read from a script" is checked at all
SMOOTH_SPS = {"en": 4.2, "ko": 4.8, "es": 4.5, "de": 4.6, "ja": 6.5}           # ko: learners <= 4.1 syll/s; natives reading a script 5.0-6.3
# es learners <= 3.6 syll/s (natives up to 5.6); de: no real speaker had < 0.5 fillers a minute; ja learners with
# almost no fillers 5.2 morae/s (natives reading ~7)
VOICE_MIN, MIN_PRINTS, MAX_PRINTS = 0.88, 3, 10
JUMP, MIN_HISTORY = 25, 5
THINKING_PM = 2.0            # mid-phrase or long (2 s+) pauses a minute that show the answer is not read
SV_MODEL = "microsoft/wavlm-base-plus-sv"

_lock = threading.Lock()
_sv = {}


def _load_sv():
    with _lock:
        if not _sv:
            from transformers import AutoFeatureExtractor, WavLMForXVector
            _sv["fx"] = AutoFeatureExtractor.from_pretrained(SV_MODEL)
            _sv["model"] = WavLMForXVector.from_pretrained(SV_MODEL).eval()
    return _sv


def _wav16k(path, seconds=30):
    import av
    import numpy as np
    out, n = [], 0
    with av.open(str(path)) as c:
        rs = av.AudioResampler(format="flt", layout="mono", rate=16000)
        for fr in c.decode(c.streams.audio[0]):
            for f in rs.resample(fr):
                a = f.to_ndarray().reshape(-1)
                out.append(a)
                n += len(a)
            if n > seconds * 16000:
                break
    return np.concatenate(out)[: seconds * 16000].astype("float32") if out else None


def voiceprint(audio_path):
    """A normalised voice fingerprint (list of floats) from the first 30 s, or None."""
    from coach import precache
    done = precache.voiceprint()                  # made while the user was still recording
    if done is not None:
        return done
    return voiceprint_of(_wav16k(audio_path))


def voiceprint_of(wav):
    """The fingerprint of 16 kHz samples (at most the first 30 s are used)."""
    import torch
    if wav is None or len(wav) < 16000 * 3:
        return None
    wav = wav[:30 * 16000]
    sv = _load_sv()
    x = sv["fx"](wav, sampling_rate=16000, return_tensors="pt")
    with torch.no_grad():
        e = sv["model"](**x).embeddings[0]
    return torch.nn.functional.normalize(e, dim=-1).tolist()


def perplexity(text):
    import torch
    from coach import topic
    m = topic._load()
    ids = m["tok"](text, return_tensors="pt").input_ids[:, :512]
    if ids.shape[1] < 20:
        return None
    with torch.no_grad():
        return math.exp(m["llm"](ids, labels=ids).loss.item())


def check(d, audio_path, overall, earlier_prints=(), earlier_scores=(), use_voice=False, protect=None, replay=False):
    """d = the analysis (text, fluency, duration). Returns the signals, the verdict and this answer's protected voice
    template (only when the player consented to the voice check: use_voice). replay = this exact audio file was
    already sent before (a pre-recorded answer played again)."""
    fl, dur = d.get("fluency") or {}, max(d.get("duration") or 0, 1)
    out = {}
    lang = d.get("lang", "en")
    calibrated = lang in AI_PPL                    # text and smoothness limits for all five languages
    ppl = perplexity(d.get("text", "")) if calibrated else None
    out["ppl"] = round(ppl, 1) if ppl else None
    out["ai_text"] = bool(ppl and ppl < AI_PPL[lang])
    fpm = 60 * ((fl.get("fillers") or 0) + (fl.get("repairs") or 0)) / dur
    out["too_smooth"] = calibrated and fpm < SMOOTH_FILLERS_PM and (fl.get("syllables_per_sec") or 0) > SMOOTH_SPS[lang]
    vp = voiceprint(audio_path) if use_voice else None
    if vp is not None and protect:
        vp = protect(vp)                      # never keep or compare the raw vector (server/biometric.py)
    out["voice"], out["voice_mismatch"] = None, False
    out["replay"] = bool(replay)
    prints = [p for p in earlier_prints if p][-MAX_PRINTS:]
    if vp and len(prints) >= MIN_PRINTS:
        import numpy as np
        c = np.mean(prints, 0)
        c = c / np.linalg.norm(c)
        out["voice"] = round(float(np.dot(vp, c)), 3)
        out["voice_mismatch"] = out["voice"] < VOICE_MIN
    scores = [s for s in earlier_scores if s is not None]
    out["jump"] = len(scores) >= MIN_HISTORY and overall >= statistics.median(scores) + JUMP
    # (user, 2026-12-03) flat, "robotic" speakers were called "read from a script": the text / smoothness signals only
    # count for high scores, where cheating pays off; a replayed file or another voice is always checked
    if overall < SCRIPT_CHECK_MIN:
        out["ai_text"] = out["too_smooth"] = False
    # (user, 2026-12-09: a friend who "just talks like that", with thinking pauses, was called a reader)
    # Reading aloud pauses at commas and full stops; thinking pauses fall INSIDE a phrase ("I went to the ... market")
    # or are long. Several of those a minute = the answer is being made up while speaking: never "read from a script".
    think = (fl.get("mid_phrase_pauses") or 0) + (fl.get("long_pauses") or 0)
    out["thinking_pm"] = round(60 * think / dur, 1) if "mid_phrase_pauses" in fl else None
    if out["thinking_pm"] is not None and out["thinking_pm"] >= THINKING_PM:
        out["ai_text"] = out["too_smooth"] = False
    script = out["ai_text"] and out["too_smooth"]
    if out["replay"] or out["voice_mismatch"] or script or (out["jump"] and (out["ai_text"] or out["too_smooth"])):
        out["verdict"] = "cheat"
        out["reason"] = ("replay" if out["replay"] else "voice" if out["voice_mismatch"] else "script")
    elif out["ai_text"] or out["too_smooth"]:
        out["verdict"] = "tip"
    else:
        out["verdict"] = "ok"
    return out, vp
