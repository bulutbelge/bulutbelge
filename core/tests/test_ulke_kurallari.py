"""ABD ve Birleşik Krallık kuralları (TAKIP MB.17). Bütün değerler sahte; örnek aralıklar (Ofcom 07700 900,
ABD 555-01xx, HMRC örnek NI öneki QQ, örnek IBAN) kullanılır."""

from __future__ import annotations

import pytest

from bulutbelge_core.detect import detect
from bulutbelge_core.rules import Rules, TypeRule


def _kurallar(ulke: str) -> Rules:
    r = Rules.default()
    r.ulkeler = [ulke]
    r.types["banka_bilgisi"] = TypeRule(True, r.types["banka_bilgisi"].method)
    return r


def _bul(metin: str, ulke: str) -> dict[str, str]:
    return {f.value: f.type for f in detect(metin, _kurallar(ulke))}


@pytest.mark.parametrize(
    ("satir", "deger", "tur"),
    [
        ("Name: John Smith", "John Smith", "kisi_adi"),
        ("Date of birth: 14/03/1987", "14/03/1987", "dogum_tarihi"),
        ("Address: 12 Sample Road, Leeds LS1 4AB", "Leeds LS1 4AB", "adres"),
        ("Address: 12 Sample Road, Leeds LS1 4AB", "12 Sample Road", "adres"),
        ("Mobile: 07700 900123", "07700 900123", "telefon"),
        ("Phone: +44 7700 900456", "+44 7700 900456", "telefon"),
        ("Tel 0161 496 0000", "0161 496 0000", "telefon"),
        ("National Insurance number: QQ 12 34 56 C", "QQ 12 34 56 C", "sgk"),
        ("Ref AB 12 34 56 C", "AB 12 34 56 C", "sgk"),
        ("NHS number: 943 476 5919", "943 476 5919", "sgk"),
        ("Passport number: 123456789", "123456789", "pasaport"),
        ("Driving licence number: SMITH801147J99AB", "SMITH801147J99AB", "ehliyet"),
        ("Sort code 12-34-56", "12-34-56", "banka_bilgisi"),
        ("Account number 12345678", "12345678", "banka_bilgisi"),
        ("IBAN: GB82 WEST 1234 5698 7654 32", "GB82 WEST 1234 5698 7654 32", "iban"),
        ("Vehicle registration: AB12 CDE", "AB12 CDE", "plaka"),
        ("UTR: 1234567890", "1234567890", "vkn"),
        ("VAT reg no: GB 123 4567 89", "GB 123 4567 89", "vkn"),
        ("Bill to: Sarah Jones", "Sarah Jones", "kisi_adi"),
        ("Yours sincerely,\nEmily Clarke", "Emily Clarke", "kisi_adi"),
    ],
)
def test_birlesik_krallik(satir: str, deger: str, tur: str) -> None:
    assert _bul(satir, "gb").get(deger) == tur


@pytest.mark.parametrize(
    ("satir", "deger", "tur"),
    [
        ("Patient name: Michael Johnson", "Michael Johnson", "kisi_adi"),
        ("DOB: 03/14/1987", "03/14/1987", "dogum_tarihi"),
        ("Born on March 14, 1987", "March 14, 1987", "dogum_tarihi"),
        ("SSN: 123-45-6789", "123-45-6789", "sgk"),
        ("Address: 1600 Example Ave NW, Apt 4B", "1600 Example Ave NW, Apt 4B", "adres"),
        ("Springfield, IL 62704", "Springfield, IL 62704", "adres"),
        ("Phone: (202) 555-0143", "(202) 555-0143", "telefon"),
        ("Cell: 202-555-0187", "202-555-0187", "telefon"),
        ("Driver's License No: D1234567", "D1234567", "ehliyet"),
        ("Medicare: 1EG4-TE5-MK73", "1EG4-TE5-MK73", "sgk"),
        ("Routing number: 021000021", "021000021", "banka_bilgisi"),
        ("Employer EIN: 12-3456789", "12-3456789", "vkn"),
        ("ITIN: 912-78-1234", "912-78-1234", "vkn"),
        ("Dear Jennifer Lee,", "Jennifer Lee", "kisi_adi"),
    ],
)
def test_abd(satir: str, deger: str, tur: str) -> None:
    assert _bul(satir, "us").get(deger) == tur


@pytest.mark.parametrize("ulke", ["us", "gb"])
def test_sade_metinde_bulgu_yok(ulke: str) -> None:
    metin = "\n".join([
        "The quarterly report shows revenue grew by 12 percent.",
        "Grace Hospital opened a new wing in 2019.",
        "Victoria Road Bridge is closed for maintenance.",
        "Version 2.4.1 released on 12/03/2025.",
        "Bank name: Barclays",
        "Company name: Example Ltd",
    ])
    assert detect(metin, _kurallar(ulke)) == []


def test_iban_kontrol_hanesi_ve_uzunluk() -> None:
    assert _bul("IBAN GB82 WEST 1234 5698 7654 33", "gb") == {}  # kontrol hanesi tutmuyor
    assert _bul("DE89 3704 0044 0532 0130 00", "us") == {"DE89 3704 0044 0532 0130 00": "iban"}


@pytest.mark.parametrize("iban", ["GB82 WEST 1234 5698 7654 32", "DE89 3704 0044 0532 0130 00"])
def test_yabanci_iban_turkiye_kipinde_de(iban: str) -> None:
    """Yabancı IBAN ülke seçiminden bağımsız bulunur; varsayılan (masaüstü, sunucu) kurallarda da."""
    assert {f.value: f.type for f in detect(f"IBAN: {iban}", Rules.default())} == {iban: "iban"}


def test_varsayilan_yalnizca_turkiye() -> None:
    """Masaüstü ve sunucu değişmez: ülke verilmezse ABD/İngiltere kuralları çalışmaz."""
    assert Rules.default().ulkeler == ["tr"]
    assert detect("SSN: 123-45-6789\nPhone: (202) 555-0143", Rules.default()) == []


def test_kurallar_sozlukten_ulke_okur() -> None:
    assert Rules.from_dict({"ulkeler": ["gb", "xx"]}).ulkeler == ["gb"]
    assert Rules.from_dict({"ulkeler": ["xx"]}).ulkeler == ["tr"]
    assert Rules.from_dict({}).ulkeler == ["tr"]
