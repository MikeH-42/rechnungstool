"""Rechnungstool – lokale Web-Oberfläche. Start: python app.py (oder start.bat)."""
import io
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from flask import Flask, render_template, request, redirect, url_for, flash, abort, Response

import config
import db
import netzwerk
import kunden_import
import rechnung
import pdf_rechnung
import plz as plz_suche
import einstellungen
from flask import send_file
import json
from datetime import date

app = Flask(__name__)
app.secret_key = "lokal-rechnungstool"
PORT = 5050


# Zustand beim Start: "" = alles in Ordnung, "einrichtung" = noch kein Datenordner,
# "speicherort" = Datenordner nicht erreichbar, "gesperrt" = auf einem anderen PC geöffnet
STATUS = {"art": "", "meldung": "", "desktop": False}


def einrichtung_offen(con):
    """Was vor der ersten Rechnung noch eingestellt werden muss."""
    offen = []
    if einstellungen.firma_fehlend(con):
        offen.append("Firmendaten")
    if not einstellungen.lesen(con, "nummern")["fixiert"]:
        offen.append("erste Rechnungsnummer")
    return offen


@app.context_processor
def firma():
    f, offen, logo_da = dict(config.FIRMA), [], False
    if config.DATENBANK is not None and STATUS["art"] in ("", None):
        with db.db() as con:
            f = einstellungen.firma(con)
            offen = einrichtung_offen(con)
        logo_da = einstellungen.logo_web() is not None
    return {"firma": f, "datenbank": str(config.DATENBANK) if config.DATENBANK else "noch nicht eingerichtet",
            "rechner": netzwerk.rechnername(), "version": config.VERSION, "einrichtung_offen": offen,
            "logo_da": logo_da, "desktop": STATUS["desktop"], "mandant": config.MANDANT}


@app.template_filter("euro")
def euro_filter(wert):
    return rechnung.euro(wert)


@app.template_filter("menge")
def menge_filter(wert):
    return rechnung.menge_de(wert)


@app.template_filter("datum")
def datum_filter(iso):
    return date.fromisoformat(iso).strftime("%d.%m.%Y") if iso else ""


def anrede_zeile(kunde):
    name = (kunde.get("nachname") or "").strip()
    if kunde.get("anrede") == "Frau" and name:
        return f"Sehr geehrte Frau {name},"
    if kunde.get("anrede") == "Herr" and name:
        return f"Sehr geehrter Herr {name},"
    return "Sehr geehrte Damen und Herren,"


@app.route("/")
def start():
    return redirect(url_for("rechnungen"))


# ---------- Rechnungen ----------

@app.route("/rechnungen")
def rechnungen():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "alle")
    bedingungen, werte = [], []
    if q:
        m = f"%{q}%"
        bedingungen.append("(r.nummer LIKE ? OR k.firma LIKE ? OR k.kundennr LIKE ? OR r.betreff LIKE ? "
                           "OR k.nachname LIKE ?)")
        werte += [m] * 5
    if status == "offen":
        bedingungen.append("r.bezahlt_am IS NULL")
    elif status == "bezahlt":
        bedingungen.append("r.bezahlt_am IS NOT NULL")
    sql = "SELECT r.*, k.firma, k.kundennr FROM rechnungen r JOIN kunden k ON k.id=r.kunde_id"
    if bedingungen:
        sql += " WHERE " + " AND ".join(bedingungen)
    sql += " ORDER BY r.jahr DESC, r.lfd DESC"
    heute = date.today().isoformat()
    with db.db() as con:
        liste = con.execute(sql, werte).fetchall()
        vorschau = rechnung.naechste_nummer_vorschau(con)
        alle = con.execute("SELECT id, art, bezug_id, bezahlt_am, faellig, daten_json FROM rechnungen").fetchall()
    Z = rechnung.zahl
    brutto = {x["id"]: Z(json.loads(x["daten_json"])["brutto"]) for x in alle}
    info = {x["id"]: x for x in alle}
    gutgeschrieben = {}
    for x in alle:
        if x["bezug_id"]:
            gutgeschrieben[x["bezug_id"]] = gutgeschrieben.get(x["bezug_id"], 0) + brutto[x["id"]]
    def status_von(x):
        if x["art"] == "rechnung":
            g = gutgeschrieben.get(x["id"], 0)
            return "storniert" if g and brutto[x["id"]] + g <= 0 else ("teilweise gutgeschrieben" if g else "")
        return ""
    storniert = {x["id"] for x in alle if status_von(x) == "storniert"}
    anzahl_offen, summe_offen, zu_erstatten, anzahl_ueberfaellig = 0, Z("0"), Z("0"), 0
    for x in alle:
        if x["bezahlt_am"]:
            continue
        if x["art"] == "rechnung":
            if x["id"] in storniert:
                continue
            anzahl_offen += 1
            summe_offen += brutto[x["id"]]
            if (x["faellig"] or "9999") < heute:
                anzahl_ueberfaellig += 1
        else:
            urs = info.get(x["bezug_id"])
            if urs is None or urs["id"] in storniert:
                continue
            if urs["bezahlt_am"]:
                zu_erstatten -= brutto[x["id"]]      # Kunde hat schon gezahlt -> Erstattung offen
            else:
                summe_offen += brutto[x["id"]]       # mindert die offene Forderung
    zeilen = []
    for r in liste:
        z = dict(r)
        z["brutto"] = str(brutto[r["id"]])
        z["korrektur_status"] = status_von(r)
        z["ueberfaellig"] = (r["art"] == "rechnung" and not r["bezahlt_am"] and r["id"] not in storniert
                             and (r["faellig"] or "9999") < heute)
        zeilen.append(z)
    summe_liste = sum((Z(z["brutto"]) for z in zeilen), Z("0"))
    return render_template("rechnungen.html", rechnungen=zeilen, q=q, status=status, naechste=vorschau,
                           summe_offen=summe_offen, anzahl_offen=anzahl_offen, zu_erstatten=zu_erstatten,
                           anzahl_ueberfaellig=anzahl_ueberfaellig, summe_liste=summe_liste, heute=heute)


