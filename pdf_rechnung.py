"""PDF-Erzeugung im Layout der Word-Vorlage plus eingebettete ZUGFeRD-Daten (Profil EN 16931).

Ablauf: ReportLab erzeugt das sichtbare PDF (Schriften eingebettet), dann wird ein sRGB-Farbprofil
ergänzt (PDF/A-Pflicht) und die Bibliothek factur-x bettet das XML ein und macht daraus PDF/A-3.
"""
import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

import facturx
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, TextStringObject
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, KeepTogether, NextPageTemplate)

import config
import netzwerk
from rechnung import euro, menge_de, leistungszeitraum
import einstellungen

STATIC = config.BASIS / "static"
_fonts_geladen = False


def _fonts():
    global _fonts_geladen
    if not _fonts_geladen:
        pdfmetrics.registerFont(TTFont("Sans", str(STATIC / "fonts" / "LiberationSans-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("Sans-Bold", str(STATIC / "fonts" / "LiberationSans-Bold.ttf")))
        pdfmetrics.registerFont(TTFont("Sans-Italic", str(STATIC / "fonts" / "LiberationSans-Italic.ttf")))
        pdfmetrics.registerFont(TTFont("Serif-BoldItalic", str(STATIC / "fonts" / "LiberationSerif-BoldItalic.ttf")))
        pdfmetrics.registerFontFamily("Sans", normal="Sans", bold="Sans-Bold", italic="Sans-Italic",
                                      boldItalic="Sans-Bold")
        _fonts_geladen = True


def _datum(iso):
    return date.fromisoformat(iso).strftime("%d.%m.%Y")


# ---------------------------------------------------------------- sichtbares PDF

TITEL = {"rechnung": "Rechnung", "storno": "Stornorechnung", "korrektur": "Rechnungskorrektur"}

LINKS, RECHTS, OBEN, UNTEN = 25 * mm, 20 * mm, 20 * mm, 32 * mm
BREITE = A4[0] - LINKS - RECHTS


def _stile():
    s = ParagraphStyle("normal", fontName="Sans", fontSize=10.5, leading=14.5)
    return {
        "normal": s,
        "rechts": ParagraphStyle("rechts", parent=s, alignment=TA_RIGHT),
        "fett": ParagraphStyle("fett", parent=s, fontName="Sans-Bold"),
        "klein": ParagraphStyle("klein", parent=s, fontSize=9.5, leading=12),
        "kleinr": ParagraphStyle("kleinr", parent=s, fontSize=9.5, leading=12, alignment=TA_RIGHT),
        "kleinf": ParagraphStyle("kleinf", parent=s, fontSize=9.5, leading=12, fontName="Sans-Bold"),
        "kleinfr": ParagraphStyle("kleinfr", parent=s, fontSize=9.5, leading=12, fontName="Sans-Bold", alignment=TA_RIGHT),
    }


def _fusszeile(c, firma):
    c.saveState()
    c.setStrokeColor(colors.HexColor("#999999"))
    c.line(LINKS, 26 * mm, A4[0] - RECHTS, 26 * mm)
    c.setFont("Sans", 7)
    c.setFillColor(colors.HexColor("#444444"))
    def mit(label, wert):
        return f"{label}{wert}" if wert else ""
    spalten = [
        [firma.get("name"), mit((firma.get("gf_bezeichnung") or "Geschäftsführung") + ": ", firma.get("geschaeftsfuehrer")), firma.get("strasse"),
         f"{firma.get('plz', '')} {firma.get('ort', '')}".strip(), firma.get("email")],
        [firma.get("bank"), mit("IBAN ", firma.get("iban")), mit("BIC ", firma.get("bic"))],
        [mit("Steuernr.: ", firma.get("steuernummer")), firma.get("finanzamt"),
         ", ".join(x for x in (firma.get("hrb"), firma.get("amtsgericht")) if x), mit("USt-ID: ", firma.get("ust_id"))],
    ]
    spalten = [[z for z in s if z] for s in spalten]
    xs = [LINKS, LINKS + 62 * mm, LINKS + 112 * mm]
    for x, zeilen in zip(xs, spalten):
        y = 22.5 * mm
        for z in zeilen:
            c.drawString(x, y, z)
            y -= 3.3 * mm
    c.restoreState()


def _erste_seite(c, doc):
    d = doc.rechnungsdaten
    firma, k = d["firma"], d["kunde"]
    c.saveState()
    # Logo und Slogan oben rechts
    logo = einstellungen.logo_pdf()
    if logo:
        from reportlab.lib.utils import ImageReader
        bild = ImageReader(str(logo))
        b, h = bild.getSize()
        logo_b = 45 * mm
        logo_h = logo_b * h / b
        if logo_h > 40 * mm:  # sehr hohe Logos begrenzen
            logo_h, logo_b = 40 * mm, 40 * mm * b / h
        c.drawImage(bild, A4[0] - RECHTS - logo_b, A4[1] - 12 * mm - logo_h, width=logo_b, height=logo_h)
    # Slogan oben links wie in der Word-Vorlage (fett-kursiv, 20 pt, zweizeilig)
    c.setFont("Serif-BoldItalic", 20)
    y_slogan = A4[1] - 20 * mm
    for zeile in firma.get("slogan_zeilen") or []:
        c.drawString(LINKS, y_slogan, zeile)
        y_slogan -= 8.5 * mm
    # Absenderzeile und Anschrift (Fensterposition nach DIN 5008, Form B)
    c.setFillColor(colors.black)
    c.setFont("Sans", 7)
    absender = f"{firma.get('kurz') or firma['name']}/ {firma['strasse']}/ {firma['plz']} {firma['ort']}"
    y = A4[1] - 50 * mm
    c.drawString(LINKS, y, absender)
    c.line(LINKS, y - 1, LINKS + pdfmetrics.stringWidth(absender, "Sans", 7), y - 1)
    c.setFont("Sans", 10.5)
    y -= 6 * mm
    for z in _anschrift(k):
        c.drawString(LINKS, y, z)
        y -= 4.8 * mm
    if k.get("email"):
        c.drawString(LINKS, y - 4.8 * mm, f"- per E-Mail: {k['email']} -")
    c.restoreState()
    _fusszeile(c, firma)


def _folgeseite(c, doc):
    _fusszeile(c, doc.rechnungsdaten["firma"])
    c.setFont("Sans", 8)
    c.drawRightString(A4[0] - RECHTS, A4[1] - 12 * mm, f"Rechnung {doc.rechnungsnummer} – Seite {doc.page}")


# Länderkennzeichen für die Anschrift (in der Datenbank steht der ISO-Code, z. B. DE)
LAND_KURZ = {"DE": "D", "AT": "A", "NL": "NL", "BE": "B", "CH": "CH", "FR": "F", "LU": "L", "PL": "PL", "DK": "DK"}


def anschrift(k):
    """Rechnungsanschrift: Firmenname / Vorname Nachname / Straße Hausnummer / Land - PLZ Ort"""
    land = (k.get("land") or "DE").upper()
    zeilen = [k.get("firma", ""),
              f"{k.get('vorname', '')} {k.get('nachname', '')}".strip(),
              k.get("strasse", ""),
              f"{LAND_KURZ.get(land, land)} - {k.get('plz', '')} {k.get('ort', '')}".strip()]
    return [z for z in zeilen if z]


_anschrift = anschrift


def schlusstexte(r, d):
    """Schlusstexte aus der Vorlage (Schnappschuss in der Rechnung, sonst Standard)."""
    v = {**einstellungen.STANDARD["vorlage"], **(d.get("vorlage") or {})}
    if not (d.get("vorlage") or {}).get("unterschrift"):
        v["unterschrift"] = d["firma"].get("geschaeftsfuehrer", "")
    art = d["kopf"].get("art", "rechnung")
    vorlage = v["schluss_rechnung"] if art == "rechnung" else v["schluss_gutschrift"]
    schluss = vorlage.replace("{faellig}", _datum(r["faellig"])).replace("{betrag}", euro(-Decimal(d["brutto"])))
    # Dankessatz: bei der Rechnungserstellung änderbar (im Kopf gespeichert), sonst aus der Vorlage
    dank = d["kopf"]["dank"] if "dank" in d["kopf"] else v["dank"]
    return {"schluss": schluss, "dank": dank, "gruss": v["gruss"], "unterschrift": v["unterschrift"]}


def pdf_erzeugen(r, d):
    _fonts()
    st = _stile()
    k, kopf = d["kunde"], d["kopf"]
    art = kopf.get("art", "rechnung")
    puffer = io.BytesIO()
    doc = BaseDocTemplate(puffer, pagesize=A4, leftMargin=LINKS, rightMargin=RECHTS,
                          topMargin=OBEN, bottomMargin=UNTEN,
                          title=f"{TITEL.get(art, 'Rechnung')} {r['nummer']}", author=d["firma"]["name"],
                          subject=kopf.get("betreff1") or "Rechnung", creator="Rechnungstool",
                          initialFontName="Sans", initialFontSize=10.5)
    doc.rechnungsdaten, doc.rechnungsnummer = d, r["nummer"]
    erste = Frame(LINKS, UNTEN, BREITE, A4[1] - UNTEN - 92 * mm, id="erste", leftPadding=0, rightPadding=0)
    folge = Frame(LINKS, UNTEN, BREITE, A4[1] - UNTEN - OBEN, id="folge", leftPadding=0, rightPadding=0)
    doc.addPageTemplates([PageTemplate("erste", [erste], onPage=_erste_seite),
                          PageTemplate("folge", [folge], onPage=_folgeseite)])

    e = escape
    story = [NextPageTemplate("folge")]
    story += [
              Paragraph(f"{e(d['firma']['ort'])}, {_datum(r['datum'])}", st["rechts"]),
              Spacer(1, 6 * mm)]
    betreff = "<br/>".join(e(x) for x in (kopf.get("betreff1"), kopf.get("betreff2")) if x)
    if betreff:
        story += [Paragraph(betreff, st["fett"]), Spacer(1, 5 * mm)]
    story += [Paragraph(f"{e(kopf['anrede_zeile'])}<br/>{e(kopf.get('text', '')).replace(chr(10), '<br/>')}",
                        st["normal"]),
              Spacer(1, 4 * mm),
              Paragraph(f"<b>{TITEL.get(art, 'Rechnung')} Nr.: {e(r['nummer'])}</b> &nbsp;&nbsp;·&nbsp;&nbsp; Kunden-Nr.: {e(k['kundennr'])}"
                        f" &nbsp;&nbsp;·&nbsp;&nbsp; Leistungsdatum: {e(kopf.get('leistung', ''))}"
                        + (f"<br/>zu Rechnung Nr. {e(kopf['bezug_nummer'])} vom {_datum(kopf['bezug_datum'])}"
                           if kopf.get("bezug_nummer") else ""), st["normal"]),
              Spacer(1, 4 * mm)]

    kopfzeile = [Paragraph(t, st["kleinf"] if i == 0 else st["kleinfr"]) for i, t in
                 enumerate(["Beschreibung", "Menge", "Einzelpreis", "MwSt.", "Netto"])]
    zeilen = [kopfzeile]
    for p in d["positionen"]:
        menge = menge_de(p["menge"])
        zeilen.append([Paragraph(e(p["text"]), st["klein"]),
                       Paragraph(f"{menge} {e(p.get('einheit', ''))}".strip(), st["kleinr"]),
                       Paragraph(f"{euro(p['preis'])} €", st["kleinr"]),
                       Paragraph(f"{p['satz']} %", st["kleinr"]),
                       Paragraph(f"{euro(p['netto'])} €", st["kleinr"])])
    t = Table(zeilen, colWidths=[BREITE - 98 * mm, 22 * mm, 28 * mm, 18 * mm, 30 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), "Sans"),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef1f5")),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5d9df")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(t)

    summen = [[Paragraph("Nettobetrag", st["normal"]), Paragraph(f"{euro(d['netto'])} €", st["rechts"])]]
    for s in d["steuern"]:
        summen.append([Paragraph(f"{s['satz']} % MwSt. auf {euro(s['basis'])} €", st["normal"]),
                       Paragraph(f"{euro(s['steuer'])} €", st["rechts"])])
    summen.append([Paragraph("<b>Gesamtsumme</b>", st["normal"]),
                   Paragraph(f"<b>{euro(d['brutto'])} €</b>", st["rechts"])])
    ts = Table(summen, colWidths=[62 * mm, 30 * mm], hAlign="RIGHT")
    ts.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "Sans"), ("LINEABOVE", (0, -1), (-1, -1), 1.2, colors.black),
                            ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                            ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    story += [Spacer(1, 3 * mm), KeepTogether([ts]), Spacer(1, 8 * mm)]
    t_ = schlusstexte(r, d)
    story.append(KeepTogether([
        Paragraph("<br/>".join(e(x).replace("\n", "<br/>") for x in (t_["schluss"], t_["dank"]) if x), st["normal"]),
        Spacer(1, 6 * mm),
        Paragraph(f"{e(t_['gruss'])}<br/><br/>{e(t_['unterschrift'])}", st["normal"]),
    ]))
    # Startschrift setzen, sonst landet ein nicht eingebettetes Helvetica im PDF (verletzt PDF/A)
    doc.build(story)
    return puffer.getvalue()


# ---------------------------------------------------------------- ZUGFeRD-XML (CII, EN 16931)

EINHEITEN = {"stk": "H87", "stk.": "H87", "stück": "H87", "std": "HUR", "std.": "HUR", "stunde": "HUR",
             "stunden": "HUR", "h": "HUR", "tag": "DAY", "tage": "DAY", "m": "MTR", "lfm": "MTR",
             "m²": "MTK", "qm": "MTK", "km": "KMT", "kg": "KGM", "l": "LTR", "pausch.": "LS",
             "pauschal": "LS", "psch.": "LS", "monat": "MON", "woche": "WEE"}

def _d102(d):
    return f'<udt:DateTimeString format="102">{d.strftime("%Y%m%d")}</udt:DateTimeString>'


def _betrag(w):
    return f"{Decimal(w):.2f}"


def zugferd_xml(r, d):
    e = escape
    f, k, kopf = d["firma"], d["kunde"], d["kopf"]
    datum = date.fromisoformat(r["datum"])
    faellig = date.fromisoformat(r["faellig"])
    x = []
    a = x.append
    a('<?xml version="1.0" encoding="UTF-8"?>')
    a('<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" '
      'xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" '
      'xmlns:qdt="urn:un:unece:uncefact:data:standard:QualifiedDataType:100" '
      'xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">')
    a('<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter>'
      '<ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter>'
      '</rsm:ExchangedDocumentContext>')
    art = kopf.get("art", "rechnung")
    gutschrift = art != "rechnung"
    # 380 = Rechnung, 384 = korrigierte Rechnung (Storno/Teilgutschrift mit negativen Beträgen)
    a(f'<rsm:ExchangedDocument><ram:ID>{e(r["nummer"])}</ram:ID><ram:TypeCode>{384 if gutschrift else 380}</ram:TypeCode>'
      f'<ram:IssueDateTime>{_d102(datum)}</ram:IssueDateTime>')
    betreff = " – ".join(v for v in (kopf.get("betreff1"), kopf.get("betreff2")) if v)
    if betreff:
        a(f'<ram:IncludedNote><ram:Content>{e(betreff)}</ram:Content></ram:IncludedNote>')
    a(f'<ram:IncludedNote><ram:Content>Leistungsdatum: {e(kopf.get("leistung", ""))}</ram:Content></ram:IncludedNote>')
    reg = [f.get("name") or ""]
    if f.get("geschaeftsfuehrer"):
        reg.append(f'{f.get("gf_bezeichnung") or "Geschäftsführung"}: {f["geschaeftsfuehrer"]}')
    reg += [x for x in (f.get("hrb"), f.get("amtsgericht")) if x]
    a(f'<ram:IncludedNote><ram:Content>{e(", ".join(reg))}</ram:Content><ram:SubjectCode>REG</ram:SubjectCode></ram:IncludedNote>')
    a('</rsm:ExchangedDocument>')
    a('<rsm:SupplyChainTradeTransaction>')
    for i, p in enumerate(d["positionen"], 1):
        einheit = EINHEITEN.get((p.get("einheit") or "").strip().lower(), "C62")
        a('<ram:IncludedSupplyChainTradeLineItem>'
          f'<ram:AssociatedDocumentLineDocument><ram:LineID>{i}</ram:LineID></ram:AssociatedDocumentLineDocument>'
          f'<ram:SpecifiedTradeProduct><ram:Name>{e(p["text"])}</ram:Name></ram:SpecifiedTradeProduct>'
          '<ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice>'
          f'<ram:ChargeAmount>{_betrag(p["preis"])}</ram:ChargeAmount></ram:NetPriceProductTradePrice>'
          '</ram:SpecifiedLineTradeAgreement>'
          f'<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="{einheit}">{Decimal(p["menge"]):f}'
          '</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>'
          '<ram:SpecifiedLineTradeSettlement><ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode>'
          f'<ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>{p["satz"]}</ram:RateApplicablePercent>'
          '</ram:ApplicableTradeTax><ram:SpecifiedTradeSettlementLineMonetarySummation>'
          f'<ram:LineTotalAmount>{_betrag(p["netto"])}</ram:LineTotalAmount>'
          '</ram:SpecifiedTradeSettlementLineMonetarySummation></ram:SpecifiedLineTradeSettlement>'
          '</ram:IncludedSupplyChainTradeLineItem>')

    # Vereinbarung: Verkäufer und Käufer
    a('<ram:ApplicableHeaderTradeAgreement>')
    # BT-10 Käuferreferenz: Leitweg-ID bei Behörden, sonst die Kundennummer (Pflicht nach XRechnung BR-DE-15)
    a(f'<ram:BuyerReference>{e(k.get("leitweg_id") or k["kundennr"])}</ram:BuyerReference>')
    telefon = f.get("telefon", "")
    a(f'<ram:SellerTradeParty><ram:Name>{e(f["name"])}</ram:Name>'
      + (f'<ram:SpecifiedLegalOrganization><ram:ID>{e(f["hrb"])}</ram:ID></ram:SpecifiedLegalOrganization>'
         if f.get("hrb") else '') +
      f'<ram:DefinedTradeContact><ram:PersonName>{e(f.get("geschaeftsfuehrer") or f["name"])}</ram:PersonName>'
      + (f'<ram:TelephoneUniversalCommunication><ram:CompleteNumber>{e(telefon)}</ram:CompleteNumber>'
         '</ram:TelephoneUniversalCommunication>' if telefon else '') +
      f'<ram:EmailURIUniversalCommunication><ram:URIID>{e(f["email"])}</ram:URIID></ram:EmailURIUniversalCommunication>'
      '</ram:DefinedTradeContact>'
      f'<ram:PostalTradeAddress><ram:PostcodeCode>{e(f["plz"])}</ram:PostcodeCode>'
      f'<ram:LineOne>{e(f["strasse"])}</ram:LineOne><ram:CityName>{e(f["ort"])}</ram:CityName>'
      f'<ram:CountryID>{f["land"]}</ram:CountryID></ram:PostalTradeAddress>'
      f'<ram:URIUniversalCommunication><ram:URIID schemeID="EM">{e(f["email"])}</ram:URIID></ram:URIUniversalCommunication>'
      f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{e(f["ust_id"])}</ram:ID></ram:SpecifiedTaxRegistration>'
      f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="FC">{e(f["steuernummer"])}</ram:ID></ram:SpecifiedTaxRegistration>'
      '</ram:SellerTradeParty>')
    a(f'<ram:BuyerTradeParty><ram:ID>{e(k["kundennr"])}</ram:ID><ram:Name>{e(k["firma"])}</ram:Name>')
    person = f"{k.get('vorname', '')} {k.get('nachname', '')}".strip()
    if person:
        a(f'<ram:DefinedTradeContact><ram:PersonName>{e(person)}</ram:PersonName></ram:DefinedTradeContact>')
    a('<ram:PostalTradeAddress>')
    if k.get("plz"):
        a(f'<ram:PostcodeCode>{e(k["plz"])}</ram:PostcodeCode>')
    if k.get("strasse"):
        a(f'<ram:LineOne>{e(k["strasse"])}</ram:LineOne>')
    if k.get("ort"):
        a(f'<ram:CityName>{e(k["ort"])}</ram:CityName>')
    a(f'<ram:CountryID>{e((k.get("land") or "DE").upper())}</ram:CountryID></ram:PostalTradeAddress>')
    if k.get("email"):
        a(f'<ram:URIUniversalCommunication><ram:URIID schemeID="EM">{e(k["email"])}</ram:URIID></ram:URIUniversalCommunication>')
    if k.get("ust_id"):
        a(f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{e(k["ust_id"])}</ram:ID></ram:SpecifiedTaxRegistration>')
    a('</ram:BuyerTradeParty></ram:ApplicableHeaderTradeAgreement>')

    # Lieferung
    zeitraum = leistungszeitraum(kopf.get("leistung"))
    a('<ram:ApplicableHeaderTradeDelivery>')
    if zeitraum and zeitraum[0] == zeitraum[1]:
        a(f'<ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>{_d102(zeitraum[0])}'
          '</ram:OccurrenceDateTime></ram:ActualDeliverySupplyChainEvent>')
    a('</ram:ApplicableHeaderTradeDelivery>')

    # Abrechnung
    a('<ram:ApplicableHeaderTradeSettlement>'
      f'<ram:PaymentReference>Rechnung {e(r["nummer"])}</ram:PaymentReference>'
      '<ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>')
    if not gutschrift:
        a('<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>'
          f'<ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{f["iban"]}</ram:IBANID>'
          f'<ram:AccountName>{e(f["name"])}</ram:AccountName></ram:PayeePartyCreditorFinancialAccount>'
          f'<ram:PayeeSpecifiedCreditorFinancialInstitution><ram:BICID>{f["bic"]}</ram:BICID>'
          '</ram:PayeeSpecifiedCreditorFinancialInstitution></ram:SpecifiedTradeSettlementPaymentMeans>')
    for s in d["steuern"]:
        a(f'<ram:ApplicableTradeTax><ram:CalculatedAmount>{_betrag(s["steuer"])}</ram:CalculatedAmount>'
          f'<ram:TypeCode>VAT</ram:TypeCode><ram:BasisAmount>{_betrag(s["basis"])}</ram:BasisAmount>'
          f'<ram:CategoryCode>S</ram:CategoryCode><ram:RateApplicablePercent>{s["satz"]}</ram:RateApplicablePercent>'
          '</ram:ApplicableTradeTax>')
    if zeitraum and zeitraum[0] != zeitraum[1]:
        a(f'<ram:BillingSpecifiedPeriod><ram:StartDateTime>{_d102(zeitraum[0])}</ram:StartDateTime>'
          f'<ram:EndDateTime>{_d102(zeitraum[1])}</ram:EndDateTime></ram:BillingSpecifiedPeriod>')
    if gutschrift:
        a('<ram:SpecifiedTradePaymentTerms><ram:Description>Gutschrift: Der Betrag wird erstattet bzw. mit offenen '
          'Forderungen verrechnet.</ram:Description></ram:SpecifiedTradePaymentTerms>')
    else:
        a(f'<ram:SpecifiedTradePaymentTerms><ram:Description>Zahlbar ohne Abzug bis {faellig.strftime("%d.%m.%Y")}'
          f'</ram:Description><ram:DueDateDateTime>{_d102(faellig)}</ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>')
    a('<ram:SpecifiedTradeSettlementHeaderMonetarySummation>'
      f'<ram:LineTotalAmount>{_betrag(d["netto"])}</ram:LineTotalAmount>'
      f'<ram:TaxBasisTotalAmount>{_betrag(d["netto"])}</ram:TaxBasisTotalAmount>'
      f'<ram:TaxTotalAmount currencyID="EUR">{_betrag(d["steuer"])}</ram:TaxTotalAmount>'
      f'<ram:GrandTotalAmount>{_betrag(d["brutto"])}</ram:GrandTotalAmount>'
      f'<ram:DuePayableAmount>{_betrag(d["brutto"])}</ram:DuePayableAmount>'
      '</ram:SpecifiedTradeSettlementHeaderMonetarySummation>')
    if kopf.get("bezug_nummer"):  # BT-25/26: Verweis auf die Ursprungsrechnung
        a(f'<ram:InvoiceReferencedDocument><ram:IssuerAssignedID>{e(kopf["bezug_nummer"])}</ram:IssuerAssignedID>'
          f'<ram:FormattedIssueDateTime><qdt:DateTimeString format="102">'
          f'{date.fromisoformat(kopf["bezug_datum"]).strftime("%Y%m%d")}</qdt:DateTimeString>'
          '</ram:FormattedIssueDateTime></ram:InvoiceReferencedDocument>')
    a('</ram:ApplicableHeaderTradeSettlement></rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>')
    return "".join(x).encode("utf-8")


# ---------------------------------------------------------------- Zusammenbau

def _farbprofil_ergaenzen(pdf_bytes):
    """Fügt das sRGB-OutputIntent hinzu, das PDF/A verlangt."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_bytes)))
    # ReportLab trägt immer Helvetica (nicht eingebettet) in die Seitenressourcen ein.
    # Ungenutzt ist es für PDF/A trotzdem ein Fehler, also entfernen.
    for seite in writer.pages:
        fonts = seite.get("/Resources", {}).get("/Font")
        if not fonts:
            continue
        fonts = fonts.get_object()
        inhalt = seite.get_contents().get_data()
        for name in list(fonts.keys()):
            schrift = fonts[name].get_object()
            if "/FontFile2" in str(schrift.get("/FontDescriptor", {})) or "/FontDescriptor" in schrift:
                continue
            if (name.encode() + b" ") not in inhalt:
                del fonts[name]
    icc = DecodedStreamObject()
    icc.set_data((STATIC / "sRGB.icc").read_bytes())
    icc[NameObject("/N")] = NumberObject(3)
    icc_ref = writer._add_object(icc)
    intent = DictionaryObject({
        NameObject("/Type"): NameObject("/OutputIntent"),
        NameObject("/S"): NameObject("/GTS_PDFA1"),
        NameObject("/OutputConditionIdentifier"): TextStringObject("sRGB"),
        NameObject("/Info"): TextStringObject("sRGB IEC61966-2.1"),
        NameObject("/DestOutputProfile"): icc_ref,
    })
    writer._root_object[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(intent)])
    aus = io.BytesIO()
    writer.write(aus)
    return aus.getvalue()


def vorschau_pdf(r, d):
    """PDF zur Ansicht vor dem Anlegen, mit Aufdruck VORSCHAU (ohne ZUGFeRD, ist keine gültige Rechnung)."""
    from reportlab.pdfgen import canvas as rl_canvas
    grund = pdf_erzeugen(r, d)          # registriert auch die Schriften
    stempel_puffer = io.BytesIO()
    c = rl_canvas.Canvas(stempel_puffer, pagesize=A4)
    c.saveState()
    c.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.18))
    c.setFont("Sans-Bold", 110)
    c.translate(A4[0] / 2, A4[1] / 2)
    c.rotate(50)
    c.drawCentredString(0, -30, "VORSCHAU")
    c.setFont("Sans-Bold", 18)
    c.drawCentredString(0, -75, "noch nicht angelegt – keine gültige Rechnung")
    c.restoreState()
    c.save()
    stempel = PdfReader(io.BytesIO(stempel_puffer.getvalue())).pages[0]
    schreiber = PdfWriter(clone_from=io.BytesIO(grund))
    for seite in schreiber.pages:
        seite.merge_page(stempel)
    schreiber.add_metadata({"/Title": f"VORSCHAU {TITEL.get(d['kopf'].get('art', 'rechnung'), 'Rechnung')} {r['nummer']}"})
    aus = io.BytesIO()
    schreiber.write(aus)
    return aus.getvalue()


def zugferd_pdf(r, d):
    """Liefert die fertige ZUGFeRD-Rechnung (PDF/A-3 mit eingebettetem XML) als Bytes."""
    pdf = _farbprofil_ergaenzen(pdf_erzeugen(r, d))
    xml = zugferd_xml(r, d)
    titel = TITEL.get(d["kopf"].get("art", "rechnung"), "Rechnung")
    meta = {"author": d["firma"]["name"], "keywords": "Rechnung, ZUGFeRD, Factur-X",
            "title": f"{titel} {r['nummer']}", "subject": f"Rechnung {r['nummer']} an {d['kunde']['firma']}"}
    return facturx.generate_from_binary(pdf, xml, flavor="factur-x", level="en16931",
                                        check_xsd=True, pdf_metadata=meta, lang="de-DE")


def dateiname(r, d):
    kunde = re.sub(r"[^\w\-]+", "-", d["kunde"]["firma"], flags=re.UNICODE).strip("-")[:40]
    lfd, jahr = r["nummer"].split("/")
    praefix = {"storno": "Storno_", "korrektur": "Gutschrift_"}.get(d["kopf"].get("art"), "")
    return f"{jahr}-{lfd}_{praefix}{kunde}.pdf"


def ablegen(r, d, ablage=None):
    """Speichert das PDF im Ablageordner. Ist der Ordner nicht erreichbar, im lokalen Ordner 'rechnungen'.
    Gibt (Pfad, Hinweis) zurück."""
    inhalt = zugferd_pdf(r, d)
    name = dateiname(r, d)
    hinweis = ""
    ablage = ablage or config.standard_ablage()
    ziel = Path(netzwerk.pfad(ablage))
    try:
        ziel.mkdir(parents=True, exist_ok=True)
        pfad = ziel / name
        pfad.write_bytes(inhalt)
    except OSError as fehler:
        ersatz = config.ERSATZ_ABLAGE
        ersatz.mkdir(parents=True, exist_ok=True)
        pfad = ersatz / name
        pfad.write_bytes(inhalt)
        hinweis = f"Ablageordner {ablage} nicht erreichbar ({fehler.strerror}), stattdessen lokal gespeichert."
    return str(pfad), hinweis
