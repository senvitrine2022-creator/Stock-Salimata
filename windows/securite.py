"""Code PIN du gérant et vérification des mises à jour."""
import datetime as dt
import hashlib
import json
import secrets
import time
import urllib.request

import config

DUREE_DEVERROUILLAGE = 5 * 60   # secondes


class PinBloque(Exception):
    """Trop d'essais : le PIN est bloqué pendant `secondes`."""

    def __init__(self, secondes):
        self.secondes = int(secondes)
        m, s = divmod(self.secondes, 60)
        duree = f"{m} min {s:02d} s" if m else f"{s} s"
        super().__init__(f"Trop de codes incorrects : réessayez dans {duree}.")


ESSAIS_AVANT_BLOCAGE = 5
BLOCAGES = (60, 5 * 60, 15 * 60, 60 * 60)   # 1 min, 5 min, 15 min, puis 1 h à chaque nouvelle série d'erreurs


class Pin:
    """Le PIN (4 à 8 chiffres) est stocké salé et haché dans les réglages LOCAUX (jamais synchronisés).
    Après 5 erreurs, il est bloqué 1 min, puis 5 min, 15 min et 1 h (le compteur survit à un redémarrage)."""

    def __init__(self, db):
        self.db = db
        self._until = 0.0

    def is_set(self):
        return bool(self.db.setting("pin_hash"))

    @staticmethod
    def _hash(pin, salt):
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 200_000).hex()

    def set(self, pin):
        pin = str(pin).strip()
        if pin and (not pin.isdigit() or not 4 <= len(pin) <= 8):
            raise ValueError("Le code PIN doit contenir 4 à 8 chiffres.")
        if pin and len(set(pin)) == 1 or pin in ("1234", "12345", "123456", "1234567", "12345678"):
            raise ValueError("Ce code PIN est trop facile à deviner. Choisissez-en un autre.")
        if not pin:
            self.db.set_setting("pin_hash", "")
            self._reset_fails()
            return
        salt = secrets.token_hex(16)
        self.db.set_setting("pin_hash", f"pbkdf2-200k${salt}${self._hash(pin, salt)}")
        self._reset_fails()
        self.unlock_for()

    # ---- compteur d'erreurs
    def _fails(self):
        try:
            return int(self.db.setting("pin_fails") or 0)
        except ValueError:
            return 0

    def _reset_fails(self):
        if self.db.setting("pin_fails") not in ("", "0"):
            self.db.set_setting("pin_fails", "0")
        if self.db.setting("pin_lock_until"):
            self.db.set_setting("pin_lock_until", "")

    def locked_for(self):
        """Secondes de blocage restantes (0 = non bloqué). Un recul de l'horloge ne prolonge ni n'annule le blocage."""
        try:
            until = float(self.db.setting("pin_lock_until") or 0)
        except ValueError:
            until = 0
        left = until - time.time()
        if left <= 0:
            return 0
        n = self._fails() // ESSAIS_AVANT_BLOCAGE
        return int(min(left, BLOCAGES[min(max(n, 1), len(BLOCAGES)) - 1]))

    def check(self, pin):
        """Vrai si le code est bon. Lève PinBloque si trop d'erreurs."""
        v = self.db.setting("pin_hash")
        if not v:
            return True
        left = self.locked_for()
        if left:
            raise PinBloque(left)
        parts = v.split("$")
        if len(parts) == 3:              # format v1.5 : pbkdf2-200k$sel$empreinte
            _, salt, h = parts
            calc = self._hash(str(pin).strip(), salt)
        else:                            # format v1.4 : sel$empreinte (100 000 itérations)
            salt, h = parts[0], parts[-1]
            calc = hashlib.pbkdf2_hmac("sha256", str(pin).strip().encode(), salt.encode(), 100_000).hex()
        ok = secrets.compare_digest(calc, h)
        if ok:
            if len(parts) != 3:          # mise à niveau transparente du hachage
                salt = secrets.token_hex(16)
                self.db.set_setting("pin_hash", f"pbkdf2-200k${salt}${self._hash(str(pin).strip(), salt)}")
            self._reset_fails()
            self.unlock_for()
            return True
        n = self._fails() + 1
        self.db.set_setting("pin_fails", str(n))
        self.db.audit("PIN incorrect", f"Essai n° {n}")
        if n % ESSAIS_AVANT_BLOCAGE == 0:
            duree = BLOCAGES[min(n // ESSAIS_AVANT_BLOCAGE, len(BLOCAGES)) - 1]
            self.db.set_setting("pin_lock_until", str(time.time() + duree))
            self.db.audit("PIN bloqué", f"{n} erreurs : blocage de {duree // 60} min")
        return False

    def unlock_for(self, seconds=DUREE_DEVERROUILLAGE):
        self._until = time.monotonic() + seconds

    def unlocked(self):
        return not self.is_set() or time.monotonic() < self._until

    def lock(self):
        self._until = 0.0


# ---------------------------------------------------------------- mises à jour
def latest_release(timeout=8):
    """Dernière version publiée sur GitHub : (version, url de la page, url de l'installateur ou None)."""
    url = f"https://api.github.com/repos/{config.DEPOT_GITHUB}/releases/latest"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "StockSalimata"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode("utf-8"))
    setup = next((a["browser_download_url"] for a in d.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
    return d.get("tag_name", "").lstrip("vV"), d.get("html_url", ""), setup


def update_available(db=None, force=False):
    """Renvoie (version, page, installateur) si une version plus récente existe ; vérifie au plus une fois par jour."""
    if db is not None and not force:
        if db.setting("last_update_check") == dt.date.today().isoformat():
            return None
        db.set_setting("last_update_check", dt.date.today().isoformat())
    v, page, setup = latest_release()
    if v and config.version_tuple(v) > config.version_tuple(config.VERSION):
        return v, page, setup
    return None
