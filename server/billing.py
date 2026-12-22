"""Paid plans (roadmap #10, 2026-12-03): App Store / Google Play through RevenueCat, later Stripe / Toss on the web.

One-time purchases only, never subscriptions (user, 2026-12-03): each purchase buys 1 month or 1 year of Plus / Pro
and nothing renews. Store product types: Google Play "one-time product" (consumable), App Store "Non-Renewing
Subscription". Buying the same plan again adds the time on top; a different plan starts today.
RevenueCat tells us about every purchase and refund by calling our webhook
(/api/billing/revenuecat). This module turns those events into the player's plan. Nothing here charges anyone:
the stores do that. Until the accounts exist, everything stays off (store_ready() is False).

Settings (server/data/production.env, filled in by the owner):
  RC_WEBHOOK_AUTH      the secret RevenueCat sends in the Authorization header of every webhook call
  RC_ANDROID_KEY       RevenueCat public SDK key for Google Play (starts with goog_)
  RC_IOS_KEY           RevenueCat public SDK key for the App Store (starts with appl_)
Store product ids (create them with these names in Play Console / App Store Connect and in RevenueCat):
  speakoff_plus_monthly, speakoff_plus_yearly, speakoff_pro_monthly, speakoff_pro_yearly
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone

from server import clock, db, plans

PRODUCTS = {f"speakoff_{p}_{per}": (p, per) for p in ("plus", "pro") for per in ("monthly", "yearly")}
GRACE_DAYS = 0                  # nothing renews, so the plan ends on its end date


def store_ready():
    return bool(os.environ.get("RC_WEBHOOK_AUTH") and (os.environ.get("RC_ANDROID_KEY") or os.environ.get("RC_IOS_KEY")))


def config():
    """What the app needs: whether store purchases are on, the public SDK keys, product ids and our list prices."""
    return {"store_ready": store_ready(), "android_key": os.environ.get("RC_ANDROID_KEY") or None,
            "ios_key": os.environ.get("RC_IOS_KEY") or None,
            "products": {pid: {"plan": p, "period": per,
                               "price_usd": plans.PLANS[p]["price_y" if per == "yearly" else "price_m"]}
                         for pid, (p, per) in PRODUCTS.items()}}


def app_user_id(uid):
    return f"u{uid}"                # the id the app gives RevenueCat; never an e-mail


def _uid(app_user):
    s = str(app_user or "")
    return int(s[1:]) if s.startswith("u") and s[1:].isdigit() else None


def grant(uid, plan, period, until, source):
    """Plus / Pro until `until` (date); bonus credits and a mailbox message the first time."""
    from server import mail, shop
    before = db.one("SELECT plan FROM users WHERE id=?", uid)
    db.run("UPDATE users SET plan=?, plan_period=?, plan_renews=?, plan_source=? WHERE id=?",
           plan, period, until.isoformat(), source, uid)
    user = db.one("SELECT * FROM users WHERE id=?", uid)
    shop.join_bonus(user)
    if before and before["plan"] != plan:
        mail.send(uid, "plan", {"plan": plan, "period": period, "renews": until.isoformat()})


def end(uid, reason="expired"):
    from server import mail
    u = db.one("SELECT plan FROM users WHERE id=?", uid)
    if u and u["plan"] != "free":
        db.run("UPDATE users SET plan='free', plan_period=NULL, plan_renews=NULL, plan_source=NULL WHERE id=?", uid)
        mail.send(uid, "plan_end", {"plan": u["plan"], "reason": reason})


def expire(user):
    """A bought or gifted plan whose time is over goes back to Free (also covers a missed store webhook)."""
    if user["plan_period"] == "credits":                     # Plus bought with credits: shop.expire() ends it
        return user
    if user["plan"] != "free" and user["plan_source"] in ("store", "web", "gift") and user["plan_renews"]:
        if clock.today() > datetime.fromisoformat(user["plan_renews"]).date() + timedelta(days=GRACE_DAYS):
            end(user["id"])
            return db.one("SELECT * FROM users WHERE id=?", user["id"])
    return user


def handle_revenuecat(body):
    """One RevenueCat webhook event -> the player's plan. Returns a short result for the log."""
    ev = (body or {}).get("event") or {}
    eid, kind = ev.get("id"), ev.get("type")
    if not eid or not kind:
        return "ignored: no event"
    if db.one("SELECT 1 FROM billing_events WHERE id=?", eid):
        return "duplicate"                                   # RevenueCat may send the same event again
    db.run("INSERT INTO billing_events (id, kind, created, body) VALUES (?,?,?,?)", eid, kind, time.time(),
           json.dumps(body)[:20000])
    uid = _uid(ev.get("app_user_id")) or next((_uid(a) for a in ev.get("aliases") or [] if _uid(a)), None)
    if uid is None or not db.one("SELECT 1 FROM users WHERE id=?", uid):
        return "ignored: unknown player"
    if kind == "TEST":
        return "test ok"
    product = PRODUCTS.get(ev.get("product_id"))
    if kind in ("NON_RENEWING_PURCHASE", "INITIAL_PURCHASE"):
        if not product:
            return f"ignored: product {ev.get('product_id')}"
        plan, period = product
        u = db.one("SELECT * FROM users WHERE id=?", uid)
        start = clock.today()
        if u["plan"] == plan and u["plan_renews"]:           # same plan again: add the time on top
            start = max(start, datetime.fromisoformat(u["plan_renews"]).date())
        until = _add_months(start, 12 if period == "yearly" else 1)
        grant(uid, plan, period, until, "store")
        return f"{kind}: {plan} until {until}"
    if kind == "CANCELLATION":                               # for a one-time purchase this means a refund
        end(uid, "refund")
        return "refunded"
    return f"ignored: {kind}"


def _add_months(d, n):
    import calendar
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))
