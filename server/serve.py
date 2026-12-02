"""Run Speakoff on the real server (critical launch fix, 2026-12-01).

Waitress is a production web server that works on Windows and Linux. Run ONE process only: the speech models and
the background jobs (analysis queue, bot updates, backups) live inside it; a second process would load the models
again and run every job twice. Put an HTTPS proxy (Caddy, see deploy/Caddyfile) in front of it.

  set SC_ENV=production        (PowerShell: $env:SC_ENV="production")
  python server/serve.py       (listens on 127.0.0.1:5000; Caddy serves https://your-domain and forwards to it)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from server import config  # noqa: E402
from server.app import app, create_app  # noqa: E402


def main():
    try:
        from waitress import serve
    except ImportError:
        sys.exit("waitress is missing: pip install waitress==3.0.2")
    if not config.PRODUCTION:
        print("note: SC_ENV is not 'production' (codes may show on the page, Plus / Pro can be switched on for free)")
    create_app()
    host, port = os.environ.get("SC_HOST", "127.0.0.1"), int(os.environ.get("SC_PORT", "5000"))
    print(f"Speakoff (waitress) on http://{host}:{port}")
    # the proxy's X-Forwarded-* headers are read by werkzeug's ProxyFix in server/app.py (SC_PROXIES)
    serve(app, host=host, port=port, threads=int(os.environ.get("SC_THREADS", "16")),
          channel_timeout=120, max_request_body_size=app.config["MAX_CONTENT_LENGTH"])


if __name__ == "__main__":
    main()
