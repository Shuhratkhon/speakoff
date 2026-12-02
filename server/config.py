"""Where the app runs (critical launch fixes, 2026-12-01).

Set SC_ENV=production on the real server. Then:
- sign-up / password-reset codes are only ever sent by e-mail, never shown on the page (no e-mail set up = error);
- Plus / Pro cannot be switched on for free (no payments yet);
- login cookies are HTTPS-only and the app trusts the HTTPS proxy in front of it (X-Forwarded-* headers).
Without SC_ENV (your PC) everything works as before, for testing.
"""
import os
from pathlib import Path

# secrets for the real server (e-mail password etc.) live in server/data/production.env (not in git):
# one KEY=value per line. Values already set in the environment win.
_ENV = Path(__file__).resolve().parent / "data" / "production.env"
if _ENV.exists():
    for _line in _ENV.read_text(encoding="utf-8").splitlines():
        _line = _line.strip()
        if _line and not _line.startswith("#") and "=" in _line:
            _k, _v = _line.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

PRODUCTION = os.environ.get("SC_ENV", "").lower() == "production"
PROXIES = int(os.environ.get("SC_PROXIES", "1" if PRODUCTION else "0"))   # proxies in front (Caddy / nginx = 1)
