"""v1.5 : journal d'audit chaîné, sauvegardes vérifiées / chiffrées, jetons Google protégés (DPAPI)."""
import json
import os
import sqlite3
import sys
import tempfile

os.environ.setdefault("STOCK_SALIMATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import cloud  # noqa: E402
import protection  # noqa: E402
import securite  # noqa: E402
import stock_db  # noqa: E402
from stock_db import Db, SORTIE, StockError  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(stock_db, "DOCS_DIR", tmp_path / "docs")
    d = Db(tmp_path / "s.db")
    d.add_product("RIZ", "Riz", "", 400, 500, 100)
    d.add_product("SAV", "Savon", "", 100, 150, 10)
    return d


def test_actions_sensibles_journalisees(db):
    db.update_product("RIZ", "Riz parfumé", "", 400, 450, None)
    db.add_movement(SORTIE, "RIZ", 3, 0, "", "casse")
    n = db.create_invoice("Awa", "", [{"code": "RIZ", "name": "Riz", "qty": 2, "price": 450}], paid=0)
    db.pay_invoice(n, 500)
    db.cancel_invoice(n, "erreur")
    db.delete_product("SAV")
    actions = [r["action"] for r in reversed(db.audit_rows())]
    assert actions == ["Produit modifié", "Sortie manuelle de stock", "Encaissement", "Facture annulée", "Produit supprimé"]
    assert db.verify_audit()[0]
    assert "audit" not in json.dumps(db.export_snapshot())


def test_journal_retouche_detectee(db):
    for i in range(5):
        db.audit("Test", str(i))
    assert db.verify_audit()[0]
    db.cx.execute("UPDATE audit SET detail='rien' WHERE id=3")
    db.cx.commit()
    ok, msg = db.verify_audit()
    assert not ok and "n° 3" in msg


def test_journal_tronque_ou_vide_detecte(db):
    for i in range(4):
        db.audit("Test", str(i))
    db.cx.execute("DELETE FROM audit WHERE id=4")
    db.cx.commit()
    ok, msg = db.verify_audit()
    assert not ok and "TRONQUÉ" in msg
    db.cx.execute("DELETE FROM audit")
    db.cx.commit()
    assert not db.verify_audit()[0]


def test_annulation_de_transaction_ne_fausse_pas_le_temoin(db):
    db.audit("A")
    db.cx.rollback()
    db.audit("B", commit=False)
    db.cx.rollback()
    assert db.verify_audit()[0]


def test_effacement_ne_vide_pas_le_journal(db):
    db.audit("Avant")
    db.reset()
    assert [r["action"] for r in db.audit_rows()][:2] == ["Toutes les données effacées", "Avant"]
    assert db.verify_audit()[0]


def test_sauvegarde_verifiee_et_restauration(db):
    pin = securite.Pin(db)
    pin.set("2468")
    b = db.backup()
    assert os.path.exists(b + ".sha256")
    assert db.check_backup(b) == (True, "2 produit(s), 0 facture(s)")
    db.add_product("THE", "Thé", "", 50, 75, 5)
    epoch = int(db.setting("epoch"))
    db.restore_backup(b)
    assert db.product("THE") is None and db.product("RIZ")
    assert pin.check("2468")                                    # PIN (local) conservé
    assert int(db.setting("epoch")) == epoch + 1                # les autres appareils repartiront de cette sauvegarde
    assert db.audit_rows()[0]["action"] == "Sauvegarde restaurée" and db.verify_audit()[0]
    with open(b, "r+b") as f:                                   # fichier modifié après coup
        f.seek(200)
        f.write(b"\x00\x01")
    assert db.check_backup(b)[0] is False


def test_fichier_qui_n_est_pas_une_sauvegarde(db, tmp_path):
    p = tmp_path / "faux.db"
    p.write_bytes(b"ceci n'est pas une base" * 50)
    with pytest.raises(StockError):
        db.check_backup(p)


def test_ancienne_sauvegarde_sans_empreinte(db, tmp_path):
    old = tmp_path / "ancienne.db"
    o = Db(old)
    o.add_product("X", "Xylo", "", 1, 2, 3)
    o.cx.close()
    assert db.check_backup(old)[0] is None
    db.restore_backup(old)
    assert db.product("X") and db.product("RIZ") is None


def test_sauvegarde_chiffree(db, tmp_path):
    f = tmp_path / "s.ssbk"
    db.export_encrypted(f, "motdepasse")
    raw = f.read_bytes()
    assert raw.startswith(b"SSBK1") and b"Savon" not in raw and b"SQLite" not in raw
    with pytest.raises(StockError):
        db.decrypt_backup(f, "mauvais", tmp_path / "x.db")
    bad = bytearray(raw)
    bad[-5] ^= 1
    (tmp_path / "m.ssbk").write_bytes(bytes(bad))
    with pytest.raises(StockError):
        db.decrypt_backup(tmp_path / "m.ssbk", "motdepasse", tmp_path / "y.db")
    out = db.decrypt_backup(f, "motdepasse", tmp_path / "ok.db")
    assert sqlite3.connect(out).execute("SELECT name FROM products WHERE code='SAV'").fetchone()[0] == "Savon"
    with pytest.raises(StockError):
        db.export_encrypted(tmp_path / "z.ssbk", "123")


def test_jetons_google(tmp_path, monkeypatch):
    monkeypatch.setattr(cloud, "CLOUD_FILE", tmp_path / "cloud.json")
    cloud.save_state({"refresh_token": "RT-secret", "access_token": "AT", "email": "a@b.sn"})
    raw = (tmp_path / "cloud.json").read_text()
    st = cloud.load_state()
    assert st["refresh_token"] == "RT-secret" and st["email"] == "a@b.sn"
    if protection.DISPONIBLE:                                   # Windows (compilation GitHub)
        assert "RT-secret" not in raw and "dpapi:" in raw
        (tmp_path / "cloud.json").write_text(json.dumps({"refresh_token": "ancien", "email": "x"}))
        assert cloud.load_state()["refresh_token"] == "ancien"
        assert "ancien" not in (tmp_path / "cloud.json").read_text()   # ancien fichier v1.4 chiffré automatiquement


@pytest.mark.skipif(not protection.DISPONIBLE, reason="DPAPI : Windows uniquement")
def test_dpapi_aller_retour():
    v = protection.protect("bonjour é")
    assert v.startswith("dpapi:") and protection.unprotect(v) == "bonjour é"
