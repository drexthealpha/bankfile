"""The start program: who can sign in, and where the records of each kind of start are kept."""

import re

from bankfile import __main__ as start
from bankfile.store import Store
from bankfile.web import password_ok


def run(monkeypatch, capsys, *words, **settings):
    for name in ("BANKFILE_LEDGER", "BANKFILE_ASSET", "BANKFILE_PORT", "BANKFILE_DATA"):
        monkeypatch.delenv(name, raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(f"BANKFILE_{name}", str(value))
    monkeypatch.setattr(start.sys, "argv", ["bankfile", *words])
    start.main()
    return capsys.readouterr().out


def test_dollars_and_euros_have_the_same_people_and_passwords(tmp_path, monkeypatch, capsys):
    both = [Store((tmp_path / name).mkdir() or tmp_path / name / "bankfile.db") for name in ("USDC", "EURC")]
    start.first_users(both[0])
    start.first_users(both[1], beside=both[:1])
    said = capsys.readouterr().out
    assert said.count("shown once") == 1
    settings = {"DATA": tmp_path, "ASSET": "both"}
    said += run(monkeypatch, capsys, "password", "Ben", **settings)
    said += run(monkeypatch, capsys, "person", "Erin", "approver", **settings)
    words = dict(re.findall(r"^  (ana) +\w+ +(\S+)$", said, re.M)) | {
        "ben": re.search("for ben: (.+)", said)[1],
        "erin": re.search("erin .* password: (.+)", said)[1],
    }
    for store in both:
        for name, word in words.items():
            assert password_ok(word, store.one("SELECT password FROM users WHERE name=?", name)["password"])
    assert not (tmp_path / "bankfile.db").exists()


def test_practice_is_kept_apart_from_the_real_records(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(start, "HERE", tmp_path)
    run(monkeypatch, capsys, "person", "erin", "approver")
    run(monkeypatch, capsys, "person", "erin", "approver", LEDGER="practice")
    assert start.os.environ["BANKFILE_PORT"] != "4310"
    assert (tmp_path / "data/bankfile.db").exists() and (tmp_path / "data/practice/bankfile.db").exists()
