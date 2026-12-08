"""Import der Kundendaten aus Excel.

Aufruf auf der Kommandozeile:  python kunden_import.py Kundendaten.xlsx
oder in der Web-Oberfläche unter "Kunden importieren".
Bereits vorhandene Kunden (gleiche Firma + PLZ) werden übersprungen.
"""
import sys
import openpyxl
import db

# Excel-Spaltenüberschrift (klein geschrieben) -> Feld in der Datenbank
SPALTEN = {
    "kundennummer": "kundennr", "kundennr": "kundennr", "kd-nr": "kundennr", "kdnr": "kundennr",
    "firmennamen": "firma", "firmenname": "firma", "firma": "firma", "name": "firma",
    "anrede": "anrede",
    "name des ansprechpartners": "nachname", "nachname": "nachname",
    "vorname des ansprechpartners": "vorname", "vorname": "vorname",
    "strasse": "strasse", "straße": "strasse",
    "hausnummer": "hausnummer", "hausnr": "hausnummer", "hausnr.": "hausnummer",
    "land": "land",
    "plz": "plz", "postleitzahl": "plz",
    "ort": "ort", "stadt": "ort",
    "ware": "ware", "sortiment": "ware",
    "vorwahl": "vorwahl",
    "telefon-nr.": "telefon", "telefon": "telefon", "tel": "telefon",
    "fax-nr.": "fax", "fax": "fax",
    "e-mail adresse": "email", "e-mail": "email", "email": "email", "e-mail-adresse": "email",
    "mobil1": "mobil", "mobil": "mobil", "mobil2": "mobil2",
    "ust-id": "ust_id", "ust-idnr": "ust_id", "ustid": "ust_id",
}

LAENDER = {"D": "DE", "DEU": "DE", "DEUTSCHLAND": "DE", "NL": "NL", "NIEDERLANDE": "NL",
           "A": "AT", "Ö": "AT", "ÖSTERREICH": "AT", "B": "BE", "BELGIEN": "BE", "CH": "CH", "SCHWEIZ": "CH"}


def _text(wert):
    if wert is None:
        return ""
    if isinstance(wert, float) and wert.is_integer():
        wert = int(wert)
    return str(wert).strip()


def zeile_umwandeln(roh):
    """Wandelt eine Excel-Zeile (dict Feld->Wert) in einen Kundendatensatz um."""
    k = {f: _text(roh.get(f)) for f in set(SPALTEN.values())}
    vorwahl = k["vorwahl"].rstrip("./- ")
    if vorwahl.isdigit() and not vorwahl.startswith("0"):
        vorwahl = "0" + vorwahl  # Excel hat die führende Null verschluckt
    telefon = k["telefon"]
    k["telefon"] = f"{vorwahl}/{telefon}" if vorwahl and telefon else (telefon or "")
    k["strasse"] = f"{k['strasse']} {k['hausnummer']}".strip()
    if k["plz"].isdigit() and len(k["plz"]) == 4 and LAENDER.get(k["land"].upper(), "DE") == "DE":
        k["plz"] = "0" + k["plz"]
    k["land"] = LAENDER.get(k["land"].upper(), k["land"].upper()) or "DE"
    k["mobil"] = ", ".join(x for x in (k["mobil"], k["mobil2"]) if x)
    if k["anrede"].lower() == "herrn":
        k["anrede"] = "Herr"
    return k


def excel_lesen(pfad):
    """pfad: Dateipfad oder geöffnete Datei (z. B. BytesIO)."""
    wb = openpyxl.load_workbook(pfad, data_only=True, read_only=True)
    try:
        return _tabelle_lesen(wb.worksheets[0])
    finally:
        wb.close()  # unter Windows sonst bleibt die Datei gesperrt


def _tabelle_lesen(ws):
    zeilen = ws.iter_rows(values_only=True)
    kopf = [(_text(h)).lower() for h in next(zeilen)]
    zuordnung = {i: SPALTEN[h] for i, h in enumerate(kopf) if h in SPALTEN}
    unbekannt = [h for h in kopf if h and h not in SPALTEN]
    kunden = []
    for werte in zeilen:
        roh = {}
        for i, feld in zuordnung.items():
            if i < len(werte):
                roh[feld] = werte[i]
        k = zeile_umwandeln(roh)
        if k["firma"] or k["nachname"]:
            if not k["firma"]:
                k["firma"] = f"{k['vorname']} {k['nachname']}".strip()
            kunden.append(k)
    return kunden, unbekannt


def importieren(pfad):
    kunden, unbekannt = excel_lesen(pfad)
    neu, uebersprungen = 0, 0
    with db.db() as con:
        for k in kunden:
            vorhanden = con.execute("SELECT 1 FROM kunden WHERE firma=? AND plz=?",
                                    (k["firma"], k["plz"])).fetchone()
            if vorhanden or (k["kundennr"] and con.execute(
                    "SELECT 1 FROM kunden WHERE kundennr=?", (k["kundennr"],)).fetchone()):
                uebersprungen += 1
                continue
            db.kunde_speichern(con, k)
            neu += 1
    return neu, uebersprungen, unbekannt


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    db.init()
    neu, ueb, unbekannt = importieren(sys.argv[1])
    print(f"{neu} Kunden importiert, {ueb} übersprungen (schon vorhanden).")
    if unbekannt:
        print("Nicht übernommene Spalten:", ", ".join(unbekannt))
