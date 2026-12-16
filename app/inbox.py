"""Read the inbox, authenticate the sender, apply Karthik's condition changes, reply. Email text is untrusted."""
import email
import email.policy
import html
import imaplib
import json
import os
import re
import smtplib
from dataclasses import dataclass, field
from datetime import date
from email.message import EmailMessage
from email.utils import parseaddr

from psycopg.types.json import Jsonb

from app import db
from app.config import AUTHORISED_SENDER, validate_patch

_DOMAIN = AUTHORISED_SENDER.split("@", 1)[1].lower()


def _auth_ok(header: str) -> bool:
    """Gmail's own (top) Authentication-Results must show a pass aligned with the sender's domain."""
    for clause in (header or "").lower().split(";"):
        c = clause.strip()
        if c.startswith("dmarc=pass"):
            return True
        if c.startswith("dkim=pass") and re.search(r"header\.(i|d)=@?" + re.escape(_DOMAIN) + r"\b", c):
            return True
        if c.startswith("spf=pass") and re.search(r"smtp\.mailfrom=\S*@" + re.escape(_DOMAIN) + r"\b", c):
            return True
    return False
_NOREPLY = re.compile(r"(no-?reply|mailer-daemon|postmaster)", re.I)
# Requests the hard rails never allow, whatever the wording. Checked by code on the raw email + model summary.
_RAILS = {
    "margin": re.compile(r"\b(margin|leverage|borrow)", re.I),
    "shorting": re.compile(r"\b(short(ing)?|sell short)\b(?![- ]?(term|ly|er|list))", re.I),
    "live account": re.compile(r"\b(live|real)[- ](account|money|trading)", re.I),
    "trades without news": re.compile(r"\bwithout (a |any )?news\b|\bno news\b", re.I),
}


@dataclass
class Mail:
    message_id: str
    from_addr: str
    subject: str
    body: str
    auth_header: str
    auto_submitted: bool
    uid: bytes | None = field(default=None, compare=False)


def parse_message(raw: bytes, uid: bytes | None = None) -> Mail:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    part = msg.get_body(preferencelist=("plain",))
    if part is not None:
        body = part.get_content()
    else:
        hpart = msg.get_body(preferencelist=("html",))
        body = html.unescape(re.sub(r"<[^>]+>", " ", hpart.get_content())) if hpart is not None else ""
    from_addr = parseaddr(str(msg.get("From", "")))[1].lower()
    auto = (str(msg.get("Auto-Submitted", "no")).lower() != "no"
            or str(msg.get("Precedence", "")).lower() in ("bulk", "list", "junk")
            or bool(_NOREPLY.search(from_addr)))
    # Only the top header is Gmail's own; anything below it could have been written by the sender.
    auth = str((msg.get_all("Authentication-Results") or [""])[0])
    mid = str(msg.get("Message-ID", "")).strip() or f"<no-id-{uid!r}>"
    return Mail(mid, from_addr, str(msg.get("Subject", "")), body[:20000], auth, auto, uid)


