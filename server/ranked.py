"""Ranked 1v1 matches.

1. A player joins the queue. Two players near each other's rank are paired (the allowed RP gap grows while they wait).
2. Nobody near after 20 s: the player meets a "replay" (a real player's earlier answer to the same question,
   labelled as a replay; it never changes that player's RP) or, if there is none yet, the Speakoff Bot (half RP).
3. Both see the same question at the same moment, get 5 seconds to read it, then speak 30-60 seconds.
4. Both answers are scored by the normal models (fluency, grammar, vocabulary, pronunciation).
   Higher overall score wins; less than 2 points apart = draw. No valid answer (too short, no speech,
   not sent in time) = loss. RP change is Elo-like: beating a stronger player gives more.
Ranked answers do not count as recordings and do not change the level or the Progress charts.
"""

import json
import random
import threading
import time
import traceback
import uuid
from pathlib import Path

from server import bots, cosmetics, db, plans, questions, ranks, rewards

COUNTDOWN = 4            # "opponent found" -> question shown
READ_S = 5               # question shown -> recording starts
MIN_S, MAX_S = 30, 60    # answer length
GRACE = 45               # extra time for the upload after the longest answer
WAIT_PLAYER = 20         # seconds in the queue before a replay / bot match
QUEUE_STALE = 10         # a queued player who stopped asking is removed
DRAW_GAP = 1             # only the same score is a draw (user, 2026-11-25)
HISTORY = 10             # match log: the last 10 matches, for every plan
SECTIONS = ["fluency", "grammar", "vocabulary", "pronunciation"]
LOCK = threading.RLock()


# ------------------------------------------------------------------ players

def lang_of(user):
    return (user["learn_lang"] if "learn_lang" in user.keys() else None) or "en"


def rating(uid, lang=None):
    """{"rp", "best_rp", "season"}: one rank per player, shared by every language they play Ranked in."""
    u = db.one("SELECT rp, best_rp, season FROM users WHERE id=?", uid)
    return {"rp": u["rp"], "best_rp": u["best_rp"], "season": u["season"]} if u else {"rp": 0, "best_rp": 0, "season": None}


def add_rp(uid, lang, delta):
    db.run("UPDATE users SET rp=rp+?, best_rp=max(best_rp, rp+?) WHERE id=?", delta, delta, uid)


def rated(user):
    return dict(user)


def ensure_season(user):
    """New season: Copper stays; Bronze-Gold -> Bronze I; Platinum-Master -> Gold I (ranks.season_start_rp)."""
    sid = ranks.season_id()
    if user["season"] != sid:
        from server import prizes
        prizes.finalize_previous()                       # last season's boards, before anybody is reset
    if user["season"] != sid and bots.is_bot(user):        # bots keep their rank (server/bots.py)
        db.run("UPDATE users SET season=? WHERE id=?", sid, user["id"])
        user = db.one("SELECT * FROM users WHERE id=?", user["id"])
    elif user["season"] != sid:
        db.run("UPDATE users SET rp=?, season=? WHERE id=?", ranks.season_start_rp(user["rp"]) if user["season"] else 0, sid, user["id"])
        user = db.one("SELECT * FROM users WHERE id=?", user["id"])
    return dict(user)


def played_today(uid):
    return db.one("SELECT COUNT(*) n FROM match_players p JOIN matches m ON m.id=p.match_id "
                  "WHERE p.user_id=? AND p.is_ghost=0 AND m.day=?", uid, plans.today())["n"]


def limits(user):
    from server import shop
    base = plans.plan_of(user)["ranked"]
    unlimited = base is None                       # Pro: unlimited, with a fair-use cap
    per_day = (plans.FAIR_RANKED if unlimited else base) + shop.bought_today(user["id"], "ranked")
    return {"per_day": per_day, "left": max(per_day - played_today(user["id"]), 0), "unlimited": unlimited}


def rank_for(uid, rp, lang=None):
    """Master shows the player's full RP next to the rank, e.g. "Master 1807" (user, 2026-11-26)."""
    return ranks.rank_of(rp)


def card(u, rp=None):
    """What other players see: name, photo, frame, rank, the 2 shown skills."""
    if u is None:
        return {"bot": True, "username": "Speakoff Bot", "rank": ranks.rank_of(rp or 0), "skills": [], "frame": "none",
                "photo": None, "name_style": "", "entrance": "", "sticker": ""}
    rp = rated(u)["rp"] if rp is None else rp
    shown = [s for s in (u["shown_skills"] or "").split(",") if s]
    return {"bot": False, "username": u["username"], "rank": rank_for(u["id"], rp),
            "photo": f"/api/photo/{u['username']}?v={u['photo']}" if u["photo"] else None,
            "frame": u["frame"], "skills": rewards.shown_skills(u["id"], shown),
            "country": u["country"], "display_name": u["display_name"],
            "name_style": cosmetics.worn(u, "name_style"), "entrance": cosmetics.worn(u, "entrance"),
            "sticker": cosmetics.worn(u, "sticker")}


