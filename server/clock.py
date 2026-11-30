"""One clock for the whole app (user, 2026-12-01): every player and bot uses Korea time (UTC+9) for days,
seasons, daily limits and rewards, wherever they are and whatever the server's own time zone is."""
from datetime import date, datetime, timedelta, timezone

TZ = timezone(timedelta(hours=9), "KST")


def now():
    return datetime.now(TZ)


def today():
    return now().date()
