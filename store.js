/* Stock Salimata (PWA) - moteur de données.
   Miroir de stock_db.py du logiciel Windows : mêmes règles de calcul, même format d'instantané
   (« stock-salimata-snapshot »), même fusion : les deux versions échangent leurs données via Google Drive. */
(function (root) {
  "use strict";
  const ENTREE = "Entrée", SORTIE = "Sortie", VALIDEE = "VALIDÉE", ANNULEE = "ANNULÉE";
  const SNAP_FORMAT = "stock-salimata-snapshot", EPOCH0 = "1970-01-01T00:00:00.000000Z";
  const LOCAL_ONLY = ["device_id", "pin_hash", "pin_fails", "pin_lock_until"], COUNTERS = { next_number: "prefix", next_credit: "credit_prefix" };
  const DEFAULTS = {
    shop: "Boutique Salimata", address: "Votre adresse, Ville", phone: "77 000 00 00", currency: "FCFA", prefix: "FAC-",
    next_number: "1", threshold: "5", footer: "Merci de votre confiance !", vat_rate: "0", credit_prefix: "AV-",
    next_credit: "1", logo_b64: "", epoch: "0",
  };

  const MODES = ["Espèces", "Wave", "Orange Money", "Free Money", "Carte bancaire", "Chèque", "Virement", "Autre"], CREDIT = "Crédit";
  const AUDIT0 = "0".repeat(64), PIN_TRIES = 5, PIN_LOCKS = [60, 300, 900, 3600];

  class StockError extends Error {}

  // SHA-256 synchrone (journal d'audit chaîné, identique au logiciel Windows)
  function sha256(str) {
    const K = [0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
      0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
      0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
      0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2];
    const bytes = Array.from(new TextEncoder().encode(str)), l = bytes.length * 8;
    bytes.push(0x80); while (bytes.length % 64 !== 56) bytes.push(0);
    for (let i = 7; i >= 0; i--) bytes.push(i >= 4 ? 0 : (l >>> (i * 8)) & 0xff);
    const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19], W = new Array(64);
    const r = (x, n) => (x >>> n) | (x << (32 - n));
    for (let o = 0; o < bytes.length; o += 64) {
      for (let i = 0; i < 16; i++) W[i] = (bytes[o + 4 * i] << 24) | (bytes[o + 4 * i + 1] << 16) | (bytes[o + 4 * i + 2] << 8) | bytes[o + 4 * i + 3];
      for (let i = 16; i < 64; i++) {
        const s0 = r(W[i - 15], 7) ^ r(W[i - 15], 18) ^ (W[i - 15] >>> 3), s1 = r(W[i - 2], 17) ^ r(W[i - 2], 19) ^ (W[i - 2] >>> 10);
        W[i] = (W[i - 16] + s0 + W[i - 7] + s1) | 0;
      }
      let [a, b, c, d, e, f, g_, h] = H;
      for (let i = 0; i < 64; i++) {
        const t1 = (h + (r(e, 6) ^ r(e, 11) ^ r(e, 25)) + ((e & f) ^ (~e & g_)) + K[i] + W[i]) | 0;
        const t2 = ((r(a, 2) ^ r(a, 13) ^ r(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) | 0;
        h = g_; g_ = f; f = e; e = (d + t1) | 0; d = c; c = b; b = a; a = (t1 + t2) | 0;
      }
      H[0] = (H[0] + a) | 0; H[1] = (H[1] + b) | 0; H[2] = (H[2] + c) | 0; H[3] = (H[3] + d) | 0;
      H[4] = (H[4] + e) | 0; H[5] = (H[5] + f) | 0; H[6] = (H[6] + g_) | 0; H[7] = (H[7] + h) | 0;
    }
    return H.map((x) => (x >>> 0).toString(16).padStart(8, "0")).join("");
  }
  const clientKey = (client, phone) => {
    const d = String(phone || "").replace(/\D/g, "");
    return d.length >= 7 ? "tel:" + d.slice(-9) : "nom:" + String(client || "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
  };
  const skey = (s) => String(s || "").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
  function waLink(phone, text) {
    let d = String(phone || "").replace(/\D/g, "");
    if (d.startsWith("00")) d = d.slice(2);
    if (d.length === 9) d = "221" + d;
    return d ? `https://wa.me/${d}?text=${encodeURIComponent(text)}` : null;
  }
  function convertPurchase(p, qty, price, inBuyUnit) {
    const f = (p && p.buy_factor) || 1;
    return inBuyUnit && f !== 1 ? [qty * f, price ? price / f : 0] : [qty, price];
  }

  const now = () => new Date().toISOString().replace("Z", "000Z");   // même format que Python (6 décimales)
  const uid = () => {
    const c = root.crypto;
    if (c && c.randomUUID) return c.randomUUID().replace(/-/g, "");
    let s = ""; for (let i = 0; i < 32; i++) s += Math.floor(Math.random() * 16).toString(16); return s;
  };
  const today = () => { const d = new Date(); const p = (n) => String(n).padStart(2, "0"); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`; };
  const num = (s, nom = "valeur") => {
    if (s === null || s === undefined) return 0;
    if (typeof s === "number") return s;
    const t = String(s).trim().replace(/[   ]/g, "").replace(",", ".");
    if (t === "") return 0;
    const v = Number(t);
    if (!isFinite(v)) throw new StockError(`« ${nom} » doit être un nombre.`);
    return v;
  };
  const rnd = (x) => Math.floor(x + 0.5);
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const fmt = (n) => Math.round(n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const g = (n) => (Math.round(n * 1000) / 1000).toString().replace(".", ",");   // quantité sans zéros inutiles
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const esc = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function computeTotals(subtotal, discount = 0, pct = 0, vatRate = 0) {
    if (pct) discount = rnd(subtotal * pct / 100);
    discount = Math.min(Math.max(discount, 0), subtotal);
    const net = subtotal - discount;
    const vat = vatRate && vatRate > 0 ? rnd(net * vatRate / 100) : 0;
    return { discount, net, vat, total: net + vat };
  }

  // champs ajoutés par des versions plus récentes (ex. Windows 1.4 : unit, barcode, pay_mode, supplier…) : conservés tels quels
  function extra(o) {
    const out = {};
    for (const k in o || {}) if (o[k] !== undefined && o[k] !== null) out[k] = o[k];
    return out;
  }

  async function pbkdf2(pin, salt) {
    const c = (typeof crypto !== "undefined" && crypto.subtle) ? crypto : require("crypto").webcrypto;
    const key = await c.subtle.importKey("raw", new TextEncoder().encode(pin), "PBKDF2", false, ["deriveBits"]);
    const bits = await c.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: new TextEncoder().encode(salt), iterations: 200000 }, key, 256);
    return Array.from(new Uint8Array(bits)).map((b) => b.toString(16).padStart(2, "0")).join("");
  }
  function lockMsg(s) { const m = Math.floor(s / 60), r = s % 60; return `Trop de codes incorrects : réessayez dans ${m ? `${m} min ${String(r).padStart(2, "0")} s` : `${r} s`}.`; }

  function emptyData() {
    const settings = {};
    for (const k in DEFAULTS) settings[k] = { value: DEFAULTS[k], updated_at: EPOCH0 };
    return { products: [], movements: [], invoices: [], credit_notes: [], payments: [], supplier_payments: [], deleted: [], settings, audit: [] };
  }

  class Store {
    constructor(data, onChange, anchor) {
      this.d = data || emptyData();
      if (!this.d.audit) this.d.audit = [];
      this.anchor = anchor || { get: () => this._anchor || null, set: (v) => { this._anchor = v; } };
      for (const k of ["products", "movements", "invoices", "credit_notes", "payments", "supplier_payments", "deleted"]) if (!this.d[k]) this.d[k] = [];
      if (!this.d.settings) this.d.settings = {};
      for (const k in DEFAULTS) if (!this.d.settings[k]) this.d.settings[k] = { value: DEFAULTS[k], updated_at: EPOCH0 };
      this.onChange = onChange || (() => {});
    }
    _save() {
      const A = this.d.audit;
      if (A.length) { const l = A[A.length - 1], cur = this.anchor.get(); if (!cur || cur.n < l.id) this.anchor.set({ n: l.id, hash: l.hash }); }
      this.onChange();
    }

    // ---- réglages
    setting(k) { const s = this.d.settings[k]; return s ? s.value : (DEFAULTS[k] || ""); }
    setSetting(k, v) { this.d.settings[k] = { value: String(v), updated_at: now() }; this._save(); }
    deviceId() { let id = this.setting("device_id"); if (!id) { id = uid(); this.setSetting("device_id", id); } return id; }
    defaultThreshold() { return num(this.setting("threshold")); }

    // ---- produits
    status(stock, threshold) {
      const t = threshold === null || threshold === undefined ? this.defaultThreshold() : threshold;
      return stock <= 0 ? "RUPTURE" : stock <= t ? "À COMMANDER" : "OK";
    }
    products() {
      const st = {};
      for (const m of this.d.movements) st[m.code] = (st[m.code] || 0) + (m.type === ENTREE ? m.qty : m.type === SORTIE ? -m.qty : 0);
      return this.d.products.map((p) => {
        const stock = st[p.code] || 0;
        return Object.assign({}, p, { unit: p.unit || "", buy_unit: p.buy_unit || "", buy_factor: p.buy_factor || 1, barcode: p.barcode || "",
          stock, status: this.status(stock, p.threshold), value: stock * (p.buy || 0) });
      });
    }
    product(code) { return this.products().find((p) => p.code === code) || null; }
    stock(code) { const p = this.product(code); return p ? p.stock : 0; }
    findScan(text) {
      const t = String(text || "").trim();
      if (!t) return null;
      const ps = this.d.products.slice().sort((a, b) => cmp(a.code, b.code));
      const p = ps.find((x) => x.barcode && x.barcode === t) || ps.find((x) => x.code === t || x.code.toUpperCase() === t.toUpperCase());
      return p ? this.product(p.code) : null;
    }
    _checkExtra(code, x) {
      x = x || {};
      const f = x.buy_factor === undefined || x.buy_factor === null || x.buy_factor === "" ? 1 : Number(x.buy_factor);
      if (!(f > 0)) throw new StockError("Le nombre d'unités par unité d'achat doit être supérieur à 0.");
      const barcode = String(x.barcode || "").trim();
      if (barcode) { const o = this.d.products.find((p) => p.barcode === barcode && p.code !== code); if (o) throw new StockError(`Ce code-barres est déjà utilisé par le produit ${o.code}.`); }
      return { unit: String(x.unit || "").trim(), buy_unit: String(x.buy_unit || "").trim(), buy_factor: f, barcode };
    }
    addProduct(code, name, category = "", buy = 0, sell = 0, initial = 0, threshold = null, extras = null) {
      code = String(code).trim(); name = String(name).trim();
      if (!code || !name) throw new StockError("Le code et la désignation sont obligatoires.");
      if (this.d.products.some((p) => p.code === code)) throw new StockError(`Le code ${code} existe déjà.`);
      const x = this._checkExtra(code, extras);
      const t = now();
      this.d.products.push(Object.assign({ code, name, category, buy, sell, threshold, updated_at: t }, x));
      this.d.deleted = this.d.deleted.filter((x) => !(x.kind === "product" && x.key === code));
      if (initial && initial > 0)
        this.d.movements.push({ uid: uid(), date: today(), type: ENTREE, code, qty: initial, price: buy, ref: "Stock initial", note: "", ref_uid: null, updated_at: t, supplier: "", paid: null, pay_mode: "" });
      this._save();
    }
    updateProduct(code, name, category, buy, sell, threshold, extras = null) {
      if (!String(name).trim()) throw new StockError("La désignation est obligatoire.");
      const p = this.d.products.find((x) => x.code === code);
      if (!p) throw new StockError("Produit introuvable.");
      const x = extras ? this._checkExtra(code, extras) : {};
      const diff = [["Désignation", p.name, name], ["Prix d'achat", fmt(p.buy || 0), fmt(buy)], ["Prix de vente", fmt(p.sell || 0), fmt(sell)],
        ["Seuil", p.threshold === null || p.threshold === undefined ? "None" : String(p.threshold), threshold === null || threshold === undefined ? "None" : String(threshold)]]
        .filter(([, a, b]) => String(a) !== String(b)).map(([l, a, b]) => `${l} : ${a} → ${b}`);
      Object.assign(p, { name, category, buy, sell, threshold, updated_at: now() }, x);
      if (diff.length) this.audit("Produit modifié", `${code} — ${diff.join(" ; ")}`, false);
      this._save();
    }
    deleteProduct(code) {
      if (this.d.movements.some((m) => m.code === code && m.ref !== "Stock initial"))
        throw new StockError("Ce produit a des mouvements enregistrés : suppression impossible (historique conservé).");
      const nom = (this.d.products.find((p) => p.code === code) || {}).name || "";
      this.d.movements = this.d.movements.filter((m) => m.code !== code);
      this.d.products = this.d.products.filter((p) => p.code !== code);
      this.d.deleted = this.d.deleted.filter((x) => !(x.kind === "product" && x.key === code));
      this.d.deleted.push({ kind: "product", key: code, deleted_at: now() });
      this.audit("Produit supprimé", `${code} (${nom})`, false);
      this._save();
    }

    // ---- mouvements
    /** opts : { supplier, paid, pay_mode } pour un achat chez un fournisseur (paid = montant réglé à la livraison, null = tout réglé). */
    addMovement(typ, code, qty, price = 0, ref = "", note = "", date = null, refUid = null, save = true, opts = null) {
      const p = this.product(code);
      if (!p) throw new StockError(`Code produit inconnu : ${code}`);
      if (!(qty > 0)) throw new StockError("La quantité doit être supérieure à 0.");
      if (typ === SORTIE && qty > p.stock) throw new StockError(`Stock insuffisant pour ${p.name} (disponible : ${g(p.stock)}, demandé : ${g(qty)}).`);
      if (!(price > 0)) price = typ === SORTIE ? p.sell : p.buy;
      const o = opts || {}, supplier = String(o.supplier || "").trim(), paid = o.paid === undefined || o.paid === null || o.paid === "" ? null : Number(o.paid);
      if (paid !== null) {
        if (!supplier) throw new StockError("Indiquez le fournisseur pour un achat non réglé.");
        if (!(paid >= 0) || paid > qty * price + 0.5) throw new StockError("Le montant réglé au fournisseur est invalide.");
      }
      this.d.movements.push({ uid: uid(), date: date || today(), type: typ, code, qty, price, ref, note, ref_uid: refUid, updated_at: now(), supplier, paid, pay_mode: o.pay_mode || "" });
      if (typ === SORTIE && !ref && !refUid) this.audit("Sortie manuelle de stock", `${code} (${p.name}) : ${g(qty)} × ${fmt(price)}` + (note ? ` — ${note}` : ""), false);
      if (save) this._save();
    }
    movements(limit = 500) {
      const names = {}; for (const p of this.d.products) names[p.code] = p.name;
      return this.d.movements.slice().sort((a, b) => cmp(b.date, a.date) || cmp(b.updated_at || "", a.updated_at || ""))
        .slice(0, limit).map((m) => Object.assign({}, m, { name: names[m.code] || "", amount: m.qty * m.price }));
    }

    // ---- factures
    nextNumber() { return this.setting("prefix") + String(Math.trunc(num(this.setting("next_number")))).padStart(4, "0"); }
    nextCreditNumber() { return this.setting("credit_prefix") + String(Math.trunc(num(this.setting("next_credit")))).padStart(4, "0"); }
    _unique(number, taken) {
      for (const suf of "BCDEFGHIJKLMNOPQRSTUVWXYZ") if (!taken.has(`${number}-${suf}`)) return `${number}-${suf}`;
      let i = 2; while (taken.has(`${number}-${i}`)) i++; return `${number}-${i}`;
    }
    createInvoice(client, phone, lines, discount = 0, paid = 0, date = null, pct = 0, vatRate = 0, payMode = "Espèces") {
      if (!lines.length) throw new StockError("La facture est vide.");
      const need = {};
      for (const l of lines) need[l.code] = (need[l.code] || 0) + l.qty;
      for (const code in need) {
        const p = this.product(code);
        if (!p) throw new StockError(`Code produit inconnu : ${code}`);
        if (need[code] > p.stock) throw new StockError(`Stock insuffisant pour ${p.name} (disponible : ${g(p.stock)}).`);
      }
      const subtotal = lines.reduce((s, l) => s + l.qty * l.price, 0);
      if (pct < 0 || pct > 100) throw new StockError("La remise en pourcentage doit être comprise entre 0 et 100.");
      if (vatRate < 0 || vatRate > 100) throw new StockError("Le taux de TVA doit être compris entre 0 et 100.");
      if (discount < 0 || (!pct && discount > subtotal)) throw new StockError("La remise est invalide.");
      const t = computeTotals(subtotal, discount, pct, vatRate);
      if (paid < 0 || paid > t.total) throw new StockError("Le montant payé dépasse le total à payer.");
      const number = this.nextNumber(), id = uid(), d = date || today();
      if (paid <= 0 && t.total > 0) payMode = CREDIT;
      const snapshot = clone(this.d);
      try {
        for (const l of lines) this.addMovement(SORTIE, l.code, l.qty, l.price, number, `Client : ${client}`, d, id, false);
        this.d.invoices.push({
          number, date: d, client, phone, subtotal, discount: t.discount, paid, discount_pct: pct || 0, vat_rate: vatRate || 0, vat: t.vat,
          status: VALIDEE, credit_number: null, cancelled_date: null, uid: id, updated_at: now(), pay_mode: payMode || "",
          lines: lines.map((l) => ({ code: l.code, name: l.name, qty: l.qty, price: l.price })),
        });
        this.d.settings.next_number = { value: String(Math.trunc(num(this.setting("next_number"))) + 1), updated_at: now() };
      } catch (e) { this.d = snapshot; throw e; }
      this._save();
      return number;
    }
    _inv(r) {
      const extra = this.d.payments.filter((p) => p.invoice_uid === r.uid).reduce((s, p) => s + p.amount, 0);
      const d = Object.assign({}, r);
      d.vat = d.vat || 0; d.discount_pct = d.discount_pct || 0; d.vat_rate = d.vat_rate || 0; d.status = d.status || VALIDEE; d.pay_mode = d.pay_mode || "";
      d.paid_base = d.paid || 0; d.paid = d.paid_base + extra;
      d.total = d.subtotal - d.discount + d.vat;
      d.rest = d.status === ANNULEE ? 0 : d.total - d.paid;
      return d;
    }
    invoices() { return this.d.invoices.map((r) => this._inv(r)).sort((a, b) => cmp(b.date, a.date) || cmp(b.number, a.number)); }
    invoice(number) {
      const h = this.d.invoices.find((i) => i.number === number);
      if (!h) throw new StockError("Facture introuvable.");
      return [this._inv(h), h.lines.map((l) => Object.assign({}, l))];
    }
    payInvoice(number, amount, mode = "Espèces", save = true) {
      const [h] = this.invoice(number);
      if (h.status === ANNULEE) throw new StockError("Cette facture est annulée : aucun encaissement possible.");
      if (!(amount > 0)) throw new StockError("Le montant doit être supérieur à 0.");
      if (amount - h.rest > 0.5) throw new StockError("Le montant dépasse le reste à payer.");
      this.d.payments.push({ uid: uid(), invoice_uid: h.uid, number, amount, date: today(), updated_at: now(), mode: mode || "" });
      this.d.invoices.find((i) => i.number === number).updated_at = now();
      this.audit("Encaissement", `${number} : ${fmt(amount)} (${mode || "-"})`, false);
      if (save) this._save();
    }
    payments(number = null) {
      return this.d.payments.filter((p) => !number || p.number === number).slice().sort((a, b) => cmp(a.date, b.date));
    }
    paymentText(h) {
      const parts = [];
      if ((h.paid_base || 0) > 0) parts.push(`${h.pay_mode && h.pay_mode !== CREDIT ? h.pay_mode : "Espèces"} ${fmt(h.paid_base)}`);
      for (const p of this.payments(h.number)) parts.push(`${p.mode || "Espèces"} ${fmt(p.amount)} le ${p.date.slice(8, 10)}/${p.date.slice(5, 7)}`);
      if (h.rest > 0.5) parts.push(`Crédit ${fmt(h.rest)}`);
      return parts.length ? "Paiement : " + parts.join(" + ") : "";
    }

    // ---- clients et crédits
    clients() {
      const out = {};
      for (const i of this.invoices().slice().sort((a, b) => cmp(a.date, b.date) || cmp(a.number, b.number))) {
        if (i.status !== VALIDEE || !(String(i.client || "").trim() || String(i.phone || "").trim())) continue;
        const k = clientKey(i.client, i.phone);
        const c = out[k] = out[k] || { key: k, client: "", phone: "", invoices: 0, total: 0, paid: 0, rest: 0, last: "", oldest_unpaid: "" };
        c.client = i.client || c.client; c.phone = i.phone || c.phone; c.invoices++; c.total += i.total; c.paid += i.paid; c.rest += Math.max(i.rest, 0); c.last = i.date;
        if (i.rest > 0.5 && !c.oldest_unpaid) c.oldest_unpaid = i.date;
      }
      return Object.values(out).sort((a, b) => b.rest - a.rest || a.client.toLowerCase().localeCompare(b.client.toLowerCase()));
    }
    clientInvoices(key) { return this.invoices().filter((i) => i.status === VALIDEE && clientKey(i.client, i.phone) === key); }
    payClient(key, amount, mode = "Espèces") {
      if (!(amount > 0)) throw new StockError("Le montant doit être supérieur à 0.");
      const unpaid = this.clientInvoices(key).filter((i) => i.rest > 0.5).sort((a, b) => cmp(a.date, b.date) || cmp(a.number, b.number));
      const dette = unpaid.reduce((s, i) => s + i.rest, 0);
      if (amount - dette > 0.5) throw new StockError(`Le montant dépasse la dette du client (${fmt(dette)}).`);
      const snapshot = clone(this.d), done = [];
      let reste = amount;
      try {
        for (const i of unpaid) { if (reste <= 0) break; const a = Math.min(reste, i.rest); this.payInvoice(i.number, a, mode, false); done.push([i.number, a]); reste -= a; }
      } catch (e) { this.d = snapshot; throw e; }
      this._save();
      return done;
    }
    reminderText(c) {
      const cur = this.setting("currency"), det = this.clientInvoices(c.key).filter((i) => i.rest > 0.5).sort((a, b) => cmp(a.date, b.date) || cmp(a.number, b.number))
        .slice(0, 8).map((i) => `- Facture ${i.number} du ${i.date.slice(8, 10)}/${i.date.slice(5, 7)}/${i.date.slice(0, 4)} : ${fmt(i.rest)} ${cur}`).join("\n");
      return `Bonjour ${c.client},\n${this.setting("shop")} vous rappelle que votre solde à régler est de ${fmt(c.rest)} ${cur}.\n${det}\nMerci de votre confiance.`;
    }

    // ---- fournisseurs
    suppliers() {
      const out = {};
      const get = (name) => { const k = skey(name); return out[k] = out[k] || { key: k, supplier: name, purchases: 0, paid: 0, rest: 0, last: "" }; };
      for (const m of this.d.movements.slice().sort((a, b) => cmp(a.date, b.date))) {
        if (m.type !== ENTREE || !String(m.supplier || "").trim()) continue;
        const s = get(m.supplier), amt = m.qty * m.price;
        s.supplier = m.supplier; s.purchases += amt; s.paid += m.paid === null || m.paid === undefined ? amt : m.paid; if (m.date > s.last) s.last = m.date;
      }
      for (const p of this.d.supplier_payments || []) { const s = get(p.supplier); s.paid += p.amount; if (p.date > s.last) s.last = p.date; }
      for (const s of Object.values(out)) s.rest = Math.round((s.purchases - s.paid) * 100) / 100;
      return Object.values(out).sort((a, b) => b.rest - a.rest || a.supplier.toLowerCase().localeCompare(b.supplier.toLowerCase()));
    }
    supplierNames() { return this.suppliers().map((s) => s.supplier).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())); }
    paySupplier(supplier, amount, mode = "Espèces", note = "") {
      const k = skey(supplier), s = this.suppliers().find((x) => x.key === k);
      if (!s) throw new StockError("Fournisseur inconnu.");
      if (!(amount > 0)) throw new StockError("Le montant doit être supérieur à 0.");
      if (amount - s.rest > 0.5) throw new StockError(`Le montant dépasse la dette envers ce fournisseur (${fmt(s.rest)}).`);
      this.d.supplier_payments.push({ uid: uid(), supplier: s.supplier, amount, date: today(), mode: mode || "", note: note || "", updated_at: now() });
      this.audit("Paiement fournisseur", `${s.supplier} : ${fmt(amount)} (${mode || "-"})`, false);
      this._save();
    }
    supplierHistory(supplier) {
      const k = skey(supplier), names = {}, rows = [];
      for (const p of this.d.products) names[p.code] = p.name;
      for (const m of this.d.movements) if (m.type === ENTREE && skey(m.supplier) === k && k) {
        const amt = m.qty * m.price;
        rows.push({ date: m.date, kind: "Achat", label: `${names[m.code] || m.code} x ${g(m.qty)}` + (m.ref ? ` (${m.ref})` : ""), amount: amt, paid: m.paid === null || m.paid === undefined ? amt : m.paid, mode: m.pay_mode || "" });
      }
      for (const p of this.d.supplier_payments || []) if (skey(p.supplier) === k) rows.push({ date: p.date, kind: "Règlement", label: p.note || "", amount: 0, paid: p.amount, mode: p.mode || "" });
      return rows.sort((a, b) => cmp(a.date, b.date));
    }
    cancelInvoice(number, reason = "") {
      const [h, lines] = this.invoice(number);
      if (h.status === ANNULEE) throw new StockError("Cette facture est déjà annulée.");
      const cn = this.nextCreditNumber(), date = today(), cuid = uid();
      const snapshot = clone(this.d);
      try {
        for (const l of lines) this.addMovement(ENTREE, l.code, l.qty, 0, cn, `Annulation de ${number}`, date, cuid, false);
        this.d.credit_notes.push({ number: cn, date, invoice_number: number, amount: h.total, refunded: h.paid, reason, uid: cuid, invoice_uid: h.uid, updated_at: now() });
        Object.assign(this.d.invoices.find((i) => i.number === number), { status: ANNULEE, credit_number: cn, cancelled_date: date, updated_at: now() });
        this.d.settings.next_credit = { value: String(Math.trunc(num(this.setting("next_credit"))) + 1), updated_at: now() };
        this.audit("Facture annulée", `${number} (${fmt(h.total)}) par l'avoir ${cn}` + (reason ? ` — motif : ${reason}` : ""), false);
      } catch (e) { this.d = snapshot; throw e; }
      this._save();
      return cn;
    }
    creditNotes() { return this.d.credit_notes.slice().sort((a, b) => cmp(b.date, a.date) || cmp(b.number, a.number)); }
    creditNote(number) {
      const c = this.d.credit_notes.find((x) => x.number === number);
      if (!c) throw new StockError("Avoir introuvable.");
      const [h, lines] = this.invoice(c.invoice_number);
      return [Object.assign({}, c), h, lines];
    }

    stats() {
      const ps = this.products(), inv = this.invoices().filter((i) => i.status === VALIDEE);
      const d = today(), m = d.slice(0, 7), sum = (a) => a.reduce((s, x) => s + x, 0);
      return {
        products: ps.length, stock_value: sum(ps.map((p) => p.value)),
        ruptures: ps.filter((p) => p.status === "RUPTURE").length, to_order: ps.filter((p) => p.status === "À COMMANDER").length,
        sales_day: sum(inv.filter((i) => i.date === d).map((i) => i.total)), sales_month: sum(inv.filter((i) => i.date.startsWith(m)).map((i) => i.total)),
        unpaid: sum(inv.map((i) => i.rest)), supplier_debt: sum(this.suppliers().map((s) => Math.max(s.rest, 0))),
      };
    }

    report(d1, d2) {
      const inside = (d) => d1 <= (d || "") && (d || "") <= d2;
      const allinv = this.invoices(), inv = allinv.filter((i) => inside(i.date) && i.status === VALIDEE);
      const P = {}; for (const p of this.products()) P[p.code] = p;
      let cost = 0; const top = {}, days = {};
      for (const i of inv) {
        days[i.date] = (days[i.date] || 0) + i.total;
        for (const l of (this.d.invoices.find((x) => x.uid === i.uid) || { lines: [] }).lines) {
          cost += l.qty * ((P[l.code] || {}).buy || 0);
          const t = top[l.code] = top[l.code] || { code: l.code, name: l.name, unit: (P[l.code] || {}).unit || "", qty: 0, amount: 0 };
          t.qty += l.qty; t.amount += l.qty * l.price;
        }
      }
      const sum = (a) => a.reduce((s, x) => s + x, 0), modes = {};
      for (const i of allinv) if (inside(i.date) && (i.paid_base || 0) > 0) { const m = i.pay_mode && i.pay_mode !== CREDIT ? i.pay_mode : "Espèces"; modes[m] = (modes[m] || 0) + i.paid_base; }
      for (const p of this.d.payments) if (inside(p.date)) { const m = p.mode || "Espèces"; modes[m] = (modes[m] || 0) + p.amount; }
      const cns = this.d.credit_notes.filter((c) => inside(c.date)), cnU = new Set(this.d.credit_notes.map((c) => c.uid));
      const achats = this.movements(1e9).filter((m) => m.type === ENTREE && m.ref !== "Stock initial" && inside(m.date) && !cnU.has(m.ref_uid));
      const sp = (this.d.supplier_payments || []).filter((x) => inside(x.date));
      const net = sum(inv.map((i) => i.subtotal - i.discount));
      return {
        d1, d2, invoices: inv, count: inv.length, subtotal: sum(inv.map((i) => i.subtotal)), discount: sum(inv.map((i) => i.discount)), net,
        vat: sum(inv.map((i) => i.vat)), total: sum(inv.map((i) => i.total)), cost, margin: net - cost, avg: inv.length ? sum(inv.map((i) => i.total)) / inv.length : 0,
        modes: Object.fromEntries(Object.entries(modes).sort((a, b) => b[1] - a[1])), cashed: sum(Object.values(modes)),
        refunded: sum(cns.map((c) => c.refunded || 0)), credit_notes: cns, credit_given: sum(inv.map((i) => Math.max(i.rest, 0))),
        debts_now: sum(allinv.filter((i) => i.status === VALIDEE).map((i) => Math.max(i.rest, 0))),
        purchases: achats, purchases_total: sum(achats.map((a) => a.qty * a.price)),
        purchases_paid: sum(achats.map((a) => (a.paid === null || a.paid === undefined ? a.qty * a.price : a.paid))) + sum(sp.map((x) => x.amount)),
        supplier_payments: sp, top: Object.values(top).sort((a, b) => b.amount - a.amount), days: Object.entries(days).sort(),
      };
    }

    // ---- journal d'audit (propre à cet appareil : jamais synchronisé ni effacé)
    audit(action, detail = "", save = true) {
      const A = this.d.audit, prev = A.length ? A[A.length - 1].hash : AUDIT0;
      const d = new Date(), p = (n) => String(n).padStart(2, "0");
      const ts = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
      const device = this.deviceId().slice(0, 8);
      detail = String(detail || "").slice(0, 2000);
      const hash = sha256([prev, ts, device, action, detail].join("\x1f"));
      const id = (A.length ? A[A.length - 1].id : 0) + 1;
      A.push({ id, ts, device, action, detail, prev, hash });
      if (save) this._save();
    }
    auditRows() { return this.d.audit.slice().reverse(); }
    verifyAudit() {
      let prev = AUDIT0, last = null;
      for (const r of this.d.audit) {
        if (r.prev !== prev || sha256([prev, r.ts, r.device, r.action, r.detail].join("\x1f")) !== r.hash)
          return [false, `Journal MODIFIÉ : la ligne n° ${r.id} (${r.ts}, ${r.action}) a été retouchée ou une ligne avant elle a été supprimée.`];
        prev = r.hash; last = r;
      }
      const a = this.anchor.get();
      if (a && !last) return [false, "Journal VIDÉ : le témoin indique des lignes, mais le journal est vide."];
      if (a && last) {
        if (a.n > last.id) return [false, `Journal TRONQUÉ : les dernières lignes (après la n° ${last.id}) ont été supprimées.`];
        if (a.n === last.id && a.hash !== last.hash) return [false, "Journal MODIFIÉ : la dernière ligne ne correspond pas au témoin."];
      }
      return [true, `Journal intact : ${this.d.audit.length} ligne(s) vérifiée(s).`];
    }

    // ---- code PIN du gérant (empreinte PBKDF2, blocage progressif)
    pinIsSet() { return !!this.setting("pin_hash"); }
    pinLockedFor(nowMs = Date.now()) {
      const until = Number(this.setting("pin_lock_until") || 0), left = until - nowMs;
      if (!(left > 0)) return 0;
      const n = Math.floor(Number(this.setting("pin_fails") || 0) / PIN_TRIES);
      return Math.ceil(Math.min(left, PIN_LOCKS[Math.min(Math.max(n, 1), PIN_LOCKS.length) - 1] * 1000) / 1000);
    }
    pinFailsLeft() { return PIN_TRIES - (Number(this.setting("pin_fails") || 0) % PIN_TRIES); }
    _pinFail(nowMs) {
      const n = Number(this.setting("pin_fails") || 0) + 1;
      this.d.settings.pin_fails = { value: String(n), updated_at: now() };
      this.audit("PIN incorrect", `Essai n° ${n}`, false);
      if (n % PIN_TRIES === 0) {
        const s = PIN_LOCKS[Math.min(n / PIN_TRIES, PIN_LOCKS.length) - 1];
        this.d.settings.pin_lock_until = { value: String(nowMs + s * 1000), updated_at: now() };
        this.audit("PIN bloqué", `${n} erreurs : blocage de ${s / 60} min`, false);
      }
      this._save();
    }
    _pinReset() { this.d.settings.pin_fails = { value: "0", updated_at: now() }; this.d.settings.pin_lock_until = { value: "", updated_at: now() }; }
    async setPin(pin) {
      pin = String(pin || "").trim();
      if (!pin) { this.d.settings.pin_hash = { value: "", updated_at: now() }; this._pinReset(); this.audit("Code PIN supprimé"); return; }
      if (!/^\d{4,8}$/.test(pin)) throw new StockError("Le code PIN doit contenir 4 à 8 chiffres.");
      if (new Set(pin).size === 1 || ["1234", "12345", "123456", "1234567", "12345678"].includes(pin)) throw new StockError("Ce code PIN est trop facile à deviner. Choisissez-en un autre.");
      const salt = uid();
      this.d.settings.pin_hash = { value: `pbkdf2-200k$${salt}$${await pbkdf2(pin, salt)}`, updated_at: now() };
      this._pinReset(); this.audit("Code PIN modifié");
    }
    async checkPin(pin, nowMs = Date.now()) {
      const v = this.setting("pin_hash");
      if (!v) return true;
      const left = this.pinLockedFor(nowMs);
      if (left) throw new StockError(lockMsg(left));
      const [, salt, h] = v.split("$");
      if ((await pbkdf2(String(pin || "").trim(), salt)) === h) { this._pinReset(); this._save(); return true; }
      this._pinFail(nowMs);
      return false;
    }

    // ---- effacement / synchronisation
    _wipe() { for (const k of ["products", "movements", "invoices", "credit_notes", "payments", "supplier_payments", "deleted"]) this.d[k] = []; }
    reset() {
      const epoch = Math.trunc(num(this.setting("epoch"))) + 1, t = now();
      this._wipe();
      for (const [k, v] of [["next_number", "1"], ["next_credit", "1"], ["epoch", String(epoch)]]) this.d.settings[k] = { value: v, updated_at: t };
      this.audit("Toutes les données effacées", `Nouvelle époque ${epoch}`, false);
      this._save();
    }
    exportSnapshot() {
      const settings = {};
      for (const k in this.d.settings) if (!LOCAL_ONLY.includes(k)) settings[k] = { value: this.d.settings[k].value, updated_at: this.d.settings[k].updated_at || EPOCH0 };
      return clone({
        format: SNAP_FORMAT, version: 3, exported_at: now(), device: this.deviceId(), epoch: Math.trunc(num(this.setting("epoch"))),
        products: this.d.products, movements: this.d.movements, invoices: this.d.invoices, credit_notes: this.d.credit_notes,
        payments: this.d.payments, supplier_payments: this.d.supplier_payments || [], deleted: this.d.deleted, settings,
      });
    }
    willReplace(snap) { return Math.trunc(snap.epoch || 0) > Math.trunc(num(this.setting("epoch"))); }
    mergeSnapshot(snap, replace = false) {
      if (!snap || snap.format !== SNAP_FORMAT) throw new StockError("Le fichier de synchronisation n'est pas valide.");
      const stats = { products: 0, movements: 0, invoices: 0, payments: 0, credit_notes: 0, supplier_payments: 0, renamed: [], replaced: false, skipped: false };
      const localEpoch = Math.trunc(num(this.setting("epoch"))), remoteEpoch = Math.trunc(snap.epoch || 0);
      if (remoteEpoch < localEpoch && !replace) { stats.skipped = true; return stats; }
      const backup = clone(this.d);
      try {
        if (replace || remoteEpoch > localEpoch) {
          this._wipe();
          for (const k in COUNTERS) this.d.settings[k] = { value: "1", updated_at: now() };
          stats.replaced = true;
          this.audit("Données remplacées", replace ? "Restauration depuis le compte Google" : "Effacement fait sur un autre appareil", false);
        }
        this._merge(clone(snap), stats);
        if (remoteEpoch > localEpoch) this.d.settings.epoch = { value: String(remoteEpoch), updated_at: now() };
      } catch (e) { this.d = backup; throw e; }
      this._save();
      return stats;
    }
    _renameInvoice(old, nw, id) {
      const D = this.d;
      D.invoices.find((i) => i.uid === id).number = nw;
      for (const p of D.payments) if (p.invoice_uid === id) p.number = nw;
      for (const m of D.movements) if (m.ref_uid === id || (!m.ref_uid && m.ref === old)) m.ref = nw;
      for (const c of D.credit_notes) if (c.invoice_uid === id) c.invoice_number = nw;
    }
    _merge(snap, st) {
      const D = this.d;
      // --- produits
      const localP = new Map(D.products.map((p) => [p.code, p]));
      const tomb = new Map(D.deleted.filter((x) => x.kind === "product").map((x) => [x.key, x.deleted_at]));
      const remoteUsed = new Set((snap.movements || []).filter((m) => m.ref !== "Stock initial").map((m) => m.code));
      for (const p of snap.products || []) {
        const cur = localP.get(p.code), up = p.updated_at || EPOCH0;
        if (!cur) {
          const td = tomb.get(p.code);
          if (td && td > up && !remoteUsed.has(p.code)) continue;
          const np = Object.assign({}, p, { code: p.code, name: p.name, category: p.category || "", buy: p.buy || 0, sell: p.sell || 0, threshold: p.threshold === undefined ? null : p.threshold, updated_at: up });
          D.products.push(np); localP.set(p.code, np);
          D.deleted = D.deleted.filter((x) => !(x.kind === "product" && x.key === p.code));
          st.products++;
        } else if (up > (cur.updated_at || EPOCH0)) {
          Object.assign(cur, extra(p), { name: p.name, category: p.category || "", buy: p.buy || 0, sell: p.sell || 0, threshold: p.threshold === undefined ? null : p.threshold, updated_at: up });
          st.products++;
        }
      }
      // --- factures
      const localInv = new Map(D.invoices.map((i) => [i.uid, i]));
      const numbers = new Set(D.invoices.map((i) => i.number));
      const renamedInv = {}, renameNum = {};
      for (const inv of snap.invoices || []) {
        const cur = localInv.get(inv.uid);
        if (!cur) {
          let number = inv.number;
          if (numbers.has(number)) {
            const clash = D.invoices.find((i) => i.number === number);
            if (cmp(inv.date, clash.date) < 0 || (inv.date === clash.date && inv.uid < clash.uid)) {
              const nw = this._unique(number, numbers);
              this._renameInvoice(number, nw, clash.uid);
              numbers.add(nw); st.renamed.push([number, nw]);
            } else {
              number = this._unique(number, numbers);
              renamedInv[inv.uid] = number; renameNum[inv.number] = number; st.renamed.push([inv.number, number]);
            }
          }
          numbers.add(number);
          const ni = Object.assign(extra(inv), {
            number, date: inv.date, client: inv.client || "", phone: inv.phone || "", subtotal: inv.subtotal, discount: inv.discount, paid: inv.paid,
            discount_pct: inv.discount_pct || 0, vat_rate: inv.vat_rate || 0, vat: inv.vat || 0, status: inv.status || VALIDEE,
            credit_number: inv.credit_number || null, cancelled_date: inv.cancelled_date || null, uid: inv.uid, updated_at: inv.updated_at || EPOCH0,
            lines: (inv.lines || []).map((l) => ({ code: l.code, name: l.name, qty: l.qty, price: l.price })),
          });
          D.invoices.push(ni); localInv.set(ni.uid, ni); st.invoices++;
        } else if (inv.status === ANNULEE && (cur.status || VALIDEE) !== ANNULEE) {
          Object.assign(cur, { status: ANNULEE, credit_number: inv.credit_number || null, cancelled_date: inv.cancelled_date || null, updated_at: inv.updated_at || now() });
          st.invoices++;
        }
      }
      // --- avoirs
      const localCn = new Set(D.credit_notes.map((c) => c.uid));
      const cnumbers = new Set(D.credit_notes.map((c) => c.number));
      const renamedCn = {};
      for (const c of snap.credit_notes || []) {
        if (localCn.has(c.uid)) continue;
        let number = c.number;
        if (cnumbers.has(number)) {
          const clash = D.credit_notes.find((x) => x.number === number);
          if (cmp(c.date, clash.date) < 0 || (c.date === clash.date && c.uid < clash.uid)) {
            const nw = this._unique(number, cnumbers);
            clash.number = nw;
            for (const i of D.invoices) if (i.uid === clash.invoice_uid && i.credit_number === number) i.credit_number = nw;
            for (const m of D.movements) if (m.ref_uid === clash.uid) m.ref = nw;
            cnumbers.add(nw); st.renamed.push([number, nw]);
          } else {
            number = this._unique(number, cnumbers); renamedCn[c.uid] = number; st.renamed.push([c.number, number]);
          }
        }
        cnumbers.add(number);
        D.credit_notes.push({ number, date: c.date, invoice_number: renameNum[c.invoice_number] || c.invoice_number, amount: c.amount, refunded: c.refunded,
          reason: c.reason || "", uid: c.uid, invoice_uid: c.invoice_uid || null, updated_at: c.updated_at || EPOCH0 });
        localCn.add(c.uid); st.credit_notes++;
      }
      // --- mouvements
      const localM = new Set(D.movements.map((m) => m.uid));
      const remoteP = new Map((snap.products || []).map((p) => [p.code, p]));
      for (const m of snap.movements || []) {
        if (localM.has(m.uid)) continue;
        let ref = m.ref || "";
        if (m.ref_uid && renamedInv[m.ref_uid]) ref = renamedInv[m.ref_uid];
        else if (m.ref_uid && renamedCn[m.ref_uid]) ref = renamedCn[m.ref_uid];
        if (!D.products.some((p) => p.code === m.code)) {
          const p = remoteP.get(m.code) || { name: m.code };
          D.products.push(Object.assign(extra(p), { code: m.code, name: p.name, category: p.category || "", buy: p.buy || 0, sell: p.sell || 0, threshold: p.threshold === undefined ? null : p.threshold, updated_at: p.updated_at || EPOCH0 }));
          D.deleted = D.deleted.filter((x) => !(x.kind === "product" && x.key === m.code));
        }
        D.movements.push(Object.assign(extra(m), { uid: m.uid, ref_uid: m.ref_uid || null, date: m.date, type: m.type, code: m.code, qty: m.qty, price: m.price, ref, note: m.note || "", updated_at: m.updated_at || EPOCH0 }));
        localM.add(m.uid); st.movements++;
      }
      // --- paiements
      const localPay = new Set(D.payments.map((p) => p.uid));
      for (const pay of snap.payments || []) {
        if (localPay.has(pay.uid)) continue;
        const inv = D.invoices.find((i) => i.uid === pay.invoice_uid);
        if (!inv) continue;
        D.payments.push(Object.assign(extra(pay), { uid: pay.uid, invoice_uid: pay.invoice_uid, number: inv.number, amount: pay.amount, date: pay.date, updated_at: pay.updated_at || EPOCH0, mode: pay.mode || "" }));
        localPay.add(pay.uid); st.payments++;
      }
      // --- règlements fournisseurs (logiciel Windows 1.4) : conservés et renvoyés tels quels
      D.supplier_payments = D.supplier_payments || [];
      const localSp = new Set(D.supplier_payments.map((x) => x.uid));
      for (const sp of snap.supplier_payments || []) {
        if (!sp.uid || localSp.has(sp.uid)) continue;
        D.supplier_payments.push(clone(sp)); localSp.add(sp.uid); st.supplier_payments++;
      }
      // --- facture annulée deux fois : on garde le premier avoir
      const byInv = {};
      for (const c of D.credit_notes) if (c.invoice_uid) (byInv[c.invoice_uid] = byInv[c.invoice_uid] || []).push(c);
      for (const id in byInv) {
        const notes = byInv[id].sort((a, b) => cmp(a.date, b.date) || cmp(a.uid, b.uid));
        for (const n of notes.slice(1)) {
          D.movements = D.movements.filter((m) => m.ref_uid !== n.uid);
          D.credit_notes = D.credit_notes.filter((c) => c.uid !== n.uid);
        }
      }
      for (const n of D.credit_notes) {
        if (!n.invoice_uid) continue;
        const i = D.invoices.find((x) => x.uid === n.invoice_uid);
        if (i) { i.status = ANNULEE; i.credit_number = n.number; i.cancelled_date = i.cancelled_date || n.date; }
      }
      // --- suppressions de produits faites ailleurs
      for (const d of snap.deleted || []) {
        if (d.kind !== "product") continue;
        const row = D.products.find((p) => p.code === d.key);
        const used = D.movements.some((m) => m.code === d.key && m.ref !== "Stock initial");
        let exists = !!row;
        if (row && !used && d.deleted_at > (row.updated_at || EPOCH0)) {
          D.movements = D.movements.filter((m) => m.code !== d.key);
          D.products = D.products.filter((p) => p.code !== d.key);
          exists = false;
        }
        if (!exists) { D.deleted = D.deleted.filter((x) => !(x.kind === "product" && x.key === d.key)); D.deleted.push({ kind: "product", key: d.key, deleted_at: d.deleted_at }); }
      }
      // --- réglages (dernière modification gagnante ; compteurs : la plus grande valeur)
      for (const k in snap.settings || {}) {
        const s = snap.settings[k];
        if (LOCAL_ONLY.includes(k) || k === "epoch") continue;
        if (k in COUNTERS) {
          const cur = Math.trunc(num(this.setting(k))), nw = Math.max(cur, Math.trunc(num(s.value)));
          if (nw !== cur) D.settings[k] = { value: String(nw), updated_at: now() };
        } else if (!D.settings[k] || (s.updated_at || EPOCH0) > (D.settings[k].updated_at || EPOCH0)) {
          D.settings[k] = { value: s.value, updated_at: s.updated_at || EPOCH0 };
        }
      }
      for (const k in COUNTERS) {
        const re = new RegExp("^" + esc(this.setting(COUNTERS[k])) + "(\\d+)$");
        let mx = 0;
        for (const r of k === "next_number" ? D.invoices : D.credit_notes) { const m = re.exec(r.number); if (m) mx = Math.max(mx, parseInt(m[1], 10)); }
        if (mx + 1 > Math.trunc(num(this.setting(k)))) D.settings[k] = { value: String(mx + 1), updated_at: now() };
      }
    }
  }

  const api = { Store, StockError, ENTREE, SORTIE, VALIDEE, ANNULEE, SNAP_FORMAT, EPOCH0, DEFAULTS, MODES, CREDIT, computeTotals, emptyData, num, fmt, g, now, today, uid, rnd,
    sha256, clientKey, waLink, convertPurchase, lockMsg };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.SS = api;
})(typeof self !== "undefined" ? self : globalThis);