def active_match(uid):
    r = db.one("SELECT m.id FROM matches m JOIN match_players p ON p.match_id=m.id "
               "WHERE p.user_id=? AND p.is_ghost=0 AND m.status='live' ORDER BY m.created DESC LIMIT 1", uid)
    return r["id"] if r else None


# ------------------------------------------------------------------ queue

def join(user):
    user = ensure_season(user)
    live = active_match(user["id"])
    if live:
        return {"state": "found", "match": live}
    if ban_until(user):
        return {"state": "banned", "until": ban_until(user)}
    if limits(user)["left"] <= 0:
        return {"state": "limit"}
    now = time.time()
    with LOCK:
        db.run("INSERT OR REPLACE INTO ranked_queue (user_id, rp, joined, last_poll, match_id, lang) VALUES (?,?,?,?,NULL,?)",
               user["id"], user["rp"], now, now, lang_of(user))
    return poll(user)


def leave(user):
    with LOCK:
        db.run("DELETE FROM ranked_queue WHERE user_id=? AND match_id IS NULL", user["id"])


def poll(user):
    now = time.time()
    with LOCK:
        row = db.one("SELECT * FROM ranked_queue WHERE user_id=?", user["id"])
        if row is None:
            live = active_match(user["id"])
            return {"state": "found", "match": live} if live else {"state": "idle"}
        if row["match_id"]:
            db.run("DELETE FROM ranked_queue WHERE user_id=?", user["id"])
            return {"state": "found", "match": row["match_id"]}
        db.run("UPDATE ranked_queue SET last_poll=? WHERE user_id=?", now, user["id"])
        db.run("DELETE FROM ranked_queue WHERE match_id IS NULL AND last_poll<?", now - QUEUE_STALE)
        match_id = _pair(row, now)
        if match_id is None and now - row["joined"] >= WAIT_PLAYER:
            match_id = _solo_match(user)
            db.run("DELETE FROM ranked_queue WHERE user_id=?", user["id"])
            return {"state": "found", "match": match_id}
        if match_id:
            db.run("DELETE FROM ranked_queue WHERE user_id=?", user["id"])
            return {"state": "found", "match": match_id}
    return {"state": "searching", "waited": round(now - row["joined"])}


def _pair(me, now):
    best = None
    from server import blocks
    for o in db.all_("SELECT * FROM ranked_queue WHERE match_id IS NULL AND user_id!=? AND lang=?", me["user_id"], me["lang"]):
        if blocks.between(me["user_id"], o["user_id"]):
            continue                                    # never matched with someone blocked (either way)
        waited = max(now - me["joined"], now - o["joined"])
        gap = abs(o["rp"] - me["rp"])
        if gap <= 150 + 20 * waited and (best is None or gap < abs(best["rp"] - me["rp"])):
            best = o
    if best is None:
        return None
    question = _question([me["user_id"], best["user_id"]], me["lang"])
    mid = _create("player", question, [
        {"user_id": me["user_id"], "rp_before": me["rp"]},
        {"user_id": best["user_id"], "rp_before": best["rp"]},
    ], me["lang"])
    db.run("UPDATE ranked_queue SET match_id=? WHERE user_id=?", mid, best["user_id"])
    return mid


def _recent_questions(uid, n=200):
    return {r["question"] for r in db.all_("SELECT m.question FROM matches m JOIN match_players p ON p.match_id=m.id "
                                           "WHERE p.user_id=? AND p.is_ghost=0 ORDER BY m.created DESC LIMIT ?", uid, n)}


def _question(uids, lang="en"):
    seen = set().union(*(_recent_questions(u) for u in uids))
    bank = questions.bank(lang)
    pool = [q for q in bank if q not in seen] or bank
    return random.choice(pool)


