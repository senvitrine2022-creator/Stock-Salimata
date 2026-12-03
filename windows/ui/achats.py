"""Onglet Fournisseurs : achats, dettes envers les fournisseurs, règlements."""
from stock_db import MODES, num, fmt
from .widgets import *  # noqa: F401,F403


class AchatsMixin:
    def build_fournisseurs(self):
        f = self.tabs["Fournisseurs"]
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 6))
        for t, c, col, w in [("NOUVEL ACHAT", self.achat_fournisseur, VERT, 16), ("PAYER LE FOURNISSEUR", self.payer_fournisseur, ORANGE, 22),
                             ("HISTORIQUE", self.historique_fournisseur, BLEU, 14)]:
            bouton(top, t, c, col, width=w).pack(side="left", padx=3)
        cols = [("sup", "Fournisseur"), ("ach", "Total des achats"), ("paid", "Payé"), ("rest", "Reste à payer"), ("last", "Dernière opération")]
        fr, self.t_four = table(f, cols, [260, 150, 150, 150, 140], height=10)
        fr.pack(fill="x")
        self.t_four.tag_configure("DU", foreground="#C0392B")
        self.t_four.bind("<<TreeviewSelect>>", lambda e: self.historique_fournisseur(silencieux=True))
        self.t_four.bind("<Double-1>", lambda e: self.payer_fournisseur())
        self.lbl_four = ttk.Label(f, text="", font=("Arial", 11, "bold"), foreground=ROUGE)
        self.lbl_four.pack(anchor="w", pady=6)
        ttk.Label(f, text="Opérations du fournisseur sélectionné :").pack(anchor="w")
        cols = [("date", "Date"), ("kind", "Opération"), ("label", "Détail"), ("amount", "Montant"), ("paid", "Réglé"), ("mode", "Paiement")]
        fr2, self.t_four_h = table(f, cols, [90, 90, 330, 120, 120, 110], height=8)
        fr2.pack(fill="both", expand=True)
        ttk.Label(f, text="Un achat se saisit avec « Entrée / achat » en indiquant le fournisseur et le montant payé "
                          "(vide = tout payé, 0 = à crédit).", foreground=GRIS_TEXTE).pack(anchor="w", pady=(4, 0))

    def fill_fournisseurs(self):
        t = self.t_four
        sel = t.selection()
        t.delete(*t.get_children())
        sups = self.db.suppliers()
        self._fournisseurs = {s["key"]: s for s in sups}
        for s in sups:
            t.insert("", "end", iid=s["key"], tags=("DU",) if s["rest"] > 0.5 else (), values=(
                s["supplier"], fmt(s["purchases"]), fmt(s["paid"]), fmt(s["rest"]), date_fr(s["last"])))
        restaurer_selection(t, sel)
        self.lbl_four.config(text=f"Total dû aux fournisseurs : {fmt(sum(max(s['rest'], 0) for s in sups))} {self.db.setting('currency')}")
        self.historique_fournisseur(silencieux=True)

    def fournisseur_selectionne(self, silencieux=False):
        s = self.t_four.selection()
        if not s:
            if not silencieux:
                messagebox.showinfo("Fournisseurs", "Sélectionnez un fournisseur.", parent=self)
            return None
        return self._fournisseurs.get(s[0])

    def achat_fournisseur(self):
        s = self.fournisseur_selectionne(silencieux=True)
        self.achat(fournisseur=s["supplier"] if s else "")

    @ecriture
    def payer_fournisseur(self):
        s = self.fournisseur_selectionne()
        if not s:
            return
        if s["rest"] <= 0.5:
            return messagebox.showinfo("Fournisseurs", "Rien à payer à ce fournisseur.", parent=self)
        r = Form(self, f"Paiement - {s['supplier']}", [("m", f"Montant payé (reste {fmt(s['rest'])})", f"{s['rest']:g}", None),
                                                       ("mode", "Mode de paiement", MODES[0], MODES, "readonly"),
                                                       ("note", "Note (facultatif)", "", None)]).result
        if not r:
            return
        try:
            self.db.pay_supplier(s["supplier"], num(r["m"], "Montant"), r["mode"], r["note"])
        except StockError as e:
            return self.erreur(e)
        self.refresh()

    def historique_fournisseur(self, silencieux=False):
        t = self.t_four_h
        t.delete(*t.get_children())
        s = self.fournisseur_selectionne(silencieux)
        if not s:
            return
        for i, h in enumerate(reversed(self.db.supplier_history(s["supplier"]))):
            t.insert("", "end", iid=str(i), values=(date_fr(h["date"]), h["kind"], h["label"], fmt(h["amount"]) if h["amount"] else "",
                                                    fmt(h["paid"]), h["mode"]))
