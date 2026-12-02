"""Mailbox (user, 2026-12-03): short messages from Speakoff to a player, shown on Home instead of "Your last result".

The app writes one when something happens to the account: a plan bought, an item bought, a player blocked, season
prizes won. Support can write to any player, optionally with a gift (credits or an item) that is given at once:

    python server/mail.py <username> "<title>" "<message>" [--credits 100] [--item sticker_crown]

App messages are stored as a kind + parameters and put into words on the phone, in the player's own language."""

import json
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import db

KEEP = 100          # newest messages kept per player


def send(uid, kind, params=None, title=None, body=None, credits=0, item=None):
    """kind: plan | item | block | prize | support | gift. A gift (credits / item) is given right away."""
    if credits:
        db.run("UPDATE users SET credits=credits+? WHERE id=?", int(credits), uid)
    if item:
        db.run("INSERT OR IGNORE INTO user_items (user_id, item, created) VALUES (?,?,?)", uid, item, time.time())
    db.run("INSERT INTO mail (user_id, kind, params, title, body, credits, item, created, read) VALUES (?,?,?,?,?,?,?,?,0)",
           uid, kind, json.dumps(params or {}, ensure_ascii=False), title, body, int(credits or 0), item, time.time())
    db.run("DELETE FROM mail WHERE user_id=? AND id NOT IN (SELECT id FROM mail WHERE user_id=? ORDER BY id DESC LIMIT ?)",
           uid, uid, KEEP)


def listing(uid, limit=50):
    rows = db.all_("SELECT * FROM mail WHERE user_id=? ORDER BY id DESC LIMIT ?", uid, limit)
    return [{"id": r["id"], "kind": r["kind"], "params": json.loads(r["params"] or "{}"), "title": r["title"], "body": r["body"],
             "credits": r["credits"], "item": r["item"], "created": r["created"], "read": bool(r["read"])} for r in rows]


def unread(uid):
    return db.one("SELECT COUNT(*) n FROM mail WHERE user_id=? AND read=0", uid)["n"]


def mark_read(uid, ids=None):
    if ids:
        db.run(f"UPDATE mail SET read=1 WHERE user_id=? AND id IN ({','.join('?' * len(ids))})", uid, *[int(i) for i in ids])
    else:
        db.run("UPDATE mail SET read=1 WHERE user_id=?", uid)


if __name__ == "__main__":                       # support: send a message (and maybe a gift) to one player
    import argparse
    ap = argparse.ArgumentParser(description="Send a Speakoff mailbox message to a player")
    ap.add_argument("username"); ap.add_argument("title"); ap.add_argument("message")
    ap.add_argument("--credits", type=int, default=0); ap.add_argument("--item")
    a = ap.parse_args()
    db.init()
    u = db.one("SELECT id FROM users WHERE username=?", a.username)
    if u is None:
        sys.exit(f"no player called {a.username}")
    send(u["id"], "gift" if (a.credits or a.item) else "support", title=a.title, body=a.message, credits=a.credits, item=a.item)
    print("sent to", a.username)
