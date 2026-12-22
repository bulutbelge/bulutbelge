"""ABD ve Birleşik Krallık belgeleri için kişisel veri kuralları (TAKIP MB.17).

Türk kuralları `detect.py`'de her zaman çalışır. `Rules.ulkeler` içinde "us" ya da "gb" varsa bu modülün
bulguları da eklenir. Bulgular mevcut veri türlerine düşer; yeni tür açılmaz (masaüstü ve web arayüzündeki
tür listesi değişmesin):

| Değer | Tür |
|---|---|
| ABD SSN, Medicare MBI; İngiltere National Insurance, NHS numarası | `sgk` (sosyal güvenlik / sağlık no) |
| ABD EIN, ITIN; İngiltere UTR, KDV (VAT) numarası | `vkn` (vergi no) |
| Routing (ABA), sort code, hesap numarası | `banka_bilgisi` |
| Şirket numarası (Companies House) | `ticaret_sicil` |
| Telefon, adres, posta kodu, pasaport, sürücü belgesi, plaka, doğum tarihi, kişi adı, her ülkenin IBAN'ı | aynı adlı tür |

Kalıplar yalnızca standart `re` ile yazılır (iOS'ta `regex` paketi yok). Etiket ile değer arasındaki boşluklar
tek bir niceleyiciye düşer (bkz. `ids._SEP`; bitişik `\\s*` dizileri geri izlemeyi büyütüyordu).
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from .validators import iban_valid

ULKELER = ("tr", "us", "gb")

HIGH = "yuksek"
MEDIUM = "orta"

# (tür, başlangıç, bitiş, güven, kaynak)
Bulgu = tuple[str, int, int, str, str]

# Etiketten sonra: "No", "Number", "#", ":" ve boşluklar; en fazla bir satır sonu (form düzeni: etiket üstte).
_SEP = r"[ \t]*(?:(?:no\.?|number|num\.?|nbr\.?|#)[ \t]*)?(?:[:#\-.][ \t]*)?(?:\n[ \t]*)?"


def _etiketli(etiketler: str, deger: str) -> re.Pattern[str]:
    return re.compile(r"(?i)(?<![\w])(?:" + etiketler + r")" + _SEP + r"(" + deger + r")(?![\w])")


def _bul(rx: re.Pattern[str], tur: str, guven: str, kaynak: str, text: str, grup: int = 1) -> Iterator[Bulgu]:
    for m in rx.finditer(text):
        yield tur, m.start(grup), m.end(grup), guven, kaynak


# ---------------------------------------------------------------- ortak (ABD ve İngiltere)

# Ülke kodu → IBAN uzunluğu (SWIFT IBAN kaydı; sık görülenler). Listede olmayan ülke aranmaz.
_IBAN_BOY = {
    "AD": 24, "AE": 23, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BR": 29, "CH": 21, "CY": 28,
    "CZ": 24, "DE": 22, "DK": 18, "EE": 20, "ES": 24, "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23,
    "GL": 18, "GR": 27, "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20,
    "LB": 28, "LI": 21, "LT": 20, "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MT": 31, "NL": 18,
    "NO": 15, "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "TN": 24, "TR": 26, "UA": 29, "VG": 24, "XK": 20,
}
_IBAN_BAS = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2})(\d{2})")


def find_ibans(text: str) -> Iterator[Bulgu]:
    """Her ülkenin IBAN'ı; boşluklu yazım ("GB82 WEST 1234 ..."). Uzunluk ülkeye göre, kontrol hanesi mod 97."""
    for m in _IBAN_BAS.finditer(text):
        boy = _IBAN_BOY.get(m.group(1))
        if boy is None:
            continue
        i, n, son = m.start(), 0, m.start()
        while i < len(text) and n < boy:
            c = text[i]
            if c.isascii() and c.isalnum():
                n, son = n + 1, i + 1
            elif c != " " or (i + 1 < len(text) and text[i + 1] == " "):
                break
            i += 1
        if n != boy or (son < len(text) and text[son].isalnum()):
            continue
        if iban_valid(text[m.start():son]):
            yield "iban", m.start(), son, HIGH, ""


_AYLAR_EN = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?"
    r"|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_TARIH_EN = (
    r"(?:\d{1,2}[./-]\d{1,2}[./-](?:19|20)\d{2}"
    r"|" + _AYLAR_EN + r"\.?[ \t]+\d{1,2}(?:st|nd|rd|th)?,?[ \t]+(?:19|20)\d{2}"
    r"|\d{1,2}(?:st|nd|rd|th)?[ \t]+" + _AYLAR_EN + r"\.?,?[ \t]+(?:19|20)\d{2}"
    r"|(?:19|20)\d{2}-\d{2}-\d{2})"
)
_DOGUM = re.compile(
    r"(?i)(?<![\w])(?:date[ \t]+of[ \t]+birth|birth[ \t]*date|d\.?[ \t]?o\.?[ \t]?b\.?|born(?:[ \t]+on)?)"
    r"[ \t]*(?:[:#\-][ \t]*)?(?:\n[ \t]*)?(" + _TARIH_EN + r")(?!\d)"
)

