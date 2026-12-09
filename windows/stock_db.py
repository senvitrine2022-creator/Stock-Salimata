"""Couche données de StockSalimata (SQLite) - sans interface graphique.

Chaque ligne créée porte un identifiant unique (uid) et une date de modification : c'est ce qui permet de
fusionner sans perte les données de plusieurs appareils (synchronisation facultative via le compte Google)."""
import base64
import gzip
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import uuid
import datetime as dt
from pathlib import Path

import config

ENTREE = "Entrée"
SORTIE = "Sortie"
VALIDEE = "VALIDÉE"
ANNULEE = "ANNULÉE"
SNAP_FORMAT = "stock-salimata-snapshot"
DATA_DIR = config.APP_DIR          # base de données (dossier local, hors OneDrive)
DOCS_DIR = config.DOCS_DIR         # factures PDF, sauvegardes, rapports (dans Documents)
OLD_LOGO = DOCS_DIR / "logo.png"   # ancien emplacement du logo (migré dans la base au démarrage)
MODES = ["Espèces", "Wave", "Orange Money", "Free Money", "Carte bancaire", "Chèque", "Virement", "Autre"]
CREDIT = "Crédit"
EPOCH0 = "1970-01-01T00:00:00.000000Z"
LOCAL_ONLY = {"device_id", "pin_hash", "licence_key", "last_update_check", "ticket_width", "ticket_print", "after_invoice",
              "trial_start", "last_seen", "pin_fails", "pin_lock_until"}  # jamais synchronisés
COUNTERS = {"next_number": "prefix", "next_credit": "credit_prefix"}


class StockError(Exception):
    """Erreur métier affichable à l'utilisateur."""


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def new_uid():
    return uuid.uuid4().hex


def legacy_uid(*parts):
    """Identifiant déterministe pour les lignes créées avant la synchronisation : deux copies d'une même base
    donnent les mêmes identifiants, donc aucun doublon à la fusion."""
    return "L-" + hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]


def today():
    return dt.date.today().isoformat()


def num(s, nom="valeur"):
    """Convertit un texte saisi (virgule, espaces) en nombre."""
    if s is None:
        return 0.0
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip().replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", ".")
    if s == "":
        return 0.0
    try:
        return float(s)
    except ValueError:
        raise StockError(f"« {nom} » doit être un nombre.")


def rnd(x):
    """Arrondi commercial à l'unité (0,5 arrondi vers le haut)."""
    return float(math.floor(x + 0.5))


def compute_totals(subtotal, discount=0.0, discount_pct=0.0, vat_rate=0.0):
    """Calcule remise, total hors taxe, TVA et total à payer (TTC)."""
    if discount_pct:
        discount = rnd(subtotal * discount_pct / 100)
    discount = min(max(discount, 0.0), subtotal)
    net = subtotal - discount
    vat = rnd(net * vat_rate / 100) if vat_rate and vat_rate > 0 else 0.0
    return {"discount": discount, "net": net, "vat": vat, "total": net + vat}


SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  code TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT DEFAULT '',
  buy REAL DEFAULT 0, sell REAL DEFAULT 0, threshold REAL);
