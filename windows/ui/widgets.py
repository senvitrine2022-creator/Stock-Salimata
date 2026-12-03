"""Petits composants communs : couleurs, boutons, tableaux, formulaires, sélecteur de produit, PIN."""
import functools
import os
import subprocess
import sys
import unicodedata
import tkinter as tk
from tkinter import ttk, messagebox

from stock_db import StockError

VERT, ROUGE, BLEU, ORANGE, GRIS, VIOLET, OR = "#1E8449", "#C0392B", "#29629B", "#D68910", "#5D6D7E", "#7D3C98", "#A07814"
VERT_FONCE, GRIS_TEXTE = "#0B6E4F", "#5D6D7E"


def norm(s):
    """Texte sans accents ni majuscules, pour trier et filtrer par ordre alphabétique."""
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn").casefold()


def ouvrir(path):
    path = str(path)
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.call(["open", path])
    else:
        subprocess.call(["xdg-open", path])


def imprimer(path):
    """Envoie un PDF à l'imprimante par défaut de Windows (sinon : ouverture du fichier)."""
    if sys.platform.startswith("win"):
        try:
            os.startfile(str(path), "print")  # noqa
            return True
        except OSError:
            pass
    ouvrir(path)
    return False


def date_fr(d):
    return f"{d[8:10]}/{d[5:7]}/{d[:4]}" if d and len(d) >= 10 else (d or "")


def bouton(parent, texte, cmd, couleur, **kw):
    # disabledforeground : sans lui, le texte d'un bouton désactivé devient invisible sur fond coloré (Windows).
    return tk.Button(parent, text=texte, command=cmd, bg=couleur, fg="white", activebackground=couleur,
                     activeforeground="white", disabledforeground="#EAECEE", relief="flat",
                     font=("Arial", 10, "bold"), cursor="hand2", **kw)


def table(parent, columns, widths, height=18):
    frame = ttk.Frame(parent)
    tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=height, selectmode="browse")
    for (cid, titre), w in zip(columns, widths):
        tree.heading(cid, text=titre)
        tree.column(cid, width=w, anchor="w" if w >= 150 else "center")
    sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    return frame, tree


def restaurer_selection(tree, sel):
    if sel and tree.exists(sel[0]):
        tree.selection_set(sel[0])
        tree.see(sel[0])


