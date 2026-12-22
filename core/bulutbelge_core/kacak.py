"""Kaçak denetimi: maskelenen değerlerin çıktıda hâlâ okunup okunmadığı.

Bütün biçimler (PDF, Office, UDF, metin, e-posta ve mobil uygulama) aynı anahtarı ve aynı aramayı kullanır.
PyMuPDF'e bağlı değildir; mobil uygulamada da çalışır (docs/MOBIL-UYGULAMA-PLANI.md, bölüm 4.1).
"""

from __future__ import annotations

import re
import unicodedata


def _normalize(s: str) -> str:
    """Kaçak denetimi anahtarı (bütün biçimler bunu kullanır): boşluk ve noktalama atılır, büyük/küçük harf
    Türkçeye uygun eşlenir (bağımsız inceleme bulgu 20). "YILMAZ", "Yılmaz" ve "yilmaz" aynı anahtara iner
    ("I".casefold() = "i" ama "ı".casefold() = "ı"; "İ".casefold() = "i" + birleşik nokta). Telefon ya da kimlik
    numarası noktalı, tireli, parantezli yazılsa da eşleşir. Eşleşme fazlalaşırsa yazma reddedilir (şüphede reddet).
    """
    t = "".join(c for c in s if not c.isspace()).casefold().replace("\u0307", "").replace("ı", "i")
    return "".join(c for c in t if not unicodedata.category(c).startswith("P"))


def kalan_turler(must_be_gone: dict[str, str], ham: str) -> list[str]:
    """Kaçak denetimi: `_normalize` edilmiş değerlerden çıktı metninde (`ham`) hâlâ okunanların türleri.

    Değerin karakterleri arasında boşluk, satır sonu ya da noktalama bulunabilir ("0532 111 22 33", bölünmüş
    Word parçası), ama değer başka bir sözcüğün ya da sayının içinde geçiyorsa kaçak sayılmaz. Bütün metni
    birleştirip alt dize aramak, kısa bir değeri (üç harfli banka kısaltması, kod) komşu sözcüklerin
    birleşmesinden "buluyor" ve dosyayı yanlışlıkla reddediyordu (28 Kasım personel belgeleri denemesi).
    """
    duz = _normalize(ham)
    katli = ham.casefold().replace("\u0307", "").replace("ı", "i")
    parcalar: set[str] | None = None
    out = []
    for v, tur in must_be_gone.items():
        # 3 karakterden kısa değer (OCR'ın "tutar" sandığı "10" gibi) her yerde rastlantıyla geçer ve tek başına
        # bir şey açığa çıkarmaz; bulunduğu yerde maskelenir ama kaçak denetimine girmez (textdoc._yay ile aynı sınır).
        if len(v) < 3 or v not in duz:
            continue
        if len(v) <= 4:
            # Çok kısa değer ("0,00" -> "000") ayraçlı aramada tablodaki komşu sayılardan rastlantıyla
            # oluşur; boşlukla ayrılmış bir parçanın tamamı olarak geçiyorsa kaçaktır.
            if parcalar is None:
                parcalar = {_normalize(p) for p in ham.split()}
            if v in parcalar:
                out.append(tur)
            continue
        desen = r"(?<![^\W_])" + r"[\W_]*".join(re.escape(c) for c in v) + r"(?![^\W_])"
        if re.search(desen, katli):
            out.append(tur)
    return out
