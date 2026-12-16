from app import db, inbox
from app.config import AUTHORISED_SENDER

OK_AUTH = ("mx.google.com; dkim=pass header.i=@pg27.mesaschool.co header.s=google header.b=abc; "
           "spf=pass (google.com: domain of squad_1@pg27.mesaschool.co designates 1.2.3.4 as permitted sender) "
           "smtp.mailfrom=squad_1@pg27.mesaschool.co; dmarc=pass (p=NONE sp=NONE dis=NONE) header.from=pg27.mesaschool.co")


def mail(body, frm=AUTHORISED_SENDER, auth=OK_AUTH, mid="<m1@x>", subject="Conditions", auto=False):
    return inbox.Mail(mid, frm, subject, body, auth, auto)


class Outbox:
    def __init__(self):
        self.sent = []

    def __call__(self, to, subject, body):
        self.sent.append((to, subject, body))


def fake_llm(result):
    return lambda subject, body, current=None: result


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


def test_softfail_is_not_enough(conn):
    out = Outbox()
    soft = "mx.google.com; dkim=none; spf=softfail smtp.mailfrom=squad_1@pg27.mesaschool.co; dmarc=none"
    r = inbox.handle(conn, mail("cap 5", auth=soft), fake_llm({"intent": "condition_change", "patch": {}}), out)
    assert r == "auth_failed" and version(conn) == 1


def test_pass_for_another_domain_is_not_enough(conn):
    out = Outbox()
    other = "mx.google.com; dkim=pass header.i=@evil.example; spf=pass smtp.mailfrom=x@evil.example; dmarc=none"
    assert inbox.handle(conn, mail("cap 5", auth=other), fake_llm({}), out) == "auth_failed"


def test_forged_lower_auth_header_ignored():
    raw = (b"Authentication-Results: mx.google.com; spf=softfail smtp.mailfrom=squad_1@pg27.mesaschool.co; dmarc=none\r\n"
           b"From: squad_1@pg27.mesaschool.co\r\nSubject: x\r\nMessage-ID: <f@x>\r\n"
           b"Authentication-Results: mx.google.com; dmarc=pass header.from=pg27.mesaschool.co\r\n"
           b"Content-Type: text/plain\r\n\r\nset cap 25\r\n")
    m = inbox.parse_message(raw)
    assert "softfail" in m.auth_header and "dmarc=pass" not in m.auth_header


def test_refused_request_not_saved_as_note(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("use margin to double every position"),
                     fake_llm({"intent": "condition_change", "patch": {}, "note": "Use margin to double positions.",
                               "summary": "use margin"}), out)
    assert r == "nothing_to_apply" and version(conn) == 1
    assert "standing note" not in out.sent[0][2] and "not applied" in out.sent[0][2].lower()


# --- fetching: only the authorised sender, read or unread, never marking anything ---------------------------
from datetime import date


def raw(frm, mid, subject="cap", body="cap is now 5%"):
    return (f"From: Someone <{frm}>\r\nSubject: {subject}\r\nMessage-ID: {mid}\r\n"
            f"Authentication-Results: mx.google.com; dmarc=pass\r\nContent-Type: text/plain\r\n\r\n{body}\r\n").encode()


class FakeIMAP:
    def __init__(self, msgs):
        self.msgs = msgs              # uid(bytes) -> (from_addr, raw bytes)
        self.readonly = None
        self.stored = []
        self.searches = []

    def select(self, box, readonly=False):
        self.readonly = readonly
        return "OK", [b"1"]

    def uid(self, cmd, *args):
        if cmd == "search":
            self.searches.append(args)
            want = args[args.index("FROM") + 1].strip('"')
            return "OK", [b" ".join(u for u, (frm, _) in self.msgs.items() if frm == want)]
        if cmd == "fetch":
            u, what = args
            data = self.msgs[u][1]
            if "MESSAGE-ID" in what:
                data = next(l for l in data.split(b"\r\n") if l.startswith(b"Message-ID")) + b"\r\n\r\n"
            return "OK", [(b"x", data)]
        if cmd == "store":
            self.stored.append(args)
            return "OK", []


def test_fetch_finds_karthik_mail_even_when_already_read_and_skips_others():
    m = FakeIMAP({b"1": ("news@ken.com", raw("news@ken.com", "<n1@x>")),
                  b"2": (AUTHORISED_SENDER, raw(AUTHORISED_SENDER, "<k1@x>"))})
    got = inbox.fetch_from_sender(m, AUTHORISED_SENDER, date(2026, 12, 14), is_known=lambda mid: False)
    assert [g.message_id for g in got] == ["<k1@x>"]
    assert m.readonly is True and m.stored == []                  # the user's inbox is never changed
    assert "SINCE" in m.searches[0] and "14-Dec-2026" in m.searches[0]


def test_fetch_skips_mail_already_handled():
    m = FakeIMAP({b"2": (AUTHORISED_SENDER, raw(AUTHORISED_SENDER, "<k1@x>")),
                  b"3": (AUTHORISED_SENDER, raw(AUTHORISED_SENDER, "<k2@x>"))})
    got = inbox.fetch_from_sender(m, AUTHORISED_SENDER, date(2026, 12, 14), is_known=lambda mid: mid == "<k1@x>")
    assert [g.message_id for g in got] == ["<k2@x>"]


# --- the reader sees the settings now in force ----------------------------------------------------------------
def test_handler_passes_current_settings_to_the_reader(conn):
    seen = {}

    def llm(subject, body, current=None):
        seen["current"] = current
        return {"intent": "condition_change", "patch": {"excluded_tickers": ["TSLA", "NVDA"]}, "note": "", "summary": ""}
    inbox.handle(conn, mail("also avoid NVDA"), llm, Outbox())
    assert seen["current"]["position_cap_pct"] == 10 and "excluded_tickers" in seen["current"]


def test_close_all_also_pauses_buying(conn):
    out = Outbox()
    r = inbox.handle(conn, mail("sell everything"),
                     fake_llm({"intent": "condition_change", "patch": {"close_all_now": True}, "note": "", "summary": ""}), out)
    s = db.active_settings(conn)[1]
    assert r == "applied" and s["close_all_now"] is True and s["entries_paused"] is True
    assert "resume" in out.sent[0][2].lower()


def test_close_all_keeps_buying_if_karthik_says_so(conn):
    inbox.handle(conn, mail("sell everything but keep trading"),
                 fake_llm({"intent": "condition_change", "patch": {"close_all_now": True, "entries_paused": False},
                           "note": "", "summary": ""}), Outbox())
    assert db.active_settings(conn)[1]["entries_paused"] is False
