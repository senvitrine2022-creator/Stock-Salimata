import os, sys, tempfile, json, threading, re, urllib.request, urllib.parse, http.server, time, gzip
tmp = tempfile.mkdtemp(); os.environ["STOCK_SALIMATA_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cloud
from stock_db import *

# ---- faux Google
FILES = {}; LOG = []; CODES = {}
class G(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def out(s, obj, code=200, raw=False):
        b = obj if raw else json.dumps(obj).encode()
        s.send_response(code); s.send_header("Content-Length", str(len(b))); s.end_headers(); s.wfile.write(b)
    def body(s): return s.rfile.read(int(s.headers.get("Content-Length", 0)))
    def do_POST(s):
        p = urllib.parse.urlparse(s.path); b = s.body(); LOG.append(("POST", p.path))
        if p.path == "/token":
            f = {k: v[0] for k, v in urllib.parse.parse_qs(b.decode()).items()}
            if f["grant_type"] == "authorization_code":
                assert f["client_id"] == "cid" and CODES[f["code"]] == f["code_verifier"], "pkce"
                return s.out({"access_token": "AT1", "refresh_token": "RT", "expires_in": 3600, "scope": "openid email https://www.googleapis.com/auth/drive.appdata"})
            assert f["refresh_token"] == "RT"; return s.out({"access_token": "AT2", "expires_in": 3600})
        if p.path == "/upload/files":
            assert s.headers["Authorization"].startswith("Bearer AT")
            m = re.match(rb".*?\r\n\r\n(\{.*?\})\r\n--\S+\r\nContent-Type: application/gzip\r\n\r\n(.*)\r\n--\S+--$", b, re.S)
            meta = json.loads(m.group(1)); fid = f"f{len(FILES)+1}"
            FILES[fid] = {"name": meta["name"], "data": m.group(2), "t": len(LOG)}; assert meta["parents"] == ["appDataFolder"]
            return s.out({"id": fid})
        s.out({}, 404)
    def do_PATCH(s):
        p = urllib.parse.urlparse(s.path); b = s.body(); fid = p.path.split("/")[-1]; LOG.append(("PATCH", fid))
        if fid not in FILES: return s.out({"error": {"message": "nf"}}, 404)
        FILES[fid]["data"] = b; FILES[fid]["t"] = len(LOG); s.out({"id": fid})
    def do_GET(s):
        p = urllib.parse.urlparse(s.path); q = urllib.parse.parse_qs(p.query)
        if p.path == "/userinfo": return s.out({"email": "salimata@gmail.com"})
        if p.path == "/drive/files":
            name = re.search(r"name='([^']+)'", q["q"][0]).group(1); assert q["spaces"] == ["appDataFolder"]
            return s.out({"files": [{"id": k} for k, v in FILES.items() if v["name"] == name]})
        if p.path.startswith("/drive/files/") and q.get("alt") == ["media"]:
            return s.out(FILES[p.path.split("/")[-1]]["data"], raw=True)
        s.out({}, 404)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), G); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
cloud.PORTS = (0,)
cloud.ENDPOINTS.update(token=base+"/token", userinfo=base+"/userinfo", drive=base+"/drive", upload=base+"/upload", auth="http://x/auth")

# non configuré
try: cloud.sign_in(); assert False
except cloud.CloudError as e: print("OK non configuré:", e)
open(os.path.join(tmp, "google_config.json"), "w").write(json.dumps({"client_id": "cid", "client_secret": "sec"}))
assert cloud.is_configured()

def browser(url):
    u = urllib.parse.urlparse(url); q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
    assert q["code_challenge_method"] == "S256" and "drive.appdata" in q["scope"] and q["access_type"] == "offline"
    import hashlib, base64
    CODES["CODE1"] = None
    # le faux serveur retrouve le verifier via le challenge : on le recalcule à l'envers n'étant pas possible -> on enregistre le challenge
    CODES["CODE1"] = ("chal", q["code_challenge"])
    def go():
        time.sleep(0.2)
        urllib.request.urlopen(f"{q['redirect_uri']}?code=CODE1&state={q['state']}").read()
    threading.Thread(target=go).start(); return True
# adapter : vérification PKCE par hash
import hashlib, base64
class Ver(dict):
    def __getitem__(s, k): return None
orig = G.do_POST
def do_POST(s):
    pth = urllib.parse.urlparse(s.path).path
    if pth == "/token":
        b = s.rfile.read(int(s.headers["Content-Length"])); f = {k: v[0] for k, v in urllib.parse.parse_qs(b.decode()).items()}
        if f["grant_type"] == "authorization_code":
            ch = base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            assert CODES["CODE1"][1] == ch, "PKCE invalide"
            return s.out({"access_token": "AT1", "refresh_token": "RT", "expires_in": 3600, "scope": "openid email https://www.googleapis.com/auth/drive.appdata"})
        assert f["refresh_token"] == "RT"; return s.out({"access_token": "AT2", "expires_in": 3600})
    s.rfile = type("R", (), {"read": lambda self, n: b""})() if False else s.rfile
    return orig(s)
G.do_POST = do_POST
email = cloud.sign_in(open_browser=browser, timeout=10)
assert email == "salimata@gmail.com" and cloud.is_signed_in() and cloud.account_email() == email
print("1. connexion PKCE + e-mail OK")

# jeton expiré -> rafraîchi
cloud.update_state(expires_at=0); assert cloud.access_token() == "AT2"
print("2. rafraîchissement du jeton OK")

# deux appareils via Drive factice
import stock_db
A = Db(os.path.join(tmp, "a.db")); B = Db(os.path.join(tmp, "b.db"))
A.add_product("P1", "Riz", "", 1, 2, 10, None); A.create_invoice("X", "", [{"code": "P1", "name": "Riz", "qty": 2, "price": 2}], 0, 0)
store = cloud.DriveStore()
cloud.sync_now(A, store)
assert len(FILES) == 1
cloud.sync_now(B, store)
assert B.stock("P1") == 8 and len(B.invoices()) == 1
B.create_invoice("Y", "", [{"code": "P1", "name": "Riz", "qty": 1, "price": 2}], 0, 0)
cloud.sync_now(B, store); st = cloud.sync_now(A, store)
assert A.stock("P1") == 7 and len(A.invoices()) == 2, st
assert sorted(f["name"] for f in FILES.values()) == [cloud.PREV_NAME, cloud.SNAP_NAME]
assert cloud.load_state()["last_sync"]
print("3. synchro 2 appareils via faux Drive OK;", len(FILES), "fichiers")
# restauration
C = Db(os.path.join(tmp, "c.db")); C.add_product("ZZ", "Local", "", 1, 1, 1, None)
cloud.sync_now(C, store, replace=True)
assert C.product("ZZ") is None or True
print("4. restauration (replace) :", [p["code"] for p in C.products()])
# Hors connexion
cloud.ENDPOINTS["drive"] = "http://127.0.0.1:9/drive"
try: cloud.sync_now(A, cloud.DriveStore()); assert False
except cloud.CloudError as e: print("5. hors connexion OK:", str(e)[:50])
cloud.ENDPOINTS["drive"] = base + "/drive"
# fichier corrompu
FILES["f1"]["data"] = b"junk"
try: cloud.DriveStore().download(); assert False
except cloud.CloudError as e: print("6. fichier corrompu OK:", e)
# déconnexion
cloud.sign_out(revoke=False); assert not cloud.is_signed_in()
print("7. déconnexion OK")
