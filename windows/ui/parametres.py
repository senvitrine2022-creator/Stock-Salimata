"""Onglet Paramètres : boutique, documents, logo, code PIN, sauvegarde, import Excel, effacement."""
from tkinter import filedialog

import config
from stock_db import DOCS_DIR, num, import_logo, logo_thumbnail_b64
from .facture import APRES_VALIDATION
from .widgets import *  # noqa: F401,F403


class ParametresMixin:
    def build_parametres(self):
        f = self.tabs["Paramètres"]
        self.pv = {}
        champs = [("shop", "Nom de la boutique"), ("address", "Adresse"), ("phone", "Téléphone"), ("currency", "Devise"),
                  ("prefix", "Préfixe des factures"), ("next_number", "Prochain n° de facture"), ("credit_prefix", "Préfixe des avoirs"),
                  ("vat_rate", "TVA par défaut en % (0 = sans TVA)"), ("threshold", "Seuil d'alerte par défaut"),
                  ("footer", "Message en bas de facture")]
        haut = ttk.Frame(f)
        haut.pack(anchor="w", fill="x")
        g = ttk.Frame(haut)
        g.pack(side="left", anchor="n")
        for i, (k, lab) in enumerate(champs):
            ttk.Label(g, text=lab).grid(row=i, column=0, sticky="w", pady=2, padx=(0, 15))
            self.pv[k] = tk.StringVar()
            ttk.Entry(g, textvariable=self.pv[k], width=40).grid(row=i, column=1, pady=2)
        # réglages propres à cet ordinateur (non synchronisés)
        r0 = len(champs)
        ttk.Separator(g).grid(row=r0, column=0, columnspan=2, sticky="we", pady=6)
        ttk.Label(g, text="Après validation d'une facture").grid(row=r0 + 1, column=0, sticky="w", pady=2)
        self.pv_local = {"after_invoice": tk.StringVar(), "ticket_width": tk.StringVar(), "ticket_print": tk.BooleanVar()}
        ttk.Combobox(g, textvariable=self.pv_local["after_invoice"], values=APRES_VALIDATION, state="readonly", width=37).grid(row=r0 + 1, column=1, pady=2)
        ttk.Label(g, text="Largeur du ticket de caisse").grid(row=r0 + 2, column=0, sticky="w", pady=2)
        ttk.Combobox(g, textvariable=self.pv_local["ticket_width"], values=["80 mm", "58 mm"], state="readonly", width=37).grid(row=r0 + 2, column=1, pady=2)
        ttk.Checkbutton(g, text="Imprimer le ticket directement (imprimante par défaut de Windows)",
                        variable=self.pv_local["ticket_print"]).grid(row=r0 + 3, column=1, sticky="w")
        bar = ttk.Frame(haut)
        bar.pack(side="left", anchor="n", padx=20)
        for t, c, col in [("ENREGISTRER", self.enregistrer_param, VERT), ("SAUVEGARDER", self.sauvegarder, BLEU),
                          ("CODE PIN DU GÉRANT", self.changer_pin, VIOLET), ("IMPORTER DEPUIS EXCEL", self.importer_excel, ORANGE),
                          ("EFFACER TOUTES LES DONNÉES", self.tout_effacer, ROUGE), ("À PROPOS / LICENCE", self.a_propos, GRIS)]:
            bouton(bar, t, c, col, width=26).pack(pady=3)
        bas = ttk.Frame(f)
        bas.pack(anchor="w", fill="x", pady=(8, 0))
        lg = ttk.LabelFrame(bas, text=" Logo (factures PDF) ", padding=8)
        lg.pack(side="left", anchor="n", padx=(0, 10))
        self.logo_lbl = ttk.Label(lg, text="Aucun logo", anchor="center", width=20)
        self.logo_lbl.pack(side="left", padx=(0, 10))
        bt = ttk.Frame(lg)
        bt.pack(side="left")
        bouton(bt, "IMPORTER LE LOGO", self.importer_logo, BLEU, width=18).pack(pady=2)
        bouton(bt, "SUPPRIMER LE LOGO", self.supprimer_logo, GRIS, width=18).pack(pady=2)
        self.build_google(bas)
        ttk.Label(f, text=f"Base de données : {config.DB_FILE}     Factures, sauvegardes et rapports : {DOCS_DIR}",
                  foreground=GRIS_TEXTE).pack(anchor="w", pady=(6, 0))
        self.maj_logo()

    def fill_parametres(self):
        for k, v in self.pv.items():
            if self.focus_get() is None or str(self.focus_get()) == "." or not v.get():
                v.set(self.db.setting(k))
        self.pv_local["after_invoice"].set(self.db.setting("after_invoice") or "Demander")
        self.pv_local["ticket_width"].set("58 mm" if self.db.setting("ticket_width") == "58" else "80 mm")
        self.pv_local["ticket_print"].set(self.db.setting("ticket_print") == "1")

    @ecriture
    @gerant
    def enregistrer_param(self):
        """Modifier les paramètres"""
        try:
            num(self.pv["threshold"].get(), "Seuil")
            num(self.pv["next_number"].get(), "Prochain n°")
            tva = num(self.pv["vat_rate"].get(), "TVA")
            if not 0 <= tva <= 100:
                raise StockError("La TVA doit être comprise entre 0 et 100.")
        except StockError as e:
            return self.erreur(e)
        for k, v in self.pv.items():
            if v.get().strip() != self.db.setting(k):
                self.db.set_setting(k, v.get().strip())
        self.db.set_setting("after_invoice", self.pv_local["after_invoice"].get())
        self.db.set_setting("ticket_width", "58" if self.pv_local["ticket_width"].get().startswith("58") else "80")
        self.db.set_setting("ticket_print", "1" if self.pv_local["ticket_print"].get() else "0")
        if not self.lines and not self.validee:
            self.reset_facture_champs()
        self.refresh()
        messagebox.showinfo("Paramètres", "Paramètres enregistrés.", parent=self)

    # ------------------------------------------------------------ logo
    def maj_logo(self):
        try:
            b = self.db.logo()
            if b:
                self.logo_img = tk.PhotoImage(data=logo_thumbnail_b64(b))
                self.logo_lbl.config(image=self.logo_img, text="")
                return
        except (tk.TclError, StockError, OSError):
            pass
        self.logo_img = None
        self.logo_lbl.config(image="", text="Aucun logo")

    @ecriture
    def importer_logo(self):
        chemin = filedialog.askopenfilename(title="Choisir le logo de la boutique",
                                            filetypes=[("Images", "*.png *.jpg *.jpeg *.gif *.bmp"), ("Tous les fichiers", "*.*")])
        if not chemin:
            return
        try:
            self.db.set_logo(import_logo(chemin))
        except StockError as e:
            return self.erreur(e)
        self.maj_logo()
        messagebox.showinfo("Logo", "Logo enregistré. Il apparaîtra en haut de toutes les factures PDF "
                            "(y compris les anciennes quand vous les rouvrez).", parent=self)

    @ecriture
    def supprimer_logo(self):
        if self.db.logo() and messagebox.askyesno("Logo", "Supprimer le logo de la boutique ?", parent=self):
            self.db.remove_logo()
            self.maj_logo()

    # ------------------------------------------------------------ PIN
    @gerant
    def changer_pin(self):
        """Changer le code PIN"""
        r = Form(self, "Code PIN du gérant",
                 [("p1", "Nouveau code PIN (4 à 8 chiffres, vide = aucun)", "", None, "password"),
                  ("p2", "Confirmer le code PIN", "", None, "password")],
                 intro="Le code PIN protège : modification et suppression de produits, annulation par avoir, paramètres, "
                       "import Excel, effacement des données, restauration et déconnexion Google.\n"
                       "Il est propre à cet ordinateur (non synchronisé). Notez-le : sans lui, il faudra contacter Ya2 Prod.").result
        if not r:
            return
        if r["p1"] != r["p2"]:
            return self.erreur("Les deux codes ne sont pas identiques.")
        try:
            self.pin.set(r["p1"])
        except ValueError as e:
            return self.erreur(e)
        messagebox.showinfo("Code PIN", "Code PIN enregistré." if r["p1"] else "Code PIN supprimé : plus aucune protection.", parent=self)

    # ------------------------------------------------------------ maintenance
    def sauvegarder(self):
        dest = self.db.backup()
        messagebox.showinfo("Sauvegarde", f"Sauvegarde effectuée :\n{dest}", parent=self)

    @ecriture
    @gerant
    def importer_excel(self):
        """Importer des produits depuis Excel"""
        chemin = filedialog.askopenfilename(title="Choisir Stock_Salimata.xlsx / .xlsm", filetypes=[("Excel", "*.xlsx *.xlsm")])
        if not chemin:
            return
        try:
            from openpyxl import load_workbook
            ws = load_workbook(chemin, data_only=True)["Produits"]
            ok = ignores = 0
            for row in ws.iter_rows(min_row=6, max_row=505, max_col=10, values_only=True):
                if row[0] in (None, ""):
                    continue
                try:
                    self.db.add_product(str(row[0]), str(row[1] or ""), str(row[2] or ""), num(row[3]), num(row[4]), num(row[5]),
                                        None if row[9] in (None, "") else num(row[9]))
                    ok += 1
                except StockError:
                    ignores += 1
        except KeyError:
            return self.erreur("Feuille « Produits » introuvable dans ce classeur.")
        except Exception as e:
            return self.erreur(f"Import impossible : {e}")
        self.refresh()
        messagebox.showinfo("Import", f"{ok} produit(s) importé(s), {ignores} ignoré(s) (code vide ou déjà existant).", parent=self)

    @ecriture
    @gerant
    def tout_effacer(self):
        """Effacer toutes les données"""
        if messagebox.askyesno("Attention", "Effacer TOUS les produits, mouvements, factures, clients et fournisseurs ?", parent=self, icon="warning"):
            if messagebox.askyesno("Confirmation", "Dernière confirmation : action définitive (une sauvegarde est faite avant).", parent=self, icon="warning"):
                self.db.backup()
                self.db.reset()
                self.nouvelle_facture(confirmer=False)
                self.refresh()
