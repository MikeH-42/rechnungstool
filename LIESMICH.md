# Rechnungstool

Rechnungen mit E-Rechnung (ZUGFeRD) für kleine Unternehmen – läuft lokal auf Windows, im Browser.

## Installation
1. `Rechnungstool-Setup-<Version>.exe` doppelklicken. Python und alle Bestandteile sind enthalten,
   Administratorrechte sind nicht nötig. Installiert wird nach `%LOCALAPPDATA%\Programs\Rechnungstool`.
2. Erscheint „Der Computer wurde durch Windows geschützt“: auf **Weitere Informationen** und dann
   **Trotzdem ausführen** klicken (die Datei ist nicht digital signiert).
3. Danach liegt **Rechnungstool** auf dem Desktop und im Startmenü.

**Update**: neue Setup-Datei einfach darüber installieren. Kunden, Rechnungen und Einstellungen bleiben erhalten.
**Deinstallation**: Windows-Einstellungen → Apps → Rechnungstool. Die Daten werden dabei nicht gelöscht.

## Erster Start
1. **Datenordner wählen**: Vorschlag ist `Dokumente\Rechnungstool-Daten`. Dort liegen Kunden, Rechnungen,
   Einstellungen und Logo (Datei `rechnungstool.sqlite`). Diesen Ordner regelmäßig sichern.
   Wer schon Daten hat, wählt den Ordner, in dem `rechnungstool.sqlite` liegt – sie werden übernommen.
2. **Einstellungen**: Firmendaten (Pflichtfelder für die E-Rechnung), Logo, Kopfzeile, Schlusstexte und
   die **erste Rechnungsnummer** eintragen. Vorher lassen sich keine Rechnungen anlegen.
3. Kunden anlegen oder per Excel importieren, dann die erste Rechnung schreiben.

