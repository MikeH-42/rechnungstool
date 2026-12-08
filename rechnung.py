"""Rechnungslogik: Beträge berechnen und Rechnungsnummern vergeben."""
import json
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

import config
import einstellungen
import re

STEUERSAETZE = (Decimal("19"), Decimal("7"))
CENT = Decimal("0.01")


def geld(wert):
    return Decimal(wert).quantize(CENT, rounding=ROUND_HALF_UP)


def zahl(text, standard="0"):
    """Liest '1.234,56' oder '1234.56' als Decimal."""
    t = str(text or "").strip().replace("€", "").replace(" ", "")
    if not t:
        t = standard
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return Decimal(t)
    except InvalidOperation:
        raise ValueError(f"„{text}“ ist keine gültige Zahl.")


def euro(wert):
    """Decimal -> '1.234,56'"""
    s = f"{geld(wert):,.2f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def menge_text(menge):
    """Decimal -> '10' / '2.5' (ohne wissenschaftliche Schreibweise wie 1E+1)."""
    t = f"{Decimal(menge).normalize():f}"
    return t


def menge_de(menge):
    """Menge für die Anzeige: '2,5'"""
    return menge_text(menge).replace(".", ",")


def berechnen(positionen):
    """positionen: Liste von dicts mit text, menge, einheit, preis (netto), satz.
    Gibt Positionen mit Zeilensumme und Summen je Steuersatz zurück.
    Steuer wird je Steuersatz auf die Netto-Summe gerechnet (wie es ZUGFeRD/EN 16931 verlangt)."""
    zeilen, gruppen = [], {}
    for p in positionen:
        menge, preis, satz = zahl(p["menge"], "1"), zahl(p["preis"]), zahl(p["satz"])
        if satz not in STEUERSAETZE:
            raise ValueError(f"Steuersatz {satz} % ist nicht erlaubt.")
        netto = geld(menge * preis)
        zeilen.append({**p, "menge": menge_text(menge), "preis": str(geld(preis)),
                       "satz": str(satz), "netto": str(netto)})
        gruppen[satz] = gruppen.get(satz, Decimal("0")) + netto
    steuern = []
    for satz in sorted(gruppen, reverse=True):
        basis = gruppen[satz]
        steuern.append({"satz": str(satz), "basis": str(basis), "steuer": str(geld(basis * satz / 100))})
    netto = sum((Decimal(s["basis"]) for s in steuern), Decimal("0"))
    steuer = sum((Decimal(s["steuer"]) for s in steuern), Decimal("0"))
    return {"positionen": zeilen, "steuern": steuern,
            "netto": str(netto), "steuer": str(steuer), "brutto": str(netto + steuer)}


_DATUM = r"(\d{1,2})\.(\d{1,2})\.(\d{4})"


def leistungszeitraum(text):
    """Erkennt '15.11.2026' oder '14.11.2026 - 16.11.2026' -> (start, ende) als date, sonst None."""
    funde = re.findall(_DATUM, text or "")
    try:
        daten = [date(int(j), int(m), int(t)) for t, m, j in funde]
    except ValueError:
        return None
    if len(daten) == 1:
        return daten[0], daten[0]
    if len(daten) == 2 and daten[0] <= daten[1]:
        return daten[0], daten[1]
    return None


def nummern_jahr(con, rechnungsdatum, leistung):
    """Jahr des Nummernkreises: Solange der Jahreswechsel nicht gemacht ist, entscheidet das Leistungsdatum
    (Ende des Zeitraums). Abgeschlossene Jahre sind gesperrt – dann gilt das offene Jahr."""
    zeitraum = leistungszeitraum(leistung)
    jahr = zeitraum[1].year if zeitraum else rechnungsdatum.year
    offen = einstellungen.offenes_jahr(con)
    return max(jahr, offen) if offen else jahr


