"""Grundeinstellungen des Rechnungstools.

Firmendaten, Vorlage, Ablageordner, Nummernkreis usw. werden in der Web-Oberfläche unter „Einstellungen“
gepflegt und in der Datenbank gespeichert. Wo die Datenbank liegt (Datenordner), wird beim ersten Start
abgefragt und je Windows-Benutzer in STANDORT_DATEI gespeichert.
"""
import json
import os
from pathlib import Path

VERSION = "1.3"

# Programmordner (enthält app.py, static/, templates/)
BASIS = Path(__file__).resolve().parent

# Je Benutzer: wo liegt der Datenordner? (%APPDATA%\Rechnungstool\standort.json)
if os.name == "nt" and os.environ.get("APPDATA"):
    BENUTZER_ORDNER = Path(os.environ["APPDATA"]) / "Rechnungstool"
else:
    BENUTZER_ORDNER = Path(os.environ.get("RECHNUNGSTOOL_BENUTZER_ORDNER") or Path.home() / ".config" / "rechnungstool")
STANDORT_DATEI = BENUTZER_ORDNER / "standort.json"      # Standard-Firma
MANDANTEN_DATEI = BENUTZER_ORDNER / "firmen.json"       # weitere Firmen auf diesem PC
PROTOKOLL = BENUTZER_ORDNER / "rechnungstool.log"

DB_NAME = "rechnungstool.sqlite"

# Weitere Firma (Mandant) auf demselben PC: Start mit  app.py --firma "Name".
# Jede Firma hat ihren eigenen Datenordner, ihre eigene Ersteinrichtung und ihr eigenes Desktop-Symbol.
MANDANT = ""


def mandant_kuerzel(name):
    """'Müller & Söhne GmbH' -> 'mueller-soehne-gmbh' (für Dateinamen)."""
    import re
    t = (name or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:40]


def setze_mandant(name):
    global MANDANT, STANDORT_DATEI
    MANDANT = (name or "").strip()
    kuerzel = mandant_kuerzel(MANDANT)
    STANDORT_DATEI = BENUTZER_ORDNER / (f"standort-{kuerzel}.json" if kuerzel else "standort.json")


def dokumente_ordner():
    """Ordner „Dokumente“ des Benutzers (auch wenn er umgeleitet ist, z. B. nach OneDrive)."""
    if os.name == "nt":
        try:
            import ctypes
            puffer = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, puffer) == 0 and puffer.value:
                return Path(puffer.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def vorschlag_datenordner():
    kuerzel = mandant_kuerzel(MANDANT)
    return dokumente_ordner() / ("Rechnungstool-Daten" + (f"-{kuerzel}" if kuerzel else ""))


def standort_lesen(datei=None):
    try:
        return json.loads(Path(datei or STANDORT_DATEI).read_text(encoding="utf-8"))
    except Exception:
        return {}


def standort_schreiben(daten):
    BENUTZER_ORDNER.mkdir(parents=True, exist_ok=True)
    tmp = STANDORT_DATEI.with_suffix(".tmp")
    tmp.write_text(json.dumps(daten, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, STANDORT_DATEI)


def andere_datenordner():
    """Datenordner der anderen Firmen auf diesem PC (damit sich zwei Firmen keinen Ordner teilen)."""
    ordner = []
    for datei in BENUTZER_ORDNER.glob("standort*.json"):
        if datei != STANDORT_DATEI and standort_lesen(datei).get("datenordner"):
            ordner.append(standort_lesen(datei)["datenordner"])
    return ordner


def mandanten_lesen():
    """Weitere Firmen auf diesem PC: [{"name": ..., "kuerzel": ...}]"""
    try:
        return json.loads(MANDANTEN_DATEI.read_text(encoding="utf-8"))
    except Exception:
        return []


def mandant_merken(name):
    liste = [m for m in mandanten_lesen() if m.get("kuerzel") != mandant_kuerzel(name)]
    liste.append({"name": name.strip(), "kuerzel": mandant_kuerzel(name)})
    BENUTZER_ORDNER.mkdir(parents=True, exist_ok=True)
    MANDANTEN_DATEI.write_text(json.dumps(sorted(liste, key=lambda m: m["name"].lower()), indent=2,
                                          ensure_ascii=False), encoding="utf-8")


# Wird beim Start aus STANDORT_DATEI gesetzt (None = Ersteinrichtung nötig)
DATENBANK = None


def datenordner():
    return DATENBANK.parent if DATENBANK else None


def setze_datenordner(ordner):
    global DATENBANK
    DATENBANK = Path(ordner) / DB_NAME if ordner else None


# Fester Ablageordner für PDFs; leer = Einstellung aus der Datenbank bzw. Unterordner „Rechnungen“ im Datenordner
ABLAGE = ""


def standard_ablage():
    """Ablageordner für PDFs, solange in den Einstellungen keiner gewählt ist."""
    if ABLAGE:
        return str(ABLAGE)
    return str(datenordner() / "Rechnungen") if DATENBANK else ""


# Falls der Ablageordner nicht erreichbar ist, landen PDFs hier (lokal auf diesem PC)
ERSATZ_ABLAGE = dokumente_ordner() / "Rechnungstool-Ersatzablage"


# Erste Kundennummer, falls ein Kunde ohne Nummer angelegt wird
ERSTE_KUNDENNUMMER = 10001

# Leere Stammdaten für eine neue Installation (werden unter Einstellungen ausgefüllt)
FIRMA = {
    "name": "", "kurz": "", "slogan": "", "slogan_zeilen": [],
    "strasse": "", "plz": "", "ort": "", "land": "DE",
    "email": "", "telefon": "", "fax": "",
    "geschaeftsfuehrer": "", "gf_bezeichnung": "Geschäftsführung",
    "bank": "", "iban": "", "bic": "",
    "steuernummer": "", "finanzamt": "", "ust_id": "", "hrb": "", "amtsgericht": "",
}
