"""Tests v1.4 : modes de paiement, crédits clients, unités, code-barres, fournisseurs, rapports, ticket, fusion."""
import os, sys, tempfile
os.environ["STOCK_SALIMATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from stock_db import *


@pytest.fixture
def db(tmp_path):
    d = Db(tmp_path / "t.db")
    d.add_product("RIZ", "Riz brisé", "Épicerie", 450, 500, 0, 10, unit="kg", buy_unit="sac", buy_factor=50, barcode="6001234")
    d.add_product("SAV", "Savon", "Hygiène", 300, 450, 100, 5)
    return d


def test_unites_et_conversion(db):
    p = db.product("RIZ")
    q, pr = Db.convert_purchase(p, 2, 22500, True)
    assert (q, pr) == (100, 450)
    db.add_movement(ENTREE, "RIZ", q, pr, "BL-1", supplier="Grossiste Ndiaye", paid=20000, pay_mode="Wave")
    assert db.stock("RIZ") == 100
    with pytest.raises(StockError):
        db.add_product("X", "X", buy_factor=0)


def test_code_barres(db):
    assert db.find_scan("6001234")["code"] == "RIZ"
    assert db.find_scan("sav")["code"] == "SAV"
    assert db.find_scan("inconnu") is None
    with pytest.raises(StockError):
        db.add_product("Y", "Y", barcode="6001234")
    assert db.products("6001234")[0]["code"] == "RIZ"


def test_credit_client_et_reglement(db):
    L = [{"code": "SAV", "name": "Savon", "qty": 4, "price": 450}]
    a = db.create_invoice("Awa Fall", "77 111 22 33", L, 0, 0)
    b = db.create_invoice("awa fall", "+221 771112233", L, 0, 800, pay_mode="Wave")
    assert db.invoice(a)[0]["pay_mode"] == CREDIT and db.invoice(b)[0]["pay_mode"] == "Wave"
    cl = db.clients()
    assert len(cl) == 1 and cl[0]["rest"] == 1800 + 1000 and cl[0]["invoices"] == 2
    done = db.pay_client(cl[0]["key"], 2000, "Orange Money")
    assert done == [(a, 1800), (b, 200)]
    assert db.invoice(b)[0]["rest"] == 800
    with pytest.raises(StockError):
        db.pay_client(cl[0]["key"], 5000)
    rep = db.report(today(), today())
    assert rep["modes"]["Orange Money"] == 2000 and rep["modes"]["Wave"] == 800
    assert rep["cashed"] == 2800 and rep["debts_now"] == 800
    assert rep["cost"] == 8 * 300 and rep["margin"] == 8 * 450 - 8 * 300
    assert wa_link("77 111 22 33", "Bonjour").startswith("https://wa.me/221771112233?text=")


def test_fournisseurs(db):
    db.add_movement(ENTREE, "SAV", 10, 300, supplier="Sotiba", paid=1000)
    db.add_movement(ENTREE, "SAV", 10, 300, supplier="sotiba ")
    s = db.suppliers()[0]
    assert s["purchases"] == 6000 and s["rest"] == 2000
    db.pay_supplier("Sotiba", 1500, "Wave")
    assert db.suppliers()[0]["rest"] == 500
    with pytest.raises(StockError):
        db.pay_supplier("Sotiba", 600)
    assert len(db.supplier_history("SOTIBA")) == 3
    assert db.stats()["supplier_debt"] == 500


def test_ticket_et_rapport_excel(db, tmp_path):
    n = db.create_invoice("Client", "", [{"code": "SAV", "name": "Savon de Marseille très parfumé", "qty": 2, "price": 450}], 0, 900)
    for w in (58, 80):
        f = ticket_pdf(db, n, tmp_path / f"t{w}.pdf", w)
        assert f.stat().st_size > 500
    x = report_xlsx(db, db.report("2000-01-01", "2999-12-31"), tmp_path / "r.xlsx")
    from openpyxl import load_workbook
    wb = load_workbook(x)
    assert wb.sheetnames == ["Synthèse", "Ventes par jour", "Top produits", "Factures", "Achats"]


def test_fusion_v14_et_pwa(db, tmp_path):
    db.add_movement(ENTREE, "SAV", 5, 300, supplier="Sotiba", paid=0)
    db.pay_supplier("Sotiba", 500)
    n = db.create_invoice("Awa", "770000000", [{"code": "SAV", "name": "Savon", "qty": 1, "price": 450}], 0, 0)
    db.pay_invoice(n, 200, "Wave")
    snap = db.export_snapshot()
    other = Db(tmp_path / "o.db")
    st = other.merge_snapshot(snap)
    assert st["supplier_payments"] == 1
    assert other.product("RIZ")["barcode"] == "6001234" and other.product("RIZ")["buy_factor"] == 50
    assert other.suppliers()[0]["rest"] == 1000
    assert other.payments(n)[0]["mode"] == "Wave"
    # instantané PWA (sans les champs v1.4) plus récent : les champs locaux sont conservés
    pwa = db.export_snapshot()
    for p in pwa["products"]:
        for k in PRODUCT_EXTRA:
            p.pop(k, None)
        p["updated_at"] = "2999-01-01T00:00:00"
        p["name"] = p["name"] + " (PWA)"
    pwa.pop("supplier_payments")
    other.merge_snapshot(pwa)
    r = other.product("RIZ")
    assert r["name"].endswith("(PWA)") and r["unit"] == "kg" and r["barcode"] == "6001234"
