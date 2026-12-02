"""Ranked bots (user, 2026-11-29): 170 players that look like real learners, made once at start-up.

English 50 (Copper 20, Bronze 13, Silver 10, Gold 5, Platinum 2); Korean, Japanese, Spanish, German 30 each
(Copper 14, Bronze 7, Silver 4, Gold 3, Platinum 2). In each rank of each language half the bots have a profile
picture (an odd number: one more without). The pictures are anime characters, memes, cartoon characters, aesthetic
photos, odd animals and AI-made adult faces (server/data/bot_photos, picked and cropped by hand 2026-12-01); a face
gets a name that fits it.

Bots are rows in `users` with is_bot=1. They cannot sign in, show no "Bot" tag (user's choice), appear on the
leaderboards, and are the opponent when no player is free (server/ranked.py). Their RP moves with their matches
but never leaves their rank, so the numbers per rank stay as above.
"""

import json
import random
import shutil
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from server import db, ranks
from server import clock

SPEC = {
    "en": {"copper": 20, "bronze": 13, "silver": 10, "gold": 5, "platinum": 2},
    **{lang: {"copper": 14, "bronze": 7, "silver": 4, "gold": 3, "platinum": 2} for lang in ("ko", "ja", "es", "de")},
}
PHOTO_DIR = db.DATA / "bot_photos"
PHOTOS = db.DATA / "photos"

# picture kinds per language, as shares of the bots that have a picture (anime in every language)
PICTURE_MIX = {             # (user, 2026-12-01: no Pokémon / landmarks; memes, cartoons, aesthetic, odd animals)
    "en": {"anime": 4, "face": 4, "meme": 4, "cartoon": 4, "aesthetic": 4, "oop": 4},
    **{lang: {"anime": 3, "face": 2, "meme": 2, "cartoon": 2, "aesthetic": 3, "oop": 2} for lang in ("ko", "ja", "es", "de")},
}

# where the learners of each language come from (weights)
LEARNERS = {
    "en": {"UZ": 6, "KR": 5, "VN": 5, "ID": 4, "IN": 5, "CN": 4, "JP": 3, "RU": 4, "BR": 3, "TR": 3, "MX": 2, "ES": 2,
           "DE": 1, "PH": 2, "KZ": 1},
    "ko": {"UZ": 5, "VN": 5, "ID": 3, "US": 3, "JP": 2, "CN": 3, "RU": 2, "IN": 1, "PH": 2, "KZ": 2, "MN": 2},
    "ja": {"VN": 6, "CN": 4, "ID": 3, "US": 3, "KR": 2, "NP": 3, "UZ": 2, "BR": 1, "PH": 2, "IN": 1},
    "es": {"US": 6, "GB": 3, "DE": 2, "BR": 3, "KR": 2, "JP": 1, "CN": 2, "IT": 2, "FR": 2, "IN": 1, "RU": 1},
    "de": {"TR": 4, "RU": 3, "IN": 4, "UZ": 3, "US": 2, "CN": 2, "IT": 2, "ES": 2, "VN": 2, "UA": 3, "KR": 1},
}
UI_LANG = {"KR": "ko", "JP": "ja", "VN": "vi", "ID": "id", "IN": "hi", "NP": "hi", "CN": "zh", "RU": "ru", "UA": "ru",
           "KZ": "ru", "UZ": "uz", "DE": "de"}