@app.route("/rechnungen/<int:rid>/bezahlt", methods=["POST"])
def rechnung_bezahlt(rid):
    bezahlt = request.form.get("bezahlt") == "1"
    datum = request.form.get("datum") or date.today().isoformat()
    with db.db() as con:
        con.execute("UPDATE rechnungen SET bezahlt_am=? WHERE id=?", (datum if bezahlt else None, rid))
        r = con.execute("SELECT nummer, bezahlt_am FROM rechnungen WHERE id=?", (rid,)).fetchone()
    if not r:
        abort(404)
    if request.headers.get("X-Requested-With") == "fetch":
        return {"nummer": r["nummer"], "bezahlt_am": r["bezahlt_am"]}
    flash(f"Rechnung {r['nummer']} als {'bezahlt' if bezahlt else 'offen'} markiert.", "ok")
    return redirect(request.referrer or url_for("rechnungen"))


@app.route("/rechnungen/neu", methods=["GET", "POST"])
def rechnung_neu():
    with db.db() as con:
        kunden_liste = db.kunden_suchen(con)
        vorschau = rechnung.naechste_nummer_vorschau(con)
        vorschl = einstellungen.lesen(con, "vorschlaege")
        e_ziele = einstellungen.lesen(con, "zahlungsziele")
        e_standard = einstellungen.lesen(con, "zahlungsziel_standard")
        e_positionen = einstellungen.lesen(con, "positionen")
        nummern_fixiert = einstellungen.lesen(con, "nummern")["fixiert"]
        formular = {"datum": date.today().isoformat(), "zahlungsziel": str(e_standard), "leistung_gleich": True,
                    "text": vorschl.get("text", ""),
                    "dank": einstellungen.lesen(con, "vorlage").get("dank", ""),
                    "betreff1": (vorschl.get("betreff1") or [""])[0] if len(vorschl.get("betreff1") or []) == 1 else "",
                    "betreff2": (vorschl.get("betreff2") or [""])[0] if len(vorschl.get("betreff2") or []) == 1 else "",
                    "kunde": request.args.get("kunde", ""), "positionen": []}
        if request.method == "POST":
            f = request.form
            formular = {k: f.get(k, "").strip() for k in
                        ("kunde", "datum", "betreff1", "betreff2", "text", "zahlungsziel",
                         "leistung_von", "leistung_bis")}
            formular["leistung_gleich"] = f.get("leistung_gleich") == "1"
            # Text unter der Rechnung („Ich bedanke mich …“): je Rechnung änderbar, sonst Standard aus der Vorlage
            formular["dank"] = f["dank"].strip() if "dank" in f else einstellungen.lesen(con, "vorlage").get("dank", "")
            formular["leistung"] = _leistungstext(formular)
            positionen = []
            for text, menge, einheit, preis, satz in zip(f.getlist("p_text"), f.getlist("p_menge"),
                                                          f.getlist("p_einheit"), f.getlist("p_preis"),
                                                          f.getlist("p_satz")):
                if text.strip() or preis.strip():
                    positionen.append({"text": text.strip(), "menge": menge.strip() or "1",
                                       "einheit": einheit.strip(), "preis": preis.strip(), "satz": satz})
            formular["positionen"] = positionen
            nr = formular["kunde"].split(" ", 1)[0]
            kunde = con.execute("SELECT * FROM kunden WHERE kundennr=?", (nr,)).fetchone()
            fehler = None
            if not kunde:
                fehler = "Bitte einen Kunden aus der Liste auswählen."
            elif not formular["leistung"]:
                fehler = "Bitte ein Leistungsdatum angeben oder „entspricht Rechnungsdatum“ ankreuzen."
            elif any(not p["text"] for p in positionen):
                fehler = "Jede Position braucht eine Beschreibung."
            vorschau_modus = f.get("aktion") == "vorschau"
            if not fehler and not positionen:
                fehler = "Bitte mindestens eine Position eingeben."
            if not fehler:
                try:
                    kopf = {k: v for k, v in formular.items()
                            if k not in ("kunde", "positionen", "leistung_von", "leistung_bis", "leistung_gleich")}
                    kopf["anrede_zeile"] = anrede_zeile(dict(kunde))
                    rid, nummer = rechnung.speichern(con, kunde, kopf, positionen)
                    if vorschau_modus:
                        # Vorschau: Rechnung probehalber anlegen, PDF erzeugen, alles wieder zurücknehmen
                        r = con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()
                        try:
                            inhalt = pdf_rechnung.vorschau_pdf(r, json.loads(r["daten_json"]))
                        finally:
                            con.rollback()
                        return Response(inhalt, mimetype="application/pdf",
                                        headers={"Content-Disposition": f'inline; filename="Vorschau_{nummer.replace("/", "-")}.pdf"',
                                                 "Cache-Control": "no-store"})
                    con.commit()
                    flash(f"Rechnung {nummer} wurde angelegt.", "ok")
                    _pdf_ablegen(con, rid)
                    return redirect(url_for("rechnung_anzeigen", rid=rid, neu=1))
                except ValueError as e:
                    fehler = str(e)
            if vorschau_modus:
                return Response(fehler, status=422, mimetype="text/plain")
            flash(fehler, "fehler")
    if not formular["positionen"]:
        formular["positionen"] = [{"text": "", "menge": "1", "einheit": "", "preis": "", "satz": "19"}]
    return render_template("rechnung_form.html", f=formular, kunden=kunden_liste, naechste=vorschau,
                           vorschlaege=vorschl, ziele=e_ziele, vorlagen=e_positionen, nummern_fixiert=nummern_fixiert)