CREATE TABLE IF NOT EXISTS movements(
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, type TEXT, code TEXT,
  qty REAL, price REAL, ref TEXT DEFAULT '', note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS invoices(
  number TEXT PRIMARY KEY, date TEXT, client TEXT, phone TEXT,
  subtotal REAL, discount REAL, paid REAL);
CREATE TABLE IF NOT EXISTS invoice_lines(
  id INTEGER PRIMARY KEY AUTOINCREMENT, number TEXT, code TEXT, name TEXT, qty REAL, price REAL);
CREATE TABLE IF NOT EXISTS credit_notes(
  number TEXT PRIMARY KEY, date TEXT, invoice_number TEXT, amount REAL, refunded REAL, reason TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS payments(
  uid TEXT PRIMARY KEY, invoice_uid TEXT, number TEXT, amount REAL, date TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS deleted(
  kind TEXT, key TEXT, deleted_at TEXT, PRIMARY KEY(kind, key));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS supplier_payments(
  uid TEXT PRIMARY KEY, supplier TEXT, amount REAL, date TEXT, mode TEXT DEFAULT '', note TEXT DEFAULT '', updated_at TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, device TEXT, action TEXT, detail TEXT DEFAULT '', prev TEXT, hash TEXT);
"""
AUDIT_GENESIS = "0" * 64
BACKUP_MAGIC = b"SSBK1"   # sauvegarde chiffrée : MAGIC + sel(16) + nonce(12) + AES-256-GCM(gzip(base SQLite))
MIGRATIONS = [("invoices", "discount_pct", "REAL DEFAULT 0"), ("invoices", "vat_rate", "REAL DEFAULT 0"),
              ("invoices", "vat", "REAL DEFAULT 0"), ("invoices", "status", f"TEXT DEFAULT '{VALIDEE}'"),
              ("invoices", "credit_number", "TEXT"), ("invoices", "cancelled_date", "TEXT"),
              ("invoices", "uid", "TEXT"), ("invoices", "updated_at", "TEXT"),
              ("products", "updated_at", "TEXT"),
              ("movements", "uid", "TEXT"), ("movements", "ref_uid", "TEXT"), ("movements", "updated_at", "TEXT"),
              ("credit_notes", "uid", "TEXT"), ("credit_notes", "invoice_uid", "TEXT"), ("credit_notes", "updated_at", "TEXT"),
              ("settings", "updated_at", "TEXT"),
              # v1.4 : unités, code-barres, modes de paiement, achats fournisseurs
              ("products", "unit", "TEXT DEFAULT ''"), ("products", "buy_unit", "TEXT DEFAULT ''"),
              ("products", "buy_factor", "REAL DEFAULT 1"), ("products", "barcode", "TEXT DEFAULT ''"),
              ("invoices", "pay_mode", "TEXT DEFAULT ''"), ("payments", "mode", "TEXT DEFAULT ''"),
              ("movements", "supplier", "TEXT DEFAULT ''"), ("movements", "paid", "REAL"), ("movements", "pay_mode", "TEXT DEFAULT ''")]
PRODUCT_EXTRA = ("unit", "buy_unit", "buy_factor", "barcode")   # champs v1.4 (absents des instantanés plus anciens / PWA)
DEFAULTS = {
    "shop": "Boutique Salimata", "address": "Votre adresse, Ville", "phone": "77 000 00 00",
    "currency": "FCFA", "prefix": "FAC-", "next_number": "1", "threshold": "5",
    "footer": "Merci de votre confiance !", "vat_rate": "0", "credit_prefix": "AV-", "next_credit": "1",
    "logo_b64": "", "epoch": "0",
}
INV_SQL = """SELECT i.*, COALESCE((SELECT SUM(p.amount) FROM payments p WHERE p.invoice_uid=i.uid),0) AS pay_extra
             FROM invoices i"""


class _Cx(sqlite3.Connection):
    """Connexion qui met à jour le témoin du journal d'audit seulement quand la transaction est validée."""
    on_commit = None

    def commit(self):
        super().commit()
        if self.on_commit:
            self.on_commit()

    def rollback(self):
        super().rollback()
        self.pending_anchor = None


class Db:
    def __init__(self, path=None):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.path = Path(path) if path else config.DB_FILE
        self.cx = sqlite3.connect(self.path, timeout=30, factory=_Cx)
        self.cx.row_factory = sqlite3.Row
        self.cx.pending_anchor = None
        self.cx.on_commit = self._flush_anchor
        self._prepare()
        self.device_id()
        if not self.setting("logo_b64") and OLD_LOGO.exists():  # migration de l'ancien logo (fichier)
            try:
                self.set_setting("logo_b64", base64.b64encode(OLD_LOGO.read_bytes()).decode())
            except OSError:
                pass

    def _prepare(self):
        """Crée les tables manquantes et applique les migrations (aussi après la restauration d'une sauvegarde)."""
        self.cx.executescript(SCHEMA)
        for table, col, decl in MIGRATIONS:
            cols = [r["name"] for r in self.cx.execute(f"PRAGMA table_info({table})")]
            if col not in cols:
                self.cx.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        self._backfill()
        for k, v in DEFAULTS.items():
            self.cx.execute("INSERT OR IGNORE INTO settings(key,value,updated_at) VALUES(?,?,?)", (k, v, EPOCH0))
        for idx, tbl in (("idx_mov_uid", "movements"), ("idx_inv_uid", "invoices"), ("idx_cn_uid", "credit_notes")):
            self.cx.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {idx} ON {tbl}(uid)")
        self.cx.commit()

    def _backfill(self):
        """Donne un identifiant et une date de modification aux lignes créées avant la synchronisation."""
        cx = self.cx
        cx.execute("UPDATE products SET updated_at=? WHERE updated_at IS NULL", (EPOCH0,))
        cx.execute("UPDATE settings SET updated_at=? WHERE updated_at IS NULL", (EPOCH0,))
        for r in cx.execute("SELECT id,date,type,code,qty,price,ref FROM movements WHERE uid IS NULL").fetchall():
            cx.execute("UPDATE movements SET uid=?, updated_at=? WHERE id=?", (legacy_uid(*tuple(r)), EPOCH0, r["id"]))
        for r in cx.execute("SELECT number,date,client FROM invoices WHERE uid IS NULL").fetchall():
            cx.execute("UPDATE invoices SET uid=?, updated_at=? WHERE number=?", (legacy_uid(*tuple(r)), EPOCH0, r["number"]))
        for r in cx.execute("SELECT number,invoice_number,date FROM credit_notes WHERE uid IS NULL").fetchall():
            iu = cx.execute("SELECT uid FROM invoices WHERE number=?", (r["invoice_number"],)).fetchone()
            cx.execute("UPDATE credit_notes SET uid=?, invoice_uid=?, updated_at=? WHERE number=?",
                       (legacy_uid(*tuple(r)), iu["uid"] if iu else None, EPOCH0, r["number"]))
        cx.execute("""UPDATE credit_notes SET invoice_uid=(SELECT uid FROM invoices WHERE number=credit_notes.invoice_number)
                      WHERE invoice_uid IS NULL""")

    # ---- réglages
    def setting(self, key):
        r = self.cx.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r["value"] if r else DEFAULTS.get(key, "")

    def set_setting(self, key, value):
        self.cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", (key, str(value), now()))
        self.cx.commit()

    def device_id(self):
        d = self.setting("device_id")
        if not d:
            d = new_uid()
            self.set_setting("device_id", d)
        return d

    # ---- journal d'audit (propre à cet appareil, jamais synchronisé ni effacé)
    @property
    def anchor_file(self):
        return self.path.with_name(self.path.name + ".audit")

    @staticmethod
    def _audit_hash(prev, ts, device, action, detail):
        return hashlib.sha256("\x1f".join((prev, ts, device, action, detail)).encode("utf-8")).hexdigest()

    def audit(self, action, detail="", commit=True):
        """Enregistre une action sensible. Chaque ligne contient l'empreinte de la précédente (chaîne) :
        modifier ou supprimer une ligne casse la chaîne, ce que verify_audit() détecte."""
        r = self.cx.execute("SELECT id, hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
        prev = r["hash"] if r else AUDIT_GENESIS
        ts = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        dev = self.device_id()[:8]
        detail = str(detail or "")[:2000]
        h = self._audit_hash(prev, ts, dev, action, detail)
        cur = self.cx.execute("INSERT INTO audit(ts,device,action,detail,prev,hash) VALUES(?,?,?,?,?,?)", (ts, dev, action, detail, prev, h))
        self.cx.pending_anchor = (cur.lastrowid, h)
        if commit:
            self.cx.commit()

    def _flush_anchor(self):
        p, self.cx.pending_anchor = self.cx.pending_anchor, None
        if not p:
            return
        try:
            tmp = self.anchor_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"n": p[0], "hash": p[1]}), encoding="utf-8")
            os.replace(tmp, self.anchor_file)
        except OSError:
            pass

    def audit_rows(self, limit=5000):
        return [dict(r) for r in self.cx.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))]

    def verify_audit(self):
        """(ok, message) : vérifie la chaîne d'empreintes et le témoin enregistré à côté de la base."""
        prev, n, last = AUDIT_GENESIS, 0, None
        for r in self.cx.execute("SELECT * FROM audit ORDER BY id"):
            if r["prev"] != prev or self._audit_hash(prev, r["ts"], r["device"], r["action"], r["detail"]) != r["hash"]:
                return False, f"Journal MODIFIÉ : la ligne n° {r['id']} ({r['ts']}, {r['action']}) a été retouchée ou une ligne avant elle a été supprimée."
            prev, n, last = r["hash"], n + 1, r
        try:
            a = json.loads(self.anchor_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            a = None
        if a and last is None:
            return False, "Journal VIDÉ : le témoin indique des lignes, mais le journal est vide."
        if a and last is not None:
            if a.get("n", 0) > last["id"]:
                return False, f"Journal TRONQUÉ : les dernières lignes (après la n° {last['id']}) ont été supprimées."
            if a.get("n") == last["id"] and a.get("hash") != last["hash"]:
                return False, "Journal MODIFIÉ : la dernière ligne ne correspond pas au témoin."
        return True, f"Journal intact : {n} ligne(s) vérifiée(s)."

    # ---- logo (stocké dans la base : synchronisé avec le compte Google)
    def logo(self):
        b = self.setting("logo_b64")
        return base64.b64decode(b) if b else None

    def set_logo(self, b64):
        self.set_setting("logo_b64", b64)

    def remove_logo(self):
        self.set_setting("logo_b64", "")

    # ---- produits
    def default_threshold(self):
        return num(self.setting("threshold"))

    def status(self, stock, threshold):
        t = self.default_threshold() if threshold is None else threshold
        if stock <= 0:
            return "RUPTURE"
        if stock <= t:
            return "À COMMANDER"
        return "OK"

    def products(self, search=""):
        q = """SELECT p.*, COALESCE(SUM(CASE m.type WHEN ? THEN m.qty WHEN ? THEN -m.qty END),0) AS stock
               FROM products p LEFT JOIN movements m ON m.code=p.code
               WHERE p.code LIKE ? OR p.name LIKE ? OR p.category LIKE ? OR COALESCE(p.barcode,'') LIKE ?
               GROUP BY p.code ORDER BY p.code"""
        s = f"%{search}%"
        out = []
        for r in self.cx.execute(q, (ENTREE, SORTIE, s, s, s, s)):
            d = self._prod(r)
            d["status"] = self.status(d["stock"], d["threshold"])
            d["value"] = d["stock"] * (d["buy"] or 0)
            out.append(d)
        return out

    @staticmethod
    def _prod(r):
        d = dict(r)
        d["unit"] = d.get("unit") or ""
        d["buy_unit"] = d.get("buy_unit") or ""
        d["buy_factor"] = d.get("buy_factor") or 1.0
        d["barcode"] = d.get("barcode") or ""
        return d

    def product(self, code):
        for p in self.products(code):
            if p["code"] == code:
                return p
        return None

    def find_scan(self, text):
        """Produit correspondant exactement à un code-barres scanné ou à un code produit (douchette = clavier)."""
        t = str(text).strip()
        if not t:
            return None
        r = self.cx.execute("SELECT code FROM products WHERE barcode=? AND barcode<>'' ORDER BY code LIMIT 1", (t,)).fetchone()
        if not r:
            r = self.cx.execute("SELECT code FROM products WHERE code=? OR UPPER(code)=UPPER(?) LIMIT 1", (t, t)).fetchone()
        return self.product(r["code"]) if r else None

    def _check_extra(self, code, unit, buy_unit, buy_factor, barcode):
        if buy_factor is None or buy_factor <= 0:
            raise StockError("Le nombre d'unités par unité d'achat doit être supérieur à 0.")
        barcode = str(barcode or "").strip()
        if barcode:
            r = self.cx.execute("SELECT code FROM products WHERE barcode=? AND code<>?", (barcode, code)).fetchone()
            if r:
                raise StockError(f"Ce code-barres est déjà utilisé par le produit {r['code']}.")
        return str(unit or "").strip(), str(buy_unit or "").strip(), float(buy_factor), barcode

    def stock(self, code):
        p = self.product(code)
        return p["stock"] if p else 0.0

    def add_product(self, code, name, category="", buy=0, sell=0, initial=0, threshold=None,
                    unit="", buy_unit="", buy_factor=1, barcode=""):
        code, name = str(code).strip(), str(name).strip()
        if not code or not name:
            raise StockError("Le code et la désignation sont obligatoires.")
        if self.cx.execute("SELECT 1 FROM products WHERE code=?", (code,)).fetchone():
            raise StockError(f"Le code {code} existe déjà.")
        if buy < 0 or sell < 0:
            raise StockError("Les prix ne peuvent pas être négatifs.")
        unit, buy_unit, buy_factor, barcode = self._check_extra(code, unit, buy_unit, buy_factor, barcode)
        t = now()
        self.cx.execute("""INSERT INTO products(code,name,category,buy,sell,threshold,updated_at,unit,buy_unit,buy_factor,barcode)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                        (code, name, category, buy, sell, threshold, t, unit, buy_unit, buy_factor, barcode))
        self.cx.execute("DELETE FROM deleted WHERE kind='product' AND key=?", (code,))
        if initial and initial > 0:
            self.cx.execute("INSERT INTO movements(uid,date,type,code,qty,price,ref,note,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                            (new_uid(), today(), ENTREE, code, initial, buy, "Stock initial", "", t))
        self.cx.commit()

    def update_product(self, code, name, category, buy, sell, threshold, unit=None, buy_unit=None, buy_factor=None, barcode=None):
        if not str(name).strip():
            raise StockError("La désignation est obligatoire.")
        if buy < 0 or sell < 0:
            raise StockError("Les prix ne peuvent pas être négatifs.")
        cur = self.product(code)
        if not cur:
            raise StockError(f"Code produit inconnu : {code}")
        unit, buy_unit, buy_factor, barcode = self._check_extra(
            code, cur["unit"] if unit is None else unit, cur["buy_unit"] if buy_unit is None else buy_unit,
            cur["buy_factor"] if buy_factor is None else buy_factor, cur["barcode"] if barcode is None else barcode)
        self.cx.execute("""UPDATE products SET name=?,category=?,buy=?,sell=?,threshold=?,updated_at=?,unit=?,buy_unit=?,buy_factor=?,barcode=?
                           WHERE code=?""", (name, category, buy, sell, threshold, now(), unit, buy_unit, buy_factor, barcode, code))
        diff = [f"{lab} : {a} → {b}" for lab, a, b in (("Désignation", cur["name"], name), ("Prix d'achat", fmt(cur["buy"]), fmt(buy)),
                                                         ("Prix de vente", fmt(cur["sell"]), fmt(sell)), ("Seuil", cur["threshold"], threshold))
                if str(a) != str(b)]
        if diff:
            self.audit("Produit modifié", f"{code} — " + " ; ".join(diff), commit=False)
        self.cx.commit()

    def delete_product(self, code):
        n = self.cx.execute("SELECT COUNT(*) FROM movements WHERE code=? AND ref<>'Stock initial'", (code,)).fetchone()[0]
        if n:
            raise StockError("Ce produit a des mouvements enregistrés : suppression impossible (historique conservé).")
        nom = (self.product(code) or {}).get("name", "")
        self.cx.execute("DELETE FROM movements WHERE code=?", (code,))
        self.cx.execute("DELETE FROM products WHERE code=?", (code,))
        self.cx.execute("INSERT OR REPLACE INTO deleted(kind,key,deleted_at) VALUES('product',?,?)", (code, now()))
        self.audit("Produit supprimé", f"{code} ({nom})", commit=False)
        self.cx.commit()

    # ---- mouvements
    def add_movement(self, typ, code, qty, price=0, ref="", note="", date=None, commit=True, ref_uid=None,
                     supplier="", paid=None, pay_mode=""):
        """supplier/paid/pay_mode : achat chez un fournisseur (paid = montant réglé à la livraison, None = tout réglé)."""
        p = self.product(code)
        if not p:
            raise StockError(f"Code produit inconnu : {code}")
        if qty <= 0:
            raise StockError("La quantité doit être supérieure à 0.")
        if typ == SORTIE and qty > p["stock"]:
            raise StockError(f"Stock insuffisant pour {p['name']} (disponible : {p['stock']:g}, demandé : {qty:g}).")
        if price <= 0:
            price = p["sell"] if typ == SORTIE else p["buy"]
        supplier = str(supplier or "").strip()
        if paid is not None:
            if not supplier:
                raise StockError("Indiquez le fournisseur pour un achat non réglé.")
            if paid < 0 or paid > qty * price + 0.5:
                raise StockError("Le montant réglé au fournisseur est invalide.")
        self.cx.execute("""INSERT INTO movements(uid,date,type,code,qty,price,ref,note,ref_uid,updated_at,supplier,paid,pay_mode)
                           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (new_uid(), date or today(), typ, code, qty, price, ref, note, ref_uid, now(), supplier, paid, pay_mode or ""))
        if typ == SORTIE and not ref and not ref_uid:
            self.audit("Sortie manuelle de stock", f"{code} ({p['name']}) : {qty:g} × {fmt(price)}" + (f" — {note}" if note else ""), commit=False)
        if commit:
            self.cx.commit()

    @staticmethod
    def convert_purchase(p, qty, price, in_buy_unit):
        """Achat saisi dans l'unité d'achat (ex. 2 sacs de 50 kg à 25 000) → quantité et prix dans l'unité de vente."""
        f = p.get("buy_factor") or 1.0
        if in_buy_unit and f != 1:
            return qty * f, (price / f if price else 0)
        return qty, price

    def movements(self, limit=2000):
        q = """SELECT m.*, COALESCE(p.name,'') AS name, m.qty*m.price AS amount
               FROM movements m LEFT JOIN products p ON p.code=m.code ORDER BY m.id DESC LIMIT ?"""
        return [dict(r) for r in self.cx.execute(q, (limit,))]

    # ---- factures
    def next_number(self):
        return self.setting("prefix") + f"{int(num(self.setting('next_number'))):04d}"

    def next_credit_number(self):
        return self.setting("credit_prefix") + f"{int(num(self.setting('next_credit'))):04d}"

    def _unique(self, number, taken):
        for suf in "BCDEFGHIJKLMNOPQRSTUVWXYZ":
            if f"{number}-{suf}" not in taken:
                return f"{number}-{suf}"
        i = 2
        while f"{number}-{i}" in taken:
            i += 1
        return f"{number}-{i}"

    def create_invoice(self, client, phone, lines, discount=0, paid=0, date=None, discount_pct=0, vat_rate=0, pay_mode="Espèces"):
        if not lines:
            raise StockError("La facture est vide.")
        need = {}
        for l in lines:
            need[l["code"]] = need.get(l["code"], 0) + l["qty"]
        for code, q in need.items():
            p = self.product(code)
            if not p:
                raise StockError(f"Code produit inconnu : {code}")
            if q > p["stock"]:
                raise StockError(f"Stock insuffisant pour {p['name']} (disponible : {p['stock']:g}).")
        subtotal = sum(l["qty"] * l["price"] for l in lines)
        if discount_pct < 0 or discount_pct > 100:
            raise StockError("La remise en pourcentage doit être comprise entre 0 et 100.")
        if vat_rate < 0 or vat_rate > 100:
            raise StockError("Le taux de TVA doit être compris entre 0 et 100.")
        if discount < 0 or (not discount_pct and discount > subtotal):
            raise StockError("La remise est invalide.")
        t = compute_totals(subtotal, discount, discount_pct, vat_rate)
        if paid < 0 or paid > t["total"]:
            raise StockError("Le montant payé dépasse le total à payer.")
        number, date, uid = self.next_number(), date or today(), new_uid()
        if paid <= 0 and t["total"] > 0:
            pay_mode = CREDIT
        try:
            for l in lines:
                self.add_movement(SORTIE, l["code"], l["qty"], l["price"], number, f"Client : {client}", date, commit=False, ref_uid=uid)
                self.cx.execute("INSERT INTO invoice_lines(number,code,name,qty,price) VALUES(?,?,?,?,?)",
                                (number, l["code"], l["name"], l["qty"], l["price"]))
            self.cx.execute("""INSERT INTO invoices(number,date,client,phone,subtotal,discount,paid,discount_pct,vat_rate,vat,status,uid,updated_at,pay_mode)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (number, date, client, phone, subtotal, t["discount"], paid, discount_pct or 0, vat_rate or 0, t["vat"], VALIDEE, uid, now(),
                             pay_mode or ""))
            self.cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('next_number',?,?)",
                            (str(int(num(self.setting("next_number"))) + 1), now()))
            self.cx.commit()
        except Exception:
            self.cx.rollback()
            raise
        return number

    @staticmethod
    def _inv(r):
        d = dict(r)
        d["vat"] = d.get("vat") or 0.0
        d["discount_pct"] = d.get("discount_pct") or 0.0
        d["vat_rate"] = d.get("vat_rate") or 0.0
        d["status"] = d.get("status") or VALIDEE
        d["pay_mode"] = d.get("pay_mode") or ""
        d["paid_base"] = d["paid"] or 0.0
        d["paid"] = d["paid_base"] + (d.pop("pay_extra", 0) or 0.0)
        d["total"] = d["subtotal"] - d["discount"] + d["vat"]
        d["rest"] = 0.0 if d["status"] == ANNULEE else d["total"] - d["paid"]
        return d

    def invoices(self):
        return [self._inv(r) for r in self.cx.execute(INV_SQL + " ORDER BY i.date DESC, i.number DESC")]

    def invoice(self, number):
        h = self.cx.execute(INV_SQL + " WHERE i.number=?", (number,)).fetchone()
        if not h:
            raise StockError("Facture introuvable.")
        lines = [dict(r) for r in self.cx.execute("SELECT * FROM invoice_lines WHERE number=? ORDER BY id", (number,))]
        return self._inv(h), lines

    def pay_invoice(self, number, amount, mode="Espèces", date=None, commit=True):
        h, _ = self.invoice(number)
        if h["status"] == ANNULEE:
            raise StockError("Cette facture est annulée : aucun encaissement possible.")
        if amount <= 0:
            raise StockError("Le montant doit être supérieur à 0.")
        if amount - h["rest"] > 0.5:
            raise StockError("Le montant dépasse le reste à payer.")
        self.cx.execute("INSERT INTO payments(uid,invoice_uid,number,amount,date,updated_at,mode) VALUES(?,?,?,?,?,?,?)",
                        (new_uid(), h["uid"], number, amount, date or today(), now(), mode or ""))
        self.cx.execute("UPDATE invoices SET updated_at=? WHERE number=?", (now(), number))
        self.audit("Encaissement", f"{number} : {fmt(amount)} ({mode or '-'})", commit=False)
        if commit:
            self.cx.commit()

    def payments(self, number=None):
        q, a = "SELECT * FROM payments", ()
        if number:
            q, a = q + " WHERE number=?", (number,)
        return [dict(r) for r in self.cx.execute(q + " ORDER BY date, rowid", a)]

    # ---- clients et crédits
    @staticmethod
    def client_key(client, phone):
        digits = re.sub(r"\D", "", str(phone or ""))
        if len(digits) >= 7:
            return "tel:" + digits[-9:]
        return "nom:" + " ".join(str(client or "").lower().split())

    def clients(self):
        """Clients regroupés par téléphone (ou par nom) avec leurs achats et leur dette."""
        out = {}
        for i in sorted(self.invoices(), key=lambda x: (x["date"], x["number"])):
            if i["status"] != VALIDEE or not (str(i["client"] or "").strip() or str(i["phone"] or "").strip()):
                continue
            k = self.client_key(i["client"], i["phone"])
            c = out.setdefault(k, {"key": k, "client": "", "phone": "", "invoices": 0, "total": 0.0, "paid": 0.0,
                                   "rest": 0.0, "last": "", "oldest_unpaid": ""})
            c["client"] = i["client"] or c["client"]
            c["phone"] = i["phone"] or c["phone"]
            c["invoices"] += 1
            c["total"] += i["total"]
            c["paid"] += i["paid"]
            c["rest"] += max(i["rest"], 0)
            c["last"] = i["date"]
            if i["rest"] > 0.5 and not c["oldest_unpaid"]:
                c["oldest_unpaid"] = i["date"]
        return sorted(out.values(), key=lambda c: (-c["rest"], c["client"].lower()))

    def client_invoices(self, key):
        return [i for i in self.invoices() if i["status"] == VALIDEE and self.client_key(i["client"], i["phone"]) == key]

    def pay_client(self, key, amount, mode="Espèces"):
        """Encaisse un règlement global d'un client : réparti sur ses factures impayées, les plus anciennes d'abord."""
        if amount <= 0:
            raise StockError("Le montant doit être supérieur à 0.")
        unpaid = sorted([i for i in self.client_invoices(key) if i["rest"] > 0.5], key=lambda i: (i["date"], i["number"]))
        dette = sum(i["rest"] for i in unpaid)
        if amount - dette > 0.5:
            raise StockError(f"Le montant dépasse la dette du client ({fmt(dette)}).")
        reste, done = amount, []
        try:
            for i in unpaid:
                if reste <= 0:
                    break
                a = min(reste, i["rest"])
                self.pay_invoice(i["number"], a, mode, commit=False)
                done.append((i["number"], a))
                reste -= a
            self.cx.commit()
        except Exception:
            self.cx.rollback()
            raise
        return done

    # ---- fournisseurs
    def suppliers(self):
        """Fournisseurs : total des achats, montant réglé et dette."""
        out = {}
        q = """SELECT supplier, qty*price AS amount, paid, date FROM movements
               WHERE type=? AND COALESCE(supplier,'')<>'' ORDER BY date, id"""
        for r in self.cx.execute(q, (ENTREE,)):
            k = " ".join(r["supplier"].lower().split())
            s = out.setdefault(k, {"key": k, "supplier": r["supplier"], "purchases": 0.0, "paid": 0.0, "rest": 0.0, "last": ""})
            s["supplier"] = r["supplier"]
            s["purchases"] += r["amount"]
            s["paid"] += r["amount"] if r["paid"] is None else r["paid"]
            s["last"] = max(s["last"], r["date"])
        for r in self.cx.execute("SELECT supplier, amount, date FROM supplier_payments"):
            k = " ".join(str(r["supplier"]).lower().split())
            s = out.setdefault(k, {"key": k, "supplier": r["supplier"], "purchases": 0.0, "paid": 0.0, "rest": 0.0, "last": ""})
            s["paid"] += r["amount"]
            s["last"] = max(s["last"], r["date"])
        for s in out.values():
            s["rest"] = round(s["purchases"] - s["paid"], 2)
        return sorted(out.values(), key=lambda s: (-s["rest"], s["supplier"].lower()))

    def supplier_names(self):
        return [s["supplier"] for s in sorted(self.suppliers(), key=lambda s: s["supplier"].lower())]

    def pay_supplier(self, supplier, amount, mode="Espèces", note=""):
        supplier = str(supplier or "").strip()
        k = " ".join(supplier.lower().split())
        s = next((x for x in self.suppliers() if x["key"] == k), None)
        if not s:
            raise StockError("Fournisseur inconnu.")
        if amount <= 0:
            raise StockError("Le montant doit être supérieur à 0.")
        if amount - s["rest"] > 0.5:
            raise StockError(f"Le montant dépasse la dette envers ce fournisseur ({fmt(s['rest'])}).")
        self.cx.execute("INSERT INTO supplier_payments(uid,supplier,amount,date,mode,note,updated_at) VALUES(?,?,?,?,?,?,?)",
                        (new_uid(), s["supplier"], amount, today(), mode or "", note or "", now()))
        self.audit("Paiement fournisseur", f"{s['supplier']} : {fmt(amount)} ({mode or '-'})", commit=False)
        self.cx.commit()

    def supplier_history(self, supplier):
        k = " ".join(str(supplier).lower().split())
        rows = []
        q = """SELECT m.date, m.code, COALESCE(p.name,'') AS name, m.qty, m.price, m.paid, m.pay_mode, m.ref, m.supplier
               FROM movements m LEFT JOIN products p ON p.code=m.code WHERE m.type=? AND COALESCE(m.supplier,'')<>''"""
        for r in self.cx.execute(q, (ENTREE,)):
            if " ".join(r["supplier"].lower().split()) == k:
                amt = r["qty"] * r["price"]
                rows.append({"date": r["date"], "kind": "Achat", "label": f"{r['name']} x {r['qty']:g}" + (f" ({r['ref']})" if r["ref"] else ""),
                             "amount": amt, "paid": amt if r["paid"] is None else r["paid"], "mode": r["pay_mode"] or ""})
        for r in self.cx.execute("SELECT * FROM supplier_payments"):
            if " ".join(str(r["supplier"]).lower().split()) == k:
                rows.append({"date": r["date"], "kind": "Règlement", "label": r["note"] or "", "amount": 0.0, "paid": r["amount"], "mode": r["mode"] or ""})
        return sorted(rows, key=lambda x: x["date"])

    def cancel_invoice(self, number, reason=""):
        """Annule une facture validée par un avoir : produits remis en stock, encaissements annulés."""
        h, lines = self.invoice(number)
        if h["status"] == ANNULEE:
            raise StockError("Cette facture est déjà annulée.")
        cn, date, cuid = self.next_credit_number(), today(), new_uid()
        try:
            for l in lines:
                self.add_movement(ENTREE, l["code"], l["qty"], 0, cn, f"Annulation de {number}", date, commit=False, ref_uid=cuid)
            self.cx.execute("INSERT INTO credit_notes(number,date,invoice_number,amount,refunded,reason,uid,invoice_uid,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                            (cn, date, number, h["total"], h["paid"], reason, cuid, h["uid"], now()))
            self.cx.execute("UPDATE invoices SET status=?, credit_number=?, cancelled_date=?, updated_at=? WHERE number=?",
                            (ANNULEE, cn, date, now(), number))
            self.cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('next_credit',?,?)",
                            (str(int(num(self.setting("next_credit"))) + 1), now()))
            self.audit("Facture annulée", f"{number} ({fmt(h['total'])}) par l'avoir {cn}" + (f" — motif : {reason}" if reason else ""), commit=False)
            self.cx.commit()
        except Exception:
            self.cx.rollback()
            raise
        return cn

    def credit_notes(self):
        return [dict(r) for r in self.cx.execute("SELECT * FROM credit_notes ORDER BY date DESC, number DESC")]

    def credit_note(self, number):
        c = self.cx.execute("SELECT * FROM credit_notes WHERE number=?", (number,)).fetchone()
        if not c:
            raise StockError("Avoir introuvable.")
        h, lines = self.invoice(c["invoice_number"])
        return dict(c), h, lines

    # ---- tableau de bord / maintenance
    def stats(self):
        ps = self.products()
        inv = [i for i in self.invoices() if i["status"] == VALIDEE]
        d, m = today(), today()[:7]
        return {
            "products": len(ps),
            "stock_value": sum(p["value"] for p in ps),
            "ruptures": sum(1 for p in ps if p["status"] == "RUPTURE"),
            "to_order": sum(1 for p in ps if p["status"] == "À COMMANDER"),
            "sales_day": sum(i["total"] for i in inv if i["date"] == d),
            "sales_month": sum(i["total"] for i in inv if i["date"].startswith(m)),
            "unpaid": sum(i["rest"] for i in inv),
            "supplier_debt": sum(max(s["rest"], 0) for s in self.suppliers()),
        }

    def report(self, d1, d2):
        """Bilan de la période [d1, d2] (dates AAAA-MM-JJ incluses)."""
        cx = self.cx
        inside = lambda d: d1 <= (d or "") <= d2
        allinv = self.invoices()
        inv = [i for i in allinv if inside(i["date"]) and i["status"] == VALIDEE]
        buy = {p["code"]: p["buy"] for p in self.products()}
        unit = {p["code"]: p["unit"] for p in self.products()}
        cost, top, days = 0.0, {}, {}
        for i in inv:
            days[i["date"]] = days.get(i["date"], 0) + i["total"]
            for l in cx.execute("SELECT code,name,qty,price FROM invoice_lines WHERE number=?", (i["number"],)):
                cost += l["qty"] * buy.get(l["code"], 0)
                t = top.setdefault(l["code"], {"code": l["code"], "name": l["name"], "unit": unit.get(l["code"], ""), "qty": 0.0, "amount": 0.0})
                t["qty"] += l["qty"]
                t["amount"] += l["qty"] * l["price"]
        net = sum(i["subtotal"] - i["discount"] for i in inv)
        modes = {}
        for i in allinv:   # encaissement à la vente (même si la facture a été annulée ensuite : remboursement compté à part)
            if inside(i["date"]) and (i["paid_base"] or 0) > 0:
                m = i["pay_mode"] if i["pay_mode"] and i["pay_mode"] != CREDIT else "Espèces"
                modes[m] = modes.get(m, 0) + i["paid_base"]
        for p in self.payments():
            if inside(p["date"]):
                m = p.get("mode") or "Espèces"
                modes[m] = modes.get(m, 0) + p["amount"]
        cns = [c for c in self.credit_notes() if inside(c["date"])]
        cn_uids = {c["uid"] for c in self.credit_notes()}
        achats = [dict(r) for r in cx.execute(
            """SELECT m.*, COALESCE(p.name,'') AS name FROM movements m LEFT JOIN products p ON p.code=m.code
               WHERE m.type=? AND m.ref<>'Stock initial' AND m.date BETWEEN ? AND ?""", (ENTREE, d1, d2))
            if r["ref_uid"] not in cn_uids]
        sp = [dict(r) for r in cx.execute("SELECT * FROM supplier_payments WHERE date BETWEEN ? AND ?", (d1, d2))]
        achats_total = sum(a["qty"] * a["price"] for a in achats)
        achats_payes = sum((a["qty"] * a["price"] if a["paid"] is None else a["paid"]) for a in achats) + sum(x["amount"] for x in sp)
        encaisse = sum(modes.values())
        rembourse = sum(c["refunded"] or 0 for c in cns)
        return {
            "d1": d1, "d2": d2, "invoices": inv, "count": len(inv),
            "subtotal": sum(i["subtotal"] for i in inv), "discount": sum(i["discount"] for i in inv),
            "net": net, "vat": sum(i["vat"] for i in inv), "total": sum(i["total"] for i in inv),
            "cost": cost, "margin": net - cost, "avg": (sum(i["total"] for i in inv) / len(inv)) if inv else 0,
            "modes": dict(sorted(modes.items(), key=lambda kv: -kv[1])), "cashed": encaisse,
            "refunded": rembourse, "credit_notes": cns,
            "credit_given": sum(max(i["rest"], 0) for i in inv),
            "debts_now": sum(max(i["rest"], 0) for i in allinv if i["status"] == VALIDEE),
            "purchases": achats, "purchases_total": achats_total, "purchases_paid": achats_payes,
            "supplier_payments": sp,
            "top": sorted(top.values(), key=lambda t: -t["amount"]),
            "days": sorted(days.items()),
        }

    def backup(self, keep=30):
        """Copie de la base dans Documents\\StockSalimata\\Sauvegardes (les 30 plus récentes sont gardées),
        avec un fichier .sha256 qui permet de vérifier qu'elle n'a pas été abîmée ou modifiée avant une restauration."""
        folder = DOCS_DIR / "Sauvegardes"
        folder.mkdir(parents=True, exist_ok=True)
        base = f"stock_{dt.datetime.now():%Y%m%d_%H%M%S}"
        dest, i = folder / f"{base}.db", 1
        while dest.exists():                       # deux sauvegardes dans la même seconde
            i += 1
            dest = folder / f"{base}_{i}.db"
        out = sqlite3.connect(dest)
        self.cx.backup(out)
        out.close()
        Path(str(dest) + ".sha256").write_text(f"{file_sha256(dest)}  {dest.name}\n", encoding="utf-8")
        old = sorted(folder.glob("stock_*.db"))
        for f in old[:-keep] if keep else []:
            for x in (f, Path(str(f) + ".sha256")):
                try:
                    x.unlink()
                except OSError:
                    pass
        return str(dest)

    @staticmethod
    def check_backup(path):
        """Vérifie une sauvegarde avant restauration. Renvoie (empreinte_ok: True/False/None, résumé).
        None = pas de fichier .sha256 (ancienne sauvegarde). Lève StockError si le fichier est inutilisable."""
        path = Path(path)
        sidecar = Path(str(path) + ".sha256")
        signed = None
        if sidecar.exists():
            try:
                signed = sidecar.read_text(encoding="utf-8").split()[0].lower() == file_sha256(path)
            except (OSError, IndexError):
                signed = False
        try:
            cx = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                if cx.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise StockError("Cette sauvegarde est endommagée (contrôle d'intégrité SQLite échoué).")
                n_p = cx.execute("SELECT COUNT(*) FROM products").fetchone()[0]
                n_i = cx.execute("SELECT COUNT(*) FROM invoices").fetchone()[0]
            finally:
                cx.close()
        except sqlite3.DatabaseError:
            raise StockError("Ce fichier n'est pas une sauvegarde StockSalimata valide.") from None
        return signed, f"{n_p} produit(s), {n_i} facture(s)"

    def restore_backup(self, path):
        """Remplace les données par celles d'une sauvegarde (vérifiée). Une sauvegarde de l'état actuel est faite avant.
        Le journal d'audit et les réglages propres à cet ordinateur (PIN, licence...) sont conservés."""
        signed, resume = self.check_backup(path)
        avant = self.backup()
        keep_s = [tuple(r) for r in self.cx.execute("SELECT key,value,updated_at FROM settings") if r["key"] in LOCAL_ONLY]
        keep_a = [tuple(r) for r in self.cx.execute("SELECT id,ts,device,action,detail,prev,hash FROM audit ORDER BY id")]
        src = sqlite3.connect(f"file:{Path(path)}?mode=ro", uri=True)
        try:
            src.backup(self.cx)
        finally:
            src.close()
        self._prepare()
        cx = self.cx
        cx.execute("DELETE FROM audit")
        cx.executemany("INSERT INTO audit(id,ts,device,action,detail,prev,hash) VALUES(?,?,?,?,?,?,?)", keep_a)
        for k in LOCAL_ONLY:
            cx.execute("DELETE FROM settings WHERE key=?", (k,))
        cx.executemany("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", keep_s)
        # les autres appareils synchronisés doivent repartir de ces données
        epoch = int(num(self.setting("epoch"))) + 1
        cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('epoch',?,?)", (str(epoch), now()))
        self.audit("Sauvegarde restaurée", f"{Path(path).name} ({resume}) ; empreinte "
                   + {True: "vérifiée", False: "NON CONFORME", None: "absente"}[signed] + f" ; état précédent : {Path(avant).name}", commit=False)
        cx.commit()
        return resume

    def export_encrypted(self, dest, password):
        """Sauvegarde chiffrée par mot de passe (AES-256-GCM, clé dérivée par scrypt) : pour une clé USB ou un envoi."""
        if len(password or "") < 6:
            raise StockError("Le mot de passe doit contenir au moins 6 caractères.")
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        tmp = Path(str(dest) + ".tmp")
        out = sqlite3.connect(tmp)
        self.cx.backup(out)
        out.close()
        try:
            data = gzip.compress(tmp.read_bytes(), mtime=0)
        finally:
            tmp.unlink()
        salt, nonce = os.urandom(16), os.urandom(12)
        ct = AESGCM(_kdf(password, salt)).encrypt(nonce, data, BACKUP_MAGIC)
        Path(dest).write_bytes(BACKUP_MAGIC + salt + nonce + ct)
        self.audit("Sauvegarde chiffrée exportée", Path(dest).name)
        return str(dest)

    @staticmethod
    def decrypt_backup(src, password, dest):
        """Déchiffre une sauvegarde .ssbk vers dest (fichier .db). Lève StockError si mot de passe faux ou fichier modifié."""
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        raw = Path(src).read_bytes()
        if not raw.startswith(BACKUP_MAGIC) or len(raw) < 50:
            raise StockError("Ce fichier n'est pas une sauvegarde chiffrée StockSalimata.")
        n = len(BACKUP_MAGIC)
        salt, nonce, ct = raw[n:n + 16], raw[n + 16:n + 28], raw[n + 28:]
        try:
            data = AESGCM(_kdf(password, salt)).decrypt(nonce, ct, BACKUP_MAGIC)
        except InvalidTag:
            raise StockError("Mot de passe incorrect, ou fichier modifié / abîmé.") from None
        Path(dest).write_bytes(gzip.decompress(data))
        return str(dest)

    def _wipe(self):
        for t in ("products", "movements", "invoices", "invoice_lines", "credit_notes", "payments", "deleted", "supplier_payments"):
            self.cx.execute(f"DELETE FROM {t}")

    def reset(self):
        """Efface toutes les données. L'« époque » augmente : les autres appareils synchronisés repartiront aussi de zéro."""
        epoch = int(num(self.setting("epoch"))) + 1
        self._wipe()
        t = now()
        for k, v in (("next_number", "1"), ("next_credit", "1"), ("epoch", str(epoch))):
            self.cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", (k, v, t))
        self.audit("Toutes les données effacées", f"Nouvelle époque {epoch}", commit=False)
        self.cx.commit()

    # ---- synchronisation (instantané + fusion)
    def export_snapshot(self):
        cx = self.cx
        invoices = []
        for r in cx.execute("SELECT * FROM invoices ORDER BY number"):
            d = dict(r)
            d["lines"] = [dict(code=l["code"], name=l["name"], qty=l["qty"], price=l["price"])
                          for l in cx.execute("SELECT * FROM invoice_lines WHERE number=? ORDER BY id", (d["number"],))]
            invoices.append(d)
        movs = []
        for r in cx.execute("SELECT * FROM movements ORDER BY id"):
            d = dict(r)
            d.pop("id", None)
            movs.append(d)
        return {
            "format": SNAP_FORMAT, "version": 3, "exported_at": now(), "device": self.device_id(),
            "epoch": int(num(self.setting("epoch"))),
            "products": [dict(r) for r in cx.execute("SELECT * FROM products ORDER BY code")],
            "movements": movs, "invoices": invoices,
            "credit_notes": [dict(r) for r in cx.execute("SELECT * FROM credit_notes ORDER BY number")],
            "payments": [dict(r) for r in cx.execute("SELECT * FROM payments")],
            "supplier_payments": [dict(r) for r in cx.execute("SELECT * FROM supplier_payments")],
            "deleted": [dict(r) for r in cx.execute("SELECT * FROM deleted")],
            "settings": {r["key"]: {"value": r["value"], "updated_at": r["updated_at"] or EPOCH0}
                         for r in cx.execute("SELECT * FROM settings") if r["key"] not in LOCAL_ONLY},
        }

    def will_replace(self, snap):
        """Vrai si la fusion remplacera toutes les données locales (effacement fait sur un autre appareil)."""
        return int(snap.get("epoch", 0)) > int(num(self.setting("epoch")))

    def merge_snapshot(self, snap, replace=False):
        """Fusionne l'instantané d'un autre appareil dans la base locale, sans rien perdre.

        replace=True : remplace d'abord toutes les données locales (restauration depuis le compte Google)."""
        if not isinstance(snap, dict) or snap.get("format") != SNAP_FORMAT:
            raise StockError("Le fichier de synchronisation n'est pas valide.")
        stats = {"products": 0, "movements": 0, "invoices": 0, "payments": 0, "credit_notes": 0, "supplier_payments": 0, "renamed": [], "replaced": False, "skipped": False}
        local_epoch, remote_epoch = int(num(self.setting("epoch"))), int(snap.get("epoch", 0))
        if remote_epoch < local_epoch and not replace:
            stats["skipped"] = True
            return stats
        try:
            if replace or remote_epoch > local_epoch:
                self._wipe()
                for k in COUNTERS:
                    self.cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", (k, "1", now()))
                stats["replaced"] = True
                self.audit("Données remplacées", "Restauration depuis le compte Google" if replace else "Effacement fait sur un autre appareil", commit=False)
            self._merge(snap, stats)
            if remote_epoch > local_epoch:
                self.cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES('epoch',?,?)", (str(remote_epoch), now()))
            self.cx.commit()
        except Exception:
            self.cx.rollback()
            raise
        return stats

    def _product_extra(self, p):
        """Champs v1.4 du produit : mis à jour seulement s'ils sont présents (la PWA et les anciennes versions ne les envoient pas)."""
        sets = [(k, p[k]) for k in PRODUCT_EXTRA if k in p and p[k] is not None]
        if sets and p.get("code"):
            self.cx.execute("UPDATE products SET " + ",".join(f"{k}=?" for k, _ in sets) + " WHERE code=?",
                            [v for _, v in sets] + [p["code"]])

    def _rename_invoice(self, old, new, uid):
        cx = self.cx
        cx.execute("UPDATE invoices SET number=? WHERE uid=?", (new, uid))
        cx.execute("UPDATE invoice_lines SET number=? WHERE number=?", (new, old))
        cx.execute("UPDATE payments SET number=? WHERE invoice_uid=?", (new, uid))
        cx.execute("UPDATE movements SET ref=? WHERE ref_uid=? OR (ref_uid IS NULL AND ref=?)", (new, uid, old))
        cx.execute("UPDATE credit_notes SET invoice_number=? WHERE invoice_uid=?", (new, uid))

    def _merge(self, snap, stats):
        cx = self.cx
        # --- produits
        local_p = {r["code"]: r for r in cx.execute("SELECT code, updated_at FROM products")}
        tomb = {(r["kind"], r["key"]): r["deleted_at"] for r in cx.execute("SELECT * FROM deleted")}
        remote_used = {m["code"] for m in snap.get("movements", []) if m.get("ref") != "Stock initial"}
        for p in snap.get("products", []):
            cur, up = local_p.get(p["code"]), p.get("updated_at") or EPOCH0
            if cur is None:
                td = tomb.get(("product", p["code"]))
                if td and td > up and p["code"] not in remote_used:
                    continue
                cx.execute("INSERT INTO products(code,name,category,buy,sell,threshold,updated_at) VALUES(?,?,?,?,?,?,?)",
                           (p["code"], p["name"], p.get("category", ""), p.get("buy", 0), p.get("sell", 0), p.get("threshold"), up))
                self._product_extra(p)
                cx.execute("DELETE FROM deleted WHERE kind='product' AND key=?", (p["code"],))
                stats["products"] += 1
            elif up > (cur["updated_at"] or EPOCH0):
                cx.execute("UPDATE products SET name=?,category=?,buy=?,sell=?,threshold=?,updated_at=? WHERE code=?",
                           (p["name"], p.get("category", ""), p.get("buy", 0), p.get("sell", 0), p.get("threshold"), up, p["code"]))
                self._product_extra(p)
                stats["products"] += 1
        # --- factures
        local_inv = {r["uid"]: dict(r) for r in cx.execute("SELECT * FROM invoices")}
        numbers = {r["number"] for r in local_inv.values()}
        renamed_inv, rename_num = {}, {}
        for inv in snap.get("invoices", []):
            cur = local_inv.get(inv["uid"])
            if cur is None:
                number = inv["number"]
                if number in numbers:
                    clash = cx.execute("SELECT uid, date FROM invoices WHERE number=?", (number,)).fetchone()
                    if (inv["date"], inv["uid"]) < (clash["date"], clash["uid"]):
                        # la facture distante est « prioritaire » : c'est la facture locale qui change de numéro
                        new = self._unique(number, numbers)
                        self._rename_invoice(number, new, clash["uid"])
                        numbers.add(new)
                        stats["renamed"].append((number, new))
                    else:
                        number = self._unique(number, numbers)
                        renamed_inv[inv["uid"]] = number
                        rename_num[inv["number"]] = number
                        stats["renamed"].append((inv["number"], number))
                numbers.add(number)
                cx.execute("""INSERT INTO invoices(number,date,client,phone,subtotal,discount,paid,discount_pct,vat_rate,vat,status,credit_number,cancelled_date,uid,updated_at)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (number, inv["date"], inv.get("client", ""), inv.get("phone", ""), inv["subtotal"], inv["discount"], inv["paid"],
                            inv.get("discount_pct") or 0, inv.get("vat_rate") or 0, inv.get("vat") or 0, inv.get("status") or VALIDEE,
                            inv.get("credit_number"), inv.get("cancelled_date"), inv["uid"], inv.get("updated_at") or EPOCH0))
                if inv.get("pay_mode"):
                    cx.execute("UPDATE invoices SET pay_mode=? WHERE uid=?", (inv["pay_mode"], inv["uid"]))
                for l in inv.get("lines", []):
                    cx.execute("INSERT INTO invoice_lines(number,code,name,qty,price) VALUES(?,?,?,?,?)", (number, l["code"], l["name"], l["qty"], l["price"]))
                stats["invoices"] += 1
            elif inv.get("status") == ANNULEE and (cur["status"] or VALIDEE) != ANNULEE:
                cx.execute("UPDATE invoices SET status=?, credit_number=?, cancelled_date=?, updated_at=? WHERE uid=?",
                           (ANNULEE, inv.get("credit_number"), inv.get("cancelled_date"), inv.get("updated_at") or now(), inv["uid"]))
                stats["invoices"] += 1
        # --- avoirs
        local_cn = {r["uid"]: dict(r) for r in cx.execute("SELECT * FROM credit_notes")}
        cnumbers = {r["number"] for r in local_cn.values()}
        renamed_cn = {}
        for c in snap.get("credit_notes", []):
            if c["uid"] in local_cn:
                continue
            number = c["number"]
            if number in cnumbers:
                clash = cx.execute("SELECT uid, date FROM credit_notes WHERE number=?", (number,)).fetchone()
                if (c["date"], c["uid"]) < (clash["date"], clash["uid"]):
                    new = self._unique(number, cnumbers)
                    cx.execute("UPDATE credit_notes SET number=? WHERE uid=?", (new, clash["uid"]))
                    cx.execute("UPDATE invoices SET credit_number=? WHERE credit_number=? AND uid IN (SELECT invoice_uid FROM credit_notes WHERE uid=?)", (new, number, clash["uid"]))
                    cx.execute("UPDATE movements SET ref=? WHERE ref_uid=?", (new, clash["uid"]))
                    cnumbers.add(new)
                    stats["renamed"].append((number, new))
                else:
                    number = self._unique(number, cnumbers)
                    renamed_cn[c["uid"]] = number
                    stats["renamed"].append((c["number"], number))
            cnumbers.add(number)
            cx.execute("INSERT INTO credit_notes(number,date,invoice_number,amount,refunded,reason,uid,invoice_uid,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                       (number, c["date"], rename_num.get(c["invoice_number"], c["invoice_number"]), c["amount"], c["refunded"], c.get("reason", ""),
                        c["uid"], c.get("invoice_uid"), c.get("updated_at") or EPOCH0))
            stats["credit_notes"] += 1
        # --- mouvements
        local_m = {r["uid"] for r in cx.execute("SELECT uid FROM movements")}
        remote_p = {p["code"]: p for p in snap.get("products", [])}
        for m in snap.get("movements", []):
            if m["uid"] in local_m:
                continue
            ref = m.get("ref", "")
            if m.get("ref_uid") in renamed_inv:
                ref = renamed_inv[m["ref_uid"]]
            elif m.get("ref_uid") in renamed_cn:
                ref = renamed_cn[m["ref_uid"]]
            if not cx.execute("SELECT 1 FROM products WHERE code=?", (m["code"],)).fetchone():
                p = remote_p.get(m["code"], {"name": m["code"]})
                cx.execute("INSERT INTO products(code,name,category,buy,sell,threshold,updated_at) VALUES(?,?,?,?,?,?,?)",
                           (m["code"], p["name"], p.get("category", ""), p.get("buy", 0), p.get("sell", 0), p.get("threshold"), p.get("updated_at") or EPOCH0))
                self._product_extra(p if "code" in p else {})
                cx.execute("DELETE FROM deleted WHERE kind='product' AND key=?", (m["code"],))
            cx.execute("""INSERT INTO movements(uid,ref_uid,date,type,code,qty,price,ref,note,updated_at,supplier,paid,pay_mode)
                          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (m["uid"], m.get("ref_uid"), m["date"], m["type"], m["code"], m["qty"], m["price"], ref, m.get("note", ""),
                        m.get("updated_at") or EPOCH0, m.get("supplier") or "", m.get("paid"), m.get("pay_mode") or ""))
            stats["movements"] += 1
        # --- paiements
        local_pay = {r["uid"] for r in cx.execute("SELECT uid FROM payments")}
        for pay in snap.get("payments", []):
            if pay["uid"] in local_pay:
                continue
            row = cx.execute("SELECT number FROM invoices WHERE uid=?", (pay["invoice_uid"],)).fetchone()
            if not row:
                continue
            cx.execute("INSERT INTO payments(uid,invoice_uid,number,amount,date,updated_at,mode) VALUES(?,?,?,?,?,?,?)",
                       (pay["uid"], pay["invoice_uid"], row["number"], pay["amount"], pay["date"], pay.get("updated_at") or EPOCH0,
                        pay.get("mode") or ""))
            stats["payments"] += 1
        # --- règlements fournisseurs
        local_sp = {r["uid"] for r in cx.execute("SELECT uid FROM supplier_payments")}
        for sp in snap.get("supplier_payments", []) or []:
            if sp.get("uid") in local_sp or not sp.get("uid"):
                continue
            cx.execute("INSERT INTO supplier_payments(uid,supplier,amount,date,mode,note,updated_at) VALUES(?,?,?,?,?,?,?)",
                       (sp["uid"], sp.get("supplier", ""), sp.get("amount", 0), sp.get("date", ""), sp.get("mode") or "",
                        sp.get("note") or "", sp.get("updated_at") or EPOCH0))
            stats["supplier_payments"] += 1
        # --- une facture annulée deux fois (sur deux appareils) : on garde le premier avoir
        for r in cx.execute("SELECT invoice_uid FROM credit_notes WHERE invoice_uid IS NOT NULL GROUP BY invoice_uid HAVING COUNT(*)>1").fetchall():
            notes = sorted(cx.execute("SELECT * FROM credit_notes WHERE invoice_uid=?", (r["invoice_uid"],)).fetchall(), key=lambda n: (n["date"], n["uid"]))
            for n in notes[1:]:
                cx.execute("DELETE FROM movements WHERE ref_uid=?", (n["uid"],))
                cx.execute("DELETE FROM credit_notes WHERE uid=?", (n["uid"],))
        for n in cx.execute("SELECT number, invoice_uid, date FROM credit_notes WHERE invoice_uid IS NOT NULL").fetchall():
            cx.execute("UPDATE invoices SET status=?, credit_number=?, cancelled_date=COALESCE(cancelled_date,?) WHERE uid=?",
                       (ANNULEE, n["number"], n["date"], n["invoice_uid"]))
        # --- suppressions de produits faites ailleurs
        for d in snap.get("deleted", []):
            if d.get("kind") != "product":
                continue
            row = cx.execute("SELECT updated_at FROM products WHERE code=?", (d["key"],)).fetchone()
            used = cx.execute("SELECT COUNT(*) FROM movements WHERE code=? AND ref<>'Stock initial'", (d["key"],)).fetchone()[0]
            if row and not used and d["deleted_at"] > (row["updated_at"] or EPOCH0):
                cx.execute("DELETE FROM movements WHERE code=?", (d["key"],))
                cx.execute("DELETE FROM products WHERE code=?", (d["key"],))
                row = None
            if not row:
                cx.execute("INSERT OR REPLACE INTO deleted(kind,key,deleted_at) VALUES('product',?,?)", (d["key"], d["deleted_at"]))
        # --- réglages (dernière modification gagnante ; compteurs : la plus grande valeur)
        local_s = {r["key"]: r["updated_at"] or EPOCH0 for r in cx.execute("SELECT key, updated_at FROM settings")}
        for k, s in snap.get("settings", {}).items():
            if k in LOCAL_ONLY or k == "epoch":
                continue
            if k in COUNTERS:
                cur = int(num(self.setting(k)))
                new = max(cur, int(num(s["value"])))
                if new != cur:
                    cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", (k, str(new), now()))
            elif k not in local_s or s["updated_at"] > local_s[k]:
                cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", (k, s["value"], s["updated_at"]))
        for k, pk in COUNTERS.items():
            prefix = self.setting(pk)
            table = "invoices" if k == "next_number" else "credit_notes"
            mx = 0
            for r in cx.execute(f"SELECT number FROM {table}"):
                m = re.fullmatch(re.escape(prefix) + r"(\d+)", r["number"])
                if m:
                    mx = max(mx, int(m.group(1)))
            cur = int(num(self.setting(k)))
            if mx + 1 > cur:
                cx.execute("INSERT OR REPLACE INTO settings(key,value,updated_at) VALUES(?,?,?)", (k, str(mx + 1), now()))


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _kdf(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)


def fmt(n):
    return f"{n:,.0f}".replace(",", " ")


# ---------------------------------------------------------------- logo
def import_logo(src):
    """Lit une image (PNG, JPG, GIF, BMP), la réduit et renvoie un PNG encodé en base64."""
    from PIL import Image
    try:
        im = Image.open(src)
        im.load()
    except Exception:
        raise StockError("Image illisible. Choisissez un fichier PNG, JPG, GIF ou BMP.")
    im = im.convert("RGBA")
    im.thumbnail((600, 600))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


def logo_thumbnail_b64(png_bytes, size=(150, 80)):
    from PIL import Image
    im = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    im.thumbnail(size)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- PDF
def _render_pdf(db, dest, title, date, left, right, note, banner, lines, totals, sign=1):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    cur = db.setting("currency")
    logo = db.logo()
    W, H = A4
    c = canvas.Canvas(str(dest), pagesize=A4)

    def head():
        if logo:
            try:
                c.drawImage(ImageReader(io.BytesIO(logo)), 50, H - 105, width=85, height=70,
                            preserveAspectRatio=True, anchor="nw", mask="auto")
            except Exception:
                pass
        c.setFillColorRGB(0.04, 0.43, 0.31)
        c.setFont("Helvetica-Bold", 22)
        c.drawCentredString(W / 2, H - 55, db.setting("shop"))
        c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 10)
        c.drawCentredString(W / 2, H - 72, db.setting("address"))
        c.drawCentredString(W / 2, H - 86, "Tél : " + db.setting("phone"))
        c.setFont("Helvetica-Bold", 12)
        c.drawString(50, H - 120, title)
        if banner:
            c.setFillColorRGB(0.75, 0.22, 0.17)
            c.drawCentredString(W / 2 + 20, H - 120, banner)
            c.setFillColorRGB(0, 0, 0)
        c.setFont("Helvetica", 10)
        c.drawRightString(W - 50, H - 120, f"Date : {date[8:10]}/{date[5:7]}/{date[:4]}")
        c.drawString(50, H - 140, left)
        c.drawRightString(W - 50, H - 140, right)
        if note:
            c.setFont("Helvetica-Oblique", 9)
            c.drawString(50, H - 151, note[:110])
        y = H - 170
        c.setFillColorRGB(0.04, 0.43, 0.31)
        c.rect(50, y - 4, W - 100, 18, fill=1, stroke=0)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 10)
        c.drawString(55, y + 1, "Code")
        c.drawString(115, y + 1, "Désignation")
        c.drawRightString(360, y + 1, "Qté")
        c.drawRightString(450, y + 1, f"Prix unit. ({cur})")
        c.drawRightString(W - 55, y + 1, f"Total ({cur})")
        c.setFillColorRGB(0, 0, 0)
        return y - 20

    y = head()
    c.setFont("Helvetica", 10)
    for l in lines:
        if y < 150:
            c.showPage()
            y = head()
            c.setFont("Helvetica", 10)
        c.drawString(55, y, str(l["code"]))
        c.drawString(115, y, str(l["name"])[:38])
        c.drawRightString(360, y, f"{l['qty']:g} {l.get('unit') or ''}".strip())
        c.drawRightString(450, y, fmt(l["price"]))
        c.drawRightString(W - 55, y, fmt(sign * l["qty"] * l["price"]))
        y -= 16
    y -= 10
    if y < 40 + 16 * len(totals) + 60:
        c.showPage()
        y = H - 80
    for lab, val, bold in totals:
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 11)
        c.drawRightString(450, y, lab)
        c.drawRightString(W - 55, y, f"{fmt(val)} {cur}")
        y -= 16
    c.setFont("Helvetica-Oblique", 10)
    c.drawCentredString(W / 2, 60, db.setting("footer"))
    c.save()
    return dest


