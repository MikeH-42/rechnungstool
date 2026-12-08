"""ZUGFeRD / Factur-X (Profil EN16931): XML-Aufbau, XSD, Schematron und PDF/A-3 mit eingebettetem XML."""
import io
from decimal import Decimal
from pathlib import Path

import facturx
import pytest
from lxml import etree

import pdf_rechnung
import rechnung
from conftest import TESTFIRMA, daten, rechnung_anlegen

NS = {
    "rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
    "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
    "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
    "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100",
}


def xml_von(r):
    return pdf_rechnung.zugferd_xml(r, daten(r))


def baum(xml):
    return etree.fromstring(xml)


def text(b, pfad):
    treffer = b.xpath(pfad, namespaces=NS)
    assert treffer, f"{pfad} fehlt"
    return treffer[0].text


@pytest.fixture
def original(fixiert, kunde):
    return rechnung_anlegen(fixiert, kunde)


@pytest.fixture
def storno(fixiert, original):
    rid, _ = rechnung.korrektur_erstellen(fixiert, original, "storno", [], "", "2026-12-10")
    fixiert.commit()
    return fixiert.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()


@pytest.fixture
def teilgutschrift(fixiert, original):
    rid, _ = rechnung.korrektur_erstellen(fixiert, original, "korrektur",
                                          [{"pos": "0", "menge": "1", "preis": "200"}], "", "2026-12-10")
    fixiert.commit()
    return fixiert.execute("SELECT * FROM rechnungen WHERE id=?", (rid,)).fetchone()


@pytest.fixture(params=["original", "storno", "teilgutschrift"])
def beleg(request):
    return request.getfixturevalue(request.param)


# ---------------------------------------------------------------- Schema

def test_xml_ist_xsd_gueltig(beleg):
    assert facturx.xml_check_xsd(xml_von(beleg), flavor="factur-x", level="en16931")


def test_profil_ist_en16931(beleg):
    b = baum(xml_von(beleg))
    assert text(b, "//rsm:ExchangedDocumentContext/ram:GuidelineSpecifiedDocumentContextParameter/ram:ID") \
        == "urn:cen.eu:en16931:2017"
    assert facturx.get_level(b) == "en16931"


def _schematron_fehler(xml):
    saxonche = pytest.importorskip("saxonche", reason="saxonche nicht installiert (pip install saxonche)")
    xslt = Path(facturx.__file__).parent / "xsd_and_schematron" / "facturx-en16931" / "FACTUR-X_EN16931.xslt"
    with saxonche.PySaxonProcessor(license=False) as proc:
        x = proc.new_xslt30_processor()
        exe = x.compile_stylesheet(stylesheet_file=str(xslt))
        dok = proc.parse_xml(xml_text=xml.decode("utf-8"))
        svrl = exe.transform_to_string(xdm_node=dok)
    b = etree.fromstring(svrl.encode("utf-8"))
    svrl_ns = {"svrl": "http://purl.oclc.org/dsdl/svrl"}
    fehler = []
    for f in b.xpath("//svrl:failed-assert", namespaces=svrl_ns):
        if (f.get("flag") or "fatal") in ("fatal", "error"):
            fehler.append(f"{f.get('id')}: {' '.join(f.xpath('string(svrl:text)', namespaces=svrl_ns).split())}")
    return fehler


def test_en16931_schematron_ohne_fehler(beleg):
    """Die offiziellen EN16931-Geschäftsregeln (BR-*, BR-CO-*, BR-S-*), wie sie auch der KoSIT-Validator prüft."""
    assert _schematron_fehler(xml_von(beleg)) == []


def test_schematron_pruefung_erkennt_fehler(original):
    """Gegenprobe: eine falsche Gesamtsumme muss die Schematron-Prüfung auslösen (BR-CO-15)."""
    xml = xml_von(original).replace(b"<ram:GrandTotalAmount>", b"<ram:GrandTotalAmount>1", 1)
    fehler = _schematron_fehler(xml)
    assert any("BR-CO-15" in f for f in fehler), fehler


# ---------------------------------------------------------------- Inhalt

