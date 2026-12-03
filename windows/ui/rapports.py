"""Onglet Rapports : bilan d'une période (ventes, marge, encaissements par mode, crédits, achats) + export Excel."""
import datetime as dt

from stock_db import fmt, report_xlsx
from .widgets import *  # noqa: F401,F403

PERIODES = ["Aujourd'hui", "Hier", "Cette semaine", "Ce mois", "Mois dernier", "Cette année", "Période personnalisée"]


def bornes(nom, auj=None):
    auj = auj or dt.date.today()
    if nom == "Hier":
        d = auj - dt.timedelta(days=1)
        return d, d
    if nom == "Cette semaine":
        return auj - dt.timedelta(days=auj.weekday()), auj
    if nom == "Ce mois":
        return auj.replace(day=1), auj
    if nom == "Mois dernier":
        fin = auj.replace(day=1) - dt.timedelta(days=1)
        return fin.replace(day=1), fin
    if nom == "Cette année":
        return auj.replace(month=1, day=1), auj
    return auj, auj


def lire_date(s):
    s = s.strip().replace("-", "/").replace(".", "/")
    try:
        j, m, a = (int(x) for x in s.split("/"))
        if a < 100:
            a += 2000
        return dt.date(a, m, j)
    except ValueError:
        raise StockError(f"Date invalide : « {s} » (format attendu JJ/MM/AAAA).")


