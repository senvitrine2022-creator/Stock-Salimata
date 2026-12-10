/* Stock Salimata (PWA) - interface - version 1.5 */
(function () {
  "use strict";
  const { Store, StockError, ENTREE, SORTIE, VALIDEE, ANNULEE, MODES, CREDIT, computeTotals, num, fmt, g, today, waLink, convertPurchase, lockMsg } = window.SS;
  const VERSION = "1.5.0", ANCHOR_KEY = "ss_audit_anchor";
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
  const EMPTY = () => ({ client: "", phone: "", lines: [], mode: "amount", discount: "", vat: "", paid: "", pay: "Espèces" });
  const draft = EMPTY();
  const flt = { search: "", status: "", sort: "name", hsearch: "", hstatus: "", csearch: "", rper: "month", rd1: "", rd2: "" };
  const modeOpts = (sel, withCredit) => (withCredit ? [CREDIT] : []).concat(MODES).map((m) => `<option ${m === sel ? "selected" : ""}>${esc(m)}</option>`).join("");
  const unitOf = (code) => { const p = store.product(code); return p && p.unit ? " " + p.unit : ""; };
  const dfr = (d) => d ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : "";

  function toast(msg, err) {
    const t = document.createElement("div");
    t.className = "toast" + (err ? " err" : ""); t.textContent = msg;
    document.body.appendChild(t); setTimeout(() => t.remove(), err ? 5000 : 2600);
  }
  function showErr(e) { if (e instanceof StockError || e instanceof Cloud.CloudError) toast(e.message, true); else { console.error(e); toast("Erreur : " + e.message, true); } }
  function guard(fn) { return (...a) => { try { const r = fn(...a); if (r && r.catch) r.catch(showErr); return r; } catch (e) { showErr(e); } }; }

  // ---------------------------------------------------------------- code PIN du gérant (déverrouillé 5 minutes)
  let pinUntil = 0;
  function pinPrompt(action) {
    return new Promise((res) => {
      const left = store.pinLockedFor();
      if (left) { infoBox("Code PIN", lockMsg(left) + "\nChaque essai est enregistré dans le journal d'audit."); return res(false); }
      modal(`<h3>Code PIN du gérant</h3><p class="muted">Action protégée${action ? " : " + esc(action) : ""}.</p>
        <input id="pin" type="password" inputmode="numeric" autocomplete="off" maxlength="8" placeholder="••••"><p class="muted" id="pm"></p>
        <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Déverrouiller</button></div>`, (el, close) => {
        const inp = $("#pin", el); setTimeout(() => inp.focus(), 60);
        $("#x", el).onclick = () => { close(); res(false); };
        const go_ = async () => {
          try {
            if (await store.checkPin(inp.value)) { pinUntil = Date.now() + 300000; close(); return res(true); }
            const l = store.pinLockedFor();
            if (l) { close(); infoBox("Code PIN", lockMsg(l) + "\nChaque essai est enregistré dans le journal d'audit."); return res(false); }
            inp.value = ""; $("#pm", el).textContent = `Code incorrect. Encore ${store.pinFailsLeft()} essai(s) avant blocage temporaire.`; $("#pm", el).style.color = "var(--rd)";
          } catch (e) { close(); showErr(e); res(false); }
        };
        $("#ok", el).onclick = go_; inp.onkeydown = (e) => { if (e.key === "Enter") go_(); };
      });
    });
  }
  async function gerant(action) { if (!store.pinIsSet() || Date.now() < pinUntil) return true; return pinPrompt(action); }

  // ---------------------------------------------------------------- lecture de code-barres (caméra ou douchette)
  function scanBox(cb, title = "Scanner un code-barres") {
    const hasDet = "BarcodeDetector" in window && navigator.mediaDevices && navigator.mediaDevices.getUserMedia;
    let stream = null, timer = null;
    modal(`<h3>${esc(title)}</h3>${hasDet ? '<video id="cam" playsinline muted style="width:100%;border-radius:12px;background:#000;max-height:45dvh"></video>' :
      '<p class="muted">La lecture par la caméra n\'est pas disponible sur ce navigateur (iPhone notamment). Tapez le code, ou utilisez une douchette Bluetooth : le code s\'écrit tout seul ci-dessous.</p>'}
      <label>Code-barres ou code produit<input id="sc" inputmode="numeric" autocomplete="off"></label>
      <div class="row"><button class="btn gray" id="x">Fermer</button><button class="btn green" id="ok">OK</button></div>`, (el, close) => {
      const stop = () => { clearInterval(timer); if (stream) stream.getTracks().forEach((t) => t.stop()); };
      const done = (v) => { if (!String(v || "").trim()) return; stop(); close(); cb(String(v).trim()); };
      $("#x", el).onclick = () => { stop(); close(); };
      el.parentNode.addEventListener("click", (e) => { if (e.target === el.parentNode) stop(); });
      $("#ok", el).onclick = () => done($("#sc", el).value);
      $("#sc", el).onkeydown = (e) => { if (e.key === "Enter") done(e.target.value); };
      if (!hasDet) { setTimeout(() => $("#sc", el).focus(), 60); return; }
      navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }).then(async (st) => {
        stream = st; const v = $("#cam", el); v.srcObject = st; await v.play();
        const det = new window.BarcodeDetector();
        timer = setInterval(async () => { try { const r = await det.detect(v); if (r.length) { if (navigator.vibrate) navigator.vibrate(80); done(r[0].rawValue); } } catch (e) { /* image suivante */ } }, 250);
      }).catch(() => { const v = $("#cam", el); if (v) v.outerHTML = '<p class="muted">Caméra refusée ou indisponible : tapez le code.</p>'; });
    });
  }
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
  const NAV = [["home", "🏠", "Accueil"], ["products", "📦", "Produits"], ["invoice", "🧾", "Facture"], ["clients", "👥", "Clients"], ["more", "☰", "Plus"]];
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
    const fn = { home, products, invoice, history, more, movements, dash, settings, clients, suppliers, reports, journal }[sub || view];
    const m = $("#main"); m.innerHTML = ""; guard(fn)(m);
    document.title += mail ? " - " + mail : "";
  }

  // ---------------------------------------------------------------- Accueil / tableau de bord
  function kpis() {
    const s = store.stats();
    return [["Produits", s.products], ["Valeur du stock", money(s.stock_value)], ["En rupture", s.ruptures], ["À commander", s.to_order],
      ["Ventes du jour", money(s.sales_day)], ["Ventes du mois", money(s.sales_month)], ["Crédits clients", money(s.unpaid)], ["Dettes fournisseurs", money(s.supplier_debt)]]
      .map(([k, v]) => `<div class="kpi"><small>${k}</small><b>${v}</b></div>`).join("");
  }
  function home(m) {
    m.innerHTML = `<h1 class="shop">${esc(store.setting("shop"))}</h1><p class="muted center">Gestion de stock et factures</p>
      <div class="grid2"><button class="tile green" data-g="invoice">🧾<br>NOUVELLE FACTURE</button><button class="tile blue" data-g="products">📦<br>PRODUITS</button>
      <button class="tile orange" data-g="mov">↕️<br>ENTRÉES / SORTIES</button><button class="tile violet" data-g="history">📋<br>HISTORIQUE</button>
      <button class="tile teal" data-g="clients">👥<br>CLIENTS ET CRÉDITS</button><button class="tile brown" data-g="sup">🚚<br>FOURNISSEURS</button></div>
      <div class="kpis">${kpis()}</div>`;
    m.querySelectorAll("[data-g]").forEach((b) => b.onclick = () => (b.dataset.g === "mov" ? go("more", "movements") : b.dataset.g === "sup" ? go("more", "suppliers") : go(b.dataset.g)));
  }
  function dash(m) { m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Tableau de bord</h2></div><div class="kpis">${kpis()}</div>`; $("#back").onclick = () => go("more"); }
  function more(m) {
    m.innerHTML = `<h2>Plus</h2><div class="menu"><button data-s="history">📋 Historique des factures</button><button data-s="movements">↕️ Mouvements de stock (achats)</button>
      <button data-s="suppliers">🚚 Fournisseurs</button><button data-s="reports">📈 Rapports et export Excel</button><button data-s="dash">📊 Tableau de bord</button>
      <button data-s="journal">🛡️ Journal d'audit</button><button data-s="settings">⚙️ Paramètres, code PIN et compte Google</button></div><p class="muted center">StockSalimata ${VERSION}</p>`;
    m.querySelectorAll("[data-s]").forEach((b) => b.onclick = () => (b.dataset.s === "history" ? go("history") : go("more", b.dataset.s)));
  }

  // ---------------------------------------------------------------- Produits
  const SORTS = { name: "Nom (A à Z)", namez: "Nom (Z à A)", stockup: "Stock croissant", stockdown: "Stock décroissant", code: "Code" };
  const STATUTS = { "": "Tous", alert: "Alertes (rupture + à commander)", RUPTURE: "En rupture", "À COMMANDER": "À commander", OK: "OK" };
  function products(m) {
    m.innerHTML = `<div class="bar"><h2>Produits</h2><button class="btn blue sm" id="scan">📷</button><button class="btn green sm" id="add">+ Produit</button></div>
      <input type="search" id="s" placeholder="Rechercher (nom, code, catégorie, code-barres)" value="${esc(flt.search)}">
      <div class="two"><label>Afficher<select id="f">${Object.entries(STATUTS).map(([k, v]) => `<option value="${esc(k)}" ${flt.status === k ? "selected" : ""}>${v}</option>`).join("")}</select></label>
      <label>Trier par<select id="o">${Object.entries(SORTS).map(([k, v]) => `<option value="${k}" ${flt.sort === k ? "selected" : ""}>${v}</option>`).join("")}</select></label></div>
      <div id="list"></div>`;
    const draw = () => {
      const s = norm(flt.search);
      let ps = store.products().filter((p) => (!s || norm(p.name).includes(s) || norm(p.code).includes(s) || norm(p.category || "").includes(s) || (p.barcode && p.barcode.includes(flt.search.trim())))
        && (!flt.status || (flt.status === "alert" ? p.status !== "OK" : p.status === flt.status)));
      const sorters = { name: byName, namez: (a, b) => byName(b, a), stockup: (a, b) => a.stock - b.stock || byName(a, b), stockdown: (a, b) => b.stock - a.stock || byName(a, b), code: (a, b) => (a.code < b.code ? -1 : 1) };
      ps.sort(sorters[flt.sort]);
      $("#list").innerHTML = ps.map((p) => `<button class="card pr" data-c="${esc(p.code)}"><div><b>${esc(p.name)}</b><small>${esc(p.code)}${p.category ? " · " + esc(p.category) : ""}</small></div>
        <div class="r"><b>${g(p.stock)}${p.unit ? " " + esc(p.unit) : ""}</b><span class="tag ${p.status === "OK" ? "ok" : p.status === "RUPTURE" ? "rup" : "cmd"}">${p.status}</span></div></button>`).join("") || '<p class="muted center">Aucun produit.</p>';
      $("#list").querySelectorAll(".pr").forEach((b) => b.onclick = () => productForm(b.dataset.c));
    };
    $("#s").oninput = (e) => { flt.search = e.target.value; draw(); };
    $("#f").onchange = (e) => { flt.status = e.target.value; draw(); };
    $("#o").onchange = (e) => { flt.sort = e.target.value; draw(); };
    $("#add").onclick = () => productForm(null);
    $("#scan").onclick = () => scanBox((v) => { const p = store.findScan(v); if (p) productForm(p.code); else confirmBox(`Aucun produit avec le code ${v}.\nCréer un nouveau produit avec ce code-barres ?`, "Créer").then((ok) => ok && productForm(null, v)); });
    draw();
  }
  function productForm(code, barcode = "") {
    const p = code ? store.product(code) : null;
    modal(`<h3>${p ? "Modifier le produit" : "Nouveau produit"}</h3>
      <label>Code<input id="c" value="${esc(p ? p.code : "")}" ${p ? "disabled" : ""}></label><label>Désignation<input id="n" value="${esc(p ? p.name : "")}"></label>
      <div class="two"><label>Catégorie<input id="k" value="${esc(p ? p.category : "")}"></label><label>Unité de vente (kg, litre, pièce…)<input id="u" value="${esc(p ? p.unit : "")}"></label></div>
      <div class="two"><label>Prix d'achat (par unité de vente)<input id="b" inputmode="decimal" value="${p ? p.buy : ""}"></label><label>Prix de vente<input id="v" inputmode="decimal" value="${p ? p.sell : ""}"></label></div>
      <div class="two"><label>Unité d'achat (sac, carton…)<input id="bu" value="${esc(p ? p.buy_unit : "")}"></label><label>Unités de vente par unité d'achat<input id="bf" inputmode="decimal" value="${p ? g(p.buy_factor) : "1"}"></label></div>
      <p class="muted" id="cv"></p>
      <label>Code-barres<div class="inl"><input id="cb" inputmode="numeric" value="${esc(p ? p.barcode : barcode)}"><button class="btn blue" id="sc" type="button">📷</button></div></label>
      <div class="two">${p ? "" : `<label>Stock initial<input id="i" inputmode="decimal" value=""></label>`}<label>Seuil d'alerte (vide = défaut)<input id="t" inputmode="decimal" value="${p && p.threshold !== null && p.threshold !== undefined ? p.threshold : ""}"></label></div>
      <div class="row">${p ? '<button class="btn red" id="del">Supprimer</button>' : ""}<button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Enregistrer</button></div>`, (el, close) => {
      const cv = () => { const f = num($("#bf", el).value || 1), bu = $("#bu", el).value.trim(), u = $("#u", el).value.trim();
        $("#cv", el).textContent = bu && f !== 1 ? `1 ${bu} = ${g(f)} ${u || "unité(s)"}` : ""; };
      ["#bf", "#bu", "#u"].forEach((x) => $(x, el).oninput = () => { try { cv(); } catch (e) { /* saisie en cours */ } }); cv();
      $("#sc", el).onclick = () => scanBox((v) => { $("#cb", el).value = v; });
      $("#x", el).onclick = close;
      $("#ok", el).onclick = guard(async () => {
        const th = $("#t", el).value.trim() === "" ? null : num($("#t", el).value, "Seuil");
        const buy = num($("#b", el).value, "Prix d'achat"), sell = num($("#v", el).value, "Prix de vente");
        const ex = { unit: $("#u", el).value, buy_unit: $("#bu", el).value, buy_factor: num($("#bf", el).value || 1, "Unités par unité d'achat"), barcode: $("#cb", el).value };
        if (p) { if (!(await gerant("modifier un produit"))) return; store.updateProduct(p.code, $("#n", el).value.trim(), $("#k", el).value.trim(), buy, sell, th, ex); }
        else store.addProduct($("#c", el).value, $("#n", el).value, $("#k", el).value.trim(), buy, sell, num($("#i", el).value, "Stock initial"), th, ex);
        close(); render(); toast("Produit enregistré");
      });
      if (p) $("#del", el).onclick = guard(async () => {
        if (!(await gerant("supprimer un produit"))) return;
        if (await confirmBox(`Supprimer « ${p.name} » ?`, "Supprimer", true)) { store.deleteProduct(p.code); close(); render(); toast("Produit supprimé"); }
      });
    });
  }

  // ---------------------------------------------------------------- Mouvements
  function movements(m) {
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Mouvements</h2></div>
      <div class="card"><div class="seg"><button class="on" data-t="${ENTREE}">ENTRÉE (achat)</button><button data-t="${SORTIE}">SORTIE</button></div>
      <div class="inl" style="grid-template-columns:1fr 56px;margin-top:8px"><button class="btn blue" id="pp">Choisir le produit…</button><button class="btn blue" id="sc">📷</button></div>
      <label class="chk" id="buw" hidden><input type="checkbox" id="bu"> <span id="bul"></span></label>
      <div class="two"><label id="ql">Quantité<input id="q" inputmode="decimal"></label><label id="prl">Prix unitaire (vide = prix du produit)<input id="pr" inputmode="decimal"></label></div>
      <p class="muted" id="cv"></p>
      <div id="supw"><label>Fournisseur (facultatif)<input id="sp" list="spl" autocomplete="off"><datalist id="spl">${store.supplierNames().map((n) => `<option value="${esc(n)}">`).join("")}</datalist></label>
      <div class="two"><label>Réglé maintenant (vide = tout réglé)<input id="pd" inputmode="decimal"></label><label>Mode<select id="pm">${modeOpts("Espèces")}</select></label></div></div>
      <label><span id="ntl">Référence (bon de livraison…)</span><input id="nt"></label><button class="btn green wide" id="ok">ENREGISTRER LE MOUVEMENT</button></div><div id="list"></div>`;
    let typ = ENTREE, prod = null;
    const refresh = () => {
      const ent = typ === ENTREE, bu = prod && prod.buy_unit && prod.buy_factor !== 1;
      $("#supw").hidden = !ent; $("#buw").hidden = !(ent && bu);
      if (bu) $("#bul").textContent = `Saisir en ${prod.buy_unit} (1 ${prod.buy_unit} = ${g(prod.buy_factor)} ${prod.unit || "unité(s)"})`;
      const inB = ent && bu && $("#bu").checked;
      $("#ql").firstChild.textContent = inB ? `Quantité en ${prod.buy_unit}` : `Quantité${prod && prod.unit ? " en " + prod.unit : ""}`;
      $("#prl").firstChild.textContent = inB ? `Prix d'un ${prod.buy_unit}` : "Prix unitaire (vide = prix du produit)";
      $("#ntl").textContent = ent ? "Référence (bon de livraison…)" : "Motif (casse, perte, consommation…)";
      try { const q = num($("#q").value || 0), pr = num($("#pr").value || 0);
        $("#cv").textContent = inB && q ? (([a, b]) => `= ${g(a)} ${prod.unit || ""} à ${fmt(b)} l'unité`)(convertPurchase(prod, q, pr, true)) : ""; } catch (e) { $("#cv").textContent = ""; }
    };
    const pick = (p) => { prod = p; $("#pp").textContent = `${p.name} (stock ${g(p.stock)}${p.unit ? " " + p.unit : ""})`; refresh(); };
    m.querySelectorAll(".seg button").forEach((b) => b.onclick = () => { typ = b.dataset.t; m.querySelectorAll(".seg button").forEach((x) => x.classList.toggle("on", x === b)); refresh(); });
    ["#q", "#pr", "#bu"].forEach((x) => $(x).oninput = $(x).onchange = refresh);
    $("#back").onclick = () => go("more");
    $("#pp").onclick = () => pickProduct(pick);
    $("#sc").onclick = () => scanBox((v) => { const p = store.findScan(v); if (p) pick(p); else toast(`Aucun produit avec le code ${v}.`, true); });
    $("#ok").onclick = guard(() => {
      if (!prod) throw new StockError("Choisissez un produit.");
      let q = num($("#q").value, "Quantité"), pr = num($("#pr").value, "Prix");
      if (typ === ENTREE) {
        [q, pr] = convertPurchase(prod, q, pr, !$("#buw").hidden && $("#bu").checked);
        const sp = $("#sp").value.trim(), pdv = $("#pd").value.trim();
        store.addMovement(ENTREE, prod.code, q, pr, $("#nt").value.trim(), "", null, null, true,
          { supplier: sp, paid: pdv === "" ? null : num(pdv, "Montant réglé"), pay_mode: sp ? $("#pm").value : "" });
      } else store.addMovement(SORTIE, prod.code, q, pr, "", $("#nt").value.trim());
      toast("Mouvement enregistré"); render();
    });
    refresh();
    $("#list").innerHTML = store.movements(200).map((x) => `<div class="card mv"><div><b>${esc(x.name || x.code)}</b><small>${esc(dfr(x.date))} · ${esc(x.ref)} ${esc(x.note)}${x.supplier ? " · " + esc(x.supplier) : ""}${x.supplier && x.paid !== null && x.paid !== undefined && x.paid < x.qty * x.price - 0.5 ? ` · <span style="color:var(--rd)">dû ${fmt(x.qty * x.price - x.paid)}</span>` : ""}</small></div>
      <div class="r ${x.type === ENTREE ? "pos" : "neg"}"><b>${x.type === ENTREE ? "+" : "−"}${g(x.qty)}${unitOf(x.code)}</b><small>${fmt(x.amount)}</small></div></div>`).join("") || '<p class="muted center">Aucun mouvement.</p>';
  }

  // ---------------------------------------------------------------- Facture
  function totals() {
    const sub = draft.lines.reduce((s, l) => s + l.qty * l.price, 0), vatR = draft.vat === "" ? num(store.setting("vat_rate")) : num(draft.vat, "TVA");
    const d = num(draft.discount, "Remise");
    return { sub, vatR, t: draft.mode === "pct" ? computeTotals(sub, 0, d, vatR) : computeTotals(sub, d, 0, vatR) };
  }
  function invoice(m) {
    m.innerHTML = `<h2>Facture <span class="num">${esc(store.nextNumber())}</span></h2>
      <div class="two"><label>Client<input id="cl" list="cll" autocomplete="off" value="${esc(draft.client)}"><datalist id="cll">${store.clients().filter((c) => c.client).map((c) => `<option value="${esc(c.client)}">`).join("")}</datalist></label><label>Téléphone<input id="ph" inputmode="tel" value="${esc(draft.phone)}"></label></div>
      <p class="muted" id="dette" style="color:var(--rd)"></p>
      <div class="inl" style="grid-template-columns:1fr 64px"><button class="btn blue" id="add">+ Ajouter un produit</button><button class="btn blue" id="scan">📷</button></div><div id="lines"></div>
      <div class="card"><div class="two"><label>Remise<div class="inl"><input id="di" inputmode="decimal" value="${esc(draft.discount)}"><select id="dm"><option value="amount" ${draft.mode === "amount" ? "selected" : ""}>${esc(store.setting("currency"))}</option><option value="pct" ${draft.mode === "pct" ? "selected" : ""}>%</option></select></div></label>
      <label>TVA en % (vide = ${esc(store.setting("vat_rate"))})<input id="va" inputmode="decimal" value="${esc(draft.vat)}"></label></div>
      <div id="tot"></div><div class="two"><label>Montant payé (vide = tout payé, 0 = crédit)<input id="pd" inputmode="decimal" value="${esc(draft.paid)}"></label>
      <label>Mode de paiement<select id="pm">${modeOpts(draft.pay)}</select></label></div>
      <div class="row"><button class="btn gray" id="new">Vider</button><button class="btn green" id="ok">VALIDER LA FACTURE</button></div></div>`;
    const sync = () => { draft.client = $("#cl").value; draft.phone = $("#ph").value; draft.discount = $("#di").value; draft.mode = $("#dm").value; draft.vat = $("#va").value; draft.paid = $("#pd").value; draft.pay = $("#pm").value; };
    const dette = () => {
      const c = store.clients().find((x) => x.client && x.client === draft.client.trim());
      if (c && !draft.phone.trim() && c.phone) { draft.phone = c.phone; $("#ph").value = c.phone; }
      const k = (draft.client.trim() || draft.phone.trim()) ? window.SS.clientKey(draft.client, draft.phone) : "";
      const cc = k && store.clients().find((x) => x.key === k);
      $("#dette").textContent = cc && cc.rest > 0.5 ? `Dette actuelle de ce client : ${fmt(cc.rest)} ${store.setting("currency")}` : "";
    };
    const drawLines = () => {
      $("#lines").innerHTML = draft.lines.map((l, i) => `<div class="card ln"><div><b>${esc(l.name)}</b><small>${g(l.qty)}${esc(unitOf(l.code))} × ${fmt(l.price)}</small></div><div class="r"><b>${fmt(l.qty * l.price)}</b>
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
          <div class="tot big"><span>TOTAL À PAYER</span><b>${money(t.total)}</b></div>${draft.paid.trim() !== "" && t.total - num(draft.paid) > 0.5 ? `<div class="tot" style="color:var(--rd)"><span>À CRÉDIT</span><b>${money(t.total - num(draft.paid))}</b></div>` : ""}`;
      } catch (e) { $("#tot").innerHTML = `<p class="muted">${esc(e.message)}</p>`; }
    };
    ["#di", "#dm", "#va", "#pd", "#pm"].forEach((s) => $(s).oninput = $(s).onchange = drawTot);
    ["#cl", "#ph"].forEach((s) => $(s).oninput = $(s).onchange = () => { drawTot(); dette(); });
    $("#add").onclick = () => { sync(); pickProduct((p) => lineForm(-1, p), true); };
    $("#scan").onclick = () => { sync(); scanBox((v) => {
      const p = store.findScan(v); if (!p) return toast(`Aucun produit avec le code ${v}.`, true);
      const i = draft.lines.findIndex((l) => l.code === p.code), have = draft.lines.reduce((s_, l) => s_ + (l.code === p.code ? l.qty : 0), 0);
      if (have + 1 > p.stock) return toast(`Stock insuffisant pour ${p.name} (disponible : ${g(p.stock)}).`, true);
      if (i >= 0) draft.lines[i].qty += 1; else draft.lines.push({ code: p.code, name: p.name, qty: 1, price: p.sell });
      render(); toast(`${p.name} ajouté`);
    }); };
    $("#new").onclick = guard(async () => { if (!draft.lines.length || await confirmBox("Vider la facture en cours ?", "Vider", true)) { Object.assign(draft, EMPTY()); render(); } });
    $("#ok").onclick = guard(() => {
      sync(); const { vatR, t } = totals(); const d = num(draft.discount, "Remise");
      const paid = draft.paid.trim() === "" ? t.total : num(draft.paid, "Montant payé");
      if (t.total - paid > 0.5 && !draft.client.trim()) throw new StockError("Vente à crédit : indiquez le nom du client (et si possible son téléphone).");
      const n = store.createInvoice(draft.client.trim() || "Client comptoir", draft.phone.trim(), draft.lines, draft.mode === "pct" ? 0 : d, paid, null, draft.mode === "pct" ? d : 0, vatR, paid > 0 ? draft.pay : CREDIT);
      const reste = t.total - paid, cl = draft.client.trim();
      Object.assign(draft, EMPTY());
      render(); showInvoice(n);
      if (reste > 0.5) toast(`Vente à crédit : ${fmt(reste)} ${store.setting("currency")} restent dus par ${cl}.`);
    });
    drawLines(); dette();
  }
  function lineForm(idx, prod) {
    const l = idx >= 0 ? draft.lines[idx] : null, p = prod || store.product(l.code);
    if (!p) return;
    modal(`<h3>${l ? "Modifier la ligne" : "Ajouter"} : ${esc(p.name)}</h3><p class="muted">Stock disponible : ${g(p.stock)}${esc(p.unit ? " " + p.unit : "")}</p>
      <div class="two"><label>Quantité${p.unit ? " (" + esc(p.unit) + ")" : ""}<input id="q" inputmode="decimal" value="${l ? l.qty : "1"}"></label><label>Prix unitaire<input id="pr" inputmode="decimal" value="${l ? l.price : p.sell}"></label></div>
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
      <table><thead><tr><th>Désignation</th><th>Qté</th><th>P.U.</th><th>Montant</th></tr></thead><tbody>${lines.map((l) => `<tr><td>${esc(l.name)}</td><td>${g(l.qty)}${esc(unitOf(l.code))}</td><td>${fmt(l.price)}</td><td>${fmt(l.qty * l.price)}</td></tr>`).join("")}</tbody></table>
      <div class="dt"><div>Sous-total : <b>${fmt(h.subtotal)} ${cur}</b></div>${h.discount ? `<div>Remise${h.discount_pct ? " (" + g(h.discount_pct) + " %)" : ""} : <b>− ${fmt(h.discount)} ${cur}</b></div><div>Total hors taxe : <b>${fmt(h.subtotal - h.discount)} ${cur}</b></div>` : ""}
      ${h.vat_rate > 0 ? `<div>TVA ${g(h.vat_rate)} % : <b>${fmt(h.vat)} ${cur}</b></div>` : ""}
      ${cn ? `<div class="big">MONTANT DE L'AVOIR : ${fmt(cn.amount)} ${cur}</div><div>Remboursé : <b>${fmt(cn.refunded)} ${cur}</b></div>`
        : `<div class="big">TOTAL À PAYER : ${fmt(h.total)} ${cur}</div><div>Payé : <b>${fmt(h.paid)} ${cur}</b></div><div>Reste : <b>${fmt(h.rest)} ${cur}</b></div>${store.paymentText(h) ? `<div><small>${esc(store.paymentText(h))}</small></div>` : ""}`}</div>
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
      ${h.phone ? '<button class="btn green" id="wa">Envoyer par WhatsApp</button>' : ""}
      ${h.status === VALIDEE && h.rest > 0 ? '<button class="btn green" id="pay">Encaisser un solde</button>' : ""}
      ${h.status === VALIDEE ? '<button class="btn red" id="can">Annuler par avoir</button>' : '<button class="btn violet" id="av">Voir l\'avoir</button>'}
      <button class="btn gray" id="x">Fermer</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#pr", el).onclick = () => printDoc(invoiceHtml(number));
      $("#dl", el).onclick = () => downloadHtml(number, invoiceHtml(number));
      if ($("#pay", el)) $("#pay", el).onclick = () => { close(); payForm(number); };
      if ($("#wa", el)) $("#wa", el).onclick = () => {
        const [hh, ll] = store.invoice(number), cur = store.setting("currency");
        const txt = `${store.setting("shop")}\nFacture ${hh.number} du ${dfr(hh.date)}\n` + ll.map((x) => `- ${x.name} : ${g(x.qty)}${unitOf(x.code)} × ${fmt(x.price)} = ${fmt(x.qty * x.price)}`).join("\n") +
          `\nTOTAL : ${fmt(hh.total)} ${cur}\nPayé : ${fmt(hh.paid)} ${cur}` + (hh.rest > 0.5 ? `\nReste à payer : ${fmt(hh.rest)} ${cur}` : "") + `\n${store.setting("footer")}`;
        const u = waLink(hh.phone, txt); if (u) window.open(u, "_blank"); };
      if ($("#can", el)) $("#can", el).onclick = guard(async () => { if (!(await gerant("annuler une facture par avoir"))) return; close(); cancelForm(number); });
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
    modal(`<h3>Encaisser un solde - ${esc(number)}</h3><p>Reste à payer : <b>${money(h.rest)}</b></p><div class="two"><label>Montant<input id="a" inputmode="decimal" value="${h.rest}"></label><label>Mode<select id="md">${modeOpts("Espèces")}</select></label></div>
      <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Encaisser</button></div>`, (el, close) => {
      $("#x", el).onclick = close; $("#ok", el).onclick = guard(() => { store.payInvoice(number, num($("#a", el).value, "Montant"), $("#md", el).value); close(); render(); toast("Encaissement enregistré"); });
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

  // ---------------------------------------------------------------- Clients et crédits
  function clients(m) {
    m.innerHTML = `<h2>Clients et crédits</h2><input type="search" id="s" placeholder="Rechercher (nom, téléphone)" value="${esc(flt.csearch)}">
      <label class="chk"><input type="checkbox" id="od" ${flt.conly ? "checked" : ""}> Seulement les clients qui doivent de l'argent</label><div id="tt"></div><div id="list"></div>`;
    const draw = () => {
      const s = norm(flt.csearch), all = store.clients();
      const L = all.filter((c) => (!s || norm(c.client).includes(s) || String(c.phone).replace(/\D/g, "").includes(flt.csearch.replace(/\D/g, "") || "§")) && (!flt.conly || c.rest > 0.5));
      const tot = all.reduce((a, c) => a + c.rest, 0);
      $("#tt").innerHTML = `<div class="kpis"><div class="kpi"><small>Clients</small><b>${all.length}</b></div><div class="kpi"><small>Total des crédits</small><b style="color:var(--rd)">${money(tot)}</b></div></div>`;
      $("#list").innerHTML = L.map((c, i) => `<button class="card pr" data-i="${i}"><div><b>${esc(c.client || c.phone)}</b><small>${esc(c.phone)} · ${c.invoices} facture(s) · dernière le ${esc(dfr(c.last))}</small></div>
        <div class="r">${c.rest > 0.5 ? `<b style="color:var(--rd)">${fmt(c.rest)}</b><span class="tag cmd">doit depuis le ${esc(dfr(c.oldest_unpaid))}</span>` : '<span class="tag ok">à jour</span>'}</div></button>`).join("") || '<p class="muted center">Aucun client (les clients apparaissent avec leurs factures).</p>';
      $("#list").querySelectorAll("[data-i]").forEach((b) => b.onclick = () => clientSheet(L[+b.dataset.i].key));
    };
    $("#s").oninput = (e) => { flt.csearch = e.target.value; draw(); };
    $("#od").onchange = (e) => { flt.conly = e.target.checked; draw(); };
    draw();
  }
  function clientSheet(key) {
    const c = store.clients().find((x) => x.key === key); if (!c) return;
    const inv = store.clientInvoices(key);
    modal(`<h3>${esc(c.client || c.phone)}</h3><p class="muted">${esc(c.phone || "pas de téléphone")}</p>
      <div class="kpis"><div class="kpi"><small>Achats</small><b>${money(c.total)}</b></div><div class="kpi"><small>Payé</small><b>${money(c.paid)}</b></div>
      <div class="kpi"><small>Reste dû</small><b style="color:${c.rest > 0.5 ? "var(--rd)" : "var(--g)"}">${money(c.rest)}</b></div><div class="kpi"><small>Factures</small><b>${c.invoices}</b></div></div>
      ${inv.map((i) => `<button class="card pr" data-n="${esc(i.number)}"><div><b>${esc(i.number)}</b><small>${esc(dfr(i.date))}</small></div><div class="r"><b>${fmt(i.total)}</b>${i.rest > 0.5 ? `<span class="tag cmd">reste ${fmt(i.rest)}</span>` : '<span class="tag ok">soldée</span>'}</div></button>`).join("")}
      <div class="acts">${c.rest > 0.5 ? '<button class="btn green" id="pay">Encaisser un règlement</button>' : ""}${c.rest > 0.5 && c.phone ? '<button class="btn green" id="wa">Relancer sur WhatsApp</button>' : ""}
      ${c.phone ? '<button class="btn blue" id="tel">Appeler</button>' : ""}<button class="btn gray" id="x">Fermer</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      el.querySelectorAll("[data-n]").forEach((b) => b.onclick = () => { close(); showInvoice(b.dataset.n); });
      if ($("#tel", el)) $("#tel", el).onclick = () => { location.href = "tel:" + c.phone.replace(/[^\d+]/g, ""); };
      if ($("#wa", el)) $("#wa", el).onclick = () => { const u = waLink(c.phone, store.reminderText(c)); if (u) window.open(u, "_blank"); };
      if ($("#pay", el)) $("#pay", el).onclick = () => { close(); clientPay(c); };
    });
  }
  function clientPay(c) {
    modal(`<h3>Règlement de ${esc(c.client || c.phone)}</h3><p>Dette : <b>${money(c.rest)}</b>. Le montant est réparti sur les factures les plus anciennes d'abord.</p>
      <div class="two"><label>Montant<input id="a" inputmode="decimal" value="${c.rest}"></label><label>Mode<select id="md">${modeOpts("Espèces")}</select></label></div>
      <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Encaisser</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      $("#ok", el).onclick = guard(() => {
        const done = store.payClient(c.key, num($("#a", el).value, "Montant"), $("#md", el).value);
        close(); render(); infoBox("Règlement enregistré", done.map(([n, a]) => `${n} : ${fmt(a)} ${store.setting("currency")}`).join("\n"));
      });
    });
  }

  // ---------------------------------------------------------------- Fournisseurs
  function suppliers(m) {
    const L = store.suppliers(), tot = L.reduce((a, x) => a + Math.max(x.rest, 0), 0);
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Fournisseurs</h2></div>
      <p class="muted">Un fournisseur apparaît dès qu'un achat (Mouvements > ENTRÉE) porte son nom.</p>
      <div class="kpis"><div class="kpi"><small>Fournisseurs</small><b>${L.length}</b></div><div class="kpi"><small>Je leur dois</small><b style="color:var(--rd)">${money(tot)}</b></div></div>
      ${L.map((x, i) => `<button class="card pr" data-i="${i}"><div><b>${esc(x.supplier)}</b><small>Achats ${fmt(x.purchases)} · réglé ${fmt(x.paid)} · ${esc(dfr(x.last))}</small></div>
        <div class="r">${x.rest > 0.5 ? `<b style="color:var(--rd)">${fmt(x.rest)}</b><span class="tag cmd">à régler</span>` : '<span class="tag ok">à jour</span>'}</div></button>`).join("") || '<p class="muted center">Aucun fournisseur pour le moment.</p>'}
      <button class="btn orange wide" id="buy">+ Enregistrer un achat</button>`;
    $("#back").onclick = () => go("more"); $("#buy").onclick = () => go("more", "movements");
    m.querySelectorAll("[data-i]").forEach((b) => b.onclick = () => supplierSheet(L[+b.dataset.i]));
  }
  function supplierSheet(x) {
    const H = store.supplierHistory(x.supplier);
    modal(`<h3>${esc(x.supplier)}</h3><div class="kpis"><div class="kpi"><small>Achats</small><b>${money(x.purchases)}</b></div><div class="kpi"><small>Reste à payer</small><b style="color:${x.rest > 0.5 ? "var(--rd)" : "var(--g)"}">${money(x.rest)}</b></div></div>
      ${H.slice().reverse().map((r) => `<div class="card mv"><div><b>${esc(r.kind)}</b><small>${esc(dfr(r.date))} · ${esc(r.label)}${r.mode ? " · " + esc(r.mode) : ""}</small></div><div class="r">${r.amount ? `<b>${fmt(r.amount)}</b>` : ""}<small>réglé ${fmt(r.paid)}</small></div></div>`).join("")}
      <div class="acts">${x.rest > 0.5 ? '<button class="btn green" id="pay">Régler ce fournisseur</button>' : ""}<button class="btn gray" id="x">Fermer</button></div>`, (el, close) => {
      $("#x", el).onclick = close;
      if ($("#pay", el)) $("#pay", el).onclick = () => { close(); modal(`<h3>Régler ${esc(x.supplier)}</h3><p>Dette : <b>${money(x.rest)}</b></p>
        <div class="two"><label>Montant<input id="a" inputmode="decimal" value="${x.rest}"></label><label>Mode<select id="md">${modeOpts("Espèces")}</select></label></div><label>Note<input id="nt" placeholder="Ex. acompte"></label>
        <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Enregistrer</button></div>`, (e2, c2) => {
        $("#x", e2).onclick = c2; $("#ok", e2).onclick = guard(() => { store.paySupplier(x.supplier, num($("#a", e2).value, "Montant"), $("#md", e2).value, $("#nt", e2).value.trim()); c2(); render(); toast("Règlement enregistré"); });
      }); };
    });
  }

  // ---------------------------------------------------------------- Rapports
  function period() {
    const d = new Date(), p = (n) => String(n).padStart(2, "0"), iso = (x) => `${x.getFullYear()}-${p(x.getMonth() + 1)}-${p(x.getDate())}`, t = today();
    switch (flt.rper) {
      case "day": return [t, t, "Aujourd'hui"];
      case "yest": { const y = new Date(d); y.setDate(d.getDate() - 1); return [iso(y), iso(y), "Hier"]; }
      case "week": { const w = new Date(d); w.setDate(d.getDate() - 6); return [iso(w), t, "7 derniers jours"]; }
      case "last": { const a = new Date(d.getFullYear(), d.getMonth() - 1, 1), b = new Date(d.getFullYear(), d.getMonth(), 0); return [iso(a), iso(b), "Mois dernier"]; }
      case "year": return [`${d.getFullYear()}-01-01`, t, "Cette année"];
      case "custom": return [flt.rd1 || t, flt.rd2 || t, "Période choisie"];
      default: return [t.slice(0, 8) + "01", t, "Ce mois"];
    }
  }
  function reports(m) {
    const [d1, d2, lab] = period(), r = store.report(d1, d2), cur = store.setting("currency");
    const P = [["day", "Aujourd'hui"], ["yest", "Hier"], ["week", "7 jours"], ["month", "Ce mois"], ["last", "Mois dernier"], ["year", "Année"], ["custom", "Dates…"]];
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Rapports</h2></div>
      <div class="chips">${P.map(([k, v]) => `<button class="${flt.rper === k ? "on" : ""}" data-p="${k}">${v}</button>`).join("")}</div>
      ${flt.rper === "custom" ? `<div class="two"><label>Du<input type="date" id="d1" value="${esc(d1)}"></label><label>Au<input type="date" id="d2" value="${esc(d2)}"></label></div>` : ""}
      <p class="muted center">${esc(lab)} : du ${esc(dfr(d1))} au ${esc(dfr(d2))}</p>
      <div class="kpis"><div class="kpi"><small>Chiffre d'affaires</small><b>${money(r.total)}</b></div><div class="kpi"><small>Factures</small><b>${r.count}</b></div>
      <div class="kpi"><small>Marge (sur prix d'achat)</small><b>${money(r.margin)}</b></div><div class="kpi"><small>Panier moyen</small><b>${money(r.avg)}</b></div>
      <div class="kpi"><small>Encaissé</small><b>${money(r.cashed)}</b></div><div class="kpi"><small>Vendu à crédit</small><b style="color:var(--rd)">${money(r.credit_given)}</b></div>
      <div class="kpi"><small>Achats</small><b>${money(r.purchases_total)}</b></div><div class="kpi"><small>Crédits clients (aujourd'hui)</small><b>${money(r.debts_now)}</b></div></div>
      <div class="card"><h3>Encaissements par mode</h3>${Object.entries(r.modes).map(([k, v]) => `<div class="tot"><span>${esc(k)}</span><b>${money(v)}</b></div>`).join("") || '<p class="muted">Aucun encaissement.</p>'}
      ${r.refunded ? `<div class="tot" style="color:var(--rd)"><span>Remboursé (avoirs)</span><b>− ${money(r.refunded)}</b></div>` : ""}</div>
      <div class="card"><h3>Produits les plus vendus</h3>${r.top.slice(0, 10).map((t) => `<div class="tot"><span>${esc(t.name)} <small class="muted">(${g(t.qty)}${t.unit ? " " + esc(t.unit) : ""})</small></span><b>${fmt(t.amount)}</b></div>`).join("") || '<p class="muted">Aucune vente.</p>'}</div>
      <div class="row"><button class="btn green" id="xl">📊 Exporter vers Excel</button><button class="btn blue" id="pr">Imprimer</button></div>`;
    $("#back").onclick = () => go("more");
    m.querySelectorAll("[data-p]").forEach((b) => b.onclick = () => { flt.rper = b.dataset.p; render(); });
    if ($("#d1")) { $("#d1").onchange = (e) => { flt.rd1 = e.target.value; render(); }; $("#d2").onchange = (e) => { flt.rd2 = e.target.value; render(); }; }
    $("#xl").onclick = guard(() => {
      const names = {}; for (const p of store.products()) names[p.code] = p.name;
      const sheets = [
        { name: "Synthèse", rows: [["Rapport", `${store.setting("shop")} - du ${dfr(d1)} au ${dfr(d2)}`], [], ["Chiffre d'affaires", r.total], ["Nombre de factures", r.count], ["Sous-total", r.subtotal],
          ["Remises", r.discount], ["TVA", r.vat], ["Coût d'achat des ventes", r.cost], ["Marge", r.margin], ["Panier moyen", Math.round(r.avg)], ["Encaissé", r.cashed],
          ["Vendu à crédit", r.credit_given], ["Remboursé (avoirs)", r.refunded], ["Achats", r.purchases_total], ["Achats réglés", r.purchases_paid], ["Crédits clients en cours", r.debts_now], [],
          ["Encaissements par mode", ""], ...Object.entries(r.modes)] },
        { name: "Ventes par jour", rows: [["Date", "Chiffre d'affaires"], ...r.days.map(([d, v]) => [dfr(d), v])] },
        { name: "Top produits", rows: [["Code", "Désignation", "Unité", "Quantité", "Montant"], ...r.top.map((t) => [t.code, t.name, t.unit, t.qty, t.amount])] },
        { name: "Factures", rows: [["N°", "Date", "Client", "Téléphone", "Total", "Payé", "Reste", "Mode"], ...r.invoices.map((i) => [i.number, dfr(i.date), i.client, i.phone, i.total, i.paid, Math.max(i.rest, 0), i.pay_mode])] },
        { name: "Achats", rows: [["Date", "Fournisseur", "Code", "Désignation", "Quantité", "Prix unit.", "Montant", "Réglé"], ...r.purchases.map((a) => [dfr(a.date), a.supplier || "", a.code, names[a.code] || a.name || "", a.qty, a.price, a.qty * a.price, a.paid === null || a.paid === undefined ? a.qty * a.price : a.paid])] },
      ];
      saveBlob(xlsx(sheets), `Rapport_${d1}_${d2}.xlsx`, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    });
    $("#pr").onclick = () => printDoc(`<div class="doc"><div class="dh"><div><h1>${esc(store.setting("shop"))}</h1><div>Rapport du ${esc(dfr(d1))} au ${esc(dfr(d2))}</div></div></div>
      <table><tbody>${[["Chiffre d'affaires", r.total], ["Factures", r.count], ["Marge", r.margin], ["Encaissé", r.cashed], ["Vendu à crédit", r.credit_given], ["Achats", r.purchases_total]].map(([k, v]) => `<tr><td>${k}</td><td>${k === "Factures" ? v : fmt(v) + " " + esc(cur)}</td></tr>`).join("")}
      ${Object.entries(r.modes).map(([k, v]) => `<tr><td>Encaissé en ${esc(k)}</td><td>${fmt(v)} ${esc(cur)}</td></tr>`).join("")}</tbody></table>
      <h2>Produits les plus vendus</h2><table><thead><tr><th>Désignation</th><th>Qté</th><th>Montant</th></tr></thead><tbody>${r.top.slice(0, 15).map((t) => `<tr><td>${esc(t.name)}</td><td>${g(t.qty)} ${esc(t.unit)}</td><td>${fmt(t.amount)}</td></tr>`).join("")}</tbody></table></div>`);
  }
  function saveBlob(data, name, type) { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([data], { type })); a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 4000); }
  /** Classeur Excel .xlsx minimal (plusieurs feuilles, nombres et textes), sans bibliothèque. */
  function xlsx(sheets) {
    const X = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])).replace(/[\x00-\x08\x0B\x0C\x0E-\x1F]/g, "");
    const col = (i) => { let s = ""; i++; while (i) { const r = (i - 1) % 26; s = String.fromCharCode(65 + r) + s; i = Math.floor((i - 1) / 26); } return s; };
    const sheetXml = (rows) => `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><cols><col min="1" max="1" width="26" customWidth="1"/><col min="2" max="12" width="16" customWidth="1"/></cols><sheetData>` +
      rows.map((r, i) => `<row r="${i + 1}">` + (r || []).map((v, j) => v === null || v === undefined || v === "" ? "" : typeof v === "number" && isFinite(v)
        ? `<c r="${col(j)}${i + 1}"${i === 0 ? ' s="1"' : ""}><v>${Math.round(v * 1000) / 1000}</v></c>` : `<c r="${col(j)}${i + 1}" t="inlineStr"${i === 0 ? ' s="1"' : ""}><is><t xml:space="preserve">${X(v)}</t></is></c>`).join("") + "</row>").join("") + "</sheetData></worksheet>";
    const safe = (n) => X(n.replace(/[\\/?*[\]:]/g, " ").slice(0, 31));
    const files = [["[Content_Types].xml", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>${sheets.map((_, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("")}</Types>`],
      ["_rels/.rels", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`],
      ["xl/workbook.xml", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>${sheets.map((s, i) => `<sheet name="${safe(s.name)}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("")}</sheets></workbook>`],
      ["xl/_rels/workbook.xml.rels", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">${sheets.map((_, i) => `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("")}<Relationship Id="rId${sheets.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`],
      ["xl/styles.xml", `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF0B6E4F"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`],
      ...sheets.map((s, i) => [`xl/worksheets/sheet${i + 1}.xml`, sheetXml(s.rows)])];
    return zipStore(files.map(([n, t]) => [n, new TextEncoder().encode(t)]));
  }
  function zipStore(files) {
    const crcT = []; for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; crcT[n] = c >>> 0; }
    const crc = (b) => { let c = 0xFFFFFFFF; for (let i = 0; i < b.length; i++) c = crcT[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; };
    const parts = [], cen = []; let off = 0;
    const u16 = (v) => [v & 255, (v >>> 8) & 255], u32 = (v) => [v & 255, (v >>> 8) & 255, (v >>> 16) & 255, (v >>> 24) & 255];
    for (const [name, data] of files) {
      const nb = new TextEncoder().encode(name), c = crc(data);
      const head = [...u32(0x04034b50), ...u16(20), ...u16(0x0800), ...u16(0), ...u16(0), ...u16(0x21), ...u32(c), ...u32(data.length), ...u32(data.length), ...u16(nb.length), ...u16(0)];
      parts.push(new Uint8Array(head), nb, data);
      cen.push(new Uint8Array([...u32(0x02014b50), ...u16(20), ...u16(20), ...u16(0x0800), ...u16(0), ...u16(0), ...u16(0x21), ...u32(c), ...u32(data.length), ...u32(data.length), ...u16(nb.length), ...u16(0), ...u16(0), ...u16(0), ...u16(0), ...u32(0), ...u32(off)]), nb);
      off += head.length + nb.length + data.length;
    }
    const csize = cen.reduce((s, b) => s + b.length, 0);
    return new Blob([...parts, ...cen, new Uint8Array([...u32(0x06054b50), ...u16(0), ...u16(0), ...u16(files.length), ...u16(files.length), ...u32(csize), ...u32(off), ...u16(0)])]);
  }

  // ---------------------------------------------------------------- Journal d'audit
  async function journal(m) {
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Journal d'audit</h2></div><p class="muted center">…</p>`;
    $("#back").onclick = () => go("more");
    if (!(await gerant("consulter le journal d'audit"))) return go("more");
    const [ok, msg] = store.verifyAudit(), rows = store.auditRows();
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Journal d'audit</h2></div>
      <div class="banner ${ok ? "ok" : "bad"}">${ok ? "✔" : "⚠"} ${esc(msg)}</div>
      <p class="muted">Actions sensibles faites sur ce téléphone : prix modifiés, sorties de stock, annulations, encaissements, codes PIN faux… Chaque ligne est liée à la précédente : toute retouche est détectée.</p>
      <div class="row"><button class="btn green" id="ver">Vérifier l'intégrité</button><button class="btn blue" id="csv">Exporter (CSV / Excel)</button></div>
      ${rows.map((r) => `<div class="card mv ${/PIN|bloqu/.test(r.action) ? "warn" : ""}"><div><b>${esc(r.action)}</b><small>${esc(r.detail)}</small></div><div class="r"><small>${esc(r.ts.slice(8, 10) + "/" + r.ts.slice(5, 7) + " " + r.ts.slice(11, 16))}</small></div></div>`).join("") || '<p class="muted center">Aucune action enregistrée pour le moment.</p>'}`;
    $("#back").onclick = () => go("more");
    $("#ver").onclick = () => { const [o, t] = store.verifyAudit(); infoBox("Journal d'audit", (o ? "✔ " : "⚠ ") + t); };
    $("#csv").onclick = () => {
      const q = (v) => `"${String(v).replace(/"/g, '""')}"`;
      const csv = "﻿" + [["N°", "Date et heure", "Appareil", "Action", "Détail", "Empreinte"].map(q).join(";"), ...store.d.audit.map((r) => [r.id, r.ts, r.device, r.action, r.detail, r.hash].map(q).join(";"))].join("\r\n");
      saveBlob(csv, `Journal_audit_${today()}.csv`, "text/csv;charset=utf-8");
    };
  }

  // ---------------------------------------------------------------- sauvegarde chiffrée (AES-256-GCM, clé PBKDF2)
  const ENC_FMT = "stock-salimata-chiffre";
  const b64 = (u) => { let s = ""; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); };
  const unb64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  async function encKey(pw, salt) {
    const k = await crypto.subtle.importKey("raw", new TextEncoder().encode(pw), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: 310000 }, k, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }
  async function encryptSnap(snap, pw) {
    const salt = crypto.getRandomValues(new Uint8Array(16)), iv = crypto.getRandomValues(new Uint8Array(12));
    const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await encKey(pw, salt), new TextEncoder().encode(JSON.stringify(snap))));
    return JSON.stringify({ format: ENC_FMT, version: 1, kdf: "PBKDF2-SHA256-310000", cipher: "AES-256-GCM", salt: b64(salt), iv: b64(iv), data: b64(ct) });
  }
  async function decryptSnap(obj, pw) {
    try { const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: unb64(obj.iv) }, await encKey(pw, unb64(obj.salt)), unb64(obj.data)); return JSON.parse(new TextDecoder().decode(pt)); }
    catch (e) { throw new StockError("Mot de passe incorrect, ou fichier modifié / abîmé."); }
  }
  function passwordBox(title, confirm2) {
    return new Promise((res) => modal(`<h3>${esc(title)}</h3>${confirm2 ? '<p class="muted">Sans ce mot de passe, personne ne peut lire vos données. NOTEZ-LE : il est impossible de le retrouver.</p>' : ""}
      <label>Mot de passe${confirm2 ? " (6 caractères minimum)" : ""}<input type="password" id="p1" autocomplete="new-password"></label>${confirm2 ? '<label>Confirmer<input type="password" id="p2" autocomplete="new-password"></label>' : ""}
      <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">OK</button></div>`, (el, close) => {
      $("#x", el).onclick = () => { close(); res(null); };
      $("#ok", el).onclick = () => {
        const a = $("#p1", el).value;
        if (confirm2 && a !== $("#p2", el).value) return toast("Les deux mots de passe ne sont pas identiques.", true);
        if (confirm2 && a.length < 6) return toast("Le mot de passe doit contenir au moins 6 caractères.", true);
        close(); res(a);
      };
    }));
  }

  // ---------------------------------------------------------------- Paramètres
  const FIELDS = [["shop", "Nom de la boutique"], ["address", "Adresse"], ["phone", "Téléphone"], ["currency", "Devise"], ["prefix", "Préfixe des factures"],
    ["next_number", "Prochain n° de facture"], ["credit_prefix", "Préfixe des avoirs"], ["vat_rate", "TVA par défaut en % (0 = sans TVA)"], ["threshold", "Seuil d'alerte par défaut"], ["footer", "Message en bas de facture"]];
  function settings(m) {
    const logo = store.setting("logo_b64"), hasPin = store.pinIsSet();
    m.innerHTML = `<div class="bar"><button class="btn gray sm" id="back">← Retour</button><h2>Paramètres</h2></div>
      <div class="card">${FIELDS.map(([k, l]) => `<label>${l}<input data-k="${k}" value="${esc(store.setting(k))}"></label>`).join("")}<button class="btn green wide" id="save">ENREGISTRER</button></div>
      <div class="card"><h3>Logo de la boutique</h3><div class="logo">${logo ? `<img src="data:image/png;base64,${logo}" alt="">` : "<span class='muted'>Aucun logo</span>"}</div>
      <div class="row"><button class="btn blue" id="lg">Importer le logo</button><button class="btn gray" id="lr">Supprimer</button></div><input type="file" id="lf" accept="image/*" hidden></div>
      <div class="card"><h3>🔒 Code PIN du gérant</h3><p class="muted">${hasPin ? "Un code PIN protège les actions sensibles : modifier ou supprimer un produit, annuler une facture, changer les paramètres, importer, effacer, voir le journal d'audit. Après 5 erreurs, le code est bloqué quelques minutes." : "Aucun code PIN : tout le monde peut modifier les prix, annuler des factures ou effacer les données. Définissez un code (4 à 8 chiffres) que seul le gérant connaît."}</p>
      <div class="row">${hasPin ? '<button class="btn blue" id="pc">Changer le code</button><button class="btn gray" id="pr">Supprimer le code</button>' : '<button class="btn green" id="pc">Définir un code PIN</button>'}</div>
      <p class="muted">Ce code reste sur cet appareil (il n'est pas envoyé sur Google).</p></div>
      <div class="card"><h3>Journal d'audit</h3><p class="muted">Liste infalsifiable des actions sensibles faites sur cet appareil.</p><button class="btn blue wide" id="jr">Ouvrir le journal d'audit</button></div>
      <div class="card" id="gcard"></div>
      <div class="card"><h3>Sauvegarde sur fichier</h3><p class="muted">Fonctionne sans Internet. La sauvegarde <b>chiffrée</b> est protégée par un mot de passe : utile pour une clé USB ou un envoi par WhatsApp.</p>
      <div class="row"><button class="btn blue" id="bk">Exporter</button><button class="btn green" id="bc">🔒 Exporter chiffrée</button><button class="btn orange" id="im">Importer</button></div><input type="file" id="bf" accept=".json,.gz,.ssj,application/json" hidden></div>
      <div class="card"><button class="btn red wide" id="rs">EFFACER TOUTES LES DONNÉES</button></div><p class="muted center"><a href="confidentialite.html" target="_blank" rel="noopener">Politique de confidentialité</a> · Version ${VERSION}</p>`;
    $("#back").onclick = () => go("more");
    $("#save").onclick = guard(async () => {
      const vals = {}; m.querySelectorAll("[data-k]").forEach((i) => vals[i.dataset.k] = i.value.trim());
      num(vals.threshold, "Seuil"); num(vals.next_number, "Prochain n°");
      const t = num(vals.vat_rate, "TVA"); if (t < 0 || t > 100) throw new StockError("La TVA doit être comprise entre 0 et 100.");
      const ch = Object.keys(vals).filter((k) => vals[k] !== store.setting(k)); if (!ch.length) return toast("Aucune modification");
      if (!(await gerant("modifier les paramètres"))) return;
      for (const k of ch) store.setSetting(k, vals[k]);
      render(); toast("Paramètres enregistrés");
    });
    $("#lg").onclick = guard(async () => { if (await gerant("changer le logo")) $("#lf").click(); });
    $("#lf").onchange = guard(async (e) => { const f = e.target.files[0]; if (!f) return; store.setSetting("logo_b64", await logoB64(f)); render(); toast("Logo enregistré"); });
    $("#lr").onclick = guard(async () => { if (logo && await gerant("supprimer le logo")) { store.setSetting("logo_b64", ""); render(); } });
    $("#pc").onclick = guard(async () => {
      if (hasPin && !(await pinPrompt("changer le code PIN"))) return;
      modal(`<h3>${hasPin ? "Nouveau code PIN" : "Définir le code PIN"}</h3><p class="muted">4 à 8 chiffres. Évitez 1234, 0000, votre année de naissance…</p>
        <label>Code<input type="password" id="p1" inputmode="numeric" maxlength="8" autocomplete="new-password"></label><label>Confirmer<input type="password" id="p2" inputmode="numeric" maxlength="8" autocomplete="new-password"></label>
        <div class="row"><button class="btn gray" id="x">Annuler</button><button class="btn green" id="ok">Enregistrer</button></div>`, (el, close) => {
        $("#x", el).onclick = close;
        $("#ok", el).onclick = guard(async () => {
          if ($("#p1", el).value !== $("#p2", el).value) throw new StockError("Les deux codes ne sont pas identiques.");
          await store.setPin($("#p1", el).value); close(); pinUntil = 0; render(); toast("Code PIN enregistré");
        });
      });
    });
    if ($("#pr")) $("#pr").onclick = guard(async () => { if (await pinPrompt("supprimer le code PIN") && await confirmBox("Supprimer le code PIN ?\nPlus aucune action ne sera protégée.", "Supprimer", true)) { await store.setPin(""); render(); toast("Code PIN supprimé"); } });
    $("#jr").onclick = () => go("more", "journal");
    $("#bk").onclick = () => saveBlob(JSON.stringify(store.exportSnapshot()), `stock_${today()}.json`, "application/json");
    $("#bc").onclick = guard(async () => {
      const pw = await passwordBox("Sauvegarde chiffrée", true); if (!pw) return;
      saveBlob(await encryptSnap(store.exportSnapshot(), pw), `stock_${today()}_chiffre.ssj`, "application/octet-stream");
      store.audit("Sauvegarde chiffrée exportée"); toast("Sauvegarde chiffrée enregistrée");
    });
    $("#im").onclick = guard(async () => { if (await gerant("importer une sauvegarde")) $("#bf").click(); });
    $("#bf").onchange = guard(async (e) => {
      const f = e.target.files[0]; e.target.value = ""; if (!f) return;
      let snap; try { snap = f.name.endsWith(".gz") ? await Cloud.gunzip(await f.arrayBuffer()) : JSON.parse(await f.text()); } catch (er) { throw new StockError("Fichier illisible."); }
      if (snap && snap.format === ENC_FMT) { const pw = await passwordBox("Mot de passe de la sauvegarde"); if (!pw) return; snap = await decryptSnap(snap, pw); }
      if (!(await confirmBox("Fusionner ce fichier avec les données de l'appareil ?\n(Rien n'est perdu : les données sont additionnées.)", "Fusionner"))) return;
      const st = store.mergeSnapshot(snap); store.audit("Sauvegarde importée", f.name); render(); infoBox("Import terminé", `${st.products} produit(s), ${st.invoices} facture(s), ${st.movements} mouvement(s) reçus.`);
    });
    $("#rs").onclick = guard(async () => { if (await gerant("effacer toutes les données") && await confirmBox("Effacer TOUS les produits, mouvements et factures ?", "Effacer", true) && await confirmBox("Dernière confirmation : action définitive.\n(Pensez à exporter une sauvegarde avant.)", "Effacer", true)) { store.reset(); render(); toast("Données effacées"); } });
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
      $("#sy").onclick = () => syncNow(true); $("#re").onclick = guard(async () => { if (await gerant("restaurer depuis Google") && await confirmBox("Remplacer les données de CET appareil par la sauvegarde de Google Drive ?\n(Un fichier de sauvegarde local est téléchargé avant.)", "Restaurer", true)) syncNow(true, true); });
      $("#so").onclick = guard(async () => { if (await gerant("déconnecter Google") && await confirmBox("Se déconnecter de Google ?\nVos données restent sur cet appareil et sur votre Google Drive.", "Se déconnecter")) { Cloud.signOut(); store.audit("Compte Google déconnecté"); lastError = ""; render(); } });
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
    store = new Store(data, changed, {
      get: () => { try { return JSON.parse(localStorage.getItem(ANCHOR_KEY) || "null"); } catch (e) { return null; } },
      set: (v) => { try { localStorage.setItem(ANCHOR_KEY, JSON.stringify(v)); } catch (e) { /* ignoré */ } },
    });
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