# first names (male, female) and family names, romanised the way people type them in usernames
NAMES = {
    "US": (["jake", "tyler", "ethan", "ryan", "brandon", "logan", "mason", "kevin", "chris", "noah"],
           ["emily", "hannah", "madison", "ashley", "chloe", "olivia", "sarah", "kayla", "megan", "abby"],
           ["smith", "johnson", "miller", "davis", "wilson", "moore", "taylor", "anderson", "clark", "baker"]),
    "GB": (["oliver", "harry", "jack", "george", "alfie", "charlie", "liam", "callum"],
           ["amelia", "isla", "poppy", "ellie", "grace", "sophie", "freya", "lucy"],
           ["jones", "evans", "hughes", "walker", "wright", "turner", "hall", "cooper"]),
    "UZ": (["aziz", "sardor", "jasur", "bekzod", "otabek", "sherzod", "doston", "javohir", "ulugbek", "shohruh"],
           ["dilnoza", "madina", "nilufar", "sevara", "malika", "gulnoza", "kamola", "zarina", "shahzoda", "munisa"],
           ["karimov", "rahimov", "aliyev", "tursunov", "yusupov", "ergashev", "nazarov", "saidov", "umarov"]),
    "KZ": (["nurlan", "arman", "daniyar", "yerlan", "alibek", "timur"],
           ["aigerim", "dana", "aruzhan", "saule", "madina", "kamila"],
           ["nurlanov", "akhmetov", "serikbay", "zhaksybek", "omarov", "bekov"]),
    "MN": (["bat", "temuulen", "ganbold", "enkhjin", "bilguun"],
           ["anu", "solongo", "nomin", "saraa", "khulan"],
           ["bold", "erdene", "gan", "naran", "tsogt"]),
    "KR": (["minjun", "jihoon", "seojun", "hyunwoo", "dohyun", "junho", "taeyang", "sungmin", "jaewon", "woojin"],
           ["jiwoo", "seoyeon", "minji", "yuna", "hayoon", "soyeon", "eunji", "dahye", "jisoo", "chaewon"],
           ["kim", "lee", "park", "choi", "jung", "kang", "cho", "yoon", "jang", "lim"]),
    "JP": (["haruto", "yuto", "sota", "ren", "kaito", "riku", "takumi", "daiki", "shota", "kenta"],
           ["yui", "hina", "sakura", "aoi", "mei", "rin", "yuna", "misaki", "nanami", "haruka"],
           ["sato", "suzuki", "takahashi", "tanaka", "watanabe", "ito", "yamamoto", "nakamura", "kobayashi"]),
    "CN": (["wei", "hao", "jun", "lei", "chen", "yifan", "zihan", "haoran", "jiahao", "tianyu"],
           ["mei", "xin", "yuxuan", "ling", "jing", "xiaoyu", "ruoxi", "yiting", "wenjing", "lili"],
           ["wang", "li", "zhang", "liu", "chen", "yang", "huang", "zhao", "wu", "zhou"]),
    "VN": (["minh", "tuan", "duc", "huy", "khoa", "long", "nam", "quang", "thanh", "phong"],
           ["linh", "trang", "huong", "thao", "ngoc", "mai", "anh", "vy", "my", "lan"],
           ["nguyen", "tran", "le", "pham", "hoang", "vu", "dang", "bui", "do", "ngo"]),
    "ID": (["rizky", "fajar", "dimas", "bayu", "arif", "putra", "adit", "yoga", "reza", "ilham"],
           ["putri", "ayu", "dewi", "siti", "nabila", "anisa", "rani", "intan", "salsa", "dinda"],
           ["pratama", "saputra", "wijaya", "santoso", "hidayat", "nugroho", "setiawan", "kurniawan"]),
    "PH": (["mark", "john", "carlo", "paolo", "jerome", "kenneth", "miguel"],
           ["angel", "kim", "nicole", "princess", "joy", "bea", "trisha"],
           ["santos", "reyes", "cruz", "bautista", "garcia", "mendoza", "dela_cruz"]),
    "IN": (["arjun", "rahul", "rohan", "aditya", "karan", "vikram", "aman", "nikhil", "siddharth", "varun"],
           ["priya", "ananya", "sneha", "pooja", "riya", "kavya", "neha", "ishita", "divya", "aditi"],
           ["sharma", "verma", "patel", "gupta", "singh", "kumar", "reddy", "nair", "iyer", "joshi"]),
    "NP": (["sujan", "bibek", "anish", "prakash", "roshan", "suman", "kiran"],
           ["sita", "anjali", "pooja", "sabina", "srijana", "nisha", "binita"],
           ["shrestha", "thapa", "gurung", "tamang", "rai", "magar", "karki"]),
    "RU": (["dmitry", "artem", "maxim", "ivan", "nikita", "alexey", "sergey", "kirill", "egor", "pavel"],
           ["anastasia", "daria", "polina", "alina", "ksenia", "sofia", "maria", "elena", "vika", "yulia"],
           ["ivanov", "smirnov", "kuznetsov", "popov", "volkov", "sokolov", "morozov", "petrov", "orlov"]),
    "UA": (["andriy", "oleh", "taras", "bohdan", "yurii", "denys"],
           ["oksana", "iryna", "olena", "kateryna", "solomiia", "yana"],
           ["shevchenko", "kovalenko", "bondarenko", "tkachenko", "kravets", "melnyk"]),
    "BR": (["lucas", "gabriel", "pedro", "matheus", "rafael", "gustavo", "thiago", "felipe"],
           ["ana", "beatriz", "larissa", "camila", "julia", "leticia", "fernanda", "bruna"],
           ["silva", "santos", "oliveira", "souza", "lima", "costa", "pereira", "almeida"]),
    "MX": (["diego", "carlos", "luis", "jorge", "alejandro", "emiliano", "santiago"],
           ["fernanda", "valeria", "ximena", "daniela", "sofia", "andrea", "paola"],
           ["hernandez", "garcia", "martinez", "lopez", "gonzalez", "ramirez", "flores"]),
    "ES": (["pablo", "alvaro", "sergio", "javier", "adrian", "hugo", "mario", "raul"],
           ["lucia", "paula", "marta", "laura", "irene", "nerea", "alba", "carla"],
           ["garcia", "fernandez", "lopez", "martin", "sanchez", "perez", "gomez", "ruiz"]),
    "TR": (["emre", "burak", "mert", "can", "kerem", "yusuf", "baris", "onur"],
           ["elif", "zeynep", "ayse", "merve", "ece", "selin", "busra", "irem"],
           ["yilmaz", "kaya", "demir", "sahin", "celik", "ozturk", "aydin", "arslan"]),
    "DE": (["lukas", "felix", "jonas", "leon", "max", "niklas", "tim", "paul"],
           ["lena", "anna", "lea", "hannah", "laura", "marie", "julia", "sophie"],
           ["muller", "schmidt", "schneider", "fischer", "weber", "wagner", "becker", "hoffmann"]),
    "IT": (["marco", "luca", "matteo", "andrea", "davide", "simone"],
           ["giulia", "chiara", "francesca", "martina", "sara", "alessia"],
           ["rossi", "russo", "ferrari", "esposito", "bianchi", "romano", "ricci"]),
    "FR": (["lucas", "hugo", "louis", "theo", "nathan", "antoine", "maxime"],
           ["chloe", "manon", "camille", "ines", "lea", "clara", "juliette"],
           ["martin", "bernard", "dubois", "thomas", "robert", "richard", "petit"]),
}

# faces: AI-made adults only (no children), made to look like phone pictures; manifest "look" = "<region> <m|f>"
SKIP = set()
LOOK_COUNTRIES = {
    "eastasian": ["KR", "CN", "JP", "VN", "MN"], "seasian": ["VN", "ID", "PH"], "southasian": ["IN", "NP"],
    "white": ["US", "GB", "RU", "DE", "FR", "IT", "UA", "ES"], "centralasian": ["UZ", "KZ"],
    "latin": ["BR", "MX", "ES", "IT", "TR"], "black": ["US", "GB", "FR", "BR"], "mideast": ["TR"],
}


