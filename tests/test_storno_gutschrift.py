"""Stornorechnung und Teilgutschrift: gleicher Nummernkreis, negative Beträge, höchstens der Restbetrag."""
import json
from decimal import Decimal

import pytest

import rechnung
from conftest import daten, rechnung_anlegen


@pytest.fixture
def original(fixiert, kunde):
    return rechnung_anlegen(fixiert, kunde)  # 158/2026: 1.050,00 € (19 %) + 37,50 € (7 %)


def korrektur(con, original, art, auswahl=(), grund="", datum="2026-12-10"):
    rid, nummer = rechnung.korrektur_erstellen(con, original, art, list(auswahl), grund, datum)
    con.commit()
    return con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()


def test_storno_hebt_rechnung_vollstaendig_auf(fixiert, original):
    s = korrektur(fixiert, original, "storno")
    assert s["nummer"] == "159/2026"  # gleicher Nummernkreis
    assert s["art"] == "storno" and s["bezug_id"] == original["id"]
    d, o = daten(s), daten(original)
    assert Decimal(d["netto"]) == -Decimal(o["netto"])
    assert Decimal(d["steuer"]) == -Decimal(o["steuer"])
    assert Decimal(d["brutto"]) == -Decimal(o["brutto"])
    assert [Decimal(p["menge"]) for p in d["positionen"]] == [-Decimal(p["menge"]) for p in o["positionen"]]
    assert [p["bezug_pos"] for p in d["positionen"]] == [0, 1, 2]
    assert d["kopf"]["bezug_nummer"] == "158/2026" and d["kopf"]["bezug_datum"] == "2026-12-07"
    assert d["kopf"]["betreff1"] == "Stornorechnung zu Rechnung Nr. 158/2026"
    assert d["kopf"]["zahlungsziel"] == 0
    assert all(r == 0 for r in rechnung.restbetraege(fixiert, original))


def test_doppeltes_storno_abgelehnt(fixiert, original):
    korrektur(fixiert, original, "storno")
    with pytest.raises(ValueError, match="bereits vollständig"):
        korrektur(fixiert, original, "storno")


def test_storno_einer_stornorechnung_abgelehnt(fixiert, original):
    s = korrektur(fixiert, original, "storno")
    with pytest.raises(ValueError, match="nur zu normalen Rechnungen"):
        korrektur(fixiert, s, "storno")


def test_teilgutschrift_einer_position(fixiert, original):
    g = korrektur(fixiert, original, "korrektur", [{"pos": "0", "menge": "1", "preis": "500,00"}], grund="Ein Stand fiel aus.")
    d = daten(g)
    assert g["art"] == "korrektur" and g["nummer"] == "159/2026"
    assert len(d["positionen"]) == 1
    assert (d["netto"], d["steuer"], d["brutto"]) == ("-500.00", "-95.00", "-595.00")
    assert d["kopf"]["text"] == "Ein Stand fiel aus."
    assert rechnung.restbetraege(fixiert, original) == [Decimal("500.00"), Decimal("50.00"), Decimal("37.50")]


def test_teilgutschrift_hoeher_als_position_abgelehnt(fixiert, original):
    with pytest.raises(ValueError, match="höher als der noch offene"):
        korrektur(fixiert, original, "korrektur", [{"pos": "1", "menge": "1", "preis": "50,01"}])


def test_mehrere_teilgutschriften_bis_zum_rest(fixiert, original):
    korrektur(fixiert, original, "korrektur", [{"pos": "0", "menge": "1", "preis": "600"}])
    korrektur(fixiert, original, "korrektur", [{"pos": "0", "menge": "1", "preis": "400"}])
    with pytest.raises(ValueError, match="höher als der noch offene"):
        korrektur(fixiert, original, "korrektur", [{"pos": "0", "menge": "1", "preis": "0,01"}])
    assert rechnung.restbetraege(fixiert, original)[0] == 0


def test_storno_nach_teilgutschrift_storniert_nur_den_rest(fixiert, original):
    korrektur(fixiert, original, "korrektur", [{"pos": "0", "menge": "1", "preis": "300"},
                                               {"pos": "2", "menge": "1", "preis": "12,50"}])
    s = korrektur(fixiert, original, "storno")
    d = daten(s)
    # Position 0: Rest 700 als Pauschale; Position 1 unverändert; Position 2: Rest 25,00 als Pauschale
    assert [(p["menge"], p["preis"]) for p in d["positionen"]] == [("-1", "700.00"), ("-1", "50.00"), ("-1", "25.00")]
    summe_netto = sum(Decimal(daten(r)["netto"]) for r in fixiert.execute("SELECT daten_json FROM rechnungen"))
    assert summe_netto == 0
    assert all(r == 0 for r in rechnung.restbetraege(fixiert, original))


def test_summe_aller_belege_ist_null_nach_storno(fixiert, original):
    korrektur(fixiert, original, "korrektur", [{"pos": "1", "menge": "1", "preis": "20"}])
    korrektur(fixiert, original, "storno")
    zeilen = [daten(r) for r in fixiert.execute("SELECT daten_json FROM rechnungen")]
    assert sum(Decimal(d["netto"]) for d in zeilen) == 0
    assert sum(Decimal(d["brutto"]) for d in zeilen) == 0


@pytest.mark.parametrize("auswahl, meldung", [
    ([{"pos": "0", "menge": "-1", "preis": "10"}], "positiv"),
    ([{"pos": "0", "menge": "1", "preis": "-10"}], "positiv"),
    ([{"pos": "9", "menge": "1", "preis": "10"}], "Unbekannte Position"),
    ([], "mindestens eine Position"),
    ([{"pos": "0", "menge": "1", "preis": "0"}], "mindestens eine Position"),
])
def test_teilgutschrift_ungueltige_eingaben(fixiert, original, auswahl, meldung):
    with pytest.raises(ValueError, match=meldung):
        korrektur(fixiert, original, "korrektur", auswahl)
    fixiert.rollback()
    assert fixiert.execute("SELECT COUNT(*) FROM rechnungen").fetchone()[0] == 1


def test_unbekannte_art(fixiert, original):
    with pytest.raises(ValueError, match="Unbekannte Art"):
        korrektur(fixiert, original, "irgendwas")


def test_storno_im_gesperrten_jahr_abgelehnt(fixiert, original):
    import einstellungen
    einstellungen.schreiben(fixiert, "abgeschlossen_bis", 2026)
    fixiert.commit()
    with pytest.raises(ValueError, match="abgeschlossen"):
        korrektur(fixiert, original, "storno", datum="2026-12-31")
    fixiert.rollback()
    s = korrektur(fixiert, original, "storno", datum="2027-01-03")
    assert s["nummer"] == "001/2027"
    assert daten(s)["kopf"]["bezug_nummer"] == "158/2026"


def test_storno_behaelt_kundendaten_der_ursprungsrechnung(fixiert, kunde, original):
    fixiert.execute("UPDATE kunden SET firma='Umbenannt GmbH' WHERE id=?", (kunde["id"],))
    s = korrektur(fixiert, original, "storno")
    assert daten(s)["kunde"]["firma"] == "Arena Recklinghausen GmbH"
    assert s["kunde_id"] == kunde["id"]
