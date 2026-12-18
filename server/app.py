"""Speakoff web server: serves the website (front_end/index.html, style.css, script.js) and its JSON API.

Run (from the Speaking_Coach folder, or press Run on this file in PyCharm):
  python server/app.py                 -> open http://localhost:5000
Data (database, recordings) is in server/data/. Sign-up codes: see server/mailer.py (test mode without SMTP).
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from flask import Flask, abort, g, jsonify, request, send_file, send_from_directory, session  # noqa: E402
from werkzeug.security import check_password_hash, generate_password_hash  # noqa: E402

from coach.i18n import LANGS, VOICES, ui  # noqa: E402
from server import bots, cosmetics, credits, db, friends, mock, oauth, mailer, plans, questions, ranked, ranks, rewards, shop, worker, clock, prizes, config, limits, blocks, mail, billing  # noqa: E402

FRONT = ROOT / "front_end"
SECTIONS = ["fluency", "grammar", "vocabulary", "pronunciation"]
MEDIA_EXT = {".ogg", ".oga", ".opus", ".wav", ".mp3", ".m4a", ".aac", ".flac", ".webm", ".mp4", ".mov", ".mkv", ".3gp"}
CODE_TTL, CODE_TRIES, CODE_RESEND = 600, 5, 60          # seconds, attempts, seconds
PHOTOS = db.DATA / "photos"
PHOTO_MAX = 400 * 1024                                     # the page sends a 256x256 JPEG (~20-40 KB)

app = Flask(__name__, static_folder=None)
app.config.update(MAX_CONTENT_LENGTH=500 * 1024 * 1024, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_HTTPONLY=True, PERMANENT_SESSION_LIFETIME=timedelta(days=30))


def _secret_key():
    f = db.DATA / "secret_key"
    db.DATA.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(32))
    return f.read_text().strip()


app.secret_key = _secret_key()
if config.PRODUCTION:                      # HTTPS only (critical launch fix 2026-12-01)
    app.config.update(SESSION_COOKIE_SECURE=True)
if config.PROXIES:                         # the real client address / https from Caddy or nginx in front
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=config.PROXIES, x_proto=config.PROXIES, x_host=config.PROXIES)

# guessing limits (server/limits.py): per account and per address
SIGNIN_USER = (5, 15 * 60)                 # 5 wrong passwords for one username in 15 minutes
SIGNIN_IP = (20, 15 * 60)                  # 20 wrong passwords from one address in 15 minutes
CODES_IP = (10, 60 * 60)                   # 10 sign-up / reset codes from one address an hour


def _ip():
    return request.remote_addr or "?"


def _too_many(*keys_limits):
    for key, (limit, window) in keys_limits:
        wait = limits.blocked(key, limit, window)
        if wait:
            return err("err_too_many", 429, n=max(1, round(wait / 60)))
    return None


def _code_reply(sent, code, **extra):
    """On your PC without e-mail set up the code is shown on the page (testing); in production never."""
    if sent:
        return jsonify({"ok": True, "dev_code": None, "resend_in": CODE_RESEND, **extra})
    if config.PRODUCTION:
        return err("err_send_failed", 503)
    return jsonify({"ok": True, "dev_code": code, "resend_in": CODE_RESEND, **extra})


# ------------------------------------------------------------------ helpers

def err(key, status=400, **kw):
    return jsonify({"ok": False, "error": key, "params": kw}), status


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


API_VERSION = 1                  # bump when an endpoint changes in a way old app builds cannot handle
MIN_APP_VERSION = "1.0.0"        # older phone app builds are asked to update (GET /api/version)
APP_ORIGINS = {"capacitor://localhost", "https://localhost", "http://localhost", "ionic://localhost"}   # Capacitor apps


def _bearer_uid():
    """Phone apps sign in with a token (Authorization: Bearer ...) instead of the website's cookie."""
    h = request.headers.get("Authorization", "")
    if not h.startswith("Bearer "):
        return None
    th = hashlib.sha256(h[7:].strip().encode()).hexdigest()
    row = db.one("SELECT user_id, last_used FROM api_tokens WHERE token_hash=?", th)
    if row is None:
        return None
    if time.time() - row["last_used"] > 3600:
        db.run("UPDATE api_tokens SET last_used=? WHERE token_hash=?", time.time(), th)
    return row["user_id"]


def _signed_in(uid):
    """Sign in: a session cookie for the website; the phone app (header X-Client: app) also gets a token,
    added to the JSON reply by _add_token()."""
    session.clear()
    session.permanent = True
    session["uid"] = uid
    if request.headers.get("X-Client") == "app":
        token = secrets.token_urlsafe(32)
        db.run("INSERT INTO api_tokens (token_hash, user_id, created, last_used, device) VALUES (?,?,?,?,?)",
               hashlib.sha256(token.encode()).hexdigest(), uid, time.time(), time.time(),
               (request.headers.get("X-Device") or "")[:60])
        g.new_token = token


def current_user():
    uid = _bearer_uid() or session.get("uid")
    u = db.one("SELECT * FROM users WHERE id=?", uid) if uid else None
    return shop.member_credits(billing.expire(shop.expire(u))) if u else None


# screen -> what friends see (server/friends.py adds "in a match" / "looking for a match" itself)
ACTIVITY = {"home": "online", "record": "record", "mock": "mock", "result": "results", "progress": "results",
            "ranked": "ranked", "leaderboard": "ranked", "match": "ranked", "shop": "shop", "profile": "online",
            "plans": "online", "friends": "online", "u": "online", "challenge": "online"}


LEARN_LANGS = ("en", "ko", "es", "de", "ja")     # languages a player can learn (es/de/ja: 2026-11-26)
FULL_LANGS = ("en",)            # languages with daily question, mock test and Ranked (Korean: phase 3)


PRIVACY_FREE = {"/api/privacy/accept", "/api/auth/signout", "/api/account/delete"}


def login_required(f):
    @wraps(f)
    def wrapper(*a, **kw):
        g.user = current_user()
        if g.user is None:
            return err("not_signed_in", 401)
        if (request.method != "GET" and request.path not in PRIVACY_FREE and
                not ((g.user["privacy_version"] or 0) >= PRIVACY_VERSION and g.user["voice_consent"] == 1)):
            return err("err_privacy_needed", 403)      # no recording or game without the policy and the voice check
        if not g.user["last_seen"] or time.time() - g.user["last_seen"] > 30:      # "online" for friends
            db.run("UPDATE users SET last_seen=? WHERE id=?", time.time(), g.user["id"])
        act = ACTIVITY.get(request.headers.get("X-Act", ""))
        if act and act != g.user["activity"]:
            db.run("UPDATE users SET activity=? WHERE id=?", act, g.user["id"])
        return f(*a, **kw)
    return wrapper


@app.after_request
def _add_token(resp):
    """Hand a new app token to the phone app inside the sign-in reply."""
    token = g.pop("new_token", None)
    if token and resp.is_json:
        data = resp.get_json()
        if isinstance(data, dict):
            data["token"] = token
            resp.set_data(json.dumps(data))
    return resp


@app.after_request
def _cors(resp):
    """The phone apps (Capacitor) call the API from their own origin; the website itself needs no CORS."""
    origin = request.headers.get("Origin")
    if origin in APP_ORIGINS and request.path.startswith("/api/"):
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Vary"] = "Origin"
        resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-SC, X-Act, X-Client, X-Device, X-App-Version"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Max-Age"] = "86400"
    return resp


@app.before_request
def _preflight():
    if request.method == "OPTIONS" and request.path.startswith("/api/"):
        return ("", 204)


@app.get("/api/version")
def api_version():
    """For the phone apps: the API version and the oldest app build that still works."""
    return jsonify({"api": API_VERSION, "min_app": MIN_APP_VERSION})


@app.before_request
def csrf_guard():
    """State-changing calls must come from our own page: a custom header cannot be sent by another site
    without the browser asking first (CORS), and the session cookie is SameSite=Lax."""
    if request.method == "POST" and request.path.startswith("/api/") and request.path != "/api/billing/revenuecat" \
            and request.headers.get("X-SC") != "1":
        abort(403)