def _dest(name, dest):
    folder = DOCS_DIR / "Factures"
    folder.mkdir(parents=True, exist_ok=True)
    return Path(dest) if dest else folder / f"{name}.pdf"


def invoice_pdf(db, number, dest=None):
    """Génère le PDF d'une facture (reportlab) et renvoie son chemin."""
    h, lines = db.invoice(number)
    _units(db, lines)
    ht = h["vat_rate"] > 0
    rows = [("Sous-total HT" if ht else "Sous-total", h["subtotal"], False)]
    if h["discount"] > 0 or not ht:
        lab = f"Remise ({h['discount_pct']:g} %)" if h["discount_pct"] else "Remise"
        rows.append((lab, h["discount"], False))
    if ht:
        rows += [("Total HT", h["subtotal"] - h["discount"], False), (f"TVA ({h['vat_rate']:g} %)", h["vat"], False)]
    rows += [("TOTAL TTC" if ht else "TOTAL À PAYER", h["total"], True), ("Montant payé", h["paid"], False),
             ("Reste à payer", h["rest"], True)]
    banner = f"ANNULÉE - avoir {h['credit_number']}" if h["status"] == ANNULEE else None
    return _render_pdf(db, _dest(number, dest), f"FACTURE N° {number}", h["date"], f"Client : {h['client'] or ''}",
                       f"Tél : {h['phone'] or ''}", _modes_txt(db, h), banner, lines, rows)


