"""FastAPI app: dashboard (Task 11), POST /api/tick, /health."""
import hmac
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Anchorline pilot")


def _authorised(request: Request) -> bool:
    secret = os.environ.get("CRON_SECRET", "")
    given = request.headers.get("authorization", "")
    return bool(secret) and hmac.compare_digest(given.encode(), f"Bearer {secret}".encode())


def _deep_checks() -> dict:
    """TEMPORARY (Task 1 deploy smoke): can this host reach IMAP, SMTP and the DB? Booleans only."""
    import imaplib
    import smtplib
    out = {}
    user, pw = os.environ.get("MAIL_ADDRESS", ""), os.environ.get("MAIL_APP_PASSWORD", "")
    try:
        m = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=8)
        m.login(user, pw)
        m.logout()
        out["imap"] = True
    except Exception as e:
        out["imap"] = f"failed: {type(e).__name__}"
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=8) as s:
            s.login(user, pw)
        out["smtp"] = True
    except Exception as e:
        out["smtp"] = f"failed: {type(e).__name__}"
    try:
        from app import db
        with db.connect() as c:
            out["db"] = c.execute("select 1").fetchone()[0] == 1
    except Exception as e:
        out["db"] = f"failed: {type(e).__name__}"
    return out


@app.get("/health")
def health(request: Request, deep: int = 0):
    body = {"ok": True}
    if deep and _authorised(request):
        body["checks"] = _deep_checks()
    return body


@app.post("/api/tick")
def api_tick(request: Request):
    if not _authorised(request):
        return JSONResponse({"error": "unauthorised"}, status_code=401)
    return {"ok": True}
