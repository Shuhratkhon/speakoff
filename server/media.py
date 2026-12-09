"""Audio / video files: length, has a picture?, convert to a small audio file (Opus, ~0.25 MB per minute)."""

import av
import numpy as np


def duration(path):
    """Length in seconds. Browser recordings (webm) often have no length in the header, so then we read
    the packet times (fast: nothing is decoded)."""
    with av.open(str(path)) as c:
        if not c.streams.audio:
            return 0.0
        if c.duration:
            return c.duration / 1_000_000
        stream = c.streams.audio[0]
        last = 0.0
        for pkt in c.demux(stream):
            if pkt.pts is not None and pkt.time_base is not None:
                last = max(last, float((pkt.pts + (pkt.duration or 0)) * pkt.time_base))
        return last


def has_video(path):
    with av.open(str(path)) as c:
        return any(s.type == "video" and (s.frames != 1) for s in c.streams)


TARGET_RMS = 0.08        # loud parts of speech at about -22 dBFS: what Whisper is used to
MAX_GAIN = 25.0          # at most about +28 dB, so a quiet or whispered answer is heard but noise is not blown up


def _decode(srcs, max_seconds):
    """Mono 48 kHz float samples of one or more recordings in a row, cut at max_seconds."""
    chunks, total = [], 0
    limit = int(max_seconds * 48000)
    for src in srcs:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=48000)
        with av.open(str(src)) as inp:
            frames = list(inp.decode(inp.streams.audio[0]))
        for frame in frames + [None]:
            for f in resampler.resample(frame):
                a = f.to_ndarray().reshape(-1)
                if total + len(a) > limit:
                    a = a[:max(0, limit - total)]
                chunks.append(a)
                total += len(a)
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def _highpass(x):
    """Cut the rumble under ~90 Hz (traffic, wind, handling noise; no speech lives there) before turning up:
    otherwise street noise sets the gain and drowns the voice (user, 2026-12-09)."""
    try:
        from scipy.signal import butter, sosfilt
    except ImportError:
        return x
    return sosfilt(butter(4, 90, "highpass", fs=48000, output="sos"), x).astype(np.float32)


def gain_of(x):
    """The volume boost _level() uses for these samples (1.0 = none)."""
    if len(x) < 2400:
        return 1.0
    w = 2400
    n = len(x) // w
    rms = np.sqrt(np.mean(x[:n * w].reshape(n, w) ** 2, axis=1) + 1e-12)
    speech = float(np.percentile(rms, 90))
    if speech <= 1e-5:
        return 1.0
    gain = min(MAX_GAIN, max(1.0, TARGET_RMS / speech))
    return 1.0 if gain <= 1.05 else gain


def _level(x, gain=None):
    """Turn quiet recordings up (user, 2026-12-03: low-voice / whispered answers were not recognised).
    The gain is set from the loud 10% of 50 ms windows (the speech, not the pauses) and the result is soft-limited."""
    gain = gain_of(x) if gain is None else gain
    if gain <= 1.05:
        return x
    y = x * gain
    return np.tanh(y * 1.1) / np.tanh(1.1)          # gentle limiter instead of clipping


def decode_partial(src, max_seconds):
    """Like _decode() for a recording that is still arriving: the incomplete end is skipped, never an error."""
    chunks, total, limit = [], 0, int(max_seconds * 48000)
    resampler = av.AudioResampler(format="flt", layout="mono", rate=48000)
    try:
        with av.open(str(src)) as inp:
            for frame in inp.decode(inp.streams.audio[0]):
                for f in resampler.resample(frame):
                    a = f.to_ndarray().reshape(-1)
                    chunks.append(a[:max(0, limit - total)])
                    total += len(a)
                if total >= limit:
                    break
    except Exception:
        pass
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def prepare(x):
    """48 kHz samples -> (what the analysis hears, at 16 kHz; the volume boost used): same steps as to_audio()."""
    from scipy.signal import resample_poly
    x = _highpass(x)
    g = gain_of(x)
    return resample_poly(_level(x, g), 1, 3).astype(np.float32), g


def _encode(x, dst):
    with av.open(str(dst), "w", format="ogg") as out:
        ost = out.add_stream("libopus", rate=48000, layout="mono")
        ost.bit_rate = 32000
        pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
        step = 48000
        for i in range(0, len(pcm), step):
            frame = av.AudioFrame.from_ndarray(pcm[i:i + step].reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = 48000
            for pkt in ost.encode(frame):
                out.mux(pkt)
        for pkt in ost.encode(None):
            out.mux(pkt)


def to_audio(src, dst, max_seconds):
    """Keep only the sound (mono Opus in .ogg, 32 kbit/s), cut at max_seconds, quiet speech turned up. Videos become
    audio files like this right after analysis, which saves ~95% of the storage."""
    x = _highpass(_decode([src], max_seconds))
    g = gain_of(x)
    _encode(_level(x, g), dst)
    return g


def join_audio(srcs, dst, max_seconds):
    """Several recordings (the parts of a mock test) -> one mono Opus .ogg, in order, cut at max_seconds."""
    x = _level(_highpass(_decode(srcs, max_seconds)))
    _encode(x, dst)
    return len(x) / 48000
