"""Sending sign-up codes.

Email: set these environment variables (e.g. a Gmail account with an "app password") and codes are emailed:
  SMTP_HOST=smtp.gmail.com  SMTP_PORT=587  SMTP_USER=you@gmail.com  SMTP_PASSWORD=<app password>
Without them the server runs in TEST MODE: the code is printed in the server window and shown on the page.
SMS (phone sign-up) costs money per message (e.g. Twilio), so phone codes are always test mode for now.
"""

import os
import smtplib
from email.message import EmailMessage


def email_configured():
    return all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))


LOGO = "https://speakoffapp.com/icon-192.png"


def _html(what, code):
    """The code e-mail as a small branded card (inline styles and tables: what e-mail apps understand)."""
    return f"""<!doctype html><html><body style="margin:0;padding:0;background:#F2F4F8">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F2F4F8;padding:32px 12px">
<tr><td align="center">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:440px;background:#FFFFFF;border-radius:18px;
  font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1E1F22">
<tr><td align="center" style="padding:32px 28px 8px">
  <img src="{LOGO}" width="64" height="64" alt="Speakoff" style="display:block;border:0;border-radius:16px">
  <div style="font-size:22px;font-weight:800;margin-top:12px;letter-spacing:-.01em">Speakoff</div></td></tr>
<tr><td align="center" style="padding:16px 28px 0;font-size:15px;color:#555">Your {what} is</td></tr>
<tr><td align="center" style="padding:12px 28px">
  <div style="display:inline-block;background:#EEF3FE;color:#3574F0;font-size:34px;font-weight:800;letter-spacing:8px;
    padding:14px 22px;border-radius:12px">{code}</div></td></tr>
<tr><td align="center" style="padding:4px 28px 28px;font-size:13px;color:#777">It is valid for 10 minutes.<br>
  If you did not ask for it, you can ignore this email.</td></tr>
</table>
<div style="font-family:Arial,sans-serif;font-size:12px;color:#999;margin-top:14px">
  <a href="https://speakoffapp.com" style="color:#999">speakoffapp.com</a></div>
</td></tr></table></body></html>"""


def send_code(contact, contact_type, code, purpose="signup"):
    """Returns True if really sent; False = test mode (show the code on the page)."""
    if contact_type == "email" and email_configured():
        msg = EmailMessage()
        msg["Subject"] = f"Your Speakoff code: {code}" if purpose == "signup" else f"Reset your Speakoff password: {code}"
        msg["From"] = os.environ.get("SMTP_FROM", os.environ["SMTP_USER"])
        msg["To"] = contact
        what = "sign-up code" if purpose == "signup" else "code to reset your password"
        msg.set_content(f"Your Speakoff {what} is {code}.\nIt is valid for 10 minutes.\n\n"
                        f"If you did not ask for it, you can ignore this email.")
        msg.add_alternative(_html(what, code), subtype="html")      # with the Speakoff logo (user, 2026-12-07)
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", 587)), timeout=20) as s:
            s.starttls()
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
        return True
    from server import config
    if not config.PRODUCTION:                         # never write codes into the server log in production
        print(f"[TEST MODE] {purpose} code for {contact}: {code}", flush=True)
    return False