def _solo_match(user):
    """No player near: a replay of a real answer near this rank or a ranked bot of this language (server/bots.py),
    half and half; the Speakoff Bot only if neither exists."""
    seen = _recent_questions(user["id"])
    lang = lang_of(user)
    ghosts = db.all_("SELECT p.*, m.question FROM match_players p JOIN matches m ON m.id=p.match_id "
                     "WHERE p.status='done' AND p.is_ghost=0 AND p.user_id IS NOT NULL AND p.user_id!=? AND m.lang=? "
                     "AND abs(p.rp_before-?)<=400 AND p.user_id NOT IN (SELECT id FROM users WHERE is_bot=1) "
                     "AND p.user_id NOT IN (SELECT blocked_id FROM blocks WHERE user_id=?) "
                     "AND p.user_id NOT IN (SELECT user_id FROM blocks WHERE blocked_id=?) "
                     "ORDER BY random() LIMIT 30", user["id"], lang, user["rp"], user["id"], user["id"])
    fresh = [gh for gh in ghosts if gh["question"] not in seen]
    gh = (fresh or ghosts or [None])[0]
    me = {"user_id": user["id"], "rp_before": user["rp"]}
    bot = bots.pick(lang, user["rp"])                  # online and free bots only (at night maybe just one)
    far = bot is not None and abs(bot["rp"] - user["rp"]) > 400
    if bot is not None and (gh is None or (not far and random.random() < 0.5)):
        return _create("bot", _question([user["id"]], lang), [me, {"user_id": bot["id"], "rp_before": bot["rp"],
                                                                     "status": "bot"}], lang)
    if gh is not None:
        owner = rating(gh["user_id"], lang)
        return _create("ghost", gh["question"], [me, {
            "user_id": gh["user_id"], "rp_before": owner["rp"] or gh["rp_before"], "is_ghost": 1,
            "status": "done", "duration": gh["duration"], "overall": gh["overall"], "scores": gh["scores"],
            "extras": gh["extras"]}], lang)
    return _create("bot", _question([user["id"]], lang), [me, {"user_id": None, "rp_before": user["rp"], "status": "bot"}], lang)


def _create(kind, question, players, lang="en"):
    mid = uuid.uuid4().hex[:16]
    now = time.time()
    reveal = now + COUNTDOWN
    speak = reveal + READ_S
    db.run("INSERT INTO matches (id, season, kind, question, created, reveal_at, speak_at, deadline, status, day, lang) "
           "VALUES (?,?,?,?,?,?,?,?,'live',?,?)", mid, ranks.season_id(), kind, question, now, reveal, speak,
           speak + MAX_S + GRACE, plans.today(), lang)
    for slot, p in enumerate(players):
        db.run("INSERT INTO match_players (match_id, slot, user_id, is_ghost, rp_before, status, duration, overall, "
               "scores, extras) VALUES (?,?,?,?,?,?,?,?,?,?)", mid, slot, p["user_id"], p.get("is_ghost", 0),
               p["rp_before"], p.get("status", "waiting"), p.get("duration"), p.get("overall"), p.get("scores"),
               p.get("extras"))
    return mid


# ------------------------------------------------------------------ answers

def save_answer(user, match_id, f, stream_id=None):
    """The recorded answer arrives (the browser sends it as soon as the player stops)."""
    from server import media, worker
    m = db.one("SELECT * FROM matches WHERE id=?", match_id)
    p = db.one("SELECT * FROM match_players WHERE match_id=? AND user_id=? AND is_ghost=0", match_id, user["id"])
    if m is None or p is None:
        return "not_found"
    now = time.time()
    if p["status"] != "waiting" or m["status"] != "live":
        return "answer_closed"
    if now > m["deadline"]:
        finish(match_id)
        return "answer_late"
    ext = Path(f.filename or "").suffix.lower() or ".webm"
    if ext not in {".webm", ".ogg", ".oga", ".opus", ".mp4", ".m4a", ".wav", ".mp3", ".aac"}:
        return "bad_file"
    worker.UPLOADS.mkdir(parents=True, exist_ok=True)
    src = worker.UPLOADS / f"m_{match_id}_{p['slot']}{ext}"
    f.save(src)
    if stream_id:
        from server import stream
        st = stream.take(user, stream_id)
        if st is not None:
            worker.STREAMS[f"m_{match_id}_{p['slot']}"] = st
    try:
        length = media.duration(src)
    except Exception:
        length = 0
    # the answer cannot be longer than the time since the recording started (+ a little for timing differences)
    if length < MIN_S - 0.5 or now < m["speak_at"] + MIN_S - 3:
        src.unlink(missing_ok=True)
        db.run("UPDATE match_players SET status='failed', error='ranked_too_short', duration=? WHERE match_id=? "
               "AND slot=?", length, match_id, p["slot"])
        finish(match_id)
        return None
    db.run("UPDATE match_players SET status='uploaded', src_path=?, duration=? WHERE match_id=? AND slot=?",
           str(src), min(length, MAX_S), match_id, p["slot"])
    worker.submit_ranked(match_id, p["slot"])
    return None


