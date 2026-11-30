"""Ranked bots (user, 2026-11-29): 170 players that look like real learners, made once at start-up.

English 50 (Copper 20, Bronze 13, Silver 10, Gold 5, Platinum 2); Korean, Japanese, Spanish, German 30 each
(Copper 14, Bronze 7, Silver 4, Gold 3, Platinum 2). In each rank of each language half the bots have a profile
picture (an odd number: one more without). The pictures (server/bot_photos.py) are anime characters for every
language, Pokémon, places of the language's culture and AI-generated faces; a face gets a name that fits it.

Bots are rows in `users` with is_bot=1. They cannot sign in, show no "Bot" tag (user's choice), appear on the
leaderboards, and are the opponent when no player is free (server/ranked.py). Their RP moves with their matches
but never leaves their rank, so the numbers per rank stay as above.
"""

import json
import random
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server import db, ranks

SPEC = {
    "en": {"copper": 20, "bronze": 13, "silver": 10, "gold": 5, "platinum": 2},
    **{lang: {"copper": 14, "bronze": 7, "silver": 4, "gold": 3, "platinum": 2} for lang in ("ko", "ja", "es", "de")},
}
PHOTO_DIR = db.DATA / "bot_photos"
PHOTOS = db.DATA / "photos"

# picture kinds per language, as shares of the bots that have a picture (anime in every language)
PICTURE_MIX = {
    "en": {"anime": 8, "pokemon": 8, "face": 8},
    "ja": {"anime": 4, "pokemon": 3, "place": 4, "face": 3},
    "ko": {"anime": 5, "pokemon": 2, "place": 3, "face": 4},
    "es": {"anime": 5, "pokemon": 2, "place": 3, "face": 4},
    "de": {"anime": 5, "pokemon": 2, "place": 3, "face": 4},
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

# how each downloaded face looks (filled in by hand after server/bot_photos.py): "<look> <m|f>", or "skip"
FACE_LOOKS = {             # faces 12, 14, 15, 19, 23, 31, 33 are children: never used
    "face_0.jpg": "white m",
    "face_1.jpg": "white f",
    "face_2.jpg": "white f",
    "face_3.jpg": "latin f",
    "face_4.jpg": "eastasian f",
    "face_5.jpg": "mideast f",
    "face_6.jpg": "southasian f",
    "face_7.jpg": "white f",
    "face_8.jpg": "latin m",
    "face_9.jpg": "white m",
    "face_10.jpg": "white m",
    "face_11.jpg": "white f",
    "face_13.jpg": "white m",
    "face_16.jpg": "white m",
    "face_17.jpg": "white f",
    "face_18.jpg": "white m",
    "face_20.jpg": "white m",
    "face_21.jpg": "seasian f",
    "face_22.jpg": "white m",
    "face_24.jpg": "white f",
    "face_25.jpg": "white f",
    "face_26.jpg": "white f",
    "face_27.jpg": "white m",
    "face_28.jpg": "white m",
    "face_29.jpg": "white f",
    "face_30.jpg": "white f",
    "face_32.jpg": "white m",
    "face_34.jpg": "white m",
    "face_35.jpg": "latin f",
    "face_36.jpg": "white f",
    "face_37.jpg": "white m",
    "face_38.jpg": "white m",
    "face_39.jpg": "white m",
    "face_40.jpg": "mideast m",
    "face_41.jpg": "black f",
    "face_42.jpg": "latin m",
    "face_43.jpg": "latin f",
    "face_44.jpg": "white f",
    "face_45.jpg": "white m",
}
# pictures that came out badly (wrong photo, too dark, washed out)
SKIP = {"place_ja_0.jpg", "place_es_0.jpg", "anime_5.jpg", "anime_33.jpg", "pokemon_4.jpg", "pokemon_13.jpg"}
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
                 and (kind != "face" or FACE_LOOKS.get(p["file"], "skip") != "skip")]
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
                look = FACE_LOOKS.get(pic["file"]) if pic and pic["kind"] == "face" else None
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
    """A bot of this language near this RP (one of the 4 nearest, so it is not always the same one)."""
    near = db.all_("SELECT * FROM users WHERE is_bot=1 AND learn_lang=? ORDER BY abs(rp-?) LIMIT 4", lang, rp)
    return random.choice(near) if near else None


def move_rp(bot_id, delta):
    """A bot's RP changes like a player's, but it stays inside its rank (the counts per rank stay fixed)."""
    b = db.one("SELECT rp FROM users WHERE id=?", bot_id)
    floor = ranks.rank_base(b["rp"])
    new = max(floor, min(floor + ranks.RANK_SIZE - 1, b["rp"] + delta))
    db.run("UPDATE users SET rp=?, best_rp=max(best_rp, ?) WHERE id=?", new, new, bot_id)
    return new - b["rp"]