def user_json(u):
    return {"username": u["username"], "store_user": billing.app_user_id(u["id"]), "contact": u["contact"], "contact_type": u["contact_type"],
            "theme": u["theme"], "voice": u["voice"], "lang": u["lang"], "plan": u["plan"],
            "plan_period": u["plan_period"], "plan_renews": u["plan_renews"], "created": u["created"][:10],
            "card": ranked.card(u), "country": u["country"], "credits": u["credits"], "shields": u["shields"], "share_answers": bool(u["share_answers"]),
            "display_name": u["display_name"], "learn_lang": u["learn_lang"], "learn_langs": plans.learn_langs(u),
            "privacy_ok": (u["privacy_version"] or 0) >= PRIVACY_VERSION and u["voice_consent"] == 1, "voice_consent": u["voice_consent"] == 1,
            "lang_cap": plans.plan_of(u)["langs"], "lang_cooling": plans.lang_cooling(u), "country_change": ranks.country_change(u),
            "has_password": bool(u["has_password"]), "google": bool(u["google_sub"]), "apple": bool(u["apple_sub"]),
            "prizes": prizes.unseen(u["id"]), "mail_unread": mail.unread(u["id"]),
            "friend_requests": db.one("SELECT COUNT(*) n FROM friendships WHERE friend_id=? AND status='pending'", u["id"])["n"]}                 # season prizes not shown yet (pop-up)


def normalise_contact(kind, value):
    value = (value or "").strip()
    if kind == "email":
        value = value.lower()
        return value if re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", value) else None
    digits = re.sub(r"[\s\-()]", "", value)
    return digits if re.fullmatch(r"\+\d{8,15}", digits) else None


# ------------------------------------------------------------------ website files

@app.get("/")
def index():
    """The page, with version numbers on script.js / style.css (their change time), so browsers and the phone app
    always load the newest files after an update instead of a cached old copy (user, 2026-12-03)."""
    html = (FRONT / "index.html").read_text(encoding="utf-8")
    for name in ("script.js", "style.css"):
        html = html.replace(f'"{name}"', f'"{name}?v={int((FRONT / name).stat().st_mtime)}"')
    resp = app.response_class(html, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"                 # always ask for the newest page
    return resp


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(FRONT, "icon.svg", mimetype="image/svg+xml")


PRIVACY_VERSION = 6       # bump when front_end/privacy/<lang>.html changes in an important way: everyone agrees again


PRIVACY_LANGS = {"en": "English", "ko": "한국어", "ja": "日本語", "zh": "中文", "ru": "Русский", "de": "Deutsch",
                 "uz": "O'zbekcha", "id": "Bahasa Indonesia", "vi": "Tiếng Việt", "hi": "हिन्दी"}
PRIVACY_CSS = """:root{--bg:#0f1117;--text:#e8eaf0;--muted:#9aa1b2;--line:#262a36;--accent:#6c8cff}
@media (prefers-color-scheme:light){:root{--bg:#fff;--text:#1b1f2a;--muted:#5d6473;--line:#e3e6ee;--accent:#3a5cf0}}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.6 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif}
main{max-width:760px;margin:0 auto;padding:24px 16px 64px}h1{font-size:28px;margin:0 0 4px}h2{font-size:19px;margin:28px 0 8px}
.muted{color:var(--muted);font-size:14px}ul{padding-left:20px}li{margin:4px 0}a{color:var(--accent)}
table{width:100%;border-collapse:collapse;font-size:14px;margin:8px 0;display:block;overflow-x:auto}
th,td{text-align:left;vertical-align:top;padding:8px 6px;border-bottom:1px solid var(--line);min-width:110px}
nav{max-width:760px;margin:0 auto;padding:16px 16px 0;display:flex;flex-wrap:wrap;gap:6px}
nav a{font-size:13px;padding:4px 10px;border:1px solid var(--line);border-radius:999px;text-decoration:none;color:var(--muted)}
nav a.on{color:var(--text);border-color:var(--accent)}"""


@app.get("/terms")
def terms_page():
    """Public Terms of Service (English for now; the stores need a public link)."""
    body = (FRONT / "terms" / "en.html").read_text(encoding="utf-8")
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Speakoff Terms of Service</title>'
            f'<style>{PRIVACY_CSS}</style></head><body><main id="policy">{body}</main></body></html>')
    return html


@app.get("/privacy")
def privacy_page():
    """Public Privacy Policy in 10 languages (the App Store / Google Play need a public link): /privacy?lang=ko"""
    lang = request.args.get("lang") if request.args.get("lang") in PRIVACY_LANGS else "en"
    body = (FRONT / "privacy" / f"{lang}.html").read_text(encoding="utf-8")
    nav = "".join(f'<a href="/privacy?lang={c}" class="{"on" if c == lang else ""}" hreflang="{c}">{n}</a>'
                  for c, n in PRIVACY_LANGS.items())
    html = (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>Speakoff Privacy Policy</title>'
            f'<style>{PRIVACY_CSS}</style></head><body><nav>{nav}</nav><main id="policy">{body}</main></body></html>')
    return app.response_class(html, mimetype="text/html")


@app.post("/api/privacy/accept")
@login_required
def privacy_accept():
    body = request.get_json(silent=True) or {}
    if body.get("voice_consent") is not True:       # required (2026-11-27), but still its own separate box, never pre-ticked
        return err("err_voice_required", 400)
    db.run("UPDATE users SET privacy_version=?, privacy_at=?, voice_consent=1 WHERE id=?", PRIVACY_VERSION, now_iso(),
           g.user["id"])
    return jsonify({"ok": True, "user": user_json(current_user())})


@app.get("/<path:name>")
def static_files(name):
    if name.startswith("api/") or Path(name).suffix not in {".css", ".js", ".svg", ".png", ".ico", ".webmanifest"}:
        abort(404)
    return send_from_directory(FRONT, name)


# ------------------------------------------------------------------ languages

@app.get("/api/i18n/<lang>")
def i18n(lang):
    if lang not in LANGS:
        abort(404)
    return jsonify({"lang": lang, "langs": LANGS, "text": ui(lang)})


# ------------------------------------------------------------------ sign up / sign in

@app.post("/api/auth/start")
def auth_start():
    body = request.get_json(force=True)
    kind = body.get("method")
    if kind != "email":                                      # e-mail only: no phone sign-up (user, 2026-12-01)
        abort(400)
    contact = normalise_contact(kind, body.get("contact"))
    if not contact:
        return err("err_email" if kind == "email" else "err_phone")
    if db.one("SELECT id FROM users WHERE contact=?", contact):
        return err("err_contact_taken")
    stop = _too_many((f"codes:{_ip()}", CODES_IP))
    if stop:
        return stop
    old = db.one("SELECT sent_at FROM codes WHERE contact=?", contact)
    if old and time.time() - old["sent_at"] < CODE_RESEND:
        return err("err_wait", n=int(CODE_RESEND - (time.time() - old["sent_at"])) + 1)
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.run("INSERT OR REPLACE INTO codes (contact, contact_type, code_hash, expires, attempts, sent_at) "
           "VALUES (?,?,?,?,0,?)", contact, kind, generate_password_hash(code), time.time() + CODE_TTL, time.time())
    try:
        sent = mailer.send_code(contact, kind, code)
    except Exception as e:                                     # mail server problem: fall back to test mode
        print("email failed:", e)
        sent = False
    limits.hit(f"codes:{_ip()}")
    if not sent and config.PRODUCTION:
        db.run("DELETE FROM codes WHERE contact=?", contact)
    session["signup_contact"] = contact
    session.pop("signup_verified", None)
    return _code_reply(sent, code, contact=contact)


def _mask(email):
    name, _, domain = email.partition("@")
    return f"{name[:2]}{'*' * max(len(name) - 2, 1)}@{domain}"


@app.post("/api/auth/forgot")
def auth_forgot():
    """Forgot password: a 6-digit code goes to the account's email. Works with a username or an email."""
    login = (request.get_json(force=True).get("login") or "").strip()
    u = db.one("SELECT * FROM users WHERE username=? COLLATE NOCASE OR (contact=? AND contact_type='email')",
               login, login.lower())
    if u is None or u["contact_type"] != "email" or "@" not in (u["contact"] or ""):
        return err("err_no_email_account")
    key = "reset:" + u["contact"]
    stop = _too_many((f"codes:{_ip()}", CODES_IP), (f"reset:{u['id']}", (5, 60 * 60)))
    if stop:
        return stop
    old = db.one("SELECT sent_at FROM codes WHERE contact=?", key)
    if old and time.time() - old["sent_at"] < CODE_RESEND:
        return err("err_wait", n=int(CODE_RESEND - (time.time() - old["sent_at"])) + 1)
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.run("INSERT OR REPLACE INTO codes (contact, contact_type, code_hash, expires, attempts, sent_at) "
           "VALUES (?,?,?,?,0,?)", key, "email", generate_password_hash(code), time.time() + CODE_TTL, time.time())
    try:
        sent = mailer.send_code(u["contact"], "email", code, purpose="reset")
    except Exception as e:
        print("email failed:", e)
        sent = False
    limits.hit(f"codes:{_ip()}")
    limits.hit(f"reset:{u['id']}")
    if not sent and config.PRODUCTION:
        db.run("DELETE FROM codes WHERE contact=?", key)
    session["reset_uid"] = u["id"]
    return _code_reply(sent, code, to=_mask(u["contact"]))


