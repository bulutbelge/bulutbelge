"""JSON belgelerinde yapıya duyarlı tarama yardımcıları ve metin belgelerinde değer yayma.

JSON düz metin gibi taranınca bir bulgu dize tırnağını ya da virgülü aşabiliyor, yerine yazılan değer JSON'u
bozuyordu (28 Kasım CISO denemesi). Burada yalnızca dize değerlerinin içi (kaçış dizilerinde bölünerek) ve
sayılar taranır; anahtarlar ve noktalama hiç taranmaz.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Iterator

# Dize (kaçışlarıyla) ya da sayı; dizeler önce eşleştiği için sayı deseni dize içine girmez.
_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?')
_ESCAPE = re.compile(r"\\(?:u[0-9a-fA-F]{4}|.)")

# Alan adı -> veri türü. Ad, küçük harfe çevrilip tire ve boşluk alt çizgiye dönüştürülerek eşlenir.
ALAN_TURLERI = {
    "first_name": "kisi_adi",
    "firstname": "kisi_adi",
    "last_name": "kisi_adi",
    "lastname": "kisi_adi",
    "surname": "kisi_adi",
    "full_name": "kisi_adi",
    "fullname": "kisi_adi",
    "ad": "kisi_adi",
    "soyad": "kisi_adi",
    "soyadi": "kisi_adi",
    "ad_soyad": "kisi_adi",
    "adi_soyadi": "kisi_adi",
    "email": "eposta",
    "e_mail": "eposta",
    "mail": "eposta",
    "eposta": "eposta",
    "e_posta": "eposta",
    "username": "kullanici_adi",
    "user_name": "kullanici_adi",
    "kullanici_adi": "kullanici_adi",
    "phone": "telefon",
    "phone_number": "telefon",
    "telephone": "telefon",
    "mobile": "telefon",
    "telefon": "telefon",
    "gsm": "telefon",
}


@dataclass
class JsonParca:
    start: int  # değerin içi (tırnaksız)
    end: int
    sayi: bool  # sayı belirteci: maskelenirse tırnaklı dizeye çevrilir
    alan: str | None  # değerin bağlı olduğu alan adı (biliniyorsa)


def gecerli_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


def _onceki_isaret(text: str, i: int) -> tuple[str, int]:
    j = i - 1
    while j >= 0 and text[j] in " \t\r\n":
        j -= 1
    return (text[j], j) if j >= 0 else ("", -1)


def _sonraki_isaret(text: str, i: int) -> str:
    j = i
    while j < len(text) and text[j] in " \t\r\n":
        j += 1
    return text[j] if j < len(text) else ""


def _alan_adi(ham: str) -> str:
    try:
        ad = json.loads(ham)
    except ValueError:
        ad = ham[1:-1]
    return re.sub(r"[\s-]+", "_", str(ad).strip().lower())


def json_parcalari(text: str) -> list[JsonParca]:
    """Anahtar olmayan dize değerleri ve sayılar; alan adı, değer doğrudan `"alan": değer` ya da
    `"alan": [değer, ...]` biçimindeyse doldurulur."""
    out: list[JsonParca] = []
    son_anahtar: str | None = None
    dizi_alani: list[str | None] = []  # açık dizilerin alan adları
    konum = 0
    for m in _TOKEN.finditer(text):
        # Aradaki yapı karakterlerinden açılan/kapanan dizileri izle: `"alan": [` dizisinin alanı "alan"dır.
        for i in range(konum, m.start()):
            c = text[i]
            if c == "[":
                isaret, _ = _onceki_isaret(text, i)
                dizi_alani.append(son_anahtar if isaret == ":" else None)
            elif c == "]" and dizi_alani:
                dizi_alani.pop()
        konum = m.end()
        tok = m.group()
        if tok.startswith('"') and _sonraki_isaret(text, m.end()) == ":":
            son_anahtar = _alan_adi(tok)
            continue
        isaret, _ = _onceki_isaret(text, m.start())
        alan = None
        if isaret == ":":
            alan = son_anahtar
        elif isaret in "[," and dizi_alani:
            alan = dizi_alani[-1]
        if tok.startswith('"'):
            out.append(JsonParca(m.start() + 1, m.end() - 1, False, alan))
        else:
            out.append(JsonParca(m.start(), m.end(), True, alan))
    return out


def alt_parcalar(text: str, start: int, end: int) -> Iterator[tuple[int, int]]:
    """Dize içini kaçış dizilerinde böler (\\n, \\", \\u00e7 ...): algılama kaçış karakterlerini görmez."""
    konum = start
    for m in _ESCAPE.finditer(text, start, end):
        if m.start() > konum:
            yield konum, m.start()
        konum = m.end()
    if konum < end:
        yield konum, end


def json_kacisi(deger: str) -> str:
    return json.dumps(deger, ensure_ascii=False)[1:-1]


def json_yapraklari(veri) -> Iterator[str]:
    """Ayrıştırılmış JSON'daki bütün dize ve sayı değerleri ile anahtarlar."""
    if isinstance(veri, dict):
        for k, v in veri.items():
            yield str(k)
            yield from json_yapraklari(v)
    elif isinstance(veri, list):
        for v in veri:
            yield from json_yapraklari(v)
    elif isinstance(veri, (str, int, float)) and not isinstance(veri, bool):
        yield str(veri)


_SOZCUK = re.compile(r"\w+")


def sozcuk_deseni(deger: str) -> str | None:
    """Değerin sözcüklerini, aralarında en az bir sözcük dışı karakterle ve sözcük sınırıyla arayan desen.

    "Ayşe Yılmaz", "ayşe.yılmaz" ya da "AYŞE  YILMAZ" eşleşir; bir kimliğin ya da başka sözcüğün içindeki
    parça ("3ece9a" içinde "ece") eşleşmez. Sözcüğü olmayan değer için None.
    """
    parcalar = _SOZCUK.findall(deger)
    if not parcalar:
        return None
    return r"(?<!\w)" + r"[\W_]+".join(re.escape(p) for p in parcalar) + r"(?!\w)"


# Soyadı yaymasıyla eklenen bulguların kaynağı. Kaçak denetimine girmez: tek sözcüklük soyad ("Kaya")
# küçük harfli sıradan sözcük olarak da geçer ("kaya zemin") ve denetim harf büyüklüğüne bakmaz; tam ad
# yine denetlenir. Bu bulgular ek koruma katmanıdır.
SOYAD_YAYMA = "soyad yayma"


def yayma_kaynagi(f) -> str:
    """Yayılan geçişin kaynağı: "yayma"; özel kalıpta kalıbın adı, çünkü yöntem ve etiket ada göre seçilir
    (rules.method_for, rules.replacement_for; PDF'te maskeleme anında yeniden sorulur)."""
    return f.source if f.type == "ozel_kalip" and f.source else "yayma"


def soyad_kaynaklari(bulgular: list) -> list:
    """(soyad, kaynak bulgu): en az iki sözcüklü kişi adlarının en az 4 harfli soyadı (son sözcük).

    Tam adı bulunan kişinin soyadı belgede tek başına geçince ("Kaya'ya devredildi", imza satırı) kalıyordu
    (28 Kasım personel belgeleri denemesi). Yalnızca büyük harfle başlayan geçiş alınır (`buyuk_harfli`), ki
    "demir", "kaya" gibi sıradan sözcükler maskelenmesin. `bulgular`: `.finding` taşıyan bulgu nesneleri.
    """
    out: dict[str, object] = {}
    for b in bulgular:
        f = b.finding
        if f.type != "kisi_adi":
            continue
        parcalar = _SOZCUK.findall(f.value)
        if len(parcalar) >= 2 and len(parcalar[-1]) >= 4 and not parcalar[-1].isdigit():
            out.setdefault(parcalar[-1].casefold(), (parcalar[-1], b))
    return list(out.values())


def buyuk_harfli(eslesme: str) -> bool:
    return eslesme[:1].isupper()


def anahtar(deger: str) -> tuple[str, ...]:
    return tuple(p.casefold() for p in _SOZCUK.findall(deger))
