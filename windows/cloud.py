"""Compte Google FACULTATIF : sauvegarde des données et utilisation sur plusieurs appareils.

Principe : le logiciel fonctionne toujours hors connexion. Quand l'utilisateur se connecte avec son compte Google,
un instantané compressé de la base est déposé dans l'espace caché « appDataFolder » de son Google Drive
(visible uniquement par ce logiciel). Chaque appareil dépose / récupère cet instantané et fusionne (voir stock_db.merge_snapshot).

Uniquement la bibliothèque standard (aucune dépendance supplémentaire).
"""
import base64
import gzip
import hashlib
import http.server
import json
import os
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import config
import protection
from stock_db import DATA_DIR, DOCS_DIR, SNAP_FORMAT, StockError

# ----------------------------------------------------------------------------------------------
# Identifiants du client OAuth « Application Web » : jamais écrits ici (le dépôt GitHub est public).
# Le CODE SECRET n'est jamais écrit ici (le dépôt GitHub est public) : il est lu dans google_config.json
# {"client_id": "...", "client_secret": "..."} placé à côté de StockSalimata.exe (ajouté automatiquement par
# la compilation GitHub à partir du secret GOOGLE_CONFIG_JSON), ou dans le dossier de données.
GOOGLE_CLIENT_ID = ""   # lu dans google_config.json
GOOGLE_CLIENT_SECRET = ""
# ----------------------------------------------------------------------------------------------

SCOPES = "openid email https://www.googleapis.com/auth/drive.appdata"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
DRIVE_API = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3"
SNAP_NAME = "stock-salimata.json.gz"
PREV_NAME = "stock-salimata-precedent.json.gz"
# Adresses de retour (redirect URI) à déclarer dans Google Cloud : http://127.0.0.1:PORT/ pour chaque port ci-dessous.
# Un seul identifiant « Application Web » sert au logiciel Windows ET à l'application mobile (même espace Drive).
PORTS = (53682, 53683, 53684, 53685, 53686)
CLOUD_FILE = DATA_DIR / "cloud.json"
TIMEOUT = 30

# adresses surchargeables pour les tests
ENDPOINTS = {"auth": AUTH_URL, "token": TOKEN_URL, "userinfo": USERINFO_URL, "drive": DRIVE_API, "upload": DRIVE_UPLOAD}


class CloudError(StockError):
    """Erreur de connexion ou de synchronisation (message déjà en français)."""


# ---------------------------------------------------------------- configuration
def credentials():
    cid, sec = GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET
    for p in (DATA_DIR / "google_config.json", DOCS_DIR / "google_config.json", config.resource("google_config.json")):
        if not p:
            continue
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            cid, sec = d.get("client_id", cid) or cid, d.get("client_secret", sec) or sec
            break
        except (OSError, ValueError):
            pass
    return cid.strip(), sec.strip()


def is_configured():
    cid, sec = credentials()
    return bool(cid and sec)


SECRETS = ("refresh_token", "access_token")   # chiffrés avec DPAPI dans cloud.json (Windows)


def load_state():
    try:
        d = json.loads(CLOUD_FILE.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {}
    except (OSError, ValueError):
        return {}
    if "secure" in d:
        try:
            d.update(json.loads(protection.unprotect(d.pop("secure")) or "{}"))
        except (OSError, ValueError):
            config.log.warning("Jetons Google illisibles sur cette session Windows : reconnexion nécessaire.")
            for k in SECRETS:
                d.pop(k, None)
    elif any(d.get(k) for k in SECRETS) and protection.DISPONIBLE:
        save_state(dict(d))                      # ancien fichier en clair (v1.4) : chiffré dès la première lecture
    return d


def save_state(d):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    d = dict(d)
    secret = {k: d.pop(k) for k in SECRETS if k in d}
    enc = None
    if secret:
        try:
            enc = protection.protect(json.dumps(secret))
        except OSError:
            enc = None
    if enc:
        d["secure"] = enc
    else:
        d.update(secret)                         # hors Windows : en clair (fichier réservé à l'utilisateur)
    tmp = CLOUD_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, CLOUD_FILE)


