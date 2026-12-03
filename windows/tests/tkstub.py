"""Faux module tkinter pour tester l'interface sans écran (le serveur de test n'a pas Tk).

Les widgets acceptent tout ; StringVar/BooleanVar et Treeview ont un vrai comportement minimal.
FORM_HOOK(form) est appelé quand une boîte de dialogue attend (wait_window) : le test peut remplir et valider."""
import sys
import types

CALLS = []          # messages affichés : (fonction, titre, texte)
ANSWERS = {}        # réponses imposées : {"askyesno": True, ...}
FORM_HOOK = [None]


class TclError(Exception):
    pass


class Var:
    def __init__(self, master=None, value=None):
        self._v = self._default() if value is None else value
        self._cb = []

    def _default(self):
        return ""

    def get(self):
        return self._v

    def set(self, v):
        self._v = v
        for cb in list(self._cb):
            cb()

    def trace_add(self, mode, cb):
        self._cb.append(lambda: cb("", "", mode))


class StringVar(Var):
    pass


class BooleanVar(Var):
    def _default(self):
        return False


class Widget:
    _n = 0

    def __init__(self, master=None, *a, **kw):
        Widget._n += 1
        self._name = f".w{Widget._n}"
        self.master = master
        self.kw = dict(kw)
        tv = kw.get("textvariable")
        self._tv = tv

    def __str__(self):
        return self._name

    def __getattr__(self, name):          # toute autre méthode : ne fait rien
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **kw: None

    def __setitem__(self, k, v):
        self.kw[k] = v

    def __getitem__(self, k):
        return self.kw.get(k)

    def config(self, *a, **kw):
        self.kw.update(kw)
    configure = config

    def cget(self, k):
        return self.kw.get(k)

    def winfo_width(self):
        return 600

    def focus_get(self):
        return None

    def grab_current(self):
        return None

    def wait_window(self, w=None):
        if FORM_HOOK[0]:
            FORM_HOOK[0](self)

    def after(self, ms, fn=None, *a):
        return "after#1"

    def curselection(self):
        return (0,) if getattr(self, "_items", None) else ()


class Listbox(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._items = []

    def delete(self, a, b=None):
        self._items = []

    def insert(self, idx, v):
        self._items.append(v)


class Treeview(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.rows, self.order, self._sel = {}, [], ()

    def insert(self, parent, idx, iid=None, values=(), tags=(), **kw):
        iid = str(iid) if iid is not None else f"I{len(self.order) + 1:03d}"
        self.rows[iid] = {"values": list(values), "tags": tags}
        self.order.append(iid)
        return iid

    def get_children(self, item=""):
        return tuple(self.order)

    def delete(self, *items):
        for i in items:
            self.rows.pop(i, None)
            if i in self.order:
                self.order.remove(i)

    def exists(self, i):
        return i in self.rows

    def selection(self):
        return tuple(s for s in self._sel if s in self.rows)

    def selection_set(self, i):
        self._sel = (i,) if isinstance(i, str) else tuple(i)

    def item(self, i):
        return self.rows[i]


class Notebook(Widget):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.pages, self.cur = [], None

    def add(self, w, text=""):
        self.pages.append((w, text))
        if self.cur is None:
            self.cur = w

    def select(self, w=None):
        if w is None:
            return str(self.cur)
        self.cur = w

    def tab(self, wid, opt):
        for w, t in self.pages:
            if str(w) == str(wid):
                return t
        return ""


class Tk(Widget):
    def __init__(self, *a, **kw):
        super().__init__(None)

    def clipboard_get(self):
        return ""


class PhotoImage(Widget):
    pass


def _mk(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    return m


def _msg(kind):
    def f(title="", message="", **kw):
        CALLS.append((kind, title, message))
        return ANSWERS.get(kind, True if kind.startswith("ask") else None)
    return f


tk = _mk("tkinter", Tk=Tk, Toplevel=Widget, Frame=Widget, Label=Widget, Button=Widget, Canvas=Widget, Listbox=Listbox,
         StringVar=StringVar, BooleanVar=BooleanVar, PhotoImage=PhotoImage, TclError=TclError, Entry=Widget)
ttk = _mk("tkinter.ttk", Frame=Widget, Label=Widget, Entry=Widget, Button=Widget, Combobox=Widget, Checkbutton=Widget,
          Scrollbar=Widget, Treeview=Treeview, Notebook=Notebook, Style=Widget, LabelFrame=Widget, Separator=Widget)
mb = _mk("tkinter.messagebox", **{k: _msg(k) for k in ("showinfo", "showwarning", "showerror", "askyesno", "askyesnocancel", "askokcancel")})
fd = _mk("tkinter.filedialog", askopenfilename=lambda **kw: "", asksaveasfilename=lambda **kw: "")
tk.ttk, tk.messagebox, tk.filedialog = ttk, mb, fd


def install():
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb, "tkinter.filedialog": fd})