_PASAPORT = _etiketli(r"passport", r"(?=[A-Z0-9]*\d{6})[A-Z0-9]{6,10}")
_EHLIYET = _etiketli(
    r"driver'?s?[ \t]+licen[cs]e|driving[ \t]+licen[cs]e|licen[cs]e|d\.?l\.?(?=[ \t]*(?:no|number|#|:))",
    r"(?=[A-Z0-9\-]*\d)[A-Z0-9][A-Z0-9\-]{4,19}",
)
_PLAKA_ETIKETLI = _etiketli(
    r"licen[cs]e[ \t]+plate|plate|vehicle[ \t]+reg(?:istration)?(?:[ \t]+mark)?|reg(?:istration)?[ \t]+mark"
    r"|registration|vrm",
    r"(?=[A-Z0-9 \-]*\d)[A-Z0-9]{1,4}[ \-]?[A-Z0-9]{1,4}",
)
_HESAP = _etiketli(
    r"(?:bank[ \t]+)?account(?:[ \t]+number)?|acct\.?|a/c",
    r"\d(?:[ \-]?\d){5,16}",
)
_TELEFON_ETIKET = r"phone|telephone|tel|mobile|cell(?:ular)?|fax|contact[ \t]+number"


def _ortak(text: str) -> Iterator[Bulgu]:
    yield from _bul(_DOGUM, "dogum_tarihi", HIGH, "", text)
    yield from _bul(_PASAPORT, "pasaport", HIGH, "", text)
    yield from _bul(_EHLIYET, "ehliyet", HIGH, "", text)
    yield from _bul(_PLAKA_ETIKETLI, "plaka", HIGH, "", text)
    yield from _bul(_HESAP, "banka_bilgisi", HIGH, "hesap no", text)
    from .adlar_en import find_english_names

    for s, e, guven, kaynak in find_english_names(text):
        yield "kisi_adi", s, e, guven, kaynak


# ---------------------------------------------------------------- ABD

_SSN = re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}([- ])(?!00)\d{2}\1(?!0000)\d{4}(?![\w-])")
_SSN_ETIKETLI = _etiketli(
    r"ssn|ss#|social[ \t]+security(?:[ \t]+(?:no|number|#))?", r"(?!000|666|9\d\d)\d{3}[ \-]?\d{2}[ \-]?\d{4}"
)
_ITIN = re.compile(r"(?<![\w-])9\d{2}([- ])(?:5\d|6[0-5]|7\d|8[0-8]|9[0-2]|9[4-9])\1\d{4}(?![\w-])")
_EIN = _etiketli(
    r"ein|fein|employer[ \t]+identification(?:[ \t]+number)?|federal[ \t]+tax[ \t]+id(?:entification)?"
    r"|tax[ \t]+id(?:entification)?|tin",
    r"\d{2}-?\d{7}",
)
# Medicare Beneficiary Identifier: 11 karakter, belirli konumlarda harf (S, L, O, I, B, Z yok).
_MBI_H = "AC-HJKMNP-RT-Y"
_MBI = re.compile(
    r"(?<![A-Z0-9])[1-9][" + _MBI_H + r"][" + _MBI_H + r"0-9]\d-?[" + _MBI_H + r"][" + _MBI_H + r"0-9]\d-?["
    + _MBI_H + r"]{2}\d{2}(?![A-Z0-9])"
)
_US_TEL = re.compile(
    r"(?<![\w+])(?:\+?1[ .\-]?)?(?:\([2-9]\d{2}\)[ .\-]?|[2-9]\d{2}[ .\-])[2-9]\d{2}[ .\-]\d{4}(?!\d)"
)
_US_TEL_ETIKETLI = _etiketli(_TELEFON_ETIKET, r"(?:\+?1)?[2-9]\d{2}[2-9]\d{6}")
_ROUTING = _etiketli(r"routing(?:[ \t]+transit)?(?:[ \t]+number)?|aba(?:[ \t]+routing)?|rtn", r"\d{9}")

