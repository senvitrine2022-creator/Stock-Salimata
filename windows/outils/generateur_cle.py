"""Générateur de clés d'activation StockSalimata (RÉSERVÉ À YA2 PROD - ne pas distribuer).

Il a besoin de licence_privee.txt (clé privée Ed25519, JAMAIS sur GitHub ni envoyée à un client), placé
dans le même dossier que ce script ou dans le dossier du projet.

Utilisation :  python generateur_cle.py ABCD-1234-EF56
(le client lit son « code machine » dans Paramètres > À propos / licence, ou dans la fenêtre d'activation)."""
import os
import re
import sys

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))
from licence import check_key, make_key, PUBLIC_KEY  # noqa: E402


def cle_privee():
    for p in (os.path.join(ICI, "licence_privee.txt"), os.path.join(os.path.dirname(ICI), "licence_privee.txt")):
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return f.read().strip()
    sys.exit("licence_privee.txt introuvable : placez-le à côté de ce script (jamais sur GitHub).")


if __name__ == "__main__":
    code = (sys.argv[1] if len(sys.argv) > 1 else input("Code machine du client : ")).strip().upper()
    if not re.fullmatch(r"[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}", code):
        sys.exit("Code machine invalide (format attendu : ABCD-1234-EF56).")
    cle = make_key(code, cle_privee())
    if not check_key(cle, code, PUBLIC_KEY):
        sys.exit("La clé privée ne correspond pas à la clé publique du logiciel : vérifiez licence_privee.txt.")
    print("Clé d'activation (à copier-coller en entier) :\n")
    print(cle)
    if len(sys.argv) <= 1:
        input("\nAppuyez sur Entrée pour fermer...")
