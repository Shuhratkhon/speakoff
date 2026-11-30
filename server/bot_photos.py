"""(Old set, replaced 2026-12-01 by hand-picked memes / cartoons / aesthetic / odd animals / anime / adult AI faces.)
Download the profile pictures of the ranked bots (server/bots.py) once, into server/data/bot_photos/ (not in git).

Kinds: Pokémon official artwork (PokeAPI sprites), anime characters (AniList, the most-liked characters), places of the
learned language's culture (Wikimedia Commons) and AI-generated faces (thispersondoesnotexist.com: not real people).
Every picture is re-encoded as a 256x256 JPEG. manifest.json lists them; faces get a "look" label by hand
(server/bots.py FACE_LOOKS) so a bot's name can fit its face.

Usage: python server/bot_photos.py [pokemon anime places faces]   (no names = all; adds to the manifest)
"""
import io
import json
import random
import sys
import time
from pathlib import Path

import requests
from PIL import Image

OUT = Path(__file__).resolve().parent / "data" / "bot_photos"
UA = {"User-Agent": "SpeakoffAvatars/1.0 (avatar fetch script)"}
SIZE = 256
rng = random.Random(7)

PLACES = {
    "ja": ["Mount Fuji", "Fushimi Inari torii", "Shibuya crossing night", "Tokyo Tower night", "Himeji Castle",
           "cherry blossom Kyoto"],
    "ko": ["Gyeongbokgung", "N Seoul Tower", "Bukchon Hanok Village", "Gamcheon Culture Village"],
    "es": ["Sagrada Familia", "Alhambra Granada", "Plaza de España Sevilla", "paella valenciana"],
    "de": ["Neuschwanstein Castle", "Brandenburger Tor", "Kölner Dom", "Rothenburg ob der Tauber"],
}
N_POKEMON, N_ANIME, N_FACES = 22, 34, 46       # a few more than needed, so bad ones can be dropped


def square(img, top=0.5):
    """Centre crop to a square (top=0.15 keeps the upper part: faces of portrait pictures), 256 px."""
    w, h = img.size
    s = min(w, h)
    x = (w - s) // 2
    y = int((h - s) * top)
    return img.crop((x, y, x + s, y + s)).resize((SIZE, SIZE), Image.LANCZOS)


def save(img, name):
    img.convert("RGB").save(OUT / f"{name}.jpg", "JPEG", quality=88)
    return f"{name}.jpg"


def get(url, **kw):
    r = requests.get(url, headers=UA, timeout=30, **kw)
    r.raise_for_status()
    return r


def pokemon(manifest):
    pastel = [(255, 228, 225), (224, 242, 254), (220, 252, 231), (254, 249, 195), (237, 233, 254), (255, 237, 213)]
    for n, pid in enumerate(rng.sample(range(1, 650), N_POKEMON)):
        art = Image.open(io.BytesIO(get("https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/"
                                        f"other/official-artwork/{pid}.png").content)).convert("RGBA")
        bg = Image.new("RGBA", art.size, rng.choice(pastel) + (255,))
        bg.alpha_composite(art)
        manifest.append({"file": save(square(bg), f"pokemon_{n}"), "kind": "pokemon", "src": f"pokemon {pid}"})
        time.sleep(0.3)


def anime(manifest):
    chars = []
    for page in (1, 2):
        r = requests.post("https://graphql.anilist.co", headers=UA, timeout=30, json={"query": (
            f"{{Page(page:{page},perPage:50){{characters(sort:FAVOURITES_DESC){{name{{full}} image{{large}}}}}}}}")})
        r.raise_for_status()
        chars += r.json()["data"]["Page"]["characters"]
        time.sleep(1.5)
    for n, c in enumerate(rng.sample(chars, N_ANIME)):
        img = Image.open(io.BytesIO(get(c["image"]["large"]).content))
        manifest.append({"file": save(square(img, 0.15), f"anime_{n}"), "kind": "anime", "src": c["name"]["full"]})
        time.sleep(0.6)


def places(manifest):
    for lang, queries in PLACES.items():
        for n, q in enumerate(queries):
            j = get("https://commons.wikimedia.org/w/api.php", params={
                "action": "query", "generator": "search", "gsrsearch": f"{q} filetype:bitmap", "gsrnamespace": 6,
                "gsrlimit": 6, "prop": "imageinfo", "iiprop": "url|size", "iiurlwidth": 512, "format": "json"}).json()
            pages = sorted((j.get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
            for p in pages:
                info = (p.get("imageinfo") or [{}])[0]
                if info.get("width", 0) >= 600 and info.get("thumburl"):
                    img = Image.open(io.BytesIO(get(info["thumburl"]).content))
                    manifest.append({"file": save(square(img), f"place_{lang}_{n}"), "kind": "place", "lang": lang,
                                     "src": p["title"]})
                    break
            time.sleep(1)


def faces(manifest):
    for n in range(N_FACES):
        img = Image.open(io.BytesIO(get("https://thispersondoesnotexist.com/random-person.jpeg").content))
        manifest.append({"file": save(square(img), f"face_{n}"), "kind": "face", "src": "thispersondoesnotexist"})
        time.sleep(2)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "manifest.json"
    steps = [f for f in (pokemon, anime, places, faces) if not sys.argv[1:] or f.__name__ in sys.argv[1:]]
    kinds = {"pokemon": "pokemon", "anime": "anime", "places": "place", "faces": "face"}
    manifest = [m for m in (json.loads(path.read_text(encoding="utf-8")) if path.exists() else [])
                if m["kind"] not in {kinds[f.__name__] for f in steps}]
    for step in steps:
        try:
            step(manifest)
        except Exception as e:                       # keep what was fetched; report the step that failed
            print(step.__name__, "failed:", e, file=sys.stderr)
        print(step.__name__, "done,", len(manifest), "pictures", flush=True)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