# ------------------------------------------------------------------ online hours and friendly challenges (user, 2026-11-30)
# Every bot is online 6-7 hours a day (Plus / Pro members longer: HOURS below), in 1-3 sittings between 07:00 and 01:00 of its own country's time.
# The plan of a day comes from (bot id, local date), so it is the same on every request and needs no database.

UTC_OFFSET = {"US": -5, "GB": 0, "UZ": 5, "KZ": 5, "MN": 8, "KR": 9, "JP": 9, "CN": 8, "VN": 7, "ID": 7, "PH": 8,
              "IN": 5.5, "NP": 5.75, "RU": 3, "UA": 2, "BR": -3, "MX": -6, "ES": 1, "TR": 3, "DE": 1, "IT": 1, "FR": 1}
DAY_START, DAY_END = 7 * 60, 25 * 60                 # minutes after local midnight (25:00 = 01:00 next day)
ACCEPT = 0.7                                         # share of friendly challenges a bot accepts


def _sittings(bot_id, day, minutes=(360, 420)):
    """[(start, end)] in minutes after local midnight of `day`: 6-7 hours in all (members longer), in 1-3 parts."""
    rng = random.Random(f"{bot_id}:{day.isoformat()}")
    total = rng.randint(*minutes)
    parts = rng.choice([1, 2, 2, 3, 3])
    cuts = sorted(rng.sample(range(60, total - 59), parts - 1)) if parts > 1 else []
    lengths = [b - a for a, b in zip([0] + cuts, cuts + [total])]
    free = DAY_END - DAY_START - total                 # minutes of the waking day left offline, shared out as gaps
    gaps = sorted(rng.uniform(0, free) for _ in range(parts))
    out, t, used = [], DAY_START, 0
    for n, length in enumerate(lengths):
        t = DAY_START + gaps[n] + used
        out.append((t, t + length))
        used += length
    return out


def online(user, now=None):
    """Whether a bot is online now (its plan for today, or the end of yesterday's plan after midnight)."""
    now = time.time() if now is None else now
    local = datetime.fromtimestamp(now, timezone.utc) + timedelta(hours=UTC_OFFSET.get(user["country"] or "", 0))
    minute = local.hour * 60 + local.minute + local.second / 60
    for day, at in ((local.date(), minute), (local.date() - timedelta(days=1), minute + 24 * 60)):
        if any(a <= at < b for a, b in _sittings(user["id"], day, HOURS.get(user["plan"], HOURS["free"]))):
            return True
    return False


def answers_challenge(cid):
    """(seconds the bot takes to answer, accepts?) for a friendly challenge: fixed per challenge."""
    rng = random.Random(cid)
    return rng.uniform(4, 12), rng.random() < ACCEPT


# ------------------------------------------------------------------ members, histories, emotes (user, 2026-11-30)
# 15 bots have Plus (they wear the Plus name textures), 10 have Pro (the Pro name colours); members are online
# longer (Plus 8-9 h, Pro 9.5-11 h a day). Every bot has a believable past: ranked matches since its account was
# made, a few a day on the days it plays, at a level that fits its rank and slowly gets better. The past is not
# stored: it is rebuilt from the bot's id (the same every time), so its statistics, skills and achievements come
# from the normal code (server/rewards.py) like a player's. Bots also send stickers during matches.

N_PLUS, N_PRO = 15, 10
HOURS = {"free": (360, 420), "plus": (480, 540), "pro": (570, 660)}     # minutes online a day
LEVEL = {"copper": 50, "bronze": 59, "silver": 66, "gold": 72, "platinum": 79}      # average overall score
WIN_RATE = {"copper": 0.43, "bronze": 0.49, "silver": 0.53, "gold": 0.57, "platinum": 0.62}
AGE_DAYS = {"copper": (6, 90), "bronze": (25, 150), "silver": (45, 220), "gold": (80, 300), "platinum": (120, 420)}
PER_DAY = {"free": (1.2, 3.5), "plus": (2.5, 6), "pro": (4, 9)}          # ranked matches on a day it plays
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
    rank = _rank(user["rp"])
    plan = user["plan"] if user["plan"] in PER_DAY else "free"
    return {
        "rank": rank, "plan": plan,
        "level": LEVEL[rank] + rng.uniform(-3, 3), "sd": rng.uniform(4.5, 8.5), "growth": rng.uniform(3, 12),
        "win": min(0.75, max(0.3, WIN_RATE[rank] + rng.uniform(-0.05, 0.05))),
        "sections": {s: rng.uniform(-7, 7) for s in ("fluency", "grammar", "vocabulary", "pronunciation")},
        "per_day": rng.uniform(*PER_DAY[plan]), "plays": rng.uniform(0.35, 0.85),     # share of days it plays
        "talk": rng.uniform(36, 58), "wpm": rng.uniform(85, 140), "fillers": rng.uniform(0.5, 5),
        "emote": rng.choices(["first", "reply", "both", "quiet"], [3, 4, 2, 2])[0],
        "show_skills": rng.choice([0, 1, 2, 2, 2]),
    }


