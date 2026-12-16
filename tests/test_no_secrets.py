"""Scan every git-tracked file for things that look like real secrets."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "alpaca key": re.compile(r"\bPK[A-Z0-9]{16,}"),
    "anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    "google key": re.compile(r"AIza[0-9A-Za-z_-]{20,}"),
    "db url with password": re.compile(r"postgres(ql)?://[^\s:/*]+:[^\s@*]+@(?!localhost)"),
    "gmail app password": re.compile(r"(?i)password\s*[=:]\s*[\"']?[a-z]{4} ?[a-z]{4} ?[a-z]{4} ?[a-z]{4}\b"),
}


def tracked_files():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [ROOT / p for p in out.splitlines() if p and not p.endswith(("test_no_secrets.py", ".pdf"))]


def test_patterns_catch_examples():
    assert PATTERNS["alpaca key"].search("PKABCDEFGHIJKLMNOPQR")
    assert PATTERNS["db url with password"].search("postgresql://user:pw@ep-x.neon.tech/db")
    assert not PATTERNS["db url with password"].search("postgresql://postgres:test@localhost:54329/x")
    assert PATTERNS["gmail app password"].search("MAIL_APP_PASSWORD=abcd efgh ijkl mnop")
    assert not PATTERNS["gmail app password"].search("ones left over from earlier")
    assert not PATTERNS["db url with password"].search("`postgres://.*:.*@`")


def test_no_secrets_in_tracked_files():
    assert (ROOT / ".gitignore").read_text().splitlines()[0] == ".env"
    hits = []
    for f in tracked_files():
        try:
            text = f.read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        for name, rx in PATTERNS.items():
            if rx.search(text):
                hits.append(f"{f.relative_to(ROOT)}: {name}")
    assert hits == []
