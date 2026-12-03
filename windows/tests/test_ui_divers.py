"""Parcours des autres actions de l'interface (À propos, activation, paramètres, historique, avoir, fermeture)."""
from test_ui_smoke import app, remplir, erreurs, tkstub  # noqa: F401
import licence


def test_parcours(app, monkeypatch):
    tkstub.ANSWERS["askyesnocancel"] = None
    app.v_scan.set("SAV")
    app.scanner()
    app.v_client.set("Moussa")
    app.v_paye.set("100")
    app.valider()
    n = app.dernier
    app.v_himp.set(True)
    app.fill_historique()
    assert list(app.t_hist.rows) == [n]
    app.t_hist.selection_set(n)
    remplir([{"m": "50", "mode": "Wave"}])
    app.encaisser()
    assert app.db.invoice(n)[0]["paid"] == 150
    remplir([{"m": "erreur"}])
    tkstub.ANSWERS["askyesno"] = True
    app.annuler_avoir()
    assert app.db.invoice(n)[0]["status"] == "ANNULÉE"
    app.pdf_avoir()
    app.alertes()
    app.pv["shop"].set("Boutique Test")
    app.pv_local["after_invoice"].set("Ticket de caisse")
    app.pv_local["ticket_width"].set("58 mm")
    app.enregistrer_param()
    assert app.db.setting("shop") == "Boutique Test" and app.db.setting("ticket_width") == "58"
    assert "after_invoice" not in app.db.export_snapshot()["settings"]
    app.importer_excel()
    app.a_propos()
    app.google_connecter()
    monkeypatch.setattr(licence, "activate", lambda k: k == "BONNE-CLE")
    monkeypatch.setattr(licence, "status", lambda db=None: {"state": "active", "days_left": None, "machine": "M", "key": "K"})
    app.licence = {"state": "trial", "days_left": 3, "machine": "ABCD-1234-EF56", "key": ""}
    remplir([{"cle": "BONNE-CLE"}])
    app.activer()
    assert app.licence["state"] == "active"
    app.fermer()
    assert not erreurs(), erreurs()