def _day_matches(uid, tr, day):
    rng = random.Random(f"day:{uid}:{day.isoformat()}")
    if rng.random() > tr["plays"]:
        return 0
    return max(1, round(rng.gauss(tr["per_day"], tr["per_day"] / 3)))


_HIST = {}


def history(user, season=None):
    """The bot's past ranked matches (oldest first), in the shape of rewards.match_rows."""
    today = datetime.now(timezone.utc).date()
    hour = datetime.now(timezone.utc).hour
    key = (user["id"], user["rp"], user["plan"], user["created"], today, hour)
    if _HIST.get(user["id"], (None,))[0] != key:
        _HIST[user["id"]] = (key, _build(user, today, hour))
    rows = _HIST[user["id"]][1]
    return [r for r in rows if r["season"] == season] if season else list(rows)


def _build(user, today, hour):
    tr = trait(user)
    start = datetime.fromisoformat(user["created"]).date()
    days = max(1, (today - start).days)
    rows = []
    for n in range(days + 1):
        day = start + timedelta(days=n)
        k = _day_matches(user["id"], tr, day)
        if day == today:
            k = round(k * hour / 24)                           # today: only the matches played so far
        progress = n / days                                    # 0 at the start, 1 now: the bot slowly got better
        level = tr["level"] - tr["growth"] * (1 - progress)
        for i in range(k):
            rng = random.Random(f"m:{user['id']}:{day.isoformat()}:{i}")
            res = "draw" if rng.random() < 0.05 else ("win" if rng.random() < tr["win"] else "loss")
            overall = level + rng.gauss(0, tr["sd"]) + {"win": 3, "loss": -3, "draw": 0}[res]
            scores = {s: round(max(15, min(99, overall + b + rng.gauss(0, 4)))) for s, b in tr["sections"].items()}
            overall = round(sum(scores.values()) / 4)
            gap = {"win": rng.uniform(1.5, 18), "loss": -rng.uniform(1.5, 18), "draw": rng.uniform(-1.4, 1.4)}[res]
            dur = round(max(30, min(60, rng.gauss(tr["talk"], 6))))
            words = round(dur * rng.gauss(tr["wpm"], 12) / 60)
            rows.append({
                "created": datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp() + i * 900,
                "kind": "player", "season": ranks.season_id(day), "day": day.isoformat(), "result": res,
                "overall": overall, "scores": scores, "duration": dur, "rp_before": user["rp"],
                "rp_delta": None, "opp_rp": user["rp"] + round(rng.gauss(0, 120)),
                "opp_overall": round(overall - gap),
                "extras": {"words": words, "fillers": max(0, round(rng.gauss(tr["fillers"], 2))),
                           "mistakes": max(0, round(rng.gauss((100 - scores["grammar"]) / 8, 1.5))),
                           "b2": max(0, round(rng.gauss(scores["vocabulary"] / 4 - 3, 4)))},
            })
    return rows


def _pick_members(rng, bots_):
    """15 Plus + 10 Pro, more likely among the higher ranks (members play more)."""
    weight = {"copper": 1, "bronze": 1.5, "silver": 2.2, "gold": 3, "platinum": 3.5}
    pool = list(bots_)
    chosen = []
    for _ in range(N_PLUS + N_PRO):
        b = rng.choices(pool, [weight[_rank(x["rp"])] for x in pool])[0]
        pool.remove(b)
        chosen.append(b)
    rng.shuffle(chosen)
    return chosen[:N_PRO], chosen[N_PRO:]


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
        rank = _rank(b["rp"])
        lo, hi = AGE_DAYS[rank]
        created = (now - timedelta(days=rng.randint(lo, hi), minutes=rng.randint(0, 1440))).isoformat()
        best = b["rp"] if rng.random() < 0.6 else min(ranks.rank_floor("platinum") + 299, b["rp"] + rng.randint(30, 320))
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
        renews = (now + timedelta(days=rng.randint(3, 28))).date().isoformat() if p != "free" else None
        db.run("UPDATE users SET plan=?, plan_period=?, plan_renews=?, created=?, best_rp=?, name_style=?, entrance=?, "
               "sticker=?, credits=? WHERE id=?", p, "monthly" if p != "free" else None, renews, created,
               max(best, b["rp"]), wear["name_style"], wear["entrance"], wear["sticker"], rng.randint(0, 260), b["id"])
    for b in db.all_("SELECT * FROM users WHERE is_bot=1"):
        refresh(b)
    return len(bots_)


def refresh(bot):
    """Skills and achievement tiers earned by the history so far (rewards.evaluate), and the 2 shown skills."""
    from server import rewards
    rewards.evaluate(bot["id"])
    n = trait(bot)["show_skills"]
    if n and not bot["shown_skills"]:
        top = [s["id"] for s in rewards.owned_skills(bot["id"])][:n]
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