def nummer_vergeben(con, jahr):
    """Vergibt die nächste Nummer xxx/JJJJ. Muss innerhalb einer offenen Transaktion aufgerufen werden."""
    # Erst hochzählen (sperrt die Datenbank für andere Schreiber), dann lesen
    con.execute("INSERT INTO nummernkreis(jahr, letzte) VALUES (?, 1) "
                "ON CONFLICT(jahr) DO UPDATE SET letzte=letzte+1", (jahr,))
    lfd = con.execute("SELECT letzte FROM nummernkreis WHERE jahr=?", (jahr,)).fetchone()["letzte"]
    return jahr, lfd, f"{lfd:03d}/{jahr}"


def naechste_nummer_vorschau(con, rechnungsdatum=None, leistung=""):
    if not einstellungen.lesen(con, "nummern")["fixiert"]:
        return "– (erst in den Einstellungen festlegen)"
    jahr = nummern_jahr(con, rechnungsdatum or date.today(), leistung)
    zeile = con.execute("SELECT letzte FROM nummernkreis WHERE jahr=?", (jahr,)).fetchone()
    return f"{(zeile['letzte'] if zeile else 0) + 1:03d}/{jahr}"


def speichern(con, kunde, kopf, positionen, art="rechnung", bezug_id=None):
    """Legt eine Rechnung endgültig an. kopf: datum, leistung, betreff1, betreff2, text, zahlungsziel."""
    if not positionen:
        raise ValueError("Bitte mindestens eine Position eingeben.")
    if not einstellungen.lesen(con, "nummern")["fixiert"]:
        raise ValueError("Bitte zuerst unter „Einstellungen“ die erste Rechnungsnummer festschreiben.")
    fehlend = einstellungen.firma_fehlend(con)
    if fehlend:
        raise ValueError("Bitte zuerst unter „Einstellungen“ die Firmendaten vervollständigen (fehlt: "
                         + ", ".join(fehlend) + ").")
    datum = date.fromisoformat(kopf["datum"])
    abg = einstellungen.lesen(con, "abgeschlossen_bis")
    if abg and datum.year <= abg:
        raise ValueError(f"Das Jahr {abg} ist abgeschlossen – das Rechnungsdatum muss in {abg + 1} oder später liegen.")
    ziel = int(kopf.get("zahlungsziel") or 0) if str(kopf.get("zahlungsziel", "")).strip() != "" else \
        int(einstellungen.lesen(con, "zahlungsziel_standard"))
    faellig = datum + timedelta(days=ziel)
    summen = berechnen(positionen)
    jahr, lfd, nummer = nummer_vergeben(con, nummern_jahr(con, datum, kopf.get("leistung", "")))
    daten = {
        "kopf": {**kopf, "zahlungsziel": ziel},
        "kunde": dict(kunde),
        "firma": einstellungen.firma(con),
        "vorlage": einstellungen.lesen(con, "vorlage"),
        **summen,
    }
    cur = con.execute(
        "INSERT INTO rechnungen (nummer, jahr, lfd, kunde_id, datum, faellig, betreff, daten_json, art, bezug_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (nummer, jahr, lfd, kunde["id"], datum.isoformat(), faellig.isoformat(),
         kopf.get("betreff1", ""), json.dumps(daten, ensure_ascii=False), art, bezug_id))
    return cur.lastrowid, nummer


# ---------------------------------------------------------------- Storno und Teilgutschrift

ARTEN = {"rechnung": "Rechnung", "storno": "Stornorechnung", "korrektur": "Rechnungskorrektur (Teilgutschrift)"}


def restbetraege(con, original):
    """Je Position der Ursprungsrechnung: noch gutschreibbarer Nettobetrag (Original minus bisherige Gutschriften)."""
    d = json.loads(original["daten_json"])
    rest = [Decimal(p["netto"]) for p in d["positionen"]]
    for k in con.execute("SELECT daten_json FROM rechnungen WHERE bezug_id=?", (original["id"],)):
        for p in json.loads(k["daten_json"])["positionen"]:
            i = p.get("bezug_pos")
            if i is not None and 0 <= i < len(rest):
                rest[i] += Decimal(p["netto"])  # Gutschrift-Positionen sind negativ
    return rest


