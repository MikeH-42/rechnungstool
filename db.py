import sqlite3
from pathlib import Path, PureWindowsPath
from contextlib import contextmanager
import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS kunden (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kundennr TEXT NOT NULL UNIQUE,
    firma TEXT NOT NULL,
    anrede TEXT DEFAULT '',
    vorname TEXT DEFAULT '',
    nachname TEXT DEFAULT '',
    strasse TEXT DEFAULT '',
    plz TEXT DEFAULT '',
    ort TEXT DEFAULT '',
    land TEXT DEFAULT 'DE',
    email TEXT DEFAULT '',
    telefon TEXT DEFAULT '',
    mobil TEXT DEFAULT '',
    fax TEXT DEFAULT '',
    ware TEXT DEFAULT '',
    ust_id TEXT DEFAULT '',
    leitweg_id TEXT DEFAULT '',
    notiz TEXT DEFAULT '',
    angelegt TEXT DEFAULT (datetime('now','localtime')),
    geaendert TEXT DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS einstellungen (
    schluessel TEXT PRIMARY KEY,
    wert TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plz_orte (
    plz TEXT NOT NULL,
    ort TEXT NOT NULL,
    PRIMARY KEY (plz, ort)
);
CREATE TABLE IF NOT EXISTS nummernkreis (
    jahr INTEGER PRIMARY KEY,
    letzte INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS rechnungen (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nummer TEXT NOT NULL UNIQUE,
    jahr INTEGER NOT NULL,
    lfd INTEGER NOT NULL,
    kunde_id INTEGER NOT NULL REFERENCES kunden(id),
    datum TEXT NOT NULL,
    faellig TEXT,
    betreff TEXT,
    daten_json TEXT,
    pdf_pfad TEXT,
    angelegt TEXT DEFAULT (datetime('now','localtime'))
);
"""

KUNDEN_FELDER = ["kundennr", "firma", "anrede", "vorname", "nachname", "strasse", "plz",
                 "ort", "land", "email", "telefon", "mobil", "fax", "ware", "ust_id",
                 "leitweg_id", "notiz"]


def verbinden():
    config.DATENBANK.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DATENBANK)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def db():
    con = verbinden()
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init():
    with db() as con:
        con.executescript(SCHEMA)
        # Nachrüsten neuer Spalten in bestehenden Datenbanken
        spalten = {z["name"] for z in con.execute("PRAGMA table_info(rechnungen)")}
        if "bezahlt_am" not in spalten:
            con.execute("ALTER TABLE rechnungen ADD COLUMN bezahlt_am TEXT")
        if "art" not in spalten:  # rechnung | storno | korrektur
            con.execute("ALTER TABLE rechnungen ADD COLUMN art TEXT NOT NULL DEFAULT 'rechnung'")
        if "bezug_id" not in spalten:  # Ursprungsrechnung bei Storno/Korrektur
            con.execute("ALTER TABLE rechnungen ADD COLUMN bezug_id INTEGER REFERENCES rechnungen(id)")
        _nummern_migrieren(con)
        _altbestand_migrieren(con)


def naechste_kundennr(con):
    zeilen = con.execute("SELECT kundennr FROM kunden").fetchall()
    zahlen = [int(z["kundennr"]) for z in zeilen if str(z["kundennr"]).isdigit()]
    return str(max(zahlen) + 1 if zahlen else config.ERSTE_KUNDENNUMMER)


def kunden_suchen(con, suchbegriff=""):
    if suchbegriff:
        muster = f"%{suchbegriff}%"
        return con.execute(
            """SELECT * FROM kunden WHERE kundennr LIKE ? OR firma LIKE ? OR nachname LIKE ? OR vorname LIKE ?
               OR ort LIKE ? OR ware LIKE ? ORDER BY firma COLLATE NOCASE""",
            (muster,) * 6).fetchall()
    return con.execute("SELECT * FROM kunden ORDER BY firma COLLATE NOCASE").fetchall()


def kunde_speichern(con, daten, kunde_id=None):
    werte = {f: (daten.get(f) or "").strip() for f in KUNDEN_FELDER}
    if not werte["land"]:
        werte["land"] = "DE"
    if not werte["kundennr"]:
        werte["kundennr"] = naechste_kundennr(con)
    if kunde_id:
        setz = ", ".join(f"{f}=?" for f in KUNDEN_FELDER)
        con.execute(f"UPDATE kunden SET {setz}, geaendert=datetime('now','localtime') WHERE id=?",
                    [werte[f] for f in KUNDEN_FELDER] + [kunde_id])
        return kunde_id
    spalten = ", ".join(KUNDEN_FELDER)
    platz = ", ".join("?" for _ in KUNDEN_FELDER)
    cur = con.execute(f"INSERT INTO kunden ({spalten}) VALUES ({platz})", [werte[f] for f in KUNDEN_FELDER])
    return cur.lastrowid


def kennzahlen(pfad):
    """(Anzahl Rechnungen, Anzahl Kunden) einer Datenbankdatei, oder None."""
    try:
        con = sqlite3.connect(f"file:{Path(pfad).as_posix()}?mode=ro", uri=True)
        try:
            r = con.execute("SELECT COUNT(*) FROM rechnungen").fetchone()[0]
            k = con.execute("SELECT COUNT(*) FROM kunden").fetchone()[0]
        finally:
            con.close()
        return r, k
    except Exception:
        return None


def speicherort_pruefen():
    """Liefert eine Fehlermeldung, wenn der Datenordner (z. B. auf einem Netzlaufwerk) nicht erreichbar ist."""
    ordner = config.datenordner()
    if ordner is None:
        return "Es ist noch kein Datenordner eingerichtet."
    if ordner.is_dir():
        return ""
    if ordner.parent.is_dir():
        try:
            ordner.mkdir(exist_ok=True)
            return ""
        except OSError:
            pass
    laufwerk = Path(ordner).drive
    return (f"Der Datenordner {ordner} ist nicht erreichbar."
            + (f" Ist das Laufwerk {laufwerk} verbunden bzw. das Netzwerk erreichbar?" if laufwerk else ""))


def kopieren(quelle, ziel):
    """Kopiert eine Datenbank sicher (auch während sie geöffnet ist)."""
    Path(ziel).parent.mkdir(parents=True, exist_ok=True)
    q = sqlite3.connect(f"file:{Path(quelle).as_posix()}?mode=ro", uri=True)
    z = sqlite3.connect(ziel)
    with z:
        q.backup(z)
    q.close()
    z.close()


# Startwerte der ersten Version (galten, solange in den Einstellungen nichts gespeichert war)
_ALTE_STANDARDS = {
    "vorschlaege": {"betreff1": ["Standgeld", "Ersatz Stromkabel"], "betreff2": [],
                    "text": "wie vereinbart, stellen wir Ihnen folgende Leistungen in Rechnung."},
    "positionen": [
        {"text": "Standgeld", "einheit": "", "preis": "500.00", "satz": "19"},
        {"text": "Strom", "einheit": "", "preis": "50.00", "satz": "19"},
        {"text": "Bewachung", "einheit": "", "preis": "10.00", "satz": "19"},
    ],
}


def _altbestand_migrieren(con):
    """Datenbanken aus der Zeit vor dem Installer: Werte, die damals fest im Programm standen und nie unter
    „Einstellungen“ gespeichert wurden, einmalig in die Datenbank übernehmen (Firmendaten aus der letzten
    Rechnung, Ablageordner aus dem letzten PDF, Logo aus dem alten Programmordner)."""
    import json
    import shutil
    import einstellungen
    if con.execute("SELECT 1 FROM einstellungen WHERE schluessel='migration_installer'").fetchone():
        return
    vorhanden = {z["schluessel"] for z in con.execute("SELECT schluessel FROM einstellungen")}
    letzte = con.execute("SELECT daten_json FROM rechnungen ORDER BY id DESC LIMIT 1").fetchone()
    if letzte:
        daten = json.loads(letzte["daten_json"] or "{}")
        for schluessel in ("firma", "vorlage"):
            if schluessel not in vorhanden and daten.get(schluessel):
                einstellungen.schreiben(con, schluessel, daten[schluessel])
        for schluessel, wert in _ALTE_STANDARDS.items():
            if schluessel not in vorhanden:
                einstellungen.schreiben(con, schluessel, wert)
        if "ablage" not in vorhanden:
            ersatz = str(config.ERSATZ_ABLAGE).lower()
            for z in con.execute("SELECT pdf_pfad FROM rechnungen WHERE pdf_pfad<>'' ORDER BY id DESC"):
                pfad = z["pdf_pfad"]
                ordner = str(PureWindowsPath(pfad).parent if "\\" in pfad else Path(pfad).parent)
                if "rechnungstool-daten" not in ordner.lower() and not ordner.lower().startswith(ersatz):
                    einstellungen.schreiben(con, "ablage", ordner)
                    break
        # Logo: früher lag es im Programmordner (static/logo.png), meist neben dem Datenordner
        ordner = config.datenordner()
        if not (ordner / "logo.png").exists():
            kandidaten = []
            for muster in ("*/static/logo.png", "*/*/static/logo.png", "*/*/*/static/logo.png"):
                try:
                    kandidaten += list(ordner.parent.glob(muster))
                except OSError:
                    pass
            kandidaten = [k for k in kandidaten if (k.parent / "logo_rgb.png").exists()]
            if kandidaten:
                neuestes = max(kandidaten, key=lambda k: k.stat().st_mtime)
                try:
                    shutil.copy2(neuestes, ordner / "logo.png")
                    shutil.copy2(neuestes.parent / "logo_rgb.png", ordner / "logo_rgb.png")
                except OSError:
                    pass
    einstellungen.schreiben(con, "migration_installer", True)


def _nummern_migrieren(con):
    """Bestehende Datenbanken: Nummernkreis gilt als festgeschrieben, sobald es Rechnungen gibt."""
    import einstellungen
    if con.execute("SELECT 1 FROM einstellungen WHERE schluessel='nummern'").fetchone():
        return
    erste = con.execute("SELECT jahr, MIN(lfd) AS lfd FROM rechnungen "
                        "WHERE jahr=(SELECT MIN(jahr) FROM rechnungen)").fetchone()
    if erste and erste["jahr"]:
        einstellungen.schreiben(con, "nummern", {"fixiert": True, "jahr": erste["jahr"], "erste": erste["lfd"],
                                                 "am": "übernommen"})
    else:
        # nur Startwert aus alter Version, noch keine Rechnung -> wieder frei einstellbar
        con.execute("DELETE FROM nummernkreis")