def _leistungstext(f):
    """Leistungsdatum als Text für Rechnung und ZUGFeRD: '15.11.2026' oder '14.11.2026 - 16.11.2026'."""
    def de(iso):
        try:
            return date.fromisoformat(iso).strftime("%d.%m.%Y")
        except (TypeError, ValueError):
            return ""
    if f.get("leistung_gleich"):
        return de(f.get("datum"))
    von, bis = de(f.get("leistung_von")), de(f.get("leistung_bis"))
    if von and bis and bis != von:
        return f"{von} - {bis}" if f["leistung_bis"] > f["leistung_von"] else ""
    return von


def _pdf_ablegen(con, rid):
    r = con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()
    try:
        pfad, hinweis = pdf_rechnung.ablegen(r, json.loads(r["daten_json"]), einstellungen.ablage(con))
    except Exception as e:  # Rechnung bleibt gültig, PDF kann erneut erzeugt werden
        flash(f"PDF konnte nicht erzeugt werden: {e}", "fehler")
        return
    con.execute("UPDATE rechnungen SET pdf_pfad=? WHERE id=?", (pfad, rid))
    flash(f"PDF mit ZUGFeRD gespeichert: {pfad}", "ok")
    if hinweis:
        flash(hinweis, "fehler")


@app.route("/rechnungen/<int:rid>/pdf")
def rechnung_pdf(rid):
    with db.db() as con:
        r = con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()
    if not r:
        abort(404)
    d = json.loads(r["daten_json"])
    inhalt = pdf_rechnung.zugferd_pdf(r, d)
    name = pdf_rechnung.dateiname(r, d)
    return Response(inhalt, mimetype="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"'})


@app.route("/rechnungen/<int:rid>/ablegen", methods=["POST"])
def rechnung_ablegen(rid):
    with db.db() as con:
        _pdf_ablegen(con, rid)
    return redirect(url_for("rechnung_anzeigen", rid=rid))


@app.route("/rechnungen/<int:rid>")
def rechnung_anzeigen(rid):
    with db.db() as con:
        r = con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()
    if not r:
        abort(404)
    d = json.loads(r["daten_json"])
    with db.db() as con:
        bezug = con.execute("SELECT id, nummer FROM rechnungen WHERE id=?", (r["bezug_id"],)).fetchone() \
            if r["bezug_id"] else None
        gutschriften = con.execute("SELECT id, nummer, art FROM rechnungen WHERE bezug_id=? ORDER BY id",
                                   (rid,)).fetchall()
    return render_template("rechnung_ansicht.html", r=r, d=d, anschrift=pdf_rechnung.anschrift(d["kunde"]),
                           titel=pdf_rechnung.TITEL.get(r["art"], "Rechnung"), bezug=bezug, gutschriften=gutschriften,
                           schluss=pdf_rechnung.schlusstexte(r, d))


# ---------- Einstellungen ----------

FIRMA_FELDER = [("name", "Firmenname *"), ("kurz", "Kurzname (Absenderzeile)"), ("strasse", "Straße und Hausnummer *"),
                ("plz", "PLZ *"), ("ort", "Ort *"), ("land", "Land (ISO, z. B. DE) *"), ("email", "E-Mail *"),
                ("telefon", "Telefon *"), ("fax", "Fax"), ("gf_bezeichnung", "Bezeichnung (z. B. Geschäftsführerin)"),
                ("geschaeftsfuehrer", "Geschäftsführer/in (Name)"),
                ("ust_id", "USt-IdNr."), ("steuernummer", "Steuernummer"), ("finanzamt", "Finanzamt"),
                ("hrb", "Handelsregister-Nr. (z. B. HRB 4507)"), ("amtsgericht", "Registergericht"),
                ("bank", "Bank"), ("iban", "IBAN *"), ("bic", "BIC")]
PFLICHT = ["name", "strasse", "plz", "ort", "land", "email", "telefon", "iban"]


def iban_gueltig(iban):
    i = iban.replace(" ", "").upper()
    if len(i) < 15 or not i[:2].isalpha() or not i[2:].isalnum():
        return False
    zahl = "".join(str(int(ch, 36)) for ch in i[4:] + i[:4])
    return int(zahl) % 97 == 1


@app.route("/logo")
def logo():
    datei = einstellungen.logo_web()
    if not datei:
        abort(404)
    return send_file(datei, max_age=0)


@app.route("/einstellungen", methods=["GET", "POST"])
def einstellungen_seite():
    with db.db() as con:
        if request.method == "POST":
            bereich = request.form.get("bereich")
            f = request.form
            try:
                if bereich == "firma":
                    firma = einstellungen.firma(con)
                    for k, _ in FIRMA_FELDER:
                        firma[k] = f.get(k, "").strip()
                    firma["land"] = firma["land"].upper() or "DE"
                    firma["iban"] = firma["iban"].replace(" ", "").upper()
                    fehlend = [lbl.rstrip(" *") for k, lbl in FIRMA_FELDER if k in PFLICHT and not firma[k]]
                    if not firma["ust_id"] and not firma["steuernummer"]:
                        fehlend.append("USt-IdNr. oder Steuernummer")
                    if fehlend:
                        raise ValueError("Für die E-Rechnung fehlen: " + ", ".join(fehlend))
                    if not iban_gueltig(firma["iban"]):
                        raise ValueError("Die IBAN ist ungültig (Prüfziffer stimmt nicht).")
                    einstellungen.schreiben(con, "firma", firma)
                elif bereich == "vorlage":
                    firma = einstellungen.firma(con)
                    firma["slogan_zeilen"] = [z.strip() for z in f.get("slogan", "").splitlines() if z.strip()]
                    firma["slogan"] = " ".join(firma["slogan_zeilen"])
                    einstellungen.schreiben(con, "firma", firma)
                    vorlage = {k: f.get(k, "").strip() for k in einstellungen.STANDARD["vorlage"]}
                    einstellungen.schreiben(con, "vorlage", vorlage)
                    einstellungen.schreiben(con, "ablage", f.get("ablage", "").strip())
                    if f.get("logo_entfernen"):
                        einstellungen.logo_entfernen()
                    logo_datei = request.files.get("logo")
                    if logo_datei and logo_datei.filename:
                        try:
                            einstellungen.logo_speichern(logo_datei.read())
                        except Exception:
                            raise ValueError("Das Logo konnte nicht gelesen werden (bitte PNG oder JPG).")
                elif bereich == "nummern":
                    n = einstellungen.lesen(con, "nummern")
                    if n["fixiert"]:
                        raise ValueError("Die erste Rechnungsnummer ist bereits festgeschrieben und kann nicht mehr geändert werden.")
                    jahr, erste = int(f.get("jahr")), int(f.get("erste"))
                    if not (2000 <= jahr <= 2100) or erste < 1:
                        raise ValueError("Bitte ein gültiges Jahr und eine Nummer ab 1 angeben.")
                    if con.execute("SELECT 1 FROM rechnungen").fetchone():
                        raise ValueError("Es gibt bereits Rechnungen – der Nummernkreis ist damit festgelegt.")
                    con.execute("DELETE FROM nummernkreis")
                    con.execute("INSERT INTO nummernkreis(jahr, letzte) VALUES (?, ?)", (jahr, erste - 1))
                    einstellungen.schreiben(con, "nummern", {"fixiert": True, "jahr": jahr, "erste": erste,
                                                             "am": date.today().isoformat()})
                    if not einstellungen.lesen(con, "abgeschlossen_bis"):
                        einstellungen.schreiben(con, "abgeschlossen_bis", jahr - 1)
                elif bereich == "jahreswechsel":
                    offen = einstellungen.offenes_jahr(con)
                    if not offen:
                        raise ValueError("Bitte zuerst die erste Rechnungsnummer festschreiben.")
                    if f.get("bestaetigung", "").strip() != str(offen + 1):
                        raise ValueError(f"Jahreswechsel nicht ausgeführt: Zur Bestätigung muss {offen + 1} eingegeben werden.")
                    einstellungen.schreiben(con, "abgeschlossen_bis", offen)
                elif bereich == "zahlung":
                    ziele = sorted({int(x) for x in re.split(r"[,; ]+", f.get("zahlungsziele", "")) if x.strip().isdigit()})
                    standard = int(f.get("zahlungsziel_standard") or 0)
                    if not ziele:
                        raise ValueError("Bitte mindestens ein Zahlungsziel (Tage) angeben.")
                    if standard not in ziele:
                        ziele = sorted(set(ziele) | {standard})
                    einstellungen.schreiben(con, "zahlungsziele", ziele)
                    einstellungen.schreiben(con, "zahlungsziel_standard", standard)
                elif bereich == "vorschlaege":
                    einstellungen.schreiben(con, "vorschlaege", {
                        "betreff1": [z.strip() for z in f.get("betreff1", "").splitlines() if z.strip()],
                        "betreff2": [z.strip() for z in f.get("betreff2", "").splitlines() if z.strip()],
                        "text": f.get("text", "").strip()})
                elif bereich == "positionen":
                    liste = []
                    for text, einheit, preis, satz in zip(f.getlist("v_text"), f.getlist("v_einheit"),
                                                          f.getlist("v_preis"), f.getlist("v_satz")):
                        if not text.strip():
                            continue
                        liste.append({"text": text.strip(), "einheit": einheit.strip(),
                                      "preis": str(rechnung.geld(rechnung.zahl(preis))), "satz": satz})
                    einstellungen.schreiben(con, "positionen", liste)
                con.commit()
                flash("Einstellungen gespeichert." if bereich != "jahreswechsel" else
                      f"Jahreswechsel durchgeführt: Rechnungen werden ab jetzt im Jahr {einstellungen.offenes_jahr(con)} nummeriert.", "ok")
            except ValueError as e:
                con.rollback()
                flash(str(e), "fehler")
            return redirect(url_for("einstellungen_seite") + "#" + (bereich or ""))
        e = einstellungen.alle(con)
        e["firma"] = einstellungen.firma(con)
        offen = einstellungen.offenes_jahr(con)
        anzahl_rechnungen = con.execute("SELECT COUNT(*) FROM rechnungen").fetchone()[0]
        vorschau = rechnung.naechste_nummer_vorschau(con)
    return render_template("einstellungen.html", e=e, felder=FIRMA_FELDER, pflicht=PFLICHT, offen=offen,
                           heute=date.today(), anzahl_rechnungen=anzahl_rechnungen, vorschau=vorschau,
                           standard_ablage=config.standard_ablage(), datenordner=config.datenordner())


@app.route("/api/naechste_nummer")
def api_naechste_nummer():
    try:
        datum = date.fromisoformat(request.args.get("datum", ""))
    except ValueError:
        datum = date.today()
    leistung = _leistungstext({"leistung_gleich": request.args.get("gleich") == "1", "datum": datum.isoformat(),
                               "leistung_von": request.args.get("von", ""), "leistung_bis": request.args.get("bis", "")})
    with db.db() as con:
        return {"nummer": rechnung.naechste_nummer_vorschau(con, datum, leistung)}


# ---------- Storno / Teilgutschrift ----------

@app.route("/korrektur", methods=["GET", "POST"])
def korrektur():
    with db.db() as con:
        kandidaten = []
        for row in con.execute("SELECT r.*, k.firma FROM rechnungen r JOIN kunden k ON k.id=r.kunde_id "
                               "WHERE r.art='rechnung' ORDER BY r.jahr DESC, r.lfd DESC"):
            rest = rechnung.restbetraege(con, row)
            if sum(rest) > 0:
                kandidaten.append(row)
        rid = request.values.get("rechnung", type=int)
        if not rid and request.values.get("auswahl"):
            nr = request.values["auswahl"].split(" ", 1)[0]
            treffer = con.execute("SELECT id FROM rechnungen WHERE nummer=? AND art='rechnung'", (nr,)).fetchone()
            rid = treffer["id"] if treffer else None
            if not treffer:
                flash("Bitte eine Rechnung aus der Liste auswählen.", "fehler")
        original = con.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone() if rid else None
        if original is None:
            return render_template("korrektur.html", kandidaten=kandidaten, original=None)
        d = json.loads(original["daten_json"])
        rest = rechnung.restbetraege(con, original)
        f = {"art": request.values.get("art", "storno"), "datum": request.form.get("datum") or date.today().isoformat(),
             "grund": request.form.get("grund", "")}
        if request.method == "POST":
            auswahl = []
            for i in request.form.getlist("pos"):
                auswahl.append({"pos": i, "menge": request.form.get(f"menge_{i}", ""),
                                "preis": request.form.get(f"preis_{i}", "")})
            try:
                neu_id, nummer = rechnung.korrektur_erstellen(con, original, f["art"], auswahl, f["grund"], f["datum"])
                con.commit()
                flash(f"{pdf_rechnung.TITEL[f['art']]} {nummer} zu Rechnung {original['nummer']} wurde angelegt.", "ok")
                _pdf_ablegen(con, neu_id)
                return redirect(url_for("rechnung_anzeigen", rid=neu_id, neu=1))
            except ValueError as e:
                con.rollback()
                flash(str(e), "fehler")
        zeilen = []
        for i, p in enumerate(d["positionen"]):
            r_netto = rest[i]
            voll = r_netto == rechnung.Decimal(p["netto"])
            zeilen.append({"i": i, "text": p["text"], "einheit": p.get("einheit", ""), "satz": p["satz"],
                           "orig_netto": p["netto"], "rest": str(r_netto),
                           "menge": p["menge"] if voll else "1", "preis": p["preis"] if voll else str(r_netto)})
    return render_template("korrektur.html", kandidaten=kandidaten, original=original, d=d, zeilen=zeilen, f=f,
                           rest_summe=str(sum(rest)))


# ---------- Kunden ----------


@app.route("/kunden")
def kunden():
    q = request.args.get("q", "").strip()
    with db.db() as con:
        liste = db.kunden_suchen(con, q)
    return render_template("kunden.html", kunden=liste, q=q)


@app.route("/api/plz/<plz>")
def api_plz(plz):
    with db.db() as con:
        namen, quelle = plz_suche.orte(con, plz, request.args.get("land", "DE"))
    return {"plz": plz, "orte": namen, "quelle": quelle}


@app.route("/kunden/neu", methods=["GET", "POST"])
def kunde_neu():
    return _kunde_formular(None)


@app.route("/kunden/<int:kunde_id>", methods=["GET", "POST"])
def kunde_bearbeiten(kunde_id):
    return _kunde_formular(kunde_id)


def _kunde_formular(kunde_id):
    with db.db() as con:
        kunde = None
        if kunde_id:
            kunde = con.execute("SELECT * FROM kunden WHERE id=?", (kunde_id,)).fetchone()
            if not kunde:
                abort(404)
        if request.method == "POST":
            daten = request.form.to_dict()
            if not daten.get("firma", "").strip():
                flash("Bitte einen Firmen- bzw. Kundennamen eingeben.", "fehler")
                return render_template("kunde_form.html", kunde=daten, kunde_id=kunde_id)
            nr = daten.get("kundennr", "").strip()
            if nr:
                doppelt = con.execute("SELECT id FROM kunden WHERE kundennr=? AND id IS NOT ?",
                                      (nr, kunde_id)).fetchone()
                if doppelt:
                    flash(f"Kundennummer {nr} ist schon vergeben.", "fehler")
                    return render_template("kunde_form.html", kunde=daten, kunde_id=kunde_id)
            neue_id = db.kunde_speichern(con, daten, kunde_id)
            gespeichert = con.execute("SELECT kundennr, firma FROM kunden WHERE id=?", (neue_id,)).fetchone()
            flash(f"Kunde {gespeichert['kundennr']} – {gespeichert['firma']} gespeichert.", "ok")
            return redirect(url_for("kunden"))
        if kunde is None:
            kunde = {"kundennr": db.naechste_kundennr(con), "land": "DE"}
    return render_template("kunde_form.html", kunde=kunde, kunde_id=kunde_id)


@app.route("/kunden/import", methods=["GET", "POST"])
def kunden_import_seite():
    if request.method == "POST":
        datei = request.files.get("datei")
        if not datei or not datei.filename.lower().endswith((".xlsx", ".xlsm")):
            flash("Bitte eine Excel-Datei (.xlsx) auswählen.", "fehler")
            return redirect(url_for("kunden_import_seite"))
        inhalt = io.BytesIO(datei.read())  # im Speicher lesen, keine Temp-Datei
        try:
            neu, ueb, unbekannt = kunden_import.importieren(inhalt)
        except Exception as e:
            flash(f"Die Datei konnte nicht gelesen werden: {e}", "fehler")
            return redirect(url_for("kunden_import_seite"))
        text = f"{neu} Kunden importiert, {ueb} übersprungen (schon vorhanden)."
        if unbekannt:
            text += " Nicht übernommene Spalten: " + ", ".join(unbekannt)
        flash(text, "ok")
        return redirect(url_for("kunden"))
    return render_template("import.html")


START_HINWEIS = []

# Seiten, die auch ohne (erreichbaren) Datenordner funktionieren
OHNE_DATEN = {"static", "hilfe", "einrichtung", "weitere_firma", "firma_starten", "ordner_waehlen", "beenden", "erneut", "api_aktiv", "api_kennung"}
LETZTE_AKTIVITAET = [time.time()]


@app.before_request
def zustand_pruefen():
    LETZTE_AKTIVITAET[0] = time.time()
    if request.endpoint in OHNE_DATEN:
        return None
    if config.DATENBANK is None:
        return redirect(url_for("einrichtung"))
    if STATUS["art"] in ("speicherort", "gesperrt"):
        return render_template("zustand.html", status=STATUS), 503
    while START_HINWEIS:
        flash(START_HINWEIS.pop(), "ok")
    return None


# ---------- Datenordner, Start und Beenden ----------

def datenordner_oeffnen():
    """Öffnet den eingestellten Datenordner: erreichbar? auf anderem PC geöffnet? Datenbank anlegen/aktualisieren."""
    fehler = db.speicherort_pruefen()
    if fehler:
        STATUS.update(art="speicherort", meldung=fehler)
        return False
    fehler = netzwerk.sperre_belegen(config.datenordner())
    if fehler:
        STATUS.update(art="gesperrt", meldung=fehler)
        return False
    db.init()
    with db.db() as con:
        netzwerk.laufwerke_merken(config.DATENBANK, einstellungen.ablage(con))
    STATUS.update(art="", meldung="")
    print(f"Daten liegen in: {config.DATENBANK}")
    return True


def datenordner_laden():
    """Beim Start: Datenordner aus der Benutzereinstellung lesen (oder Ersteinrichtung anfordern)."""
    ordner = netzwerk.datenordner_aufloesen(config.standort_lesen())
    config.setze_datenordner(ordner)
    if ordner is None:
        STATUS.update(art="einrichtung", meldung="")
        return False
    return datenordner_oeffnen()


def _ordner_bestimmen(eingabe):
    """Aus der Eingabe den eigentlichen Datenordner machen. Liefert (Pfad, vorhandene Datenbank?)."""
    text = (eingabe or "").strip().strip('"').strip()
    if not text:
        raise ValueError("Bitte einen Ordner angeben.")
    p = Path(os.path.expandvars(text)).expanduser()
    if not p.is_absolute():
        raise ValueError("Bitte einen vollständigen Pfad angeben, z. B. C:\\Users\\Name\\Documents\\Rechnungstool-Daten "
                         "oder \\\\Server\\Freigabe\\Rechnungstool-Daten.")
    if (p / config.DB_NAME).is_file():
        return p, True
    if (p / "Rechnungstool-Daten" / config.DB_NAME).is_file():
        return p / "Rechnungstool-Daten", True
    if p.exists() and not p.is_dir():
        raise ValueError(f"{p} ist eine Datei, kein Ordner.")
    # Ein gewählter Ordner mit anderem Inhalt (z. B. „Dokumente“) bekommt einen eigenen Unterordner
    if p.is_dir() and any(p.iterdir()) and p.name.lower() != "rechnungstool-daten":
        p = p / "Rechnungstool-Daten"
    return p, False


def _gleicher_ordner(a, b):
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return str(a).lower() == str(b).lower()


def _im_programmordner(p):
    try:
        Path(p).resolve().relative_to(config.BASIS.parent.resolve())
        return config.BASIS.parent.name.lower().startswith("rechnungstool")
    except (ValueError, OSError):
        return False


@app.route("/einrichtung", methods=["GET", "POST"])
def einrichtung():
    aktuell = config.DATENBANK if config.DATENBANK is not None and config.DATENBANK.exists() else None
    eingabe = request.form.get("ordner") if request.method == "POST" else None
    if request.method == "POST":
        try:
            ziel, vorhanden = _ordner_bestimmen(eingabe)
            belegt = [o for o in config.andere_datenordner() if _gleicher_ordner(o, ziel)]
            if belegt:
                raise ValueError(f"Der Ordner {ziel} gehört schon zu einer anderen Firma auf diesem PC. "
                                 "Jede Firma braucht ihren eigenen Datenordner.")
            if _im_programmordner(ziel):
                raise ValueError("Bitte einen Ordner außerhalb des Programmordners wählen "
                                 "(sonst gehen die Daten bei einer Deinstallation verloren).")
            try:
                ziel.mkdir(parents=True, exist_ok=True)
                probe = ziel / ".schreibtest"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
            except OSError as e:
                raise ValueError(f"In den Ordner {ziel} kann nicht geschrieben werden ({e.strerror or e}).")
            if aktuell and ziel.resolve() == aktuell.parent.resolve():
                flash("Das ist bereits der aktuelle Datenordner.", "ok")
                return redirect(url_for("einstellungen_seite"))
            text = ""
            if vorhanden:
                werte = db.kennzahlen(ziel / config.DB_NAME)
                text = (f"Vorhandene Daten gefunden und geöffnet ({werte[0]} Rechnungen, {werte[1]} Kunden)."
                        if werte else "Vorhandene Datenbank geöffnet.")
            elif aktuell and request.form.get("mitnehmen"):
                db.kopieren(aktuell, ziel / config.DB_NAME)
                for name in ("logo.png", "logo_rgb.png", netzwerk.ZUORDNUNG_NAME):
                    if (aktuell.parent / name).exists():
                        shutil.copy2(aktuell.parent / name, ziel / name)
                text = f"Daten nach {ziel} kopiert. Der alte Ordner {aktuell.parent} bleibt als Sicherung erhalten."
            else:
                text = f"Neuer Datenordner angelegt: {ziel}"
            netzwerk.sperre_freigeben()
            config.setze_datenordner(ziel)
            config.standort_schreiben({"datenordner": str(ziel), "unc": netzwerk.unc_pfad(ziel)})
            if not datenordner_oeffnen():
                return redirect(url_for("rechnungen"))
            flash(text, "ok")
            with db.db() as con:
                offen = einrichtung_offen(con)
            if offen:
                flash("Bitte jetzt unter „Einstellungen“ eintragen: " + ", ".join(offen) + ".", "fehler")
                return redirect(url_for("einstellungen_seite"))
            return redirect(url_for("rechnungen"))
        except ValueError as e:
            flash(str(e), "fehler")
    vorschlag = eingabe or (str(aktuell.parent) if aktuell else str(config.vorschlag_datenordner()))
    return render_template("einrichtung.html", vorschlag=vorschlag, aktuell=aktuell,
                           erst=config.DATENBANK is None, status=STATUS)


@app.route("/ordner_waehlen", methods=["POST"])
def ordner_waehlen():
    """Öffnet unter Windows den Dialog „Ordner auswählen“ und liefert den gewählten Pfad."""
    if os.name != "nt":
        return {"pfad": "", "fehler": "Nur unter Windows verfügbar – bitte den Pfad eintippen."}
    start = (request.get_json(silent=True) or {}).get("start", "")
    skript = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        "$d.Description = 'Ordner für das Rechnungstool auswählen';"
        "$d.ShowNewFolderButton = $true;"
        "if ($env:RT_START -and (Test-Path -LiteralPath $env:RT_START)) { $d.SelectedPath = $env:RT_START };"
        "$f = New-Object System.Windows.Forms.Form -Property @{TopMost = $true; ShowInTaskbar = $false};"
        "$r = $d.ShowDialog($f);"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
        "if ($r -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($d.SelectedPath) }"
    )
    try:
        ergebnis = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", skript],
            capture_output=True, timeout=900, env={**os.environ, "RT_START": start},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return {"pfad": ergebnis.stdout.decode("utf-8", "replace").strip()}
    except Exception as e:
        return {"pfad": "", "fehler": f"Der Auswahldialog konnte nicht geöffnet werden ({e}). Bitte den Pfad eintippen."}