def korrektur_erstellen(con, original, art, auswahl, grund, datum_iso):
    """Legt eine Stornorechnung oder Teilgutschrift zur Rechnung `original` an.
    auswahl: Liste von dicts {pos: Index, menge, preis} (nur Teilgutschrift) – Werte positiv eingegeben.
    Gibt (id, nummer) zurück. Wirft ValueError bei unzulässigen Beträgen."""
    if original["art"] != "rechnung":
        raise ValueError("Storno und Gutschrift sind nur zu normalen Rechnungen möglich.")
    d = json.loads(original["daten_json"])
    rest = restbetraege(con, original)
    if sum(rest) <= 0:
        raise ValueError(f"Rechnung {original['nummer']} ist bereits vollständig storniert bzw. gutgeschrieben.")
    positionen = []
    if art == "storno":
        for i, p in enumerate(d["positionen"]):
            if rest[i] <= 0:
                continue
            if rest[i] == Decimal(p["netto"]):
                menge, preis = Decimal(p["menge"]), Decimal(p["preis"])
            else:  # bereits teilweise gutgeschrieben: Rest als Pauschale stornieren
                menge, preis = Decimal("1"), rest[i]
            positionen.append({"text": p["text"], "menge": str(-menge), "einheit": p.get("einheit", ""),
                               "preis": str(preis), "satz": p["satz"], "bezug_pos": i})
    elif art == "korrektur":
        for a in auswahl:
            i = int(a["pos"])
            if not 0 <= i < len(d["positionen"]):
                raise ValueError("Unbekannte Position.")
            p = d["positionen"][i]
            menge, preis = zahl(a.get("menge"), "1"), zahl(a.get("preis"))
            if menge <= 0 or preis < 0:
                raise ValueError(f"Position „{p['text']}“: Menge und Preis bitte positiv eingeben.")
            betrag = geld(menge * preis)
            if betrag == 0:
                continue
            if betrag > rest[i]:
                raise ValueError(f"Position „{p['text']}“: Gutschrift {euro(betrag)} € ist höher als der noch "
                                 f"offene Ursprungsbetrag {euro(rest[i])} €.")
            positionen.append({"text": p["text"], "menge": str(-menge), "einheit": p.get("einheit", ""),
                               "preis": str(preis), "satz": p["satz"], "bezug_pos": i})
        if not positionen:
            raise ValueError("Bitte mindestens eine Position mit Betrag für die Gutschrift auswählen.")
    else:
        raise ValueError("Unbekannte Art.")
    summe = sum(-Decimal(berechnen([p])["netto"]) for p in positionen)
    if summe > sum(rest):
        raise ValueError("Die Gutschrift ist höher als der Ursprungsbetrag.")

    kopf_alt = d["kopf"]
    titel = "Stornorechnung" if art == "storno" else "Rechnungskorrektur"
    kopf = {
        "datum": datum_iso,
        "leistung": kopf_alt.get("leistung", ""),
        "betreff1": f"{titel} zu Rechnung Nr. {original['nummer']}",
        "betreff2": " – ".join(x for x in (kopf_alt.get("betreff1"), kopf_alt.get("betreff2")) if x),
        "anrede_zeile": kopf_alt.get("anrede_zeile", "Sehr geehrte Damen und Herren,"),
        "text": grund.strip() or ("hiermit stornieren wir die oben genannte Rechnung vollständig."
                                 if art == "storno" else "hiermit korrigieren wir die oben genannte Rechnung wie folgt."),
        "zahlungsziel": 0,
        "art": art,
        "bezug_nummer": original["nummer"],
        "bezug_datum": original["datum"],
    }
    # Kunde mit aktueller id, aber ohne Änderungen am Snapshot der Ursprungsrechnung zu verlieren
    kunde = {**d["kunde"], "id": original["kunde_id"]}
    return speichern(con, kunde, kopf, positionen, art=art, bezug_id=original["id"])
