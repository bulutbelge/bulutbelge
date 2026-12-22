"""Kimlik kartı gibi alanlı görsellerde "etiket üstte, değer altta" alanlar.

Kimlik kartında "Soyadı / Surname" bir satırda, "YILMAZ" hemen altındaki satırda yazar; yeni kartta
"Doğum Tarihi" ile "Cinsiyet" yan yana iki sütundur. Metin sırasında etiketle değer ayrı satırlara (ve
araya giren başka etiketlere) düştüğü için etiketli kurallar ("Soyadı: YILMAZ") yakalamaz (TAKIP MB.7).

Bu adım OCR satırlarının konumlarını kullanır: etiket satırının hemen altındaki, yatayda etiketle aynı
sütundaki (örtüşen) satır değer sayılır. Konum yoksa bir sonraki satır denenir. Yalnızca saf Python; PDF
kütüphanesine bağlı değildir (mobil de kullanır).

Kart kipi: gerçek kart fotoğrafında küçük etiketler OCR'da bozulur ("Soyadı / Surname" -> "Soyadl/ Sumame",
"Adı" -> "Ad 1", Türkçe kısmın hiç okunmaması). Görsel kimlik kartıysa (başlık ya da en az iki kart etiketi)
etiket sözcükleri hataya toleranslı aranır; değer yine konum ve biçimle (yalnız harf / tarih) doğrulanır.
Etiket hiç tanınmasa da kartta küçük yazılı bir satırın hemen altındaki, daha büyük yazılı ve yalnız harften
oluşan satır ad sayılır (üstteki satır bilinen ad dışı bir etiket değilse). Şüphede maskelenir.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from .extra_types import _DATE

# Etiket satırı: Türkçe etiket, isteğe bağlı "/ İngilizce" karşılığı. Satırın başında olmalı; aynı
# satıra OCR'ın birleştirdiği ikinci sütunun etiketi gelebilir, o yüzden satır sonu aranmaz.
_ETIKETLER: list[tuple[str, re.Pattern]] = [
    ("kisi_adi", re.compile(r"(?i)^\W*(?:soyad[ıi]|soyadı|surname)(?:\s*/\s*surname)?(?!\w)")),
    ("kisi_adi", re.compile(r"(?i)^\W*(?:ad[ıi]|given\s*names?)(?:\s*/\s*given\s*names?\s*(?:\(\s*s\s*\))?)?(?!\w)")),
    ("kisi_adi", re.compile(r"(?i)^\W*(?:anne\s*ad[ıi]|mother'?s?\s*name)(?:\s*/\s*mother'?s?\s*name)?(?!\w)")),
    ("kisi_adi", re.compile(r"(?i)^\W*(?:baba\s*ad[ıi]|father'?s?\s*name)(?:\s*/\s*father'?s?\s*name)?(?!\w)")),
    ("dogum_tarihi", re.compile(r"(?i)^\W*(?:do[gğ]um\s*tarih[iı]|date\s*of\s*birth)(?:\s*/\s*date\s*of\s*birth)?(?!\w)")),
]

# Kart kipi sözcükleri (sade biçimde, bkz. _sade). Sıra önemli: "anne adı" önce anne olarak eşleşir.
_KART_ETIKET: list[tuple[str, tuple[str, ...]]] = [
    ("anne", ("anne", "mother", "mothers")),
    ("baba", ("baba", "father", "fathers")),
    ("soyad", ("soyadi", "surname")),
    ("ad", ("given", "names")),
    ("dogum", ("dogum", "birth")),
]
_KART_TUR = {"anne": "kisi_adi", "baba": "kisi_adi", "soyad": "kisi_adi", "ad": "kisi_adi", "dogum": "dogum_tarihi"}
# Değer olmayan kart etiketleri: değer adayı bunları içeriyorsa atlanır.
_KART_DIGER = ("gender", "cinsiyeti", "cinsiyet", "nationality", "uyrugu", "document", "valid", "until",
               "gecerlilik", "identity", "kimlik", "seri", "republic", "cumhuriyeti", "turkiye", "card", "karti",
               "signature", "imza", "issued", "authority", "makam", "veren", "place", "yeri", "religion", "medeni",
               "marital", "status", "blood", "kan")
_KART_BASLIK = ("kimlik", "identity", "karti", "card", "cumhuriyeti", "republic")


# OCR'ın Latin yerine verebildiği benzer Kiril/Yunan küçük harfler.
_BENZER_HARF = str.maketrans("аеорсухіјкмнтвзαεορτυικνχ", "aeopcyxijkmhtbzaeoptuikvx")


def _sade(soz: str) -> str:
    """OCR karışıklıklarını eşitler: Türkçe harfler ASCII, ı/l/1/| -> i, rn -> m; harf dışı atılır.

    Aksan işaretleri (birleşik nokta, şapka) ayrıştırılıp atılır; Latin'e benzeyen Kiril/Yunan harfler
    Latin karşılığına çevrilir (OCR bazen bunları verir).
    """
    soz = soz.replace("İ", "i").replace("I", "ı").lower()
    soz = soz.translate(str.maketrans("ğşçöüıl1|!", "gscouiiiii"))
    soz = "".join(c for c in unicodedata.normalize("NFKD", soz) if not unicodedata.combining(c))
    soz = soz.translate(_BENZER_HARF).translate(str.maketrans("ı", "i"))
    soz = re.sub(r"[^a-z]", "", soz)
    return soz.replace("rn", "m")


_KART_ETIKET = [(a, tuple(_sade(k) for k in ks)) for a, ks in _KART_ETIKET]
_KART_DIGER = tuple(_sade(k) for k in _KART_DIGER)
_KART_BASLIK = tuple(_sade(k) for k in _KART_BASLIK)


def _benzer(soz: str, anahtar: str, esik: float = 0.8) -> bool:
    if len(anahtar) < 5:
        return soz == anahtar
    return len(soz) >= 4 and SequenceMatcher(None, soz, anahtar).ratio() >= esik


def _etiket_sozu(soz: str, anahtar: str) -> bool:
    """Etiket eşleşmesi: benzerlik ya da OCR'ın boşluksuz birleştirdiği sözcükte geçme ("adigivennames")."""
    return _benzer(soz, anahtar) or (len(anahtar) >= 5 and len(soz) > len(anahtar) + 2 and anahtar in soz)


