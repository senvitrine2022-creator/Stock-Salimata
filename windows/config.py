"""Version, emplacements des fichiers et journal d'erreurs de StockSalimata."""
import logging
import logging.handlers
import os
import shutil
import sqlite3
import sys
from pathlib import Path

VERSION = "1.4.0"
APP_NAME = "StockSalimata"
EDITEUR = "Ya2 Prod"
CONTACT = "ya2prod1993@gmail.com  |  WhatsApp +221 77 760 65 88  |  Keur Seydou, Pout"
DEPOT_GITHUB = "senvitrine2022-creator/Stock-Salimata"   # vérification des mises à jour (GitHub Releases)


def _base_dirs():
    """APP_DIR : base de données et réglages (dossier local, jamais synchronisé par OneDrive).
    DOCS_DIR : factures PDF, sauvegardes et rapports (dans Documents, faciles à retrouver)."""
    force = os.environ.get("STOCK_SALIMATA_DIR")
    if force:
        return Path(force), Path(force)
    docs = Path.home() / "Documents" / APP_NAME
    local = os.environ.get("LOCALAPPDATA")
    app = Path(local) / APP_NAME if local else Path.home() / ".stocksalimata"
    return app, docs


APP_DIR, DOCS_DIR = _base_dirs()
DB_FILE = APP_DIR / "stock.db"
LOG_FILE = APP_DIR / "journal.log"
log = logging.getLogger("stocksalimata")


def resource(name):
    """Chemin d'un fichier livré avec le logiciel (à côté de l'exe, ou dans l'exe PyInstaller)."""
    for base in (getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.abspath(sys.executable)),
                 os.path.dirname(os.path.abspath(__file__))):
        if base and os.path.exists(os.path.join(base, name)):
            return os.path.join(base, name)
    return None


def setup_logging():
    """Journal d'erreurs (journal.log, 3 fichiers de 1 Mo maximum) : à envoyer à Ya2 Prod en cas de problème."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    if not log.handlers:
        h = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S"))
        log.addHandler(h)
        log.setLevel(logging.INFO)

    def hook(exc, val, tb):
        log.error("Erreur non gérée", exc_info=(exc, val, tb))
        sys.__excepthook__(exc, val, tb)
    sys.excepthook = hook
    log.info("Démarrage %s %s (%s)", APP_NAME, VERSION, sys.platform)
    return log


def migrate_old_location():
    """Versions 1.3 et antérieures : la base était dans Documents\\StockSalimata (souvent synchronisé par OneDrive,
    ce qui peut abîmer une base SQLite ouverte). On la recopie dans le dossier local, l'ancienne est conservée
    sous le nom stock.db.ancien. Renvoie True si une migration a eu lieu."""
    old = DOCS_DIR / "stock.db"
    if APP_DIR == DOCS_DIR or DB_FILE.exists() or not old.exists():
        return False
    APP_DIR.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(old)
    dst = sqlite3.connect(DB_FILE)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for name in ("cloud.json", "google_config.json"):
        if (DOCS_DIR / name).exists() and not (APP_DIR / name).exists():
            shutil.copy2(DOCS_DIR / name, APP_DIR / name)
    try:
        old.rename(DOCS_DIR / "stock.db.ancien")
        if (DOCS_DIR / "cloud.json").exists():
            (DOCS_DIR / "cloud.json").rename(DOCS_DIR / "cloud.json.ancien")
    except OSError:
        pass
    log.info("Base migrée de %s vers %s", old, DB_FILE)
    return True


def set_dpi_awareness():
    """Affichage net sur les écrans haute résolution (Windows)."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def version_tuple(v):
    out = []
    for p in str(v).lstrip("vV").split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        out.append(int(digits) if digits else 0)
    return tuple(out + [0] * (3 - len(out)))