def analyse_answer(match_id, slot):
    """Runs in the analysis thread (before normal recordings: a live match is waiting)."""
    from server import media, worker
    from coach import rate
    p = db.one("SELECT * FROM match_players WHERE match_id=? AND slot=?", match_id, slot)
    if p is None or p["status"] not in ("uploaded", "running"):
        return
    db.run("UPDATE match_players SET status='running' WHERE match_id=? AND slot=?", match_id, slot)
    src = Path(p["src_path"])
    audio = worker.AUDIO / f"m_{match_id}_{slot}.ogg"
    ctx = None
    try:
        worker.AUDIO.mkdir(parents=True, exist_ok=True)
        gain = media.to_audio(src, audio, MAX_S)
        ctx = worker.use_stream(worker.STREAMS.pop(f"m_{match_id}_{slot}", None), audio, gain)
        ctx.__enter__()                              # parts already done while the player was speaking
        mlang = db.one("SELECT lang FROM matches WHERE id=?", match_id)["lang"]
        d = rate.analyse(audio, cache=False, max_seconds=MAX_S, lang=mlang)
        if d["n_words"] < worker.MIN_WORDS:
            raise worker.NotEnoughSpeech(d["n_words"])
        from coach import profanity
        warned = False
        if p["user_id"] and profanity.find(d.get("text", "")):
            if not strike(p["user_id"]):
                raise Profane()                          # not the first time: a loss, never played to the opponent
            warned = True                                # first time ever: only a warning
        worker.check_topic(d, db.one("SELECT question FROM matches WHERE id=?", match_id)["question"], p["user_id"])
        res = worker.check_integrity(d, audio, p["user_id"], SECTIONS, original=src)
        lv = res["level"]
        extras = {"words": d["n_words"], "fillers": d["fluency"].get("fillers", 0),
                  "mistakes": sum(len(s["mistakes"]) for s in d["grammar_results"]),
                  "b2": lv["vocabulary"]["b2_plus"], "cefr": lv["cefr"], "off_topic": bool(res.get("off_topic")),
                  "topic": res.get("topic_verdict"), "text": d.get("text", "")[:2000],
                  "profanity": "warn" if warned else None, "integrity": res.get("integrity")}
        d["profanity"] = warned
        db.run("UPDATE match_players SET status='done', overall=?, scores=?, extras=?, audio_path=?, data=? "
               "WHERE match_id=? AND slot=?", res["overall"], json.dumps(res["sections"]), json.dumps(extras),
               str(audio), json.dumps(d, ensure_ascii=False), match_id, slot)
        audio = None                                    # kept: one of the user's last 10 recordings
        if p["user_id"]:
            worker.trim_audios(p["user_id"])
    except Exception as e:
        if isinstance(e, worker.NotEnoughSpeech):
            error = f"not_enough_speech:{e.args[0]}"
        elif isinstance(e, Profane):
            error = "profanity"
        else:
            traceback.print_exc()
            error = "failed_sub"
        db.run("UPDATE match_players SET status='failed', error=? WHERE match_id=? AND slot=?", error, match_id, slot)
    finally:
        if ctx is not None:
            ctx.__exit__(None, None, None)
        src.unlink(missing_ok=True)
        if audio is not None:
            audio.unlink(missing_ok=True)      # failed answers keep no audio
    finish(match_id)


# ------------------------------------------------------------------ result

def _bot_scores(uid, rp_gap=0):
    """The bot plays near the player's own recent level, so it is a fair, beatable opponent (a ranked bot a bit
    stronger or weaker by its RP: rp_gap = bot RP - player RP)."""
    recent = [r["overall"] for r in db.all_("SELECT overall FROM match_players WHERE user_id=? AND is_ghost=0 "
                                            "AND overall IS NOT NULL ORDER BY rowid DESC LIMIT 10", uid)]
    if not recent:
        recent = [r["overall"] for r in db.all_("SELECT overall FROM recordings WHERE user_id=? AND status='done' "
                                                "ORDER BY created DESC LIMIT 5", uid)]
    base = (sum(recent) / len(recent) if recent else 65) + max(-5, min(5, rp_gap / 60))
    overall = max(30, min(92, round(random.gauss(base, 6))))
    scores = {s: max(20, min(98, round(random.gauss(overall, 5)))) for s in SECTIONS}
    overall = max(30, min(92, round(sum(scores.values()) / 4)))
    return overall, scores


BOT_STRONG_WR = 70            # season win rate (%) above which bots mostly beat the player (user, 2026-11-30)
BOT_MARGINS = (3, 4, 7, 8)    # points a bot wins or loses by


def _bot_vs(uid, overall):
    """A bot's score against a player who answered: it wins 70% of the time if the player's win rate this season is
    above 70%, otherwise it wins 30% of the time; it wins or loses by 3-4 or 7-8 points."""
    wr = rewards.stats(uid, ranks.season_id())["win_rate"]          # before this match (it has no result yet)
    bot_wins = random.random() < (0.7 if wr > BOT_STRONG_WR else 0.3)
    margin = random.choice(BOT_MARGINS)
    target = max(0, min(100, overall + margin if bot_wins else overall - margin))
    scores = {s: max(0, min(100, round(random.gauss(target, 4)))) for s in SECTIONS}
    for s in random.sample(SECTIONS, len(SECTIONS)):                 # make the four average to the target exactly
        diff = target * 4 - sum(scores.values())
        scores[s] = max(0, min(100, scores[s] + diff))
    return target, scores