def update_state(**kw):
    d = load_state()
    d.update(kw)
    save_state(d)
    return d


def is_signed_in():
    return bool(load_state().get("refresh_token"))


def account_email():
    return load_state().get("email", "")


# ---------------------------------------------------------------- HTTP
def _http(method, url, data=None, headers=None, expect_json=True):
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8", "replace"))
        except ValueError:
            detail = {}
        err = detail.get("error")
        msg = err.get("message") if isinstance(err, dict) else (detail.get("error_description") or err or "")
        e.google_error = err
        raise CloudError(_friendly(e.code, str(msg), err)) from None
    except (urllib.error.URLError, OSError, socket.timeout):
        raise CloudError("Pas de connexion Internet (ou Google est injoignable). Vos données restent enregistrées "
                         "sur cet appareil ; la synchronisation se fera plus tard.") from None
    if not expect_json:
        return body
    try:
        return json.loads(body.decode("utf-8")) if body else {}
    except ValueError:
        raise CloudError("Réponse inattendue de Google.") from None


def _friendly(code, msg, err):
    if code == 401 or err == "invalid_grant":
        return "La connexion Google a expiré ou a été retirée. Reconnectez-vous (Paramètres > Compte Google)."
    if code == 403 and ("accessNotConfigured" in msg or "has not been used in project" in msg):
        return "L'API Google Drive n'est pas activée pour ce logiciel (voir LISEZMOI_GOOGLE.txt, étape 2)."
    if code == 403:
        return "Accès refusé par Google. Reconnectez-vous en acceptant l'accès au stockage de l'application."
    if code == 429 or code >= 500:
        return "Google est momentanément indisponible. Réessayez dans quelques minutes."
    return f"Erreur Google ({code}) : {msg}" if msg else f"Erreur Google ({code})."


def _form(d):
    return urllib.parse.urlencode(d).encode("utf-8")


# ---------------------------------------------------------------- connexion (OAuth 2.0 + PKCE, boucle locale)
def _pkce():
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


_PAGE = """<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Stock Salimata</title>
<style>body{font-family:Segoe UI,Arial,sans-serif;background:#f6f1e4;color:#222;text-align:center;padding-top:15vh}
.b{display:inline-block;background:#fff;border-radius:12px;padding:32px 48px;box-shadow:0 2px 12px #0002}h1{color:%s;margin:0 0 8px}</style></head>
<body><div class="b"><h1>%s</h1><p>%s</p></div></body></html>"""


