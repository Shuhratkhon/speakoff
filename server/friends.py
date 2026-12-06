"""Friends: search players, friend requests, friends list (with rank and who is online), friendly challenges.

A friendly match is a normal 1v1 match (same question, 5 s to read, 30-60 s of speaking, same scoring), but it
gives no RP and does not count for statistics or skills. It does count toward the matches a day (the models cost
the same). A challenge waits 2 minutes for the friend to accept.
"""

import time
import uuid

from server import bots, db, ranked

ONLINE_S = 120             # seen in the last 2 minutes = online
CHALLENGE_TTL = 120        # a challenge waits 2 minutes


def _uid(username):
    r = db.one("SELECT id FROM users WHERE username=?", (username or "").strip())
    return r["id"] if r else None


def _bot_replies(me, other=None):
    """Friend requests this player sent to ranked bots: accept the ones the bot has taken by now (server/bots.py)."""
    rows = db.all_("SELECT f.created sent_at, u.* FROM friendships f JOIN users u ON u.id=f.friend_id WHERE f.user_id=? "
                   "AND f.status='pending' AND u.is_bot=1" + (" AND u.id=?" if other else ""), *((me, other) if other else (me,)))
    for b in rows:
        if bots.accepts_friend(b, me, b["sent_at"]):
            db.run("UPDATE friendships SET status='accepted' WHERE user_id=? AND friend_id=?", me, b["id"])
            db.run("INSERT OR REPLACE INTO friendships (user_id, friend_id, status, created) VALUES (?,?,'accepted',?)",
                   b["id"], me, time.time())


def relation(me, other):
    """'friend' | 'sent' | 'received' | None"""
    _bot_replies(me, other)
    if db.one("SELECT 1 FROM friendships WHERE user_id=? AND friend_id=? AND status='accepted'", me, other):
        return "friend"
    if db.one("SELECT 1 FROM friendships WHERE user_id=? AND friend_id=? AND status='pending'", me, other):
        return "sent"
    if db.one("SELECT 1 FROM friendships WHERE user_id=? AND friend_id=? AND status='pending'", other, me):
        return "received"
    return None


def is_online(u):
    """Seen in the last 2 minutes; a ranked bot: inside its online hours (server/bots.py)."""
    if bots.is_bot(u):
        return bots.online(u)
    return bool(u["last_seen"] and time.time() - u["last_seen"] < ONLINE_S)


def shown_status(u):
    """What friends see: None (offline), "online", "match", "mock", "record" or "queue"."""
    if not is_online(u):
        return None
    if ranked.active_match(u["id"]):
        return "match"
    if db.one("SELECT 1 FROM ranked_queue WHERE user_id=? AND match_id IS NULL", u["id"]):
        return "queue"
    act = bots.activity(u) if bots.is_bot(u) else (u["activity"] or "online")
    if act in ("match", "queue"):
        return act
    return act if act in ("mock", "record") else "online"


def _card(u):
    c = ranked.card(ranked.ensure_season(u))
    c["online"] = is_online(u)
    if c["online"]:
        if ranked.active_match(u["id"]):
            c["activity"] = "match"
        elif db.one("SELECT 1 FROM ranked_queue WHERE user_id=? AND match_id IS NULL", u["id"]):
            c["activity"] = "queue"
        elif bots.is_bot(u):
            c["activity"] = bots.activity(u)          # bots look busy now and then too (yellow / in a match)
        else:
            c["activity"] = u["activity"] or "online"
    return c


def overview(me):
    _bot_replies(me)
    friends = [_card(u) for u in db.all_(
        "SELECT u.* FROM friendships f JOIN users u ON u.id=f.friend_id WHERE f.user_id=? AND f.status='accepted'", me)]
    friends.sort(key=lambda c: (not c["online"], -c["rank"]["rp"]))
    incoming = [_card(u) for u in db.all_(
        "SELECT u.* FROM friendships f JOIN users u ON u.id=f.user_id WHERE f.friend_id=? AND f.status='pending' "
        "ORDER BY f.created DESC", me)]
    outgoing = [_card(u) for u in db.all_(
        "SELECT u.* FROM friendships f JOIN users u ON u.id=f.friend_id WHERE f.user_id=? AND f.status='pending' "
        "ORDER BY f.created DESC", me)]
    return {"friends": friends, "incoming": incoming, "outgoing": outgoing, "challenges": pending_challenges(me)}


