"""Fortlaufende Rechnungsnummern xxx/JJJJ."""
import sqlite3

import pytest

import db
import einstellungen
import rechnung
from conftest import TESTFIRMA, POSITIONEN, rechnung_anlegen, nummernkreis_festschreiben


def test_ohne_festgeschriebenen_nummernkreis_keine_rechnung(con, kunde):
    with pytest.raises(ValueError, match="Einstellungen"):
        rechnung_anlegen(con, kunde)
    assert con.execute("SELECT COUNT(*) FROM rechnungen").fetchone()[0] == 0


def test_erste_nummer_aus_einstellungen_und_fortlaufend(fixiert, kunde):
    nummern = [rechnung_anlegen(fixiert, kunde)["nummer"] for _ in range(3)]
    assert nummern == ["158/2026", "159/2026", "160/2026"]


def test_nummer_dreistellig_mit_fuehrenden_nullen(con, kunde):
    nummernkreis_festschreiben(con, jahr=2027, erste=1)
    assert rechnung_anlegen(con, kunde, datum="2027-01-02")["nummer"] == "001/2027"
    assert rechnung_anlegen(con, kunde, datum="2027-01-02")["nummer"] == "002/2027"


def test_vorschau_entspricht_vergebener_nummer(fixiert, kunde):
    from datetime import date
    vorschau = rechnung.naechste_nummer_vorschau(fixiert, date(2026, 12, 7), "07.12.2026")
    assert vorschau == "158/2026"
    assert rechnung_anlegen(fixiert, kunde)["nummer"] == vorschau
    assert rechnung.naechste_nummer_vorschau(fixiert, date(2026, 12, 7), "07.12.2026") == "159/2026"


def test_vorschau_ohne_festschreiben(con):
    assert "Einstellungen" in rechnung.naechste_nummer_vorschau(con)


def test_keine_luecken_und_keine_doppelten_nummern(fixiert, kunde):
    for _ in range(25):
        rechnung_anlegen(fixiert, kunde)
    lfd = [z["lfd"] for z in fixiert.execute("SELECT lfd FROM rechnungen WHERE jahr=2026 ORDER BY id")]
    assert lfd == list(range(158, 183))


def test_nummer_ist_in_der_datenbank_eindeutig(fixiert, kunde):
    r = rechnung_anlegen(fixiert, kunde)
    with pytest.raises(sqlite3.IntegrityError):
        fixiert.execute("INSERT INTO rechnungen (nummer, jahr, lfd, kunde_id, datum) VALUES (?, 2026, 1, ?, '2026-12-07')",
                        (r["nummer"], kunde["id"]))


def test_abgebrochene_rechnung_verbraucht_keine_nummer(fixiert, kunde):
    """Schlägt das Anlegen fehl, wird die Transaktion zurückgerollt und die Nummer bleibt frei."""
    with pytest.raises(RuntimeError):
        with db.db() as c:
            rechnung.speichern(c, kunde, {"datum": "2026-12-07", "leistung": "07.12.2026"}, POSITIONEN)
            raise RuntimeError("z. B. Absturz vor dem Speichern")
    assert rechnung_anlegen(fixiert, kunde)["nummer"] == "158/2026"


def test_fehlerhafte_position_verbraucht_keine_nummer(fixiert, kunde):
    with pytest.raises(ValueError):
        rechnung_anlegen(fixiert, kunde, positionen=[{"text": "X", "menge": "1", "preis": "1", "satz": "16"}])
    fixiert.rollback()
    assert rechnung_anlegen(fixiert, kunde)["nummer"] == "158/2026"


def test_leere_rechnung_abgelehnt(fixiert, kunde):
    with pytest.raises(ValueError, match="Position"):
        rechnung.speichern(fixiert, kunde, {"datum": "2026-12-07", "leistung": "07.12.2026"}, [])