_EYALETLER = (
    "AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK"
    "|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR|GU|VI"
)
_SOKAK_TURU = (
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Place|Pl|Way|Terrace|Ter|Circle|Cir"
    r"|Parkway|Pkwy|Highway|Hwy|Square|Sq|Trail|Trl|Close|Crescent|Cres|Gardens|Gdns|Grove|Hill|Mews|Row|Walk"
    r"|Park|Rise|View|Green|Parade|Loop|Plaza|Alley|Pike|Route|Rte)"
)
# Sokak satırı: "12 Sample Road", "1600 N Example Ave, Apt 4B", "Flat 3, 45 Example Street".
_SOKAK = re.compile(
    r"(?<![\w])(?:(?:Flat|Apartment|Apt|Unit|Suite)[ \t]+[A-Za-z0-9]+,?[ \t]+)?"
    r"\d{1,6}[A-Za-z]?(?:-\d{1,4})?,?(?:[ \t]+(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West)\.?)?"
    r"(?:[ \t]+[A-Z0-9][A-Za-z0-9'.\-]*){1,4}[ \t]+" + _SOKAK_TURU + r"\.?(?![\w])"
    r"(?:[ \t]+(?:N|S|E|W|NE|NW|SE|SW)\.?(?![\w]))?"
    r"(?:,?[ \t]*(?:Apt|Apartment|Suite|Ste|Unit|Fl|Floor|#)\.?[ \t]*#?[A-Za-z0-9\-]+)?"
)
_POSTA_KUTUSU = re.compile(r"(?i)(?<![\w])P\.?[ \t]?O\.?[ \t]?Box[ \t]+\d+")
# "Springfield, IL 62704", "New York NY 10001-1234"
_US_SEHIR_ZIP = re.compile(
    r"(?<![\w])(?:[A-Z][A-Za-z.'\-]*(?:[ \t]+[A-Z][A-Za-z.'\-]*){0,3},?[ \t]+)?(?:" + _EYALETLER + r")[ \t]+"
    r"\d{5}(?:-\d{4})?(?!\d)"
)


def _aba_gecerli(d: str) -> bool:
    if len(d) != 9 or not d.isdigit():
        return False
    t = sum(int(d[i]) * w for i, w in enumerate((3, 7, 1, 3, 7, 1, 3, 7, 1)))
    return t % 10 == 0


def find_us(text: str) -> Iterator[Bulgu]:
    yield from _ortak(text)
    yield from _bul(_SSN, "sgk", HIGH, "SSN", text, 0)
    yield from _bul(_SSN_ETIKETLI, "sgk", HIGH, "SSN", text)
    yield from _bul(_ITIN, "vkn", HIGH, "ITIN", text, 0)
    yield from _bul(_EIN, "vkn", HIGH, "EIN", text)
    yield from _bul(_MBI, "sgk", HIGH, "Medicare", text, 0)
    yield from _bul(_US_TEL, "telefon", HIGH, "", text, 0)
    yield from _bul(_US_TEL_ETIKETLI, "telefon", HIGH, "", text)
    for m in _ROUTING.finditer(text):
        yield "banka_bilgisi", m.start(1), m.end(1), HIGH if _aba_gecerli(m.group(1)) else MEDIUM, "routing"
    yield from _bul(_SOKAK, "adres", MEDIUM, "", text, 0)
    yield from _bul(_POSTA_KUTUSU, "adres", MEDIUM, "", text, 0)
    yield from _bul(_US_SEHIR_ZIP, "adres", HIGH, "", text, 0)


# ---------------------------------------------------------------- Birleşik Krallık

