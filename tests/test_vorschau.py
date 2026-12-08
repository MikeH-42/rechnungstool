"""Vorschau vor dem Anlegen: PDF kommt zurück, aber es wird nichts gespeichert und keine Nummer verbraucht."""
import io

from pypdf import PdfReader

import app as webapp
import db


FORM = {"datum": "2026-12-07", "leistung_gleich": "1", "betreff1": "Standgeld", "zahlungsziel": "10",
        "p_text": "Standgeld", "p_menge": "1", "p_einheit": "", "p_preis": "500", "p_satz": "19"}


def _client():
    webapp.app.config["TESTING"] = True
    return webapp.app.test_client()


def _anzahl(con):
    return con.execute("SELECT count(*) FROM rechnungen").fetchone()[0]


def test_vorschau_liefert_pdf_ohne_zu_speichern(fixiert, kunde):
    c = _client()
    form = {**FORM, "kunde": f"{kunde['kundennr']} {kunde['firma']}", "aktion": "vorschau"}
    r = c.post("/rechnungen/neu", data=form)
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert "Vorschau_158-2026" in r.headers["Content-Disposition"]
    text = "".join(s.extract_text() for s in PdfReader(io.BytesIO(r.data)).pages)
    assert "VORSCHAU" in text and "158/2026" in text
    con = db.verbinden()
    assert _anzahl(con) == 0
    assert con.execute("SELECT letzte FROM nummernkreis WHERE jahr=2026").fetchone()[0] == 157
    # zweite Vorschau zeigt dieselbe Nummer, danach Anlegen vergibt genau diese
    assert "Vorschau_158-2026" in c.post("/rechnungen/neu", data=form).headers["Content-Disposition"]
    r = c.post("/rechnungen/neu", data={**form, "aktion": "anlegen"})
    assert r.status_code == 302
    assert con.execute("SELECT nummer FROM rechnungen").fetchone()[0] == "158/2026"
    con.close()


def test_vorschau_meldet_fehler_als_text(fixiert, kunde):
    r = _client().post("/rechnungen/neu", data={**FORM, "kunde": "gibtsnicht", "aktion": "vorschau"})
    assert r.status_code == 422 and "Kunden" in r.get_data(as_text=True)
