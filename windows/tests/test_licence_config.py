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
    monkeypatch.setattr(licence, "_reg_get", lambda name="debut": None)
    monkeypatch.setattr(licence, "_reg_set", lambda v, name="debut": None)


CLE_PRIVEE_TEST = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"   # vecteur de test RFC 8032
CLE_PUBLIQUE_TEST = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"


@pytest.fixture
def lic(tmp_path, monkeypatch):
    monkeypatch.setattr(licence, "PUBLIC_KEY", CLE_PUBLIQUE_TEST)
    monkeypatch.setattr(licence, "FICHIER", tmp_path / "licence.json")
    monkeypatch.delenv("STOCK_SALIMATA_DEV", raising=False)
    return licence


def test_cle_signee_et_essai(lic):
    m = lic.machine_code()
    assert len(m) == 14 and m.count("-") == 2
    cle = lic.make_key(m, CLE_PRIVEE_TEST)
    assert len(lic._clean(cle)) == 103
    assert lic.check_key(cle.lower().replace("-", " "), m)
    assert not lic.check_key(cle, "AAAA-BBBB-CCCC")                      # liée à l'ordinateur
    falsifiee = cle[:-3] + ("A" if cle[-3] != "A" else "B") + cle[-2:]
    assert not lic.check_key(falsifiee, m)                              # un caractère changé : refusée
    assert not lic.check_key("0000-0000-0000-0000", m)                  # ancienne clé inconnue : refusée
    st = lic.status(today=dt.date.today())
    assert st["state"] == "trial" and st["days_left"] == 7
    st = lic.status(today=dt.date.today() + dt.timedelta(days=8))
    assert st["state"] == "expired"
    assert not lic.activate("0000-0000-0000-0000")
    assert lic.activate(cle)
    assert lic.status()["state"] == "active"


def test_le_logiciel_ne_contient_pas_de_quoi_creer_une_cle():
    import pathlib
    src = pathlib.Path(licence.__file__).read_text(encoding="utf-8")
    assert "licence_secret" not in src.replace("licence_secret.py", "")
    prive = pathlib.Path("/home/claude/secrets/licence_privee.txt")
    if prive.exists():                                                   # contrôle local uniquement
        k = prive.read_text().strip()
        for f in pathlib.Path(licence.__file__).parent.rglob("*.py"):
            assert k not in f.read_text(encoding="utf-8", errors="ignore"), f
        assert licence.check_key(licence.make_key("E650-5523-59E1", k), "E650-5523-59E1")   # paire cohérente


def test_ancienne_cle_valable_seulement_pour_les_pc_deja_actives(lic):
    assert lic.check_key("0109-01F8-6260-0E68", "E650-5523-59E1")      # PC de Sen Vitrine (clé v1.4)
    assert not lic.check_key("0109-01F8-6260-0E68", "E650-5523-59E2")


def test_essai_part_de_la_premiere_facture(lic, tmp_path):
    db = Db(tmp_path / "l.db")
    db.add_product("A", "A", "", 1, 2, 10)
    db.create_invoice("X", "", [{"code": "A", "name": "A", "qty": 1, "price": 2}], date="2020-01-01")
    assert lic.status(db)["state"] == "expired"     # supprimer licence.json ne relance pas l'essai


def test_essai_garde_dans_la_base(lic, tmp_path):
    db = Db(tmp_path / "l.db")
    debut = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    lic.trial_start(db)
    db.set_setting("trial_start", debut)
    assert lic.status(db)["days_left"] == 2
    lic.FICHIER.unlink()                             # effacer licence.json + registre ne suffit plus
    assert lic.status(db)["days_left"] == 2
    assert "trial_start" not in db.export_snapshot()["settings"]


def test_recul_de_l_horloge(lic, tmp_path):
    db = Db(tmp_path / "h.db")
    auj = dt.date.today()
    assert lic.status(db, today=auj + dt.timedelta(days=9))["state"] == "expired"
    assert lic.status(db, today=auj)["state"] == "expired"           # remettre la date en arrière n'aide pas


def test_version_dev(monkeypatch):
    monkeypatch.setattr(licence, "PUBLIC_KEY", "")
    assert licence.status()["state"] == "dev"
    monkeypatch.setattr(licence, "PUBLIC_KEY", CLE_PUBLIQUE_TEST)
    monkeypatch.setattr(licence.sys, "frozen", True, raising=False)
    monkeypatch.setenv("STOCK_SALIMATA_DEV", "1")
    assert not licence.dev_mode()                    # jamais dans le .exe


def test_pin_blocage(tmp_path, monkeypatch):
    db = Db(tmp_path / "b.db")
    pin = securite.Pin(db)
    pin.set("2468")
    pin.lock()
    horloge = [1_000_000.0]
    monkeypatch.setattr(securite.time, "time", lambda: horloge[0])
    for _ in range(5):
        assert not pin.check("0000")
    with pytest.raises(securite.PinBloque) as e:
        pin.check("2468")                            # même le bon code est refusé pendant le blocage
    assert e.value.secondes == 60
    p2 = securite.Pin(Db(tmp_path / "b.db"))         # le blocage survit à un redémarrage
    with pytest.raises(securite.PinBloque):
        p2.check("2468")
    horloge[0] += 61
    for _ in range(5):
        assert not pin.check("1111")
    assert pin.locked_for() == 300                   # 2e série : 5 minutes
    horloge[0] += 301
    assert pin.check("2468") and pin.locked_for() == 0 and db.setting("pin_fails") == "0"
    actions = [r["action"] for r in db.audit_rows()]
    assert actions.count("PIN incorrect") == 10 and actions.count("PIN bloqué") == 2
    for faible in ("1234", "0000", "999999"):
        with pytest.raises(ValueError):
            pin.set(faible)


def test_pin_ancien_format(tmp_path):
    import hashlib
    db = Db(tmp_path / "a.db")
    db.set_setting("pin_hash", "abcd$" + hashlib.pbkdf2_hmac("sha256", b"4321", b"abcd", 100_000).hex())
    pin = securite.Pin(db)
    assert pin.check("4321") and db.setting("pin_hash").startswith("pbkdf2-200k$")
    pin.lock()
    assert pin.check("4321")


def test_pin(tmp_path):
    db = Db(tmp_path / "p.db")
    pin = securite.Pin(db)
    assert pin.unlocked()
    pin.set("4321")
    pin.lock()
    assert not pin.unlocked() and not pin.check("1357") and pin.check("4321") and pin.unlocked()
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
