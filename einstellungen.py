"""Einstellungen (Stammdaten, Vorlage, Nummernkreis, Vorschläge, feste Positionen) – gespeichert in der Datenbank.
Eine neue Installation startet mit leeren Firmendaten; sie werden unter „Einstellungen“ eingetragen."""
import copy
import json

import config

STANDARD = {
    "firma": dict(config.FIRMA),
    "vorlage": {
        "schluss_rechnung": "Bitte zahlen Sie die Gesamtsumme bis zum {faellig} auf das u. a. Konto.",
        "schluss_gutschrift": "Den Betrag von {betrag} € erstatten wir Ihnen bzw. verrechnen ihn mit offenen Forderungen.",
        "dank": "Ich bedanke mich für die gute Zusammenarbeit und verbleibe",
        "gruss": "Mit freundlichen Grüßen",
        "unterschrift": "",
    },
    "ablage": "",
    "zahlungsziele": [7, 10, 14, 30],
    "zahlungsziel_standard": 10,
    "vorschlaege": {
        "betreff1": [],
        "betreff2": [],
        "text": "wie vereinbart, stellen wir Ihnen folgende Leistungen in Rechnung.",
    },
    "positionen": [],
    # Nummernkreis: einmal festgeschrieben, danach nicht mehr änderbar
    "nummern": {"fixiert": False, "jahr": None, "erste": None, "am": None},
    # Letztes abgeschlossenes Rechnungsjahr (Jahreswechsel); None = noch keins
    "abgeschlossen_bis": None,
}


def lesen(con, schluessel):
    zeile = con.execute("SELECT wert FROM einstellungen WHERE schluessel=?", (schluessel,)).fetchone()
    standard = copy.deepcopy(STANDARD.get(schluessel))
    if not zeile:
        return standard
    wert = json.loads(zeile["wert"])
    if isinstance(standard, dict) and isinstance(wert, dict):
        return {**standard, **wert}
    return wert


def schreiben(con, schluessel, wert):
    con.execute("INSERT INTO einstellungen(schluessel, wert) VALUES (?, ?) "
                "ON CONFLICT(schluessel) DO UPDATE SET wert=excluded.wert",
                (schluessel, json.dumps(wert, ensure_ascii=False)))


def alle(con):
    return {k: lesen(con, k) for k in STANDARD}


def firma(con):
    f = lesen(con, "firma")
    if not f.get("slogan_zeilen"):
        f["slogan_zeilen"] = [z for z in (f.get("slogan") or "").split("\n") if z.strip()]
    return f


# Pflichtangaben für Rechnung und E-Rechnung (Schlüssel, Bezeichnung)
PFLICHT_FIRMA = [("name", "Firmenname"), ("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort"), ("land", "Land"),
                 ("email", "E-Mail"), ("telefon", "Telefon"), ("iban", "IBAN")]


def firma_fehlend(con):
    """Liste der fehlenden Pflichtangaben in den Firmendaten (leer = vollständig)."""
    f = firma(con)
    fehlend = [lbl for k, lbl in PFLICHT_FIRMA if not (f.get(k) or "").strip()]
    if not (f.get("ust_id") or "").strip() and not (f.get("steuernummer") or "").strip():
        fehlend.append("USt-IdNr. oder Steuernummer")
    return fehlend


def ablage(con):
    """Ablageordner für PDFs (aus den Einstellungen, sonst Unterordner „Rechnungen“ im Datenordner)."""
    return lesen(con, "ablage") or config.standard_ablage()


def offenes_jahr(con):
    """Erstes Jahr, für das noch Rechnungen geschrieben werden dürfen."""
    abg = lesen(con, "abgeschlossen_bis")
    n = lesen(con, "nummern")
    kandidaten = [j for j in ((abg + 1) if abg else None, n.get("jahr")) if j]
    return max(kandidaten) if kandidaten else None


# ---------------------------------------------------------------- Logo

def logo_ordner():
    return config.datenordner()


def logo_pdf():
    """Pfad zum Logo für das PDF (ohne Transparenz) oder None, wenn kein Logo hochgeladen ist."""
    eigenes = logo_ordner() / "logo_rgb.png"
    return eigenes if eigenes.exists() else None


def logo_web():
    """Pfad zum Logo für die Web-Oberfläche oder None."""
    eigenes = logo_ordner() / "logo.png"
    return eigenes if eigenes.exists() else None


def logo_entfernen():
    for name in ("logo.png", "logo_rgb.png"):
        try:
            (logo_ordner() / name).unlink()
        except OSError:
            pass


def logo_speichern(datei_bytes):
    """Speichert ein hochgeladenes Logo (PNG/JPG) und eine Variante ohne Transparenz für PDF/A."""
    import io
    from PIL import Image
    bild = Image.open(io.BytesIO(datei_bytes))
    bild.load()
    bild = bild.convert("RGBA")
    if max(bild.size) > 1200:
        bild.thumbnail((1200, 1200))
    logo_ordner().mkdir(parents=True, exist_ok=True)
    bild.save(logo_ordner() / "logo.png")
    weiss = Image.new("RGB", bild.size, (255, 255, 255))
    weiss.paste(bild, mask=bild.split()[3])
    weiss.save(logo_ordner() / "logo_rgb.png")