def test_nummernjahr_richtet_sich_nach_leistungsdatum(fixiert, kunde):
    # Rechnung im Januar 2027 für eine Leistung im Dezember 2026 -> Nummernkreis 2026 (solange nicht abgeschlossen)
    r = rechnung_anlegen(fixiert, kunde, datum="2027-01-05", leistung="20.12.2026")
    assert r["nummer"] == "158/2026"
    # Leistung 2027 -> neuer Nummernkreis 2027 beginnt bei 001
    r = rechnung_anlegen(fixiert, kunde, datum="2027-01-05", leistung="03.01.2027")
    assert r["nummer"] == "001/2027"
    # beide Kreise laufen unabhängig weiter
    assert rechnung_anlegen(fixiert, kunde, datum="2027-01-06", leistung="21.12.2026")["nummer"] == "159/2026"
    assert rechnung_anlegen(fixiert, kunde, datum="2027-01-06", leistung="04.01.2027")["nummer"] == "002/2027"


def test_leistungszeitraum_ueber_jahresgrenze_zaehlt_mit_dem_ende(fixiert, kunde):
    r = rechnung_anlegen(fixiert, kunde, datum="2027-01-05", leistung="30.12.2026 - 02.01.2027")
    assert r["nummer"] == "001/2027"


def test_leistung_vor_festgeschriebenem_jahr_landet_im_offenen_jahr(fixiert, kunde):
    # Nummernkreis beginnt 2026; eine Leistung aus 2025 darf keinen Kreis 2025 eröffnen
    r = rechnung_anlegen(fixiert, kunde, datum="2026-12-07", leistung="15.12.2025")
    assert r["nummer"] == "158/2026"


def test_migration_bestehender_datenbank_schreibt_nummernkreis_fest(con, kunde):
    """Alte Datenbanken ohne Einstellung 'nummern', aber mit Rechnungen: gelten als festgeschrieben."""
    con.execute("INSERT INTO rechnungen (nummer, jahr, lfd, kunde_id, datum) VALUES ('157/2026', 2026, 157, ?, '2026-11-20')",
                (kunde["id"],))
    con.execute("INSERT INTO nummernkreis(jahr, letzte) VALUES (2026, 157)")
    con.execute("DELETE FROM einstellungen WHERE schluessel='nummern'")
    con.commit()
    db.init()
    n = einstellungen.lesen(con, "nummern")
    assert n["fixiert"] is True and n["jahr"] == 2026 and n["erste"] == 157
    assert rechnung_anlegen(con, kunde)["nummer"] == "158/2026"


def test_migration_ohne_rechnungen_gibt_startwert_wieder_frei(con):
    con.execute("INSERT INTO nummernkreis(jahr, letzte) VALUES (2026, 99)")
    con.commit()
    db.init()
    assert einstellungen.lesen(con, "nummern")["fixiert"] is False
    assert con.execute("SELECT COUNT(*) FROM nummernkreis").fetchone()[0] == 0


def test_rechnung_speichert_snapshot_von_kunde_und_firma(fixiert, kunde):
    import json
    r = rechnung_anlegen(fixiert, kunde)
    fixiert.execute("UPDATE kunden SET firma='Umbenannt GmbH' WHERE id=?", (kunde["id"],))
    firma = einstellungen.lesen(fixiert, "firma")
    einstellungen.schreiben(fixiert, "firma", {**firma, "name": "Neue Firma GmbH"})
    d = json.loads(fixiert.execute("SELECT daten_json FROM rechnungen WHERE id=?", (r["id"],)).fetchone()[0])
    assert d["kunde"]["firma"] == "Arena Recklinghausen GmbH"
    assert d["firma"]["name"] == TESTFIRMA["name"]


def test_faelligkeit_aus_zahlungsziel(fixiert, kunde):
    r = rechnung_anlegen(fixiert, kunde, datum="2026-12-07", zahlungsziel="14")
    assert r["faellig"] == "2026-12-21"
    r = rechnung_anlegen(fixiert, kunde, datum="2026-12-07", zahlungsziel="")
    assert r["faellig"] == "2026-12-17"  # Standard 10 Tage


def test_kundennummern_ab_10001(con):
    a = db.kunde_speichern(con, {"firma": "A"})
    b = db.kunde_speichern(con, {"firma": "B"})
    nr = [con.execute("SELECT kundennr FROM kunden WHERE id=?", (i,)).fetchone()[0] for i in (a, b)]
    assert nr == ["10001", "10002"]