@app.route("/erneut", methods=["POST"])
def erneut():
    if config.DATENBANK is not None:
        datenordner_oeffnen()
    return redirect(url_for("rechnungen"))


# ---------- Weitere Firmen auf diesem PC ----------

def _python_ohne_fenster():
    exe = Path(sys.executable)
    ohne = exe.with_name("pythonw.exe")
    return ohne if ohne.exists() else exe


def _dateiname(name):
    return re.sub(r'[<>:"/\\|?*]+', " ", name).strip()[:60]


def verknuepfung_anlegen(name):
    """Legt auf dem Desktop „Rechnungstool - <Firma>“ an, das diese Firma startet. Liefert den Pfad oder ''."""
    if os.name != "nt":
        return ""
    skript = (
        "$d = [Environment]::GetFolderPath('Desktop');"
        "$l = Join-Path $d ('Rechnungstool - ' + $env:RT_NAME + '.lnk');"
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($l);"
        "$s.TargetPath = $env:RT_PY;"
        "$s.Arguments = '\"' + $env:RT_APP + '\" --firma \"' + $env:RT_FIRMA + '\"';"
        "$s.WorkingDirectory = $env:RT_ORDNER;"
        "$s.IconLocation = $env:RT_ICO + ',0';"
        "$s.Description = 'Rechnungstool für ' + $env:RT_FIRMA;"
        "$s.Save();"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
        "[Console]::Out.Write($l)"
    )
    umgebung = {**os.environ, "RT_NAME": _dateiname(name), "RT_FIRMA": name.replace('"', "'"),
                "RT_PY": str(_python_ohne_fenster()), "RT_APP": str(config.BASIS / "app.py"),
                "RT_ORDNER": str(config.BASIS), "RT_ICO": str(config.BASIS / "static" / "rechnungstool.ico")}
    try:
        ergebnis = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", skript],
                                  capture_output=True, timeout=60, env=umgebung,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return ergebnis.stdout.decode("utf-8", "replace").strip()
    except Exception as e:
        print(f"Verknüpfung für {name} nicht angelegt: {e}")
        return ""


