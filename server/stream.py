"""Recordings that arrive WHILE the user is speaking (user, 2026-12-09: "faster, like famous LLM apps").

The app sends what it has recorded every few seconds (POST /api/stream/start, then /api/stream/<sid>). Each time,
a low-priority job in the analysis thread works on the finished part (coach/precache.py says what is kept). When the
user stops, the normal upload arrives with the stream id; the final analysis then only does what is left.
Real analyses always go first (worker queue: 0 ranked, 1 recording, 2 this). Streams live in memory only: after a
restart there is simply nothing to reuse.
"""

import threading
import time
import traceback
import uuid

import numpy as np

from server import db
from coach import precache

SR = 16000
PIECE_MIN_S = 24          # transcribe once this much new, finished audio is there (Whisper listens in 30 s windows:
                          # 10 s pieces gave it too little context and more mistakes, 2026-12-09)
MARGIN_S = 2.0            # the last seconds may still change (the next piece of the recording is on its way)
MAX_BYTES = 6 * 2 ** 20
KEEP_S = 15 * 60
DIR = db.DATA / "streams"
_streams = {}
_lock = threading.Lock()


def start(user, kind, lang, max_s):
    """A new stream for this user (an older unfinished one is dropped)."""
    _expire()
    sid = uuid.uuid4().hex[:16]
    s = precache.Stream(sid, user["id"], lang, max_s)
    s.kind, s.created = kind, time.time()
    s.want_vp = kind == "match" and user["voice_consent"] == 1    # plain recordings skip the voice check
    DIR.mkdir(parents=True, exist_ok=True)
    s.path = DIR / f"{sid}.webm"
    s.path.write_bytes(b"")
    with _lock:
        for k, old in list(_streams.items()):
            if old.uid == user["id"]:
                _drop(k)
        _streams[sid] = s
    return sid


def add(user, sid, offset, data):
    """Append the next bytes of the recording. offset = how many bytes the app sent before (to stay in step)."""
    s = _streams.get(sid)
    if s is None or s.uid != user["id"] or s.closed:
        return "gone"
    with s.lock:
        if offset != s.size:
            return "offset"
        if s.size + len(data) > MAX_BYTES:
            return "too_big"
        with open(s.path, "ab") as f:
            f.write(data)
        s.size += len(data)
        if not s.pending:
            s.pending = True
            from server import worker
            worker.submit_stream(sid)
    return None


def take(user, sid):
    """The final upload came: the stream stops getting background work and is handed to the analysis."""
    s = _streams.get(sid or "")
    if s is None or s.uid != user["id"]:
        return None
    s.closed = True
    return s


def finish(sid):
    with _lock:
        _drop(sid)


def _drop(sid):
    s = _streams.pop(sid, None)
    if s is not None:
        s.closed = True
        try:
            s.path.unlink(missing_ok=True)
        except Exception:
            pass


def _expire():
    with _lock:
        for k, s in list(_streams.items()):
            if time.time() - s.created > KEEP_S:
                _drop(k)


# ------------------------------------------------------------------ the background work

def step(sid):
    """Runs in the analysis thread (lowest priority)."""
    s = _streams.get(sid)
    if s is None:
        return
    s.pending = False
    if s.closed:
        return
    try:
        _step(s)
    except Exception:
        traceback.print_exc()                 # never matters for the result: the final analysis redoes it


def _step(s):
    from server import media
    x48 = media.decode_partial(s.path, s.max_s)
    if len(x48) < 48000 * PIECE_MIN_S:
        return
    x, gain = media.prepare(x48)
    if s.gain is not None and not 0.8 <= gain / s.gain <= 1.25:
        s.pieces, s.blocks, s.vp = [], [], None          # the volume boost changed a lot: start the audio part again
    s.gain = gain
    dur = len(x) / SR
    stable = dur - MARGIN_S
    prev = precache.current()
    precache._cur.s = s                                   # grammar results go into this stream's memory
    try:
        # 1) words, a piece at a time, each ending in a pause
        t0 = s.pieces[-1][1] if s.pieces else 0.0
        if stable - t0 >= PIECE_MIN_S and not s.closed:
            cut = _quiet_point(x, max(t0 + PIECE_MIN_S - 4, stable - 6), stable)
            from coach.transcribe import transcribe_audio
            words = transcribe_audio(x[int(t0 * SR):int(cut * SR)], s.lang, offset=t0)
            s.pieces.append((t0, cut, words))
        # 2) pronunciation model, in the same 20 s blocks as coach/pronunciation.hear_phonemes
        from coach import pronunciation as P
        import torch
        while (len(s.blocks) + 1) * 20 * SR <= len(x) and not s.closed:
            k = len(s.blocks)
            piece = x[k * 20 * SR:(k + 1) * 20 * SR]
            inputs = P._extractor(piece, sampling_rate=SR, return_tensors="pt")
            with torch.no_grad():
                s.blocks.append(torch.log_softmax(P._model(inputs.input_values.to(P.DEVICE)).logits[0], -1).cpu())
        # 3) grammar of the sentences that are finished (all but the last one)
        if not s.closed:
            _grammar(s)
        # 4) voice fingerprint (first 30 s; only with the player's voice consent, like the final check)
        if s.want_vp and s.vp is None and dur >= 31 and not s.closed:
            from coach import anticheat
            s.vp = anticheat.voiceprint_of(x[:30 * SR])
    finally:
        precache._cur.s = prev


def _quiet_point(x, a, b):
    """The quietest moment (200 ms) between a and b seconds: a pause, so no word is cut in two."""
    i0, i1 = int(max(a, 0) * SR), int(b * SR)
    seg = x[i0:i1]
    hop = SR // 50
    if len(seg) < hop * 10:
        return b
    e = np.sqrt(np.convolve(seg[:len(seg) // hop * hop].reshape(-1, hop).astype(np.float64).__pow__(2).mean(1),
                            np.ones(10) / 10, mode="same"))
    return (i0 + int(np.argmin(e)) * hop + hop // 2) / SR


def _grammar(s):
    words = [w for p in s.pieces for w in p[2]]
    if not words:
        return
    from coach import fluency
    if s.lang == "en":
        from coach import grammar
        text = " ".join(w["word"] for w in words)
        sents = [x.text.strip() for x in grammar.annotator.nlp(text).sents][:-1]
        grammar.correct_many([x for x in sents if len(x.split()) >= 3])
        return
    kept, prev = [], False
    for w in words:
        c = fluency.clean(w["word"])
        if c in fluency.FILLERS or (s.lang == "ja" and prev and c in ("と", "っと", "ー", "ーと")):
            prev = True
            continue
        prev = False
        kept.append(w)
    text = ("" if s.lang == "ja" else " ").join(w["word"] for w in kept).strip()      # as coach/korean.py, foreign.py
    if s.lang == "ko":
        from coach import korean_grammar as kg
        from coach.korean_lex import kiwi
        sents = [x.text.strip() for x in kiwi().split_into_sents(text)][:-1]
        sents = [x for x in sents if len(kg._norm(x)) >= 4]
        kg.correct_many(sents[:4])                        # at most 4 a step (~30 s): real analyses must not wait long
    elif s.lang in ("es", "de", "ja"):
        from coach import foreign_grammar as fg
        from coach import korean_grammar as kg
        sents = fg._sent_texts(text, s.lang)[:-1]
        sents = [x for x in sents if len(fg._norm(x)) >= (4 if s.lang == "ja" else 8)]
        kg.correct_many(sents[:4], fg.SYSTEM[s.lang], fg.SHOTS[s.lang])
