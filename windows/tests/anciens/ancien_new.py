import os, tempfile, sys
os.environ["STOCK_SALIMATA_DIR"] = tempfile.mkdtemp()
from stock_db import *

db = Db()
db.add_product("P001", "Riz 25 kg", "Epicerie", 14500, 16500, 50, 10)
db.add_product("P004", "Savon", "Hygiene", 300, 450, 100, 20)

# --- TVA + remise en pourcentage
L = [{"code": "P001", "name": "Riz 25 kg", "qty": 2, "price": 16500}, {"code": "P004", "name": "Savon", "qty": 3, "price": 450}]
t = compute_totals(34350, 0, 10, 18)
print("totaux", t)
assert t["discount"] == 3435 and t["vat"] == round((34350-3435)*0.18) and t["total"] == t["net"] + t["vat"]
n = db.create_invoice("Mme Diallo", "77", L, 0, 10000, discount_pct=10, vat_rate=18)
h, lines = db.invoice(n); print(n, h["total"], h["vat"], h["discount"], h["rest"])
assert h["total"] == t["total"] and h["rest"] == h["total"] - 10000
assert db.stock("P001") == 48
# remise en montant sans TVA
n2 = db.create_invoice("M. Ndiaye", "76", [{"code": "P004", "name": "Savon", "qty": 5, "price": 450}], 250, 0)
h2, _ = db.invoice(n2); assert h2["total"] == 2000 and h2["vat"] == 0
# erreurs
for kw in [dict(discount_pct=120), dict(vat_rate=-1), dict(discount=999999)]:
    try: db.create_invoice("x", "", L, **kw); raise SystemExit("devrait échouer")
    except StockError as e: print("OK:", e)
# --- avoir
s_before = db.stock("P001")
cn = db.cancel_invoice(n, "Erreur de saisie")
print("avoir", cn, db.stock("P001"), db.invoice(n)[0]["status"], db.invoice(n)[0]["rest"])
assert db.stock("P001") == s_before + 2 and db.invoice(n)[0]["status"] == ANNULEE
for fn, args in [(db.cancel_invoice, (n,)), (db.pay_invoice, (n, 1))]:
    try: fn(*args); raise SystemExit("devrait échouer")
    except StockError as e: print("OK:", e)
st = db.stats(); print(st); assert st["sales_day"] == 2000   # l'annulée est exclue
pdf1 = invoice_pdf(db, n); pdf2 = invoice_pdf(db, n2); pdf3 = credit_pdf(db, cn); print(pdf1, pdf3)
# logo en base
from PIL import Image
_lg = os.path.join(os.environ["STOCK_SALIMATA_DIR"], "logo_test.png")
Image.new("RGB", (300, 200), (10, 110, 80)).save(_lg)
db.set_logo(import_logo(_lg)); assert db.logo()[:4] == b"\x89PNG"
pdf4 = invoice_pdf(db, n); print("pdf avec logo", pdf4.stat().st_size)
print(len(logo_thumbnail_b64(db.logo())) > 100)

print("TOUT OK")
