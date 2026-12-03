/* Stock Salimata (PWA) - moteur de données.
   Miroir de stock_db.py du logiciel Windows : mêmes règles de calcul, même format d'instantané
   (« stock-salimata-snapshot »), même fusion : les deux versions échangent leurs données via Google Drive. */
(function (root) {
  "use strict";
  const ENTREE = "Entrée", SORTIE = "Sortie", VALIDEE = "VALIDÉE", ANNULEE = "ANNULÉE";
  const SNAP_FORMAT = "stock-salimata-snapshot", EPOCH0 = "1970-01-01T00:00:00.000000Z";
  const LOCAL_ONLY = ["device_id"], COUNTERS = { next_number: "prefix", next_credit: "credit_prefix" };
  const DEFAULTS = {
    shop: "Boutique Salimata", address: "Votre adresse, Ville", phone: "77 000 00 00", currency: "FCFA", prefix: "FAC-",
    next_number: "1", threshold: "5", footer: "Merci de votre confiance !", vat_rate: "0", credit_prefix: "AV-",
    next_credit: "1", logo_b64: "", epoch: "0",
  };

  class StockError extends Error {}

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

  function emptyData() {
    const settings = {};
    for (const k in DEFAULTS) settings[k] = { value: DEFAULTS[k], updated_at: EPOCH0 };
    return { products: [], movements: [], invoices: [], credit_notes: [], payments: [], supplier_payments: [], deleted: [], settings };
  }

  class Store {
    constructor(data, onChange) {
      this.d = data || emptyData();
      for (const k of ["products", "movements", "invoices", "credit_notes", "payments", "supplier_payments", "deleted"]) if (!this.d[k]) this.d[k] = [];
      if (!this.d.settings) this.d.settings = {};
      for (const k in DEFAULTS) if (!this.d.settings[k]) this.d.settings[k] = { value: DEFAULTS[k], updated_at: EPOCH0 };
      this.onChange = onChange || (() => {});
    }
    _save() { this.onChange(); }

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
        return Object.assign({}, p, { stock, status: this.status(stock, p.threshold), value: stock * (p.buy || 0) });
      });
    }
    product(code) { return this.products().find((p) => p.code === code) || null; }
    stock(code) { const p = this.product(code); return p ? p.stock : 0; }
    addProduct(code, name, category = "", buy = 0, sell = 0, initial = 0, threshold = null) {
      code = String(code).trim(); name = String(name).trim();
      if (!code || !name) throw new StockError("Le code et la désignation sont obligatoires.");
      if (this.d.products.some((p) => p.code === code)) throw new StockError(`Le code ${code} existe déjà.`);
      const t = now();
      this.d.products.push({ code, name, category, buy, sell, threshold, updated_at: t });
      this.d.deleted = this.d.deleted.filter((x) => !(x.kind === "product" && x.key === code));
      if (initial && initial > 0)
        this.d.movements.push({ uid: uid(), date: today(), type: ENTREE, code, qty: initial, price: buy, ref: "Stock initial", note: "", ref_uid: null, updated_at: t });
      this._save();
    }
    updateProduct(code, name, category, buy, sell, threshold) {
      if (!String(name).trim()) throw new StockError("La désignation est obligatoire.");
      const p = this.d.products.find((x) => x.code === code);
      if (!p) throw new StockError("Produit introuvable.");
      Object.assign(p, { name, category, buy, sell, threshold, updated_at: now() });
      this._save();
    }
    deleteProduct(code) {
      if (this.d.movements.some((m) => m.code === code && m.ref !== "Stock initial"))
        throw new StockError("Ce produit a des mouvements enregistrés : suppression impossible (historique conservé).");
      this.d.movements = this.d.movements.filter((m) => m.code !== code);
      this.d.products = this.d.products.filter((p) => p.code !== code);
      this.d.deleted = this.d.deleted.filter((x) => !(x.kind === "product" && x.key === code));
      this.d.deleted.push({ kind: "product", key: code, deleted_at: now() });
      this._save();
    }

    // ---- mouvements
    addMovement(typ, code, qty, price = 0, ref = "", note = "", date = null, refUid = null, save = true) {
      const p = this.product(code);
      if (!p) throw new StockError(`Code produit inconnu : ${code}`);
      if (!(qty > 0)) throw new StockError("La quantité doit être supérieure à 0.");
      if (typ === SORTIE && qty > p.stock) throw new StockError(`Stock insuffisant pour ${p.name} (disponible : ${g(p.stock)}, demandé : ${g(qty)}).`);
      if (!(price > 0)) price = typ === SORTIE ? p.sell : p.buy;
      this.d.movements.push({ uid: uid(), date: date || today(), type: typ, code, qty, price, ref, note, ref_uid: refUid, updated_at: now() });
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
    createInvoice(client, phone, lines, discount = 0, paid = 0, date = null, pct = 0, vatRate = 0) {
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
      const snapshot = clone(this.d);
      try {
        for (const l of lines) this.addMovement(SORTIE, l.code, l.qty, l.price, number, `Client : ${client}`, d, id, false);
        this.d.invoices.push({
          number, date: d, client, phone, subtotal, discount: t.discount, paid, discount_pct: pct || 0, vat_rate: vatRate || 0, vat: t.vat,
          status: VALIDEE, credit_number: null, cancelled_date: null, uid: id, updated_at: now(),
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
      d.vat = d.vat || 0; d.discount_pct = d.discount_pct || 0; d.vat_rate = d.vat_rate || 0; d.status = d.status || VALIDEE;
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
    payInvoice(number, amount) {
      const [h] = this.invoice(number);
      if (h.status === ANNULEE) throw new StockError("Cette facture est annulée : aucun encaissement possible.");
      if (!(amount > 0)) throw new StockError("Le montant doit être supérieur à 0.");
      if (amount > h.rest) throw new StockError("Le montant dépasse le reste à payer.");
      this.d.payments.push({ uid: uid(), invoice_uid: h.uid, number, amount, date: today(), updated_at: now() });
      this.d.invoices.find((i) => i.number === number).updated_at = now();
      this._save();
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
        unpaid: sum(inv.map((i) => i.rest)),
      };
    }

    // ---- effacement / synchronisation
    _wipe() { for (const k of ["products", "movements", "invoices", "credit_notes", "payments", "supplier_payments", "deleted"]) this.d[k] = []; }
    reset() {
      const epoch = Math.trunc(num(this.setting("epoch"))) + 1, t = now();
      this._wipe();
      for (const [k, v] of [["next_number", "1"], ["next_credit", "1"], ["epoch", String(epoch)]]) this.d.settings[k] = { value: v, updated_at: t };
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
        D.payments.push(Object.assign(extra(pay), { uid: pay.uid, invoice_uid: pay.invoice_uid, number: inv.number, amount: pay.amount, date: pay.date, updated_at: pay.updated_at || EPOCH0 }));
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

  const api = { Store, StockError, ENTREE, SORTIE, VALIDEE, ANNULEE, SNAP_FORMAT, EPOCH0, DEFAULTS, computeTotals, emptyData, num, fmt, g, now, today, uid, rnd };
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.SS = api;
})(typeof self !== "undefined" ? self : globalThis);