def test_rechnung_kopfdaten(original):
    b = baum(xml_von(original))
    assert text(b, "//rsm:ExchangedDocument/ram:ID") == "158/2026"
    assert text(b, "//rsm:ExchangedDocument/ram:TypeCode") == "380"
    assert text(b, "//rsm:ExchangedDocument/ram:IssueDateTime/udt:DateTimeString") == "20261207"
    assert text(b, "//ram:InvoiceCurrencyCode") == "EUR"
    assert text(b, "//ram:SpecifiedTradePaymentTerms/ram:DueDateDateTime/udt:DateTimeString") == "20261217"
    assert text(b, "//ram:PayeePartyCreditorFinancialAccount/ram:IBANID") == TESTFIRMA["iban"]
    assert text(b, "//ram:SpecifiedTradeSettlementPaymentMeans/ram:TypeCode") == "58"
    assert not b.xpath("//ram:InvoiceReferencedDocument", namespaces=NS)


def test_verkaeufer_und_kaeufer(original, kunde):
    b = baum(xml_von(original))
    assert text(b, "//ram:SellerTradeParty/ram:Name") == TESTFIRMA["name"]
    assert text(b, "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID[@schemeID='VA']") == TESTFIRMA["ust_id"]
    assert text(b, "//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID[@schemeID='FC']") == TESTFIRMA["steuernummer"]
    assert text(b, "//ram:SellerTradeParty//ram:TelephoneUniversalCommunication/ram:CompleteNumber") == TESTFIRMA["telefon"]
    assert text(b, "//ram:BuyerTradeParty/ram:Name") == "Arena Recklinghausen GmbH"
    assert text(b, "//ram:BuyerTradeParty/ram:ID") == kunde["kundennr"]
    assert text(b, "//ram:BuyerTradeParty/ram:PostalTradeAddress/ram:PostcodeCode") == "45657"
    assert text(b, "//ram:BuyerTradeParty/ram:PostalTradeAddress/ram:CountryID") == "DE"
    # BT-10: ohne Leitweg-ID die Kundennummer
    assert text(b, "//ram:BuyerReference") == kunde["kundennr"]


def test_leitweg_id_als_kaeuferreferenz(fixiert, kunde):
    fixiert.execute("UPDATE kunden SET leitweg_id='05562-12345-67' WHERE id=?", (kunde["id"],))
    k = fixiert.execute("SELECT * FROM kunden WHERE id=?", (kunde["id"],)).fetchone()
    b = baum(xml_von(rechnung_anlegen(fixiert, k)))
    assert text(b, "//ram:BuyerReference") == "05562-12345-67"


def test_sonderzeichen_werden_maskiert(original):
    """'&' im Firmennamen (TESTFIRMA) darf das XML nicht kaputt machen."""
    b = baum(xml_von(original))
    assert "&" in text(b, "//ram:SellerTradeParty/ram:Name")


def test_summen_stimmen_mit_positionen_ueberein(beleg):
    b = baum(xml_von(beleg))
    d = daten(beleg)
    zeilen = [Decimal(t.text) for t in b.xpath("//ram:SpecifiedTradeSettlementLineMonetarySummation/ram:LineTotalAmount", namespaces=NS)]
    summe = Decimal(text(b, "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:LineTotalAmount"))
    assert sum(zeilen) == summe == Decimal(d["netto"])
    steuer = Decimal(text(b, "//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:TaxTotalAmount"))
    assert steuer == Decimal(d["steuer"])
    gesamt = Decimal(text(b, "//ram:GrandTotalAmount"))
    assert gesamt == summe + steuer == Decimal(d["brutto"])
    assert Decimal(text(b, "//ram:DuePayableAmount")) == gesamt
    # je Steuersatz: Steuer = Basis * Satz, gerundet
    for t in b.xpath("//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", namespaces=NS):
        basis = Decimal(t.findtext("ram:BasisAmount", namespaces=NS))
        satz = Decimal(t.findtext("ram:RateApplicablePercent", namespaces=NS))
        assert Decimal(t.findtext("ram:CalculatedAmount", namespaces=NS)) == rechnung.geld(basis * satz / 100)
    # Positionen: Menge * Preis = Zeilenbetrag
    for li in b.xpath("//ram:IncludedSupplyChainTradeLineItem", namespaces=NS):
        menge = Decimal(li.findtext(".//ram:BilledQuantity", namespaces=NS))
        preis = Decimal(li.findtext(".//ram:NetPriceProductTradePrice/ram:ChargeAmount", namespaces=NS))
        assert rechnung.geld(menge * preis) == Decimal(li.findtext(".//ram:LineTotalAmount", namespaces=NS))


def test_einheiten_codes(original):
    b = baum(xml_von(original))
    codes = [q.get("unitCode") for q in b.xpath("//ram:BilledQuantity", namespaces=NS)]
    assert codes == ["C62", "LS", "H87"]  # leer -> Stück (C62), pauschal -> LS, Stk -> H87


