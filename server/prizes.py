"""Season-end prizes (user, 2026-12-01).

When a season ends, the final boards are read once (before anybody's RP is reset for the new season):
- global top 30 and national top 10 get a frame and an emote (sticker) that are never sold;
- global top 300 and national top 100 get credits, more for a higher place (both boards add up).
National boards count only in countries whose board is open (ranked.NATIONAL_MIN players).
The pre-season (before Season 1, see ranks.FIRST_SEASON) gives no prizes. Bots are on the boards, so they win
prizes too, like players. Each winner sees their prizes once in a pop-up (seen=1 afterwards).
"""

import json
import threading
import time

from server import db, ranks

GLOBAL_TOP, NATIONAL_TOP = 300, 100              # places that win credits
GLOBAL_ITEMS, NATIONAL_ITEMS = 30, 10            # places that also win a frame and an emote


def global_items(place):
    if place == 1:
        return ["frame_g1", "sticker_g1"]
    if place <= 10:
        return ["frame_g10", "sticker_g10"]
    return ["frame_g30", "sticker_g30"] if place <= GLOBAL_ITEMS else []


def national_items(place):
    if place == 1:
        return ["frame_n1", "sticker_n1"]
    return ["frame_n10", "sticker_n10"] if place <= NATIONAL_ITEMS else []


def global_credits(place):
    """#1 3000, #10 about 2830, #100 about 1300, #300 100 (more to the top, less further down)."""
    return 0 if place > GLOBAL_TOP else int(round((100 + 2900 * ((GLOBAL_TOP - place) / (GLOBAL_TOP - 1)) ** 2) / 5) * 5)


def national_credits(place):
    """#1 1000, #10 about 830, #50 about 280, #100 50."""
    return 0 if place > NATIONAL_TOP else int(round((50 + 950 * ((NATIONAL_TOP - place) / (NATIONAL_TOP - 1)) ** 2) / 5) * 5)


PRIZE_ITEMS = ["frame_g1", "frame_g10", "frame_g30", "frame_n1", "frame_n10",
               "sticker_g1", "sticker_g10", "sticker_g30", "sticker_n1", "sticker_n10"]

_LOCK = threading.Lock()


def previous_season(sid=None):
    year, month = (int(x) for x in (sid or ranks.season_id()).split("-"))
    year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return f"{year}-{month}"


def _played(sid):
    """Everyone on that season's boards: played a ranked (not friendly) match in it; bots by their history."""
    return db.all_(
        "SELECT u.* FROM users u WHERE u.season=? AND ((u.is_bot=1 AND u.bot_season_matches>0) OR EXISTS ("
        "SELECT 1 FROM match_players p JOIN matches m ON m.id=p.match_id WHERE p.user_id=u.id AND p.is_ghost=0 "
        "AND m.kind!='friendly' AND m.season=?)) ORDER BY u.rp DESC, u.id", sid, sid)


def finalize_previous():
    """Give out the prizes of the season that just ended, once. Called before any RP is reset for the new season
    (ranked.ensure_season, bots.sync), so the boards are still the final ones."""
    sid = previous_season()
    if ranks.season_number(sid) < 1:
        return 0                                   # the pre-season has no prizes
    if db.one("SELECT 1 FROM season_done WHERE season=?", sid):
        return 0
    with _LOCK:
        if db.one("SELECT 1 FROM season_done WHERE season=?", sid):
            return 0
        return _finalize(sid)


def _finalize(sid):
    from server import ranked
    people = _played(sid)
    wins = {}                                       # user id -> [(scope, place, country, items, credits)]
    for place, u in enumerate(people[:GLOBAL_TOP], 1):
        wins.setdefault(u["id"], []).append(("global", place, None, global_items(place), global_credits(place)))
    by_country = {}
    for u in people:
        if u["country"]:
            by_country.setdefault(u["country"], []).append(u)
    for country, us in by_country.items():
        if len(us) < ranked.NATIONAL_MIN:
            continue                               # that country's board was not open
        for place, u in enumerate(us[:NATIONAL_TOP], 1):
            wins.setdefault(u["id"], []).append(("national", place, country, national_items(place), national_credits(place)))
    now = time.time()
    for uid, rows in wins.items():
        for scope, place, country, items, credits in rows:
            db.run("INSERT OR IGNORE INTO season_prizes (season, user_id, scope, place, country, items, credits, created, seen) "
                   "VALUES (?,?,?,?,?,?,?,?,0)", sid, uid, scope, place, country, json.dumps(items), credits, now)
            for it in items:
                db.run("INSERT OR IGNORE INTO user_items (user_id, item, created) VALUES (?,?,?)", uid, it, now)
            if credits:
                db.run("UPDATE users SET credits=credits+? WHERE id=?", credits, uid)
            from server import mail
            mail.send(uid, "prize", {"season_no": ranks.season_number(sid), "scope": scope, "place": place,
                                     "country": country, "items": items, "credits": credits})
    db.run("INSERT INTO season_done (season, at, winners) VALUES (?,?,?)", sid, now, len(wins))
    return len(wins)


def unseen(uid):
    """Prizes the player has not seen yet (for the pop-up), with the season number."""
    rows = db.all_("SELECT * FROM season_prizes WHERE user_id=? AND seen=0 ORDER BY season, scope", uid)
    return [{"season": r["season"], "season_no": ranks.season_number(r["season"]), "scope": r["scope"],
             "place": r["place"], "country": r["country"], "items": json.loads(r["items"]), "credits": r["credits"]}
            for r in rows]


def mark_seen(uid):
    db.run("UPDATE season_prizes SET seen=1 WHERE user_id=? AND seen=0", uid)