def credit_pdf(db, number, dest=None):
    """Génère le PDF d'un avoir (annulation d'une facture)."""
    c, h, lines = db.credit_note(number)
    _units(db, lines)
    d = h["date"]
    rows = [("Total de l'avoir", -c["amount"], True), ("Montant à rembourser au client", c["refunded"], True)]
    motif = f"Motif : {c['reason']}" if c.get("reason") else None
    return _render_pdf(db, _dest(number, dest), f"AVOIR N° {number}", c["date"],
                       f"Annulation de la facture {h['number']} du {d[8:10]}/{d[5:7]}/{d[:4]} - Client : {h['client'] or ''}",
                       "", motif, None, lines, rows, sign=-1)


def _units(db, lines):
    units = {r["code"]: r["unit"] or "" for r in db.cx.execute("SELECT code, unit FROM products")}
    for l in lines:
        l["unit"] = units.get(l["code"], "")


def _modes_txt(db, h):
    parts = []
    if (h["paid_base"] or 0) > 0:
        parts.append(f"{h['pay_mode'] if h['pay_mode'] not in ('', CREDIT) else 'Espèces'} {fmt(h['paid_base'])}")
    for p in db.payments(h["number"]):
        parts.append(f"{p.get('mode') or 'Espèces'} {fmt(p['amount'])} le {p['date'][8:10]}/{p['date'][5:7]}")
    if h["rest"] > 0.5:
        parts.append(f"Crédit {fmt(h['rest'])}")
    return ("Paiement : " + " + ".join(parts)) if parts else None