def _sozcukler(satir: str) -> list[str]:
    return [t for t in (_sade(x) for x in re.split(r"[\s/]+", satir)) if t]


def _kart_etiketi(satir: str) -> str | None:
    """Satırdaki kart etiketi (OCR hatasına toleranslı) ya da None."""
    sozler = _sozcukler(satir)
    for ad, anahtarlar in _KART_ETIKET:
        if any(_etiket_sozu(s, a) for s in sozler for a in anahtarlar):
            return ad
    return None


def _kart_mi(satirlar: list[str]) -> bool:
    """Kimlik kartı gibi mi: başlıkta en az iki kart sözcüğü ya da en az iki ayrı kart etiketi."""
    for satir in satirlar:
        sozler = _sozcukler(satir)
        if sum(any(_benzer(s, a) for a in _KART_BASLIK) for s in sozler) >= 2:
            return True
    return len({e for e in map(_kart_etiketi, satirlar) if e}) >= 2


# Ad değeri: yalnızca harf (Türkçe dahil), boşluk, kesme ve tire; 2–40 karakter, en fazla 4 sözcük.
_AD_DEGER = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+){0,3}$")
_TARIH = re.compile(_DATE)


@dataclass(frozen=True)
class Kutu:
    """Normalleştirilmiş kutu, sol üst köken: x, y, genişlik, yükseklik (0–1)."""

    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class KartBulgusu:
    satir: int
    bas: int
    son: int
    tur: str