def firma_starten_prozess(name):
    """Startet das Tool für eine Firma als eigenes Programm (öffnet selbst den Browser)."""
    argumente = [str(_python_ohne_fenster()), str(config.BASIS / "app.py")] + (["--firma", name] if name else [])
    subprocess.Popen(argumente, cwd=str(config.BASIS), close_fds=True,
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


@app.route("/weitere_firma", methods=["GET", "POST"])
def weitere_firma():
    if request.method == "POST":
        name = re.sub(r"\s+", " ", request.form.get("name", "")).strip()
        if not config.mandant_kuerzel(name):
            flash("Bitte einen Namen für die Firma eingeben (Buchstaben oder Ziffern).", "fehler")
        elif config.mandant_kuerzel(name) in [m["kuerzel"] for m in config.mandanten_lesen()]:
            flash(f"Eine Firma „{name}“ gibt es auf diesem PC schon. Unten auf „Öffnen“ klicken.", "fehler")
        else:
            config.mandant_merken(name)
            lnk = verknuepfung_anlegen(name)
            if STATUS["desktop"]:
                firma_starten_prozess(name)
            flash(f"Firma „{name}“ angelegt."
                  + (f" Auf dem Desktop liegt jetzt das Symbol „{Path(lnk).stem}“." if lnk else "")
                  + " Sie öffnet sich gleich in einem neuen Browser-Tab und startet mit der Ersteinrichtung "
                    "(eigener Datenordner, eigene Firmendaten, eigene Rechnungsnummern).", "ok")
        return redirect(url_for("weitere_firma"))
    return render_template("weitere_firma.html", firmen=config.mandanten_lesen())


@app.route("/firma_starten", methods=["POST"])
def firma_starten():
    name = request.form.get("name", "")
    if request.form.get("symbol"):
        lnk = verknuepfung_anlegen(name)
        flash(f"Desktop-Symbol „{Path(lnk).stem}“ angelegt." if lnk else "Desktop-Symbol konnte nicht angelegt werden.",
              "ok" if lnk else "fehler")
    elif STATUS["desktop"]:
        firma_starten_prozess(name)
        flash(f"„{name or 'Hauptfirma'}“ wird in einem neuen Browser-Tab geöffnet.", "ok")
    return redirect(url_for("weitere_firma"))


@app.route("/hilfe")
def hilfe():
    if not (config.BASIS / "static" / "anleitung.html").exists():
        abort(404)
    return redirect(url_for("static", filename="anleitung.html"))


@app.route("/api/aktiv", methods=["POST"])
def api_aktiv():
    return "", 204


@app.route("/api/kennung")
def api_kennung():
    return {"programm": "Rechnungstool", "version": config.VERSION, "firma": config.MANDANT}


def _beenden_nach(sekunden):
    def ende():
        time.sleep(sekunden)
        netzwerk.sperre_freigeben()
        os._exit(0)
    threading.Thread(target=ende, daemon=True).start()


@app.route("/beenden", methods=["POST"])
def beenden():
    if STATUS["desktop"]:
        _beenden_nach(1.0)
    return render_template("beendet.html")


def _leerlauf_ueberwachen(minuten):
    """Beendet das Tool nach längerer Zeit ohne geöffnete Seite, damit es andere PCs nicht blockiert."""
    while True:
        time.sleep(60)
        if time.time() - LETZTE_AKTIVITAET[0] > minuten * 60:
            print(f"Seit {minuten} Minuten nicht benutzt – Rechnungstool wird beendet.")
            netzwerk.sperre_freigeben()
            os._exit(0)


def _protokoll_einrichten():
    """Ohne Konsolenfenster (pythonw) gehen Ausgaben und Fehler in eine Protokolldatei."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        config.BENUTZER_ORDNER.mkdir(parents=True, exist_ok=True)
        if config.PROTOKOLL.exists() and config.PROTOKOLL.stat().st_size > 1_000_000:
            os.replace(config.PROTOKOLL, config.PROTOKOLL.with_suffix(".alt.log"))
        datei = open(config.PROTOKOLL, "a", encoding="utf-8", buffering=1)
    except OSError:
        datei = open(os.devnull, "w")
    sys.stdout = sys.stderr = datei
    print(f"\n===== Start {time.strftime('%d.%m.%Y %H:%M:%S')} – Version {config.VERSION} =====")


def _laufende_instanz():
    """Port einer bereits laufenden Rechnungstool-Instanz auf diesem PC, sonst None."""
    import urllib.request
    for port in range(PORT, PORT + 10):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/kennung", timeout=1) as antwort:
                kennung = json.loads(antwort.read().decode("utf-8"))
                if kennung.get("programm") == "Rechnungstool" and (kennung.get("firma") or "") == config.MANDANT:
                    return port
        except Exception:
            continue
    return None


def _freier_port():
    import socket
    for port in range(PORT, PORT + 10):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("Kein freier Port zwischen 5050 und 5059 gefunden.")


def _argumente(argv):
    """--firma "Name": weitere Firma mit eigenem Datenordner; --neue-firma: Seite „Weitere Firma anlegen“ öffnen."""
    firma, seite = "", ""
    i = 0
    while i < len(argv):
        if argv[i] == "--firma" and i + 1 < len(argv):
            firma = argv[i + 1]
            i += 1
        elif argv[i].startswith("--firma="):
            firma = argv[i].split("=", 1)[1]
        elif argv[i] == "--neue-firma":
            seite = "/weitere_firma"
        i += 1
    return firma, seite


def main():
    firma, seite = _argumente(sys.argv[1:])
    config.setze_mandant(firma)
    _protokoll_einrichten()
    port = _laufende_instanz()
    if port:
        # Tool läuft bereits (z. B. zweiter Doppelklick): nur den Browser öffnen
        webbrowser.open(f"http://127.0.0.1:{port}{seite}")
        return
    port = _freier_port()
    STATUS["desktop"] = True
    try:
        datenordner_laden()
    except Exception:
        import traceback
        traceback.print_exc()
        STATUS.update(art="speicherort", meldung="Die Daten konnten nicht geöffnet werden. Details stehen in "
                                                  f"{config.PROTOKOLL}.")
    threading.Thread(target=_leerlauf_ueberwachen, args=(60,), daemon=True).start()
    threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}{seite}")).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
