/* Stock Salimata (PWA) - interface */
(function () {
  "use strict";
  const { Store, StockError, ENTREE, SORTIE, VALIDEE, ANNULEE, computeTotals, num, fmt, g, today } = window.SS;
  const Cloud = window.SSCloud;
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const norm = (s) => String(s).normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const byName = (a, b) => norm(a.name).localeCompare(norm(b.name)) || (a.code < b.code ? -1 : 1);

  // ---------------------------------------------------------------- persistance (IndexedDB, repli localStorage)
  const DB_NAME = "stocksalimata", LS_KEY = "ss_data_v1";
  const idb = () => new Promise((res, rej) => {
    const r = indexedDB.open(DB_NAME, 1);
    r.onupgradeneeded = () => r.result.createObjectStore("kv");
    r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
  });
  async function loadData() {
    try {
      const d = await idb();
      const v = await new Promise((res, rej) => { const q = d.transaction("kv").objectStore("kv").get("data"); q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error); });
      if (v) return v;
    } catch (e) { /* repli */ }
    try { const s = localStorage.getItem(LS_KEY); return s ? JSON.parse(s) : null; } catch (e) { return null; }
  }
  let saveTimer = null, store = null;
  async function saveNow() {
    saveTimer = null;
    if (!store) return;
    try {
      const d = await idb();
      await new Promise((res, rej) => { const tx = d.transaction("kv", "readwrite"); tx.objectStore("kv").put(store.d, "data"); tx.oncomplete = res; tx.onerror = () => rej(tx.error); });
    } catch (e) { try { localStorage.setItem(LS_KEY, JSON.stringify(store.d)); } catch (e2) { toast("Espace de stockage plein : sauvegardez vos données !", true); } }
  }
  function changed() { if (!saveTimer) saveTimer = setTimeout(saveNow, 150); scheduleSync(); }

  // ---------------------------------------------------------------- utilitaires interface
  let view = "home", sub = "", busy = false, syncTimer = null;
  const draft = { client: "", phone: "", lines: [], mode: "amount", discount: "", vat: "", paid: "" };
  const flt = { search: "", status: "", sort: "name", hsearch: "", hstatus: "" };

  function toast(msg, err) {
    const t = document.createElement("div");
    t.className = "toast" + (err ? " err" : ""); t.textContent = msg;
    document.body.appendChild(t); setTimeout(() => t.remove(), err ? 5000 : 2600);
  }
  function guard(fn) { return (...a) => { try { return fn(...a); } catch (e) { if (e instanceof StockError || e instanceof Cloud.CloudError) toast(e.message, true); else { console.error(e); toast("Erreur : " + e.message, true); } } }; }
  function modal(html, mount) {
    const o = document.createElement("div"); o.className = "overlay";
    o.innerHTML = `<div class="sheet" role="dialog">${html}</div>`;
    const close = () => o.remove();
    o.addEventListener("click", (e) => { if (e.target === o) close(); });
    document.body.appendChild(o);
    if (mount) mount(o.firstChild, close);
    return close;
  }
  function confirmBox(text, ok = "Confirmer", danger = false) {
    return new Promise((res) => {
      modal(`<p>${esc(text).replace(/\n/g, "<br>")}</p><div class="row"><button class="btn gray" data-r="0">Annuler</button><button class="btn ${danger ? "red" : "green"}" data-r="1">${esc(ok)}</button></div>`,
        (el, close) => el.querySelectorAll("[data-r]").forEach((b) => b.onclick = () => { close(); res(b.dataset.r === "1"); }));
    });
  }
  function infoBox(title, text) { modal(`<h3>${esc(title)}</h3><p>${esc(text).replace(/\n/g, "<br>")}</p><div class="row"><button class="btn green" data-c>OK</button></div>`, (el, c) => el.querySelector("[data-c]").onclick = c); }
  const money = (n) => `${fmt(n)} ${esc(store.setting("currency"))}`;

  /** Sélecteur de produit : liste alphabétique filtrable. */
  function pickProduct(cb, onlyStock) {
    modal(`<h3>Choisir un produit</h3><input type="search" id="pq" placeholder="Rechercher par nom ou code" autocomplete="off"><div id="pl" class="plist"></div>`, (el, close) => {
      const list = $("#pl", el), q = $("#pq", el);
      const draw = () => {
        const s = norm(q.value);
        const ps = store.products().filter((p) => !s || norm(p.name).includes(s) || norm(p.code).includes(s) || norm(p.category || "").includes(s)).sort(byName);
        list.innerHTML = ps.map((p) => `<button class="pitem ${onlyStock && p.stock <= 0 ? "dim" : ""}" data-c="${esc(p.code)}"><b>${esc(p.name)}</b><span>${esc(p.code)} · stock ${g(p.stock)}</span></button>`).join("") || '<p class="muted">Aucun produit.</p>';
        list.querySelectorAll(".pitem").forEach((b) => b.onclick = () => { close(); cb(store.product(b.dataset.c)); });
      };
      q.oninput = draw; draw(); setTimeout(() => q.focus(), 50);
    });
  }

  // ---------------------------------------------------------------- navigation
  const NAV = [["home", "🏠", "Accueil"], ["products", "📦", "Produits"], ["invoice", "🧾", "Facture"], ["history", "📋", "Historique"], ["more", "⚙️", "Plus"]];
  function go(v, s = "") { view = v; sub = s; render(); $("#main").scrollTop = 0; }
  function render() {
    if (!store) return;
    const mail = Cloud.isSignedIn() ? Cloud.state().email : "";
    document.title = store.setting("shop") + " - Stock";
    $("#top").innerHTML = `<div class="brand">${store.setting("logo_b64") ? `<img src="data:image/png;base64,${store.setting("logo_b64")}" alt="">` : ""}<span>${esc(store.setting("shop"))}</span></div>
      <div class="cloud" id="cloudbadge">${Cloud.isSignedIn() ? (busy ? "☁ …" : "☁ " + (needLogin ? "à reconnecter" : "ok")) : ""}</div>`;
    $("#cloudbadge").onclick = () => { if (Cloud.isSignedIn()) syncNow(true); };
    $("#nav").innerHTML = NAV.map(([k, ic, lab]) => `<button class="${view === k ? "on" : ""}" data-v="${k}"><span>${ic}</span>${lab}</button>`).join("");
    $("#nav").querySelectorAll("button").forEach((b) => b.onclick = () => go(b.dataset.v));
    const fn = { home, products, invoice, history, more, movements, dash, settings }[sub || view];
    const m = $("#main"); m.innerHTML = ""; guard(fn)(m);
    document.title += mail ? " - " + mail : "";
  }

  // ---------------------------------------------------------------- Accueil / tableau de bord
  function kpis() {
    const s = store.stats();
    return [["Produits", s.products], ["Valeur du stock", money(s.stock_value)], ["En rupture", s.ruptures], ["À commander", s.to_order],
      ["Ventes du jour", money(s.sales_day)], ["Ventes du mois", money(s.sales_month)], ["Impayés clients", money(s.unpaid)]]
      .map(([k, v]) => `<div class="kpi"><small>${k}</small><b>${v}</b></div>`).join("");
  }
  function home(m) {
    m.innerHTML = `<h1 class="shop">${esc(store.setting("shop"))}</h1><p class="muted center">Gestion de stock et factures</p>
      <div class="grid2"><button class="tile green" data-g="invoice">🧾<br>NOUVELLE FACTURE</button><button class="tile blue" data-g="products">📦<br>PRODUITS</button>
      <button class="tile orange" data-g="mov">↕️<br>ENTRÉES / SORTIES</button><button class="tile violet" data-g="history">📋<br>HISTORIQUE</button></div>
      <div class="kpis">${kpis()}</div>`;
    m.querySelectorAll("[data-g]").forEach((b) => b.onclick = () => (b.dataset.g === "mov" ? go("more", "movements") : go(b.dataset.g)));
  }
  function dash(m) { m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Tableau de bord</h2></div><div class="kpis">${kpis()}</div>`; $("#back").onclick = () => go("more"); }
  function more(m) {
    m.innerHTML = `<h2>Plus</h2><div class="menu"><button data-s="movements">↕️ Mouvements de stock</button><button data-s="dash">📊 Tableau de bord</button><button data-s="settings">⚙️ Paramètres et compte Google</button></div>`;
    m.querySelectorAll("[data-s]").forEach((b) => b.onclick = () => go("more", b.dataset.s));
  }

  // ---------------------------------------------------------------- Produits
  const SORTS = { name: "Nom (A à Z)", namez: "Nom (Z à A)", stockup: "Stock croissant", stockdown: "Stock décroissant", code: "Code" };
  const STATUTS = { "": "Tous", alert: "Alertes (rupture + à commander)", RUPTURE: "En rupture", "À COMMANDER": "À commander", OK: "OK" };
  function products(m) {
    m.innerHTML = `<div class="bar"><h2>Produits</h2><button class="btn green sm" id="add">+ Produit</button></div>
      <input type="search" id="s" placeholder="Rechercher (nom, code, catégorie)" value="${esc(flt.search)}">
      <div class="two"><label>Afficher<select id="f">${Object.entries(STATUTS).map(([k, v]) => `<option value="${esc(k)}" ${flt.status === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label>Trier par<select id="o">${Object.entries(SORTS).map(([k, v]) => `<option value="${k}" ${flt.sort === k ? "selected" : ""}>${v}</option>`).join("")}</select></label></div>
      <div id="list"></div>`;
    const draw = () => {
      const s = norm(flt.search);
      let ps = store.products().filter((p) => (!s || norm(p.name).includes(s) || norm(p.code).includes(s) || norm(p.category || "").includes(s))
        && (!flt.status || (flt.status === "alert" ? p.status !== "OK" : p.status === flt.status)));
      const sorters = { name: byName, namez: (a, b) => byName(b, a), stockup: (a, b) => a.stock - b.stock || byName(a, b), stockdown: (a, b) => b.stock - a.stock || byName(a, b), code: (a, b) => (a.code < b.code ? -1 : 1) };
      ps.sort(sorters[flt.sort]);
      $("#list").innerHTML = ps.map((p) => `<button class="card pr" data-c="${esc(p.code)}"><div><b>${esc(p.name)}</b><small>${esc(p.code)}${p.category ? " · " + esc(p.category) : ""}</small></div>
        <div class="r"><b>${g(p.stock)}</b><span class="tag ${p.status === "OK" ? "ok" : p.status === "RUPTURE" ? "rup" : "cmd"}">${p.status}</span></div></button>`).join("") || '<p class="muted center">Aucun produit.</p>';
      $("#list").querySelectorAll(".pr").forEach((b) => b.onclick = () => productForm(b.dataset.c));
    };
    $("#s").oninput = (e) => { flt.search = e.target.value; draw(); };
    $("#f").onchange = (e) => { flt.status = e.target.value; draw(); };
    $("#o").onchange = (e) => { flt.sort = e.target.value; draw(); };
    $("#add").onclick = () => productForm(null);
    draw();
  }
  function productForm(code) {
    const p = code ? store.product(code) : null;
    modal(`<h3>${p ? "Modifier le produit" : "Nouveau produit"}</h3>
      <label>Code<input id="c" value="${esc(p ? p.code : "")}" ${p ? "disabled" : ""}></label><label>Désignation<input id="n" value="${esc(p ? p.name : "")}"></label>
      <label>Catégorie<input id="k" value="${esc(p ? p.category : "")}"></label>
      <div class="two"><label>Prix d'achat<input id="b" inputmode="decimal" value="${p ? p.buy : ""}"></label><label>Prix de vente<input id="v" inputmode="decimal" value="${p ? p.sell : ""}"></label></div>
      <div class="two">${p ? "" : `<label>Stock initial<input id="i" inputmode="decimal" value=""></label>`}<label>Seuil d'alerte (vide = défaut)<input id="t" inputmode="decimal" value="${p && p.threshold !== null ? p.threshold : ""}"></label></div>
      <div class="row">${p ? '<button class="btn red" id="del">Supprimer</button>' : ""}<button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Enregistrer</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#ok", el).onclick = guard(() => {
        const th = $("#t", el).value.trim() === "" ? null : num($("#t", el).value, "Seuil");
        const buy = num($("#b", el).value, "Prix d'achat"), sell = num($("#v", el).value, "Prix de vente");
        if (p) store.updateProduct(p.code, $("#n", el).value.trim(), $("#k", el).value.trim(), buy, sell, th);
        else store.addProduct($("#c", el).value, $("#n", el).value, $("#k", el).value.trim(), buy, sell, num($("#i", el).value, "Stock initial"), th);
        close(); render(); toast("Produit enregistré");
      });
      if (p) $("#del", el).onclick = guard(async () => {
        if (await confirmBox(`Supprimer « ${p.name} » ?`, "Supprimer", true)) { store.deleteProduct(p.code); close(); render(); toast("Produit supprimé"); }
      });
    });
  }

  // ---------------------------------------------------------------- Mouvements
  function movements(m) {
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Mouvements</h2></div>
      <div class="card"><div class="seg"><button class="on" data-t="${ENTREE}">ENTRÉE</button><button data-t="${SORTIE}">SORTIE</button></div>
      <button class="btn blue wide" id="pp">Choisir le produit…</button>
      <div class="two"><label>Quantité<input id="q" inputmode="decimal"></label><label>Prix unitaire (vide = prix du produit)<input id="pr" inputmode="decimal"></label></div>
      <label>Référence / note<input id="nt" placeholder="Ex. bon de livraison"></label><button class="btn green wide" id="ok">ENREGISTRER LE MOUVEMENT</button></div><div id="list"></div>`;
    let typ = ENTREE, prod = null;
    m.querySelectorAll(".seg button").forEach((b) => b.onclick = () => { typ = b.dataset.t; m.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b)); });
    $("#back").onclick = () => go("more");
    $("#pp").onclick = () => pickProduct((p) => { prod = p; $("#pp").textContent = `${p.name} (stock ${g(p.stock)})`; });
    $("#ok").onclick = guard(() => {
      if (!prod) throw new StockError("Choisissez un produit.");
      store.addMovement(typ, prod.code, num($("#q").value, "Quantité"), num($("#pr").value, "Prix"), $("#nt").value.trim(), "");
      toast("Mouvement enregistré"); render();
    });
    $("#list").innerHTML = store.movements(200).map((x) => `<div class="card mv"><div><b>${esc(x.name || x.code)}</b><small>${esc(x.date)} · ${esc(x.ref)} ${esc(x.note)}</small></div>
      <div class="r ${x.type === ENTREE ? "pos" : "neg"}"><b>${x.type === ENTREE ? "+" : "−"}${g(x.qty)}</b><small>${fmt(x.amount)}</small></div></div>`).join("") || '<p class="muted center">Aucun mouvement.</p>';
  }

  // ---------------------------------------------------------------- Facture
  function totals() {
    const sub = draft.lines.reduce((s, l) => s + l.qty * l.price, 0), vatR = draft.vat === "" ? num(store.setting("vat_rate")) : num(draft.vat, "TVA");
    const d = num(draft.discount, "Remise");
    return { sub, vatR, t: draft.mode === "pct" ? computeTotals(sub, 0, d, vatR) : computeTotals(sub, d, 0, vatR) };
  }
  function invoice(m) {
    m.innerHTML = `<h2>Facture <span class="num">${esc(store.nextNumber())}</span></h2>
      <div class="two"><label>Client<input id="cl" value="${esc(draft.client)}"></label><label>Téléphone<input id="ph" inputmode="tel" value="${esc(draft.phone)}"></label></div>
      <button class="btn blue wide" id="add">+ Ajouter un produit</button><div id="lines"></div>
      <div class="card"><div class="two"><label>Remise<div class="inl"><input id="di" inputmode="decimal" value="${esc(draft.discount)}"><select id="dm"><option value="amount" ${draft.mode === "amount" ? "selected" : ""}>${esc(store.setting("currency"))}</option><option value="pct" ${draft.mode === "pct" ? "selected" : ""}>%</option></select></div></label>
      <label>TVA en % (vide = ${esc(store.setting("vat_rate"))})<input id="va" inputmode="decimal" value="${esc(draft.vat)}"></label></div>
      <div id="tot"></div><label>Montant payé maintenant<input id="pd" inputmode="decimal" value="${esc(draft.paid)}"></label>
      <div class="row"><button class="btn gray" id="new">Vider</button><button class="btn green" id="ok">VALIDER LA FACTURE</button></div></div>`;
    const sync = () => { draft.client = $("#cl").value; draft.phone = $("#ph").value; draft.discount = $("#di").value; draft.mode = $("#dm").value; draft.vat = $("#va").value; draft.paid = $("#pd").value; };
    const drawLines = () => {
      $("#lines").innerHTML = draft.lines.map((l, i) => `<div class="card ln"><div><b>${esc(l.name)}</b><small>${g(l.qty)} × ${fmt(l.price)}</small></div><div class="r"><b>${fmt(l.qty * l.price)}</b>
        <span><button class="btn gray xs" data-e="${i}">Modifier</button> <button class="btn red xs" data-d="${i}">✕</button></span></div></div>`).join("") || '<p class="muted center">Aucune ligne.</p>';
      $("#lines").querySelectorAll("[data-d]").forEach((b) => b.onclick = () => { sync(); draft.lines.splice(+b.dataset.d, 1); render(); });
      $("#lines").querySelectorAll("[data-e]").forEach((b) => b.onclick = () => { sync(); lineForm(+b.dataset.e); });
      drawTot();
    };
    const drawTot = () => {
      try {
        sync(); const { sub, vatR, t } = totals();
        $("#tot").innerHTML = `<div class="tot"><span>Sous-total</span><b>${money(sub)}</b></div>${t.discount ? `<div class="tot"><span>Remise${draft.mode === "pct" ? " (" + num(draft.discount) + " %)" : ""}</span><b>− ${money(t.discount)}</b></div>` : ""}
          <div class="tot"><span>Total hors taxe</span><b>${money(t.net)}</b></div>${vatR > 0 ? `<div class="tot"><span>TVA ${g(vatR)} %</span><b>${money(t.vat)}</b></div>` : ""}
          <div class="tot big"><span>TOTAL À PAYER</span><b>${money(t.total)}</b></div><div class="tot"><span>Reste après paiement</span><b>${money(Math.max(0, t.total - num(draft.paid || 0)))}</b></div>`;
      } catch (e) { $("#tot").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
    };
    ["#cl", "#ph", "#di", "#dm", "#va", "#pd"].forEach((s) => $(s).oninput = $(s).onchange = drawTot);
    $("#add").onclick = () => { sync(); pickProduct((p) => lineForm(-1, p), true); };
    $("#new").onclick = guard(async () => { if (!draft.lines.length || await confirmBox("Vider la facture en cours ?", "Vider", true)) { Object.assign(draft, { client: "", phone: "", lines: [], mode: "amount", discount: "", vat: "", paid: "" }); render(); } });
    $("#ok").onclick = guard(() => {
      sync(); const { vatR } = totals(); const d = num(draft.discount, "Remise");
      const n = store.createInvoice(draft.client.trim() || "Client comptoir", draft.phone.trim(), draft.lines, draft.mode === "pct" ? 0 : d, num(draft.paid, "Montant payé"), null, draft.mode === "pct" ? d : 0, vatR);
      Object.assign(draft, { client: "", phone: "", lines: [], mode: "amount", discount: "", vat: "", paid: "" });
      render(); showInvoice(n);
    });
    drawLines();
  }
  function lineForm(idx, prod) {
    const l = idx >= 0 ? draft.lines[idx] : null, p = prod || store.product(l.code);
    if (!p) return;
    modal(`<h3>${l ? "Modifier la ligne" : "Ajouter"} : ${esc(p.name)}</h3><p class="muted">Stock disponible : ${g(p.stock)}</p>
      <div class="two"><label>Quantité<input id="q" inputmode="decimal" value="${l ? l.qty : "1"}"></label><label>Prix unitaire<input id="pr" inputmode="decimal" value="${l ? l.price : p.sell}"></label></div>
      <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">OK</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#ok", el).onclick = guard(() => {
        const q = num($("#q", el).value, "Quantité"), pr = num($("#pr", el).value, "Prix");
        if (!(q > 0)) throw new StockError("La quantité doit être supérieure à 0.");
        const others = draft.lines.reduce((s, x, i) => s + (x.code === p.code && i !== idx ? x.qty : 0), 0);
        if (q + others > p.stock) throw new StockError(`Stock insuffisant pour ${p.name} (disponible : ${g(p.stock)}).`);
        const nl = { code: p.code, name: p.name, qty: q, price: pr };
        if (idx >= 0) draft.lines[idx] = nl; else draft.lines.push(nl);
        close(); render();
      });
    });
  }

  // ---------------------------------------------------------------- Historique
  function history(m) {
    m.innerHTML = `<h2>Historique des factures</h2><input type="search" id="s" placeholder="Rechercher (n°, client)" value="${esc(flt.hsearch)}">
      <label>Afficher<select id="f">${[["", "Toutes"], ["unpaid", "Avec solde à payer"], ["paid", "Soldées"], ["cancel", "Annulées"]].map(([k, v]) => `<option value="${k}" ${flt.hstatus === k ? "selected" : ""}>${v}</option>`).join("")}</select></label><div id="list"></div>`;
    const draw = () => {
      const s = norm(flt.hsearch);
      const L = store.invoices().filter((i) => (!s || norm(i.number).includes(s) || norm(i.client).includes(s))
        && (!flt.hstatus || (flt.hstatus === "unpaid" ? i.status === VALIDEE && i.rest > 0 : flt.hstatus === "paid" ? i.status === VALIDEE && i.rest <= 0 : i.status === ANNULEE)));
      $("#list").innerHTML = L.map((i) => `<button class="card pr" data-n="${esc(i.number)}"><div><b>${esc(i.number)}</b><small>${esc(i.date)} · ${esc(i.client)}</small></div>
        <div class="r"><b>${money(i.total)}</b>${i.status === ANNULEE ? '<span class="tag rup">ANNULÉE</span>' : i.rest > 0 ? `<span class="tag cmd">reste ${fmt(i.rest)}</span>` : '<span class="tag ok">soldée</span>'}</div></button>`).join("") || '<p class="muted center">Aucune facture.</p>';
      $("#list").querySelectorAll("[data-n]").forEach((b) => b.onclick = () => showInvoice(b.dataset.n));
    };
    $("#s").oninput = (e) => { flt.hsearch = e.target.value; draw(); };
    $("#f").onchange = (e) => { flt.hstatus = e.target.value; draw(); };
    draw();
  }

  function invoiceHtml(number, credit) {
    const [h, lines] = store.invoice(number), cur = esc(store.setting("currency"));
    const logo = store.setting("logo_b64");
    const cn = credit ? store.creditNote(credit)[0] : null;
    return `<div class="doc"><div class="dh">${logo ? `<img src="data:image/png;base64,${logo}" alt="">` : ""}<div><h1>${esc(store.setting("shop"))}</h1><div>${esc(store.setting("address"))}</div><div>Tél. ${esc(store.setting("phone"))}</div></div></div>
      <h2>${cn ? `AVOIR N° ${esc(cn.number)}` : `FACTURE N° ${esc(h.number)}`}${!cn && h.status === ANNULEE ? " <span class='stamp'>ANNULÉE</span>" : ""}</h2>
      <p>${cn ? `Date : ${esc(cn.date)}<br>Annule la facture ${esc(h.number)} du ${esc(h.date)}<br>Motif : ${esc(cn.reason || "-")}` : `Date : ${esc(h.date)}`}<br>Client : ${esc(h.client)}${h.phone ? " · " + esc(h.phone) : ""}</p>
      <table><thead><tr><th>Désignation</th><th>Qté</th><th>P.U.</th><th>Montant</th></tr></thead><tbody>${lines.map((l) => `<tr><td>${esc(l.name)}</td><td>${g(l.qty)}</td><td>${fmt(l.price)}</td><td>${fmt(l.qty * l.price)}</td></tr>`).join("")}</tbody></table>
      <div class="dt"><div>Sous-total : <b>${fmt(h.subtotal)} ${cur}</b></div>${h.discount ? `<div>Remise${h.discount_pct ? " (" + g(h.discount_pct) + " %)" : ""} : <b>− ${fmt(h.discount)} ${cur}</b></div><div>Total hors taxe : <b>${fmt(h.subtotal - h.discount)} ${cur}</b></div>` : ""}
      ${h.vat_rate > 0 ? `<div>TVA ${g(h.vat_rate)} % : <b>${fmt(h.vat)} ${cur}</b></div>` : ""}
      ${cn ? `<div class="big">MONTANT DE L'AVOIR : ${fmt(cn.amount)} ${cur}</div><div>Remboursé : <b>${fmt(cn.refunded)} ${cur}</b></div>`
        : `<div class="big">TOTAL À PAYER : ${fmt(h.total)} ${cur}</div><div>Payé : <b>${fmt(h.paid)} ${cur}</b></div><div>Reste : <b>${fmt(h.rest)} ${cur}</b></div>`}</div>
      <p class="foot">${esc(store.setting("footer"))}</p></div>`;
  }
  function printDoc(html) {
    $("#printArea").innerHTML = html;
    document.body.classList.add("printing");
    setTimeout(() => { try { window.print(); } catch (e) { toast("Impression indisponible sur cet appareil.", true); } setTimeout(() => document.body.classList.remove("printing"), 500); }, 80);
  }
  function downloadHtml(name, html) {
    const css = "body{font-family:Arial,sans-serif;max-width:720px;margin:20px auto;padding:0 12px}table{width:100%;border-collapse:collapse}th,td{border-bottom:1px solid #ccc;padding:6px;text-align:left}img{max-height:70px}.dh{display:flex;gap:12px;align-items:center}.dt{text-align:right;margin-top:10px}.big{font-size:1.2em;font-weight:bold}.foot{text-align:center;color:#555}";
    const blob = new Blob([`<!doctype html><meta charset="utf-8"><title>${esc(name)}</title><style>${css}</style>${html}`], { type: "text/html" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name + ".html"; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 2000);
  }
  function showInvoice(number) {
    const [h] = store.invoice(number);
    modal(`<div class="docbox">${invoiceHtml(number)}</div><div class="acts">
      <button class="btn blue" id="pr">Imprimer / PDF</button><button class="btn gray" id="dl">Télécharger</button>
      ${h.status === VALIDEE && h.rest > 0 ? '<button class="btn green" id="pay">Encaisser un solde</button>' : ""}
      ${h.status === VALIDEE ? '<button class="btn red" id="can">Annuler par avoir</button>' : '<button class="btn violet" id="av">Voir l\'avoir</button>'}
      <button class="btn gray" id="x">Fermer</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#pr", el).onclick = () => printDoc(invoiceHtml(number));
      $("#dl", el).onclick = () => downloadHtml(number, invoiceHtml(number));
      if ($("#pay", el)) $("#pay", el).onclick = () => { close(); payForm(number); };
      if ($("#can", el)) $("#can", el).onclick = guard(() => { close(); cancelForm(number); });
      if ($("#av", el)) $("#av", el).onclick = () => { close(); showCredit(h.credit_number); };
    });
  }
  function showCredit(cnum) {
    const [c] = store.creditNote(cnum);
    modal(`<div class="docbox">${invoiceHtml(c.invoice_number, cnum)}</div><div class="acts"><button class="btn blue" id="pr">Imprimer / PDF</button><button class="btn gray" id="dl">Télécharger</button><button class="btn gray" id="x">Fermer</button></div>`, (el, close) => {
      $("#x", el).onclick = close; $("#pr", el).onclick = () => printDoc(invoiceHtml(c.invoice_number, cnum)); $("#dl", el).onclick = () => downloadHtml(cnum, invoiceHtml(c.invoice_number, cnum));
    });
  }
  function payForm(number) {
    const [h] = store.invoice(number);
    modal(`<h3>Encaisser un solde - ${esc(number)}</h3><p>Reste à payer : <b>${money(h.rest)}</b></p><label>Montant<input id="a" inputmode="decimal" value="${h.rest}"></label>
      <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Encaisser</button></div>`, (el, close) => {
      $("#x", el).onclick = close; $("#ok", el).onclick = guard(() => { store.payInvoice(number, num($("#a", el).value, "Montant")); close(); render(); toast("Encaissement enregistré"); });
    });
  }
  function cancelForm(number) {
    const [h, lines] = store.invoice(number);
    modal(`<h3>Annuler ${esc(number)} par un avoir</h3><p>La facture est conservée (marquée ANNULÉE). Les produits (${lines.length} ligne(s)) sont remis en stock et les encaissements (${money(h.paid)}) sont annulés.</p>
      <label>Motif<input id="r" placeholder="Ex. erreur de saisie, retour client"></label><div class="row"><button class="btn gray" id="x">Retour</button><button class="btn red" id="ok">Créer l'avoir</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#ok", el).onclick = guard(() => { const cn = store.cancelInvoice(number, $("#r", el).value.trim()); close(); render(); toast("Avoir " + cn + " créé"); showCredit(cn); });
    });
  }

  // ---------------------------------------------------------------- Paramètres
  const FIELDS = [["shop", "Nom de la boutique"], ["address", "Adresse"], ["phone", "Téléphone"], ["currency", "Devise"], ["prefix", "Préfixe des factures"],
    ["next_number", "Prochain n° de facture"], ["credit_prefix", "Préfixe des avoirs"], ["vat_rate", "TVA par défaut en % (0 = sans TVA)"], ["threshold", "Seuil d'alerte par défaut"], ["footer", "Message en bas de facture"]];
  function settings(m) {
    const logo = store.setting("logo_b64");
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Paramètres</h2></div>
      <div class="card">${FIELDS.map(([k, l]) => `<label>${l}<input data-k="${k}" value="${esc(store.setting(k))}"></label>`).join("")}<button class="btn green wide" id="save">ENREGISTRER</button></div>
      <div class="card"><h3>Logo de la boutique</h3><div class="logo">${logo ? `<img src="data:image/png;base64,${logo}" alt="">` : "<span class='muted'>Aucun logo</span>"}</div>
      <div class="row"><button class="btn blue" id="lg">Importer le logo</button><button class="btn gray" id="lr">Supprimer</button></div><input type="file" id="lf" accept="image/*" hidden></div>
      <div class="card" id="gcard"></div>
      <div class="card"><h3>Sauvegarde sur fichier</h3><p class="muted">Fonctionne sans Internet.</p><div class="row"><button class="btn blue" id="bk">Exporter</button><button class="btn orange" id="im">Importer</button></div><input type="file" id="bf" accept=".json,.gz" hidden></div>
      <div class="card"><button class="btn red wide" id="rs">EFFACER TOUTES LES DONNÉES</button></div><p class="muted center"><a href="confidentialite.html" target="_blank" rel="noopener">Politique de confidentialité</a> · Version 1.3</p>`;
    $("#back").onclick = () => go("more");
    $("#save").onclick = guard(() => {
      const vals = {}; m.querySelectorAll("[data-k]").forEach((i) => vals[i.dataset.k] = i.value.trim());
      num(vals.threshold, "Seuil"); num(vals.next_number, "Prochain n°");
      const t = num(vals.vat_rate, "TVA"); if (t < 0 || t > 100) throw new StockError("La TVA doit être comprise entre 0 et 100.");
      for (const k in vals) if (vals[k] !== store.setting(k)) store.setSetting(k, vals[k]);
      render(); toast("Paramètres enregistrés");
    });
    $("#lg").onclick = () => $("#lf").click();
    $("#lf").onchange = guard(async (e) => { const f = e.target.files[0]; if (!f) return; store.setSetting("logo_b64", await logoB64(f)); render(); toast("Logo enregistré"); });
    $("#lr").onclick = () => { if (logo) { store.setSetting("logo_b64", ""); render(); } };
    $("#bk").onclick = () => { const blob = new Blob([JSON.stringify(store.exportSnapshot())], { type: "application/json" }); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `stock_${today()}.json`; a.click(); };
    $("#im").onclick = () => $("#bf").click();
    $("#bf").onchange = guard(async (e) => {
      const f = e.target.files[0]; if (!f) return;
      let snap; try { snap = f.name.endsWith(".gz") ? await Cloud.gunzip(await f.arrayBuffer()) : JSON.parse(await f.text()); } catch (er) { throw new StockError("Fichier illisible."); }
      if (!(await confirmBox("Fusionner ce fichier avec les données de l'appareil ?\n(Rien n'est perdu : les données sont additionnées.)", "Fusionner"))) return;
      const st = store.mergeSnapshot(snap); render(); infoBox("Import terminé", `${st.products} produit(s), ${st.invoices} facture(s), ${st.movements} mouvement(s) reçus.`);
    });
    $("#rs").onclick = guard(async () => { if (await confirmBox("Effacer TOUS les produits, mouvements et factures ?", "Effacer", true) && await confirmBox("Dernière confirmation : action définitive.\n(Pensez à exporter une sauvegarde avant.)", "Effacer", true)) { store.reset(); render(); toast("Données effacées"); } });
    googleCard();
  }
  function logoB64(file) {
    return new Promise((res, rej) => {
      const img = new Image(), url = URL.createObjectURL(file);
      img.onload = () => { const k = Math.min(1, 600 / Math.max(img.width, img.height)), c = document.createElement("canvas"); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height); URL.revokeObjectURL(url); res(c.toDataURL("image/png").split(",")[1]); };
      img.onerror = () => rej(new StockError("Image illisible. Choisissez un fichier PNG, JPG, GIF ou BMP.")); img.src = url;
    });
  }

  // ---------------------------------------------------------------- Compte Google (facultatif)
  let needLogin = false, lastError = "";
  function googleCard() {
    const c = $("#gcard"); if (!c) return;
    const s = Cloud.state(), on = Cloud.isSignedIn();
    c.innerHTML = `<h3>Compte Google (facultatif)</h3><p class="muted">L'application fonctionne toujours sans Internet. Connectez un compte Google pour sauvegarder vos données et retrouver la même boutique sur plusieurs appareils (même compte partout, y compris le logiciel Windows).</p>
      <p><b>${on ? "Connecté : " + esc(s.email) : "Non connecté (mode hors connexion)."}</b></p>${on ? `<p class="muted">${s.last_sync ? "Dernière synchronisation : " + esc(s.last_sync) : "Pas encore synchronisé."}${lastError ? "<br>" + esc(lastError) : ""}</p>` : ""}
      ${on ? `<div class="row"><button class="btn green" id="sy" ${busy ? "disabled" : ""}>Synchroniser maintenant</button><button class="btn orange" id="re" ${busy ? "disabled" : ""}>Restaurer depuis Google</button><button class="btn gray" id="so">Se déconnecter</button></div>
      <label class="chk"><input type="checkbox" id="au" ${s.auto !== false ? "checked" : ""}> Synchroniser automatiquement</label>` : `<button class="btn blue wide" id="si" ${busy ? "disabled" : ""}>SE CONNECTER AVEC GOOGLE</button>`}`;
    if (on) {
      $("#sy").onclick = () => syncNow(true); $("#re").onclick = guard(async () => { if (await confirmBox("Remplacer les données de CET appareil par la sauvegarde de Google Drive ?\n(Un fichier de sauvegarde local est téléchargé avant.)", "Restaurer", true)) syncNow(true, true); });
      $("#so").onclick = guard(async () => { if (await confirmBox("Se déconnecter de Google ?\nVos données restent sur cet appareil et sur votre Google Drive.", "Se déconnecter")) { Cloud.signOut(); lastError = ""; render(); } });
      $("#au").onchange = (e) => Cloud.setState({ auto: e.target.checked });
    } else {
      $("#si").onclick = guard(async () => {
        if (!Cloud.isConfigured()) return infoBox("Compte Google", "La connexion Google n'est pas encore configurée dans cette version (voir le guide de publication).\n\nL'application continue de fonctionner normalement hors connexion.");
        busy = true; render();
        try { const e = await Cloud.signIn(); busy = false; render(); infoBox("Compte Google", `Connecté : ${e}\n\nLes données vont maintenant être synchronisées avec ce compte.`); syncNow(true); }
        catch (e) { busy = false; render(); toast(e.message, true); }
      });
    }
  }
  function scheduleSync() {
    if (!Cloud.isSignedIn() || Cloud.state().auto === false || !Cloud.hasToken()) return;
    clearTimeout(syncTimer); syncTimer = setTimeout(() => syncNow(false), 20000);
  }
  async function syncNow(manual, restore) {
    if (busy || !Cloud.isSignedIn()) return;
    busy = true; lastError = ""; render();
    try {
      const remote = await Cloud.download();
      let st = null;
      if (restore && !remote) throw new Cloud.CloudError("Aucune sauvegarde n'a été trouvée sur ce compte Google.");
      if (remote) {
        if (restore) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(store.exportSnapshot())], { type: "application/json" })); a.download = `avant_restauration_${today()}.json`; a.click(); }
        else if (store.willReplace(remote) && !(await confirmBox("Les données ont été effacées sur un autre appareil.\nEffacer aussi les données de cet appareil ?", "Effacer", true))) throw new Cloud.CloudError("Synchronisation suspendue (effacement non accepté).");
        st = store.mergeSnapshot(remote, !!restore);
      }
      await Cloud.upload(store.exportSnapshot());
      needLogin = false; busy = false; render();
      if (manual || (st && st.renamed.length)) {
        const n = st ? st.products + st.movements + st.invoices + st.payments + st.credit_notes : 0;
        let txt = "Synchronisation terminée" + (n ? ` (${n} élément(s) reçu(s) des autres appareils).` : ".");
        if (st && st.skipped) txt = "Ce compte contient une version plus ancienne (avant un effacement total) : elle a été ignorée.";
        if (st && st.renamed.length) txt += "\n\nNuméros modifiés car deux appareils avaient créé le même numéro :\n" + st.renamed.slice(0, 10).map(([a, b]) => `  ${a} → ${b}`).join("\n");
        infoBox("Compte Google", txt);
      }
    } catch (e) {
      busy = false; lastError = "Dernière tentative échouée : " + e.message; needLogin = Cloud.isSignedIn() && !Cloud.hasToken(); render();
      if (manual || !(e instanceof Cloud.CloudError)) toast(e.message, true);
    }
  }

  // ---------------------------------------------------------------- démarrage
  async function start() {
    $("#foot").innerHTML = "<div>© Ya2 Prod 2026, ya2prod1993@gmail.com</div><div>Pout, Sénégal, +221777606588</div>";
    const data = await loadData();
    store = new Store(data, changed);
    try { if (navigator.storage && navigator.storage.persist) navigator.storage.persist(); } catch (e) { /* ignoré */ }
    render();
    if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
    document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") { saveNow(); if (Cloud.hasToken() && Cloud.state().auto !== false) syncNow(false); } });
    if (Cloud.isSignedIn() && Cloud.state().auto !== false) setTimeout(() => syncNow(false), 1500);
    setInterval(() => { if (Cloud.hasToken() && Cloud.state().auto !== false) syncNow(false); }, 300000);
    window.addEventListener("online", () => { if (Cloud.isSignedIn() && Cloud.state().auto !== false) syncNow(false); });
    window.__store = store;   // pour les tests
  }
  document.addEventListener("DOMContentLoaded", start);
})();