def _deger_adaylari(i: int, satirlar: list[str], kutular: list[Kutu] | None) -> list[int]:
    """Etiket satırı `i`'nin değer adayları, en olasıdan başlayarak: hemen altında, aynı sütundaki satırlar.

    Sütun: değer etiketin başladığı yerin yakınında başlar ya da yatayda etiketle örtüşür (OCR etiketin
    Türkçe kısmını okumayınca etiket satırı sağa kayar). Aynı yükseklikteki adaylardan etiketle daha çok
    örtüşen önce gelir; iki sütunlu satırda komşu sütunun değerine kaymaz.
    """
    if kutular is None:
        return [i + 1] if i + 1 < len(satirlar) else []
    e = kutular[i]
    adaylar = []
    for j, k in enumerate(kutular):
        if j == i or not satirlar[j].strip():
            continue
        dikey = k.y - (e.y + e.h)
        if dikey < -0.5 * e.h or dikey > 2.5 * max(e.h, k.h):
            continue
        ortusme = min(e.x + e.w, k.x + k.w) - max(e.x, k.x)
        if abs(k.x - e.x) > max(1.5 * e.h, 0.25 * e.w) and ortusme <= 0:
            continue
        adaylar.append((round(max(dikey, 0) / max(e.h, 1e-6)), -ortusme, j))
    return [j for _, _, j in sorted(adaylar)]


def _deger(tur: str, deger: str) -> tuple[int, int] | None:
    """Değer satırında türün değeri: tarih ya da yalnız harften oluşan ad."""
    if tur == "dogum_tarihi":
        t = _TARIH.search(deger)
        return (t.start(), t.end()) if t else None
    sade = deger.strip()
    # Değer satırının etiket sayılması için daha sıkı benzerlik: gerçek bir soyadı etikete %80 benzeyebilir.
    if (2 <= len(sade) <= 40 and _AD_DEGER.match(sade) and not any(d.search(sade) for _, d in _ETIKETLER)
            and not any(_benzer(s, a, 0.9) for s in _sozcukler(sade) for _, ks in _KART_ETIKET for a in ks)
            and not any(_benzer(s, a, 0.9) for s in _sozcukler(sade) for a in _KART_DIGER)):
        bas = deger.index(sade)
        return bas, bas + len(sade)
    return None


def etiketsiz_neden(i: int, satirlar: list[str], kutular: list[Kutu]) -> tuple[int | None, str]:
    """Kart kipi, etiket tanınmadı: `i` küçük yazılı bir etiket satırına benziyorsa altındaki ad satırı.

    Koşullar: `i` rakamsız ve bilinen ad dışı etiket/başlık sözcüğü içermiyor; hemen altındaki aynı sütun
    satırı yalnız harf ve yazısı belirgin büyük (etiket küçük, değer kalın yazılır). Dönüş: (satır ya da
    None, neden). Neden tanı içindir; yalnızca etiket sözlüğünden sözcük içerir, değer içermez.
    """
    satir = satirlar[i]
    if any(c.isdigit() for c in satir):
        return None, "rakam"
    if sum(c.isalpha() for c in satir) < 4:
        return None, "harf az"
    for s in _sozcukler(satir):
        for a in _KART_DIGER + _KART_BASLIK:
            if _benzer(s, a):
                return None, f"ad dışı etiket ~{a}"
    adaylar = _deger_adaylari(i, satirlar, kutular)
    if not adaylar:
        return None, "altında aday yok"
    j = adaylar[0]
    if kutular[j].h < 1.15 * kutular[i].h:
        return None, "alttaki yazı büyük değil"
    if not _deger("kisi_adi", satirlar[j]):
        return None, "alttaki satır ad biçiminde değil"
    # Gürültülü OCR'da ("xx x") tek harflik parçalar ad sayılmasın: her sözcük en az 2, toplam en az 3 harf.
    sozler = satirlar[j].split()
    if any(len(s) < 2 for s in sozler) or sum(len(s) for s in sozler) < 3:
        return None, "alttaki satır çok kısa"
    return j, "ad"


