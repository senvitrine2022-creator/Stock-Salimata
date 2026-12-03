"""Onglet Facture : saisie (douchette code-barres), client, remise, TVA, mode de paiement, crédit, ticket."""
from stock_db import MODES, CREDIT, num, fmt, compute_totals, invoice_pdf, ticket_pdf
from .widgets import *  # noqa: F401,F403

APRES_VALIDATION = ["Demander", "Facture A4 (PDF)", "Ticket de caisse", "Rien"]


class FactureMixin:
    def build_facture(self):
        f = self.tabs["Facture"]
        head = ttk.Frame(f)
        head.pack(fill="x")
        self.lbl_num = ttk.Label(head, text="", font=("Arial", 14, "bold"), foreground=ROUGE)
        self.lbl_num.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 6))
        self.v_client, self.v_tel = tk.StringVar(), tk.StringVar()
        ttk.Label(head, text="Client :").grid(row=1, column=0, sticky="w")
        self.cb_client = ttk.Combobox(head, textvariable=self.v_client, width=32, postcommand=self._clients_proposes)
        self.cb_client.grid(row=1, column=1, padx=6, pady=2)
        self.cb_client.bind("<<ComboboxSelected>>", lambda e: self._client_choisi())
        ttk.Label(head, text="Téléphone :").grid(row=1, column=2, sticky="w", padx=(20, 0))
        ttk.Entry(head, textvariable=self.v_tel, width=22).grid(row=1, column=3, padx=6)
        self.lbl_dette = ttk.Label(head, text="", foreground=ROUGE)
        self.lbl_dette.grid(row=1, column=4, sticky="w", padx=10)
        for v in (self.v_client, self.v_tel):
            v.trace_add("write", lambda *a: self._maj_dette())
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=8)
        ttk.Label(bar, text="Scanner / code :").pack(side="left")
        self.v_scan = tk.StringVar()
        self.e_scan = ttk.Entry(bar, textvariable=self.v_scan, width=18)
        self.e_scan.pack(side="left", padx=(4, 10))
        self.e_scan.bind("<Return>", lambda e: self.scanner())
        bouton(bar, "Ajouter une ligne", lambda: self.form_ligne(None), BLEU, width=16).pack(side="left", padx=3)
        bouton(bar, "Modifier la ligne", self.modifier_ligne, ORANGE, width=16).pack(side="left", padx=3)
        bouton(bar, "Supprimer la ligne", self.supprimer_ligne, GRIS, width=16).pack(side="left", padx=3)
        self.lbl_scan = ttk.Label(bar, text="(douchette : cliquez dans « Scanner » puis scannez)", foreground=GRIS_TEXTE)
        self.lbl_scan.pack(side="left", padx=8)
        cols = [("code", "Code"), ("name", "Désignation"), ("qty", "Qté"), ("unit", "Unité"), ("price", "Prix unitaire"), ("total", "Total")]
        fr, self.t_fac = table(f, cols, [80, 320, 70, 70, 120, 130], height=9)
        fr.pack(fill="both", expand=True)
        self.t_fac.bind("<Double-1>", lambda e: self.modifier_ligne())
        self.t_fac.bind("<Delete>", lambda e: self.supprimer_ligne())
        bas = ttk.Frame(f)
        bas.pack(fill="x", pady=8)
        self.v_rem, self.v_unite, self.v_tva, self.v_paye = tk.StringVar(value="0"), tk.StringVar(value="Montant"), tk.StringVar(value="0"), tk.StringVar(value="")
        self.v_mode = tk.StringVar(value=MODES[0])
        ttk.Label(bas, text="Remise :").grid(row=0, column=0, sticky="e")
        ttk.Entry(bas, textvariable=self.v_rem, width=10).grid(row=0, column=1, padx=(6, 2))
        ttk.Combobox(bas, textvariable=self.v_unite, values=["Montant", "%"], state="readonly", width=8).grid(row=0, column=2, padx=(0, 10))
        ttk.Label(bas, text="TVA (%) :").grid(row=1, column=0, sticky="e")
        ttk.Entry(bas, textvariable=self.v_tva, width=10).grid(row=1, column=1, padx=(6, 2), pady=3)
        ttk.Label(bas, text="Montant payé :").grid(row=2, column=0, sticky="e")
        ttk.Entry(bas, textvariable=self.v_paye, width=10).grid(row=2, column=1, padx=(6, 2))
        ttk.Label(bas, text="(vide = tout payé, 0 = crédit)", foreground=GRIS_TEXTE, font=("Arial", 8)).grid(row=2, column=2, sticky="w")
        ttk.Label(bas, text="Paiement :").grid(row=3, column=0, sticky="e")
        ttk.Combobox(bas, textvariable=self.v_mode, values=MODES, state="readonly", width=14).grid(row=3, column=1, columnspan=2, sticky="w", padx=6, pady=3)
        for v in (self.v_rem, self.v_unite, self.v_tva, self.v_paye):
            v.trace_add("write", lambda *a: self.totaux())
        self.lbl_tot = ttk.Label(bas, text="", font=("Arial", 12, "bold"), justify="left")
        self.lbl_tot.grid(row=0, column=3, rowspan=4, padx=24, sticky="w")
        boutons = ttk.Frame(bas)
        boutons.grid(row=0, column=4, rowspan=4, sticky="e")
        bouton(boutons, "VALIDER LA FACTURE", self.valider, VERT, width=22, height=2).pack(pady=2)
        bouton(boutons, "FACTURE A4 (PDF)", self.ouvrir_pdf, ORANGE, width=22).pack(pady=2)
        bouton(boutons, "TICKET DE CAISSE", self.ticket, VIOLET, width=22).pack(pady=2)
        bouton(boutons, "NOUVELLE FACTURE", self.nouvelle_facture, GRIS, width=22).pack(pady=2)
        bas.columnconfigure(3, weight=1)

    # ------------------------------------------------------------ client
    def _clients_proposes(self):
        t = norm(self.v_client.get())
        noms = [c["client"] for c in self.db.clients() if c["client"]]
        self.cb_client["values"] = [n for n in noms if t in norm(n)][:40]

    def _client_choisi(self):
        nom = self.v_client.get()
        c = next((c for c in self.db.clients() if c["client"] == nom), None)
        if c and c["phone"]:
            self.v_tel.set(c["phone"])

    def _maj_dette(self):
        if self.validee or not (self.v_client.get().strip() or self.v_tel.get().strip()):
            return self.lbl_dette.config(text="")
        k = self.db.client_key(self.v_client.get(), self.v_tel.get())
        c = next((c for c in self.db.clients() if c["key"] == k), None)
        self.lbl_dette.config(text=f"Dette actuelle : {fmt(c['rest'])} {self.db.setting('currency')}" if c and c["rest"] > 0.5 else "")

    # ------------------------------------------------------------ lignes
    def reset_facture_champs(self):
        try:
            tva = self.db.setting("vat_rate")
        except StockError:
            tva = "0"
        self.v_tva.set(f"{num(tva):g}")

    def fill_facture_header(self):
        if not self.validee:
            self.lbl_num.config(text="FACTURE N° " + self.db.next_number())

    def maj_lignes(self, garder=None):
        t = self.t_fac
        t.delete(*t.get_children())
        for i, l in enumerate(self.lines):
            t.insert("", "end", iid=str(i), values=(l["code"], l["name"], f"{l['qty']:g}", l.get("unit", ""), fmt(l["price"]),
                                                    fmt(l["qty"] * l["price"])))
        if garder is not None and t.exists(str(garder)):
            t.selection_set(str(garder))
            t.see(str(garder))
        self.totaux()

    def parametres_facture(self):
        """Remise (montant ou %), TVA et montant payé. Lève StockError si une valeur n'est pas un nombre."""
        rem = num(self.v_rem.get(), "Remise")
        pct = self.v_unite.get() == "%"
        p = {"discount": 0.0 if pct else rem, "discount_pct": rem if pct else 0.0, "vat_rate": num(self.v_tva.get(), "TVA")}
        sous = sum(l["qty"] * l["price"] for l in self.lines)
        t = compute_totals(sous, p["discount"], p["discount_pct"], p["vat_rate"])
        p["paid"] = t["total"] if self.v_paye.get().strip() == "" else num(self.v_paye.get(), "Montant payé")
        p["totals"] = t
        return p

    def totaux(self):
        sous = sum(l["qty"] * l["price"] for l in self.lines)
        try:
            p = self.parametres_facture()
        except StockError:
            self.lbl_tot.config(text="Vérifiez les valeurs saisies (remise, TVA, montant payé)")
            return
        cur = self.db.setting("currency")
        t = p["totals"]
        txt = [f"Sous-total : {fmt(sous)} {cur}"]
        if t["discount"] > 0:
            txt.append(f"Remise{' (%g %%)' % p['discount_pct'] if p['discount_pct'] else ''} : -{fmt(t['discount'])} {cur}")
        if p["vat_rate"] > 0:
            txt += [f"Total HT : {fmt(t['net'])} {cur}", f"TVA ({p['vat_rate']:g} %) : {fmt(t['vat'])} {cur}"]
        reste = t["total"] - p["paid"]
        txt.append(f"TOTAL À PAYER : {fmt(t['total'])} {cur}")
        if self.lines:
            txt.append(f"Payé : {fmt(p['paid'])}   |   " + (f"À CRÉDIT : {fmt(reste)} {cur}" if reste > 0.5 else "Réglé"))
        self.lbl_tot.config(text="\n".join(txt))

    def _ajouter(self, p, q, pu=None, index=None):
        """Ajoute (ou cumule) une ligne en vérifiant le stock."""
        pu = pu if pu else p["sell"]
        if index is None:
            idx = next((i for i, l in enumerate(self.lines) if l["code"] == p["code"] and l["price"] == pu), None)
            if idx is not None:
                q, index = self.lines[idx]["qty"] + q, idx
        deja = sum(l["qty"] for i, l in enumerate(self.lines) if l["code"] == p["code"] and i != index)
        if deja + q > p["stock"]:
            raise StockError(f"Stock insuffisant pour {p['name']} (disponible : {p['stock']:g} {p['unit']}).")
        ligne = {"code": p["code"], "name": p["name"], "qty": q, "price": pu, "unit": p["unit"]}
        if index is None:
            self.lines.append(ligne)
            index = len(self.lines) - 1
        else:
            self.lines[index] = ligne
        self.maj_lignes(index)

    @ecriture
    def scanner(self):
        """Douchette : elle « tape » le code-barres puis Entrée. Quantité 1, ou +1 si le produit est déjà sur la facture."""
        code = self.v_scan.get().strip()
        self.v_scan.set("")
        if not code:
            return
        if self.validee:
            self.nouvelle_facture(confirmer=False)
        qte = 1.0
        if "*" in code:                       # « 3*6001234 » : 3 unités
            a, code = code.split("*", 1)
            try:
                qte = num(a, "Quantité")
            except StockError:
                qte = 1.0
        p = self.db.find_scan(code.strip())
        if not p:
            self.bell()
            return self.lbl_scan.config(text=f"Code inconnu : {code}", foreground=ROUGE)
        try:
            self._ajouter(p, qte)
        except StockError as e:
            self.bell()
            return self.lbl_scan.config(text=str(e), foreground=ROUGE)
        self.lbl_scan.config(text=f"+{qte:g} {p['name']}", foreground=VERT)
        self.e_scan.focus_set()

    @ecriture
    def form_ligne(self, index):
        if self.validee:
            return messagebox.showinfo("Facture", "Facture validée : cliquez sur « Nouvelle facture ».", parent=self)
        items = self.items_produits()
        if not items:
            return messagebox.showinfo("Facture", "Aucun produit. Créez d'abord vos produits.", parent=self)
        cur = self.lines[index] if index is not None else None
        r = Form(self, "Modifier la ligne" if cur else "Ajouter une ligne",
                 [("prod", "Produit", cur["code"] if cur else items[0][0], items, "picker"),
                  ("qty", "Quantité (unité de vente)", f"{cur['qty']:g}" if cur else "1", None),
                  ("price", "Prix unitaire (vide = prix de vente)", f"{cur['price']:g}" if cur else "", None)],
                 ok="Modifier" if cur else "Ajouter").result
        if not r:
            return
        try:
            p = self.db.product(r["prod"])
            if not p:
                raise StockError("Choisissez un produit.")
            q = num(r["qty"], "Quantité")
            if q <= 0:
                raise StockError("La quantité doit être supérieure à 0.")
            self._ajouter(p, q, num(r["price"], "Prix"), index if cur else None)
        except StockError as e:
            return self.erreur(e)

    def modifier_ligne(self):
        s = self.t_fac.selection()
        if not s:
            return messagebox.showinfo("Facture", "Sélectionnez d'abord une ligne à modifier.", parent=self)
        self.form_ligne(int(s[0]))

    def supprimer_ligne(self):
        s = self.t_fac.selection()
        if s and not self.validee:
            del self.lines[int(s[0])]
            self.maj_lignes()

    # ------------------------------------------------------------ validation et documents
    @ecriture
    def valider(self):
        if self.validee:
            return messagebox.showinfo("Facture", "Cette facture est déjà validée.", parent=self)
        try:
            if not self.lines:
                raise StockError("La facture est vide.")
            p = self.parametres_facture()
            t = p["totals"]
            client, tel = self.v_client.get().strip(), self.v_tel.get().strip()
            credit = t["total"] - p["paid"] > 0.5
            if credit and not client:
                raise StockError("Vente à crédit : indiquez le nom du client (et si possible son téléphone).")
            mode = self.v_mode.get() if p["paid"] > 0 else CREDIT
            msg = f"Valider la facture {self.db.next_number()} (total {fmt(t['total'])}) ?\nLe stock sera diminué."
            if credit:
                msg += f"\n\nVENTE À CRÉDIT : {fmt(t['total'] - p['paid'])} {self.db.setting('currency')} restent dus par {client}."
            if not messagebox.askyesno("Valider", msg, parent=self):
                return
            self.dernier = self.db.create_invoice(client, tel, self.lines, p["discount"], p["paid"], None, p["discount_pct"],
                                                  p["vat_rate"], mode)
        except StockError as e:
            return self.erreur(e)
        self.validee = True
        self.lbl_num.config(text="FACTURE N° " + self.dernier + "  (validée)")
        self.lbl_dette.config(text="")
        self.refresh()
        choix = self.db.setting("after_invoice") or "Demander"
        if choix == "Demander":
            r = messagebox.askyesnocancel("Facture enregistrée", f"Facture {self.dernier} enregistrée.\n\n"
                                          "Oui : ticket de caisse\nNon : facture A4 (PDF)\nAnnuler : rien", parent=self)
            choix = {True: "Ticket de caisse", False: "Facture A4 (PDF)"}.get(r, "Rien")
        if choix == "Ticket de caisse":
            self.ticket()
        elif choix == "Facture A4 (PDF)":
            self.ouvrir_pdf()

    def _numero_doc(self, numero):
        numero = numero or self.dernier
        if not numero or (numero == self.dernier and not self.validee):
            messagebox.showinfo("Facture", "Validez d'abord la facture.", parent=self)
            return None
        return numero

    def ouvrir_pdf(self, numero=None):
        numero = self._numero_doc(numero)
        if not numero:
            return
        try:
            ouvrir(invoice_pdf(self.db, numero))
        except StockError as e:
            self.erreur(e)
        except Exception as e:
            self.erreur(f"Impossible de créer le PDF : {e}")

    def ticket(self, numero=None):
        numero = self._numero_doc(numero)
        if not numero:
            return
        try:
            path = ticket_pdf(self.db, numero)
            if self.db.setting("ticket_print") == "1":
                imprimer(path)
            else:
                ouvrir(path)
        except StockError as e:
            self.erreur(e)
        except Exception as e:
            self.erreur(f"Impossible de créer le ticket : {e}")

    def nouvelle_facture(self, confirmer=True):
        if confirmer and self.lines and not self.validee and not messagebox.askyesno("Facture", "Abandonner la facture en cours ?", parent=self):
            return
        self.lines, self.validee = [], False
        for v, d in ((self.v_client, ""), (self.v_tel, ""), (self.v_rem, "0"), (self.v_unite, "Montant"), (self.v_paye, ""),
                     (self.v_mode, MODES[0])):
            v.set(d)
        self.lbl_scan.config(text="(douchette : cliquez dans « Scanner » puis scannez)", foreground=GRIS_TEXTE)
        self.reset_facture_champs()
        self.maj_lignes()
        self.fill_facture_header()
        self.aller("Facture")
        self.e_scan.focus_set()
