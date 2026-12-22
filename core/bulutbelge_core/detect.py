"""Metinde kişisel veri tespiti.

Yerleşik türler kalıp + doğrulama ile bulunur. Kullanıcının özel ifadeleri
(sözcük sınırıyla, büyük/küçük harf duyarsız) ve özel kalıpları da eklenir.
Çakışan bulgularda uzun olan, eşitse önceliği yüksek olan kalır.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

import regex

from .rules import PATTERN_TIMEOUT, Rules
from . import extra_types as xt
from . import ids
from . import ulke_kurallari
from .loose import find_mixed, find_mixed_email
from .labels import label_before, label_kind
from .names import find_name_candidates, find_parent_names, find_person_names, find_url_names
from .validators import digits_only, iban_valid, luhn_valid, tc_kimlik_valid, vkn_valid

# Onaltılık kimlik: UUID ya da harf ve rakam karışık, en az 24 karakterlik onaltılık özet (MD5, SHA, nesne kimliği).
# İçindeki rakam dizisi TC/VKN/kart kontrol hanesini rastlantıyla tutabiliyor ve kimlik bozuluyordu (CISO kayıt
# kimlikleri, 28 Kasım). Bu aralığın tamamen içindeki sayısal bulgular atılır; ETTN (UUID'nin kendisi) etkilenmez.
_HEX_KIMLIK = re.compile(
    r"(?<![0-9A-Za-z])(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"|(?=[0-9a-fA-F]*[a-fA-F])(?=[0-9a-fA-F]*[0-9])[0-9a-fA-F]{24,})(?![0-9A-Za-z])"
)
_SAYISAL_TURLER = frozenset(
    {
        "tc_kimlik", "vkn", "kredi_karti", "telefon", "imei", "sgk", "sicil_no", "musteri_no", "pasaport",
        "ehliyet", "mersis", "ticaret_sicil", "iban", "tutar", "dogum_tarihi", "ip", "mac", "sase_no", "plaka",
    }
)

HIGH = "yuksek"
MEDIUM = "orta"
# Kişisel bilgi olabilir ama doğrulanamadı (ör. TC'ye benziyor, kontrol hanesi tutmuyor).
# Arayüzde "Emin olamadıklarımız" kartında, varsayılan olarak açık kalacak şekilde gelir.
LOW = "dusuk"


@dataclass(frozen=True)
class Finding:
    type: str
    start: int
    end: int
    value: str
    confidence: str
    source: str = ""  # özel kalıp adı gibi ek bilgi


# Ayraç olarak yalnızca boşluk ve tire: satır sonu üzerinden eşleşme olmasın.
_TC = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
_VKN = re.compile(r"(?<!\d)\d{10}(?!\d)")
# Etiketli, gruplanmış VKN: "Vergi No: 123 456 7890" (28 Kasım personel belgeleri denemesi).
_VKN_GRUPLU = re.compile(
    r"(?i)(?:vergi\s*(?:kimlik\s*)?(?:no|numaras[ıi])|v\.?\s*k\.?\s*n\.?)\s*[:.]?[^\n\d]{0,30}?(\d{3}[ .]\d{3}[ .]\d{4})(?!\d)"
)
_IBAN = re.compile(r"\bTR(?:[ ]?\d){24}(?!\d)", re.IGNORECASE)
# Etiketli banka hesap numarası: "Hesap: 12345678 9012", "Hesap No: 1234-567890".
_HESAP_NO = re.compile(r"(?i)(?<!\w)hesap\s*(?:no\.?|numaras[ıi])?\s*[:.]\s*(\d[\d \-]{5,24}\d)(?!\d)")
_CARD = re.compile(r"(?<![A-Za-z0-9])\d(?:[ -]?\d){12,18}(?![A-Za-z0-9])")
_PHONE = re.compile(
    r"(?<![\d+])(?:(?:\+90|0090)[ -]?|0)?\(?5\d{2}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?!\d)"
    # Sabit hat ve özel numaralar (0212..., 0850, 0800): alan kodu 2-4 ya da 8 ile başlar.
    r"|(?<![\d+])(?:(?:\+90|0090)[ -]?|0)\(?[2-48]\d{2}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?!\d)"
    # "+" olmadan "90" ile yazılmış cep numarası (905xx...).
    r"|(?<![\d+])90[ -]?\(?5\d{2}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2}(?!\d)"
)
# "+" olmadan "90" ile yazılmış sabit hat yalnızca telefon etiketinden sonra (başka 12 haneli numaralarla karışmasın).
_PHONE_90_LABELED = re.compile(
    r"(?i)(?<![\w])(?:tel(?:efon)?|gsm|cep|faks|fax)\.?(?:\s*(?:no|numaras[ıi])\.?)?\s*[:.]?\s*"
    r"(90[ -]?\(?[2-48]\d{2}\)?[ -]?\d{3}[ -]?\d{2}[ -]?\d{2})(?!\d)"
)
# Gruplanmış 16 hane: kart numarası gibi yazılmış ama Luhn tutmuyor.
_CARD_GROUPED = re.compile(r"(?<![A-Za-z0-9])\d{4}([ -])\d{4}\1\d{4}\1\d{4}(?![A-Za-z0-9])")
# "TC Kimlik No:" etiketinden sonra 11 hane olmayan sayı (eksik ya da fazla yazılmış).
_DIGITS = re.compile(r"(?<!\d)\d{9,12}(?!\d)")
# Geri bakış: eşleşme yalnızca yerel kısmın başında başlar. Yoksa "@" içermeyen uzun bir dizide her konumdan
# yeniden denenir ve süre karesel büyür (900 KB tek satır metin işçiyi dakikalarca kilitliyordu, E.11 denemesi).
_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

# Çakışmada öncelik (küçük olan kazanır).
# IMEI kredi kartından önce: eşit uzunlukta Luhn geçerli 15 hanede IMEI kazanır (Amex find_imeis dışında kalır).
_PRIORITY = {
    "ozel_ifade": 0,
    "ozel_kalip": 1,
    "gizli_anahtar": 2,
    "mrz": 2,
    "eposta": 3,
    "iban": 4,
    "imei": 4,
    "kredi_karti": 5,
    "tc_kimlik": 6,
    "telefon": 7,
    "vkn": 8,
    "dogum_tarihi": 9,
    "plaka": 10,
    "ip": 11,
    "mac": 12,
    "sase_no": 13,
    "tutar": 14,
    "ettn": 15,
    "adres": 16,
    "pasaport": 17,
    "ehliyet": 18,
    "mersis": 19,
    "ticaret_sicil": 20,
    "vergi_dairesi": 21,
    "banka_bilgisi": 22,
    "kurum_unvani": 23,
    "sgk": 24,
    "sicil_no": 25,
    "gps": 26,
    "kullanici_adi": 27,
    "unvan_kurum": 28,
    "musteri_no": 29,
    "web_sitesi": 29,
    "kisi_adi": 30,
}

# Ek türler: (tür, bulucu, güven)
_EXTRA = (
    ("gizli_anahtar", xt.find_secrets, HIGH),
    ("adres", xt.find_addresses, MEDIUM),
    ("adres", xt.find_birth_places, HIGH),
    ("dogum_tarihi", xt.find_birth_dates, HIGH),
    ("plaka", xt.find_plates, HIGH),
    ("ip", xt.find_ips, MEDIUM),
    ("imei", xt.find_imeis, HIGH),
    ("mac", xt.find_macs, MEDIUM),
    ("sase_no", xt.find_vins, HIGH),
    ("tutar", xt.find_amounts, HIGH),
    ("mrz", ids.find_mrz, HIGH),
    ("pasaport", ids.find_passports, HIGH),
    ("ehliyet", ids.find_licences, HIGH),
    ("sgk", ids.find_sgk, HIGH),
    ("sicil_no", xt.find_sicil_numbers, HIGH),
    ("gps", xt.find_gps, HIGH),
    ("kullanici_adi", xt.find_social_handles, MEDIUM),
    ("unvan_kurum", xt.find_title_institution, MEDIUM),
    ("mersis", ids.find_mersis, HIGH),
    ("musteri_no", ids.find_customer_numbers, MEDIUM),
    ("web_sitesi", xt.find_websites, HIGH),
)


def detect(
    text: str, rules: Rules, hints: frozenset[str] = frozenset(), lead: bool = False
) -> list[Finding]:
    """Metindeki kişisel bilgileri bulur.

    `hints`: belgenin tamamından çıkarılan ad ipuçları (bkz. `names.name_hints`; e-posta adreslerinden).
    `lead`: bu metin belgenin başı mı (ilk sayfa/parça); belge başlığındaki ad aday gösterilir.
    """
    candidates: list[Finding] = []
    name_uncertain: list[Finding] = []
    # Doğrulanamayan adaylar; kesin bulgularla çakışmıyorsa eklenir.
    uncertain: list[Finding] = []

    def enabled(key: str) -> bool:
        return rules.types[key].enabled

    if enabled("tc_kimlik"):
        for m in _TC.finditer(text):
            if tc_kimlik_valid(m.group()):
                candidates.append(Finding("tc_kimlik", m.start(), m.end(), m.group(), HIGH))
            else:
                uncertain.append(Finding("tc_kimlik", m.start(), m.end(), m.group(), LOW, "kontrol hanesi tutmuyor"))
        for m in _DIGITS.finditer(text):
            if _TC.fullmatch(m.group()):
                continue
            label = label_before(text, m.start())
            if label_kind(label) == "tc_kimlik":
                candidates.append(
                    Finding("tc_kimlik", m.start(), m.end(), m.group(), MEDIUM, f"“{label}” etiketli; 11 hane değil")
                )

    if enabled("vkn"):
        for m in _VKN.finditer(text):
            if vkn_valid(m.group()):
                candidates.append(Finding("vkn", m.start(), m.end(), m.group(), HIGH))
        for m in _VKN_GRUPLU.finditer(text):
            if vkn_valid(re.sub(r"\D", "", m.group(1))):
                candidates.append(Finding("vkn", m.start(1), m.end(1), m.group(1), HIGH))

    if enabled("iban"):
        for m in _IBAN.finditer(text):
            if iban_valid(m.group()):
                candidates.append(Finding("iban", m.start(), m.end(), m.group(), HIGH))
            else:
                uncertain.append(Finding("iban", m.start(), m.end(), m.group(), LOW, "kontrol hanesi tutmuyor"))

    if enabled("banka_bilgisi"):
        for m in _HESAP_NO.finditer(text):
            candidates.append(Finding("banka_bilgisi", m.start(1), m.end(1), m.group(1), HIGH, "hesap no"))

    if enabled("kredi_karti"):
        for m in _CARD.finditer(text):
            if luhn_valid(digits_only(m.group())):
                candidates.append(Finding("kredi_karti", m.start(), m.end(), m.group(), HIGH))
        for m in _CARD_GROUPED.finditer(text):
            if not luhn_valid(digits_only(m.group())):
                uncertain.append(Finding("kredi_karti", m.start(), m.end(), m.group(), LOW, "kart numarasına benziyor"))

    if enabled("telefon"):
        for m in _PHONE.finditer(text):
            candidates.append(Finding("telefon", m.start(), m.end(), m.group(), HIGH))
        for m in _PHONE_90_LABELED.finditer(text):
            candidates.append(Finding("telefon", m.start(1), m.end(1), m.group(1), HIGH))

    # Karışık yazımlar (aralıklı/tam genişlikli rakam, OCR harfi, bölünmüş IBAN); doğrulayıcılı.
    for kind, start, end, confidence in find_mixed(
        text, enabled("tc_kimlik"), enabled("iban"), enabled("telefon"), enabled("vkn"), enabled("kredi_karti")
    ):
        note = "karışık yazım" + (" (OCR benzeri harf)" if confidence == MEDIUM else "")
        candidates.append(Finding(kind, start, end, text[start:end], confidence, note))

    if enabled("eposta"):
        for m in _EMAIL.finditer(text):
            candidates.append(Finding("eposta", m.start(), m.end(), m.group(), HIGH))
        for start, end in find_mixed_email(text):
            candidates.append(Finding("eposta", start, end, text[start:end], MEDIUM, "karışık yazım"))

    for key, finder, confidence in _EXTRA:
        if enabled(key):
            for start, end in finder(text):
                value = text[start:end].strip()
                if value:
                    start += text[start:end].index(value)
                    candidates.append(Finding(key, start, start + len(value), value, confidence))

    # Her ülkenin IBAN'ı (mod 97 doğrulamalı), ülke seçiminden bağımsız: yabancı IBAN Türk belgesinde de olur.
    if enabled("iban"):
        for key, start, end, confidence, source in ulke_kurallari.find_ibans(text):
            candidates.append(Finding(key, start, end, text[start:end], confidence, source))

    # ABD ve Birleşik Krallık kuralları (TAKIP MB.17); Türk kuralları yukarıda her zaman çalışır.
    for ulke in rules.ulkeler:
        for key, start, end, confidence, source in ulke_kurallari.bul(text, ulke):
            if enabled(key):
                candidates.append(Finding(key, start, end, text[start:end], confidence, source))

    if any(
        enabled(k)
        for k in ("kurum_unvani", "vergi_dairesi", "ticaret_sicil", "banka_bilgisi", "ettn", "tutar", "adres")
    ):
        from .efatura import find_efatura_text_findings

        candidates.extend(find_efatura_text_findings(text, enabled))

    if enabled("kisi_adi"):
        for start, end, labeled in find_person_names(text):
            candidates.append(Finding("kisi_adi", start, end, text[start:end], HIGH if labeled else MEDIUM))
        for start, end in find_parent_names(text):
            candidates.append(Finding("kisi_adi", start, end, text[start:end], HIGH, "anne/baba adı"))
        for start, end, confidence, reason in [*find_name_candidates(text, hints, lead), *find_url_names(text, hints)]:
            if rules.column_type(text[start:end]):
                continue  # "AD SOYAD", "TC NO" gibi sütun başlığı ad değildir
            finding = Finding("kisi_adi", start, end, text[start:end], confidence, reason)
            # Orta güvenli (e-posta ipucu) maskelenir; düşük güvenli "emin olamadıklarımız"a gider.
            (candidates if confidence == MEDIUM else name_uncertain).append(finding)

    if enabled("ozel_ifade"):
        for term in rules.terms:
            # Türkçe İ/ı: "İzmir" ile "IZMIR", "Işık" ile "ISIK" de eşleşsin (regex paketi İ'yi I'ya katlamaz).
            govde = "".join("[iıİI]" if ch in "iıİI" else regex.escape(ch) for ch in term)
            pattern = regex.compile(r"(?<!\w)" + govde + r"(?!\w)", regex.IGNORECASE)
            for m in pattern.finditer(text):
                candidates.append(Finding("ozel_ifade", m.start(), m.end(), m.group(), HIGH, term))

    if enabled("ozel_kalip"):
        for p in rules.patterns:
            if not getattr(p, "enabled", True):
                continue
            try:
                for m in p.compiled.finditer(text, timeout=PATTERN_TIMEOUT):
                    if m.end() > m.start():
                        candidates.append(Finding("ozel_kalip", m.start(), m.end(), m.group(), MEDIUM, p.name))
            except TimeoutError:
                raise PatternTimeout(p.name) from None

    if enabled("kurum_unvani"):
        candidates.extend(_unvan_fragments(text, candidates))

    if enabled("vkn"):
        candidates = [_telefon_vkn_etiketli(text, f) if f.type == "telefon" else f for f in candidates]

    read = [r for r in (_read_label(text, f) for f in uncertain) if r is not None]
    candidates.extend(f for f in read if f.confidence != LOW)
    uncertain = [f for f in read if f.confidence == LOW] + name_uncertain

    whitelist = {w.casefold() for w in rules.whitelist}

    # Kurum sözlüğü: ifadenin metindeki yerleri; yalnızca kişi adı ve adres bulgusu tamamen
    # bu yerlerin içindeyse atlanır (numara türleri sözlükten etkilenmez, şüphede maskele).
    inst_spans: list[tuple[int, int]] = []
    for term in rules.institutions:
        pat = regex.compile(r"(?<!\w)" + regex.escape(term) + r"(?!\w)", regex.IGNORECASE)
        inst_spans.extend((m.start(), m.end()) for m in pat.finditer(text))

    hex_spans = [m.span() for m in _HEX_KIMLIK.finditer(text)]

    def wanted(f: Finding) -> bool:
        if f.value.strip().casefold() in whitelist:
            return False
        if f.type in _SAYISAL_TURLER and any(s <= f.start and f.end <= e for s, e in hex_spans):
            return False
        if f.type in _INSTITUTION_TYPES and any(s <= f.start and f.end <= e for s, e in inst_spans):
            return False
        return rules.allow is None or f.value not in rules.allow

    kept = _resolve_overlaps([f for f in candidates if wanted(f)])
    unsure = _resolve_overlaps([f for f in uncertain if wanted(f)])
    occupied = _Occupancy(kept + unsure)
    for k in kept:
        occupied.add(k)
    extra = [f for f in unsure if not occupied.overlaps(f)]
    return sorted(kept + extra, key=lambda f: f.start)


# Etiket VKN ile bitiyor: "Vergi Kimlik No", "Vergi No", "Vergi Numarası", "VKN", "V.K.N.".
# label_kind'den dar: "Vergi Dairesi: Kadıköy Tel" içinde "vergi" geçse de etiket telefondur.
_VKN_ETIKETI = re.compile(
    r"(?i)(?:verg[iİı]\s*(?:k[iİı]ml[iİı]k\s*)?(?:no|numaras[ıiIİ])|(?<![^\W\d_])v\.?\s*k\.?\s*n\.?)\s*$"
)


def _telefon_vkn_etiketli(text: str, f: Finding) -> Finding:
    """Telefon kalıbına uyan değerin hemen önünde VKN etiketi varsa bulgu VKN'dir (MB.8).

    5 ile başlayan 10 haneli VKN cep telefonu kalıbına da uyar (5xx xxx xx xx) ve öncelikte telefon
    önde olduğu için tür yanlış yazılırdı. Değer her durumda maskelenir; kontrol hanesi tutmuyorsa
    güven orta olur.
    """
    label = label_before(text, f.start)
    if not _VKN_ETIKETI.search(label):
        return f
    if vkn_valid(digits_only(f.value)):
        return replace(f, type="vkn", confidence=HIGH, source="")
    return replace(f, type="vkn", confidence=MEDIUM, source=f"“{label}” etiketli; kontrol hanesi tutmuyor")


def _read_label(text: str, f: Finding) -> Finding | None:
    """Doğrulanamayan adayı önündeki etikete göre değerlendirir (bkz. labels.py)."""
    label = label_before(text, f.start)
    kind = label_kind(label)
    if kind == f.type:
        return replace(f, confidence=MEDIUM, source=f"“{label}” etiketli; {f.source}, yazım hatası olabilir")
    if kind is not None:
        # Etiket başka bir numara türünü söylüyor ("Referans No", "Vergi Kimlik No").
        return None
    if label:
        return replace(f, source=f"“{label}” etiketli; {f.source}")
    return f


_INSTITUTION_TYPES = ("kisi_adi", "adres")

# Bulunan kurum unvanının başka satırlarda tek başına duran parçaları (formlarda uzun unvan "Soyadı / Ünvanı" ve
# "Adı" gibi alanlara bölünür: "ÖRNEK YAZILIM SİSTE" + "M DANIŞMANLIK BİLGİS"). Yalnızca belgede zaten bulunmuş bir
# unvanın birebir alt dizesi olan ve en az iki sözcüklü satırlar alınır; güven orta.
_FRAGMENT_MIN = 12
_LINE_RE = re.compile(r"[^\r\n]+")


def _fold(s: str) -> str:
    return " ".join(s.casefold().split())


def _unvan_fragments(text: str, candidates: list[Finding]) -> list[Finding]:
    names = [_fold(f.value) for f in candidates if f.type == "kurum_unvani" and len(f.value.strip()) >= 2 * _FRAGMENT_MIN]
    if not names:
        return []
    out: list[Finding] = []
    for m in _LINE_RE.finditer(text):
        value = m.group().strip()
        if len(value) < _FRAGMENT_MIN or len(value.split()) < 2 or not re.search(r"[^\W\d_]{3}", value):
            continue
        folded = _fold(value)
        if any(folded in name and folded != name for name in names):
            start = m.start() + m.group().index(value)
            out.append(Finding("kurum_unvani", start, start + len(value), value, MEDIUM, "bulunan unvanın parçası"))
    return out


class PatternTimeout(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(f"'{name}' kalıbı bu belgede çok uzun sürdü; kalıbı sadeleştirin")
        self.name = name


class _Coverage:
    """0..n-1 birimleri: aralığı işaretle, aralıkta işaretli birim var mı (Fenwick ağacı + sonraki boş birim)."""

    def __init__(self, n: int) -> None:
        self._tree = [0] * (n + 1)
        self._next = list(range(n + 1))  # i'den itibaren ilk işaretlenmemiş birim (yol sıkıştırmalı)

    def _free(self, i: int) -> int:
        root = i
        while self._next[root] != root:
            root = self._next[root]
        while self._next[i] != root:
            self._next[i], i = root, self._next[i]
        return root

    def _prefix(self, i: int) -> int:
        total = 0
        while i > 0:
            total += self._tree[i]
            i -= i & -i
        return total

    def any(self, lo: int, hi: int) -> bool:
        return self._prefix(hi + 1) - self._prefix(lo) > 0

    def mark(self, lo: int, hi: int) -> None:
        i = self._free(lo)
        while i <= hi:
            j = i + 1
            while j < len(self._tree):
                self._tree[j] += 1
                j += j & -j
            self._next[i] = i + 1
            i = self._free(i + 1)


class _Occupancy:
    """Tutulan bulgularla çakışma denetimi, bulgu başına O(log F) (güvenlik taraması F7).

    Çakışma tanımı eskisiyle aynı: `not (f.end <= k.start or f.start >= k.end)`. Konumlar ikiye katlanır:
    boş olmayan [s, e) aralığı 2s+1..2e-1 birimlerini, boş bulgu (s == e) 2s birimini kaplar. Böylece boş
    bulgu yalnızca içine düştüğü aralıkla çakışır; iki boş bulgu (tanım gereği) birbiriyle çakışmaz.
    """

    def __init__(self, findings: list[Finding]) -> None:
        coords = sorted({u for f in findings for u in self._units(f)})
        self._index = {c: i for i, c in enumerate(coords)}
        self._spans = _Coverage(len(coords))
        self._points = _Coverage(len(coords))

    @staticmethod
    def _units(f: Finding) -> tuple[int, int]:
        if f.end <= f.start:
            return 2 * f.start, 2 * f.start
        return 2 * f.start + 1, 2 * f.end - 1

    def overlaps(self, f: Finding) -> bool:
        a, b = self._units(f)
        lo, hi = self._index[a], self._index[b]
        if f.end <= f.start:
            return self._spans.any(lo, hi)
        return self._spans.any(lo, hi) or self._points.any(lo, hi)

    def add(self, f: Finding) -> None:
        a, b = self._units(f)
        (self._points if f.end <= f.start else self._spans).mark(self._index[a], self._index[b])


def _resolve_overlaps(findings: list[Finding]) -> list[Finding]:
    ordered = sorted(findings, key=lambda f: (-(f.end - f.start), _PRIORITY[f.type], f.start))
    occupied = _Occupancy(ordered)
    kept: list[Finding] = []
    for f in ordered:
        if not occupied.overlaps(f):
            occupied.add(f)
            kept.append(f)
    return sorted(kept, key=lambda f: f.start)
