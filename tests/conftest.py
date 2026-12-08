"""Gemeinsame Test-Hilfen: jede Test-Funktion bekommt eine frische, leere Datenbank in einem Temp-Ordner.
Nichts davon berührt M:\\ oder echte Daten."""
import json
from datetime import date

import pytest

import config
import db
import einstellungen
import rechnung


TESTFIRMA = {
    "name": "Muster & Söhne Veranstaltungen GmbH",
    "kurz": "Muster GmbH",
    "slogan": "Märkte und Feste",
    "slogan_zeilen": ["Märkte und Feste"],
    "strasse": "Hauptstraße 1",
    "plz": "45739",
    "ort": "Oer-Erkenschwick",
    "land": "DE",
    "email": "info@example.org",
    "telefon": "02368 123456",
    "fax": "",
    "geschaeftsfuehrer": "Erika Muster",
    "gf_bezeichnung": "Geschäftsführerin",
    "bank": "Testbank",
    "iban": "DE02120300000000202051",
    "bic": "BYLADEM1001",
    "steuernummer": "340/1234/5678",
    "finanzamt": "Finanzamt Recklinghausen",
    "ust_id": "DE123456789",
    "hrb": "HRB 1234",
    "amtsgericht": "Amtsgericht Recklinghausen",
}


@pytest.fixture(autouse=True)
def temp_daten(tmp_path, monkeypatch):
    """Biegt Datenbank und Ablageordner auf einen Temp-Ordner um."""
    daten = tmp_path / "daten"
    monkeypatch.setattr(config, "DATENBANK", daten / "rechnungstool.sqlite")
    monkeypatch.setattr(config, "ABLAGE", str(tmp_path / "ablage"))
    monkeypatch.setattr(config, "ERSATZ_ABLAGE", tmp_path / "ersatz")
    monkeypatch.setitem(einstellungen.STANDARD, "ablage", str(tmp_path / "ablage"))
    db.init()
    # Testfirma unabhängig von den Startwerten in config.py (die können leer sein)
    c = db.verbinden()
    einstellungen.schreiben(c, "firma", TESTFIRMA)
    c.commit()
    c.close()
    return tmp_path


@pytest.fixture
def con(temp_daten):
    c = db.verbinden()
    yield c
    c.close()


def nummernkreis_festschreiben(con, jahr=2026, erste=158):
    """Wie in Einstellungen > Nummernkreis (app.py, bereich == 'nummern')."""
    con.execute("DELETE FROM nummernkreis")
    con.execute("INSERT INTO nummernkreis(jahr, letzte) VALUES (?, ?)", (jahr, erste - 1))
    einstellungen.schreiben(con, "nummern", {"fixiert": True, "jahr": jahr, "erste": erste, "am": "test"})
    if not einstellungen.lesen(con, "abgeschlossen_bis"):
        einstellungen.schreiben(con, "abgeschlossen_bis", jahr - 1)
    con.commit()


@pytest.fixture
def fixiert(con):
    nummernkreis_festschreiben(con)
    return con


@pytest.fixture
def kunde(con):
    kid = db.kunde_speichern(con, {
        "firma": "Arena Recklinghausen GmbH", "vorname": "Max", "nachname": "Muster", "anrede": "Herr",
        "strasse": "Am Stadion 1", "plz": "45657", "ort": "Recklinghausen", "email": "info@example.org",
    })
    con.commit()
    return con.execute("SELECT * FROM kunden WHERE id=?", (kid,)).fetchone()


POSITIONEN = [
    {"text": "Standgeld", "menge": "2", "einheit": "", "preis": "500,00", "satz": "19"},
    {"text": "Strom", "menge": "1", "einheit": "pauschal", "preis": "50", "satz": "19"},
    {"text": "Verpflegung", "menge": "3", "einheit": "Stk", "preis": "12,50", "satz": "7"},
]


def rechnung_anlegen(con, kunde, datum="2026-12-07", leistung=None, positionen=None, **kopf):
    if leistung is None:
        leistung = date.fromisoformat(datum).strftime("%d.%m.%Y")
    k = {"datum": datum, "leistung": leistung, "betreff1": "Standgeld", "betreff2": "Weihnachtsmarkt",
         "text": "wie vereinbart …", "zahlungsziel": "10", "anrede_zeile": "Sehr geehrter Herr Muster,", **kopf}
    rid, nummer = rechnung.speichern(con, kunde, k, positionen or POSITIONEN)
    con.commit()
    return con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()


def daten(r):
    return json.loads(r["daten_json"])