# National Insurance: önek kuralları HMRC'ye göre (D, F, I, Q, U, V ilk harf olamaz; BG, GB, KN, NK, NT, TN, ZZ yok).
_NINO = re.compile(
    r"(?<![A-Za-z0-9])(?!BG|GB|KN|NK|NT|TN|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]"
    r"[ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D](?![A-Za-z0-9])"
)
# Etiketliyse önek kuralı aranmaz ("QQ 12 34 56 C" gibi örnek numaralar da gizlenir).
_NINO_ETIKETLI = _etiketli(
    r"national[ \t]+insurance(?:[ \t]+(?:no|number))?|n\.?i\.?(?=[ \t]*(?:no|number|#|:))|nino",
    r"[A-Z]{2}[ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D]?",
)
_NHS = re.compile(r"(?<![\d\-])(\d{3})([ \-])(\d{3})\2(\d{4})(?![\d\-])")
_NHS_ETIKETLI = _etiketli(r"nhs(?:[ \t]+(?:no|number))?", r"\d{3}[ \-]?\d{3}[ \-]?\d{4}")
_UK_TEL = re.compile(r"(?<![\w+])(?:(?:\+44|0044)[ ]?(?:\(0\)[ ]?)?|0)([1-35789](?:[ \-]?\d){8,9})(?!\d)")
_UK_TEL_ETIKETLI = re.compile(
    r"(?i)(?<![\w])(?:" + _TELEFON_ETIKET + r")" + _SEP + r"((?:\+44|0)[1-35789]\d{8,9})(?!\d)"
)
_SORT_CODE = _etiketli(r"sort[ \t\-]*code|s/c", r"\d{2}[ \-]?\d{2}[ \-]?\d{2}")
_VAT = re.compile(r"(?<![A-Za-z0-9])GB[ ]?(?:\d{3}[ ]?\d{4}[ ]?\d{2}(?:[ ]?\d{3})?|GD\d{3}|HA\d{3})(?![A-Za-z0-9])")
_VAT_ETIKETLI = _etiketli(r"vat(?:[ \t]+reg(?:istration)?)?(?:[ \t]+(?:no|number))?", r"\d{3}[ ]?\d{4}[ ]?\d{2}")
_UTR = _etiketli(r"utr|unique[ \t]+taxpayer[ \t]+reference|tax[ \t]+reference", r"\d{5}[ ]?\d{5}")
_SIRKET_NO = _etiketli(
    r"company[ \t]+(?:registration[ \t]+)?(?:no|number)|registered[ \t]+(?:no|number)|crn",
    r"(?:[A-Z]{2}\d{6}|\d{8})",
)
# DVLA sürücü belgesi: 5 soyadı harfi (9 ile doldurulur), doğum bilgisi, baş harfler, kontrol: 16 karakter.
_UK_EHLIYET = re.compile(r"(?<![A-Z0-9])[A-Z9]{5}\d[0156]\d[0-3]\d\d[A-Z9]{2}\d[A-Z]{2}(?:[ ]?\d{2})?(?![A-Z0-9])")
# Plaka (2001 sonrası): "AB12 CDE".
_UK_PLAKA = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}[ ]?[A-Z]{3}(?![A-Za-z0-9])")
_POSTA_KODU = r"(?:[A-PR-UWYZ][A-HK-Y]?\d[A-Z\d]?[ \t]?\d[ABD-HJLNP-UW-Z]{2}|GIR[ \t]?0AA)"
# "Leeds LS1 4AB", "Manchester, M1 2AB", tek başına posta kodu.
_UK_SEHIR_POSTA = re.compile(
    r"(?<![\w])(?:[A-Z][A-Za-z'\-]+(?:[ \t]+[A-Z][A-Za-z'\-]+){0,2},?[ \t]+)?" + _POSTA_KODU + r"(?![A-Za-z0-9])"
)


def _nhs_gecerli(d: str) -> bool:
    if len(d) != 10 or not d.isdigit():
        return False
    kalan = sum(int(d[i]) * (10 - i) for i in range(9)) % 11
    kontrol = 11 - kalan
    if kontrol == 11:
        kontrol = 0
    return kontrol != 10 and kontrol == int(d[9])


def find_gb(text: str) -> Iterator[Bulgu]:
    yield from _ortak(text)
    yield from _bul(_NINO, "sgk", HIGH, "National Insurance", text, 0)
    yield from _bul(_NINO_ETIKETLI, "sgk", HIGH, "National Insurance", text)
    for m in _NHS.finditer(text):
        if _nhs_gecerli(m.group(1) + m.group(3) + m.group(4)):
            yield "sgk", m.start(), m.end(), HIGH, "NHS"
    for m in _NHS_ETIKETLI.finditer(text):
        yield "sgk", m.start(1), m.end(1), HIGH, "NHS"
    for m in _UK_TEL.finditer(text):
        rakam = sum(c.isdigit() for c in m.group(1))
        ayracli = m.group(0).startswith(("+", "00")) or any(c in " -" for c in m.group(1))
        if rakam in (9, 10) and ayracli:
            yield "telefon", m.start(), m.end(), HIGH, ""
    yield from _bul(_UK_TEL_ETIKETLI, "telefon", HIGH, "", text)
    yield from _bul(_SORT_CODE, "banka_bilgisi", HIGH, "sort code", text)
    yield from _bul(_VAT, "vkn", HIGH, "VAT", text, 0)
    yield from _bul(_VAT_ETIKETLI, "vkn", HIGH, "VAT", text)
    yield from _bul(_UTR, "vkn", HIGH, "UTR", text)
    yield from _bul(_SIRKET_NO, "ticaret_sicil", HIGH, "company number", text)
    yield from _bul(_UK_EHLIYET, "ehliyet", HIGH, "", text, 0)
    yield from _bul(_UK_PLAKA, "plaka", MEDIUM, "", text, 0)
    yield from _bul(_SOKAK, "adres", MEDIUM, "", text, 0)
    yield from _bul(_POSTA_KUTUSU, "adres", MEDIUM, "", text, 0)
    yield from _bul(_UK_SEHIR_POSTA, "adres", HIGH, "", text, 0)


def bul(text: str, ulke: str) -> list[Bulgu]:
    """`ulke` için ek bulgular ("us" ya da "gb"; "tr" için boş: Türk kuralları detect.py'de)."""
    if ulke == "us":
        return list(find_us(text))
    if ulke == "gb":
        return list(find_gb(text))
    return []
