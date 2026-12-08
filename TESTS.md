# Automatische Tests

Die Tests laufen mit einer leeren Temp-Datenbank und einem Temp-Ablageordner. Echte Daten (M:\, NAS) werden nie angefasst.

```
python -m pip install -r requirements-dev.txt
python -m pytest
```

| Datei | Prüft |
|---|---|
| `tests/test_berechnung.py` | Zahlen lesen (1.234,56), Rundung je Steuersatz, Leistungszeitraum |
| `tests/test_nummernvergabe.py` | Nummern xxx/JJJJ fortlaufend, ohne Lücken, Startnummer, Jahr nach Leistungsdatum, Migration alter Datenbanken |
| `tests/test_jahreswechsel.py` | Nummernkreis festschreiben, Jahreswechsel nur mit Bestätigung, gesperrtes Jahr |
| `tests/test_storno_gutschrift.py` | Storno und Teilgutschrift: gleicher Nummernkreis, negative Beträge, höchstens Restbetrag |
| `tests/test_zugferd.py` | ZUGFeRD-XML: XSD, EN16931-Schematron (über `saxonche`), Summen, TypeCode 380/384, Verweis BT-25, PDF/A-3 mit eingebettetem XML, Ablage |

Ohne `saxonche` werden nur die Schematron-Tests übersprungen. GitHub Actions führt alles bei jedem Push und Pull Request unter Windows und Linux aus.