def finish(match_id):
    """Decide the match once every answer is scored (or its time is over). Safe to call many times."""
    shielded = set()
    new_awards = {}
    with LOCK:
        m = db.one("SELECT * FROM matches WHERE id=?", match_id)
        if m is None or m["status"] != "live":
            return
        now = time.time()
        ps = [dict(p) for p in db.all_("SELECT * FROM match_players WHERE match_id=? ORDER BY slot", match_id)]
        for p in ps:
            if p["status"] == "waiting" and now > m["deadline"]:
                p["status"] = "missed"
                db.run("UPDATE match_players SET status='missed', error='ranked_missed' WHERE match_id=? AND slot=?",
                       match_id, p["slot"])
        if any(p["status"] in ("waiting", "uploaded", "running") for p in ps):
            return
        bot_slots = {p["slot"] for p in ps if p["status"] == "bot"}     # the Speakoff Bot or a ranked bot (server/bots.py)
        human = next(p for p in ps if p["user_id"] is not None and not p["is_ghost"] and p["slot"] not in bot_slots)
        for p in ps:
            if p["status"] == "bot":
                if human["status"] == "done" and human["overall"] is not None:
                    p["overall"], sc = _bot_vs(human["user_id"], human["overall"])
                else:                                    # the player did not answer: the bot just plays its level
                    p["overall"], sc = _bot_scores(human["user_id"], p["rp_before"] - human["rp_before"] if p["user_id"] else 0)
                p["scores"], p["status"] = json.dumps(sc), "done"
                dur, extras = bots.answer_details(p["user_id"], sc) if p["user_id"] else (None, None)
                db.run("UPDATE match_players SET status='done', overall=?, scores=?, duration=?, extras=? "
                       "WHERE match_id=? AND slot=?", p["overall"], p["scores"], dur, extras, match_id, p["slot"])
        a, b = ps
        ok_a, ok_b = a["status"] == "done", b["status"] == "done"
        if ok_a and ok_b:
            gap = a["overall"] - b["overall"]
            res = ("draw", "draw") if abs(gap) < DRAW_GAP else (("win", "loss") if gap > 0 else ("loss", "win"))
        elif ok_a or ok_b:
            res = ("win", "loss") if ok_a else ("loss", "win")
        else:
            res = ("none", "none")                       # neither answered: no RP change
        for p, r, o in ((a, res[0], b), (b, res[1], a)):
            delta = None
            if p["slot"] in bot_slots and p["user_id"] is not None and r != "none" and m["kind"] != "friendly":
                delta = bots.move_rp(p["user_id"], ranks.rp_change(p["rp_before"], o["rp_before"], r))
            elif p["user_id"] is not None and not p["is_ghost"] and r != "none" and m["kind"] != "friendly":
                u = rating(p["user_id"], m["lang"])
                delta = ranks.rp_change(p["rp_before"], o["rp_before"], r)
                if m["kind"] == "bot" and not any(q["user_id"] for q in ps if q["slot"] in bot_slots):
                    delta = round(delta / 2)                 # the old Speakoff Bot: half RP
                # a reached rank is kept: never below its division I (Gold I 0 RP = 900); Copper: never below 0
                delta = max(delta, ranks.rank_base(u["rp"]) - u["rp"])
                if delta < 0 and db.run("UPDATE users SET shields=shields-1 WHERE id=? AND shields>0",
                                        p["user_id"]).rowcount:
                    delta = 0                              # a rank shield (bought with credits) took the loss
                    shielded.add(p["slot"])
                add_rp(p["user_id"], m["lang"], delta)
            db.run("UPDATE match_players SET result=?, rp_delta=? WHERE match_id=? AND slot=?", r, delta, match_id,
                   p["slot"])
        db.run("UPDATE matches SET status='done' WHERE id=?", match_id)
        players = [p for p in ps if p["user_id"] is not None and not p["is_ghost"] and p["slot"] not in bot_slots]
    for p in players:                                       # skills / achievements earned by this match
        try:
            new_awards[p["slot"]] = rewards.evaluate(p["user_id"])["new"]
        except Exception:
            traceback.print_exc()
            new_awards[p["slot"]] = []
        row = db.one("SELECT extras FROM match_players WHERE match_id=? AND slot=?", match_id, p["slot"])
        extras = json.loads(row["extras"] or "{}")
        extras["new_awards"] = new_awards[p["slot"]]
        if p["slot"] in shielded:
            extras["shield"] = True
        db.run("UPDATE match_players SET extras=? WHERE match_id=? AND slot=?", json.dumps(extras), match_id, p["slot"])