@pytest.mark.parametrize("fixture_name, betreff", [("storno", "Stornorechnung"), ("teilgutschrift", "Rechnungskorrektur")])
def test_storno_und_gutschrift_typ_384_mit_verweis(request, fixture_name, betreff):
    r = request.getfixturevalue(fixture_name)
    b = baum(xml_von(r))
    assert text(b, "//rsm:ExchangedDocument/ram:TypeCode") == "384"
    assert text(b, "//ram:InvoiceReferencedDocument/ram:IssuerAssignedID") == "158/2026"
    assert text(b, "//ram:InvoiceReferencedDocument/ram:FormattedIssueDateTime/qdt:DateTimeString") == "20261207"
    assert Decimal(text(b, "//ram:GrandTotalAmount")) < 0
    assert not b.xpath("//ram:SpecifiedTradeSettlementPaymentMeans", namespaces=NS)  # keine Zahlungsaufforderung
    assert betreff in text(b, "//rsm:ExchangedDocument/ram:IncludedNote[1]/ram:Content")


def test_leistungszeitraum_als_abrechnungszeitraum(fixiert, kunde):
    r = rechnung_anlegen(fixiert, kunde, leistung="14.11.2026 - 16.11.2026")
    b = baum(xml_von(r))
    assert text(b, "//ram:BillingSpecifiedPeriod/ram:StartDateTime/udt:DateTimeString") == "20261114"
    assert text(b, "//ram:BillingSpecifiedPeriod/ram:EndDateTime/udt:DateTimeString") == "20261116"
    assert not b.xpath("//ram:ActualDeliverySupplyChainEvent", namespaces=NS)
    if _saxon_da():
        assert _schematron_fehler(xml_von(r)) == []


def test_einzelnes_leistungsdatum_als_lieferdatum(original):
    b = baum(xml_von(original))
    assert text(b, "//ram:ActualDeliverySupplyChainEvent/ram:OccurrenceDateTime/udt:DateTimeString") == "20261207"


def _saxon_da():
    try:
        import saxonche  # noqa: F401
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------- PDF

def test_pdf_enthaelt_identisches_xml(beleg):
    pdf = pdf_rechnung.zugferd_pdf(beleg, daten(beleg))
    assert pdf.startswith(b"%PDF")
    name, xml = facturx.get_xml_from_pdf(pdf, check_xsd=True)
    assert name == "factur-x.xml"
    assert xml == xml_von(beleg)


def test_pdf_ist_pdfa3_mit_farbprofil(original):
    from pypdf import PdfReader
    pdf = pdf_rechnung.zugferd_pdf(original, daten(original))
    reader = PdfReader(io.BytesIO(pdf))
    root = reader.trailer["/Root"]
    assert "/OutputIntents" in root
    xmp = root["/Metadata"].get_object().get_data().decode("utf-8", "replace")
    assert "<pdfaid:part>3</pdfaid:part>" in xmp or 'pdfaid:part="3"' in xmp
    assert "EN 16931" in xmp or "EN16931" in xmp.upper().replace(" ", "")


def test_ablegen_in_ablageordner(original, temp_daten):
    ziel = temp_daten / "ablage"
    pfad, hinweis = pdf_rechnung.ablegen(original, daten(original), str(ziel))
    assert hinweis == ""
    assert Path(pfad).parent == ziel
    assert Path(pfad).name == "2026-158_Arena-Recklinghausen-GmbH.pdf"
    assert Path(pfad).read_bytes().startswith(b"%PDF")


def test_ablegen_ersatzordner_wenn_ablage_nicht_erreichbar(original, temp_daten):
    blockiert = temp_daten / "keinordner"
    blockiert.write_text("ich bin eine Datei, kein Ordner")
    pfad, hinweis = pdf_rechnung.ablegen(original, daten(original), str(blockiert / "unter"))
    assert "nicht erreichbar" in hinweis
    assert Path(pfad).parent == temp_daten / "ersatz"


@pytest.mark.parametrize("fixture_name, praefix", [("storno", "Storno_"), ("teilgutschrift", "Gutschrift_")])
def test_dateinamen_fuer_korrekturen(request, fixture_name, praefix):
    r = request.getfixturevalue(fixture_name)
    assert pdf_rechnung.dateiname(r, daten(r)) == f"2026-159_{praefix}Arena-Recklinghausen-GmbH.pdf"