class _Catcher(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        if urllib.parse.urlparse(self.path).path != "/":
            self.send_response(404)
            self.end_headers()
            return
        self.server.result = {k: v[0] for k, v in q.items()}
        ok = "code" in q and q.get("state", [""])[0] == self.server.state
        title, text, col = (("Connexion réussie", "Vous pouvez fermer cette page et revenir au logiciel Stock Salimata.", "#2e7d32") if ok
                            else ("Connexion refusée", "Revenez au logiciel et réessayez.", "#c62828"))
        body = (_PAGE % (col, title, text)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.server.done.set()


def sign_in(open_browser=None, timeout=180, cancel=None):
    """Ouvre le navigateur pour la connexion Google ; renvoie l'adresse e-mail. À appeler depuis un thread (bloquant).

    open_browser(url) : par défaut webbrowser.open. cancel : threading.Event pour abandonner."""
    cid, sec = credentials()
    if not cid:
        raise CloudError("La connexion Google n'est pas encore configurée dans cette version du logiciel "
                         "(voir LISEZMOI_GOOGLE.txt). Le logiciel fonctionne normalement hors connexion.")
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    srv = None
    for port in PORTS:
        try:
            srv = http.server.HTTPServer(("127.0.0.1", port), _Catcher)
            break
        except OSError:
            continue
    if srv is None:
        raise CloudError("Impossible d'ouvrir le port local de connexion Google (déjà utilisé ?). Fermez les autres "
                         "copies du logiciel et réessayez.")
    srv.state, srv.done, srv.result = state, threading.Event(), None
    srv.timeout = 0.5
    redirect = f"http://127.0.0.1:{srv.server_address[1]}/"
    url = ENDPOINTS["auth"] + "?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPES,
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent select_account"})
    try:
        if not (open_browser or webbrowser.open)(url):
            raise CloudError("Impossible d'ouvrir le navigateur Internet.")
        end = time.time() + timeout
        while not srv.done.is_set():
            if cancel is not None and cancel.is_set():
                raise CloudError("Connexion annulée.")
            if time.time() > end:
                raise CloudError("Délai dépassé : la connexion Google n'a pas été terminée.")
            srv.handle_request()
    finally:
        srv.server_close()
    res = srv.result or {}
    if "code" not in res or res.get("state") != state:
        raise CloudError("Connexion Google refusée ou annulée." if res.get("error") else "Réponse de connexion invalide.")
    tok = _http("POST", ENDPOINTS["token"], _form({
        "client_id": cid, "client_secret": sec, "code": res["code"], "code_verifier": verifier,
        "grant_type": "authorization_code", "redirect_uri": redirect}),
        {"Content-Type": "application/x-www-form-urlencoded"})
    if not tok.get("refresh_token"):
        raise CloudError("Google n'a pas accordé l'accès permanent. Réessayez en acceptant toutes les autorisations demandées.")
    if "drive.appdata" not in tok.get("scope", "drive.appdata"):
        raise CloudError("L'autorisation de sauvegarde n'a pas été accordée. Réessayez en cochant toutes les cases.")
    info = _http("GET", ENDPOINTS["userinfo"], headers={"Authorization": "Bearer " + tok["access_token"]})
    email = info.get("email", "")
    save_state({"refresh_token": tok["refresh_token"], "access_token": tok["access_token"],
                "expires_at": time.time() + int(tok.get("expires_in", 3600)) - 60, "email": email,
                "auto": True, "last_sync": "", "file_id": "", "prev_id": ""})
    return email


def sign_out(revoke=True):
    st = load_state()
    if revoke and st.get("refresh_token"):
        try:
            _http("POST", "https://oauth2.googleapis.com/revoke", _form({"token": st["refresh_token"]}),
                  {"Content-Type": "application/x-www-form-urlencoded"}, expect_json=False)
        except CloudError:
            pass
    try:
        CLOUD_FILE.unlink()
    except OSError:
        pass


def access_token():
    st = load_state()
    if not st.get("refresh_token"):
        raise CloudError("Vous n'êtes pas connecté à un compte Google.")
    if st.get("access_token") and time.time() < st.get("expires_at", 0):
        return st["access_token"]
    cid, sec = credentials()
    try:
        tok = _http("POST", ENDPOINTS["token"], _form({
            "client_id": cid, "client_secret": sec, "refresh_token": st["refresh_token"], "grant_type": "refresh_token"}),
            {"Content-Type": "application/x-www-form-urlencoded"})
    except CloudError as e:
        if "expiré" in str(e):
            update_state(refresh_token="", access_token="")
        raise
    update_state(access_token=tok["access_token"], expires_at=time.time() + int(tok.get("expires_in", 3600)) - 60)
    return tok["access_token"]


# ---------------------------------------------------------------- stockage : Drive (appDataFolder) ou mémoire (tests)
class DriveStore:
    """Deux fichiers dans l'espace caché de l'application : l'instantané courant et la version précédente."""

    def _h(self, extra=None):
        h = {"Authorization": "Bearer " + access_token()}
        h.update(extra or {})
        return h

    def _find(self, name):
        q = urllib.parse.urlencode({"spaces": "appDataFolder", "q": f"name='{name}' and trashed=false",
                                    "fields": "files(id,name,modifiedTime)", "pageSize": 10, "orderBy": "modifiedTime desc"})
        files = _http("GET", f"{ENDPOINTS['drive']}/files?{q}", headers=self._h()).get("files", [])
        return files[0]["id"] if files else None

    def _read(self, fid):
        raw = _http("GET", f"{ENDPOINTS['drive']}/files/{fid}?alt=media", headers=self._h(), expect_json=False)
        return raw

    def _write(self, name, data, fid=None):
        if fid:
            try:
                _http("PATCH", f"{ENDPOINTS['upload']}/files/{fid}?uploadType=media", data,
                      self._h({"Content-Type": "application/gzip"}))
                return fid
            except CloudError as e:
                if "404" not in str(e):
                    raise
        b = "stocksalimata" + secrets.token_hex(8)
        meta = json.dumps({"name": name, "parents": ["appDataFolder"]})
        body = (f"--{b}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n--{b}\r\n"
                "Content-Type: application/gzip\r\n\r\n").encode() + data + f"\r\n--{b}--".encode()
        r = _http("POST", f"{ENDPOINTS['upload']}/files?uploadType=multipart&fields=id", body,
                  self._h({"Content-Type": f"multipart/related; boundary={b}"}))
        return r["id"]

    def download(self):
        """Renvoie l'instantané (dict) ou None s'il n'y en a pas encore."""
        fid = self._find(SNAP_NAME)
        return decode(self._read(fid)) if fid else None

    def upload(self, snap):
        data = encode(snap)
        cur = self._find(SNAP_NAME)
        if cur:  # conserve la version précédente (sécurité)
            try:
                self._write(PREV_NAME, self._read(cur), self._find(PREV_NAME))
            except CloudError:
                pass
        self._write(SNAP_NAME, data, cur)

    def download_previous(self):
        fid = self._find(PREV_NAME)
        return decode(self._read(fid)) if fid else None


class MemoryStore:
    """Faux Drive en mémoire (tests)."""

    def __init__(self):
        self.cur = self.prev = None
        self.downloads = self.uploads = 0

    def download(self):
        self.downloads += 1
        return decode(self.cur) if self.cur else None

    def upload(self, snap):
        self.uploads += 1
        self.prev, self.cur = self.cur, encode(snap)

    def download_previous(self):
        return decode(self.prev) if self.prev else None


def encode(snap):
    return gzip.compress(json.dumps(snap, separators=(",", ":"), ensure_ascii=False).encode("utf-8"), 6)


def decode(raw):
    try:
        snap = json.loads(gzip.decompress(raw).decode("utf-8"))
    except (OSError, ValueError, EOFError):
        raise CloudError("Le fichier de sauvegarde sur Google Drive est illisible.") from None
    if not isinstance(snap, dict) or snap.get("format") != SNAP_FORMAT:
        raise CloudError("Le fichier de sauvegarde sur Google Drive n'a pas le bon format.")
    return snap


# ---------------------------------------------------------------- synchronisation
def pull(store=None):
    """Étape 1 (thread) : télécharge l'instantané distant (None s'il n'existe pas)."""
    return (store or DriveStore()).download()


def push(snap, store=None):
    """Étape 3 (thread) : dépose l'instantané fusionné et mémorise l'heure."""
    (store or DriveStore()).upload(snap)
    stamp = time.strftime("%d/%m/%Y %H:%M")
    if is_signed_in():
        update_state(last_sync=stamp)
    return stamp


def sync_now(db, store=None, replace=False):
    """Synchronisation complète en un bloc (tests ou usage mono-thread) : récupère, fusionne, dépose.
    Renvoie les statistiques de fusion. Avec replace=True : remplace les données locales par celles de Google."""
    store = store or DriveStore()
    remote = store.download()
    stats = None
    if remote is not None:
        stats = db.merge_snapshot(remote, replace=replace)
    elif replace:
        raise CloudError("Aucune sauvegarde n'a été trouvée sur ce compte Google.")
    push(db.export_snapshot(), store)
    return stats or {"products": 0, "movements": 0, "invoices": 0, "payments": 0, "credit_notes": 0,
                     "renamed": [], "replaced": False, "skipped": False}