def search(me, q):
    q = (q or "").strip()
    if len(q) < 2:
        return []
    rows = db.all_("SELECT * FROM users WHERE username LIKE ? ESCAPE '\\' AND id!=? ORDER BY length(username), username "
                   "LIMIT 10", q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", me)
    return [{**_card(u), "relation": relation(me, u["id"])} for u in rows]


def request(me, username):
    other = _uid(username)
    if other is None or other == me:
        return "user_not_found"
    from server import blocks
    if blocks.between(me, other):
        return "user_not_found"                  # blocked either way: no requests
    rel = relation(me, other)
    if rel == "friend":
        return None
    if rel == "received":                      # they already asked: this accepts it
        return respond(me, username, True)
    db.run("INSERT OR IGNORE INTO friendships (user_id, friend_id, status, created) VALUES (?,?,'pending',?)",
           me, other, time.time())
    return None


def respond(me, username, accept):
    other = _uid(username)
    if other is None or relation(me, other) != "received":
        return "user_not_found"
    if accept:
        db.run("UPDATE friendships SET status='accepted' WHERE user_id=? AND friend_id=?", other, me)
        db.run("INSERT OR REPLACE INTO friendships (user_id, friend_id, status, created) VALUES (?,?,'accepted',?)",
               me, other, time.time())
    else:
        db.run("DELETE FROM friendships WHERE user_id=? AND friend_id=?", other, me)
    return None


def remove(me, username):
    other = _uid(username)
    if other is not None:
        db.run("DELETE FROM friendships WHERE (user_id=? AND friend_id=?) OR (user_id=? AND friend_id=?)",
               me, other, other, me)


# ------------------------------------------------------------------ friendly challenges

def pending_challenges(me):
    now = time.time()
    out = []
    for c in db.all_("SELECT c.*, u.username FROM challenges c JOIN users u ON u.id=c.from_id WHERE c.to_id=? "
                     "AND c.status='pending' AND c.created>?", me, now - CHALLENGE_TTL):
        out.append({"id": c["id"], "from": _card(db.one("SELECT * FROM users WHERE id=?", c["from_id"])),
                    "expires_in": round(c["created"] + CHALLENGE_TTL - now)})
    return out


def challenge(me_user, username):
    me = me_user["id"]
    other = _uid(username)
    if other is None or relation(me, other) != "friend":
        return None, "user_not_found"
    if shown_status(db.one("SELECT * FROM users WHERE id=?", other)) != "online":
        return None, "friend_not_free"            # only a friend shown as "● Online" can be challenged
    if ranked.limits(me_user)["left"] <= 0:
        return None, "no_matches_left"
    db.run("UPDATE challenges SET status='cancelled' WHERE from_id=? AND status='pending'", me)
    cid = uuid.uuid4().hex[:12]
    db.run("INSERT INTO challenges (id, from_id, to_id, created, status) VALUES (?,?,?,?,'pending')",
           cid, me, other, time.time())
    return cid, None


def challenge_state(me, cid):
    c = db.one("SELECT * FROM challenges WHERE id=? AND (from_id=? OR to_id=?)", cid, me, me)
    if c is None:
        return None
    status = c["status"]
    to = db.one("SELECT * FROM users WHERE id=?", c["to_id"])
    if status == "pending" and bots.is_bot(to):
        status = _bot_answer(c, to) or status
    if status == "pending" and time.time() > c["created"] + CHALLENGE_TTL:
        status = "expired"
        db.run("UPDATE challenges SET status='expired' WHERE id=?", cid)
    c = db.one("SELECT * FROM challenges WHERE id=?", cid)
    return {"id": cid, "status": status, "match": c["match_id"], "to": _card(to),
            "expires_in": max(0, round(c["created"] + CHALLENGE_TTL - time.time()))}


def _bot_answer(c, bot):
    """A ranked bot answers a friendly challenge a few seconds after it was sent: it accepts 7 times out of 10.
    Accepted: a friendly match where the bot plays like in ranked (its score is made when the match is decided)."""
    wait, accept = bots.answers_challenge(c["id"])
    if time.time() < c["created"] + wait:
        return None
    if not accept:
        db.run("UPDATE challenges SET status='declined' WHERE id=? AND status='pending'", c["id"])
        return "declined"
    with ranked.LOCK:
        if db.one("SELECT status FROM challenges WHERE id=?", c["id"])["status"] != "pending":
            return None
        a = db.one("SELECT * FROM users WHERE id=?", c["from_id"])
        lang = ranked.lang_of(a)
        mid = ranked._create("friendly", ranked._question([a["id"]], lang), [
            {"user_id": a["id"], "rp_before": ranked.rated(a)["rp"]},
            {"user_id": bot["id"], "rp_before": ranked.rating(bot["id"], lang)["rp"], "status": "bot"}], lang)
        db.run("UPDATE challenges SET status='accepted', match_id=? WHERE id=?", mid, c["id"])
    return "accepted"


def answer_challenge(me_user, cid, accept):
    me = me_user["id"]
    c = db.one("SELECT * FROM challenges WHERE id=? AND to_id=?", cid, me)
    if c is None or c["status"] != "pending" or time.time() > c["created"] + CHALLENGE_TTL:
        return None, "challenge_gone"
    if not accept:
        db.run("UPDATE challenges SET status='declined' WHERE id=?", cid)
        return None, None
    if ranked.limits(me_user)["left"] <= 0:
        return None, "no_matches_left"
    with ranked.LOCK:
        a = db.one("SELECT * FROM users WHERE id=?", c["from_id"])
        mid = ranked._create("friendly", ranked._question([a["id"], me], ranked.lang_of(a)), [
            {"user_id": a["id"], "rp_before": ranked.rated(a)["rp"]}, {"user_id": me, "rp_before": ranked.rated(me_user)["rp"]}],
        ranked.lang_of(a))
        db.run("UPDATE challenges SET status='accepted', match_id=? WHERE id=?", mid, cid)
    return mid, None


def cancel_challenge(me, cid):
    db.run("UPDATE challenges SET status='cancelled' WHERE id=? AND from_id=? AND status='pending'", cid, me)


# ------------------------------------------------------------------ invite links (user, 2026-12-06)
# speakoffapp.com/?ref=<username> (friend invite) or ...&battle=1 (friendly battle), shared through messengers.
# Opening it makes the two friends at once (the link is the inviter's own request). A NEW player who signs up
# through it gives the inviter INVITE_REWARD credits and gets INVITED_REWARD; only the first INVITE_CAP
# sign-ups per inviter pay out (a verified e-mail / phone is needed for every account).
INVITE_REWARD = 70
INVITED_REWARD = 40
INVITE_CAP = 20


def _befriend(a, b):
    for x, y in ((a, b), (b, a)):
        db.run("INSERT OR REPLACE INTO friendships (user_id, friend_id, status, created) VALUES (?,?,'accepted',?)",
               x, y, time.time())


def open_invite(me, ref):
    """A signed-in player opened someone's invite link: they become friends. Returns the inviter's username."""
    other = db.one("SELECT id, username, is_bot FROM users WHERE username=?", (ref or "").strip())
    if other is None or other["id"] == me or other["is_bot"]:
        return None
    from server import blocks
    if blocks.between(me, other["id"]):
        return None
    _befriend(me, other["id"])
    return other["username"]


def joined_by_invite(new_uid, ref):
    """A new account was made through an invite link: friends, and the invite rewards."""
    from server import mail
    inviter = db.one("SELECT id, username, is_bot FROM users WHERE username=?", (ref or "").strip())
    if inviter is None or inviter["is_bot"] or inviter["id"] == new_uid:
        return
    db.run("UPDATE users SET referred_by=? WHERE id=?", inviter["id"], new_uid)
    _befriend(new_uid, inviter["id"])
    new_name = db.one("SELECT username FROM users WHERE id=?", new_uid)["username"]
    n = db.one("SELECT COUNT(*) n FROM users WHERE referred_by=?", inviter["id"])["n"]
    if n <= INVITE_CAP:
        mail.send(inviter["id"], "invite", {"name": new_name}, credits=INVITE_REWARD)
        mail.send(new_uid, "invited", {"name": inviter["username"]}, credits=INVITED_REWARD)
