"""Licence de StockSalimata : 7 jours d'essai, puis clé d'activation liée à l'ordinateur.

La clé = HMAC(secret Ya2 Prod, code machine). Le secret est dans licence_secret.py, qui n'est JAMAIS publié
(il est ajouté au moment de la compilation à partir du secret GitHub LICENCE_SECRET).
Sans ce fichier (version de développement), le logiciel fonctionne sans limite."""
import datetime as dt
import hashlib
import hmac
import json
import sys
import uuid

import config

ESSAI_JOURS = 7
FICHIER = config.APP_DIR / "licence.json"
REG_CLE = r"Software\Ya2Prod\StockSalimata"

try:
    from licence_secret import SECRET   # noqa: F401  (absent du dépôt public)
except Exception:
    SECRET = None


def machine_code():
    """Code de 12 caractères propre à cet ordinateur (identifiant Windows MachineGuid)."""
    raw = ""
    if sys.platform.startswith("win"):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)) as k:
                raw = winreg.QueryValueEx(k, "MachineGuid")[0]
        except OSError:
            raw = ""
    if not raw:
        raw = f"{uuid.getnode():012x}"
    h = hashlib.sha256(("StockSalimata|" + raw).encode()).hexdigest().upper()
    return f"{h[:4]}-{h[4:8]}-{h[8:12]}"


def make_key(machine, secret):
    """Clé d'activation pour un code machine (utilisée par outils/generateur_cle.py)."""
    m = machine.strip().upper()
    d = hmac.new(secret.encode() if isinstance(secret, str) else secret, ("SS1|" + m).encode(), hashlib.sha256).hexdigest().upper()
    return "-".join(d[i:i + 4] for i in range(0, 16, 4))


def normalize(key):
    k = "".join(ch for ch in str(key).upper() if ch.isalnum())
    return "-".join(k[i:i + 4] for i in range(0, len(k), 4))


def check_key(key, machine=None, secret=None):
    secret = secret or SECRET
    if not secret:
        return True
    return hmac.compare_digest(normalize(key), make_key(machine or machine_code(), secret))


# ---------------------------------------------------------------- date de début d'essai
def _read_file():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_file(d):
    config.APP_DIR.mkdir(parents=True, exist_ok=True)
    FICHIER.write_text(json.dumps(d), encoding="utf-8")


def _reg_get():
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_CLE) as k:
            return winreg.QueryValueEx(k, "debut")[0]
    except OSError:
        return None


def _reg_set(v):
    if not sys.platform.startswith("win"):
        return
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_CLE) as k:
            winreg.SetValueEx(k, "debut", 0, winreg.REG_SZ, v)
    except OSError:
        pass


def trial_start(db=None):
    """Plus ancienne date connue parmi le fichier licence.json et le registre Windows.
    Si les deux ont disparu (effacés à la main), la date de la première facture est prise en compte."""
    dates = [d for d in (_read_file().get("debut"), _reg_get()) if d]
    if not dates and db is not None:
        try:
            r = db.cx.execute("SELECT MIN(date) FROM invoices").fetchone()[0]
            if r:
                dates.append(r[:10])
        except Exception:
            pass
    debut = min(dates) if dates else dt.date.today().isoformat()
    d = _read_file()
    if d.get("debut") != debut:
        d["debut"] = debut
        _write_file(d)
    if _reg_get() != debut:
        _reg_set(debut)
    return debut


def status(db=None, today=None):
    """{'state': 'dev'|'active'|'trial'|'expired', 'days_left', 'machine', 'key'}"""
    machine = machine_code()
    if not SECRET:
        return {"state": "dev", "days_left": None, "machine": machine, "key": ""}
    key = _read_file().get("cle", "")
    if key and check_key(key, machine):
        return {"state": "active", "days_left": None, "machine": machine, "key": normalize(key)}
    today = today or dt.date.today()
    debut = dt.date.fromisoformat(trial_start(db))
    left = ESSAI_JOURS - (today - debut).days
    return {"state": "trial" if left > 0 else "expired", "days_left": max(left, 0), "machine": machine, "key": ""}


def activate(key):
    if not check_key(key):
        return False
    d = _read_file()
    d["cle"] = normalize(key)
    _write_file(d)
    return True


def label(st):
    return {"dev": "Version de développement (sans licence)",
            "active": "Activée (licence définitive)",
            "trial": f"Version d'essai : {st['days_left']} jour(s) restant(s)",
            "expired": "Essai terminé : lecture seule, activation nécessaire"}[st["state"]]