@app.post("/api/auth/reset")
def auth_reset():
    uid = session.get("reset_uid")
    u = db.one("SELECT * FROM users WHERE id=?", uid) if uid else None
    row = db.one("SELECT * FROM codes WHERE contact=?", "reset:" + u["contact"]) if u else None
    if row is None:
        return err("err_session")
    if time.time() > row["expires"] or row["attempts"] >= CODE_TRIES:
        return err("err_code_expired")
    body = request.get_json(force=True)
    code = re.sub(r"\D", "", body.get("code", ""))
    if not check_password_hash(row["code_hash"], code):
        db.run("UPDATE codes SET attempts = attempts + 1 WHERE contact=?", row["contact"])
        left = CODE_TRIES - row["attempts"] - 1
        return err("err_code" if left > 0 else "err_code_expired", n=left)
    pw, pw2 = body.get("password") or "", body.get("password2") or ""
    if len(pw) < 8:
        return err("err_password_short")
    if pw != pw2:
        return err("err_password_match")
    db.run("DELETE FROM codes WHERE contact=?", row["contact"])
    db.run("UPDATE users SET pw_hash=?, has_password=1 WHERE id=?", generate_password_hash(pw), u["id"])
    _signed_in(u["id"])                            # signed in right away
    return jsonify({"ok": True})


@app.post("/api/auth/verify")
def auth_verify():
    contact = session.get("signup_contact")
    row = db.one("SELECT * FROM codes WHERE contact=?", contact) if contact else None
    if row is None:
        return err("err_session")
    if time.time() > row["expires"] or row["attempts"] >= CODE_TRIES:
        return err("err_code_expired")
    code = re.sub(r"\D", "", request.get_json(force=True).get("code", ""))
    if not check_password_hash(row["code_hash"], code):
        db.run("UPDATE codes SET attempts = attempts + 1 WHERE contact=?", contact)
        left = CODE_TRIES - row["attempts"] - 1
        return err("err_code" if left > 0 else "err_code_expired", n=left)
    db.run("DELETE FROM codes WHERE contact=?", contact)
    session["signup_verified"] = {"contact": contact, "type": row["contact_type"], "at": time.time()}
    return jsonify({"ok": True})


@app.post("/api/auth/create")
def auth_create():
    v = session.get("signup_verified")
    if not v or time.time() - v["at"] > 3600:
        return err("err_session")
    body = request.get_json(force=True)
    username, pw, pw2 = (body.get("username") or "").strip(), body.get("password") or "", body.get("password2") or ""
    social = v.get("provider")                       # "google" / "apple": no password needed
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", username):
        return err("err_username")
    if db.one("SELECT id FROM users WHERE username=?", username):
        return err("err_username_taken")
    if not social or pw or pw2:
        if len(pw) < 8:
            return err("err_password_short")
        if pw != pw2:
            return err("err_password_match")
    has_pw = bool(pw)
    if not has_pw:
        pw = secrets.token_urlsafe(32)               # unusable random password until the user sets one
    if db.one("SELECT id FROM users WHERE contact=?", v["contact"]):
        return err("err_contact_taken")
    lang = body.get("lang") if body.get("lang") in LANGS else "en"
    theme = body.get("theme") if body.get("theme") in ("dark", "light") else "dark"
    cur = db.run("INSERT INTO users (username, pw_hash, contact, contact_type, lang, theme, bonus_left, created) "
                 "VALUES (?,?,?,?,?,?,?,?)", username, generate_password_hash(pw), v["contact"], v["type"],
                 lang, theme, plans.WELCOME_BONUS, now_iso())
    db.run("UPDATE users SET has_password=? WHERE id=?", int(has_pw), cur.lastrowid)
    if social:
        db.run(f"UPDATE users SET {social}_sub=? WHERE id=?", v["sub"], cur.lastrowid)
    if body.get("ref"):
        friends.joined_by_invite(cur.lastrowid, body.get("ref"))
    _signed_in(cur.lastrowid)
    return jsonify({"ok": True})


@app.get("/api/auth/providers")
def auth_providers():
    return jsonify(oauth.public_config())


