"""Générateur de clés d'activation StockSalimata (RÉSERVÉ À YA2 PROD - ne pas distribuer).

Utilisation :  python generateur_cle.py ABCD-1234-EF56
(le client lit son « code machine » dans Aide > À propos, ou dans la fenêtre d'activation)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from licence import make_key  # noqa: E402

try:
    from licence_secret import SECRET
except ImportError:
    sys.exit("licence_secret.py introuvable : placez-le dans le dossier du projet (jamais sur GitHub).")

if __name__ == "__main__":
    code = sys.argv[1] if len(sys.argv) > 1 else input("Code machine du client : ")
    print("Clé d'activation :", make_key(code, SECRET))
    if len(sys.argv) <= 1:
        input("Appuyez sur Entrée pour fermer...")