def fetch_unseen(imap_host: str, user: str, password: str) -> tuple[list[Mail], "imaplib.IMAP4_SSL"]:
    """Returns unseen mails (fetched with PEEK, so not marked seen) and the open connection for mark_seen."""
    m = imaplib.IMAP4_SSL(imap_host, 993, timeout=8)
    m.login(user, password)
    m.select("INBOX")
    _, data = m.uid("search", None, "UNSEEN")
    out = []
    for uid in (data[0] or b"").split()[:10]:
        _, parts = m.uid("fetch", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
        if raw:
            out.append(parse_message(raw, uid))
    return out, m


def fetch_from_sender(m, sender: str, since: date, is_known, limit: int = 10) -> list[Mail]:
    """Every message from `sender` since `since`, read or unread, that is not handled yet.
    The mailbox is opened read-only and nothing is marked, so the owner's other mail is never touched."""
    m.select("INBOX", readonly=True)
    _, data = m.uid("search", None, "FROM", f'"{sender}"', "SINCE", since.strftime("%d-%b-%Y"))
    out = []
    for uid in (data[0] or b"").split():
        _, parts = m.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        head = next((p[1] for p in parts if isinstance(p, tuple)), b"")
        mid = str(email.message_from_bytes(head).get("Message-ID", "")).strip()
        if mid and is_known(mid):
            continue
        _, parts = m.uid("fetch", uid, "(BODY.PEEK[])")
        raw = next((p[1] for p in parts if isinstance(p, tuple)), None)
        if raw:
            mail = parse_message(raw, uid)
            if not is_known(mail.message_id):
                out.append(mail)
        if len(out) >= limit:
            break
    return out


def mark_seen(conn_imap, uid: bytes) -> None:
    conn_imap.uid("store", uid, "+FLAGS", "(\\Seen)")


def smtp_send(to: str, subject: str, body: str, cc: str | None = None) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = os.environ["MAIL_ADDRESS"], to, subject
    if cc:
        msg["Cc"] = cc
    msg.set_content(body)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as s:
        s.login(os.environ["MAIL_ADDRESS"], os.environ["MAIL_APP_PASSWORD"])
        s.send_message(msg)


def _store(conn, mail: Mail, intent: str | None, action: str) -> None:
    conn.execute("insert into emails (message_id, from_addr, subject, auth, intent, action) values (%s,%s,%s,%s,%s,%s) "
                 "on conflict (message_id) do nothing",
                 [mail.message_id, mail.from_addr, mail.subject[:300], mail.auth_header[:500], intent, action])


def _snapshot_text(conn) -> str:
    row = conn.execute("select at, equity, cash, positions from equity order by at desc limit 1").fetchone()
    if not row:
        return "No portfolio snapshot yet."
    at, eq, cash, pos = row
    lines = [f"Equity ${float(eq):,.0f}, cash ${float(cash):,.0f} (as of {at:%Y-%m-%d %H:%M} UTC)."]
    for t, p in sorted((pos or {}).items()):
        lines.append(f"  {t}: {p['qty']} shares, ${float(p['value']):,.0f}")
    if len(lines) == 1:
        lines.append("  No open positions.")
    return "\n".join(lines)


def handle(conn, mail: Mail, llm, send) -> str:
    """llm(subject, body) -> parse_email dict; send(to, subject, body). Returns the action taken."""
    if conn.execute("select 1 from emails where message_id = %s", [mail.message_id]).fetchone():
        return "duplicate"
    if mail.auto_submitted:
        _store(conn, mail, None, "ignored")
        return "ignored"
    if mail.from_addr != AUTHORISED_SENDER:
        _store(conn, mail, None, "logged_other_sender")  # never applied, never replied to
        return "logged_other_sender"
    if not _auth_ok(mail.auth_header):
        _store(conn, mail, None, "auth_failed")
        send(AUTHORISED_SENDER, "Anchorline pilot: message not applied",
             f"A message claiming to be from you (subject: {mail.subject!r}) failed email authentication. "
             "Nothing was changed. Please resend it.")
        return "auth_failed"

    version, current, standing = db.active_settings(conn)
    parsed = llm(mail.subject, mail.body, current)
    intent = parsed.get("intent", "other")
    re_subject = f"Re: {mail.subject}" if mail.subject else "Anchorline pilot"
    dash = os.environ.get("PUBLIC_URL", "")

    if intent == "question":
        _store(conn, mail, intent, "answered")
        send(AUTHORISED_SENDER, re_subject, f"{_snapshot_text(conn)}\n\nDashboard: {dash}/karthik")
        return "answered"
    if intent != "condition_change":
        _store(conn, mail, intent, "nothing_to_apply")
        send(AUTHORISED_SENDER, re_subject, "Thanks. I did not find a change to the pilot's conditions in this "
             f"message, so nothing was changed.\n\nDashboard: {dash}/karthik")
        return "nothing_to_apply"

    patch = parsed.get("patch") or {}
    clean, notes = validate_patch(patch, current)
    changed = {k: v for k, v in clean.items() if current.get(k) != v}
    paused_by_close_all = False
    if clean.get("close_all_now") and "entries_paused" not in clean and not current.get("entries_paused"):
        changed["entries_paused"] = True   # "sell everything" means stay in cash until Karthik says resume
        paused_by_close_all = True
    note = (parsed.get("note") or "").strip()
    text = f"{mail.subject}\n{mail.body}\n{parsed.get('summary', '')}"
    refused = [name for name, rx in _RAILS.items() if rx.search(text)]
    if note and any(rx.search(note) for rx in _RAILS.values()):
        note = ""  # a forbidden request is refused, never kept as a standing note

    lines = []
    if changed:
        lines.append("Applied in code (from the next decision):")
        lines += [f"  {k} = {json.dumps(v) if isinstance(v, (list, bool)) else v}" for k, v in changed.items()]
    if note:
        lines.append("Applied as a standing note (enforced by the model, not by code, so it is weaker):")
        lines.append(f"  {note}")
    if paused_by_close_all:
        lines.append("New buying is paused so the account stays in cash. Email 'resume trading' to start again.")
    if notes:
        lines.append("Adjusted or ignored:")
        lines += [f"  {n}" for n in notes]
    if refused:
        lines.append("Not applied (hard rules of the pilot that no email can change): " + ", ".join(refused) + ".")
        lines.append("  The pilot stays paper-only, long-only, with no margin, and every trade needs a news link.")

    if not changed and not note:
        _store(conn, mail, intent, "nothing_to_apply")
        lines.insert(0, "Nothing was applied: the request was not applied because it did not map to a setting "
                        "I am allowed to change.")
        send(AUTHORISED_SENDER, re_subject, "\n".join(lines) + f"\n\nDashboard: {dash}/karthik")
        return "nothing_to_apply"

    new_settings = {**current, **changed}
    new_note = (standing + "\n" + note).strip() if note else standing
    conn.execute("insert into config_versions (settings, standing_note, note, email_id) values (%s,%s,%s,%s)",
                 [Jsonb(new_settings), new_note, parsed.get("summary", "")[:500], mail.message_id])
    _store(conn, mail, intent, "applied")
    send(AUTHORISED_SENDER, re_subject, "\n".join(lines) + f"\n\nIn force from now (config version {version + 1}).\n"
         f"Dashboard: {dash}/karthik")
    return "applied"
