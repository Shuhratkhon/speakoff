"""Work done WHILE the user is still recording (user, 2026-12-09: "faster, like famous LLM apps do").

The app sends the recording in pieces as it records (server/stream.py). In the background, at lower priority than
real analyses, the finished part is already:
  * transcribed piece by piece, each piece ending in a pause          -> Stream.pieces
  * run through the pronunciation model in the same 20 s blocks that coach/pronunciation.hear_phonemes uses
                                                                       -> Stream.blocks
  * grammar-corrected sentence by sentence (results kept by sentence)  -> Stream.memo
  * voice-fingerprinted (the check only uses the first 30 s)           -> Stream.vp

When the user stops, the normal analysis runs inside `use(stream, final_audio_len)`: transcribe(), hear_phonemes(),
the grammar models and the voice check take what is already done and only process the rest (the last seconds).
Anything that doesn't fit (another language, a very different volume boost, a cut recording) is simply recomputed:
results can never be worse than without streaming.
"""

import contextlib
import threading

SR = 16000
_cur = threading.local()


class Stream:
    def __init__(self, sid, uid, lang, max_s):
        self.sid, self.uid, self.lang, self.max_s = sid, uid, lang, max_s
        self.lock = threading.Lock()
        self.pieces = []          # [(start_s, end_s, words)] in order, end_s = a pause
        self.blocks = []          # pronunciation log-probs for audio[k*20 s : (k+1)*20 s]
        self.memo = {}            # (prompt key, sentence) -> corrected sentence
        self.vp = None            # voice fingerprint of the first 30 s (raw; protected later like always)
        self.gain = None          # the volume boost used for the pieces (server/media.py)
        self.closed = False       # the final upload came: no more background work
        self.pending = False      # a background job is queued
        self.size = 0             # bytes received
        self.created = 0.0


def current():
    return getattr(_cur, "s", None)


@contextlib.contextmanager
def use(stream, audio_len_s=None, gain=None):
    """Make the stream's finished work available to the models during the final analysis."""
    if stream is not None:
        ok = stream.gain is None or gain is None or 0.8 <= gain / max(stream.gain, 1e-6) <= 1.25
        if not ok or audio_len_s is None:          # different volume boost: the audio pieces don't match, text does
            stream = _text_only(stream)
        else:
            stream = _cut(stream, audio_len_s)
    _cur.s = stream
    try:
        yield stream
    finally:
        _cur.s = None


def _text_only(s):
    t = Stream(s.sid, s.uid, s.lang, s.max_s)
    t.memo = s.memo
    return t


def _cut(s, audio_len_s):
    """Only the parts that lie fully inside the final (maybe shorter, cut at the plan's length) audio."""
    t = Stream(s.sid, s.uid, s.lang, s.max_s)
    t.memo, t.gain = s.memo, s.gain
    t.pieces = [p for p in s.pieces if p[1] <= audio_len_s - 0.3]
    t.blocks = [b for k, b in enumerate(s.blocks) if (k + 1) * 20 <= audio_len_s]
    t.vp = s.vp if audio_len_s >= 30 else None
    return t


# ------------------------------------------------------------------ used by the models

def words_before(lang):
    """(words already transcribed, the second where they end) for the current stream, or ([], 0)."""
    s = current()
    if s is None or s.lang != lang or not s.pieces:
        return [], 0.0
    return [w for p in s.pieces for w in p[2]], s.pieces[-1][1]


def blocks():
    s = current()
    return list(s.blocks) if s is not None else []


def memo_get(key, sentence):
    s = current()
    return None if s is None else s.memo.get((key, sentence))


def memo_put(key, sentence, fixed):
    s = current()
    if s is not None:
        s.memo[(key, sentence)] = fixed


def voiceprint():
    s = current()
    return s.vp if s is not None else None
