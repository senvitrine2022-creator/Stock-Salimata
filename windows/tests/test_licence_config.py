"""Licence (essai, clé), code PIN, migration de l'ancienne base, versions."""
import datetime as dt
import os
import sqlite3
import sys
import tempfile

os.environ.setdefault("STOCK_SALIMATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import licence  # noqa: E402
import securite  # noqa: E402
from stock_db import Db  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def sans_registre(monkeypatch):
    """Les tests ne lisent ni n'écrivent jamais le vrai registre Windows."""
    monkeypatch.setattr(licence, "_reg_get", lambda: None)
    monkeypatch.setattr(licence, "_reg_set", lambda v: None)


def test_cle_et_essai(tmp_path, monkeypatch):
    monkeypatch.setattr(licence, "SECRET", "secret-de-test")
    monkeypatch.setattr(licence, "FICHIER", tmp_path / "licence.json")
    m = licence.machine_code()
    assert len(m) == 14 and m.count("-") == 2
    cle = licence.make_key(m, "secret-de-test")
    assert licence.check_key(cle.lower().replace("-", " "), m)
    assert not licence.check_key(licence.make_key("AAAA-BBBB-CCCC", "secret-de-test"), m)
    st = licence.status(today=dt.date.today())
    assert st["state"] == "trial" and st["days_left"] == 7
    st = licence.status(today=dt.date.today() + dt.timedelta(days=8))
    assert st["state"] == "expired"
    assert not licence.activate("0000-0000-0000-0000")
    assert licence.activate(cle)
    assert licence.status()["state"] == "active"


def test_essai_part_de_la_premiere_facture(tmp_path, monkeypatch):
    monkeypatch.setattr(licence, "SECRET", "s")
    monkeypatch.setattr(licence, "FICHIER", tmp_path / "licence.json")
    db = Db(tmp_path / "l.db")
    db.add_product("A", "A", "", 1, 2, 10)
    db.create_invoice("X", "", [{"code": "A", "name": "A", "qty": 1, "price": 2}], date="2020-01-01")
    assert licence.status(db)["state"] == "expired"     # supprimer licence.json ne relance pas l'essai


def test_sans_secret_version_dev(monkeypatch):
    monkeypatch.setattr(licence, "SECRET", None)
    assert licence.status()["state"] == "dev"


def test_pin(tmp_path):
    db = Db(tmp_path / "p.db")
    pin = securite.Pin(db)
    assert pin.unlocked()
    pin.set("4321")
    pin.lock()
    assert not pin.unlocked() and not pin.check("1234") and pin.check("4321") and pin.unlocked()
    assert "4321" not in db.setting("pin_hash")
    assert "pin_hash" not in db.export_snapshot()["settings"]
    for bad in ("12", "abcd", "123456789"):
        try:
            pin.set(bad)
            raise AssertionError(bad)
        except ValueError:
            pass


def test_migration(tmp_path, monkeypatch):
    docs, app = tmp_path / "Documents", tmp_path / "Local"
    docs.mkdir()
    old = Db(docs / "stock.db")
    old.add_product("Z", "Zinc", "", 1, 2, 3)
    old.cx.close()
    (docs / "cloud.json").write_text("{}")
    monkeypatch.setattr(config, "DOCS_DIR", docs)
    monkeypatch.setattr(config, "APP_DIR", app)
    monkeypatch.setattr(config, "DB_FILE", app / "stock.db")
    assert config.migrate_old_location()
    assert (docs / "stock.db.ancien").exists() and (app / "cloud.json").exists()
    assert sqlite3.connect(app / "stock.db").execute("SELECT name FROM products").fetchone()[0] == "Zinc"
    assert not config.migrate_old_location()


def test_versions():
    assert config.version_tuple("v1.4.0") > config.version_tuple("1.3.9")
    assert config.version_tuple("1.10") > config.version_tuple("1.9.5")
