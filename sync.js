/* Stock Salimata (PWA) - synchronisation facultative avec le compte Google (Drive, espace caché « appDataFolder »).
   Même fichier que le logiciel Windows : stock-salimata.json.gz (instantané compressé). */
(function (root) {
  "use strict";
  const SCOPE = "openid email https://www.googleapis.com/auth/drive.appdata";
  const SNAP_NAME = "stock-salimata.json.gz", PREV_NAME = "stock-salimata-precedent.json.gz";
  const KEY = "ss_google";
  const DRIVE = "https://www.googleapis.com/drive/v3", UPLOAD = "https://www.googleapis.com/upload/drive/v3";
  const cfg = () => root.SS_CONFIG || {};
  let token = null, tokenExp = 0, gsiPromise = null;

  class CloudError extends Error {}

  const state = () => { try { return JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { return {}; } };
  const setState = (o) => { try { localStorage.setItem(KEY, JSON.stringify(Object.assign(state(), o))); } catch (e) { /* ignoré */ } };
  const clearState = () => { try { localStorage.removeItem(KEY); } catch (e) { /* ignoré */ } token = null; tokenExp = 0; };
  const isConfigured = () => !!(cfg().GOOGLE_CLIENT_ID || "").trim();
  const isSignedIn = () => !!state().email;
  const hasToken = () => !!token && Date.now() < tokenExp;

  function loadGsi() {
    if (root.google && root.google.accounts && root.google.accounts.oauth2) return Promise.resolve();
    if (gsiPromise) return gsiPromise;
    gsiPromise = new Promise((res, rej) => {
      const s = document.createElement("script");
      const t = setTimeout(() => { gsiPromise = null; rej(new CloudError("Pas de connexion Internet : la synchronisation se fera plus tard.")); }, 15000);
      s.src = "https://accounts.google.com/gsi/client";
      s.onload = () => { clearTimeout(t); res(); };
      s.onerror = () => { clearTimeout(t); gsiPromise = null; rej(new CloudError("Pas de connexion Internet : la synchronisation se fera plus tard.")); };
      document.head.appendChild(s);
    });
    return gsiPromise;
  }

  /** Obtient un jeton d'accès (fenêtre Google). first=true : choix du compte + consentement. */
  async function getToken(first) {
    if (hasToken()) return token;
    if (!isConfigured()) throw new CloudError("La connexion Google n'est pas encore configurée dans cette version (voir le guide). L'application fonctionne normalement hors connexion.");
    if (!navigator.onLine) throw new CloudError("Pas de connexion Internet : la synchronisation se fera plus tard.");
    await loadGsi();
    return new Promise((res, rej) => {
      const client = root.google.accounts.oauth2.initTokenClient({
        client_id: cfg().GOOGLE_CLIENT_ID.trim(), scope: SCOPE, login_hint: state().email || undefined,
        callback: (r) => {
          if (r.error) return rej(new CloudError(r.error === "access_denied" ? "Connexion Google refusée ou annulée." : "Connexion Google impossible (" + r.error + ")."));
          if (!root.google.accounts.oauth2.hasGrantedAllScopes(r, "https://www.googleapis.com/auth/drive.appdata"))
            return rej(new CloudError("L'autorisation de sauvegarde n'a pas été accordée. Réessayez en cochant toutes les cases."));
          token = r.access_token; tokenExp = Date.now() + (Number(r.expires_in || 3600) - 60) * 1000; res(token);
        },
        error_callback: (e) => rej(new CloudError(e && e.type === "popup_blocked_by_browser" ? "Le navigateur a bloqué la fenêtre Google. Touchez « Synchroniser » pour vous reconnecter."
          : e && e.type === "popup_closed" ? "Connexion Google annulée." : "Connexion Google impossible.")),
      });
      client.requestAccessToken({ prompt: first ? "select_account consent" : "" });
    });
  }

  async function api(url, opt = {}) {
    let r;
    try { r = await fetch(url, Object.assign({}, opt, { headers: Object.assign({ Authorization: "Bearer " + token }, opt.headers || {}) })); }
    catch (e) { throw new CloudError("Pas de connexion Internet (ou Google est injoignable). Vos données restent sur cet appareil."); }
    if (!r.ok) {
      if (r.status === 401) { token = null; throw new CloudError("La connexion Google a expiré. Touchez « Synchroniser » pour vous reconnecter."); }
      if (r.status === 403) throw new CloudError("Accès refusé par Google (API Drive non activée ou autorisation manquante).");
      if (r.status === 404) throw new CloudError("404");
      if (r.status === 429 || r.status >= 500) throw new CloudError("Google est momentanément indisponible. Réessayez dans quelques minutes.");
      throw new CloudError("Erreur Google (" + r.status + ").");
    }
    return r;
  }

  async function gzip(obj) {
    const s = new Blob([JSON.stringify(obj)]).stream().pipeThrough(new CompressionStream("gzip"));
    return new Response(s).blob();
  }
  async function gunzip(buf) {
    try {
      const s = new Blob([buf]).stream().pipeThrough(new DecompressionStream("gzip"));
      return JSON.parse(await new Response(s).text());
    } catch (e) { throw new CloudError("Le fichier de sauvegarde sur Google Drive est illisible."); }
  }
  async function find(name) {
    const q = new URLSearchParams({ spaces: "appDataFolder", q: `name='${name}' and trashed=false`, fields: "files(id)", pageSize: "10", orderBy: "modifiedTime desc" });
    const r = await api(`${DRIVE}/files?${q}`);
    const f = (await r.json()).files || [];
    return f.length ? f[0].id : null;
  }
  async function write(name, blob, id) {
    if (id) {
      try { await api(`${UPLOAD}/files/${id}?uploadType=media`, { method: "PATCH", headers: { "Content-Type": "application/gzip" }, body: blob }); return id; }
      catch (e) { if (e.message !== "404") throw e; }
    }
    const b = "ss" + Math.random().toString(16).slice(2);
    const meta = JSON.stringify({ name, parents: ["appDataFolder"] });
    const body = new Blob([`--${b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n${meta}\r\n--${b}\r\nContent-Type: application/gzip\r\n\r\n`, blob, `\r\n--${b}--`]);
    const r = await api(`${UPLOAD}/files?uploadType=multipart&fields=id`, { method: "POST", headers: { "Content-Type": "multipart/related; boundary=" + b }, body });
    return (await r.json()).id;
  }
  async function read(id) { return (await api(`${DRIVE}/files/${id}?alt=media`)).arrayBuffer(); }

  /** Connexion : renvoie l'adresse e-mail. */
  async function signIn() {
    await getToken(true);
    const r = await api("https://openidconnect.googleapis.com/v1/userinfo");
    const email = (await r.json()).email || "";
    setState({ email, auto: true, last_sync: "" });
    return email;
  }
  function signOut() {
    const t = token;
    clearState();
    if (t && root.google && root.google.accounts && root.google.accounts.oauth2) { try { root.google.accounts.oauth2.revoke(t, () => {}); } catch (e) { /* ignoré */ } }
  }
  async function download(tok) { await getToken(false); const id = await find(SNAP_NAME); return id ? gunzip(await read(id)) : null; }
  async function upload(snap) {
    await getToken(false);
    const blob = await gzip(snap), cur = await find(SNAP_NAME);
    if (cur) { try { await write(PREV_NAME, new Blob([await read(cur)]), await find(PREV_NAME)); } catch (e) { /* version précédente facultative */ } }
    await write(SNAP_NAME, blob, cur);
    const d = new Date(), p = (n) => String(n).padStart(2, "0");
    const stamp = `${p(d.getDate())}/${p(d.getMonth() + 1)}/${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
    setState({ last_sync: stamp });
    return stamp;
  }

  root.SSCloud = { CloudError, state, setState, isConfigured, isSignedIn, hasToken, signIn, signOut, download, upload, gzip, gunzip };
})(typeof self !== "undefined" ? self : globalThis);