class RapportsMixin:
    def build_rapports(self):
        f = self.tabs["Rapports"]
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="Période :").pack(side="left")
        self.v_per = tk.StringVar(value="Ce mois")
        cb = ttk.Combobox(top, textvariable=self.v_per, values=PERIODES, state="readonly", width=20)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self._periode_choisie())
        ttk.Label(top, text="du").pack(side="left")
        self.v_d1, self.v_d2 = tk.StringVar(), tk.StringVar()
        ttk.Entry(top, textvariable=self.v_d1, width=11).pack(side="left", padx=4)
        ttk.Label(top, text="au").pack(side="left")
        ttk.Entry(top, textvariable=self.v_d2, width=11).pack(side="left", padx=4)
        bouton(top, "AFFICHER", self.fill_rapports, BLEU, width=10).pack(side="left", padx=6)
        bouton(top, "EXPORTER VERS EXCEL", self.exporter_rapport, VERT, width=20).pack(side="left", padx=3)
        corps = ttk.Frame(f)
        corps.pack(fill="both", expand=True)
        gauche = ttk.Frame(corps)
        gauche.pack(side="left", fill="y", anchor="n", padx=(0, 16))
        self.rap_lbl = {}
        lignes = [("count", "Factures validées"), ("total", "Chiffre d'affaires TTC"), ("discount", "Remises accordées"), ("vat", "TVA collectée"),
                  ("net", "Ventes nettes HT"), ("cost", "Coût d'achat estimé*"), ("margin", "Marge brute estimée*"), ("avg", "Panier moyen"),
                  ("-", ""), ("cashed", "Encaissements"), ("modes", ""), ("refunded", "Remboursements (avoirs)"),
                  ("credit_given", "Crédits accordés sur la période"), ("debts_now", "Crédits clients à ce jour"), ("-2", ""),
                  ("purchases_total", "Achats fournisseurs"), ("purchases_paid", "Payé aux fournisseurs")]
        for i, (k, lab) in enumerate(lignes):
            ttk.Label(gauche, text=lab, font=("Arial", 11)).grid(row=i, column=0, sticky="nw", pady=2, padx=(0, 20))
            self.rap_lbl[k] = ttk.Label(gauche, text="", font=("Arial", 11, "bold"), foreground=VERT_FONCE, justify="right")
            self.rap_lbl[k].grid(row=i, column=1, sticky="ne")
        ttk.Label(gauche, text="* au prix d'achat actuel des produits", foreground=GRIS_TEXTE, font=("Arial", 8)).grid(
            row=len(lignes), column=0, columnspan=2, sticky="w", pady=(6, 0))
        droite = ttk.Frame(corps)
        droite.pack(side="left", fill="both", expand=True)
        ttk.Label(droite, text="Produits les plus vendus", font=("Arial", 11, "bold")).pack(anchor="w")
        cols = [("name", "Désignation"), ("qty", "Quantité"), ("amount", "Montant")]
        fr, self.t_top = table(droite, cols, [260, 100, 120], height=8)
        fr.pack(fill="both", expand=True)
        ttk.Label(droite, text="Ventes par jour", font=("Arial", 11, "bold")).pack(anchor="w", pady=(8, 0))
        self.cv_jours = tk.Canvas(droite, height=150, bg="white", highlightthickness=0)
        self.cv_jours.pack(fill="x")
        self._periode_choisie(afficher=False)

    def _periode_choisie(self, afficher=True):
        if self.v_per.get() != "Période personnalisée":
            d1, d2 = bornes(self.v_per.get())
            self.v_d1.set(d1.strftime("%d/%m/%Y"))
            self.v_d2.set(d2.strftime("%d/%m/%Y"))
        if afficher:
            self.fill_rapports()

    def _rapport(self):
        d1, d2 = lire_date(self.v_d1.get()), lire_date(self.v_d2.get())
        if d2 < d1:
            raise StockError("La date de fin est avant la date de début.")
        return self.db.report(d1.isoformat(), d2.isoformat())

    def fill_rapports(self):
        try:
            r = self._rapport()
        except StockError as e:
            return self.erreur(e)
        cur = self.db.setting("currency")
        for k, w in self.rap_lbl.items():
            if k.startswith("-"):
                continue
            if k == "count":
                w.config(text=str(r[k]))
            elif k == "modes":
                w.config(text="\n".join(f"{m} : {fmt(v)}" for m, v in r["modes"].items()) or "—", font=("Arial", 10), foreground=GRIS_TEXTE)
            else:
                w.config(text=f"{fmt(r[k])} {cur}", foreground=ROUGE if (k == "margin" and r[k] < 0) else VERT_FONCE)
        t = self.t_top
        t.delete(*t.get_children())
        for i, x in enumerate(r["top"][:30]):
            t.insert("", "end", iid=str(i), values=(x["name"], f"{x['qty']:g} {x['unit']}".strip(), fmt(x["amount"])))
        self._dessiner_jours(r["days"])

    def _dessiner_jours(self, days):
        cv = self.cv_jours
        cv.delete("all")
        cv.update_idletasks()
        W, H = max(cv.winfo_width(), 400), 150
        if not days:
            cv.create_text(W / 2, H / 2, text="Aucune vente sur la période", fill=GRIS_TEXTE)
            return
        days = days[-62:]
        mx = max(v for _, v in days) or 1
        bw = (W - 20) / len(days)
        for i, (d, v) in enumerate(days):
            h = (H - 30) * v / mx
            x0 = 10 + i * bw
            cv.create_rectangle(x0 + 1, H - 18 - h, x0 + max(bw - 2, 2), H - 18, fill="#1E8449", outline="")
            if len(days) <= 31 or i % 5 == 0:
                cv.create_text(x0 + bw / 2, H - 8, text=d[8:10], font=("Arial", 7), fill=GRIS_TEXTE)
        cv.create_text(12, 8, text=f"max {fmt(mx)}", anchor="w", font=("Arial", 8), fill=GRIS_TEXTE)

    def exporter_rapport(self):
        try:
            path = report_xlsx(self.db, self._rapport())
        except StockError as e:
            return self.erreur(e)
        except PermissionError:
            return self.erreur("Le fichier Excel est déjà ouvert : fermez-le puis recommencez.")
        if messagebox.askyesno("Rapport", f"Rapport enregistré :\n{path}\n\nL'ouvrir maintenant ?", parent=self):
            ouvrir(path)