def username(rng, first, last, taken):
    """A username like real ones: jake_m98, s0phia_k, minjun0412, aziz__, dilnoza_07 ... (letters, digits, _)."""
    for _ in range(50):
        yy = rng.choice(["9" + str(rng.randint(5, 9)), "0" + str(rng.randint(0, 9)), str(rng.randint(10, 99))])
        year = str(rng.randint(1994, 2009))
        mmdd = f"{rng.randint(1, 12):02d}{rng.randint(1, 28):02d}"
        f = first.replace("_", "")
        pattern = rng.choice([
            f"{f}_{last[0]}{yy}", f"{f}{last}", f"{f}_{last}", f"{f}{yy}", f"{f}_{yy}", f"{f}{year}", f"{f}{mmdd}",
            f"{f}__", f"_{f}_", f"{f}0{rng.randint(1, 9)}", f"{last}_{f}", f"{f}{last[:3]}{rng.randint(1, 99)}",
            f"its{f}", f"{f}_x", f"x{f}x", f"real{f}", f"{f}.{last}".replace(".", "_"), f"{f}{last[0]}{rng.randint(0, 9)}",
        ])
        if rng.random() < 0.15:
            pattern = pattern.replace("o", "0", 1)
        if rng.random() < 0.15:
            pattern = pattern.capitalize()
        pattern = pattern[:20]
        if len(pattern) >= 3 and pattern.lower() not in taken:
            taken.add(pattern.lower())
            return pattern
    raise RuntimeError("no free username")


def person(rng, country, gender=None):
    males, females, lasts = NAMES[country]
    gender = gender or rng.choice("mf")
    first = rng.choice(males if gender == "m" else females)
    last = rng.choice(lasts)
    if gender == "f" and country in ("RU", "UZ", "KZ") and last.endswith(("ov", "ev", "in")):
        last += "a"                                    # Aliyev -> Aliyeva, Orlov -> Orlova
    return first, last


def _manifest():
    f = PHOTO_DIR / "manifest.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def _pictures(rng, lang, n, pool):
    """n pictures for one language's bots, mixed by PICTURE_MIX, taken out of the shared pool."""
    mix = PICTURE_MIX[lang]
    want = []
    total = sum(mix.values())
    for kind, share in mix.items():
        want += [kind] * round(n * share / total)
    while len(want) < n:
        want.append("anime")
    rng.shuffle(want)
    out = []
    for kind in want[:n]:
        cands = [p for p in pool if p["kind"] == kind and p["file"] not in SKIP and (kind != "place" or p.get("lang") == lang)
                 and (kind != "face" or p.get("look"))]
        if not cands:
            cands = [p for p in pool if p["kind"] == "anime" and p["file"] not in SKIP]
        if not cands:
            out.append(None)
            continue
        p = rng.choice(cands)
        pool.remove(p)
        out.append(p)
    return out


