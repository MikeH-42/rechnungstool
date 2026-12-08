"""Ort zur Postleitzahl ermitteln.

Reihenfolge:
1. eigene Kunden mit dieser PLZ
2. Zwischenspeicher (Tabelle plz_orte) früherer Internet-Abfragen
3. mitgelieferte Ortsliste static/plz_de.txt (GeoNames, CC BY 4.0) - funktioniert ohne Internet
4. nur wenn die PLZ dort fehlt: OpenPLZ API (https://openplzapi.org), Ergebnis wird zwischengespeichert

Fehlersuche auf einem PC:  python plz.py 45739
"""
import json
import os
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://openplzapi.org/de/Localities?postalCode={plz}"
LISTE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "plz_de.txt")

_liste = None
letzter_fehler = ""


def _liste_laden():
    """Ortsliste einmal einlesen: {plz: [ort, ...]}."""
    global _liste
    if _liste is None:
        daten = {}
        try:
            with open(LISTE, encoding="utf-8") as f:
                for zeile in f:
                    if zeile.startswith("#") or "\t" not in zeile:
                        continue
                    plz, orte_ = zeile.rstrip("\r\n").split("\t", 1)
                    daten[plz] = [o for o in orte_.split("|") if o]
        except OSError as e:
            print(f"PLZ-Ortsliste nicht lesbar ({LISTE}): {e}", file=sys.stderr)
        _liste = daten
    return _liste


def _abrufen(url, kontext):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "Rechnungstool"})
    with urllib.request.urlopen(req, timeout=4, context=kontext) as antwort:
        return json.loads(antwort.read().decode("utf-8"))


def _api(plz):
    url = API.format(plz=urllib.parse.quote(plz))
    try:
        daten = _abrufen(url, ssl.create_default_context())
    except (ssl.SSLError, urllib.error.URLError) as e:
        # Manche Python-Installationen finden die Windows-Zertifikate nicht: certifi versuchen, falls vorhanden
        if "CERTIFICATE" not in str(e).upper():
            raise
        import certifi  # noqa: wirft ImportError, wenn nicht installiert -> ursprünglicher Fehler zählt
        daten = _abrufen(url, ssl.create_default_context(cafile=certifi.where()))
    namen = []
    for eintrag in daten:
        name = (eintrag.get("name") or "").strip()
        if name and name not in namen:
            namen.append(name)
    return namen


def ist_deutschland(land):
    return (land or "").strip().upper().rstrip(".") in ("", "DE", "D", "DEU", "DEUTSCHLAND", "GERMANY")


def orte(con, plz, land="DE"):
    global letzter_fehler
    plz = (plz or "").strip()
    if not (plz.isdigit() and len(plz) == 5) or not ist_deutschland(land):
        return [], ""
    gefunden = []
    for z in con.execute("SELECT ort, COUNT(*) n FROM kunden WHERE plz=? AND ort<>'' GROUP BY ort ORDER BY n DESC",
                         (plz,)):
        gefunden.append(z["ort"])
    for z in con.execute("SELECT ort FROM plz_orte WHERE plz=? ORDER BY ort", (plz,)):
        if z["ort"] not in gefunden:
            gefunden.append(z["ort"])
    quelle = "gespeichert" if gefunden else ""
    for ort in _liste_laden().get(plz, []):
        if ort not in gefunden:
            gefunden.append(ort)
            quelle = quelle or "liste"
    if gefunden:
        return gefunden, quelle
    try:
        namen = _api(plz)
    except Exception as e:
        letzter_fehler = f"{type(e).__name__}: {e}"
        print(f"PLZ {plz}: OpenPLZ nicht erreichbar - {letzter_fehler}", file=sys.stderr)
        return [], "offline"
    for n in namen:
        con.execute("INSERT OR IGNORE INTO plz_orte(plz, ort) VALUES (?, ?)", (plz, n))
    return namen, "openplz"


if __name__ == "__main__":
    # Diagnose ohne Datenbank: python plz.py 45739
    p = sys.argv[1] if len(sys.argv) > 1 else "45739"
    print("Python:", sys.version.split()[0], sys.executable)
    print("Ortsliste:", LISTE, "-", len(_liste_laden()), "PLZ")
    print("Liste  ", p, "->", _liste_laden().get(p, "nicht enthalten"))
    try:
        print("Internet", p, "->", _api(p))
    except Exception as e:
        print("Internet-Abfrage fehlgeschlagen:", type(e).__name__, e)