REPORTS_FOR_BAN, BAN_DAYS = 3, 7


class Profane(Exception):
    pass


def strike(uid):
    """Count one answer with bad language. True if it was the player's first ever (= only a warning)."""
    first = db.one("SELECT profanity_strikes n FROM users WHERE id=?", uid)["n"] == 0
    db.run("UPDATE users SET profanity_strikes=profanity_strikes+1 WHERE id=?", uid)
    return first


def ban_until(user):
    b = user["ranked_ban_until"]
    return b if b and b > time.time() else None


def report(user, match_id):
    """Report the opponent whose answer had bad language. 3 reports = 1-week Ranked ban."""
    me = db.one("SELECT slot FROM match_players WHERE match_id=? AND user_id=? AND is_ghost=0", match_id, user["id"])
    opp = db.one("SELECT user_id, error FROM match_players WHERE match_id=? AND user_id IS NOT NULL AND user_id!=? "
                 "AND is_ghost=0", match_id, user["id"])
    if me is None or opp is None or opp["error"] != "profanity":
        return "not_found"
    if db.one("SELECT 1 FROM reports WHERE match_id=? AND reporter_id=?", match_id, user["id"]):
        return "already_reported"
    db.run("INSERT INTO reports (match_id, reporter_id, reported_id, created) VALUES (?,?,?,?)",
           match_id, user["id"], opp["user_id"], time.time())
    db.run("UPDATE users SET reports_open=reports_open+1 WHERE id=?", opp["user_id"])
    if db.one("SELECT reports_open n FROM users WHERE id=?", opp["user_id"])["n"] >= REPORTS_FOR_BAN:
        db.run("UPDATE users SET reports_open=0, ranked_ban_until=? WHERE id=?", time.time() + BAN_DAYS * 86400, opp["user_id"])
    return None


FREE_EMOTES = ("sticker_wave", "sticker_thumbs")   # everyone can send these two
EMOTE_GAP, EMOTE_MAX, EMOTE_SHOW = 2.5, 12, 6       # seconds between, per match, seconds visible


def send_emote(user, match_id, sticker):
    """A sticker during the match (not while answering). Returns None or an error key."""
    me = db.one("SELECT slot FROM match_players WHERE match_id=? AND user_id=? AND is_ghost=0", match_id, user["id"])
    m = db.one("SELECT status FROM matches WHERE id=?", match_id)
    if me is None or m is None:
        return "not_found"
    if sticker not in FREE_EMOTES and sticker not in cosmetics.owned(user["id"], user):
        return "not_owned"
    sent = db.all_("SELECT at FROM match_emotes WHERE match_id=? AND slot=? ORDER BY at DESC", match_id, me["slot"])
    if len(sent) >= EMOTE_MAX or (sent and time.time() - sent[0]["at"] < EMOTE_GAP):
        return "emote_wait"
    db.run("INSERT INTO match_emotes (match_id, slot, sticker, at) VALUES (?,?,?,?)", match_id, me["slot"], sticker, time.time())
    return None


