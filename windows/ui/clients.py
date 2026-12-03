"""Onglet Clients : ventes à crédit, dettes, règlements, relance WhatsApp."""
import webbrowser

from stock_db import MODES, num, fmt, wa_link
from .widgets import *  # noqa: F401,F403


class ClientsMixin:
    def build_clients(self):
        f = self.tabs["Clients"]
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 6))
        for t, c, col, w in [("ENCAISSER UN RÈGLEMENT", self.regler_client, VERT, 24), ("RELANCER PAR WHATSAPP", self.relancer_client, "#128C7E", 24),
                             ("VOIR SES FACTURES", self.factures_client, BLEU, 18)]:
            bouton(top, t, c, col, width=w).pack(side="left", padx=3)
        ttk.Label(top, text="Rechercher :").pack(side="left", padx=(16, 4))
        self.v_crech = tk.StringVar()
        self.v_crech.trace_add("write", lambda *a: self.fill_clients())
        ttk.Entry(top, textvariable=self.v_crech, width=18).pack(side="left")
        self.v_cdette = tk.BooleanVar(value=True)
        ttk.Checkbutton(top, text="Clients avec dette seulement", variable=self.v_cdette, command=self.fill_clients).pack(side="left", padx=8)
        cols = [("client", "Client"), ("tel", "Téléphone"), ("n", "Factures"), ("total", "Total acheté"), ("paid", "Payé"),
                ("rest", "Dette"), ("old", "Plus ancien impayé"), ("last", "Dernier achat")]
        fr, self.t_cli = table(f, cols, [220, 120, 70, 120, 120, 120, 130, 110])
        fr.pack(fill="both", expand=True)
        self.t_cli.tag_configure("DU", foreground="#C0392B")
        self.t_cli.bind("<Double-1>", lambda e: self.factures_client())
        self.lbl_cli = ttk.Label(f, text="", font=("Arial", 11, "bold"), foreground=ROUGE)
        self.lbl_cli.pack(anchor="w", pady=(6, 0))
        ttk.Label(f, text="Les clients sont regroupés par numéro de téléphone (ou par nom s'il n'y a pas de téléphone). "
                          "Un règlement est réparti sur les factures impayées, les plus anciennes d'abord.",
                  foreground=GRIS_TEXTE).pack(anchor="w")

    def fill_clients(self):
        t = self.t_cli
        sel = t.selection()
        t.delete(*t.get_children())
        q = norm(self.v_crech.get().strip())
        cl = self.db.clients()
        self._clients = {c["key"]: c for c in cl}
        for c in cl:
            if self.v_cdette.get() and c["rest"] <= 0.5:
                continue
            if q and q not in norm(c["client"]) and q not in norm(c["phone"]):
                continue
            t.insert("", "end", iid=c["key"], tags=("DU",) if c["rest"] > 0.5 else (), values=(
                c["client"], c["phone"], c["invoices"], fmt(c["total"]), fmt(c["paid"]), fmt(c["rest"]),
                date_fr(c["oldest_unpaid"]), date_fr(c["last"])))
        restaurer_selection(t, sel)
        tot = sum(c["rest"] for c in cl)
        self.lbl_cli.config(text=f"Total des crédits clients : {fmt(tot)} {self.db.setting('currency')}")

    def client_selectionne(self):
        s = self.t_cli.selection()
        if not s:
            messagebox.showinfo("Clients", "Sélectionnez un client.", parent=self)
            return None
        return self._clients.get(s[0])

    @ecriture
    def regler_client(self):
        c = self.client_selectionne()
        if not c:
            return
        if c["rest"] <= 0.5:
            return messagebox.showinfo("Clients", "Ce client n'a pas de dette.", parent=self)
        r = Form(self, f"Règlement - {c['client']}", [("m", f"Montant reçu (dette {fmt(c['rest'])})", f"{c['rest']:g}", None),
                                                      ("mode", "Mode de paiement", MODES[0], MODES, "readonly")]).result
        if not r:
            return
        try:
            done = self.db.pay_client(c["key"], num(r["m"], "Montant"), r["mode"])
        except StockError as e:
            return self.erreur(e)
        self.refresh()
        messagebox.showinfo("Règlement enregistré", "Réparti sur :\n" + "\n".join(f"  {n} : {fmt(a)}" for n, a in done), parent=self)

    def relancer_client(self):
        c = self.client_selectionne()
        if not c:
            return
        if not c["phone"]:
            return messagebox.showinfo("WhatsApp", "Ce client n'a pas de numéro de téléphone.", parent=self)
        cur = self.db.setting("currency")
        impayes = [i for i in self.db.client_invoices(c["key"]) if i["rest"] > 0.5]
        detail = "\n".join(f"- Facture {i['number']} du {date_fr(i['date'])} : {fmt(i['rest'])} {cur}" for i in impayes[:8])
        texte = (f"Bonjour {c['client']},\n{self.db.setting('shop')} vous rappelle que votre solde à régler est de "
                 f"{fmt(c['rest'])} {cur}.\n{detail}\nMerci de votre confiance.")
        url = wa_link(c["phone"], texte)
        if url:
            webbrowser.open(url)

    def factures_client(self):
        c = self.client_selectionne()
        if not c:
            return
        self.v_hrech.set(c["phone"] or c["client"])
        self.v_himp.set(False)
        self.aller("Historique")