def ensure():
    """Make the bots if they are missing (once), and keep them in the current season."""
    if db.one("SELECT COUNT(*) n FROM users WHERE is_bot=1")["n"]:
        db.run("UPDATE users SET season=? WHERE is_bot=1", ranks.season_id())
        return 0
    rng = random.Random(20261129)                       # (then humanize() gives plans, histories, cosmetics)
    taken = {r["u"] for r in db.all_("SELECT lower(username) u FROM users")}
    pool = _manifest()
    made = 0
    now = datetime.now(timezone.utc)
    PHOTOS.mkdir(parents=True, exist_ok=True)
    for lang, per_rank in SPEC.items():
        n_pics = sum(n // 2 for n in per_rank.values())
        pics = _pictures(rng, lang, n_pics, pool)
        countries, weights = zip(*LEARNERS[lang].items())
        for rank, n in per_rank.items():
            with_pic = [True] * (n // 2) + [False] * (n - n // 2)
            rng.shuffle(with_pic)
            for has_pic in with_pic:
                pic = pics.pop() if has_pic and pics else None
                look = pic.get("look") if pic and pic["kind"] == "face" else None
                if look:
                    region, gender = look.split()
                    country = rng.choice([c for c in LOOK_COUNTRIES[region] if c in NAMES])
                else:
                    country, gender = rng.choices(countries, weights)[0], None
                first, last = person(rng, country, gender)
                name = username(rng, first, last, taken)
                floor = ranks.rank_floor(rank)
                rp = rng.randint(floor, floor + ranks.RANK_SIZE - 1)
                frames = ["none"] + [r for r in ranks.RANKS[:ranks.RANKS.index(rank) + 1]]
                frame = rng.choice(frames) if rng.random() < 0.45 else "none"
                display = rng.choice([first.capitalize(), first.capitalize(), f"{first.capitalize()} {last.capitalize()}", None])
                created = (now - timedelta(days=rng.randint(3, 60), minutes=rng.randint(0, 1440))).isoformat()
                cur = db.run(
                    "INSERT INTO users (username, pw_hash, contact, contact_type, lang, created, rp, best_rp, season, "
                    "country, frame, display_name, learn_lang, learn_langs, has_password, is_bot, photo, "
                    "privacy_version, voice_consent) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,1,0,0,0)",
                    name, "!", f"{name.lower()}@bots.speakoff.invalid", "email", UI_LANG.get(country, "en"), created,
                    rp, rp, ranks.season_id(), country,
                    frame, display, lang, lang)
                if pic:
                    shutil.copyfile(PHOTO_DIR / pic["file"], PHOTOS / f"{cur.lastrowid}.jpg")
                    db.run("UPDATE users SET photo=? WHERE id=?", int(time.time()), cur.lastrowid)
                made += 1
    return made


def is_bot(user):
    return bool(user is not None and "is_bot" in user.keys() and user["is_bot"])


def pick(lang, rp):
    """An online bot of this language that is free (not in a match, not recording or in a mock test), near this RP:
    one of the 4 nearest, so it is not always the same one. None if no bot of the language is free now."""
    from server import ranked
    free = [b for b in db.all_("SELECT * FROM users WHERE is_bot=1 AND learn_lang=? ORDER BY abs(rp-?)", lang, rp)
            if online(b) and not ranked.active_match(b["id"])]
    free = [b for b in free if activity(b) != "match"]               # busy in one of its own matches
    staying = [b for b in free if online(b, time.time() + 15 * 60)]   # not about to log off right after
    idle = [b for b in staying if activity(b) in ("online", "queue")]
    near = (idle or staying or free)[:4]
    return random.choice(near) if near else None


def move_rp(bot_id, delta):
    """A bot's RP changes like a player's; its season goal moves with it but stays inside its rank."""
    b = db.one("SELECT rp, bot_goal FROM users WHERE id=?", bot_id)
    new = max(0, b["rp"] + delta)
    g = b["bot_goal"] if b["bot_goal"] is not None else b["rp"]
    floor = ranks.rank_base(g)                           # the goal stays in its rank (the counts per rank stay)
    new_goal = max(floor, min(floor + ranks.RANK_SIZE - 1, g + delta))
    db.run("UPDATE users SET rp=?, best_rp=max(best_rp, ?), bot_goal=? WHERE id=?", new, new, new_goal, bot_id)
    return new - b["rp"]


SYNC_S = 60


def start_sync():
    """Keep the bots' RP in step with their matches, once a minute, in its own thread (not in a player's request)."""
    import threading

    def loop():
        while True:
            time.sleep(SYNC_S)
            try:
                sync()
            except Exception:                            # never stop the loop
                import traceback
                traceback.print_exc()
    threading.Thread(target=loop, daemon=True, name="bot-sync").start()


def sync():
    """Each bot's RP = after its last finished match this season (plus its real matches); best = highest ever."""
    from server import prizes
    prizes.finalize_previous()                           # last season's boards, before any bot is reset
    db.run("UPDATE users SET bot_goal=rp WHERE is_bot=1 AND bot_goal IS NULL")
    sid = ranks.season_id()
    for b in db.all_("SELECT * FROM users WHERE is_bot=1"):
        rows = history(b)
        now_rows = [r for r in rows if r["season"] == sid]
        after = [r["rp_before"] + r["rp_delta"] for r in rows]
        if now_rows:
            rp = now_rows[-1]["rp_before"] + now_rows[-1]["rp_delta"]
        else:                                            # no match yet this season: the reset point
            rp = ranks.season_start_rp(after[-1]) if after else 0
        real = db.one("SELECT COALESCE(SUM(p.rp_delta), 0) d, COUNT(*) n FROM match_players p JOIN matches m "
                      "ON m.id=p.match_id WHERE p.user_id=? AND p.is_ghost=0 AND m.kind!='friendly' AND m.season=? "
                      "AND p.rp_delta IS NOT NULL", b["id"], sid)
        rp = max(0, rp + real["d"])                     # its matches against real players count too
        best = max(after + [rp, b["best_rp"] or 0])       # a best rank never goes down
        db.run("UPDATE users SET rp=?, best_rp=?, season=?, bot_season_matches=? WHERE id=?", rp, best, sid,
               len(now_rows) + real["n"], b["id"])


# ------------------------------------------------------------------ online hours and friendly challenges (user, 2026-11-30)
# Every bot is online 4-5 hours a day (Plus 6-7, Pro 7.5-9: HOURS below), in 1-3 sittings of 30+ minutes,
# roughly between 07:00 and 01:00 of the app's clock (Korea time, server/clock.py; each bot's day starts and ends
# a little differently).
# The plan of a day comes from (bot id, local date), so it is the same on every request and needs no database.

DAY_START, DAY_END = 7 * 60, 25 * 60                 # minutes after local midnight (25:00 = 01:00 next day)
ACCEPT = 0.7                                         # share of friendly challenges a bot accepts


MIN_SITTING = 30                                     # minutes: nobody comes online for 5 minutes (user, 2026-12-01)
EDGE_HABIT, EDGE_DAY = 50, 25                        # +- minutes a bot's waking day moves: its habit, then each day


def _edges(bot_id, day):
    """(first, last) minute a bot can be online on `day`: around 07:00-01:00, but early birds start earlier, night owls
    stay later, and every day is a little different, so bots never start or stop on the very same minute."""
    habit = random.Random(f"edges:{bot_id}")
    lean = habit.uniform(-EDGE_HABIT, EDGE_HABIT)
    rng = random.Random(f"edges:{bot_id}:{day.isoformat()}")
    return (DAY_START + lean + rng.uniform(-EDGE_DAY, EDGE_DAY),
            DAY_END + lean + rng.uniform(-EDGE_DAY, EDGE_DAY))


def _sittings(bot_id, day, minutes=(360, 420)):
    """[(start, end)] in minutes after local midnight of `day`: the day's total (HOURS) in 1-3 sittings of at least
    MIN_SITTING minutes, with offline gaps of random length between them."""
    rng = random.Random(f"{bot_id}:{day.isoformat()}")
    total = rng.randint(*minutes)
    parts = rng.choice([1, 2, 2, 3, 3])
    weights = [rng.uniform(0.3, 1) for _ in range(parts)]
    spare = total - parts * MIN_SITTING
    lengths = [MIN_SITTING + spare * w / sum(weights) for w in weights]
    first, last = _edges(bot_id, day)
    free = max(0.0, last - first - total)            # the rest of the waking day, shared out as gaps
    cuts = sorted(rng.uniform(0, free) for _ in range(parts))
    out, used = [], 0.0
    for n, length in enumerate(lengths):
        t = first + cuts[n] + used
        out.append((t, t + length))
        used += length
    return out


ACTIVITY = [("online", 72), ("record", 17), ("mock", 11)]     # between its matches
ACT_SLOT = 9 * 60                                    # seconds one of those lasts at most
QUEUE_S = 90                                         # "looking for a match" shows this long before each match


def activity(user, now=None):
    """What an online bot is doing, as friends see it. "match" / "queue" come from its real match times (the same
    matches its statistics show); between matches it is idle ("online") or now and then recording / in a mock test."""
    now = time.time() if now is None else now
    for r in _rows(user):
        if r["created"] - QUEUE_S <= now < r["created"] + MATCH_S:
            return "queue" if now < r["created"] else "match"
    slot = int((now + (user["id"] * 137) % ACT_SLOT) // ACT_SLOT)
    rng = random.Random(f"act:{user['id']}:{slot}")
    names, weights = zip(*ACTIVITY)
    return rng.choices(names, weights)[0]


NIGHT = (23 * 60, 34 * 60)              # 23:00 - 10:00 next morning: night shifts so a bot is always online
NIGHT_SHIFTS = 3                          # (user, 2026-12-01: a player must find a match at any minute)
_BY_LANG = {}


def _lang_bots(lang):
    if lang not in _BY_LANG:
        _BY_LANG[lang] = [r["id"] for r in db.all_("SELECT id FROM users WHERE is_bot=1 AND learn_lang=? ORDER BY id", lang)]
    return _BY_LANG[lang]


def _night(lang, day):
    """[(bot id, start, end)] minutes after midnight of `day`: 3 night owls of this language cover 23:00-10:00,
    each shift overlapping the next by 20-40 minutes. Different bots every night."""
    ids = _lang_bots(lang)
    if not ids:
        return []
    rng = random.Random(f"night:{lang}:{day.isoformat()}")
    who = rng.sample(ids, min(NIGHT_SHIFTS, len(ids)))
    start, end = NIGHT[0] - rng.uniform(0, 30), NIGHT[1] + rng.uniform(0, 30)
    step = (end - start) / len(who)
    out = []
    for n, bid in enumerate(who):
        a = start + n * step - (rng.uniform(20, 40) if n else 0)
        out.append((bid, a, start + (n + 1) * step))
    return out


AFTER_MATCH = (10 * 60, 30 * 60)          # seconds a bot stays online after a match with a real player


def _just_played(user, now):
    """A bot that just finished a match with a real player stays around for a while (like a person who checks the
    result, sends a sticker, maybe queues again), whatever its plan for the day says."""
    r = db.one("SELECT m.id, m.created FROM matches m JOIN match_players p ON p.match_id=m.id "
               "WHERE p.user_id=? AND p.is_ghost=0 ORDER BY m.created DESC LIMIT 1", user["id"])
    if not r:
        return False
    stay = random.Random(f"stay:{r['id']}").uniform(*AFTER_MATCH)
    return r["created"] <= now < r["created"] + 300 + stay      # a match takes about 5 minutes


def online(user, now=None):
    """Whether a bot is online now (its plan for today, or the end of yesterday's plan after midnight)."""
    now = time.time() if now is None else now
    if _just_played(user, now):
        return True
    local = datetime.fromtimestamp(now, clock.TZ)          # one clock for everyone (server/clock.py)
    minute = local.hour * 60 + local.minute + local.second / 60
    for day, at in ((local.date(), minute), (local.date() - timedelta(days=1), minute + 24 * 60)):
        if any(a <= at < b for a, b in _sittings(user["id"], day, HOURS.get(user["plan"], HOURS["free"]))):
            return True
        if any(bid == user["id"] and a <= at < b for bid, a, b in _night(user["learn_lang"], day)):
            return True
    return False


FRIEND_ACCEPT = 0.6                                  # share of players' friend requests a bot accepts


def accepts_friend(bot, requester_id, sent):
    """Whether a bot accepts a player's friend request by now: 6 in 10 do, 2-90 minutes after it was sent and only
    while the bot is online (the others leave it unanswered, like many people do)."""
    rng = random.Random(f"friend:{bot['id']}:{requester_id}")
    if rng.random() >= FRIEND_ACCEPT:
        return False
    return time.time() >= sent + rng.uniform(120, 5400) and online(bot)


def answers_challenge(cid):
    """(seconds the bot takes to answer, accepts?) for a friendly challenge: fixed per challenge."""
    rng = random.Random(cid)
    return rng.uniform(4, 12), rng.random() < ACCEPT


# ------------------------------------------------------------------ members, histories, emotes (user, 2026-11-30)
# 15 bots have Plus (they wear the Plus name textures), 10 have Pro (the Pro name colours); members are online
# longer (Plus 6-7 h, Pro 7.5-9 h a day). Every bot has a believable past: ranked matches since its account was
# made, a few a day on the days it plays, at a level that fits its rank and slowly gets better. The past is not
# stored: it is rebuilt from the bot's id (the same every time), so its statistics, skills and achievements come
# from the normal code (server/rewards.py) like a player's. Bots also send stickers during matches.

N_PLUS, N_PRO = 15, 10
HOURS = {"free": (240, 300), "plus": (360, 420), "pro": (450, 540)}     # minutes online a day (user: 2 h less, 2026-11-30)
# (made believable 2026-11-30: real players score about 60-85, so do the bots; a player who stays in a rank wins
# about half the time, the ones higher up a little more because they climbed there)
LEVEL = {"copper": 60, "bronze": 64, "silver": 68, "gold": 72, "platinum": 76}      # average overall score
WIN_RATE = {"copper": 0.45, "bronze": 0.5, "silver": 0.52, "gold": 0.54, "platinum": 0.56}
# (user, 2026-12-01) Speakoff opened with Season 1 (November 2026), so no account is older than that: higher ranks
# joined early. Each season a bot starts from the same reset as players (ranks.season_start_rp) and climbs to
# its goal (users.bot_goal, the rank it has in SPEC) over 1-3 weeks; users.rp is where it is now (sync()).
JOIN_DAYS = {"copper": (0, 28), "bronze": (0, 22), "silver": (0, 16), "gold": (0, 10), "platinum": (0, 6)}
CLIMB_DAYS = (7, 22)                                    # days a bot takes to reach its goal in a season


def launch():
    return date(*ranks.LAUNCH, 1)


def join_date(rng, rank, today):
    """A believable sign-up time: some days after the launch, never later than yesterday."""
    lo, hi = JOIN_DAYS[rank]
    latest = max(0, (today - launch()).days - 1)
    day = launch() + timedelta(days=min(latest, rng.randint(lo, hi)))
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=rng.randint(0, 1439))


def goal(user):
    return user["bot_goal"] if user["bot_goal"] is not None else user["rp"]
PER_DAY = {"free": (1, 3), "plus": (1.5, 4), "pro": (2, 5)}              # ranked matches on a day it plays
DRAW = 0.02                                                              # a draw needs the very same score
PLAN_NAMES = {"plus": ["name_frost", "name_candy"], "pro": ["name_galaxy", "name_lava"]}
PLAN_EXTRAS = {"plus": ["enter_comet", "sticker_native"], "pro": ["enter_royal", "enter_vortex", "sticker_goat", "sticker_shush"]}
BUYABLE = {"name": ["name_ocean", "name_sunset", "name_mint", "name_royal", "name_gold", "name_neon", "name_aurora"],
           "enter": ["enter_slide", "enter_lightning", "enter_flame", "enter_shockwave", "enter_stars", "enter_portal"],
           "sticker": ["sticker_gg", "sticker_fire", "sticker_cool", "sticker_crown", "sticker_rocket", "sticker_clap",
                       "sticker_hundred", "sticker_target", "sticker_trophy", "sticker_diamond"]}


def _rank(rp):
    return ranks.RANKS[min(4, rp // ranks.RANK_SIZE)]


def trait(user):
    """The bot's lasting habits, from its id."""
    rng = random.Random(f"trait:{user['id']}")
    rank = _rank(goal(user))
    plan = user["plan"] if user["plan"] in PER_DAY else "free"
    return {
        "rank": rank, "plan": plan,
        "level": LEVEL[rank] + rng.uniform(-3, 3), "sd": rng.uniform(4, 6.5), "growth": rng.uniform(2, 6),
        "win": WIN_RATE[rank] + rng.uniform(-0.04, 0.04),
        "sections": {s: rng.uniform(-5, 5) for s in ("fluency", "grammar", "vocabulary", "pronunciation")},
        "per_day": rng.uniform(*PER_DAY[plan]) * RANK_PLAY[rank],
        "plays": rng.uniform(*PLAYS[rank]),                                          # share of days it plays
        "talk": rng.uniform(36, 58), "wpm": rng.uniform(85, 140), "fillers": rng.uniform(0.5, 5),
        "emote": rng.choices(["first", "reply", "both", "quiet"], [3, 4, 2, 2])[0],
        "show_skills": rng.choice([0, 1, 2, 2, 2]),
    }


PLAYS = {"copper": (0.25, 0.6), "bronze": (0.35, 0.7), "silver": (0.45, 0.8), "gold": (0.6, 0.9),
         "platinum": (0.75, 0.95)}                    # share of days it plays: climbing high takes many matches
RANK_PLAY = {"copper": 0.8, "bronze": 1.1, "silver": 1.5, "gold": 1.9, "platinum": 2.3}   # higher ranks play more
DAY_CAP = {"free": 3, "plus": 10, "pro": 20}                                                # the plans' ranked limits


def _day_matches(uid, tr, day):
    rng = random.Random(f"day:{uid}:{day.isoformat()}")
    if rng.random() > tr["plays"]:
        return 0
    return min(DAY_CAP[tr["plan"]], max(1, round(rng.gauss(tr["per_day"], tr["per_day"] / 3))))


def _windows(user, day):
    """Online minutes of `day` (after its midnight): its sittings, its night shift that night, and the part of
    the night before's shift after midnight."""
    out = list(_sittings(user["id"], day, HOURS.get(user["plan"], HOURS["free"])))
    out += [(a, min(b, 1440)) for bid, a, b in _night(user["learn_lang"], day) if bid == user["id"] and a < 1440]
    out += [(max(0, a - 1440), b - 1440) for bid, a, b in _night(user["learn_lang"], day - timedelta(days=1))
            if bid == user["id"] and b > 1440]
    return out


def _match_minutes(user, day, k, rng):
    """k start minutes (after midnight of `day`) inside the bot's online time that day, at least 6 minutes apart."""
    wins = sorted(_windows(user, day))
    total = sum(b - a for a, b in wins)
    if not total or not k:
        return []
    out = []
    for x in sorted(rng.uniform(0, total) for _ in range(k)):
        for a, b in wins:                                 # the x-th online minute of the day
            if x < b - a:
                out.append(a + x)
                break
            x -= b - a
    for i in range(1, len(out)):
        out[i] = max(out[i], out[i - 1] + 6)
    return out


_HIST = {}


def _rows(user):
    """Every match of the bot's plan up to the end of today (today's later ones too), built once a day."""
    today = clock.today()                               # the server's calendar, like ranks.season_id()
    key = (user["id"], goal(user), user["plan"], user["created"], today)
    if _HIST.get(user["id"], (None,))[0] != key:
        _HIST[user["id"]] = (key, _build(user, today))
    return _HIST[user["id"]][1]


def history(user, season=None):
    """The bot's ranked matches played so far (oldest first), in the shape of rewards.match_rows."""
    now = time.time()
    rows = [r for r in _rows(user) if r["created"] + MATCH_S <= now]       # only finished ones
    return [r for r in rows if r["season"] == season] if season else rows


def answer_details(bot_id, scores):
    """(seconds talked, extras JSON) of a ranked bot's answer in a real match, in its own habits (trait)."""
    bot = db.one("SELECT * FROM users WHERE id=?", bot_id)
    tr, rng = trait(bot), random.Random()
    dur = round(max(30, min(60, rng.gauss(tr["talk"], 6))))
    extras = {"words": round(dur * rng.gauss(tr["wpm"], 12) / 60), "fillers": max(0, round(rng.gauss(tr["fillers"], 2))),
              "mistakes": max(0, round(rng.gauss((100 - scores["grammar"]) / 8, 1.5))),
              "b2": max(0, round(rng.gauss(scores["vocabulary"] / 4 - 3, 4)))}
    return dur, json.dumps(extras)


def _season_plan(user, sid, low, start, today):
    """(low, top, first day, climb days) of one season: from its reset `low` toward `top` (the last season:
    users.bot_goal; earlier ones near it), which it means to reach after CLIMB_DAYS."""
    rng = random.Random(f"season:{user['id']}:{sid}")
    s_start, s_end = ranks.season_dates(sid)
    top = goal(user) if s_end > today else max(0, goal(user) + rng.randint(-160, 90))
    return low, max(top, low), max(s_start, start), rng.uniform(*CLIMB_DAYS)


MATCH_S = 300                                             # a ranked match takes about 5 minutes


def _build(user, today):
    tr = trait(user)
    start = datetime.fromisoformat(user["created"]).date()
    days = max(1, (today - start).days)
    plan_days = []
    for n in range(days + 1):
        day = start + timedelta(days=n)
        k = _day_matches(user["id"], tr, day)
        if any(bid == user["id"] for bid, _a, _b in _night(user["learn_lang"], day)):
            k = max(k, 2)                                  # a night owl plays during its night shift too
        plan_days.append((n, day, k))
    rows, rp, plan, sid = [], 0, None, None
    for n, day, k in plan_days:
        progress = n / days                                    # 0 at the start, 1 now: the bot slowly got better
        level = tr["level"] - tr["growth"] * (1 - progress)
        midnight = datetime(day.year, day.month, day.day, tzinfo=clock.TZ).timestamp()
        minutes = _match_minutes(user, day, k, random.Random(f"times:{user['id']}:{day.isoformat()}"))
        for i, minute in enumerate(minutes):
            rng = random.Random(f"m:{user['id']}:{day.isoformat()}:{i}")
            if ranks.season_id(day) != sid:                    # a new season: the same reset as players
                low = 0 if sid is None else ranks.season_start_rp(rp)
                sid = ranks.season_id(day)
                plan = _season_plan(user, sid, low, start, today)
                rp = low
            # RP moves match by match like a player's (ranks.rp_change); the bot wins a little more while it is
            # below where it would be by now on its way to the season's goal, a little less while above it
            low, top, first, climb = plan
            target = low + (top - low) * min(1.0, ((day - first).days + i / 6 + 0.5) / climb) ** 0.8
            p_win = max(0.15, min(0.74, tr["win"] + (target - rp) / 150))
            res = "draw" if rng.random() < DRAW else ("win" if rng.random() < p_win else "loss")
            opp_rp = max(0, rp + round(rng.gauss(0, 60)))
            delta = ranks.rp_change(rp, opp_rp, res)
            rp_now, rp = rp, max(0, rp + delta)
            overall = level + rng.gauss(0, tr["sd"]) + {"win": 2.5, "loss": -2.5, "draw": 0}[res]
            scores = {s: round(max(25, min(97, overall + b + rng.gauss(0, 3.5)))) for s, b in tr["sections"].items()}
            overall = round(sum(scores.values()) / 4)
            margin = rng.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 16, 19])      # points between the two scores
            gap = {"win": margin, "draw": 0, "loss": -margin}[res]
            dur = round(max(30, min(60, rng.gauss(tr["talk"], 6))))
            words = round(dur * rng.gauss(tr["wpm"], 12) / 60)
            rows.append({
                "created": midnight + minute * 60,           # while it was online (fix 2026-12-01)
                "kind": "player", "season": ranks.season_id(day), "day": day.isoformat(), "result": res,
                "overall": overall, "scores": scores, "duration": dur, "rp_before": rp_now,
                "rp_delta": rp - rp_now, "opp_rp": opp_rp,
                "opp_overall": round(overall - gap),
                "extras": {"words": words, "fillers": max(0, round(rng.gauss(tr["fillers"], 2))),
                           "mistakes": max(0, round(rng.gauss((100 - scores["grammar"]) / 8, 1.5))),
                           "b2": max(0, round(rng.gauss(scores["vocabulary"] / 4 - 3, 4)))},
            })
    return rows


MEMBERS = {"pro": {"platinum": 3, "gold": 3, "silver": 2, "bronze": 1, "copper": 1},
           "plus": {"platinum": 3, "gold": 4, "silver": 4, "bronze": 3, "copper": 1}}
# higher ranks pay more often: about 6 in 10 platinum bots are members, 2 in 76 copper ones (user, 2026-12-01)


def _pick_members(rng, bots_):
    """(Pro bots, Plus bots): MEMBERS per rank, any language."""
    pool = {}
    for b in bots_:
        pool.setdefault(_rank(goal(b)), []).append(b)
    for v in pool.values():
        rng.shuffle(v)
    out = {}
    for plan, per in MEMBERS.items():
        out[plan] = [pool[r].pop() for r, n in per.items() for _ in range(min(n, len(pool.get(r, []))))]
    return out["pro"], out["plus"]


def _dress(b, p, rng):
    """Cosmetics a bot owns and wears for its plan p; returns what it wears."""
    items, wear = set(), {"name_style": "", "entrance": "", "sticker": ""}
    if p != "free":
        wear["name_style"] = rng.choice(PLAN_NAMES[p])          # members always wear their plan's name
        extra = rng.sample(PLAN_EXTRAS[p], rng.randint(0, 2))
        for it in extra:
            wear["entrance" if it.startswith("enter") else "sticker"] = it
    n_buy = rng.choices([0, 1, 2, 3, 5], [5, 3, 2, 1, 1 if p == "free" else 3])[0]
    for _ in range(n_buy):
        kind = rng.choice(list(BUYABLE))
        items.add(rng.choice(BUYABLE[kind]))
    for it in sorted(items):
        col = {"name": "name_style", "enter": "entrance", "sticker": "sticker"}[it.split("_")[0]]
        if not wear[col] and rng.random() < 0.7:
            wear[col] = it
        db.run("INSERT OR IGNORE INTO user_items (user_id, item, created) VALUES (?,?,?)", b["id"], it,
               time.time() - rng.randint(1, 40) * 86400)
    return wear


def humanize():
    """Once: plans, cosmetics, account ages, best ranks, credits; then skills / achievements from the history."""
    from server import rewards
    bots_ = db.all_("SELECT * FROM users WHERE is_bot=1 ORDER BY id")
    if not bots_ or db.one("SELECT 1 FROM users WHERE is_bot=1 AND plan IN ('plus','pro')"):
        return 0
    rng = random.Random(20261130)
    pro, plus = _pick_members(rng, bots_)
    plan = {b["id"]: "pro" for b in pro} | {b["id"]: "plus" for b in plus}
    now = datetime.now(timezone.utc)
    for b in bots_:
        p = plan.get(b["id"], "free")
        rank = _rank(goal(b))
        created = join_date(rng, rank, now.date()).isoformat()
        best = b["rp"] if rng.random() < 0.6 else min(ranks.rank_floor("platinum") + 299, b["rp"] + rng.randint(30, 320))
        wear = _dress(b, p, rng)
        renews = (now + timedelta(days=rng.randint(3, 28))).date().isoformat() if p != "free" else None
        db.run("UPDATE users SET plan=?, plan_period=?, plan_renews=?, created=?, best_rp=?, name_style=?, entrance=?, "
               "sticker=?, credits=? WHERE id=?", p, "monthly" if p != "free" else None, renews, created,
               max(best, b["rp"]), wear["name_style"], wear["entrance"], wear["sticker"], rng.randint(0, 260), b["id"])
    for b in db.all_("SELECT * FROM users WHERE is_bot=1"):
        refresh(b)
    return len(bots_)


def replan():
    """Run by hand once after MEMBERS changes: new Plus / Pro bots and their cosmetics; ages, credits and best ranks stay. The
    matches a bot played depend on its plan, so its skills and achievements are earned again."""
    bots_ = db.all_("SELECT * FROM users WHERE is_bot=1 ORDER BY id")
    rng = random.Random(20261201)
    pro, plus = _pick_members(rng, bots_)
    plan = {b["id"]: "pro" for b in pro} | {b["id"]: "plus" for b in plus}
    now = datetime.now(timezone.utc)
    for b in bots_:
        p = plan.get(b["id"], "free")
        db.run("DELETE FROM user_items WHERE user_id=?", b["id"])
        db.run("DELETE FROM skill_grants WHERE user_id=?", b["id"])
        db.run("DELETE FROM user_awards WHERE user_id=?", b["id"])
        wear = _dress(b, p, rng)
        renews = (now + timedelta(days=rng.randint(3, 28))).date().isoformat() if p != "free" else None
        db.run("UPDATE users SET plan=?, plan_period=?, plan_renews=?, name_style=?, entrance=?, sticker=?, "
               "shown_skills='' WHERE id=?", p, "monthly" if p != "free" else None, renews,
               wear["name_style"], wear["entrance"], wear["sticker"], b["id"])
    _HIST.clear()
    sync()
    for b in db.all_("SELECT * FROM users WHERE is_bot=1"):
        refresh(b)
    return len(bots_)


def refresh(bot):
    """Skills and achievement tiers earned by the history so far (rewards.evaluate), and the 2 shown skills."""
    from server import rewards
    rewards.evaluate(bot["id"])
    n = trait(bot)["show_skills"]
    if n and not bot["shown_skills"]:
        owned = rewards.owned_skills(bot["id"])           # a person shows the ones they like, not always the top
        rng = random.Random(f"shown:{bot['id']}")
        top = []
        while owned and len(top) < n:
            s = rng.choices(owned, [1 + x["count"] for x in owned])[0]
            owned.remove(s)
            top.append(s["id"])
        if top:
            db.run("UPDATE users SET shown_skills=? WHERE id=?", ",".join(top), bot["id"])


def stickers(bot):
    from server import cosmetics, ranked
    return list(ranked.FREE_EMOTES) + sorted(i for i in cosmetics.owned(bot["id"], bot) if i.startswith("sticker_"))


def emote_tick(match, me_slot, bot_slot, bot, phase_open):
    """Called while the player looks at the match. A bot sends a sticker first (a while after the VS screen opens)
    and/or answers the player's stickers 1-3 s later, like a person would; never more than a few."""
    from server import ranked
    if not phase_open:
        return
    tr = trait(bot)
    if tr["emote"] == "quiet":
        return
    now = time.time()
    rng = random.Random(f"emote:{match['id']}")
    rows = db.all_("SELECT slot, sticker, at FROM match_emotes WHERE match_id=? ORDER BY at", match["id"])
    mine = [r for r in rows if r["slot"] == bot_slot]
    theirs = [r for r in rows if r["slot"] == me_slot]
    if len(mine) >= 4 or (mine and now - mine[-1]["at"] < ranked.EMOTE_GAP):
        return
    pick = random.Random(f"{match['id']}:{len(mine)}").choice(stickers(bot))
    if tr["emote"] in ("first", "both") and not mine and rng.random() < 0.85:
        if now >= match["created"] + rng.uniform(1.5, 4.5):
            db.run("INSERT INTO match_emotes (match_id, slot, sticker, at) VALUES (?,?,?,?)", match["id"], bot_slot, pick, now)
        return
    if tr["emote"] in ("reply", "both") and theirs:
        last = theirs[-1]
        if mine and mine[-1]["at"] > last["at"]:
            return                                          # already answered that one
        r2 = random.Random(f"reply:{match['id']}:{last['at']}")
        if r2.random() > 0.75:
            return                                          # not every sticker gets an answer
        if now >= last["at"] + r2.uniform(1, 3):
            mirror = last["sticker"] if last["sticker"] in stickers(bot) and r2.random() < 0.4 else pick
            db.run("INSERT INTO match_emotes (match_id, slot, sticker, at) VALUES (?,?,?,?)", match["id"], bot_slot, mirror, now)


def rebuild():
    """After the history rules change: new account ages, then skills / achievements / shown skills earned again."""
    rng = random.Random(20261201)
    now = datetime.now(timezone.utc)
    for b in db.all_("SELECT * FROM users WHERE is_bot=1 ORDER BY id"):
        created = join_date(rng, _rank(goal(b)), now.date()).isoformat()
        db.run("DELETE FROM skill_grants WHERE user_id=?", b["id"])
        db.run("DELETE FROM user_awards WHERE user_id=?", b["id"])
        db.run("UPDATE users SET created=?, shown_skills='', best_rp=0 WHERE id=?", created, b["id"])   # sync() sets it again
    _HIST.clear()
    sync()
    for b in db.all_("SELECT * FROM users WHERE is_bot=1"):
        refresh(b)
