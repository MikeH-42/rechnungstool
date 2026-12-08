"""Nummernkreis festschreiben und Jahreswechsel-Sperre (über die Einstellungen-Seite)."""
import pytest

import app as webapp
import einstellungen
from conftest import rechnung_anlegen


@pytest.fixture
def client(temp_daten):
    webapp.app.config["TESTING"] = True
    with webapp.app.test_client() as c:
        yield c


def post(client, bereich, **felder):
    return client.post("/einstellungen", data={"bereich": bereich, **felder}, follow_redirects=True)


def test_nummernkreis_festschreiben_ueber_einstellungen(client, con, kunde):
    post(client, "nummern", jahr="2026", erste="158")
    n = einstellungen.lesen(con, "nummern")
    assert n["fixiert"] and n["jahr"] == 2026 and n["erste"] == 158
    assert einstellungen.lesen(con, "abgeschlossen_bis") == 2025
    assert rechnung_anlegen(con, kunde)["nummer"] == "158/2026"


def test_nummernkreis_nur_einmal_festschreibbar(client, con):
    post(client, "nummern", jahr="2026", erste="158")
    antwort = post(client, "nummern", jahr="2026", erste="1")
    assert "bereits festgeschrieben" in antwort.get_data(as_text=True)
    assert einstellungen.lesen(con, "nummern")["erste"] == 158


@pytest.mark.parametrize("jahr, erste", [("1999", "1"), ("2026", "0")])
def test_nummernkreis_ungueltige_werte(client, con, jahr, erste):
    antwort = post(client, "nummern", jahr=jahr, erste=erste)
    assert "gültiges Jahr" in antwort.get_data(as_text=True)
    assert einstellungen.lesen(con, "nummern")["fixiert"] is False


def test_jahreswechsel_braucht_festgeschriebenen_nummernkreis(client, con):
    antwort = post(client, "jahreswechsel", bestaetigung="2027")
    assert "erste Rechnungsnummer festschreiben" in antwort.get_data(as_text=True)
    assert einstellungen.lesen(con, "abgeschlossen_bis") is None


@pytest.mark.parametrize("eingabe", ["", "2026", "2028", "ja"])
def test_jahreswechsel_nur_mit_richtiger_bestaetigung(client, con, eingabe):
    post(client, "nummern", jahr="2026", erste="158")
    antwort = post(client, "jahreswechsel", bestaetigung=eingabe)
    assert "Zur Bestätigung muss 2027" in antwort.get_data(as_text=True)
    assert einstellungen.lesen(con, "abgeschlossen_bis") == 2025
    assert einstellungen.offenes_jahr(con) == 2026


def test_jahreswechsel_sperrt_altes_jahr(client, con, kunde):
    post(client, "nummern", jahr="2026", erste="158")
    rechnung_anlegen(con, kunde)  # 158/2026
    antwort = post(client, "jahreswechsel", bestaetigung="2027")
    assert "im Jahr 2027 nummeriert" in antwort.get_data(as_text=True)
    assert einstellungen.lesen(con, "abgeschlossen_bis") == 2026
    assert einstellungen.offenes_jahr(con) == 2027

    # Rechnungsdatum im gesperrten Jahr -> abgelehnt, keine Nummer verbraucht
    with pytest.raises(ValueError, match="2026 ist abgeschlossen"):
        rechnung_anlegen(con, kunde, datum="2026-12-31")
    con.rollback()
    # Leistung noch aus 2026, aber Rechnung 2027 -> Nummer im offenen Jahr 2027
    assert rechnung_anlegen(con, kunde, datum="2027-01-04", leistung="28.12.2026")["nummer"] == "001/2027"
    assert rechnung_anlegen(con, kunde, datum="2027-01-04")["nummer"] == "002/2027"


def test_zweiter_jahreswechsel(client, con, kunde):
    post(client, "nummern", jahr="2026", erste="158")
    post(client, "jahreswechsel", bestaetigung="2027")
    post(client, "jahreswechsel", bestaetigung="2028")
    assert einstellungen.offenes_jahr(con) == 2028
    with pytest.raises(ValueError, match="2027 ist abgeschlossen"):
        rechnung_anlegen(con, kunde, datum="2027-06-01")
    con.rollback()
    assert rechnung_anlegen(con, kunde, datum="2028-01-02")["nummer"] == "001/2028"


def test_offenes_jahr_ohne_einstellungen(con):
    assert einstellungen.offenes_jahr(con) is None


def test_einstellungsseite_laedt(client):
    assert client.get("/einstellungen").status_code == 200
