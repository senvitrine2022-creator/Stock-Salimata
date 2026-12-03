import os, sys, tempfile, json, sqlite3
tmp = tempfile.mkdtemp()
os.environ["STOCK_SALIMATA_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stock_db import *

def mk(name): return Db(os.path.join(tmp, name))
def sync(a, b):
    """simule : a envoie, b fusionne, puis b renvoie et a fusionne"""
    sb = a.export_snapshot(); b.merge_snapshot(sb)
    sa = b.export_snapshot(); a.merge_snapshot(sa)

A, B = mk("a.db"), mk("b.db")
A.add_product("P001", "Riz", "Epicerie", 100, 150, 50, 10)
A.add_product("P002", "Sucre", "Epicerie", 50, 80, 20, 5)
sync(A, B)
assert B.stock("P001") == 50 and len(B.products()) == 2
print("1. copie initiale OK")

# travail hors ligne sur les deux appareils
LA = [{"code": "P001", "name": "Riz", "qty": 2, "price": 150}]
LB = [{"code": "P001", "name": "Riz", "qty": 3, "price": 150}, {"code": "P002", "name": "Sucre", "qty": 1, "price": 80}]
na = A.create_invoice("Cli A", "1", LA, 0, 100, vat_rate=18)
nb = B.create_invoice("Cli B", "2", LB, 0, 0)
assert na == nb == "FAC-0001", (na, nb)
A.add_movement(ENTREE, "P002", 10, 0, "BL-1", "livraison")
B.update_product("P001", "Riz parfumé", "Epicerie", 100, 160, 10)
sync(A, B)
for d in (A, B):
    invs = {i["number"]: i for i in d.invoices()}
    print(sorted(invs), "stock P001", d.stock("P001"), "P002", d.stock("P002"), d.product("P001")["name"], d.setting("next_number"))
assert A.stock("P001") == B.stock("P001") == 45 and A.stock("P002") == B.stock("P002") == 29
assert sorted(i["number"] for i in A.invoices()) == sorted(i["number"] for i in B.invoices())
assert len(A.invoices()) == 2 and any(n.endswith("-B") for n in (i["number"] for i in A.invoices()))
assert A.product("P001")["name"] == "Riz parfumé" == B.product("P001")["name"]
assert int(A.setting("next_number")) == 2 == int(B.setting("next_number")) or int(A.setting("next_number")) >= 2
# références des mouvements cohérentes avec les factures
refs = sorted(m["ref"] for m in A.movements() if m["type"] == SORTIE)
print("refs", refs)
assert sorted(refs) == sorted(m["ref"] for m in B.movements() if m["type"] == SORTIE)
print("2. facturation hors ligne des deux côtés + doublon de numéro OK")

# paiements concurrents sur la même facture
num_inv = [i for i in A.invoices() if i["client"] == "Cli A"][0]["number"]
num_inv_b = [i for i in B.invoices() if i["client"] == "Cli A"][0]["number"]
rest0 = A.invoice(num_inv)[0]["rest"]
A.pay_invoice(num_inv, 100); B.pay_invoice(num_inv_b, 50)
sync(A, B)
ra, rb = A.invoice(num_inv)[0], B.invoice(num_inv_b)[0]
print("payé", ra["paid"], rb["paid"], "reste", ra["rest"])
assert ra["paid"] == rb["paid"] == 100 + 150 and abs(ra["rest"] - (rest0 - 150)) < 1e-6
print("3. paiements simultanés additionnés OK")

# annulation sur A, encaissement sur B
inv_b_num = [i for i in A.invoices() if i["client"] == "Cli B"][0]["number"]
inv_b_num_B = [i for i in B.invoices() if i["client"] == "Cli B"][0]["number"]
s_before = A.stock("P001")
cn = A.cancel_invoice(inv_b_num, "erreur")
sync(A, B)
assert B.invoice(inv_b_num_B)[0]["status"] == ANNULEE and A.stock("P001") == B.stock("P001") == s_before + 3
assert B.stats()["unpaid"] == A.stats()["unpaid"]
print("4. annulation par avoir propagée OK", cn)

# même facture annulée sur les deux appareils
x = A.create_invoice("Cli C", "", [{"code": "P002", "name": "Sucre", "qty": 1, "price": 80}], 0, 0)
sync(A, B)
xb = [i for i in B.invoices() if i["client"] == "Cli C"][0]["number"]
A.cancel_invoice(x, "a"); B.cancel_invoice(xb, "b")
sync(A, B)
assert A.stock("P002") == B.stock("P002") and len(A.credit_notes()) == len(B.credit_notes())
c = [i for i in A.invoices() if i["client"] == "Cli C"][0]
print("annulée 2 fois ->", len(A.credit_notes()), "avoirs, stock", A.stock("P002"), c["status"])
n_cn_for_c = [n for n in A.credit_notes() if n["invoice_uid"] == c["uid"]]
assert len(n_cn_for_c) == 1
print("5. double annulation dédoublonnée OK")

# suppression d'un produit sur A
A.add_product("P099", "Test", "", 1, 2, 0, None); sync(A, B)
assert B.product("P099")
A.delete_product("P099"); sync(A, B)
assert not B.product("P099") and not A.product("P099")
print("6. suppression de produit propagée OK")

# remise à zéro sur A -> B repart de zéro
A.reset(); sync(A, B)
assert len(B.products()) == 0 and len(B.invoices()) == 0 and B.setting("next_number") == "1", (len(B.products()), B.setting("next_number"))
A.add_product("N1", "Neuf", "", 1, 2, 5, None); sync(A, B)
assert B.stock("N1") == 5
print("7. effacement total propagé OK")

# nouvel appareil vide
C = mk("c.db"); C.merge_snapshot(A.export_snapshot())
assert C.stock("N1") == 5 and C.logo() == A.logo()
# logo + paramètres : dernier modifié gagne
A.set_setting("shop", "Boutique X"); sync(A, C); assert C.setting("shop") == "Boutique X"
C.set_setting("shop", "Boutique Y"); sync(C, A); assert A.setting("shop") == "Boutique Y"
# fusion répétée = sans effet
before = json.dumps(C.export_snapshot()["movements"], sort_keys=True)
st = C.merge_snapshot(A.export_snapshot()); assert not any(st[k] for k in ("movements", "invoices", "payments", "credit_notes")); 
assert before == json.dumps(C.export_snapshot()["movements"], sort_keys=True)
print("8. nouvel appareil, réglages, idempotence OK")

# migration d'une ancienne base (sans uid)
old = os.path.join(tmp, "old.db")
cx = sqlite3.connect(old)
cx.executescript("""CREATE TABLE products(code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT DEFAULT '', buy REAL DEFAULT 0, sell REAL DEFAULT 0, threshold REAL);
CREATE TABLE movements(id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, type TEXT, code TEXT, qty REAL, price REAL, ref TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE invoices(number TEXT PRIMARY KEY, date TEXT, client TEXT, phone TEXT, subtotal REAL, discount REAL, paid REAL);
CREATE TABLE invoice_lines(id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT, code TEXT, name TEXT, qty REAL, price REAL);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
INSERT INTO products VALUES('P1','Riz','',1,2,NULL);
INSERT INTO movements(date,type,code,qty,price,ref) VALUES('2026-01-01','Entrée','P1',10,1,'Stock initial');
INSERT INTO movements(date,type,code,qty,price,ref) VALUES('2026-01-02','Sortie','P1',2,2,'FAC-0001');
INSERT INTO invoices VALUES('FAC-0001','2026-01-02','Ali','7',4,0,4);
INSERT INTO invoice_lines(number,code,name,qty,price) VALUES('FAC-0001','P1','Riz',2,2);
INSERT INTO settings VALUES('next_number','2');""")
cx.commit(); cx.close()
import shutil; shutil.copy(old, os.path.join(tmp, "old2.db"))
O1, O2 = Db(old), Db(os.path.join(tmp, "old2.db"))
assert O1.stock("P1") == 8 and O1.invoice("FAC-0001")[0]["paid"] == 4
st = O2.merge_snapshot(O1.export_snapshot())
print("migration: ", st)
assert st["movements"] == 0 and st["invoices"] == 0 and O2.stock("P1") == 8     # mêmes identifiants : pas de doublon
print("9. migration d'une ancienne base + copies identiques sans doublon OK")
print("TOUS LES TESTS DE FUSION OK")
