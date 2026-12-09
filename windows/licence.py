"""Licence de StockSalimata : 7 jours d'essai, puis clé d'activation liée à l'ordinateur.

Depuis la version 1.5, la clé est une SIGNATURE NUMÉRIQUE Ed25519 du code machine :
- la clé PRIVÉE (qui permet de créer des clés) reste chez Ya2 Prod, dans licence_privee.txt, jamais publiée ;
- le logiciel ne contient que la clé PUBLIQUE ci-dessous, qui sert uniquement à VÉRIFIER une clé.
Même en démontant le fichier .exe, on ne peut donc pas fabriquer de clé.

Les anciennes clés courtes (versions 1.3 / 1.4) restent valables UNIQUEMENT pour les ordinateurs déjà activés,
listés par empreinte dans ANCIENNES_CLES (l'ancien secret n'est plus dans le logiciel)."""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import sys
import uuid

import config

ESSAI_JOURS = 7
FICHIER = config.APP_DIR / "licence.json"
REG_CLE = r"Software\Ya2Prod\StockSalimata"

# Clé publique Ed25519 de Ya2 Prod (32 octets en hexadécimal). Publique : peut figurer dans le dépôt GitHub.
PUBLIC_KEY = "1bac948bf3f788d51b666d4c2eead7ca4530f39493f0e2f46e6b19719d5a1407"

# Ordinateurs activés avec une ancienne clé : SHA-256 de « SS1|<code machine>|<clé> ».
ANCIENNES_CLES = {
    "4daa398e1018085621a3cbbbbc14cbdf724d57add5701649b84ceb6d523d429b",  # E650-5523-59E1 (PC de Sen Vitrine)
}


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


def _msg(machine):
    return ("SS2|" + machine.strip().upper()).encode()


def _clean(key):
    return "".join(ch for ch in str(key).upper() if ch.isalnum())


def normalize(key):
    """Mise en forme d'affichage : groupes de 4 (ancienne clé) ou de 5 caractères (clé signée)."""
    k = _clean(key)
    n = 4 if len(k) <= 16 else 5
    return "-".join(k[i:i + n] for i in range(0, len(k), n))


# ---------------------------------------------------------------- création (Ya2 Prod uniquement) et vérification
def make_key(machine, private_hex):
    """Clé signée pour un code machine. private_hex : contenu de licence_privee.txt (outils/generateur_cle.py)."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_hex.strip()))
    sig = sk.sign(_msg(machine))
    return normalize(base64.b32encode(sig).decode().rstrip("="))


def legacy_fingerprint(machine, key):
    return hashlib.sha256(f"SS1|{machine.strip().upper()}|{normalize(key)}".encode()).hexdigest()


def _verify_signed(k, machine, public_hex):
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        sig = base64.b32decode(k + "=" * (-len(k) % 8))
        if len(sig) != 64:
            return False
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(sig, _msg(machine))
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def check_key(key, machine=None, public_hex=None):
    public_hex = public_hex if public_hex is not None else PUBLIC_KEY
    machine = machine or machine_code()
    k = _clean(key)
    if len(k) == 16:   # ancienne clé : acceptée seulement pour un ordinateur déjà activé
        fp = legacy_fingerprint(machine, k)
        return any(hmac.compare_digest(fp, f) for f in ANCIENNES_CLES)
    if len(k) < 100:
        return False
    return _verify_signed(k, machine, public_hex)


def dev_mode():
    """Version de développement (sans licence) : uniquement en lançant le code source, jamais dans le .exe."""
    if getattr(sys, "frozen", False):
        return False
    return not PUBLIC_KEY or os.environ.get("STOCK_SALIMATA_DEV") == "1"


# ---------------------------------------------------------------- date de début d'essai (3 endroits + données)
def _read_file():
    try:
        d = json.loads(FICHIER.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_file(d):
    try:
        config.APP_DIR.mkdir(parents=True, exist_ok=True)
        FICHIER.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def _reg_get(name="debut"):
    if not sys.platform.startswith("win"):
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_CLE) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _reg_set(v, name="debut"):
    if not sys.platform.startswith("win"):
        return
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_CLE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, v)
    except OSError:
        pass


def _valid_date(s):
    try:
        return dt.date.fromisoformat(str(s)[:10]).isoformat()
    except (TypeError, ValueError):
        return None


def _db_first_use(db):
    """Plus ancienne date d'utilisation visible dans les données (factures, mouvements)."""
    dates = []
    for sql in ("SELECT MIN(date) FROM invoices", "SELECT MIN(date) FROM movements WHERE ref<>'Stock initial'"):
        try:
            r = db.cx.execute(sql).fetchone()[0]
            if r and _valid_date(r):
                dates.append(_valid_date(r))
        except Exception:
            pass
    return min(dates) if dates else None


def trial_start(db=None):
    """Plus ancienne date connue parmi : licence.json, le registre Windows et la base de données.
    Si les trois ont disparu (effacés à la main), la première facture ou le premier mouvement est pris en compte."""
    dates = [_valid_date(d) for d in (_read_file().get("debut"), _reg_get(),
                                      db.setting("trial_start") if db is not None else None)]
    dates = [d for d in dates if d]
    if not dates and db is not None:
        d0 = _db_first_use(db)
        if d0:
            dates.append(d0)
    debut = min(dates) if dates else dt.date.today().isoformat()
    d = _read_file()
    if d.get("debut") != debut:
        d["debut"] = debut
        _write_file(d)
    if _reg_get() != debut:
        _reg_set(debut)
    if db is not None and db.setting("trial_start") != debut:
        db.set_setting("trial_start", debut)
    return debut


def effective_today(db=None, today=None):
    """Date du jour protégée contre le recul de l'horloge : jamais avant la dernière date vue."""
    today = today or dt.date.today()
    seen = [_valid_date(x) for x in (_read_file().get("vu"), _reg_get("vu"), db.setting("last_seen") if db is not None else None)]
    seen = [dt.date.fromisoformat(x) for x in seen if x]
    eff = max([today] + seen)
    s = eff.isoformat()
    d = _read_file()
    if d.get("vu") != s:
        d["vu"] = s
        _write_file(d)
    if _reg_get("vu") != s:
        _reg_set(s, "vu")
    if db is not None and db.setting("last_seen") != s:
        db.set_setting("last_seen", s)
    return eff


def status(db=None, today=None):
    """{'state': 'dev'|'active'|'trial'|'expired', 'days_left', 'machine', 'key'}"""
    machine = machine_code()
    if dev_mode():
        return {"state": "dev", "days_left": None, "machine": machine, "key": ""}
    key = _read_file().get("cle", "")
    if key and check_key(key, machine):
        return {"state": "active", "days_left": None, "machine": machine, "key": normalize(key)}
    today = effective_today(db, today)
    debut = dt.date.fromisoformat(trial_start(db))
    left = ESSAI_JOURS - (today - debut).days
    return {"state": "trial" if left > 0 else "expired", "days_left": max(min(left, ESSAI_JOURS), 0), "machine": machine, "key": ""}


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
