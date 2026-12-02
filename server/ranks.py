"""Ranks and seasons for Ranked mode.

7 ranks, each with 3 divisions of 100 RP (I -> II -> III, user 2026-11-24), Master has no divisions; instead Master players show
their full RP, e.g. "Master 1807" (user, 2026-11-26):
  Copper 0-299 · Bronze 300-599 · Silver 600-899 · Gold 900-1199 · Platinum 1200-1499 · Diamond 1500-1799 · Master 1800+
A season lasts 1 calendar month (decided 2026-11-23). At a new season: Copper stays Copper; Bronze, Silver, Gold start at Bronze I; Platinum, Diamond, Master at Gold I.
"""

from datetime import date, timedelta
from server import clock

RANKS = ["copper", "bronze", "silver", "gold", "platinum", "diamond", "master"]
RANK_SIZE = 300
DIV_SIZE = 100
MASTER_RP = RANK_SIZE * (len(RANKS) - 1)        # 1800


# RP per match: higher ranks win AND lose less; wins are worth a bit more than losses so players can climb;
# the opponent's RP matters less than in plain Elo (scale 800 instead of 400).
K_BY_RANK = {"copper": 40, "bronze": 36, "silver": 32, "gold": 28, "platinum": 24, "diamond": 20, "master": 16}
WIN_BOOST = 1.2               # a win gives 20% more than a loss to an equal player takes
ELO_SCALE = 800
MIN_WIN, MIN_LOSS = 3, 3      # a win always gives something, a loss always costs something


def rp_change(my_rp, opp_rp, result):
    """RP won or lost by one match ("win" / "draw" / "loss"), before the bot halving and the 0 floor."""
    k = K_BY_RANK[rank_of(my_rp)["rank"]]
    expected = 1 / (1 + 10 ** ((opp_rp - my_rp) / ELO_SCALE))
    if result == "win":
        return max(round(k * (1 - expected) * WIN_BOOST), MIN_WIN)
    if result == "loss":
        return min(round(-k * expected), -MIN_LOSS)
    return round(k * (0.5 - expected))


# New season (user, 2026-11-26): Copper stays Copper; Bronze, Silver, Gold -> Bronze I; Platinum, Diamond, Master -> Gold I
def season_start_rp(old_rp):
    index = rank_of(old_rp)["index"]
    if index == 0:
        return max(0, int(old_rp or 0))
    return RANK_SIZE * (1 if index <= 3 else 3)


def rank_of(rp):
    rp = max(0, int(rp or 0))
    if rp >= MASTER_RP:
        return {"rank": "master", "index": 6, "div": None, "rp": rp, "floor": MASTER_RP, "next": None}
    index = rp // RANK_SIZE
    step = (rp % RANK_SIZE) // DIV_SIZE           # 0, 1, 2
    floor = index * RANK_SIZE + step * DIV_SIZE
    return {"rank": RANKS[index], "index": index, "div": step + 1, "rp": rp, "floor": floor, "next": floor + DIV_SIZE}


def rank_base(rp):
    """Lowest RP of the rank this RP is in (its division I): a player never drops out of a rank they reached."""
    return rank_of(rp)["index"] * RANK_SIZE


def rank_floor(name):
    return RANKS.index(name) * RANK_SIZE


def season_id(d=None):
    d = d or clock.today()
    return f"{d.year}-{d.month}"


LAUNCH = (2026, 11)                           # the app opened in November 2026 (pre-season)
FIRST_SEASON = (2027, 1)                      # Season 1 = January 2027 (user, 2026-12-01); before it: pre-season (number <= 0)


def season_number(sid=None):
    year, month = (int(x) for x in (sid or season_id()).split("-"))
    return (year - FIRST_SEASON[0]) * 12 + month - FIRST_SEASON[1] + 1


COUNTRY_WEEK = 7      # the country can be changed once a season, in its first 7 days


def country_change(user):
    """Can the player change their country now? First choice is always free."""
    start, end = season_dates()
    week_end = start + timedelta(days=COUNTRY_WEEK - 1)
    if not user["country"]:
        return {"ok": True, "first": True}
    if clock.today() <= week_end and user["country_changed"] != season_id():
        return {"ok": True, "until": week_end.isoformat()}
    nxt = start if clock.today() < start else end
    return {"ok": False, "from": nxt.isoformat(), "to": (nxt + timedelta(days=COUNTRY_WEEK - 1)).isoformat()}


def season_dates(sid=None):
    sid = sid or season_id()
    year, month = (int(x) for x in sid.split("-"))
    start = date(year, month, 1)
    end = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)   # first day of the next season
    return start, end