def view(user, match_id):
    m = db.one("SELECT * FROM matches WHERE id=?", match_id)
    me = db.one("SELECT * FROM match_players WHERE match_id=? AND user_id=? AND is_ghost=0", match_id, user["id"])
    if m is None or me is None:
        return None
    if m["status"] == "done":
        recent = {r["match_id"] for r in db.all_(
            "SELECT p.match_id FROM match_players p JOIN matches mm ON mm.id=p.match_id WHERE p.user_id=? "
            "AND p.is_ghost=0 AND mm.status='done' ORDER BY mm.created DESC LIMIT ?", user["id"], HISTORY)}
        if match_id not in recent:
            return None                                 # only the last 10 matches are kept as a log
    if m["status"] == "live" and time.time() > m["deadline"]:
        finish(match_id)
        m = db.one("SELECT * FROM matches WHERE id=?", match_id)
    now = time.time()
    done = m["status"] == "done"
    if not done:                                         # a ranked bot sends stickers like a person (server/bots.py)
        for p in db.all_("SELECT * FROM match_players WHERE match_id=? AND status='bot' AND user_id IS NOT NULL", match_id):
            b = db.one("SELECT * FROM users WHERE id=?", p["user_id"])
            if bots.is_bot(b):
                open_ = (me["status"] == "waiting" and now < m["speak_at"]) or me["status"] in ("uploaded", "running")
                bots.emote_tick(m, me["slot"], p["slot"], b, open_)
    players = []
    has_bot_user = False
    for p in db.all_("SELECT * FROM match_players WHERE match_id=? ORDER BY slot", match_id):
        u = db.one("SELECT * FROM users WHERE id=?", p["user_id"]) if p["user_id"] else None
        c = card(u, p["rp_before"]) if (u or not p["is_ghost"]) else card(None, p["rp_before"])
        if p["user_id"] and u is None:
            c.update(username="—", bot=False)
        status = p["status"]
        if bots.is_bot(u):                              # a ranked bot looks like a player: speaking, then scoring
            has_bot_user = True
            status = "waiting" if me["status"] == "waiting" else "running" if status == "bot" else status
        c.update(slot=p["slot"], me=p["slot"] == me["slot"], ghost=bool(p["is_ghost"]),
                 state={"waiting": "speaking", "uploaded": "scoring", "running": "scoring"}
                 .get(status, "ready") if not done else status)
        if done:
            extras = json.loads(p["extras"] or "{}")
            err = p["error"] or ""
            c.update(overall=p["overall"], scores=json.loads(p["scores"] or "null"), result=p["result"],
                     rp_delta=p["rp_delta"], rp_after=p["rp_before"] + (p["rp_delta"] or 0),
                     rank_after=rank_for(p["user_id"], p["rp_before"] + (p["rp_delta"] or 0)),
                     error={"not_enough_speech": "ranked_no_speech", "profanity": "profanity_loss"}.get(err.split(":")[0], err.split(":")[0]) or None, error_n=err.split(":")[1] if ":" in err else None,
                     words=extras.get("words"), cefr=extras.get("cefr"), off_topic=bool(extras.get("off_topic")), topic=extras.get("topic"),
                     integrity=extras.get("integrity"))
            if p["slot"] != me["slot"] and u is not None and u["share_answers"] and not p["is_ghost"]:
                c["audio"] = bool(p["audio_path"]) and Path(p["audio_path"]).exists()   # the opponent shares answers
            if p["slot"] != me["slot"] and err == "profanity" and p["user_id"]:
                c["can_report"] = not db.one("SELECT 1 FROM reports WHERE match_id=? AND reporter_id=?", match_id, user["id"])
            if p["slot"] == me["slot"]:
                c["profanity_warn"] = extras.get("profanity") == "warn"
                c["new_awards"] = extras.get("new_awards", [])
                c["audio"] = bool(p["audio_path"]) and Path(p["audio_path"]).exists()
                c["shield"] = bool(extras.get("shield"))
                c["analysis"] = bool(p["data"])                 # my full analysis (/api/ranked/match/<id>/analysis)
        players.append(c)
    return {"id": m["id"], "kind": "player" if has_bot_user and m["kind"] == "bot" else m["kind"], "status": m["status"], "now": now, "reveal_at": m["reveal_at"],
            "speak_at": m["speak_at"], "deadline": m["deadline"], "min_s": MIN_S, "max_s": MAX_S,
            "question": m["question"] if now >= m["reveal_at"] - 0.3 else None,
            "my_state": me["status"], "players": players,
            "emotes": [dict(e) for e in db.all_("SELECT slot, sticker, at FROM match_emotes WHERE match_id=? AND at>? ORDER BY at",
                                                 match_id, now - EMOTE_SHOW)]}


def overview(user):
    user = ensure_season(user)
    start, end = ranks.season_dates()
    history = []
    for r in db.all_("SELECT m.id, m.created, m.kind, m.question, p.result, p.overall, p.rp_delta, o.overall opp, "
                     "p.data IS NOT NULL has_analysis, "
                     "o.user_id opp_id, o.is_ghost opp_ghost FROM match_players p JOIN matches m ON m.id=p.match_id "
                     "JOIN match_players o ON o.match_id=p.match_id AND o.slot!=p.slot "
                     "WHERE p.user_id=? AND p.is_ghost=0 AND m.status='done' ORDER BY m.created DESC LIMIT ?",
                     user["id"], HISTORY):
        opp = db.one("SELECT username FROM users WHERE id=?", r["opp_id"]) if r["opp_id"] else None
        history.append({"id": r["id"], "created": r["created"], "result": r["result"], "me": r["overall"],
                        "opp": r["opp"], "rp_delta": r["rp_delta"], "analysis": bool(r["has_analysis"]), "kind": "player" if opp and r["kind"] == "bot" else r["kind"],
                        "opp_name": opp["username"] if opp else ("Speakoff Bot" if r["kind"] == "bot" else "—")})
    return {"me": card(user), "lang": lang_of(user), "langs": plans.learn_langs(user), "ban_until": ban_until(user), "max_rank": ranks.rank_of(max(user["best_rp"], user["rp"])),
            "season": ranks.season_id(), "season_no": ranks.season_number(), "season_end": end.isoformat(),
            "limits": limits(user), "live": active_match(user["id"]), "history": history,
            "rules": {"read_s": READ_S, "min_s": MIN_S, "max_s": MAX_S}}