@app.route("/auth/apple/android", methods=["GET", "POST"])
def auth_apple_android():
    """Android app, Sign in with Apple: Apple posts its one-time code here (form_post). We swap it for the ID token and
    hand it to the app through its own link (com.speakoffapp.com://apple-login?...), where the social-login plugin
    picks it up. Outside /api/ on purpose: the post comes from Apple's page, so it cannot carry our X-SC header."""
    from html import escape
    from urllib.parse import urlencode
    form = request.form if request.method == "POST" else request.args
    state = (form.get("state") or "")[:200]
    query = {"state": state}
    try:
        if form.get("error"):
            raise oauth.OAuthError(form.get("error"))
        tokens = oauth.apple_code_to_id_token(form.get("code"))
        query.update(success="true", id_token=tokens["id_token"],
                     access_token=tokens.get("access_token") or "none", refresh_token=tokens.get("refresh_token") or "")
    except Exception as e:                                    # cancelled, expired code, or Apple unreachable
        print("apple android sign-in:", e, flush=True)
        query.update(success="false")
    pkg = oauth.ANDROID_PACKAGE
    app_link = f"{pkg}://apple-login?{urlencode(query)}"
    intent_link = f"intent://apple-login?{urlencode(query)}#Intent;scheme={pkg};package={pkg};end"
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Speakoff</title>
<style>body{{font-family:system-ui,sans-serif;text-align:center;padding:48px 20px;background:#0f1020;color:#fff}}
a{{display:inline-block;margin-top:18px;padding:14px 26px;border-radius:12px;background:#7c5cff;color:#fff;text-decoration:none;font-weight:600}}</style>
</head><body><p>Returning to Speakoff…</p><a href="{escape(intent_link)}">Open Speakoff</a>
<script>location.replace({json.dumps(intent_link)});setTimeout(function(){{location.href={json.dumps(app_link)}}},1500);</script>
</body></html>"""
    resp = app.response_class(page, mimetype="text/html")
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp


@app.post("/api/auth/oauth")
def auth_oauth():
    """Google / Apple: sign in if the account is known, else continue to "choose a username"."""
    body = request.get_json(force=True)
    provider = body.get("provider")
    try:
        info = oauth.verify(provider, body.get("token"), body.get("kind", "id_token"))
    except oauth.OAuthError as e:
        return err("oauth_not_set" if str(e) == "not_configured" else "oauth_failed", name=(provider or "").title())
    except Exception as e:                                   # Google / Apple unreachable
        print("oauth failed:", e)
        return err("oauth_failed", name=(provider or "").title())
    col = f"{provider}_sub"
    u = db.one(f"SELECT * FROM users WHERE {col}=?", info["sub"])
    if u is None and info["email"] and info["email_verified"]:
        u = db.one("SELECT * FROM users WHERE contact=? AND contact_type='email'", info["email"])
        if u is not None:                                    # same verified e-mail: link this sign-in method
            db.run(f"UPDATE users SET {col}=? WHERE id=?", info["sub"], u["id"])
    if u is not None:
        _signed_in(u["id"])
        return jsonify({"ok": True, "new": False})
    contact = info["email"] if info["email"] and info["email_verified"] else f"{provider}:{info['sub']}"
    if db.one("SELECT id FROM users WHERE contact=?", contact):
        contact = f"{provider}:{info['sub']}"
    session["signup_verified"] = {"contact": contact, "type": "email" if "@" in contact else provider,
                                  "at": time.time(), "provider": provider, "sub": info["sub"]}
    return jsonify({"ok": True, "new": True, "email": info["email"]})


@app.post("/api/auth/signin")
def auth_signin():
    body = request.get_json(force=True)
    name = (body.get("username") or "").strip()
    ukey, ikey = f"signin:{name.lower()}", f"signin_ip:{_ip()}"
    stop = _too_many((ukey, SIGNIN_USER), (ikey, SIGNIN_IP))
    if stop:
        return stop
    u = db.one("SELECT * FROM users WHERE username=?", name)
    if u is None or u["is_bot"] or not check_password_hash(u["pw_hash"], body.get("password") or ""):
        limits.hit(ukey)
        limits.hit(ikey)
        time.sleep(0.5)                                         # slows down password guessing
        return err("err_signin")
    limits.clear(ukey)
    _signed_in(u["id"])
    return jsonify({"ok": True})


@app.post("/api/auth/signout")
def auth_signout():
    h = request.headers.get("Authorization", "")
    if h.startswith("Bearer "):                      # phone app: this device's token stops working
        db.run("DELETE FROM api_tokens WHERE token_hash=?", hashlib.sha256(h[7:].strip().encode()).hexdigest())
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/me")
def me():
    u = current_user()
    if u is None:
        return jsonify({"user": None})
    return jsonify({"user": user_json(u), "usage": plans.usage(u, db)})


# ------------------------------------------------------------------ profile

@app.post("/api/settings")
@login_required
def settings():
    body = request.get_json(force=True)
    allowed = {"theme": ("dark", "light"), "voice": ("female", "male"), "lang": tuple(LANGS)}
    for key, values in allowed.items():
        if key in body and body[key] in values:
            db.run(f"UPDATE users SET {key}=? WHERE id=?", body[key], g.user["id"])
    if "display_name" in body:
        name = re.sub(r"\s+", " ", str(body["display_name"] or "")).strip()[:30]
        db.run("UPDATE users SET display_name=? WHERE id=?", name or None, g.user["id"])
    langs = plans.learn_langs(g.user)
    want = langs
    if isinstance(body.get("learn_langs"), list):               # the list chosen in Settings
        want = list(dict.fromkeys(x for x in body["learn_langs"] if x in LEARN_LANGS))
    active = body.get("learn_lang") if body.get("learn_lang") in LEARN_LANGS else None
    if active and active not in want:                           # switching to a language not in the list adds it
        want = want + [active]
    if want != langs:
        problem, params, cooling = plans.set_langs(g.user, want)
        if problem:
            return err(problem, 402 if problem == "lang_limit" else 400, **params)
        db.run("UPDATE users SET learn_langs=?, lang_removed=? WHERE id=?", ",".join(want),
               ",".join(f"{k}:{(date.fromisoformat(v) - timedelta(days=plans.LANG_COOLDOWN)).isoformat()}"
                        for k, v in cooling.items()), g.user["id"])
    if active or g.user["learn_lang"] not in want:
        db.run("UPDATE users SET learn_lang=? WHERE id=?", active or want[0], g.user["id"])
    if "share_answers" in body:
        db.run("UPDATE users SET share_answers=? WHERE id=?", int(bool(body["share_answers"])), g.user["id"])
    if "country" in body and re.fullmatch(r"[A-Z]{2}", str(body["country"] or "")) and body["country"] != g.user["country"]:
        can = ranks.country_change(g.user)
        if not can["ok"]:
            return err("country_locked", 403, **{"from": can["from"], "to": can["to"]})
        db.run("UPDATE users SET country=?, country_changed=? WHERE id=?", body["country"],
               None if can.get("first") else ranks.season_id(), g.user["id"])
    return jsonify({"ok": True, "user": user_json(current_user())})


def _username_problem(name, me_id=None):
    """None if the name can be used, else the error key (same rules as sign-up; case does not matter)."""
    if not re.fullmatch(r"[A-Za-z0-9_]{3,20}", name):
        return "err_username"
    row = db.one("SELECT id FROM users WHERE username=? COLLATE NOCASE", name)
    return "err_username_taken" if row and row["id"] != me_id else None


@app.get("/api/username/check")
@login_required
def username_check():
    name = (request.args.get("name") or "").strip()
    problem = _username_problem(name, g.user["id"])
    return jsonify({"ok": problem is None, "error": problem})


@app.post("/api/username")
@login_required
def username_change():
    name = (request.get_json(force=True).get("username") or "").strip()
    problem = _username_problem(name, g.user["id"])
    if problem:
        return err(problem)
    db.run("UPDATE users SET username=? WHERE id=?", name, g.user["id"])
    return jsonify({"ok": True, "user": user_json(current_user())})


@app.post("/api/password")
@login_required
def change_password():
    body = request.get_json(force=True)
    if g.user["has_password"] and not check_password_hash(g.user["pw_hash"], body.get("current") or ""):
        return err("err_current_password")
    if len(body.get("new") or "") < 8:
        return err("err_password_short")
    if body.get("new") != body.get("new2"):
        return err("err_password_match")
    db.run("UPDATE users SET pw_hash=?, has_password=1 WHERE id=?", generate_password_hash(body["new"]), g.user["id"])
    return jsonify({"ok": True})


@app.post("/api/account/delete")
@login_required
def delete_account():
    body = request.get_json(force=True)
    if g.user["has_password"]:
        if not check_password_hash(g.user["pw_hash"], body.get("password") or ""):
            return err("err_current_password")
    elif (body.get("password") or "").strip().lower() != g.user["username"].lower():
        return err("err_type_username")
    from server import biometric
    biometric.delete_user(g.user["id"])
    db.run("DELETE FROM audio_hashes WHERE user_id=?", g.user["id"])
    for r in db.all_("SELECT id, audio_path, src_path FROM recordings WHERE user_id=?", g.user["id"]):
        for p in (r["audio_path"], r["src_path"]):
            if p:
                Path(p).unlink(missing_ok=True)
        for f in worker.VOICE.glob(f"{r['id']}_*.mp3"):
            f.unlink(missing_ok=True)
    db.run("DELETE FROM recordings WHERE user_id=?", g.user["id"])
    for r in db.all_("SELECT audio_path FROM match_players WHERE user_id=? AND audio_path IS NOT NULL", g.user["id"]):
        Path(r["audio_path"]).unlink(missing_ok=True)
    db.run("UPDATE match_players SET audio_path=NULL WHERE user_id=?", g.user["id"])
    (PHOTOS / f"{g.user['id']}.jpg").unlink(missing_ok=True)
    db.run("DELETE FROM users WHERE id=?", g.user["id"])
    session.clear()
    return jsonify({"ok": True})


# ------------------------------------------------------------------ plans (test mode: no payment yet)

# ------------------------------------------------------------------ credits shop

@app.get("/api/shop")
@login_required
def shop_state():
    return jsonify(shop.state(g.user))


@app.post("/api/shop/buy")
@login_required
def shop_buy():
    body = request.get_json(force=True)
    try:
        u = shop.buy(g.user, body.get("item"), body.get("ref"))
    except shop.ShopError as e:
        return err(str(e))
    mail.send(g.user["id"], "item", {"item": body.get("item"), "shop": True})
    return jsonify({"ok": True, "user": user_json(u), "shop": shop.state(u), "usage": plans.usage(u, db)})


@app.get("/api/cosmetics")
@login_required
def cosmetics_state():
    return jsonify(cosmetics.state(g.user))


@app.post("/api/cosmetics/<action>")
@login_required
def cosmetics_action(action):
    body = request.get_json(force=True)
    try:
        if action == "buy":
            u = cosmetics.buy(g.user, body.get("item"))
            mail.send(g.user["id"], "item", {"item": body.get("item")})
        elif action == "wear":
            u = cosmetics.wear(g.user, body.get("kind"), body.get("item") or "")
        else:
            abort(404)
    except cosmetics.CosmeticError as e:
        return err(str(e))
    return jsonify({"ok": True, "user": user_json(u), "cosmetics": cosmetics.state(u)})


# ------------------------------------------------------------------ mock IELTS test

@app.get("/api/mock")
@login_required
def mock_start():
    if (g.user["learn_lang"] or "en") not in mock.BY_LANG:
        return jsonify({"lang_soon": True, "learn_lang": g.user["learn_lang"]})
    return jsonify({"limits": mock.limits(g.user), "test": mock.public(mock.pick(g.user))})


@app.get("/api/mock/voice/<set_id>/<part>/<int:i>")
@login_required
def mock_voice(set_id, part, i):
    """The examiner reads the question (British voice, made once and kept)."""
    s = mock.BY_ID.get(set_id)
    if s is None or part not in ("p1", "p2", "p3"):
        abort(404)
    slang = mock.lang_of_set(s)
    if part == "p2":
        from server.mock_ml import SAY_POINTS
        say = {"en": " You should say: ", "ko": " 다음 내용을 말하세요. ", **SAY_POINTS}[slang]
        sep = "、" if slang == "ja" else ", "
        text = s["p2"]["title"] + say + sep.join(s["p2"]["points"]) + ("。" if slang == "ja" else ".")
    elif 0 <= i < len(s[part]):
        text = s[part][i]
    else:
        abort(404)
    gender = "male" if g.user["voice"] == "male" else "female"
    out = worker.VOICE / "mock" / f"{set_id}_{part}_{i}_{gender}.mp3"
    if not out.exists():
        from coach import feedback
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            voices = {"en": ("en-GB-RyanNeural", "en-GB-SoniaNeural"), "ko": ("ko-KR-InJoonNeural", "ko-KR-SunHiNeural"),
                      "es": ("es-ES-AlvaroNeural", "es-ES-ElviraNeural"), "de": ("de-DE-ConradNeural", "de-DE-KatjaNeural"),
                      "ja": ("ja-JP-KeitaNeural", "ja-JP-NanamiNeural")}
            male, female = voices[mock.lang_of_set(s)]
            feedback.speak(text, out, male if gender == "male" else female)
        except Exception as e:
            out.unlink(missing_ok=True)
            print("voice failed:", e)
            return err("voice_failed", 503)
    return send_file(out, mimetype="audio/mpeg")


@app.post("/api/mock")
@login_required
def mock_submit():
    s = mock.BY_ID.get(request.form.get("set"))
    files = [request.files.get(f"part{n}") for n in (1, 2, 3)]
    if s is None or any(f is None for f in files):
        abort(400)
    if mock.limits(g.user)["left"] <= 0:
        return err("mock_limit", 402)
    from server import media
    rec_id = uuid.uuid4().hex[:16]
    worker.UPLOADS.mkdir(parents=True, exist_ok=True)
    parts = []
    try:
        for n, f in enumerate(files, 1):
            ext = Path(f.filename or "").suffix.lower() or ".webm"
            if ext not in MEDIA_EXT:
                return err("bad_file")
            p = worker.UPLOADS / f"{rec_id}_p{n}{ext}"
            f.save(p)
            parts.append(p)
        lengths = [media.duration(p) for p in parts]
        if lengths[1] < mock.PART2_TALK[0] - 1.5 or sum(lengths) < 120:
            return err("mock_too_short")
        src = worker.UPLOADS / f"{rec_id}.ogg"
        length = media.join_audio(parts, src, mock.MAX_TOTAL)
    except Exception:
        return err("bad_file")
    finally:
        for p in parts:
            p.unlink(missing_ok=True)
    db.run("INSERT INTO recordings (id, user_id, mode, sections, question, is_daily, used_bonus, status, created, "
           "day, duration, trimmed, src_path, is_mock, mock_set, learn_lang) VALUES (?,?,'audio',?,?,0,0,'queued',?,?,?,0,?,1,?,?)",
           rec_id, g.user["id"], ",".join(SECTIONS), s["p2"]["title"], now_iso(), plans.today(),
           min(length, mock.MAX_TOTAL), str(src), s["id"], mock.lang_of_set(s))
    worker.submit(rec_id)
    return jsonify({"ok": True, "id": rec_id})


@app.get("/api/plans")
def plan_list():
    return jsonify({"plans": plans.public(), "test_mode": True})


@app.get("/api/billing/config")
def billing_config():
    return jsonify(billing.config())


@app.post("/api/billing/revenuecat")
def billing_revenuecat():
    """RevenueCat calls this for every store purchase / renewal / cancellation (no cookie: a shared secret)."""
    secret = os.environ.get("RC_WEBHOOK_AUTH")
    if not secret or not hmac.compare_digest(request.headers.get("Authorization", ""), secret):
        abort(401)
    result = billing.handle_revenuecat(request.get_json(force=True, silent=True))
    print("revenuecat:", result, flush=True)
    return jsonify({"ok": True, "result": result})


@app.post("/api/plans/choose")
@login_required
def plan_choose():
    body = request.get_json(force=True)
    plan, period = body.get("plan"), body.get("period", "monthly")
    if plan not in plans.PLANS or period not in ("monthly", "yearly"):
        abort(400)
    if plan != "free" and config.PRODUCTION:                 # no payments yet: paid plans cannot be switched on
        return err("payments_soon", 403)
    if plan == "free":
        db.run("UPDATE users SET plan='free', plan_period=NULL, plan_renews=NULL WHERE id=?", g.user["id"])
    else:
        renews = (clock.today() + timedelta(days=365 if period == "yearly" else 30)).isoformat()
        db.run("UPDATE users SET plan=?, plan_period=?, plan_renews=? WHERE id=?", plan, period, renews, g.user["id"])
    if plan != "free":
        shop.join_bonus(db.one("SELECT * FROM users WHERE id=?", g.user["id"]))
        mail.send(g.user["id"], "plan", {"plan": plan, "period": period, "renews": renews})
    u = current_user()
    return jsonify({"ok": True, "user": user_json(u), "usage": plans.usage(u, db)})


# ------------------------------------------------------------------ home

@app.get("/api/home")
@login_required
def home():
    last = db.one("SELECT id, overall, cefr, ielts, created, status, mode FROM recordings WHERE user_id=? "
                  "AND status='done' ORDER BY created DESC LIMIT 1", g.user["id"])
    return jsonify({"daily_question": questions.for_day(lang=g.user["learn_lang"] or "en"), "usage": plans.usage(g.user, db),
                    "last": dict(last) if last else None, "calendar": credits.state(g.user)})


@app.post("/api/daily/claim")
@login_required
def daily_claim():
    got, st = credits.claim(g.user)
    if got is None:
        return err("already_collected")
    return jsonify({"ok": True, "reward": got, "calendar": st})


# ------------------------------------------------------------------ recordings

@app.post("/api/recordings")
@login_required
def new_recording():
    f = request.files.get("file")
    mode = request.form.get("mode", "audio")
    daily = request.form.get("daily") == "1"
    chosen = [s for s in request.form.get("sections", "").split(",") if s in SECTIONS]
    if f is None or mode not in ("audio", "video"):
        # (2026-12-03: a phone upload arrived without a usable file part) say so clearly and log what came
        print(f"upload refused: mode={mode!r} files={list(request.files)} form={ {k: len(v) for k, v in request.form.items()} } "
              f"type={request.content_type} length={request.content_length}", flush=True)
        return err("bad_file")
    if not chosen:
        return err("choose_section")
    if db.one("SELECT 1 FROM recordings WHERE user_id=? AND is_mock=0 AND status IN ('queued','running')", g.user["id"]):
        return err("analysing_wait")                     # one answer at a time
    u = g.user
    use = plans.usage(u, db)
    if daily:
        if use["daily_answered"]:
            return err("daily_done")
        chosen, max_s = SECTIONS, plans.DAILY_Q_MAX_S
    else:
        if not use["can_record"]:
            return err("no_left", 402)
        max_s = use["max_s"]
    # any audio / video the decoder can read (user, 2026-12-03); the extension is only a hint
    ext = Path(f.filename or "").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext or ""):
        ext = ".bin"
    rec_id = uuid.uuid4().hex[:16]
    worker.UPLOADS.mkdir(parents=True, exist_ok=True)
    src = worker.UPLOADS / f"{rec_id}{ext}"
    f.save(src)
    from server import media
    try:
        length = media.duration(src)
    except Exception:
        src.unlink(missing_ok=True)
        return err("bad_file")
    if length < plans.MIN_SECONDS - 0.5:
        src.unlink(missing_ok=True)
        return err("too_short", len=f"{int(length // 60)}:{int(length % 60):02d}")
    used_bonus = int(not daily and u["plan"] == "free" and u["bonus_left"] > 0)
    if used_bonus:
        db.run("UPDATE users SET bonus_left = bonus_left - 1 WHERE id=?", u["id"])
    db.run("INSERT INTO recordings (id, user_id, mode, sections, question, is_daily, used_bonus, status, created, "
           "day, duration, trimmed, src_path, learn_lang) VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?,?,?)",
           rec_id, u["id"], mode, ",".join(chosen), questions.for_day(lang=u["learn_lang"] or "en") if daily else None, int(daily),
           used_bonus, now_iso(), plans.today(), min(length, max_s), int(length > max_s + 0.5), str(src), u["learn_lang"])
    if request.form.get("stream") and mode == "audio":
        from server import stream
        st = stream.take(u, request.form["stream"])
        if st is not None:
            worker.STREAMS[rec_id] = st
    worker.submit(rec_id)
    return jsonify({"ok": True, "id": rec_id})


# ------------------------------------------------------------------ streaming: the answer arrives while it is spoken

@app.post("/api/stream/start")
@login_required
def stream_start():
    """kind "rec" (Record page) or "match" (a ranked answer); the language and length decide nothing else."""
    from server import stream
    body = request.get_json(silent=True) or {}
    u = g.user
    if body.get("kind") == "match":
        m = db.one("SELECT m.lang FROM matches m JOIN match_players p ON p.match_id=m.id WHERE m.id=? AND p.user_id=? "
                   "AND p.is_ghost=0", body.get("match", ""), u["id"])
        if m is None:
            return err("not_found", 404)
        lang, max_s = m["lang"] or "en", ranked.MAX_S
    else:
        lang, max_s = u["learn_lang"] or "en", max(p["max_s"] for p in plans.PLANS.values())
    return jsonify({"ok": True, "sid": stream.start(u, body.get("kind", "rec"), lang, max_s)})


@app.post("/api/stream/<sid>")
@login_required
def stream_add(sid):
    from server import stream
    data = request.get_data(cache=False)
    if len(data) > 2 ** 20:
        return err("too_big", 413)
    problem = stream.add(g.user, sid, int(request.args.get("off", -1)), data)
    if problem:
        return jsonify({"ok": False, "error": problem})
    return jsonify({"ok": True})


@app.get("/api/recordings/pending")
@login_required
def pending_recording():
    """The recording still being analysed (Record shows "Analysing" until it is done; one at a time)."""
    r = db.one("SELECT id, status, created FROM recordings WHERE user_id=? AND is_mock=0 AND status IN ('queued','running') "
               "ORDER BY created DESC LIMIT 1", g.user["id"])
    return jsonify({"id": r["id"] if r else None, "status": r["status"] if r else None, "created": r["created"] if r else None})


def _own_recording(rec_id):
    r = db.one("SELECT * FROM recordings WHERE id=? AND user_id=?", rec_id, g.user["id"])
    if r is None:
        abort(404)
    return r


def result_view(r, lang):
    """Everything the result page shows, in the user's language."""
    from coach import feedback, grammar, level
    from coach.delivery import camera_score, camera_tips, mouth_tip
    base = {"id": r["id"], "status": r["status"], "mode": r["mode"], "created": r["created"], "question": r["question"],
            "is_daily": bool(r["is_daily"]), "trimmed": bool(r["trimmed"]), "duration": r["duration"],
            "max_s": plans.DAILY_Q_MAX_S if r["is_daily"] else plans.plan_of(g.user)["max_s"]}
    if r["status"] != "done":
        ahead = db.one("SELECT COUNT(*) n FROM recordings WHERE status IN ('queued','running') AND created < ?",
                       r["created"])["n"]
        error = r["error"] if r["status"] == "failed" else None
        speech = error.split(":")[1] if error and error.startswith("not_enough_speech:") else None
        return {**base, "ahead": ahead, "error": "not_enough_speech" if speech else ("failed_sub" if error else None),
                "params": {"n": speech} if speech else {}}
    d, chosen = json.loads(r["data"]), r["sections"].split(",")
    res = worker.summary(d, chosen)
    lv = res["level"]
    if d.get("lang", "en") != "en":                # Korean, Spanish, German, Japanese: only the parts built so far
        f = d["fluency"]
        x = lv.get("lang_scores") or lv["ko"]
        return {**base, "learn_lang": d["lang"], "is_mock": bool(r["is_mock"]), "chosen": [s for s in chosen if s in lv["available"]] or ["fluency"],
                "coming": lv["coming"], "overall": res["overall"], "scores": {k: (v or 0) for k, v in res["sections"].items()},
                "level": {k: lv.get(k) for k in ("exam", "topik", "exam_level", "cefr", "too_short")},
                "fluency": {"sps": f["syllables_per_sec"], "pauses": f["pause_percent"], "mlr": f["mlr"],
                            "fillers": f["fillers"], "repairs": f["repairs"]},
                "grammar": {"accuracy": x["accuracy"], "range": x["range"], "per100": x["per100"],
                            "clean": round(x["clean"] * 100), "complex": lv["grammar_range"]["complex_percent"],
                            "sentences": [{"original": s["original"], "corrected": s["corrected"],
                                           "mistakes": [{"wrong": m["wrong"], "right": m["right"],
                                                         "category": feedback.category_name(lang, m["category"])}
                                                        for m in s["mistakes"]]}
                                          for s in d["grammar_results"] if s["mistakes"]]},
                "vocabulary": {"b1": lv["vocabulary"]["b1_plus"], "b2": lv["vocabulary"]["b2_plus"],
                               "variety": lv["vocabulary"]["variety"],
                               "words": (lv["vocabulary"]["advanced_words"] + lv["vocabulary"]["b1_words"])[:12]},
                "pronunciation": _ko_pron(d.get("pronunciation") if d["lang"] == "ko" else lv.get("pronunciation")),
                "feedback": "", "transcript": d["text"], "camera": None, "repetition": None,
                "audio": bool(r["audio_path"]) and not r["audio_deleted"], "audio_deleted": bool(r["audio_deleted"]),
                "keep": plans.KEEP_AUDIOS, "keep_forever": bool(r["keep_forever"]),
                "integrity": res.get("integrity"), "integrity_reason": res.get("integrity_reason"), "profanity": bool(d.get("profanity")), "profanity_penalty": d.get("profanity_penalty"),
                "off_topic": bool(res.get("off_topic")), "topic": res.get("topic_verdict")}
    acc, per100, clean = grammar.grammar_score(d["grammar_results"], d["n_words"])
    g_total, range_score = level.grammar_total(acc, lv["grammar_range"])
    cap, _ = level.repetition_cap(lv["originality"])
    f, p, cam = d["fluency"], d["pronunciation"], (d.get("delivery") or {}).get("stats")
    return {
        **base, "chosen": chosen, "overall": res["overall"], "scores": res["sections"],
        "level": {k: lv[k] for k in ("cefr", "ielts", "ielts_parts", "toefl", "toefl_old", "too_short")},
        "fluency": {"sps": f["syllables_per_sec"], "pauses": f["pause_percent"], "mlr": f["mlr"],
                    "fillers": f["fillers"], "repairs": f["repairs"]},
        "grammar": {"accuracy": acc, "range": range_score, "per100": per100, "clean": round(clean * 100),
                    "complex": lv["grammar_range"]["complex_percent"],
                    "sentences": [{"original": s["original"], "corrected": s["corrected"],
                                   "mistakes": [{"wrong": m["wrong"], "right": m["right"],
                                                 "category": feedback.category_name(lang, m["category"])}
                                                for m in s["mistakes"]]}
                                  for s in d["grammar_results"] if s["mistakes"]]},
        "vocabulary": {"b1": lv["vocabulary"]["b1_plus"], "b2": lv["vocabulary"]["b2_plus"],
                       "variety": lv["vocabulary"]["variety"], "words": feedback.good_words(lv["vocabulary"], 12)},
        "pronunciation": {"right": round(p["right"] * 100),
                          "mistakes": [{"e": e, "h": h, "words": list(dict.fromkeys(ws))[:5], "n": len(ws)}
                                       for e, h, ws in p["mistakes"][:6]],
                          "mouth": mouth_tip(cam, lang) if cam else None},
        "camera": {"score": camera_score(cam), "tips": camera_tips(cam, lang),
                   "stats": {k: cam.get(k) for k in ("eye_contact", "smile", "head_motion", "face_visible")}}
        if cam else None,
        "repetition": {"pct": round(lv["originality"] * 100), "cap": round(cap)} if cap < 100 else None,
        "feedback": feedback.feedback_text(d, res, chosen, lang),
        "transcript": d["text"],
        "audio": bool(r["audio_path"]) and not r["audio_deleted"],
        "audio_deleted": bool(r["audio_deleted"]), "keep": plans.KEEP_AUDIOS,
        "keep_forever": bool(r["keep_forever"]), "is_mock": bool(r["is_mock"]), "off_topic": bool(res.get("off_topic")), "topic": res.get("topic_verdict"), "profanity": bool(d.get("profanity")), "profanity_penalty": d.get("profanity_penalty"), "integrity": res.get("integrity"), "integrity_reason": res.get("integrity_reason"),
    }


KO_SOUND_NAMES = {"J": "ㅑ ㅕ ㅛ ㅠ (y-)", "W": "ㅘ ㅝ (w-)"}


def _ko_pron(p):
    """Korean pronunciation (coach/korean_pron.py) in the shape the result page uses for English."""
    if not p or p.get("score") is None:
        return None
    name = lambda x: KO_SOUND_NAMES.get(x, x)                 # noqa: E731
    return {"right": round((p["measures"] or {}).get("right", 0) * 100),
            "mistakes": [{"e": name(m["expected"]), "h": name(m["heard"]), "words": m["words"], "n": m["count"]}
                         for m in p["mistakes"]]}


@app.get("/api/recordings/<rec_id>")
@login_required
def get_recording(rec_id):
    return jsonify(result_view(_own_recording(rec_id), g.user["lang"]))


@app.get("/api/recordings/<rec_id>/audio")
@login_required
def recording_audio(rec_id):
    r = _own_recording(rec_id)
    if not r["audio_path"] or r["audio_deleted"] or not Path(r["audio_path"]).exists():
        abort(404)
    return send_file(r["audio_path"], mimetype="audio/ogg")


@app.post("/api/users/<username>/<action>")
@login_required
def user_block(username, action):
    """Block / unblock a player (Settings lists the blocked ones)."""
    if action not in ("block", "unblock"):
        abort(404)
    u = db.one("SELECT id FROM users WHERE username=?", username)
    if u is None:
        return err("user_not_found", 404)
    problem = blocks.block(g.user["id"], u["id"]) if action == "block" else blocks.unblock(g.user["id"], u["id"])
    if not problem and action == "block":
        mail.send(g.user["id"], "block", {"name": username})
    return err(problem) if problem else jsonify({"ok": True})


@app.get("/api/mail")
@login_required
def mail_list():
    return jsonify({"mail": mail.listing(g.user["id"]), "unread": mail.unread(g.user["id"])})


@app.post("/api/mail/read")
@login_required
def mail_read():
    mail.mark_read(g.user["id"], (request.get_json(force=True) or {}).get("ids"))
    return jsonify({"ok": True, "unread": mail.unread(g.user["id"])})


@app.get("/api/blocks")
@login_required
def blocked_list():
    return jsonify({"blocked": blocks.listing(g.user["id"])})


@app.post("/api/client-log")
@login_required
def client_log():
    """A phone / browser tells us why something failed on its side (uploads), so it shows in the server log."""
    if limits.blocked(f"clog:{g.user['id']}", 20, 3600):
        return jsonify({"ok": True})
    limits.hit(f"clog:{g.user['id']}")
    body = request.get_json(force=True) or {}
    print(f"client log [{g.user['username']}]: {str(body.get('what'))[:60]} | {str(body.get('detail'))[:400]} | "
          f"{request.headers.get('User-Agent', '')[:120]}", flush=True)
    return jsonify({"ok": True})


@app.post("/api/prizes/seen")
@login_required
def prizes_seen():
    prizes.mark_seen(g.user["id"])
    return jsonify({"ok": True})


@app.get("/api/ranked/match/<match_id>/analysis")
@login_required
def ranked_analysis(match_id):
    """The full analysis of my own ranked answer, on the same page as a recording's result (user, 2026-12-01).
    Only the player who answered sees it; it does not count as a recording."""
    p = db.one("SELECT p.*, m.question, m.created m_created FROM match_players p JOIN matches m ON m.id=p.match_id "
               "WHERE p.match_id=? AND p.user_id=? AND p.is_ghost=0", match_id, g.user["id"])
    if p is None or p["status"] != "done" or not p["data"]:
        abort(404)
    from datetime import datetime, timezone
    row = {"id": match_id, "status": "done", "mode": "audio", "question": p["question"], "is_daily": 0, "trimmed": 0,
           "created": datetime.fromtimestamp(p["m_created"], timezone.utc).isoformat(timespec="seconds"),
           "duration": p["duration"], "data": p["data"], "sections": ",".join(ranked.SECTIONS),
           "audio_path": p["audio_path"], "audio_deleted": 0, "keep_forever": 0, "is_mock": 0}
    view = result_view(row, g.user["lang"])
    view["audio"] = bool(p["audio_path"]) and Path(p["audio_path"]).exists()
    return jsonify({**view, "ranked": True})


@app.get("/api/ranked/match/<match_id>/audio")
@login_required
def ranked_audio(match_id):
    """A ranked answer: your own, or your opponent's if they turned on "Let opponents hear my answer"."""
    mine = db.one("SELECT slot FROM match_players WHERE match_id=? AND user_id=? AND is_ghost=0", match_id, g.user["id"])
    if mine is None:
        abort(404)
    slot = request.args.get("slot", type=int)
    if slot is None or slot == mine["slot"]:
        p = db.one("SELECT audio_path FROM match_players WHERE match_id=? AND slot=?", match_id, mine["slot"])
    else:
        p = db.one("SELECT p.audio_path FROM match_players p JOIN users u ON u.id=p.user_id WHERE p.match_id=? AND p.slot=? "
                   "AND p.is_ghost=0 AND u.share_answers=1", match_id, slot)
    if p is None or not p["audio_path"] or not Path(p["audio_path"]).exists():
        abort(404)
    return send_file(p["audio_path"], mimetype="audio/ogg")


@app.get("/api/recordings/<rec_id>/voice")
@login_required
def recording_voice(rec_id):
    """The AI voice is made only when the user presses Play (then kept, so replaying costs nothing)."""
    r = _own_recording(rec_id)
    if r["status"] != "done":
        abort(404)
    lang, gender = g.user["lang"], g.user["voice"]
    out = worker.VOICE / f"{rec_id}_{lang}_{gender}.mp3"
    if not out.exists():
        from coach import feedback
        d, chosen = json.loads(r["data"]), r["sections"].split(",")
        text = feedback.feedback_text(d, worker.summary(d, chosen), chosen, lang)
        try:
            feedback.speak(text, out, VOICES[lang][gender])
        except Exception as e:
            out.unlink(missing_ok=True)
            print("voice failed:", e)
            return err("voice_failed", 503)
    return send_file(out, mimetype="audio/mpeg")


# ------------------------------------------------------------------ progress (+ history)

@app.get("/api/progress")
@login_required
def progress():
    u = g.user
    full = u["plan"] != "free"
    since = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
    lang = u["learn_lang"] or "en"     # (user, 2026-12-10) a separate Progress for each language being learned
    rows = db.all_("SELECT id, created, mode, overall, cefr, ielts, scores, status, is_daily, is_mock, question, sections, learn_lang "
                   "FROM recordings WHERE user_id=? AND status!='failed' AND learn_lang=? " + ("" if full else "AND created >= ? ") +
                   "ORDER BY created DESC", *((u["id"], lang) if full else (u["id"], lang, since)))
    history = [{"id": r["id"], "created": r["created"], "mode": r["mode"], "overall": r["overall"],
                "cefr": r["cefr"], "status": r["status"], "is_daily": bool(r["is_daily"]), "is_mock": bool(r["is_mock"]),
                "learn_lang": r["learn_lang"] or "en", "question": r["question"]} for r in rows]
    done = [r for r in reversed(rows) if r["status"] == "done"]
    trend = [{"date": r["created"][:10], "overall": r["overall"], "scores": json.loads(r["scores"] or "{}"),
              "chosen": r["sections"].split(",")} for r in done]
    out = {"full": full, "history": history, "trend": trend,
           "count": len(done), "best": max((r["overall"] for r in done), default=None),
           "average": round(sum(r["overall"] for r in done) / len(done)) if done else None,
           "level": done[-1]["cefr"] if done else None}
    if full:
        from coach import feedback
        cats, sounds, levels = Counter(), Counter(), []
        for r in done:
            d = json.loads(db.one("SELECT data FROM recordings WHERE id=?", r["id"])["data"])
            cats.update(m.get("category") for s in d.get("grammar_results") or [] for m in s.get("mistakes") or [] if m.get("category"))
            for m in (d.get("pronunciation") or {}).get("mistakes") or []:
                # English keeps [expected, heard, words]; ko/es/de/ja keep {"expected", "heard", "words", "count"}
                if isinstance(m, dict):
                    sounds[m.get("expected")] += m.get("count") or len(m.get("words") or [])
                else:
                    sounds[m[0]] += len(m[2])
            if not levels or levels[-1]["cefr"] != r["cefr"]:
                levels.append({"date": r["created"][:10], "cefr": r["cefr"]})
        out.update({"mistakes": [{"category": feedback.category_name(u["lang"], c), "n": n} for c, n in cats.most_common(5)],
                    "sounds": [{"e": e, "n": n} for e, n in sounds.most_common(6)], "levels": levels[-8:]})
    return jsonify(out)


# ------------------------------------------------------------------ ranked 1v1 (server/ranked.py)

@app.get("/api/ranked")
@login_required
def ranked_overview():
    return jsonify(ranked.overview(g.user))


@app.get("/api/ranked/leaderboard")
@login_required
def ranked_leaderboard():
    scope = request.args.get("scope") if request.args.get("scope") in ("national", "friends") else "global"
    return jsonify(ranked.leaderboard(g.user, scope, ranked.BOARD_SIZE.get(scope, 50)))


@app.post("/api/ranked/queue")
@login_required
def ranked_join():
    return jsonify(ranked.join(g.user))


@app.get("/api/ranked/queue")
@login_required
def ranked_poll():
    return jsonify(ranked.poll(g.user))


@app.post("/api/ranked/leave")
@login_required
def ranked_leave():
    ranked.leave(g.user)
    return jsonify({"ok": True})


@app.get("/api/ranked/match/<match_id>")
@login_required
def ranked_match(match_id):
    v = ranked.view(g.user, match_id)
    if v is None:
        abort(404)
    return jsonify(v)


@app.post("/api/ranked/match/<match_id>/emote")
@login_required
def ranked_emote(match_id):
    problem = ranked.send_emote(g.user, match_id, (request.get_json(force=True).get("sticker") or ""))
    return err(problem) if problem else jsonify({"ok": True})


@app.post("/api/ranked/match/<match_id>/report")
@login_required
def ranked_report(match_id):
    problem = ranked.report(g.user, match_id)
    return err(problem) if problem else jsonify({"ok": True})


@app.post("/api/ranked/match/<match_id>/answer")
@login_required
def ranked_answer(match_id):
    f = request.files.get("file")
    if f is None:
        abort(400)
    problem = ranked.save_answer(g.user, match_id, f, request.form.get("stream"))
    if problem == "not_found":
        abort(404)
    if problem:
        return err(problem)
    return jsonify({"ok": True})


# ------------------------------------------------------------------ profile: photo, frame, skills, stats

def _image_kind(head):
    if head[:3] == b"\xff\xd8\xff":
        return "jpg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    return None


@app.post("/api/profile/photo")
@login_required
def photo_upload():
    f = request.files.get("photo")
    if f is None:
        abort(400)
    data = f.read(PHOTO_MAX + 1)
    if len(data) > PHOTO_MAX or _image_kind(data[:12]) is None:
        return err("bad_photo")
    PHOTOS.mkdir(parents=True, exist_ok=True)
    (PHOTOS / f"{g.user['id']}.jpg").write_bytes(data)
    db.run("UPDATE users SET photo=? WHERE id=?", int(time.time()), g.user["id"])
    rewards.evaluate(g.user["id"])
    return jsonify({"ok": True, "user": user_json(current_user())})


@app.post("/api/profile/photo/remove")
@login_required
def photo_remove():
    (PHOTOS / f"{g.user['id']}.jpg").unlink(missing_ok=True)
    db.run("UPDATE users SET photo=0 WHERE id=?", g.user["id"])
    return jsonify({"ok": True, "user": user_json(current_user())})


@app.get("/api/photo/<username>")
@login_required
def photo_get(username):
    u = db.one("SELECT id, photo FROM users WHERE username=?", username)
    f = PHOTOS / f"{u['id']}.jpg" if u and u["photo"] else None
    if f is None or not f.exists():
        abort(404)
    kind = _image_kind(f.read_bytes()[:12])
    resp = send_file(f, mimetype={"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}.get(kind, "image/jpeg"))
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp


@app.post("/api/profile/look")
@login_required
def profile_look():
    """Frame and the (at most 2) skills shown on the profile."""
    body = request.get_json(force=True)
    uid = g.user["id"]
    if "frame" in body:
        ok = {f["id"] for f in rewards.frames(uid) if f["unlocked"]}
        if body["frame"] not in ok:
            return err("locked")
        db.run("UPDATE users SET frame=? WHERE id=?", body["frame"], uid)
    if "skills" in body:
        chosen = [s for s in dict.fromkeys(body["skills"] or []) if isinstance(s, str)]
        if len(chosen) > 2 or not set(chosen) <= rewards.earned_skills(uid):
            return err("locked")
        db.run("UPDATE users SET shown_skills=? WHERE id=?", ",".join(chosen), uid)
    return jsonify({"ok": True, "user": user_json(current_user())})


@app.get("/api/profile/stats")
@login_required
def profile_stats():
    u = ranked.ensure_season(g.user)
    season = None if request.args.get("season") == "all" else u["season"]
    stats = rewards.stats(u["id"], season)
    if season is None:          # All seasons: current rank next to the highest rank ever reached
        stats["cur_rank"] = ranked.card(u)["rank"]
        stats["max_rank"] = ranks.rank_of(max(u["best_rp"], u["rp"]))      # u is rated (ranked.ensure_season)
    return jsonify({"stats": stats, "season": u["season"]})


@app.get("/api/profile/awards")
@login_required
def profile_awards():
    ev = rewards.evaluate(g.user["id"])
    shown = [s for s in (current_user()["shown_skills"] or "").split(",") if s]
    return jsonify({"skills": ev["skills"], "achs": ev["achs"], "frames": rewards.frames(g.user["id"]),
                    "shown": shown, "new": ev["new"], "next_skill_in": ev["next_skill_in"], "matches": ev["matches"],
                    "block": rewards.BLOCK})


@app.get("/api/users/<username>")
@login_required
def public_profile(username):
    u = db.one("SELECT * FROM users WHERE username=?", username)
    if u is None:
        abort(404)
    u = ranked.ensure_season(u)
    if bots.is_bot(u):                       # a bot's past grows every day: new skills / achievement tiers
        bots.refresh(u)
        u = db.one("SELECT * FROM users WHERE id=?", u["id"])
    achs = rewards.evaluate(u["id"])["achs"]          # read-only on their profile (tiers they reached)
    n_skills = db.one("SELECT COUNT(DISTINCT skill) n FROM skill_grants WHERE user_id=?", u["id"])["n"]
    n_achs = db.one("SELECT COUNT(*) n FROM user_awards WHERE user_id=? AND kind='ach'", u["id"])["n"]
    season = None if request.args.get("season") == "all" else u["season"]
    stats = rewards.stats(u["id"], season)
    if season is None:          # All seasons: current rank next to the highest rank ever reached (like my profile)
        stats["cur_rank"] = ranked.card(u)["rank"]
        stats["max_rank"] = ranks.rank_of(max(u["best_rp"], u["rp"]))
    live = friends._card(u)                           # online dot + what they are doing, as in the friends list
    blocked = blocks.blocked_by_me(g.user["id"], u["id"])
    return jsonify({"card": ranked.card(u), "stats": stats, "skills": rewards.owned_skills(u["id"]), "achs": achs,
                    "online": live["online"] and not blocked, "activity": live.get("activity"), "blocked": blocked,
                    "relation": friends.relation(g.user["id"], u["id"]),
                    "skills_earned": n_skills, "achs_earned": n_achs, "me": u["id"] == g.user["id"],
                    "best_rank": ranks.rank_of(u["best_rp"])})


# ------------------------------------------------------------------ friends (server/friends.py)

@app.get("/api/friends")
@login_required
def friends_list():
    return jsonify(friends.overview(g.user["id"]))


@app.get("/api/friends/search")
@login_required
def friends_search():
    return jsonify({"users": friends.search(g.user["id"], request.args.get("q"))})


@app.post("/api/friends/<action>")
@login_required
def friends_action(action):
    body = request.get_json(force=True)
    name = body.get("username")
    if action == "request":
        problem = friends.request(g.user["id"], name)
    elif action == "respond":
        problem = friends.respond(g.user["id"], name, bool(body.get("accept")))
    elif action == "remove":
        problem = friends.remove(g.user["id"], name)
    elif action == "invite":                           # opened a friend's invite link
        who = friends.open_invite(g.user["id"], body.get("ref"))
        return jsonify({"ok": bool(who), "username": who})
    elif action == "challenge":
        cid, problem = friends.challenge(g.user, name)
        if not problem:
            return jsonify({"ok": True, "challenge": cid})
    else:
        abort(404)
    return err(problem) if problem else jsonify({"ok": True})


@app.get("/api/challenges/pending")
@login_required
def challenges_pending():
    return jsonify({"challenges": friends.pending_challenges(g.user["id"])})


@app.get("/api/challenges/<cid>")
@login_required
def challenge_get(cid):
    st = friends.challenge_state(g.user["id"], cid)
    if st is None:
        abort(404)
    return jsonify(st)


@app.post("/api/challenges/<cid>/<action>")
@login_required
def challenge_act(cid, action):
    if action == "cancel":
        friends.cancel_challenge(g.user["id"], cid)
        return jsonify({"ok": True})
    if action not in ("accept", "decline"):
        abort(404)
    mid, problem = friends.answer_challenge(g.user, cid, action == "accept")
    return err(problem) if problem else jsonify({"ok": True, "match": mid})


# ------------------------------------------------------------------ start

def create_app(warm_up=True):
    db.init()
    from server import biometric
    moved = biometric.migrate(db)            # old fingerprints -> encrypted, separate store (consented players only)
    if moved:
        print("voice fingerprints moved to the biometric store:", moved)
    from server import backup
    backup.start()                           # encrypted daily backup of app.db, kept 30 days (server/backup.py)
    from server import bots
    made = bots.ensure()                     # the 170 ranked bots (once), kept in the current season
    if made:
        print("ranked bots made:", made)
    if bots.humanize():                      # once: Plus / Pro members, cosmetics, skills from their past matches
        print("ranked bots: members, cosmetics and histories added")
    bots.sync()                              # bots' RP: where they are in this season's climb
    bots.start_sync()                        # ... and again every minute
    worker.start(warm_up)
    return app


if __name__ == "__main__":
    create_app()
    print("Speakoff: open http://localhost:5000  (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
