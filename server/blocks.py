"""Blocking players (app-store requirement for apps where players hear each other, 2026-12-01).

A block works both ways for contact: the two are never matched in Ranked, cannot send each other friend requests or
challenges, an existing friendship ends, and the blocked player's stickers are hidden for the blocker. Only the
blocker can see or undo the block (Settings > Blocked players)."""

import time

from server import db


def block(me, other):
    if me == other:
        return "bad_user"
    db.run("INSERT OR IGNORE INTO blocks (user_id, blocked_id, created) VALUES (?,?,?)", me, other, time.time())
    db.run("DELETE FROM friendships WHERE (user_id=? AND friend_id=?) OR (user_id=? AND friend_id=?)", me, other, other, me)
    db.run("DELETE FROM challenges WHERE status='pending' AND ((from_id=? AND to_id=?) OR (from_id=? AND to_id=?))",
           me, other, other, me)
    return None


def unblock(me, other):
    db.run("DELETE FROM blocks WHERE user_id=? AND blocked_id=?", me, other)


def between(a, b):
    """True if either player blocked the other."""
    return bool(db.one("SELECT 1 FROM blocks WHERE (user_id=? AND blocked_id=?) OR (user_id=? AND blocked_id=?)", a, b, b, a))


def blocked_by_me(me, other):
    return bool(db.one("SELECT 1 FROM blocks WHERE user_id=? AND blocked_id=?", me, other))


def listing(me):
    return [{"username": r["username"]} for r in db.all_(
        "SELECT u.username FROM blocks b JOIN users u ON u.id=b.blocked_id WHERE b.user_id=? ORDER BY b.created DESC", me)]