def _etiketsiz_ad(i: int, satirlar: list[str], kutular: list[Kutu]) -> int | None:
    return etiketsiz_neden(i, satirlar, kutular)[0]


def _ad_ustundeki_soyad(i: int, satirlar: list[str], kutular: list[Kutu]) -> int | None:
    """Kart kipi: "Adı / Given Name(s)" etiketinin hemen üstündeki değer satırı soyadıdır.

    Kimlik kartında sıra sabittir (Soyadı, sonra Adı). OCR küçük "Soyadı" etiketini hiç algılamazsa soyadı
    değeri etiketsiz kalır; "Adı" etiketinin hemen üstünde, aynı sütunda, etiketten belirgin büyük yazılı ve
    yalnız harften oluşan satır soyadı sayılır.
    """
    e = kutular[i]
    en_iyi, en_iyi_bosluk = None, None
    for j, k in enumerate(kutular):
        if j == i or not satirlar[j].strip():
            continue
        bosluk = e.y - (k.y + k.h)
        if bosluk < -0.5 * e.h or bosluk > 1.5 * max(e.h, k.h):
            continue
        ortusme = min(e.x + e.w, k.x + k.w) - max(e.x, k.x)
        if abs(k.x - e.x) > max(1.5 * e.h, 0.25 * e.w) and ortusme <= 0:
            continue
        if k.h < 1.15 * e.h or _kart_etiketi(satirlar[j]) or not _deger("kisi_adi", satirlar[j]):
            continue
        sozler = satirlar[j].split()
        if any(len(x) < 2 for x in sozler):
            continue
        if en_iyi_bosluk is None or bosluk < en_iyi_bosluk:
            en_iyi, en_iyi_bosluk = j, bosluk
    return en_iyi


def _etiket_ustundeki_ad(j: int, satirlar: list[str], kutular: list[Kutu], etiketler: set[int],
                         adlar: set[int] = frozenset()) -> bool:
    """Kart kipi: `j` yalnız harfli, büyük yazılı bir değer satırı ve hemen altında aynı sütunda daha küçük
    yazılı bir etiket satırı var mı (kartta "değer, altında sonraki alanın etiketi" düzeni).

    Etiket OCR'da tanınmayacak kadar bozuk ya da hiç algılanmamış olsa da ad değeri böyle bulunur. Gürültüde
    yanlış ad çıkmasın diye alttaki satır ya tanınmış bir kart etiketi ya da kendi altında değer bulunmuş bir
    etiket satırı (`etiketler`) olmalı: "değer / etiket / değer" zinciri. Etiket hiç okunmadıysa: hemen
    altında aynı sütunda, benzer boyda, ad olarak bulunmuş bir değer satırı (`adlar`) varsa da ad sayılır.
    """
    satir = satirlar[j]
    if not _deger("kisi_adi", satir) or _kart_etiketi(satir):
        return False
    sozler = satir.split()
    if any(len(x) < 2 for x in sozler) or sum(len(x) for x in sozler) < 3:
        return False
    if any(_benzer(s, a) for s in _sozcukler(satir) for a in _KART_DIGER + _KART_BASLIK):
        return False
    d = kutular[j]
    for i, e in enumerate(kutular):
        if i == j:
            continue
        bosluk = e.y - (d.y + d.h)
        if bosluk < -0.3 * e.h or bosluk > 1.5 * max(e.h, d.h):
            continue
        ortusme = min(e.x + e.w, d.x + d.w) - max(e.x, d.x)
        if abs(e.x - d.x) > max(1.5 * e.h, 0.25 * e.w) and ortusme <= 0:
            continue
        if i in adlar and 0.7 <= e.h / max(d.h, 1e-6) <= 1.4 and 0 <= bosluk <= 2.5 * d.h:
            return True
        alt = satirlar[i]
        if (d.h >= 1.15 * e.h and sum(c.isalpha() for c in alt) >= 4 and not any(c.isdigit() for c in alt)
                and (i in etiketler or _kart_etiketi(alt))):
            return True
    return False