## Starten und Beenden
- Start über das Desktop-Symbol. Das Tool öffnet sich im Browser (http://127.0.0.1:5050), ein schwarzes Fenster gibt es nicht.
  Ein zweiter Klick auf das Symbol öffnet nur den Browser, wenn das Tool schon läuft.
- Beenden über **Beenden** oben rechts. Ist eine Stunde lang keine Seite des Tools sichtbar geöffnet, beendet es sich selbst.
- Das Tool ist nur auf diesem PC erreichbar, nicht aus dem Netzwerk oder Internet.
- Bei Problemen: Startmenü → Rechnungstool → „Rechnungstool (mit Meldungsfenster, zur Fehlersuche)“ starten und einen
  Screenshot schicken. Ein Protokoll liegt in `%APPDATA%\Rechnungstool\rechnungstool.log`.

## Mehrere Firmen auf einem PC
- Einstellungen → Datenordner → **Weitere Firma auf diesem PC …** (oder Startmenü → Rechnungstool → „Weitere Firma anlegen“).
- Namen eingeben, fertig: Auf dem Desktop erscheint ein eigenes Symbol „Rechnungstool - <Name>“. Die neue Firma startet mit
  einer eigenen Ersteinrichtung: eigener Datenordner (Vorschlag `Dokumente\Rechnungstool-Daten-<name>`), eigene Firmendaten,
  eigenes Logo, eigene Kunden und eigene Rechnungsnummern. Zwei Firmen können sich keinen Datenordner teilen.
- Mehrere Firmen können gleichzeitig geöffnet sein, jede in einem eigenen Browser-Tab; die Firma steht unten auf jeder Seite.
- Ein versehentlich gelöschtes Desktop-Symbol lässt sich auf derselben Seite neu anlegen.
- Technisch: Start mit `pythonw.exe app.py --firma "Name"`; der Datenordner je Firma steht in `%APPDATA%\Rechnungstool\standort-<name>.json`.

## Auf mehreren PCs mit denselben Daten
1. Auf jedem PC das Setup ausführen.
2. Beim ersten Start einen gemeinsamen Datenordner auf dem Netzlaufwerk bzw. NAS wählen, z. B.
   `M:\Buchhaltung\Rechnungstool-Daten` oder `\\Server\Freigabe\Rechnungstool-Daten`, auf allen PCs denselben.
   Ist das Laufwerk (z. B. M:) auf einem anderen PC anders oder gar nicht verbunden, nutzt das Tool den gemerkten Netzwerkpfad.
3. Das Tool darf immer nur auf **einem** PC gleichzeitig geöffnet sein (sonst könnten Rechnungsnummern doppelt
   vergeben werden). Ist es woanders offen, zeigt es an, auf welchem PC. Nach einem Absturz gibt sich die
   Sperre nach 2 Minuten selbst frei. Unten auf jeder Seite steht, auf welchem PC das Tool gerade läuft.
4. Ist der Datenordner nicht erreichbar (Netzwerk weg), arbeitet das Tool nicht weiter, bis er wieder da ist
   („Erneut versuchen“), damit keine Daten an falscher Stelle landen.

## Kunden
- **Excel-Import**: Menü „Excel-Import“, Kundenliste auswählen. Kunden ohne Nummer bekommen automatisch eine (ab 10001).
  Wer schon da ist (gleiche Firma + PLZ), wird übersprungen, ein erneuter Import ist also unschädlich.
- **Suchen**: nach Name, Kundennummer, Ort oder Ware. **Sortieren**: Klick auf einen Spaltenkopf (nochmal klicken = umgekehrt).
- **PLZ-Automatik**: Beim Anlegen/Bearbeiten trägt das Tool nach Eingabe einer 5-stelligen PLZ den Ort ein
  (aus eigenen Kunden oder der mitgelieferten Ortsliste `static/plz_de.txt`, kein Internet nötig;
  nur PLZ, die dort fehlen, werden bei der freien OpenPLZ API nachgefragt). Ortsliste: GeoNames (www.geonames.org), CC BY 4.0.
  Fehlersuche an einem PC: im Programmordner `python plz.py 45739` ausführen.
- **Neu / Bearbeiten**: „Neuer Kunde“ bzw. Zeile in der Liste anklicken.

## Rechnungen
- **Neue Rechnung**: Kunde tippen (Name oder Nummer) und aus der Liste wählen, Leistungsdatum angeben,
  Positionen frei eingeben (Menge, Einzelpreis netto, 7 % oder 19 %). Summen rechnen sich live.
- Der Text unter der Rechnung („Ich bedanke mich …“) ist mit dem Dankessatz aus den Einstellungen vorbelegt und kann für jede Rechnung geändert werden.
- Beim Klick auf „Vorschau & Rechnung anlegen“ öffnet sich zuerst eine PDF-Vorschau (Aufdruck VORSCHAU) in einem eigenen Fenster.
  Danach fragt das Tool, ob die Rechnung erzeugt werden soll. Erst bei „Ja, Rechnung erzeugen“ wird die nächste Nummer vergeben (Format 158/2026, ab 1. Januar 001/2027).
  Das Jahr richtet sich nach dem Leistungsdatum (siehe Jahreswechsel). Angelegte Rechnungen sind nicht mehr änderbar (GoBD).
- **Rechnungen** (Startseite): Übersicht aller Rechnungen mit Filter „Offen / Bezahlt / Alle“ und Suche
  (Nummer, Kunde, Kundennummer, Betreff). Oben: Anzahl offener Rechnungen, offener Betrag, Anzahl überfällig.
- Häkchen „Bezahlt“ rechts setzt das Zahlungsdatum auf heute; das Datum lässt sich daneben ändern.
  Überfällige offene Rechnungen sind rot markiert. Klick auf die Nummer öffnet die Rechnung.

## Storno und Teilgutschrift
- Menü „Storno/Gutschrift“ (oder Knopf in der Rechnungsansicht): ursprüngliche Rechnung auswählen.
- **Stornorechnung**: hebt den (noch offenen) Betrag der Rechnung komplett auf, alle Beträge negativ.
- **Teilgutschrift / Rechnungskorrektur**: Positionen abwählen oder Menge/Einzelpreis verringern.
  Je Position darf höchstens der noch nicht gutgeschriebene Ursprungsbetrag gutgeschrieben werden;
  mehrere Teilgutschriften zu einer Rechnung sind möglich, zusammen aber nie mehr als das Original.
- Storno/Gutschrift bekommen die nächste fortlaufende Nummer, verweisen auf die Ursprungsrechnung und werden
  als E-Rechnung (Typ 384 „korrigierte Rechnung“) mit negativen Beträgen erzeugt. Dateiname z. B. `2026-160_Gutschrift_Mroz.pdf`.
- In der Übersicht: Kennzeichen „Storno“/„Gutschrift“, Ursprungsrechnung „storniert“ bzw. „teilweise gutgeschrieben“.
  Stornierte Rechnungen zählen nicht mehr als offen. Gutschriften zu bereits bezahlten Rechnungen erscheinen
  unter „Gutschriften zu erstatten“, bis sie per Häkchen erledigt sind.

## PDF und E-Rechnung (ZUGFeRD)
- Beim Anlegen wird automatisch ein PDF erzeugt und im Ablageordner (Einstellungen → Rechnungsvorlage) gespeichert,
  Dateiname z. B. `2026-158_Arena-Recklinghausen-GmbH.pdf`.
- Das PDF ist eine ZUGFeRD-E-Rechnung (Profil EN 16931, PDF/A-3 mit eingebettetem `factur-x.xml`).
- Ist der Ablageordner nicht erreichbar (z. B. Netzlaufwerk nicht verbunden), landet das PDF in `Dokumente\Rechnungstool-Ersatzablage`.
- In der Rechnungsansicht: „PDF öffnen“ und „PDF erneut ablegen“.
- Leistungsdatum: voreingestellt „entspricht Rechnungsdatum“. Haken entfernen, um ein eigenes Datum (optional mit „bis“ für einen Zeitraum) einzugeben.
- Nach dem Anlegen öffnet sich das PDF automatisch in einem eigenen Fenster.

## Einstellungen
- **Stammdaten**: alle Angaben für Rechnung und E-Rechnung (Name, Anschrift, Telefon, E-Mail, USt-IdNr./Steuernummer, IBAN, Bank, HRB, Geschäftsführung). Pflichtfelder sind markiert, die IBAN wird geprüft.
- **Vorlage**: Logo, Slogan im Briefkopf, Schlusstexte, Gruß, Unterschrift, Ablageordner.
- **Erste Rechnungsnummer**: wird einmal festgeschrieben und ist danach gesperrt. Ohne Festschreibung können keine Rechnungen angelegt werden.
- **Jahreswechsel**: Solange das Jahr nicht umgestellt ist, entscheidet das Leistungsdatum über das Nummernjahr. Nach dem Jahreswechsel (Sicherheitsabfrage, neues Jahr muss eingetippt werden) sind keine Rechnungen mehr für das alte Jahr möglich – nicht umkehrbar.
- **Zahlungsziele**, **Vorschläge** für Betreff, Betreff Zeile 2 und Einleitungstext sowie **feste Positionen** (Beschreibung, Einzelpreis netto, MwSt) erscheinen als Auswahl in der Rechnungsmaske.
- Bereits erstellte Rechnungen behalten die Daten, die beim Anlegen galten.

## Daten
- Alles liegt im Datenordner (Einstellungen → Datenordner): `rechnungstool.sqlite` (Kunden, Rechnungen, Einstellungen), `logo.png`.
  PDFs liegen im Ablageordner (Standard: Unterordner `Rechnungen` im Datenordner, unter Einstellungen → Rechnungsvorlage änderbar).
- Ist der Ablageordner nicht erreichbar, landen PDFs in `Dokumente\Rechnungstool-Ersatzablage`.
- **Datenordner wechseln** (Einstellungen → Datenordner): Die bisherigen Daten können dabei in den neuen Ordner kopiert werden;
  der alte Ordner bleibt als Sicherung erhalten.
- Welcher Datenordner benutzt wird, merkt sich das Tool je Windows-Benutzer in `%APPDATA%\Rechnungstool\standort.json`.

## Bestandteile und Lizenzen
Python 3.13 (PSF-Lizenz), Flask, openpyxl, ReportLab, factur-x, pypdf, Pillow, lxml (jeweils freie Lizenzen, siehe
`python\Lib\site-packages\*.dist-info`), Schriften Liberation (SIL OFL, `static\fonts`), PLZ-Liste GeoNames (CC BY 4.0).
