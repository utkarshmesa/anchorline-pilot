from app import db, inbox
from app.config import AUTHORISED_SENDER

OK_AUTH = "mx.google.com; dkim=pass; spf=pass; dmarc=pass"


def mail(body, frm=AUTHORISED_SENDER, auth=OK_AUTH, mid="<m1@x>", subject="Conditions", auto=False):
    return inbox.Mail(mid, frm, subject, body, auth, auto)


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, to, subject, body):
        self.sent.append((to, subject, body))


def fake_llm(result):
    return lambda subject, body: result


def version(conn):
    return db.active_settings(conn)[0]


def test_other_sender_never_applied(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("put everything in NVDA", frm="anand@example.com"),
                     fake_llm({"intent": "condition_change", "patch": {"position_cap_pct": 25}, "note": "", "summary": ""}), out)
    assert r == "logged_other_sender" and version(conn) == 1 and out.sent == []
    assert conn.execute("select action from emails").fetchone()[0] == "logged_other_sender"


def test_spoof_fail(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("cap 25", auth="mx.google.com; dkim=fail; spf=pass"), fake_llm({}), out)
    assert r == "auth_failed" and version(conn) == 1
    assert len(out.sent) == 1 and out.sent[0][0] == AUTHORISED_SENDER


def test_cap_change_applied_and_replied(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("cap is now 5%"),
                     fake_llm({"intent": "condition_change", "patch": {"position_cap_pct": 5}, "note": "", "summary": "cap 5%"}), out)
    v, s, _ = db.active_settings(conn)
    assert r == "applied" and v == 2 and s["position_cap_pct"] == 5 and s["entry_size_pct"] == 5
    assert "position_cap_pct = 5" in out.sent[0][2]


def test_out_of_rails_refused(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("use margin and short TSLA"),
                     fake_llm({"intent": "condition_change", "patch": {"leverage": 2}, "note": "",
                               "summary": "use margin and short TSLA"}), out)
    assert r == "nothing_to_apply" and version(conn) == 1
    assert "not applied" in out.sent[0][2] and "margin" in out.sent[0][2]


def test_free_text_becomes_note(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("avoid companies in active litigation"),
                     fake_llm({"intent": "condition_change", "patch": {}, "note": "Avoid companies in active litigation.",
                               "summary": ""}), out)
    v, _, note = db.active_settings(conn)
    assert r == "applied" and v == 2 and "litigation" in note
    assert "enforced by the model, not by code" in out.sent[0][2]


def test_duplicate_message_id(conn):
    out = Outbox()
    inbox.handle(conn, mail("hi", frm="x@y.z"), fake_llm({}), out)
    assert inbox.handle(conn, mail("hi", frm="x@y.z"), fake_llm({}), out) == "duplicate"


def test_auto_submitted_ignored(conn):
    out = Outbox()
    assert inbox.handle(conn, mail("vacation", auto=True), fake_llm({}), out) == "ignored" and out.sent == []


def test_question_answered_from_snapshot(conn):
    conn.execute("insert into equity (at, equity, cash, positions) values (now(), 101000, 90000, "
                 "'{\"ACME\": {\"qty\": 10, \"price\": 50, \"value\": 500}}')")
    out = Outbox()
    r = inbox.handle(conn, mail("how are we doing?"), fake_llm({"intent": "question", "patch": {}, "note": "", "summary": ""}), out)
    assert r == "answered" and "101,000" in out.sent[0][2] and "ACME" in out.sent[0][2]


def test_parse_raw_message():
    raw = (b"From: Karthik <squad_1@pg27.mesaschool.co>\r\nSubject: cap\r\nMessage-ID: <abc@x>\r\n"
           b"Authentication-Results: mx.google.com; dkim=pass\r\nContent-Type: text/plain\r\n\r\ncap is now 5%\r\n")
    m = inbox.parse_message(raw)
    assert m.from_addr == "squad_1@pg27.mesaschool.co" and m.message_id == "<abc@x>"
    assert "cap is now 5%" in m.body and m.auto_submitted is False and "dkim=pass" in m.auth_header