def kart_alanlari(satirlar: list[str], kutular: list[Kutu] | None = None) -> list[KartBulgusu]:
    """Etiket altı değerleri bulur: (satır no, satır içi başlangıç, bitiş, tür)."""
    if kutular is not None and len(kutular) != len(satirlar):
        kutular = None
    out: list[KartBulgusu] = []
    etiketler: set[int] = set()  # değeri bulunan etiket satırları
    kart = kutular is not None and _kart_mi(satirlar)
    for i, satir in enumerate(satirlar):
        if kart and (etiket := _kart_etiketi(satir)):
            # Kart kipi: etiket bozuk okunmuş olabilir; değer konum ve biçimle doğrulanır.
            tur = _KART_TUR[etiket]
            if etiket == "ad" and (j := _ad_ustundeki_soyad(i, satirlar, kutular)) is not None:
                out.append(KartBulgusu(j, *_deger("kisi_adi", satirlar[j]), "kisi_adi"))
            bulundu = False
            for j in _deger_adaylari(i, satirlar, kutular)[:3]:
                if (aralik := _deger(tur, satirlar[j])) and not _kart_etiketi(satirlar[j]):
                    out.append(KartBulgusu(j, *aralik, tur))
                    etiketler.add(i)
                    bulundu = True
                    break
            if bulundu:
                continue
            # Bozuk etiket yanlış türe benzemiş olabilir ("Soyadı" -> "doğum"): etiketsiz kurala düş.
        if kart and (j := _etiketsiz_ad(i, satirlar, kutular)) is not None:
            aralik = _deger("kisi_adi", satirlar[j])
            out.append(KartBulgusu(j, *aralik, "kisi_adi"))
            etiketler.add(i)
            continue
        for tur, desen in _ETIKETLER:
            m = desen.search(satir)
            if not m:
                continue
            # Etiketten sonra aynı satırda değer varsa ("Soyadı: YILMAZ") çekirdeğin etiketli kuralı yakalar.
            # Ardışık etiketler ("Adı Soyadı", iki sütunun etiketleri) soyulur; geriye kalan değerdir.
            kalan = satir[m.end():].strip(" \t:/-")
            while kalan:
                ek = next((d.search(kalan) for _, d in _ETIKETLER if d.search(kalan)), None)
                if not ek:
                    break
                kalan = kalan[ek.end():].strip(" \t:/-")
            if kalan and (tur == "kisi_adi" or _TARIH.search(kalan)):
                break
            adaylar = _deger_adaylari(i, satirlar, kutular)
            if adaylar and (aralik := _deger(tur, satirlar[adaylar[0]])):
                out.append(KartBulgusu(adaylar[0], *aralik, tur))
            break
    if kart:
        bulunan = {b.satir for b in out}
        adlar = {b.satir for b in out if b.tur == "kisi_adi"}
        # Aşağıdan yukarı: alttaki ad bulununca hemen üstündeki soyadı da bulunabilsin.
        for j in sorted(range(len(satirlar)), key=lambda n: -kutular[n].y):
            if j not in bulunan and _etiket_ustundeki_ad(j, satirlar, kutular, etiketler, adlar):
                out.append(KartBulgusu(j, *_deger("kisi_adi", satirlar[j]), "kisi_adi"))
                adlar.add(j)
    # Aynı değer satırı iki etiketle eşleşmesin.
    tekil: dict[tuple[int, int, int], KartBulgusu] = {}
    for b in out:
        tekil.setdefault((b.satir, b.bas, b.son), b)
    return list(tekil.values())