# ---------------------------------------------------------------- ticket de caisse (imprimante thermique)
def ticket_pdf(db, number, dest=None, width_mm=None):
    """Ticket de caisse 58 ou 80 mm (PDF à la largeur du rouleau, hauteur ajustée au contenu)."""
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase.pdfmetrics import stringWidth
    width_mm = int(width_mm or num(db.setting("ticket_width") or 80) or 80)
    width_mm = 58 if width_mm < 70 else 80
    h, lines = db.invoice(number)
    _units(db, lines)
    cur = db.setting("currency")
    W = width_mm * mm
    m = 3 * mm
    fs = 7.2 if width_mm == 58 else 8.5
    lh = fs * 1.35
    font, bold = "Helvetica", "Helvetica-Bold"

    def wrap(txt, size, f=font):
        words, out, line = str(txt).split(), [], ""
        for w in words:
            t = (line + " " + w).strip()
            if stringWidth(t, f, size) <= W - 2 * m:
                line = t
            else:
                if line:
                    out.append(line)
                line = w
        if line:
            out.append(line)
        return out or [""]

    ops = []   # (kind, args) pour calculer la hauteur avant de dessiner

    def center(t, f=font, size=fs):
        for x in wrap(t, size, f):
            ops.append(("c", x, f, size))

    def lr(a, b, f=font, size=fs):
        ops.append(("lr", a, b, f, size))

    def rule():
        ops.append(("rule",))

    center(db.setting("shop"), bold, fs + 2.5)
    center(db.setting("address"))
    center("Tél : " + db.setting("phone"))
    rule()
    d = h["date"]
    lr(f"Facture {number}", f"{d[8:10]}/{d[5:7]}/{d[:4]}", bold)
    if h["client"]:
        lr("Client : " + str(h["client"])[:28], "")
    if h["status"] == ANNULEE:
        center(f"ANNULÉE - avoir {h['credit_number']}", bold)
    rule()
    for l in lines:
        for x in wrap(l["name"], fs):
            ops.append(("l", x, font, fs))
        u = f" {l['unit']}" if l.get("unit") else ""
        lr(f"  {l['qty']:g}{u} x {fmt(l['price'])}", fmt(l["qty"] * l["price"]))
    rule()
    lr("Sous-total", fmt(h["subtotal"]))
    if h["discount"]:
        lr("Remise", "-" + fmt(h["discount"]))
    if h["vat"]:
        lr(f"TVA {h['vat_rate']:g} %", fmt(h["vat"]))
    lr("TOTAL", f"{fmt(h['total'])} {cur}", bold, fs + 1.5)
    lr("Payé", fmt(h["paid"]))
    if h["rest"] > 0.5:
        lr("Reste à payer", fmt(h["rest"]), bold)
    mt = _modes_txt(db, h)
    if mt:
        for x in wrap(mt, fs - 0.5):
            ops.append(("l", x, font, fs - 0.5))
    rule()
    center(db.setting("footer"))
    ops.append(("gap",))
    H = m * 2 + sum((o[3] * 1.35 if o[0] in ("c", "l") else o[4] * 1.35 if o[0] == "lr" else lh * 0.8 if o[0] == "rule" else lh * 2) for o in ops)
    dest = Path(dest) if dest else _dest(f"Ticket_{number}", None)
    c = canvas.Canvas(str(dest), pagesize=(W, H))
    y = H - m
    for o in ops:
        if o[0] == "c":
            y -= o[3] * 1.35
            c.setFont(o[2], o[3])
            c.drawCentredString(W / 2, y, o[1])
        elif o[0] == "l":
            y -= o[3] * 1.35
            c.setFont(o[2], o[3])
            c.drawString(m, y, o[1])
        elif o[0] == "lr":
            y -= o[4] * 1.35
            c.setFont(o[3], o[4])
            c.drawString(m, y, o[1])
            c.drawRightString(W - m, y, o[2])
        elif o[0] == "rule":
            y -= lh * 0.8
            c.setDash(1, 1.5)
            c.line(m, y + lh * 0.35, W - m, y + lh * 0.35)
            c.setDash()
        else:
            y -= lh * 2
    c.save()
    return dest


