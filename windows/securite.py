"""Code PIN du gérant et vérification des mises à jour."""
import datetime as dt
import hashlib
import json
import secrets
import time
import urllib.request

import config

DUREE_DEVERROUILLAGE = 5 * 60   # secondes


class Pin:
    """Le PIN (4 à 8 chiffres) est stocké salé et haché dans les réglages LOCAUX (jamais synchronisés)."""

    def __init__(self, db):
        self.db = db
        self._until = 0.0

    def is_set(self):
        return bool(self.db.setting("pin_hash"))

    @staticmethod
    def _hash(pin, salt):
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()

    def set(self, pin):
        pin = str(pin).strip()
        if pin and (not pin.isdigit() or not 4 <= len(pin) <= 8):
            raise ValueError("Le code PIN doit contenir 4 à 8 chiffres.")
        if not pin:
            self.db.set_setting("pin_hash", "")
            return
        salt = secrets.token_hex(8)
        self.db.set_setting("pin_hash", f"{salt}${self._hash(pin, salt)}")
        self.unlock_for()

    def check(self, pin):
        v = self.db.setting("pin_hash")
        if not v:
            return True
        salt, h = v.split("$", 1)
        ok = secrets.compare_digest(self._hash(str(pin).strip(), salt), h)
        if ok:
            self.unlock_for()
        return ok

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
