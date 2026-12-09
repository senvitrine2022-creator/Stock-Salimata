"""Fenêtre principale : assemble les onglets, licence, code PIN, À propos, mises à jour."""
import queue
import threading
import webbrowser

import cloud
import config
import licence
import securite
from stock_db import ENTREE, SORTIE, today, fmt
from .widgets import *  # noqa: F401,F403
from .produits import ProduitsMixin
from .facture import FactureMixin
from .historique import HistoriqueMixin
from .clients import ClientsMixin
from .achats import AchatsMixin
from .rapports import RapportsMixin
from .parametres import ParametresMixin
from .sync import SyncMixin

ONGLETS = ("Accueil", "Produits", "Mouvements", "Facture", "Historique", "Clients", "Fournisseurs", "Rapports",
           "Tableau de bord", "Paramètres")


class App(ProduitsMixin, FactureMixin, HistoriqueMixin, ClientsMixin, AchatsMixin, RapportsMixin, ParametresMixin, SyncMixin, tk.Tk):
    def __init__(self, db, migre=False):
        super().__init__()
        self.db = db
        self.pin = securite.Pin(db)
        self.licence = licence.status(db)
        self.erreur_affichee = False
        self.sync_busy, self.sync_q, self.sync_apres, self.fermeture = False, queue.Queue(), None, False
        self.maj_q = queue.Queue()
        self.protocol("WM_DELETE_WINDOW", self.fermer)
        self.title("Gestion de stock et factures")
        self.geometry("1200x740")
        self.minsize(1000, 640)
        self.report_callback_exception = self.sur_exception
        icone = config.resource("icon.ico")
        if icone:
            try:
                self.iconbitmap(icone)
            except tk.TclError:
                pass
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Treeview", rowheight=24, font=("Arial", 10))
        style.configure("Treeview.Heading", font=("Arial", 10, "bold"), background=VERT_FONCE, foreground="white")
        self.lines, self.validee, self.dernier = [], False, None
        pied = tk.Frame(self, bg="#EEF2F0")
        pied.pack(side="bottom", fill="x")
        self.lbl_licence = tk.Label(pied, text="", bg="#EEF2F0", fg=ROUGE, font=("Arial", 9, "bold"), cursor="hand2")
        self.lbl_licence.pack(side="right", padx=10)
        self.lbl_licence.bind("<Button-1>", lambda e: self.activer())
        tk.Label(pied, text=f"StockSalimata {config.VERSION}  ·  © {config.EDITEUR} 2026  ·  ya2prod1993@gmail.com  ·  Pout, Sénégal, +221 77 760 65 88",
                 bg="#EEF2F0", fg=GRIS_TEXTE, font=("Arial", 9)).pack(side="left", padx=10, pady=3)
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True)
        self.tabs = {}
        for nom in ONGLETS:
            f = ttk.Frame(self.nb, padding=10)
            self.nb.add(f, text=nom)
            self.tabs[nom] = f
        self.build_accueil()
        self.build_produits()
        self.build_mouvements()
        self.build_facture()
        self.build_historique()
        self.build_clients()
        self.build_fournisseurs()
        self.build_rapports()
        self.build_tableau()
        self.build_parametres()
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self.refresh())
        self.refresh()
        self.reset_facture_champs()
        self.maj_licence()
        self.after(150, self.sync_poll)
        self.after(500, self.maj_poll)
        if cloud.is_signed_in() and cloud.load_state().get("auto", True):
            self.after(2000, lambda: self.sync_lancer(silencieux=True))
            self.after(300000, self.sync_periodique)
        self.after(4000, lambda: self.verifier_maj(manuel=False))
        if migre:
            self.after(600, lambda: messagebox.showinfo(
                "Nouvelle version", f"StockSalimata {config.VERSION} : vos données ont été déplacées dans un dossier local "
                f"plus sûr (hors OneDrive) :\n{config.APP_DIR}\n\nFactures, sauvegardes et rapports restent dans :\n{config.DOCS_DIR}",
                parent=self))
        if self.licence["state"] == "expired":
            self.after(800, self.activer)

    # ------------------------------------------------------------ utilitaires
    def aller(self, nom):
        self.nb.select(self.tabs[nom])

    def erreur(self, e):
        erreur(self, e)

    def sur_exception(self, exc, val, tb):
        if isinstance(val, StockError):
            self.erreur(val)
            return
        config.log.error("Erreur dans l'interface", exc_info=(exc, val, tb))
        messagebox.showerror("Erreur inattendue", f"{exc.__name__} : {val}\n\nLes détails sont enregistrés dans le journal :\n"
                             f"{config.LOG_FILE}\n(Paramètres > À propos > Ouvrir le journal, à envoyer à Ya2 Prod).", parent=self)

    def selection(self, tree):
        s = tree.selection()
        return tree.item(s[0])["values"] if s else None

    def onglet(self):
        try:
            return self.nb.tab(self.nb.select(), "text")
        except tk.TclError:
            return ""

    def refresh(self):
        try:
            self.titre()
            self.fill_produits()
            self.fill_mouvements()
            self.fill_historique()
            self.fill_clients()
            self.fill_fournisseurs()
            self.fill_tableau()
            self.fill_parametres()
            self.fill_facture_header()
            if self.onglet() == "Rapports":
                self.fill_rapports()
            self.erreur_affichee = False
        except StockError as e:
            if not self.erreur_affichee:
                self.erreur_affichee = True
                self.erreur(e)

    def titre(self):
        mail = cloud.account_email() if cloud.is_signed_in() else ""
        self.title(f"{self.db.setting('shop')} - StockSalimata {config.VERSION}" + (f" - {mail}" if mail else ""))
        self.lbl_titre.config(text=self.db.setting("shop"))

    # ------------------------------------------------------------ licence
    def maj_licence(self):
        st = self.licence
        txt = "" if st["state"] in ("dev", "active") else licence.label(st) + "  —  Activer"
        self.lbl_licence.config(text=txt)

    def peut_ecrire(self, silencieux=False):
        if self.licence["state"] != "expired":
            return True
        if not silencieux:
            self.activer()
        return False

    def activer(self):
        st = self.licence
        if st["state"] in ("dev", "active"):
            return self.a_propos()
        intro = (f"{licence.label(st)}.\n\nPour activer StockSalimata, envoyez ce CODE MACHINE à Ya2 Prod "
                 f"(WhatsApp +221 77 760 65 88 ou ya2prod1993@gmail.com) :\n\n        {st['machine']}\n\n"
                 "Vous recevrez une clé d'activation : copiez-la EN ENTIER et collez-la ci-dessous (Ctrl+V)."
                 + ("\n\nEn attendant, le logiciel reste consultable (lecture seule)." if st["state"] == "expired" else ""))
        self.clipboard_clear()
        self.clipboard_append(st["machine"])
        r = Form(self, "Activation de StockSalimata", [("cle", "Clé d'activation", "", None)], ok="Activer",
                 intro=intro + "\n(Le code machine a été copié : vous pouvez le coller dans WhatsApp.)").result
        if not r or not r["cle"]:
            return
        if licence.activate(r["cle"]):
            self.db.audit("Licence activée", f"Code machine {st['machine']}")
            self.licence = licence.status(self.db)
            self.maj_licence()
            messagebox.showinfo("Activation", "Merci ! StockSalimata est activé définitivement sur cet ordinateur.", parent=self)
        else:
            self.erreur("Clé d'activation incorrecte pour cet ordinateur. Vérifiez la saisie ou contactez Ya2 Prod.")

    # ------------------------------------------------------------ code PIN
    def demander_pin(self, action=""):
        if self.pin.unlocked():
            return True
        while True:
            bloque = self.pin.locked_for()
            if bloque:
                self.erreur(str(securite.PinBloque(bloque)) + "\nChaque essai est enregistré dans le journal d'audit.")
                return False
            r = Form(self, "Code PIN du gérant", [("pin", "Code PIN", "", None, "password")], ok="Déverrouiller",
                     intro=f"Action protégée{' : ' + action if action else ''}.\nSaisissez le code PIN du gérant.").result
            if not r:
                return False
            try:
                if self.pin.check(r["pin"]):
                    return True
            except securite.PinBloque as e:
                self.erreur(str(e))
                return False
            config.log.warning("Code PIN incorrect (%s)", action)
            restants = securite.ESSAIS_AVANT_BLOCAGE - self.pin._fails() % securite.ESSAIS_AVANT_BLOCAGE
            if self.pin.locked_for():
                continue
            messagebox.showwarning("Code PIN", f"Code incorrect. Encore {restants} essai(s) avant blocage temporaire.", parent=self)

    # ------------------------------------------------------------ À propos et mises à jour
    def a_propos(self):
        st = self.licence = licence.status(self.db)
        self.maj_licence()
        w = tk.Toplevel(self)
        w.title("À propos de StockSalimata")
        w.resizable(False, False)
        w.transient(self)
        ttk.Label(w, text="StockSalimata", font=("Arial", 20, "bold"), foreground=VERT_FONCE).pack(padx=30, pady=(18, 0))
        ttk.Label(w, text=f"Version {config.VERSION}  —  Gestion de stock et factures", font=("Arial", 11)).pack()
        g = ttk.Frame(w, padding=(30, 12))
        g.pack()
        lignes = [("Éditeur", f"{config.EDITEUR}"), ("Contact", config.CONTACT), ("Licence", licence.label(st)),
                  ("Code machine", st["machine"]), ("Base de données", str(config.DB_FILE)), ("Documents", str(config.DOCS_DIR)),
                  ("Journal d'erreurs", str(config.LOG_FILE))]
        for i, (a, b) in enumerate(lignes):
            ttk.Label(g, text=a + " :", font=("Arial", 10, "bold")).grid(row=i, column=0, sticky="nw", padx=(0, 10), pady=2)
            e = ttk.Entry(g, width=66)
            e.insert(0, b)
            e.config(state="readonly")
            e.grid(row=i, column=1, sticky="w", pady=2)
        bar = ttk.Frame(w)
        bar.pack(pady=(0, 16))
        if st["state"] in ("trial", "expired"):
            bouton(bar, "ACTIVER", lambda: (w.destroy(), self.activer()), VERT, width=14).pack(side="left", padx=4)
        bouton(bar, "MISES À JOUR", lambda: self.verifier_maj(manuel=True), BLEU, width=14).pack(side="left", padx=4)
        bouton(bar, "OUVRIR LE JOURNAL", lambda: ouvrir(config.LOG_FILE) if config.LOG_FILE.exists() else None, GRIS, width=18).pack(side="left", padx=4)
        bouton(bar, "DOSSIER DOCUMENTS", lambda: ouvrir(config.DOCS_DIR), GRIS, width=18).pack(side="left", padx=4)
        bouton(bar, "FERMER", w.destroy, ROUGE, width=10).pack(side="left", padx=4)

    def verifier_maj(self, manuel=False):
        def travail():
            try:
                # la date de vérification est écrite ici, par le thread principal (SQLite : un seul thread)
                self.maj_q.put(("ok", securite.update_available(None, force=True), manuel))
            except Exception as e:  # noqa
                config.log.info("Vérification des mises à jour impossible : %s", e)
                self.maj_q.put(("erreur", str(e), manuel))
        if not manuel and self.db.setting("last_update_check") == today():
            return
        if not manuel:
            self.db.set_setting("last_update_check", today())
        threading.Thread(target=travail, daemon=True).start()

    def maj_poll(self):
        try:
            while True:
                try:
                    kind, res, manuel = self.maj_q.get_nowait()
                except queue.Empty:
                    break
                if kind == "erreur":
                    if manuel:
                        messagebox.showwarning("Mises à jour", "Vérification impossible (pas d'Internet ?).", parent=self)
                elif res:
                    v, page, setup = res
                    if messagebox.askyesno("Mise à jour disponible", f"La version {v} de StockSalimata est disponible "
                                           f"(vous avez la {config.VERSION}).\n\nOuvrir la page de téléchargement ?", parent=self):
                        webbrowser.open(setup or page)
                elif manuel:
                    messagebox.showinfo("Mises à jour", f"Vous avez la dernière version ({config.VERSION}).", parent=self)
        finally:
            self.after(1000, self.maj_poll)

    # ------------------------------------------------------------ Accueil
    def build_accueil(self):
        f = self.tabs["Accueil"]
        self.lbl_titre = ttk.Label(f, text="", font=("Arial", 26, "bold"), foreground=VERT_FONCE)
        self.lbl_titre.pack(pady=(10, 0))
        ttk.Label(f, text="Gestion de stock et factures", font=("Arial", 12)).pack(pady=(0, 15))
        g = ttk.Frame(f)
        g.pack()
        btns = [("ENTRÉE DE STOCK / ACHAT", lambda: self.mouvement(ENTREE), VERT), ("SORTIE DE STOCK", lambda: self.mouvement(SORTIE), ROUGE),
                ("NOUVELLE FACTURE", self.nouvelle_facture, OR), ("HISTORIQUE DES FACTURES", lambda: self.aller("Historique"), VIOLET),
                ("NOUVEAU PRODUIT", self.nouveau_produit, BLEU), ("LISTE DES PRODUITS", lambda: self.aller("Produits"), BLEU),
                ("CLIENTS ET CRÉDITS", lambda: self.aller("Clients"), "#B03A2E"), ("FOURNISSEURS", lambda: self.aller("Fournisseurs"), "#6E2C00"),
                ("RAPPORTS", lambda: self.aller("Rapports"), ORANGE), ("TABLEAU DE BORD", lambda: self.aller("Tableau de bord"), ORANGE),
                ("ALERTES DE STOCK", self.alertes, ROUGE), ("SAUVEGARDER", self.sauvegarder, VERT),
                ("PARAMÈTRES", lambda: self.aller("Paramètres"), GRIS), ("QUITTER", self.fermer, GRIS)]
        for i, (t, c, col) in enumerate(btns):
            bouton(g, t, c, col, width=30, height=2).grid(row=i // 2, column=i % 2, padx=10, pady=6)

    # ------------------------------------------------------------ Tableau de bord
    def build_tableau(self):
        f = self.tabs["Tableau de bord"]
        ttk.Label(f, text="Tableau de bord", font=("Arial", 18, "bold"), foreground=VERT_FONCE).pack(anchor="w", pady=(0, 10))
        self.kpi = {}
        g = ttk.Frame(f)
        g.pack(anchor="w")
        items = [("products", "Nombre de produits"), ("stock_value", "Valeur du stock (prix d'achat)"), ("ruptures", "Produits en rupture"),
                 ("to_order", "Produits à commander"), ("sales_day", "Ventes du jour (factures validées, TTC)"),
                 ("cash_day", "Encaissé aujourd'hui"), ("sales_month", "Ventes du mois (factures validées, TTC)"),
                 ("unpaid", "Crédits clients (impayés)"), ("supplier_debt", "Dette envers les fournisseurs")]
        for i, (k, lab) in enumerate(items):
            ttk.Label(g, text=lab, font=("Arial", 12)).grid(row=i, column=0, sticky="w", padx=(0, 30), pady=6)
            self.kpi[k] = ttk.Label(g, text="", font=("Arial", 14, "bold"), foreground=VERT_FONCE)
            self.kpi[k].grid(row=i, column=1, sticky="e")

    def fill_tableau(self):
        s, cur = self.db.stats(), self.db.setting("currency")
        s["cash_day"] = self.db.report(today(), today())["cashed"]
        for k, w in self.kpi.items():
            money = k in ("stock_value", "sales_day", "sales_month", "unpaid", "supplier_debt", "cash_day")
            w.config(text=f"{fmt(s[k])} {cur}" if money else f"{s[k]:g}",
                     foreground=ROUGE if (k in ("unpaid", "supplier_debt", "ruptures") and s[k] > 0) else VERT_FONCE)

    # ------------------------------------------------------------ fermeture
    def fermer(self):
        """Quitter : sauvegarde locale du jour, puis dernière synchronisation Google (courte) si connecté."""
        if self.fermeture:
            return self.destroy()
        self.fermeture = True
        try:
            from stock_db import DOCS_DIR
            dossier = DOCS_DIR / "Sauvegardes"
            if not list(dossier.glob(f"stock_{today().replace('-', '')}_*.db")):
                self.db.backup()
        except Exception as e:  # noqa
            config.log.warning("Sauvegarde automatique impossible : %s", e)
        if cloud.is_signed_in() and cloud.load_state().get("auto", True) and self.peut_ecrire(silencieux=True):
            self.title("Synchronisation avant fermeture…")
            self.after(12000, self.destroy)  # on ne bloque jamais la fermeture
            self.sync_lancer(silencieux=True, apres=self.destroy)
        else:
            self.destroy()
