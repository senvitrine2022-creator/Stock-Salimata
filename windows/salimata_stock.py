"""StockSalimata - Gestion de stock et factures (Windows 10/11).

Point d'entrée : prépare les dossiers, le journal d'erreurs, l'affichage haute résolution, puis ouvre la fenêtre.
L'interface est dans le dossier ui/ (un module par onglet), les données dans stock_db.py."""
import sys

import config


def demarrer():
    config.setup_logging()
    config.set_dpi_awareness()
    try:
        migre = config.migrate_old_location()
    except Exception:
        config.log.exception("Migration de l'ancienne base impossible")
        migre = False
    if migre:     # mise à jour depuis la 1.3 : l'essai de 7 jours commence aujourd'hui (pas à la première facture)
        import licence
        licence.trial_start()
    from stock_db import Db
    from ui.app import App
    try:
        db = Db()
    except Exception as e:
        config.log.exception("Ouverture de la base impossible")
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("StockSalimata", f"Impossible d'ouvrir la base de données :\n{e}\n\nJournal : {config.LOG_FILE}")
        sys.exit(1)
    App(db, migre).mainloop()


if __name__ == "__main__":
    demarrer()
