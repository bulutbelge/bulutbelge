"""Yapıştırılan metin: e-posta, not ya da yapay zekâya gönderilecek bir istem.

Dosya yoktur; metin yalnızca bellekte taranır, bulgular ve her birinin yerine
yazılacak metin döner. Temizlenmiş metni arayüz, kullanıcının açık bıraktıklarını
atlayarak kurar ve panoya kopyalar. Hiçbir şey diske yazılmaz.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from .names import name_hints
from .detect import LOW, Finding, detect
from .jsonmetin import SOYAD_YAYMA, anahtar
from .kacak import _normalize
from .pdf import PdfError
from .pseudonym import Pseudonyms
from .rules import PSEUDONYM, Rules
from .textdoc import _text_replacement, _yay

MAX_CHARS = 200_000
SPREAD_SOURCES = ("yayma", SOYAD_YAYMA)


@dataclass
class PasteFinding:
    id: str
    finding: Finding
    replacement: str
    # Yalnız soyad yaymasında: bu soyadı taşıyan tam adların anahtarları (value_key; bkz. expand_excluded).
    sources: tuple[str, ...] = ()


def is_delimited_table(text: str) -> bool:
    """Metin ayraçlı tablo mu (CSV/TSV): başlık + en az 1 veri satırı, tutarlı ≥2 sütun.

    Temkinli: başlık hücreleri kısa, dolu ve tekrarsız olmalı; aksi hâlde düz metin sayılır.
    """
    from .textdoc import _csv_cells

    if max(text.split("\n", 1)[0].count(d) for d in ",;\t") == 0:
        return False
    widths: dict[int, int] = {}
    dolu: set[int] = set()
    heads: list[str] = []
    for r, c, s, e in _csv_cells(text):
        widths[r] = c + 1
        if text[s:e].strip():
            dolu.add(r)
        if r == 0:
            heads.append(text[s:e].strip())
    sayilar = {w for r, w in widths.items() if r in dolu}  # boş satırlar (ör. sondaki) sayılmaz
    if len(dolu) < 2 or 0 not in dolu or len(sayilar) != 1 or min(sayilar) < 2:
        return False
    if any(not h or len(h) > 40 or len(h.split()) > 4 or h[-1] in ".!?:" for h in heads) or len({h.lower() for h in heads}) != len(heads):
        return False
    return True


def scan_paste(text: str, rules: Rules) -> list[PasteFinding]:
    """Bulgular, konum sırasıyla. Bulunan bir değerin öteki geçişleri de ayrı bulgudur."""
    if len(text) > MAX_CHARS:
        raise PdfError(f"Metin çok uzun; en fazla {MAX_CHARS:,} karakter".replace(",", "."))
    if is_delimited_table(text):
        # Dosya yükleme yolundaki tablo işleme (sütun başlığı kuralları dahil); çıktı aynı ayraçlı metin.
        from .textdoc import _scan_text

        tarama = _scan_text(text, "csv", "utf-8", rules)
        return [PasteFinding(f.id.replace("t:", "p:", 1), f.finding, f.replacement) for f in tarama.findings]
    found = [
        PasteFinding(f"p:{f.start}:{f.end}", f, "")
        for f in detect(text, rules, name_hints([text]), lead=True)
    ]
    texts = replacements(found, rules, {p.id for p in found})
    found = [dataclasses.replace(p, replacement=texts[p.id]) for p in found]
    return sorted(found + _spread(text, found, rules), key=lambda p: p.finding.start)


def value_key(value: str) -> str:
    """Yazılışı farklı ama aynı değer: "AYŞE YILMAZ", "ayşe.yılmaz" ve "Ayşe Yılmaz" aynı anahtara iner.

    Sözcüğü olmayan değerin anahtarı kendisidir.
    """
    return " ".join(_normalize(w) for w in anahtar(value)) or value


def _spread(text: str, found: list[PasteFinding], rules: Rules) -> list[PasteFinding]:
    """Bulunan değerlerin öteki geçişleri (dosya maskelemedeki yaymanın aynısı, TAKIP AJ.20)."""
    # Aynı değer hem emin olunan hem olunmayan biçimde bulunduysa yayılan geçiş emin olunandan türesin:
    # arayüz "emin olamadıklarımız"ı varsayılan olarak açık bırakır.
    ordered = sorted(found, key=lambda p: p.finding.confidence == LOW)
    # Yerine yazılacak metin aşağıda kaynaktan alınır; geçici tablo, yazılış farkının kasada ayrı giriş açmasını önler.
    scratch = dataclasses.replace(rules, pseudonyms=Pseudonyms()) if rules.pseudonyms is not None else rules
    spread = _yay(text, [(0, len(text))], ordered, scratch, "txt", "utf-8")
    full_names: dict[str, dict[str, None]] = {}  # soyad → o soyadı taşıyan tam adlar
    for p in found:
        words = value_key(p.finding.value).split() if p.finding.type == "kisi_adi" else []
        if len(words) >= 2:
            full_names.setdefault(words[-1], {})[" ".join(words)] = None
    out = []
    for t in sorted(spread, key=lambda t: t.finding.start):
        f = t.finding
        if rules.allow is not None and f.value in rules.allow:
            continue
        sources: tuple[str, ...] = ()
        if f.source == SOYAD_YAYMA:
            sources = tuple(full_names.get(value_key(f.value), ()))
        out.append(PasteFinding(f"p:{f.start}:{f.end}", f, "", sources))
    texts = replacements(found + out, rules, {p.id for p in out})
    return [dataclasses.replace(p, replacement=texts[p.id]) for p in out]


def replacements(findings: list[PasteFinding], rules: Rules, ids: set[str], table: bool = False) -> dict[str, str]:
    """`ids` içindeki bulguların yerine yazılacak metin (kimlik → metin), verilen kurallarla.

    Yayılan geçiş ve takma ad yöntemi, metni bulgunun kendi yazılışından değil aynı türdeki ilk eş değerden alır:
    "AYŞE YILMAZ" ve "Ayşe Yılmaz" aynı takma adı, özel kalıbın yayılan geçişi kalıbın kendi etiketini alır.
    `table`: ayraçlı tabloda her hücre kendi değerinden (dosya yolundaki gibi).
    """
    first: dict[tuple[str, str], Finding] = {}
    for spread in (False, True):
        for p in findings:
            if (p.finding.source in SPREAD_SOURCES) == spread:
                first.setdefault((p.finding.type, value_key(p.finding.value)), p.finding)
    out = {}
    for p in findings:
        if p.id in ids:
            f = p.finding
            if not table and (f.source in SPREAD_SOURCES or rules.method_for(f.type, f.source) == PSEUDONYM):
                f = first[(f.type, value_key(f.value))]
            out[p.id] = _text_replacement(f, rules, "txt", "utf-8")
    return out


def expand_excluded(findings: list[PasteFinding], excluded_ids: set[str], table: bool = False) -> set[str]:
    """Kullanıcının elediği bulgulara, aynı değerin öteki geçişlerini ekler (yazılış farkı önemsiz).

    Tek başına geçen soyad, geldiği tam adların hepsi elendiyse açılır; aynı soyadı taşıyan ve maskeli kalan
    başka biri varsa maskeli kalır. Yalnızca kullanıcı elemesi için: kural takımında kapalı türler buraya verilmez.
    `table`: ayraçlı tabloda eleme hücre hücredir ("95" yaşı elenince öteki satırların 95'i açılmaz).
    """
    if table:
        return set(excluded_ids)
    keys = {value_key(p.finding.value) for p in findings if p.id in excluded_ids}
    return {
        p.id for p in findings
        if value_key(p.finding.value) in keys or (p.sources and keys.issuperset(p.sources))
    }


def clean_text(text: str, findings: list[PasteFinding], excluded_ids: set[str] | None = None) -> str:
    """Bulguları yerine yazılacak metinle değiştirir (dışlananlar olduğu gibi kalır)."""
    excluded_ids = excluded_ids or set()
    out, pos = [], 0
    for p in sorted(findings, key=lambda x: x.finding.start):
        if p.id in excluded_ids:
            continue
        out.append(text[pos:p.finding.start])
        out.append(p.replacement)
        pos = p.finding.end
    out.append(text[pos:])
    return "".join(out)


def mask_paste(text: str, rules: Rules) -> tuple[str, list[PasteFinding]]:
    """Metnin tamamı maskeli hâli ve bulgular: kullanıcı elemesi olmadan, dosya okumadaki güvenceyle.

    Değerin öteki geçişleri de maskelidir (yayma, taramanın içinde) ve sonuç kaçak denetiminden geçer; işaretli
    bir değer hâlâ okunuyorsa PdfError (iletide yalnızca türler). Hiçbir şey diske yazılmaz.
    """
    from .textdoc import TextScan, _verify

    findings = sorted(scan_paste(text, rules), key=lambda p: p.finding.start)
    if any(b.finding.start < a.finding.end for a, b in zip(findings, findings[1:])):
        # clean_text iç içe bulguda dıştakinin sonunu geri yazardı.
        raise PdfError("Bulgular örtüşüyor; metin güvenle maskelenemedi")
    out = clean_text(text, findings)
    _verify(out, TextScan(text, "txt", "utf-8", findings), findings)
    return out, findings


def mask_filename(name: str, rules: Rules | None = None) -> str:
    """Dosya adındaki kişisel veriyi gizler: "Ayşe Yılmaz - dilekçe.pdf" -> "[AD SOYAD] - dilekçe.pdf".

    İşlem kaydında (yönetim paneli) belgenin ne olduğu anlaşılsın diye; klasör yolu atılır, uzantı
    korunur. Alt çizgi boşluk sayılır ("Mehmet_Demir") ve büyük-küçük harf yazımı da denenir.
    Bilinen sınır: Türkçe harfsiz küçük yazılmış adlar ("ayse yilmaz") her zaman bulunmaz.
    """
    import os
    import re

    rules = rules or Rules.from_dict(None)
    name = re.split(r"[\\/]", str(name or ""))[-1]
    name = "".join(ch for ch in name if ch.isprintable())[:160]
    kok, uzanti = os.path.splitext(name)
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", uzanti or ""):
        kok, uzanti = name, ""
    metin = re.sub(r"_+", " ", kok)
    bulgular: dict[tuple[int, int], PasteFinding] = {}
    for aday in (metin, metin.title()):
        for p in scan_paste(aday, rules):
            bulgular.setdefault((p.finding.start, p.finding.end), p)
    secilen, son = [], -1
    for (bas, bit), p in sorted(bulgular.items()):
        if bas >= son:
            secilen.append(p)
            son = bit
    return (clean_text(metin, secilen) + uzanti.lower()).strip()[:160]