BOARD_SIZE = {"global": 50, "national": 30}    # top players shown (user, 2026-11-30); friends: all of them
NATIONAL_MIN = 20         # a country's board opens once it has 20 ranked players this season (user, 2026-11-26)


def _row(u, me_id):
    from server import friends                           # (friends imports this module)
    return {"username": u["username"], "rank": rank_for(u["id"], u["rp"]), "me": u["id"] == me_id,
            "status": None if u["id"] == me_id else friends.shown_status(u),     # online dot: green / yellow
            "photo": f"/api/photo/{u['username']}?v={u['photo']}" if u["photo"] else None, "frame": u["frame"],
            "country": u["country"], "name_style": cosmetics.worn(u, "name_style")}


def leaderboard(user, scope="global", limit=50):
    """Highest-rated players this season (who played at least one ranked match): worldwide, in one country (once
    it has NATIONAL_MIN players) or among the player's friends (every friend, even without a match yet)."""
    user = ensure_season(user)
    if scope == "friends":
        ids = [r["friend_id"] for r in db.all_("SELECT friend_id FROM friendships WHERE user_id=? AND status='accepted'",
                                                user["id"])]
        people = [user] + [ensure_season(u) for u in (db.one("SELECT * FROM users WHERE id=?", i) for i in ids) if u]
        people.sort(key=lambda u: (-u["rp"], u["id"]))
        place = next(i for i, u in enumerate(people) if u["id"] == user["id"]) + 1
        start = max(limit, place - 3)
        around = [{**_row(u, user["id"]), "place": start + i + 1} for i, u in enumerate(people[start:start + 5])] if place > limit else []
        return {"scope": scope, "country": user["country"], "board": [_row(u, user["id"]) for u in people[:limit]], "around": around,
                "me_place": place, "me": {**card(user), "country": user["country"]}, "season_no": ranks.season_number(),
                "friends": len(ids)}
    sid = ranks.season_id()
    # one rank per player for all languages, so both boards mix every language (user, 2026-11-25)
    src, rpc, sc = "users u", "u.rp", "u.season"
    # ranked bots (server/bots.py) are on the boards too, like players
    # (bots too only once they played this season: no wall of freshly reset 300s / 900s, user 2026-12-01)
    where, args = (f"{sc}=? AND ((u.is_bot=1 AND u.bot_season_matches>0) OR EXISTS (SELECT 1 FROM match_players p JOIN matches m ON m.id=p.match_id "
                   "WHERE p.user_id=u.id AND p.is_ghost=0 AND m.kind!='friendly' AND m.season=?))"), [sid, sid]
    if scope == "national":
        if not user["country"]:
            return {"scope": scope, "country": None, "board": [], "me_place": None}
        where += " AND u.country=?"
        args.append(user["country"])
        n = db.one(f"SELECT COUNT(*) n FROM {src} WHERE {where}", *args)["n"]
        if n < NATIONAL_MIN:
            return {"scope": scope, "country": user["country"], "board": [], "me_place": None, "locked": True,
                    "count": n, "need": NATIONAL_MIN, "me": {**card(user), "country": user["country"]},
                    "season_no": ranks.season_number()}
    rows = db.all_(f"SELECT u.* FROM {src} WHERE {where} ORDER BY {rpc} DESC, u.id LIMIT ?", *args, limit)
    board = [_row(u, user["id"]) for u in rows]
    me_place = None
    if db.one(f"SELECT 1 FROM {src} WHERE {where} AND u.id=?", *args, user["id"]):
        me_place = db.one(f"SELECT COUNT(*) n FROM {src} WHERE {where} AND ({rpc}>? OR ({rpc}=? AND u.id<?))",
                          *args, user["rp"], user["rp"], user["id"])["n"] + 1
    around = []
    if me_place and me_place > len(board):                # outside the top: me and 2 places above / below (user, 2026-12-03)
        start = max(len(board), me_place - 3)
        rows = db.all_(f"SELECT u.* FROM {src} WHERE {where} ORDER BY {rpc} DESC, u.id LIMIT 5 OFFSET ?", *args, start)
        around = [{**_row(u, user["id"]), "place": start + i + 1} for i, u in enumerate(rows)]
    return {"scope": scope, "country": user["country"], "board": board, "me_place": me_place, "around": around,
            "me": {**card(user), "country": user["country"]}, "season_no": ranks.season_number()}


def sweep_loop():
    """Finish matches whose time ran out while nobody was looking."""
    while True:
        try:
            for m in db.all_("SELECT id FROM matches WHERE status='live' AND deadline<?", time.time()):
                finish(m["id"])
        except Exception:
            traceback.print_exc()
        time.sleep(15)
