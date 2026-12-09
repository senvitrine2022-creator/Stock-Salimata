"""Test de fumée de l'interface avec un faux tkinter : construction des onglets et parcours des actions principales."""
import os
import sys
import tempfile

os.environ["STOCK_SALIMATA_DIR"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import tkstub  # noqa: E402
tkstub.install()

import pytest  # noqa: E402
import webbrowser  # noqa: E402
import ui.widgets as W  # noqa: E402
from stock_db import Db, CREDIT  # noqa: E402
from ui.app import App  # noqa: E402

W.ouvrir = lambda p: tkstub.CALLS.append(("ouvrir", str(p), ""))
for mod in ("ui.facture", "ui.historique", "ui.rapports", "ui.parametres", "ui.app"):
    sys.modules[mod].ouvrir = W.ouvrir
webbrowser.open = lambda url: tkstub.CALLS.append(("web", url, ""))


def remplir(valeurs):
    """Réponses aux prochaines boîtes de saisie (liste de dicts, une par boîte)."""
    file = list(valeurs)

    def hook(form):
        if not isinstance(form, W.Form) or not file:
            return
        v = file.pop(0)
        if v is None:
            return
        for k, x in v.items():
            if k in form.vars:
                form.vars[k].set(x)
            elif k in form.widgets:
                pk = form.widgets[k]
                pk.visible = [it for it in pk.items if it[0] == x]
                pk.lb._items = [x]
        form._ok()
    tkstub.FORM_HOOK[0] = hook


@pytest.fixture
def app(tmp_path):
    tkstub.CALLS.clear()
    tkstub.ANSWERS.clear()
    db = Db(tmp_path / "ui.db")
    db.add_product("RIZ", "Riz", "Épicerie", 450, 500, 100, 10, unit="kg", buy_unit="sac", buy_factor=50, barcode="111")
    db.add_product("SAV", "Savon", "Hygiène", 300, 450, 20, 5)
    a = App(db)
    a.licence = {"state": "dev", "days_left": None, "machine": "X", "key": ""}
    return a


def erreurs():
    return [c for c in tkstub.CALLS if c[0] == "showerror"]


def test_construction(app):
    assert len(app.nb.pages) == 10
    assert set(app.t_prod.rows) == {"RIZ", "SAV"}
    app.refresh()
    for nom in ("Rapports", "Clients", "Fournisseurs"):
        app.aller(nom)
        app.refresh()
    assert not erreurs()


def test_scan_facture_credit_et_reglement(app):
    tkstub.ANSWERS["askyesnocancel"] = None
    for code in ("111", "111", "3*SAV", "inconnu"):
        app.v_scan.set(code)
        app.scanner()
    assert [(l["code"], l["qty"]) for l in app.lines] == [("RIZ", 2), ("SAV", 3)]
    app.v_paye.set("0")
    app.valider()
    assert erreurs() and "crédit" in erreurs()[-1][2]          # nom du client obligatoire
    app.v_client.set("Awa Fall")
    app.v_tel.set("77 123 45 67")
    app.valider()
    h, _ = app.db.invoice(app.dernier)
    assert h["pay_mode"] == CREDIT and h["rest"] == 2 * 500 + 3 * 450
    assert set(app.t_cli.rows) == {app.db.client_key("Awa Fall", "771234567")}
    app.t_cli.selection_set(app.t_cli.order[0])
    remplir([{"m": "1000", "mode": "Wave"}])
    app.regler_client()
    assert app.db.invoice(app.dernier)[0]["rest"] == 1350
    app.relancer_client()
    assert any(c[0] == "web" and c[1].startswith("https://wa.me/221771234567") for c in tkstub.CALLS)
    app.ticket(app.dernier)
    assert any(c[0] == "ouvrir" and "Ticket_" in c[1] for c in tkstub.CALLS)


def test_achat_fournisseur_en_sacs(app):
    remplir([{"prod": "RIZ", "qty": "2", "ub": True, "price": "22000", "sup": "Grossiste", "paid": "10000", "mode": "Espèces", "ref": "BL1"}])
    app.achat()
    assert app.db.stock("RIZ") == 200
    s = app.db.suppliers()[0]
    assert s["purchases"] == 44000 and s["rest"] == 34000
    app.t_four.selection_set(s["key"])
    remplir([{"m": "34000", "mode": "Orange Money", "note": ""}])
    app.payer_fournisseur()
    assert app.db.suppliers()[0]["rest"] == 0
    assert len(app.t_four_h.rows) == 2


def test_pin_protege_suppression(app):
    remplir([{"p1": "2468", "p2": "2468"}])
    app.changer_pin()
    assert app.pin.is_set()
    app.pin.lock()
    app.t_prod.selection_set("SAV")
    remplir([{"pin": "0000"}, {"pin": "1111"}, {"pin": "2222"}])
    app.supprimer_produit()
    assert app.db.product("SAV") is not None
    remplir([{"pin": "2468"}])
    tkstub.ANSWERS["askyesno"] = True
    app.supprimer_produit()       # produit avec seulement un stock initial : supprimable
    assert app.db.product("SAV") is None


def test_lecture_seule_quand_essai_termine(app):
    app.licence = {"state": "expired", "days_left": 0, "machine": "ABCD-1234-EF56", "key": ""}
    remplir([None])
    app.v_scan.set("111")
    app.scanner()
    assert app.lines == []
    assert app.peut_ecrire(silencieux=True) is False


def test_rapport_et_export(app, tmp_path):
    app.v_scan.set("111")
    app.scanner()
    app.valider()
    app.aller("Rapports")
    app.v_per.set("Cette année")
    app._periode_choisie()
    assert app.rap_lbl["count"].kw["text"] == "1"
    tkstub.ANSWERS["askyesno"] = False
    app.exporter_rapport()
    assert not erreurs()


def test_v15_pin_bloque_journal_et_sauvegardes(app, tmp_path, monkeypatch):
    import securite
    import ui.parametres as P
    remplir([{"p1": "2468", "p2": "2468"}])
    app.changer_pin()
    app.pin.lock()
    remplir([{"pin": "0000"}] * 5 + [{"pin": "2468"}])
    app.journal_audit()                         # 5 erreurs : bloqué, même avec le bon code ensuite
    assert app.pin.locked_for() > 0 and not app.pin.unlocked()
    plus_tard = securite.time.time() + 4000
    monkeypatch.setattr(securite.time, "time", lambda: plus_tard)
    remplir([{"pin": "2468"}])
    w = app.journal_audit()
    assert w is not None and len(app.t_audit.rows) >= 7 and app._verifier_audit()
    actions = [r["action"] for r in app.db.audit_rows()]
    assert "Code PIN modifié" in actions and actions.count("PIN incorrect") == 5
    # sauvegarde chiffrée puis restauration (mot de passe demandé)
    f = str(tmp_path / "u.ssbk")
    monkeypatch.setattr(P.filedialog, "asksaveasfilename", lambda **kw: f)
    remplir([{"p1": "secret1", "p2": "secret1"}])
    app.sauvegarde_chiffree()
    assert os.path.exists(f)
    app.db.add_product("NEUF", "Nouveau", "", 1, 2, 3)
    monkeypatch.setattr(P.filedialog, "askopenfilename", lambda **kw: f)
    tkstub.ANSWERS["askyesno"] = True
    remplir([{"p": "secret1"}])
    app.restaurer_sauvegarde()
    assert app.db.product("NEUF") is None
    exp = str(tmp_path / "j.csv")
    monkeypatch.setattr(P.filedialog, "asksaveasfilename", lambda **kw: exp)
    app.exporter_audit()
    assert "Sauvegarde restaurée" in open(exp, encoding="utf-8-sig").read()