# ---------------------------------------------------------------- rapport Excel
def report_xlsx(db, rep, dest=None):
    """Exporte le bilan d'une période dans un classeur Excel (Documents\\StockSalimata\\Rapports)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    cur = db.setting("currency")
    wb = Workbook()
    head_fill, head_font = PatternFill("solid", fgColor="0A6E50"), Font(bold=True, color="FFFFFF")
    money = '#,##0 "' + cur + '"'

    def sheet(ws, headers, rows, money_cols=(), widths=None):
        ws.append(headers)
        for c in ws[1]:
            c.fill, c.font = head_fill, head_font
            c.alignment = Alignment(horizontal="center")
        for r in rows:
            ws.append(list(r))
        for col in money_cols:
            for row in ws.iter_rows(min_row=2, min_col=col, max_col=col):
                for c in row:
                    c.number_format = money
        for i, h in enumerate(headers, 1):
            ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, max(12, len(str(h)) + 4))
        ws.freeze_panes = "A2"

    ws = wb.active
    ws.title = "Synthèse"
    fr = lambda d: f"{d[8:10]}/{d[5:7]}/{d[:4]}"
    rows = [("Boutique", db.setting("shop")), ("Période", f"du {fr(rep['d1'])} au {fr(rep['d2'])}"), ("", ""),
            ("Nombre de factures", rep["count"]), ("Chiffre d'affaires TTC", rep["total"]), ("Remises accordées", rep["discount"]),
            ("TVA collectée", rep["vat"]), ("Ventes nettes HT", rep["net"]), ("Coût d'achat estimé", rep["cost"]),
            ("Marge brute estimée", rep["margin"]), ("Panier moyen", rep["avg"]), ("", ""),
            ("Encaissements", rep["cashed"])] + [("   " + k, v) for k, v in rep["modes"].items()] + [
            ("Remboursements (avoirs)", rep["refunded"]), ("Crédits accordés sur la période", rep["credit_given"]),
            ("Total des crédits clients à ce jour", rep["debts_now"]), ("", ""),
            ("Achats fournisseurs", rep["purchases_total"]), ("Payé aux fournisseurs", rep["purchases_paid"])]
    sheet(ws, ["Indicateur", "Valeur"], rows, widths={1: 38, 2: 24})
    for row in ws.iter_rows(min_row=5, min_col=2, max_col=2):
        for c in row:
            if isinstance(c.value, (int, float)) and ws.cell(c.row, 1).value != "Nombre de factures":
                c.number_format = money
    sheet(wb.create_sheet("Ventes par jour"), ["Date", "Chiffre d'affaires"], [(fr(d), v) for d, v in rep["days"]], (2,))
    sheet(wb.create_sheet("Top produits"), ["Code", "Désignation", "Unité", "Quantité", "Montant"],
          [(t["code"], t["name"], t["unit"], t["qty"], t["amount"]) for t in rep["top"]], (5,), {2: 34})
    sheet(wb.create_sheet("Factures"), ["N°", "Date", "Client", "Téléphone", "Total", "Payé", "Reste", "Mode"],
          [(i["number"], fr(i["date"]), i["client"], i["phone"], i["total"], i["paid"], i["rest"], i["pay_mode"]) for i in rep["invoices"]],
          (5, 6, 7), {3: 26})
    sheet(wb.create_sheet("Achats"), ["Date", "Fournisseur", "Code", "Désignation", "Quantité", "Prix unit.", "Montant", "Réglé"],
          [(fr(a["date"]), a.get("supplier") or "", a["code"], a["name"], a["qty"], a["price"], a["qty"] * a["price"],
            a["qty"] * a["price"] if a["paid"] is None else a["paid"]) for a in rep["purchases"]], (6, 7, 8), {2: 22, 4: 30})
    if not dest:
        folder = DOCS_DIR / "Rapports"
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / f"Rapport_{rep['d1']}_{rep['d2']}.xlsx"
    wb.save(dest)
    return Path(dest)


def wa_link(phone, text):
    """Lien WhatsApp (wa.me) ; un numéro sénégalais à 9 chiffres reçoit l'indicatif 221."""
    from urllib.parse import quote
    d = re.sub(r"\D", "", str(phone or ""))
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 9:
        d = "221" + d
    return f"https://wa.me/{d}?text={quote(text)}" if d else None
