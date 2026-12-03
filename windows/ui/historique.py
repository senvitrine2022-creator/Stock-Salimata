"""Onglet Historique des factures : encaissements (avec mode), PDF, ticket, annulation par avoir."""
from stock_db import ANNULEE, MODES, num, fmt, invoice_pdf, credit_pdf
from .widgets import *  # noqa: F401,F403


class HistoriqueMixin:
    def build_historique(self):
        f = self.tabs["Historique"]
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 6))
        for t, c, col, w in [("ENCAISSER UN PAIEMENT", self.encaisser, VERT, 22), ("FACTURE A4", self.pdf_historique, ORANGE, 12),
                             ("TICKET", self.ticket_historique, VIOLET, 9), ("ANNULER PAR AVOIR", self.annuler_avoir, ROUGE, 19),
                             ("PDF DE L'AVOIR", self.pdf_avoir, GRIS, 15)]:
            bouton(top, t, c, col, width=w).pack(side="left", padx=3)
        ttk.Label(top, text="Rechercher :").pack(side="left", padx=(16, 4))
        self.v_hrech = tk.StringVar()
        self.v_hrech.trace_add("write", lambda *a: self.fill_historique())
        ttk.Entry(top, textvariable=self.v_hrech, width=18).pack(side="left")
        self.v_himp = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Impayées seulement", variable=self.v_himp, command=self.fill_historique).pack(side="left", padx=8)
        cols = [("n", "N° facture"), ("date", "Date"), ("client", "Client"), ("tel", "Téléphone"), ("total", "Total TTC"),
                ("paid", "Payé"), ("rest", "Reste à payer"), ("mode", "Paiement"), ("statut", "Statut")]
        fr, self.t_hist = table(f, cols, [110, 90, 190, 110, 105, 100, 105, 110, 130])
        fr.pack(fill="both", expand=True)
        self.t_hist.tag_configure("DU", foreground="#C0392B")
        self.t_hist.tag_configure("ANN", foreground="#8A9690")
        self.t_hist.bind("<Double-1>", lambda e: self.pdf_historique())

    def fill_historique(self):
        t = self.t_hist
        sel = t.selection()
        t.delete(*t.get_children())
        q = norm(self.v_hrech.get().strip())
        for i in self.db.invoices():
            if q and not any(q in norm(x or "") for x in (i["number"], i["client"], i["phone"])):
                continue
            annulee = i["status"] == ANNULEE
            if self.v_himp.get() and (annulee or i["rest"] <= 0.5):
                continue
            tag = "ANN" if annulee else ("DU" if i["rest"] > 0.5 else "")
            statut = f"Annulée ({i['credit_number']})" if annulee else "Validée"
            t.insert("", "end", iid=i["number"], tags=(tag,), values=(
                i["number"], date_fr(i["date"]), i["client"], i["phone"], fmt(i["total"]), fmt(i["paid"]), fmt(i["rest"]),
                i["pay_mode"], statut))
        restaurer_selection(t, sel)

    def facture_selectionnee(self):
        v = self.selection(self.t_hist)
        if not v:
            messagebox.showinfo("Historique", "Sélectionnez une facture.", parent=self)
            return None
        return str(v[0])

    @ecriture
    def encaisser(self):
        n = self.facture_selectionnee()
        if not n:
            return
        try:
            h, _ = self.db.invoice(n)
            if h["status"] == ANNULEE:
                raise StockError("Cette facture est annulée : aucun encaissement possible.")
            if h["rest"] <= 0.5:
                raise StockError("Cette facture est déjà entièrement payée.")
        except StockError as e:
            return self.erreur(e)
        r = Form(self, f"Paiement - {n}", [("m", f"Montant encaissé (reste {fmt(h['rest'])})", f"{h['rest']:g}", None),
                                          ("mode", "Mode de paiement", MODES[0], MODES, "readonly")]).result
        if not r:
            return
        try:
            self.db.pay_invoice(n, num(r["m"], "Montant"), r["mode"])
        except StockError as e:
            return self.erreur(e)
        self.refresh()

    def pdf_historique(self):
        n = self.facture_selectionnee()
        if n:
            try:
                ouvrir(invoice_pdf(self.db, n))
            except StockError as e:
                self.erreur(e)
            except Exception as e:
                self.erreur(f"Impossible de créer le PDF : {e}")

    def ticket_historique(self):
        n = self.facture_selectionnee()
        if n:
            self.ticket(n)

    @ecriture
    @gerant
    def annuler_avoir(self):
        """Annuler une facture par avoir"""
        n = self.facture_selectionnee()
        if not n:
            return
        try:
            h, _ = self.db.invoice(n)
            if h["status"] == ANNULEE:
                return messagebox.showinfo("Avoir", f"Cette facture est déjà annulée (avoir {h['credit_number']}).", parent=self)
            r = Form(self, f"Annuler {n} par avoir", [("m", "Motif de l'annulation (facultatif)", "", None)], ok="Continuer").result
            if r is None:
                return
            msg = (f"Annuler la facture {n} par un avoir ?\n\n"
                   "- Les produits vendus seront remis en stock.\n"
                   f"- Les encaissements seront annulés : vous devez rembourser {fmt(h['paid'])} {self.db.setting('currency')} au client.\n"
                   "- La facture reste visible dans l'historique avec le statut « Annulée ».\n\nCette action est définitive.")
            if not messagebox.askyesno("Annuler par avoir", msg, icon="warning", parent=self):
                return
            cn = self.db.cancel_invoice(n, r["m"])
        except StockError as e:
            return self.erreur(e)
        self.refresh()
        if messagebox.askyesno("Avoir créé", f"Avoir {cn} créé : stock rétabli, encaissements annulés.\nOuvrir le PDF de l'avoir ?", parent=self):
            ouvrir(credit_pdf(self.db, cn))

    def pdf_avoir(self):
        n = self.facture_selectionnee()
        if not n:
            return
        try:
            h, _ = self.db.invoice(n)
            if h["status"] != ANNULEE:
                return messagebox.showinfo("Avoir", "Cette facture n'est pas annulée : il n'y a pas d'avoir.", parent=self)
            ouvrir(credit_pdf(self.db, h["credit_number"]))
        except StockError as e:
            self.erreur(e)