class ProductPicker(ttk.Frame):
    """Liste de produits (triés par nom) avec filtre : nom, code ou code-barres (douchette)."""

    def __init__(self, master, items, selected=None, height=7):
        super().__init__(master)
        self.items, self.visible = items, []
        self.q = tk.StringVar()
        self.entry = ttk.Entry(self, textvariable=self.q, width=52)
        self.entry.pack(fill="x")
        ttk.Label(self, text="Tapez ou scannez : nom, code ou code-barres", foreground=GRIS_TEXTE, font=("Arial", 8)).pack(anchor="w")
        fr = ttk.Frame(self)
        fr.pack(fill="both", expand=True)
        self.lb = tk.Listbox(fr, height=height, exportselection=False, activestyle="none", font=("Arial", 10))
        sb = ttk.Scrollbar(fr, command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.q.trace_add("write", lambda *a: self.filtrer())
        self.entry.bind("<Down>", lambda e: self.lb.focus_set())
        self.filtrer(selected)

    def filtrer(self, prefer=None):
        t = norm(self.q.get().strip())
        exact = [it for it in self.items if len(it) > 2 and t and norm(it[2]) == t]
        self.visible = exact or [it for it in self.items if t in norm(it[1]) or t in norm(it[0]) or (len(it) > 2 and t and t in norm(it[2]))]
        self.lb.delete(0, "end")
        for it in self.visible:
            self.lb.insert("end", it[1])
        idx = next((i for i, it in enumerate(self.visible) if it[0] == prefer), 0)
        if self.visible:
            self.lb.selection_set(idx)
            self.lb.see(idx)

    def get(self):
        s = self.lb.curselection()
        return self.visible[s[0]][0] if s else ""


class Form(tk.Toplevel):
    """Boîte de saisie. fields = [(clé, libellé, défaut, choix|None[, genre])]
    genre : "picker" (produits), "readonly" (liste fermée), "check" (case à cocher), "password"."""

    def __init__(self, master, titre, fields, ok="Valider", intro=None, on_change=None):
        super().__init__(master)
        self.title(titre)
        self.resizable(False, False)
        self.transient(master)
        self.vars, self.widgets, self.result = {}, {}, None
        row0 = 0
        if intro:
            ttk.Label(self, text=intro, justify="left", foreground=GRIS_TEXTE, wraplength=520).grid(
                row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(10, 2))
            row0 = 1
        focus = None
        for i, f in enumerate(fields):
            k, lab, default, values = f[:4]
            kind = f[4] if len(f) > 4 else None
            r = i + row0
            if kind == "check":
                v = tk.BooleanVar(value=bool(default))
                self.vars[k] = v
                ttk.Checkbutton(self, text=lab, variable=v).grid(row=r, column=1, sticky="w", padx=10, pady=4)
                continue
            ttk.Label(self, text=lab).grid(row=r, column=0, sticky="nw", padx=10, pady=4)
            if kind == "picker":
                w = ProductPicker(self, values, default)
                w.grid(row=r, column=1, padx=10, pady=4, sticky="we")
                self.widgets[k] = w
                focus = focus or w.entry
                continue
            v = tk.StringVar(value=str(default))
            self.vars[k] = v
            if values:
                w = ttk.Combobox(self, textvariable=v, values=values, width=44, state="readonly" if kind == "readonly" else "normal")
            else:
                w = ttk.Entry(self, textvariable=v, width=46, show="•" if kind == "password" else "")
            w.grid(row=r, column=1, padx=10, pady=4)
            focus = focus or w
        if on_change:
            self.info = ttk.Label(self, text="", foreground=VERT_FONCE, font=("Arial", 9, "bold"), wraplength=520, justify="left")
            self.info.grid(row=len(fields) + row0, column=0, columnspan=2, padx=10, sticky="w")
            for v in self.vars.values():
                v.trace_add("write", lambda *a: self.info.config(text=on_change(self.values()) or ""))
            for w in self.widgets.values():
                w.lb.bind("<<ListboxSelect>>", lambda e: self.info.config(text=on_change(self.values()) or ""), add="+")
            self.info.config(text=on_change(self.values()) or "")
        if focus is not None:
            focus.focus_set()
        bar = ttk.Frame(self)
        bar.grid(row=len(fields) + row0 + 1, column=0, columnspan=2, pady=10)
        ttk.Button(bar, text=ok, command=self._ok).pack(side="left", padx=6)
        ttk.Button(bar, text="Annuler", command=self.destroy).pack(side="left", padx=6)
        self.bind("<Return>", lambda e: self._ok())
        self.bind("<Escape>", lambda e: self.destroy())
        self.grab_set()
        self.wait_window(self)

    def values(self):
        r = {k: (v.get().strip() if isinstance(v.get(), str) else v.get()) for k, v in self.vars.items()}
        for k, w in self.widgets.items():
            r[k] = w.get()
        return r

    def _ok(self):
        self.result = self.values()
        self.destroy()


# ---------------------------------------------------------------- protections
def ecriture(fn):
    """Action qui modifie les données : refusée en lecture seule (essai terminé)."""
    @functools.wraps(fn)
    def w(self, *a, **kw):
        if not self.peut_ecrire():
            return None
        return fn(self, *a, **kw)
    return w


def gerant(fn):
    """Action sensible : demande le code PIN du gérant (s'il est défini), valable 5 minutes."""
    @functools.wraps(fn)
    def w(self, *a, **kw):
        if not self.demander_pin(fn.__doc__.strip().split("\n")[0] if fn.__doc__ else ""):
            return None
        return fn(self, *a, **kw)
    return w


def erreur(parent, e):
    messagebox.showerror("Erreur", str(e), parent=parent)


__all__ = ["VERT", "ROUGE", "BLEU", "ORANGE", "GRIS", "VIOLET", "OR", "VERT_FONCE", "GRIS_TEXTE", "norm", "ouvrir", "imprimer",
           "date_fr", "bouton", "table", "restaurer_selection", "ProductPicker", "Form", "ecriture", "gerant", "erreur",
           "StockError", "tk", "ttk", "messagebox"]
