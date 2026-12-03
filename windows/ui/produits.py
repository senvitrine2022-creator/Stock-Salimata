"""Onglets Produits et Mouvements (entrées / sorties de stock, achats fournisseurs)."""
from stock_db import ENTREE, SORTIE, MODES, num, fmt
from .widgets import *  # noqa: F401,F403

TRIS = ["Nom (A à Z)", "Nom (Z à A)", "Stock croissant", "Stock décroissant", "Code"]
STATUTS = {"Tous": None, "Alertes (rupture + à commander)": ("RUPTURE", "À COMMANDER"), "En rupture": ("RUPTURE",),
           "À commander": ("À COMMANDER",), "OK": ("OK",)}
UNITES = ["", "pièce", "kg", "g", "litre", "sac", "carton", "paquet", "boîte", "bouteille", "mètre", "douzaine"]


class ProduitsMixin:
    # ------------------------------------------------------------ Produits
    def build_produits(self):
        f = self.tabs["Produits"]
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="Rechercher :").pack(side="left")
        self.rech = tk.StringVar()
        self.rech.trace_add("write", lambda *a: self.fill_produits())
        ttk.Entry(top, textvariable=self.rech, width=24).pack(side="left", padx=6)
        for t, c, col in [("Nouveau", self.nouveau_produit, BLEU), ("Modifier", self.modifier_produit, GRIS),
                          ("Supprimer", self.supprimer_produit, ROUGE), ("Entrée", lambda: self.mouvement(ENTREE), VERT),
                          ("Sortie", lambda: self.mouvement(SORTIE), ROUGE), ("Alertes", self.alertes, ORANGE)]:
            bouton(top, t, c, col, width=10).pack(side="left", padx=3)
        flt = ttk.Frame(f)
        flt.pack(fill="x", pady=(0, 6))
        ttk.Label(flt, text="Afficher :").pack(side="left")
        self.v_statut = tk.StringVar(value="Tous")
        cb = ttk.Combobox(flt, textvariable=self.v_statut, values=list(STATUTS), state="readonly", width=30)
        cb.pack(side="left", padx=6)
        ttk.Label(flt, text="Trier par :").pack(side="left", padx=(12, 0))
        self.v_tri = tk.StringVar(value=TRIS[0])
        cb2 = ttk.Combobox(flt, textvariable=self.v_tri, values=TRIS, state="readonly", width=18)
        cb2.pack(side="left", padx=6)
        for w in (cb, cb2):
            w.bind("<<ComboboxSelected>>", lambda e: self.fill_produits())
        self.lbl_nb = ttk.Label(flt, text="", foreground=GRIS_TEXTE)
        self.lbl_nb.pack(side="right")
        cols = [("code", "Code"), ("name", "Désignation"), ("cat", "Catégorie"), ("unit", "Unité"), ("buy", "Prix achat"),
                ("sell", "Prix vente"), ("stock", "Stock"), ("thr", "Seuil"), ("status", "Statut"), ("value", "Valeur stock")]
        fr, self.t_prod = table(f, cols, [80, 250, 110, 70, 90, 90, 70, 60, 110, 110], height=16)
        fr.pack(fill="both", expand=True)
        for cid, tri in (("name", ("Nom (A à Z)", "Nom (Z à A)")), ("stock", ("Stock croissant", "Stock décroissant")), ("code", ("Code", "Code"))):
            self.t_prod.heading(cid, command=lambda t=tri: self.tri_colonne(t))
        self.t_prod.tag_configure("RUPTURE", background="#F5B7B1")
        self.t_prod.tag_configure("A", background="#FAD7A0")
        self.t_prod.tag_configure("OK", background="#D5F5E3")
        self.t_prod.bind("<Double-1>", lambda e: self.modifier_produit())

    def tri_colonne(self, tri):
        self.v_tri.set(tri[1] if self.v_tri.get() == tri[0] else tri[0])
        self.fill_produits()

    def fill_produits(self):
        t = self.t_prod
        sel = t.selection()
        ps = self.db.products(self.rech.get().strip())
        filtre = STATUTS.get(self.v_statut.get())
        if filtre:
            ps = [p for p in ps if p["status"] in filtre]
        tri = self.v_tri.get()
        ps.sort(key=lambda p: (norm(p["name"]), p["code"]), reverse=(tri == "Nom (Z à A)"))
        if tri == "Code":
            ps.sort(key=lambda p: norm(p["code"]))
        elif tri.startswith("Stock"):
            ps.sort(key=lambda p: p["stock"], reverse=(tri == "Stock décroissant"))
        seuil_defaut = self.db.default_threshold()
        t.delete(*t.get_children())
        for p in ps:
            tag = {"RUPTURE": "RUPTURE", "À COMMANDER": "A"}.get(p["status"], "OK")
            thr = seuil_defaut if p["threshold"] is None else p["threshold"]
            t.insert("", "end", iid=p["code"], tags=(tag,), values=(
                p["code"], p["name"], p["category"], p["unit"], fmt(p["buy"] or 0), fmt(p["sell"] or 0),
                f"{p['stock']:g}", f"{thr:g}", p["status"], fmt(p["value"])))
        restaurer_selection(t, sel)
        self.lbl_nb.config(text=f"{len(ps)} produit(s) affiché(s)")

    def items_produits(self):
        """Produits triés par nom : [(code, « Nom — stock N unité [code] », code-barres)]."""
        ps = sorted(self.db.products(), key=lambda p: (norm(p["name"]), p["code"]))
        return [(p["code"], f"{p['name']} — stock {p['stock']:g}{' ' + p['unit'] if p['unit'] else ''}  [{p['code']}]", p["barcode"])
                for p in ps]

    def _champs_produit(self, p=None):
        g = (lambda k, d="": d if p is None else ("" if p[k] is None else (f"{p[k]:g}" if isinstance(p[k], float) else p[k])))
        cats = sorted({x["category"] for x in self.db.products() if x["category"]}, key=norm)
        champs = [] if p else [("code", "Code", "", None)]
        champs += [("name", "Désignation", g("name"), None), ("cat", "Catégorie", g("category"), cats or None),
                   ("unit", "Unité de vente (kg, pièce, litre…)", g("unit"), UNITES),
                   ("buy", "Prix d'achat (par unité de vente)", g("buy", "0"), None), ("sell", "Prix de vente", g("sell", "0"), None)]
        if not p:
            champs.append(("init", "Stock initial", "0", None))
        champs += [("thr", "Seuil d'alerte (vide = défaut)", g("threshold"), None),
                   ("bunit", "Unité d'achat (facultatif : sac, carton…)", g("buy_unit"), UNITES),
                   ("factor", "Nombre d'unités de vente par unité d'achat", g("buy_factor", "1"), None),
                   ("barcode", "Code-barres (cliquez ici puis scannez)", g("barcode"), None)]
        return champs

    @staticmethod
    def _apercu_unite(v):
        try:
            f = num(v.get("factor") or "1")
        except Exception:
            return ""
        if v.get("bunit") and f and f != 1:
            return f"1 {v['bunit']} = {f:g} {v.get('unit') or 'unité(s)'}"
        return ""

    @ecriture
    def nouveau_produit(self):
        r = Form(self, "Nouveau produit", self._champs_produit(), on_change=self._apercu_unite).result
        if not r:
            return
        try:
            self.db.add_product(r["code"], r["name"], r["cat"], num(r["buy"], "Prix d'achat"), num(r["sell"], "Prix de vente"),
                                num(r["init"], "Stock initial"), num(r["thr"]) if r["thr"] else None,
                                r["unit"], r["bunit"], num(r["factor"] or "1", "Unités par unité d'achat"), r["barcode"])
        except StockError as e:
            return self.erreur(e)
        self.refresh()

    @ecriture
    @gerant
    def modifier_produit(self):
        """Modifier un produit"""
        code = self.code_selectionne()
        if not code:
            return
        p = self.db.product(code)
        r = Form(self, f"Modifier {code}", self._champs_produit(p), on_change=self._apercu_unite).result
        if not r:
            return
        try:
            self.db.update_product(code, r["name"], r["cat"], num(r["buy"], "Prix d'achat"), num(r["sell"], "Prix de vente"),
                                   num(r["thr"]) if r["thr"] else None, r["unit"], r["bunit"],
                                   num(r["factor"] or "1", "Unités par unité d'achat"), r["barcode"])
        except StockError as e:
            return self.erreur(e)
        self.refresh()

    def code_selectionne(self):
        v = self.selection(self.t_prod)
        if not v:
            messagebox.showinfo("Produits", "Sélectionnez d'abord un produit dans la liste.", parent=self)
            return None
        return str(v[0])

    @ecriture
    @gerant
    def supprimer_produit(self):
        """Supprimer un produit"""
        code = self.code_selectionne()
        if code and messagebox.askyesno("Supprimer", f"Supprimer le produit {code} ?", parent=self):
            try:
                self.db.delete_product(code)
            except StockError as e:
                return self.erreur(e)
            self.refresh()

    def alertes(self):
        al = [p for p in self.db.products() if p["status"] != "OK"]
        if not al:
            return messagebox.showinfo("Alertes de stock", "Aucune alerte : tous les stocks sont suffisants.", parent=self)
        al.sort(key=lambda p: norm(p["name"]))
        txt = "\n".join(f"{p['code']} - {p['name']} : stock {p['stock']:g} {p['unit']} ({p['status']})" for p in al[:30])
        if len(al) > 30:
            txt += f"\n... et {len(al) - 30} autre(s)"
        messagebox.showwarning("Alertes de stock", f"{len(al)} produit(s) à réapprovisionner :\n\n{txt}", parent=self)

    # ------------------------------------------------------------ Mouvements
    @ecriture
    def mouvement(self, typ):
        items = self.items_produits()
        if not items:
            return messagebox.showinfo("Stock", "Créez d'abord un produit.", parent=self)
        defaut = items[0][0]
        sel = self.selection(self.t_prod) if self.nb.select() == str(self.tabs["Produits"]) else None
        if sel and any(it[0] == str(sel[0]) for it in items):
            defaut = str(sel[0])
        if typ == SORTIE:
            r = Form(self, "Sortie de stock (perte, casse, usage interne…)",
                     [("prod", "Produit", defaut, items, "picker"), ("qty", "Quantité (unité de vente)", "", None),
                      ("price", "Prix unitaire (vide = prix de vente)", "", None), ("note", "Motif", "", None)],
                     intro="Pour une vente, utilisez plutôt une facture.").result
            if not r:
                return
            try:
                if not r["prod"]:
                    raise StockError("Choisissez un produit.")
                self.db.add_movement(SORTIE, r["prod"], num(r["qty"], "Quantité"), num(r["price"], "Prix"), "", r["note"])
                stock = self.db.stock(r["prod"])
            except StockError as e:
                return self.erreur(e)
            messagebox.showinfo("Stock", f"Sortie enregistrée. Nouveau stock : {stock:g}", parent=self)
            return self.refresh()
        return self.achat(defaut)

    @ecriture
    def achat(self, defaut=None, fournisseur=""):
        """Entrée de stock / achat : en unité d'achat (sac, carton…) ou de vente, à crédit ou payé."""
        items = self.items_produits()
        if not items:
            return messagebox.showinfo("Stock", "Créez d'abord un produit.", parent=self)

        def apercu(v):
            p = self.db.product(v.get("prod") or "")
            if not p:
                return ""
            try:
                q, pu = self.db.convert_purchase(p, num(v.get("qty") or "0"), num(v.get("price") or "0"), v.get("ub"))
            except Exception:
                return "Vérifiez les nombres saisis."
            pu = pu or p["buy"]
            u = p["unit"] or "unité(s)"
            txt = f"Stock ajouté : {q:g} {u}  (prix d'achat {fmt(pu)} / {u}) - montant {fmt(q * pu)}"
            if p["buy_unit"] and p["buy_factor"] != 1:
                txt = f"1 {p['buy_unit']} = {p['buy_factor']:g} {u}.  " + txt
            return txt
        r = Form(self, "Entrée de stock / achat",
                 [("prod", "Produit", defaut or items[0][0], items, "picker"), ("qty", "Quantité", "", None),
                  ("ub", "Quantité et prix exprimés en unité d'achat (sac, carton…)", True, None, "check"),
                  ("price", "Prix d'achat unitaire (vide = prix d'achat du produit)", "", None),
                  ("sup", "Fournisseur (facultatif)", fournisseur, self.db.supplier_names() or None),
                  ("paid", "Montant payé au fournisseur (vide = tout payé)", "", None),
                  ("mode", "Mode de paiement", MODES[0], MODES, "readonly"), ("ref", "N° de bon de livraison / référence", "", None)],
                 on_change=apercu).result
        if not r:
            return
        try:
            p = self.db.product(r["prod"])
            if not p:
                raise StockError("Choisissez un produit.")
            q, pu = self.db.convert_purchase(p, num(r["qty"], "Quantité"), num(r["price"], "Prix"), r["ub"])
            pu = pu or p["buy"]
            paid = None if r["paid"] == "" else num(r["paid"], "Montant payé")
            self.db.add_movement(ENTREE, p["code"], q, pu, r["ref"], "", supplier=r["sup"], paid=paid,
                                 pay_mode=r["mode"] if (paid is None or paid > 0) else "")
            stock = self.db.stock(p["code"])
        except StockError as e:
            return self.erreur(e)
        msg = f"Entrée enregistrée. Nouveau stock : {stock:g} {p['unit']}"
        if paid is not None and paid < q * pu:
            msg += f"\nReste dû au fournisseur pour cet achat : {fmt(q * pu - paid)} {self.db.setting('currency')}"
        messagebox.showinfo("Stock", msg, parent=self)
        self.refresh()

    def build_mouvements(self):
        f = self.tabs["Mouvements"]
        top = ttk.Frame(f)
        top.pack(fill="x", pady=(0, 6))
        bouton(top, "ENTRÉE / ACHAT", lambda: self.mouvement(ENTREE), VERT, width=16).pack(side="left", padx=3)
        bouton(top, "SORTIE", lambda: self.mouvement(SORTIE), ROUGE, width=12).pack(side="left", padx=3)
        cols = [("id", "N°"), ("date", "Date"), ("type", "Type"), ("code", "Code"), ("name", "Désignation"), ("qty", "Qté"),
                ("price", "Prix unit."), ("amount", "Montant"), ("ref", "Référence"), ("sup", "Fournisseur"), ("note", "Note")]
        fr, self.t_mvt = table(f, cols, [50, 90, 70, 80, 200, 60, 90, 100, 100, 130, 180])
        fr.pack(fill="both", expand=True)
        self.t_mvt.tag_configure(ENTREE, foreground="#1E8449")
        self.t_mvt.tag_configure(SORTIE, foreground="#C0392B")

    def fill_mouvements(self):
        t = self.t_mvt
        t.delete(*t.get_children())
        for m in self.db.movements():
            t.insert("", "end", tags=(m["type"],), values=(m["id"], date_fr(m["date"]), m["type"], m["code"], m["name"],
                                                           f"{m['qty']:g}", fmt(m["price"]), fmt(m["amount"]), m["ref"],
                                                           m.get("supplier") or "", m["note"]))
