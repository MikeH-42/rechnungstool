"""Beträge, Zahlenformate und Rundung."""
from decimal import Decimal

import pytest

import rechnung


@pytest.mark.parametrize("text, erwartet", [
    ("1.234,56", "1234.56"), ("1234.56", "1234.56"), ("12,5", "12.5"), ("500", "500"),
    (" 1.000,00 € ", "1000.00"), ("", "0"),
])
def test_zahl_liest_deutsche_und_englische_schreibweise(text, erwartet):
    assert rechnung.zahl(text) == Decimal(erwartet)


def test_zahl_lehnt_unsinn_ab():
    with pytest.raises(ValueError):
        rechnung.zahl("zwölf")


def test_euro_formatierung():
    assert rechnung.euro(Decimal("1234567.891")) == "1.234.567,89"
    assert rechnung.euro(Decimal("-0.5")) == "-0,50"


def test_menge_ohne_exponent():
    assert rechnung.menge_text(Decimal("10")) == "10"
    assert rechnung.menge_text(Decimal("2.50")) == "2.5"
    assert rechnung.menge_de(Decimal("2.5")) == "2,5"


def test_summen_je_steuersatz():
    s = rechnung.berechnen([
        {"text": "A", "menge": "2", "preis": "500,00", "satz": "19"},
        {"text": "B", "menge": "1", "preis": "50", "satz": "19"},
        {"text": "C", "menge": "3", "preis": "12,50", "satz": "7"},
    ])
    assert [p["netto"] for p in s["positionen"]] == ["1000.00", "50.00", "37.50"]
    assert s["steuern"] == [
        {"satz": "19", "basis": "1050.00", "steuer": "199.50"},
        {"satz": "7", "basis": "37.50", "steuer": "2.63"},
    ]
    assert (s["netto"], s["steuer"], s["brutto"]) == ("1087.50", "202.13", "1289.63")


def test_steuer_wird_auf_gruppensumme_gerundet_nicht_je_zeile():
    # 7 x 0,07 € zu 19 %: je Zeile gerundet wären es 7 x 0,01 = 0,07; korrekt ist 0,49 * 19 % = 0,0931 -> 0,09
    s = rechnung.berechnen([{"text": f"P{i}", "menge": "1", "preis": "0,07", "satz": "19"} for i in range(7)])
    assert s["steuer"] == "0.09"


def test_unerlaubter_steuersatz():
    with pytest.raises(ValueError, match="Steuersatz"):
        rechnung.berechnen([{"text": "X", "menge": "1", "preis": "1", "satz": "16"}])


def test_negative_mengen_fuer_gutschriften():
    s = rechnung.berechnen([{"text": "X", "menge": "-2", "preis": "100", "satz": "19"}])
    assert (s["netto"], s["steuer"], s["brutto"]) == ("-200.00", "-38.00", "-238.00")


@pytest.mark.parametrize("text, erwartet", [
    ("15.11.2026", ((2026, 11, 15), (2026, 11, 15))),
    ("14.11.2026 - 16.11.2026", ((2026, 11, 14), (2026, 11, 16))),
    ("30.12.2026 - 02.01.2027", ((2026, 12, 30), (2027, 1, 2))),
    ("16.11.2026 - 14.11.2026", None),
    ("31.02.2026", None),
    ("", None),
])
def test_leistungszeitraum(text, erwartet):
    z = rechnung.leistungszeitraum(text)
    if erwartet is None:
        assert z is None
    else:
        assert ((z[0].year, z[0].month, z[0].day), (z[1].year, z[1].month, z[1].day)) == erwartet
