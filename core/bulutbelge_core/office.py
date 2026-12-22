"""Office belgeleri (Word .docx, PowerPoint .pptx, Excel .xlsx) için ortak motor.

Üçü de içinde XML dosyaları olan bir ZIP arşividir (Office Open XML). Metin,
biçime göre farklı öğelerdedir ama yapı aynıdır:

| Biçim      | "Birim" (birlikte taranan metin)          | Metin öğesi       |
|------------|-------------------------------------------|-------------------|
| Word       | paragraf `w:p`                            | `w:t`, `w:instrText` |
| PowerPoint | paragraf `a:p`, eski yorum `p:text`       | `a:t`             |
| Excel      | paylaşılan metin `si`, satır içi `is`, sayı hücresi `v`, yorum `text` | `t` |

Office bir cümleyi biçim değişikliklerinde parçalara (run) böler; bir TC
numarası bile "12345" + "678950" diye iki parçada olabilir. Bu yüzden her birim
bütün olarak taranır, bulgular sonra parçalara geri eşlenir ve değer
parçaların içinden silinir. Biçim, tablo, görsel, formül yapısı korunur.

Değer yalnızca görünen metinden değil, gizli yerlerden de silinir: izlenen
değişiklikte silinmiş metin, yorum yazarları (Word `people.xml` dahil), belge
özellikleri (`TitlesOfParts` taranır), bulgu içeren dış bağlantı hedefleri,
grafik önbellekleri (`c:strCache`/`c:numCache` taranır), Excel özet tablo (pivot)
önbelleği (kayıtlar boşaltılır, Excel açılışta yeniden oluşturur) ve gömülü
görsellerin EXIF/meta verisi (bulgu olmasa da). Kaçak denetimi arşivdeki TÜM XML parçalarının metnini ve
özniteliklerini okur; işaretli bir değer herhangi bir yerde kalmışsa dosya
yazılmaz.
"""

from __future__ import annotations

import bisect
import io
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .gecici import gecici_klasor
from .detect import HIGH, MEDIUM, Finding, detect
from .jsonmetin import anahtar, SOYAD_YAYMA, buyuk_harfli, soyad_kaynaklari, sozcuk_deseni, yayma_kaynagi
from .image import IMAGE_EXTS
from .loose import find_split_cells
from .pdf import OcrUnavailable, PdfError, _normalize, count_types, kalan_turler, ocr_refusal, unique_path
from .names import initials, name_hints
from . import tablo
from .rules import BLACKOUT, BLUR, INITIALS, KEEP_LAST4, LABEL, PSEUDONYM, Rules, kacak_iletisi, kacak_kabul
from .validators import digits_only

MAX_BYTES = 50 * 1024 * 1024
# ZIP bombasına karşı açılmış toplam boyut sınırı.
MAX_UNZIPPED = 300 * 1024 * 1024
BLACKOUT_TEXT = "█████"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
TC = "{http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments}"
C = "{http://schemas.openxmlformats.org/drawingml/2006/chart}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"
VT = "{http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

_PROPS_PARTS = ("docProps/core.xml", "docProps/app.xml", "docProps/custom.xml")
_APP_PERSONAL = {"Company", "Manager", "HyperlinkBase"}

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False, remove_blank_text=False)


@dataclass(frozen=True)
class OfficeFormat:
    name: str
    exts: frozenset[str]
    main_part: str
    text_parts: re.Pattern[str]
    units: tuple[str, ...]  # birlikte taranan öğeler
    texts: tuple[str, ...]  # birimin içindeki metin öğeleri
    separators: dict[str, str]  # sekme, satır sonu gibi öğeler → ayraç
    self_text: tuple[str, ...] = ()  # metni doğrudan kendisinde olan birimler
    removed: tuple[str, ...] = ()  # tamamen kaldırılan öğeler (izlenen silmeler)
    person_attrs: tuple[str, ...] = ()  # metin parçalarında boşaltılan kişi öznitelikleri
    people_parts: dict[str, tuple[str, ...]] = field(default_factory=dict)  # yazar listeleri: parça → öznitelikler
    people_texts: tuple[str, ...] = ()  # metni kişi adı olan öğeler (Excel yorum yazarları)


WORD = OfficeFormat(
    name="Word",
    exts=frozenset({".docx"}),
    main_part="word/document.xml",
    text_parts=re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes|comments|charts/chart\d+)\.xml$"),
    units=(W + "p",),
    texts=(W + "t", W + "instrText"),
    separators={W + "tab": "\t", W + "br": "\n", W + "cr": "\n"},
    removed=(W + "del", W + "moveFrom"),
    person_attrs=(W + "author", W + "initials"),
    # Yorum yazarlarının listesi: ad yorumlardaki gibi boşaltılır, kimlik (userId) taşıyan öğe kaldırılır.
    people_parts={"word/people.xml": (W15 + "author",)},
)

POWERPOINT = OfficeFormat(
    name="PowerPoint",
    exts=frozenset({".pptx"}),
    main_part="ppt/presentation.xml",
    text_parts=re.compile(
        r"^ppt/(slides/slide\d+|notesSlides/notesSlide\d+|slideLayouts/slideLayout\d+|slideMasters/slideMaster\d+|"
        r"comments/[^/]+|charts/chart\d+)\.xml$"
    ),
    units=(A + "p", P + "text"),
    texts=(A + "t",),
    separators={A + "br": "\n"},
    self_text=(P + "text",),
    people_parts={"ppt/commentAuthors.xml": ("name", "initials"), "ppt/authors.xml": ("name", "initials", "userId")},
)

EXCEL = OfficeFormat(
    name="Excel",
    exts=frozenset({".xlsx"}),
    main_part="xl/workbook.xml",
    # Yorumlar Excel'de xl/comments1.xml, bazı araçlarda xl/comments/comment1.xml olarak yazılır.
    text_parts=re.compile(
        r"^xl/(sharedStrings|worksheets/sheet\d+|comments\d*|comments/[^/]+|threadedComments/[^/]+|charts/chart\d+)\.xml$"
    ),
    units=(S + "si", S + "is", S + "v", S + "text", TC + "text"),
    texts=(S + "t",),
    separators={},
    self_text=(S + "v", TC + "text"),
    people_parts={"xl/persons/person.xml": ("displayName", "userId", "providerId")},
    people_texts=(S + "author",),
)

FORMATS = (WORD, POWERPOINT, EXCEL)

# Grafik parçası (Word, PowerPoint, Excel): başlık ve etiket metni (`a:p`) ile önbellekteki her değer (`c:v`:
# `c:strCache`, `c:numCache`, `c:strLit`, `c:numLit`, dizi adı) ayrı birim olarak aynı kurallarla taranır.
# Word ve PowerPoint'te gömülü çalışma kitabı maskeli kopyadan silindiği için grafik önbellekten çizilir;
# önbelleği boşaltmak grafiği yok ederdi. Sayı önbelleğinde maskelenen değerin noktası (`c:pt`) silinir.
CHART_PART = re.compile(r"^(word|ppt|xl)/charts/chart\d+\.xml$")
CHART = OfficeFormat(
    name="Grafik",
    exts=frozenset(),
    main_part="",
    text_parts=CHART_PART,
    units=(A + "p", C + "v"),
    texts=(A + "t",),
    separators={A + "br": "\n"},
    self_text=(C + "v",),
)

# Excel özet tablo (pivot) önbelleği: kayıtlar kaynak verinin tam kopyasıdır.
PIVOT_RECORDS = re.compile(r"^xl/pivotCache/pivotCacheRecords\d*\.xml$")
PIVOT_DEFINITION = re.compile(r"^xl/pivotCache/pivotCacheDefinition\d*\.xml$")


def part_format(fmt: OfficeFormat, name: str) -> OfficeFormat:
    """Parçanın birim tanımı: grafik parçaları biçimden bağımsız, diğerleri belgenin biçimi."""
    return CHART if CHART_PART.match(name) else fmt


def format_of(path: str | os.PathLike) -> OfficeFormat | None:
    ext = Path(path).suffix.lower()
    return next((f for f in FORMATS if ext in f.exts), None)


@dataclass
class _Segment:
    node: etree._Element | None  # metin öğesi; ayraç için None
    start: int
    text: str


@dataclass
class OfficeFinding:
    id: str
    finding: Finding
    replacement: str
    part: str
    unit: int  # parçadaki birim sırası


@dataclass
class OfficeScan:
    findings: list[OfficeFinding]
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- okuma


def open_zip(path: Path, fmt: OfficeFormat) -> zipfile.ZipFile:
    if not path.is_file():
        raise PdfError("Dosya bulunamadı")
    if path.stat().st_size > MAX_BYTES:
        raise PdfError(f"Dosya çok büyük; en fazla {MAX_BYTES // (1024 * 1024)} MB")
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        # Parolalı Office dosyası ZIP değil, şifreli OLE dosyasıdır; eski .doc/.xls/.ppt da öyle.
        with path.open("rb") as f:
            ole = f.read(8) == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
        if ole:
            raise PdfError(
                f"{fmt.name} dosyası eski ikili biçimde (.doc/.xls/.ppt) ya da parolalı; "
                f"desteklenmiyor. Office'te {fmt.name} (.docx/.xlsx/.pptx) olarak kaydedip deneyin"
            ) from None
        raise PdfError(f"{fmt.name} dosyası açılamadı (parolalı, bozuk ya da eski biçimde olabilir)") from None
    if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
        z.close()
        raise PdfError(f"{fmt.name} dosyasının içeriği beklenmeyecek kadar büyük")
    if fmt.main_part not in z.namelist():
        z.close()
        raise PdfError(f"Dosya bir {fmt.name} belgesi değil")
    return z


def parse(data: bytes) -> etree._Element:
    if b"<!DOCTYPE" in data[:2000]:
        raise PdfError("Belgede beklenmeyen DOCTYPE; güvenlik nedeniyle açılmadı")
    try:
        return etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError:
        raise PdfError("Belgenin içi bozuk") from None


def _is_unit(fmt: OfficeFormat, el: etree._Element) -> bool:
    if el.tag not in fmt.units:
        return False
    if el.tag == S + "v":
        # Excel: yalnızca sayı ve formül metni sonuçları; paylaşılan metin dizini (t="s") değil.
        return el.getparent() is not None and el.getparent().get("t") in (None, "n", "str")
    return True


def units(fmt: OfficeFormat, root: etree._Element) -> list[tuple[etree._Element, list[_Segment]]]:
    """Parçadaki birimler ve her birinin metin parçaları (belge sırasıyla)."""
    out = []
    unit_tags = set(fmt.units)
    for u in root.iter(*fmt.units):
        if not _is_unit(fmt, u):
            continue
        segments: list[_Segment] = []
        if u.tag in fmt.self_text:
            segments.append(_Segment(u, 0, u.text or ""))
        else:
            pos = 0
            for node in u.iter(*fmt.texts, *fmt.separators):
                # İç içe başka bir birime (metin kutusu içindeki paragraf) ait olan orada işlenir.
                owner = next((a for a in node.iterancestors() if a.tag in unit_tags), None)
                if owner is not u:
                    continue
                if node.tag in fmt.texts:
                    text = node.text or ""
                    segments.append(_Segment(node, pos, text))
                else:
                    text = fmt.separators[node.tag]
                    segments.append(_Segment(None, pos, text))
                pos += len(text)
        out.append((u, segments))
    return out


def unit_text(segments: list[_Segment]) -> str:
    return "".join(s.text for s in segments)


def _remove_tracked(fmt: OfficeFormat, root: etree._Element) -> int:
    removed = 0
    for tag in fmt.removed:
        for el in list(root.iter(tag)):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
                removed += 1
    return removed


def _replacement(f: Finding, rules: Rules) -> str:
    if rules.method_for(f.type, f.source) in (BLACKOUT, BLUR):
        # Office'te bulanık dolgu yok; ikisi de sabit uzunlukta karartma (uzunluk sızmasın).
        return BLACKOUT_TEXT
    return rules.replacement_for(f, ascii_only=False)


def load(z: zipfile.ZipFile, fmt: OfficeFormat, rules: Rules) -> tuple[dict[str, etree._Element], list[OfficeFinding], int]:
    roots: dict[str, etree._Element] = {}
    findings: list[OfficeFinding] = []
    removed = 0
    pending: list[tuple[str, int, str]] = []
    for name in sorted(z.namelist(), key=_reading_order(fmt)):
        if not fmt.text_parts.match(name):
            continue
        root = parse(z.read(name))
        removed += _remove_tracked(fmt, root)
        roots[name] = root
        for ui, (_u, segments) in enumerate(units(part_format(fmt, name), root)):
            text = unit_text(segments)
            if text.strip():
                pending.append((name, ui, text))
    # Belge düzeyi ad ipuçları (e-posta adreslerinden); ilk metin parçası belgenin başı sayılır.
    hints = name_hints([t for _n, _u, t in pending]) if rules.types["kisi_adi"].enabled else frozenset()
    for n, (name, ui, text) in enumerate(pending):
        for f in detect(text, rules, hints, lead=n == 0):
            findings.append(
                OfficeFinding(f"o:{name}:{ui}:{f.start}:{f.end}", f, _replacement(f, rules), name, ui)
            )
    if fmt is EXCEL and rules.column_rules:
        findings.extend(_sutun_bulgulari(fmt, roots, findings, rules))
    findings.extend(_yay(pending, findings, rules))
    if fmt is EXCEL:
        findings.extend(_split_cell_findings(fmt, roots, findings, rules))
    else:
        findings.extend(_split_table_findings(fmt, roots, findings, rules))
    return roots, findings, removed


def _yay(pending: list[tuple[str, int, str]], findings: list[OfficeFinding], rules: Rules) -> list[OfficeFinding]:
    """Değer yayma: bir birimde (paragraf, hücre) bulunan değerin, sözcük sınırına uyan öteki geçişleri de aynı
    türden bulgu olur (kaynak "yayma"; PDF ve JSON'daki karşılıkları pdf._yay, textdoc._yay).

    Değer bir hücrede etiketiyle bulunup başka hücrede ya da paragrafta bağlamsız geçince maskeli kopyada
    kalıyor, kaçak denetimi de dosyayı haklı olarak reddediyordu (28 Kasım personel belgeleri denemesi).
    Bütün birimler tek metinde birleştirilip her değer bir kez aranır; birim sınırını aşan eşleşme alınmaz.
    """
    kaynak: dict[tuple[str, ...], OfficeFinding] = {}
    for f in findings:
        v = f.finding.value
        if len(_normalize(v)) < 3 or _normalize(v) in _normalize(f.replacement):
            continue
        k = anahtar(v)
        if k and (k not in kaynak or len(v) > len(kaynak[k].finding.value)):
            kaynak[k] = f
    if not kaynak:
        return []
    baslar: list[int] = []
    parcalar: list[str] = []
    pos = 0
    for _name, _ui, text in pending:
        baslar.append(pos)
        parcalar.append(text)
        pos += len(text) + 1
    hepsi = "\x00".join(parcalar)
    dolu: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for f in findings:
        dolu.setdefault((f.part, f.unit), []).append((f.finding.start, f.finding.end))
    out: list[OfficeFinding] = []
    for f0 in sorted(kaynak.values(), key=lambda f: len(f.finding.value), reverse=True):
        desen = sozcuk_deseni(f0.finding.value)
        if not desen:
            continue
        for m in re.finditer(desen, hepsi, re.IGNORECASE):
            i = bisect.bisect_right(baslar, m.start()) - 1
            name, ui, text = pending[i]
            s, e = m.start() - baslar[i], m.end() - baslar[i]
            if e > len(text):
                continue
            araliklar = dolu.setdefault((name, ui), [])
            if any(a < e and s < b for a, b in araliklar):
                continue
            araliklar.append((s, e))
            yeni = Finding(f0.finding.type, s, e, text[s:e], f0.finding.confidence, yayma_kaynagi(f0.finding))
            out.append(OfficeFinding(f"o:{name}:{ui}:{s}:{e}", yeni, _replacement(yeni, rules), name, ui))
    for soyad, f0 in soyad_kaynaklari(findings):
        for m in re.finditer(r"(?<!\w)" + re.escape(soyad) + r"(?!\w)", hepsi, re.IGNORECASE):
            if not buyuk_harfli(m.group()):
                continue
            i = bisect.bisect_right(baslar, m.start()) - 1
            name, ui, text = pending[i]
            s, e = m.start() - baslar[i], m.end() - baslar[i]
            araliklar = dolu.setdefault((name, ui), [])
            if e > len(text) or any(a < e and s < b for a, b in araliklar):
                continue
            araliklar.append((s, e))
            yeni = Finding("kisi_adi", s, e, text[s:e], f0.finding.confidence, SOYAD_YAYMA)
            out.append(OfficeFinding(f"o:{name}:{ui}:{s}:{e}", yeni, _replacement(yeni, rules), name, ui))
    return out


SPLIT_NOTE = "hücreler arası bölünmüş değer"


def _col_number(ref: str) -> int:
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n


def _split_cell_findings(
    fmt: OfficeFormat, roots: dict[str, etree._Element], existing: list[OfficeFinding], rules: Rules
) -> list[OfficeFinding]:
    """Yan yana hücrelere bölünmüş TC/IBAN/telefon.

    Satırdaki ardışık sütunların metni birleştirilir; bulunan değerin her hücresi (paylaşılan metin
    hücresiyse o metin) kendi bulgusu olur. Hücre başına bir bulgu: kullanıcı hücreleri ayrı seçebilir.
    """
    shared = roots.get("xl/sharedStrings.xml")
    shared_texts = {
        i: unit_text(segs) for i, (_u, segs) in enumerate(units(fmt, shared))
    } if shared is not None else {}
    out: list[OfficeFinding] = []
    seen = {f.id for f in existing}
    for name, root in roots.items():
        if not re.match(r"^xl/worksheets/sheet\d+\.xml$", name):
            continue
        sheet_units = units(fmt, root)  # elemanlar canlı kalsın (lxml vekilleri)
        index = {u: i for i, (u, _s) in enumerate(sheet_units)}
        for row in root.iter(S + "row"):
            run: list[tuple[int, str, int, str]] = []  # (sütun, parça, birim sırası, birim metni)
            groups: list[list[tuple[int, str, int, str]]] = []
            for c in row.iter(S + "c"):
                t = c.get("t")
                v = c.find(S + "v")
                cell: tuple[str, int, str] | None = None
                if t == "s" and v is not None and (v.text or "").strip().isdigit():
                    k = int(v.text)
                    if k in shared_texts:
                        cell = ("xl/sharedStrings.xml", k, shared_texts[k])
                elif t in (None, "n", "str") and v is not None and v in index:
                    cell = (name, index[v], v.text or "")
                elif t == "inlineStr" and c.find(S + "is") is not None and c.find(S + "is") in index:
                    is_ = c.find(S + "is")
                    cell = (name, index[is_], "".join(x.text or "" for x in is_.iter(S + "t")))
                col = _col_number(c.get("r", ""))
                if cell is None or not col or (run and col != run[-1][0] + 1):
                    if run:
                        groups.append(run)
                    run = []
                    if cell is None or not col:
                        continue
                run.append((col, *cell))
            if run:
                groups.append(run)
            for grp in groups:
                if len(grp) < 2:
                    continue
                for kind, i, j, _conf in find_split_cells([g[3] for g in grp]):
                    if not rules.types[kind].enabled:
                        continue
                    for _col, part, ui, text in grp[i : j + 1]:
                        fid = f"o:{part}:{ui}:0:{len(text)}"
                        if fid in seen or any(f.part == part and f.unit == ui for f in existing + out):
                            continue
                        seen.add(fid)
                        f = Finding(kind, 0, len(text), text, MEDIUM, SPLIT_NOTE)
                        out.append(OfficeFinding(fid, f, _replacement(f, rules), part, ui))
    return out


def _baslik_satiri(cells: list[tuple[int, str]], rules: Rules) -> int | None:
    """(satır, metin) hücrelerinden başlık satırı: ilk 15 dolu satır içinde sütun sözlüğüyle en çok eşleşen
    satır; hiçbiri eşleşmezse ilk dolu satır (bkz. _apply_column_rules)."""
    filled = sorted({row for row, text in cells if text.strip()})
    if not filled:
        return None
    adaylar = filled[:15]
    eslesen = {r: sum(1 for row, text in cells if row == r and rules.column_type(text)) for r in adaylar}
    return max(adaylar, key=lambda r: (eslesen[r], -r)) if any(eslesen.values()) else filled[0]


def _sutun_bulgulari(
    fmt: OfficeFormat, roots: dict[str, etree._Element], existing: list[OfficeFinding], rules: Rules
) -> list[OfficeFinding]:
    """Başlığı sütun sözlüğüyle eşleşen sütunlardaki metin hücreleri tarama sırasında bulgu olur (kaynak "sütun").

    Sütun kuralı yalnızca maskeleme anında hücreyi değiştiriyordu; değer bulgu listesine girmediği için aynı
    adın açıklama sütunundaki geçişi (yayma) ve soyadı kalıyordu (28 Kasım personel belgeleri denemesi).
    Sayı hücreleri (tarih seri numarası) burada alınmaz; onları maskeleme anındaki sütun kuralı değiştirir.
    """
    shared = roots.get("xl/sharedStrings.xml")
    shared_texts = {i: unit_text(segs) for i, (_u, segs) in enumerate(units(fmt, shared))} if shared is not None else {}
    dolu_birim = {(f.part, f.unit) for f in existing}
    out: list[OfficeFinding] = []
    for name, root in roots.items():
        if not re.match(r"^xl/worksheets/sheet\d+\.xml$", name):
            continue
        sheet_units = units(fmt, root)
        index = {u: i for i, (u, _s) in enumerate(sheet_units)}
        hucreler: list[tuple[int, int, str, int, str]] = []  # (satır, sütun, parça, birim, metin)
        for c in root.iter(S + "c"):
            m = re.fullmatch(r"([A-Z]+)(\d+)", c.get("r") or "")
            if not m:
                continue
            t, v = c.get("t"), c.find(S + "v")
            if t == "s" and v is not None and (v.text or "").strip().isdigit() and int(v.text) in shared_texts:
                hucre = ("xl/sharedStrings.xml", int(v.text), shared_texts[int(v.text)])
            elif t == "inlineStr" and c.find(S + "is") is not None and c.find(S + "is") in index:
                is_ = c.find(S + "is")
                hucre = (name, index[is_], "".join(x.text or "" for x in is_.iter(S + "t")))
            elif t == "str" and v is not None and v in index:
                hucre = (name, index[v], v.text or "")
            else:
                continue  # sayı ve boş hücre
            hucreler.append((int(m.group(2)), _col_index(m.group(1)), *hucre))
        baslik = _baslik_satiri([(r, txt) for r, _c, _p, _u, txt in hucreler], rules)
        if baslik is None:
            continue
        turler = {col: rules.column_type(txt) for r, col, _p, _u, txt in hucreler if r == baslik}
        for r, col, part, ui, txt in hucreler:
            tur = turler.get(col)
            if r <= baslik or not tur or not txt.strip() or (part, ui) in dolu_birim:
                continue
            dolu_birim.add((part, ui))
            f = Finding(tur, 0, len(txt), txt, HIGH, "sütun")
            out.append(OfficeFinding(f"o:{part}:{ui}:0:{len(txt)}", f, _replacement(f, rules), part, ui))
    return out


def _split_table_findings(
    fmt: OfficeFormat, roots: dict[str, etree._Element], existing: list[OfficeFinding], rules: Rules
) -> list[OfficeFinding]:
    """Word/PowerPoint tablosunda yan yana hücrelere bölünmüş TC/IBAN/telefon.

    Excel'deki gibi: satırdaki ardışık hücrelerin metni birleştirilip doğrulanır. Hücre başına tek dolu
    paragraf aranır (bulgu o paragrafın tamamıdır); birden çok dolu paragraflı hücre diziyi keser.
    """
    ns = W if fmt is WORD else A
    out: list[OfficeFinding] = []
    seen = {(f.part, f.unit) for f in existing}
    for name, root in roots.items():
        unit_list = units(part_format(fmt, name), root)
        index = {u: (i, unit_text(s)) for i, (u, s) in enumerate(unit_list)}
        for row in root.iter(ns + "tr"):
            groups: list[list[tuple[int, str]]] = []
            run: list[tuple[int, str]] = []
            for cell in row.iterchildren(ns + "tc"):
                dolu = [index[p] for p in cell.iter(*fmt.units) if p in index and index[p][1].strip()]
                if len(dolu) != 1:
                    if run:
                        groups.append(run)
                    run = []
                    continue
                run.append(dolu[0])
            if run:
                groups.append(run)
            for grp in groups:
                if len(grp) < 2:
                    continue
                for kind, i, j, _conf in find_split_cells([t for _u, t in grp]):
                    if not rules.types[kind].enabled:
                        continue
                    for ui, text in grp[i : j + 1]:
                        if (name, ui) in seen:
                            continue
                        seen.add((name, ui))
                        f = Finding(kind, 0, len(text), text, MEDIUM, SPLIT_NOTE)
                        out.append(OfficeFinding(f"o:{name}:{ui}:0:{len(text)}", f, _replacement(f, rules), name, ui))
    return out


def _reading_order(fmt: OfficeFormat):
    """Parçaların okunma sırası: ana metin, sonra notlar, en son yorumlar.

    Takma adlar bu sırayla numaralanır; listedeki ilk kişi "Kişi-1" olsun, yorumdaki kişi değil.
    """

    def key(name: str) -> tuple:
        low = name.lower()
        return (name != fmt.main_part, "comment" in low, "notes" in low, _natural(name))

    return key


def _natural(name: str) -> list:
    """slide2 < slide10 sıralaması."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", name)]


def warnings_for(z: zipfile.ZipFile, fmt: OfficeFormat, roots: dict[str, etree._Element], removed: int) -> list[str]:
    names = z.namelist()
    out = []
    media = [n for n in names if "/media/" in n]
    unscanned = [n for n in media if not _is_scannable_media(n)]
    if unscanned:
        kinds = ", ".join(sorted({(Path(n).suffix.lstrip(".") or "?").upper() for n in unscanned}))
        out.append(
            f"Belgede taranamayan {len(unscanned)} görsel var ({kinds}): içlerindeki yazı ve yüzler taranmadı, "
            "maskeli kopyada olduğu gibi kalır. Kendiniz kontrol edin; gerekirse belgeyi PDF'e çevirip "
            "“Alan seç” ile maskeleyin."
        )
    if removed:
        out.append("Belgede izlenen değişiklik var. Silinmiş metin maskeli kopyada tamamen kaldırılır.")
    if any("/embeddings/" in n for n in names):
        out.append("Belgede gömülü dosya (başka bir belge ya da tablo) var; içi taranmaz, maskeli kopyada silinir.")
    charts = [n for n in names if CHART_PART.match(n)]
    if charts:
        out.append(
            f"Belgede {len(charts)} grafik var. Grafikteki başlık, etiket ve önbellek değerleri de taranır; "
            "maskelenen sayı değerleri grafikte boş görünür."
        )
    if any("comment" in n.lower() for n in roots):
        out.append("Belgede yorum var. Yorumlar da taranır; yorum yazarlarının adı silinir.")
    if fmt is EXCEL:
        hidden = hidden_sheets(z)
        if hidden:
            out.append(
                f"Çalışma kitabında {len(hidden)} gizli / çok gizli sayfa var; içleri taranır "
                "(dışa aktarımda görünür yapmak için Excel güvenlik seçeneğini kullanabilirsiniz)."
            )
        pivots = [n for n in names if PIVOT_DEFINITION.match(n)]
        if pivots:
            out.append(
                f"Çalışma kitabında {len(pivots)} özet tablo (pivot) önbelleği var. Maskeli kopyada önbellek kayıtları "
                "silinir, önbellekteki değerler taranır; Excel tabloyu açılışta maskeli veriden yeniden oluşturur."
            )
        out.append(
            "Excel'de tarih biçimli hücreler (doğum tarihi gibi) sayı olarak saklanır ve bu türde bulunamaz; "
            "gerekirse sütunu metin olarak kaydedin."
        )
    return out


def _is_scannable_media(name: str) -> bool:
    return "/media/" in name and Path(name).suffix.lower() in IMAGE_EXTS


def _media_findings(data: bytes, suffix: str, rules: Rules) -> list | None:
    """Gömülü görseli görsel dosya gibi tarar (yüz + OCR); açılamazsa None.

    Görsel yalnızca geçici klasöre yazılır, iş bitince silinir.
    """
    from .pdf import scan_pdf

    with gecici_klasor("bb-gorsel-") as tmp:
        src = Path(tmp) / f"g{suffix}"
        src.write_bytes(data)
        try:
            return scan_pdf(src, rules).findings
        except Exception:
            return None


def _mask_media(data: bytes, suffix: str, rules: Rules, require_ocr: bool = True) -> tuple[bytes, int, bool]:
    """Görseli maskeler: (yeni veri, maskelenen sayısı, taranabildi mi).

    Bulgu yoksa görsel yeniden kodlanmaz (kalite bozulmasın) ama EXIF/meta verisi silinir.
    """
    from .image import ImageError, strip_metadata
    from .pdf import mask_pdf

    found = _media_findings(data, suffix, rules)
    if found is None:
        return data, 0, False
    if not found:
        try:
            return strip_metadata(data, suffix), 0, True
        except ImageError:
            # Meta verisi silinemeyen görsel kopyaya girmez (konum, cihaz, yazar bilgisi kalmasın).
            raise PdfError("Belgedeki bir görselin meta verisi (EXIF) silinemedi. Dosya yazılmadı.") from None
    with gecici_klasor("bb-gorsel-") as tmp:
        src = Path(tmp) / f"g{suffix}"
        src.write_bytes(data)
        try:
            res = mask_pdf(src, Path(tmp) / f"c{suffix}", rules, require_ocr=require_ocr)
        except Exception:
            # Maskelenemeyen görsel kopyaya girmez (değer görselde kalmasın).
            raise PdfError("Belgedeki bir görselde bulgu var ama görsel maskelenemedi. Dosya yazılmadı.") from None
        return Path(res.target).read_bytes(), len(found), True


def _media_warnings(scanned: int, masked: int, failed: int) -> list[str]:
    from .ocr import ocr_available

    out = []
    if masked:
        out.append(
            f"Belgedeki görsellerde {masked} bulgu (yüz, görsel içindeki yazı) bulundu ve maskeli kopyada silindi. "
            "Görsel bulguları ayrı ayrı onaylanmaz; sonucu maskeli kopyada kontrol edin."
        )
    if scanned and not ocr_available():
        out.append(
            "Belgedeki görsellerde yazı okunamadı (OCR dil dosyaları kurulu değil); yalnızca yüz tarandı. "
            "OCR kullanılamadan maskeli kopya yazılmaz; BulutBelge'yi yeniden kurun."
        )
    if failed:
        out.append(f"Belgede {failed} görsel açılamadı; taranmadı ve kopyada olduğu gibi kaldı.")
    return out


def scan(path: str | os.PathLike, fmt: OfficeFormat, rules: Rules) -> OfficeScan:
    with open_zip(Path(path), fmt) as z:
        roots, findings, removed = load(z, fmt, rules)
        warnings = warnings_for(z, fmt, roots, removed)
        found = failed = scanned = 0
        for name in z.namelist():
            if not _is_scannable_media(name):
                continue
            res = _media_findings(z.read(name), Path(name).suffix.lower(), rules)
            if res is None:
                failed += 1
                continue
            scanned += 1
            found += len(res)
        warnings += _media_warnings(scanned, found, failed)
    return OfficeScan(findings, warnings)


# ---------------------------------------------------------------- maskeleme


def _apply(fmt: OfficeFormat, roots: dict[str, etree._Element], included: list[OfficeFinding]) -> None:
    by_unit: dict[tuple[str, int], list[OfficeFinding]] = {}
    for f in included:
        by_unit.setdefault((f.part, f.unit), []).append(f)
    for part, root in roots.items():
        all_units = units(part_format(fmt, part), root)
        for (p, ui), items in by_unit.items():
            if p == part:
                el, segments = all_units[ui]
                _apply_unit(segments, items)
                if el.tag == S + "v":
                    _number_to_text(el)
                elif el.tag == C + "v":
                    _chart_number_point(el)


def _chart_number_point(v: etree._Element) -> None:
    """Grafik sayı önbelleğinde maskelenen değer sayı olamaz: nokta (`c:pt`) silinir, grafikte boş görünür."""
    pt = v.getparent()
    if pt is None or pt.tag != C + "pt" or pt.getparent() is None:
        return
    if pt.getparent().tag not in (C + "numCache", C + "numLit"):
        return
    try:
        float(v.text or "")
    except ValueError:
        pt.getparent().remove(pt)


def _apply_unit(segments: list[_Segment], items: list[OfficeFinding]) -> None:
    # Her metin öğesi için düzenlemeler: (yerel başlangıç, yerel bitiş, yeni metin).
    edits: dict[int, list[tuple[int, int, str]]] = {}
    for f in items:
        start, end = f.finding.start, f.finding.end
        first = True
        for i, seg in enumerate(segments):
            s, e = max(start, seg.start), min(end, seg.start + len(seg.text))
            if s >= e or seg.node is None:
                continue
            edits.setdefault(i, []).append((s - seg.start, e - seg.start, f.replacement if first else ""))
            first = False
    for i, changes in edits.items():
        node = segments[i].node
        text = node.text or ""
        for s, e, new in sorted(changes, reverse=True):
            text = text[:s] + new + text[e:]
        node.text = text
        if node.tag in (W + "t", S + "t"):
            node.set(XML_SPACE, "preserve")


def _number_to_text(v: etree._Element) -> None:
    """Maskelenen Excel sayı hücresini metin hücresine çevirir (sayı yerine "█████" yazılamaz).

    Hücrede formül varsa o da kaldırılır; aksi hâlde Excel açılışta değeri yeniden hesaplardı.
    """
    cell = v.getparent()
    text = v.text or ""
    cell.remove(v)
    for f in cell.findall(S + "f"):
        cell.remove(f)
    cell.set("t", "inlineStr")
    is_ = etree.SubElement(cell, S + "is")
    t = etree.SubElement(is_, S + "t")
    t.text = text
    t.set(XML_SPACE, "preserve")


def _scrub_people(fmt: OfficeFormat, root: etree._Element) -> None:
    for el in root.iter():
        for attr in fmt.person_attrs:
            if attr in el.attrib:
                el.set(attr, "")
        if el.tag in fmt.people_texts:
            el.text = ""


_TEXT_ATTRS = frozenset({"descr", "title", "tooltip", "alt", "caption"})  # name/label yapıyı bozabilir (sayfa adı, tanımlı ad)


def _sweep_attributes(roots: dict[str, etree._Element], included: list[OfficeFinding], rules: Rules) -> None:
    """Öznitelik değerlerinde (görsel alternatif metni `descr`, köprü ipucu `tooltip` vb.) kalan değerleri değiştirir.

    Bulgular metin öğelerinde uygulanır; aynı değer bir özniteliğin içinde de geçebilir ve orada kalırdı
    (gizli-word.docx görsel alternatif metni). Metin öznitelikleri ayrıca taranır. Her bulgunun değeri, bulunduğu yerin yerine
    konan metinle aynı biçimde değiştirilir; uzun değerler önce.
    """
    pairs = _value_pairs(included)
    for root in roots.values():
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            for key, val in list(el.attrib.items()):
                new = val
                for old, repl in pairs:
                    if old in new:
                        new = new.replace(old, repl)
                # Metin taşıyan özniteliklerde (alternatif metin, köprü ipucu) bu değerlerin dışında da kişisel bilgi olabilir.
                if etree.QName(key).localname in _TEXT_ATTRS and len(new) >= 6:
                    for f in sorted(detect(new, rules), key=lambda f: -f.start):
                        new = new[: f.start] + _replacement(f, rules) + new[f.end :]
                if new != val:
                    el.set(key, new)


def _scrub_people_part(attrs: tuple[str, ...], data: bytes) -> bytes:
    root = parse(data)
    for el in root.iter():
        for a in attrs:
            if a in el.attrib:
                el.set(a, "")
    for el in list(root.iter(W15 + "presenceInfo")):
        el.getparent().remove(el)  # Word people.xml: hesap kimliği (userId, providerId)
    return _dump(root)


def _mask_free_text(text: str, rules: Rules, pairs: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Gizli bir yerdeki serbest metni maskeler: önce belgede bulunan değerler, sonra metnin kendi taraması.

    (yeni metin, metinde bulunan özgün değerler) döner; değerler kaçak denetimine eklenir.
    """
    new, found = text, []
    for old, repl in pairs:
        if old in new:
            new = new.replace(old, repl)
            found.append(old)
    for f in sorted(detect(new, rules), key=lambda f: -f.start):
        found.append(f.value)
        new = new[: f.start] + _replacement(f, rules) + new[f.end :]
    return new, found


def _value_pairs(included: list[OfficeFinding]) -> list[tuple[str, str]]:
    """Bulunan değer → yerine yazılan metin; uzun değerler önce (kısa değer uzunun içini bozmasın)."""
    return sorted(
        {(f.finding.value, f.replacement) for f in included if len(f.finding.value) >= 3 and f.finding.value != f.replacement},
        key=lambda p: -len(p[0]),
    )


def _scrub_props(name: str, data: bytes, rules: Rules, pairs: list[tuple[str, str]]) -> tuple[bytes, list[str]]:
    """Belge özelliklerini temizler; (yeni veri, `TitlesOfParts` metninde bulunan özgün değerler) döner.

    `TitlesOfParts` (sayfa, slayt, bölüm adları) boşaltılmaz (Office sayılarını `HeadingPairs` ile eşler);
    metinleri aynı kurallarla taranıp maskelenir.
    """
    root = parse(data)
    found: list[str] = []
    if name == "docProps/custom.xml":
        # Özel özellikler tamamen kaldırılır: yalnızca değeri boşaltmak, türlü değerde (`vt:i4`, `vt:bool`,
        # `vt:filetime`) dosyayı geçersiz bırakıyordu (Excel onarım ister, openpyxl açamaz; 28 Kasım personel
        # belgeleri denemesi). Boş `Properties` kökü geçerlidir.
        for el in list(root):
            root.remove(el)
        return _dump(root), found
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        local = etree.QName(el).localname
        if name == "docProps/core.xml" and local not in ("coreProperties", "created", "modified"):
            el.text = ""
        elif name == "docProps/app.xml" and local in _APP_PERSONAL:
            el.text = ""
    if name == "docProps/app.xml":
        for titles in root.iter("{*}TitlesOfParts"):
            for el in titles.iter(VT + "lpstr", VT + "lpwstr"):
                if el.text and el.text.strip():
                    el.text, values = _mask_free_text(el.text, rules, pairs)
                    found += values
    return _dump(root), found


# ---------------------------------------------------------------- Excel özet tablo (pivot) önbelleği


def _empty_pivot_records(data: bytes) -> bytes:
    """Önbellek kayıtları (kaynak verinin kopyası) boşaltılır; kök öğe kalır, `count` sıfırlanır."""
    root = parse(data)
    for child in list(root):
        root.remove(child)
    root.set("count", "0")
    return _dump(root)


def _mask_pivot_definition(data: bytes, rules: Rules, pairs: list[tuple[str, str]]) -> tuple[bytes, list[str]]:
    """Önbellek tanımı: açılışta yenileme işaretlenir, alan öğeleri (`sharedItems`) taranıp maskelenir.

    Son yenileyen kullanıcının adı (`refreshedBy`) silinir. Öğeler silinmez (özet tablo onlara sırayla başvurur): metin öğesi maskeli metne çevrilir, bulgu taşıyan
    sayı öğesi 0 olur; maskeden sonra aynı kalan metinler ayırt edilir (Excel yinelenen öğeyi onarmaya kalkmasın).
    En küçük/en büyük değer öznitelikleri bulgu taşıyorsa silinir (isteğe bağlıdır). Excel açılışta tabloyu
    maskeli hücrelerden yeniden oluşturur.
    """
    root = parse(data)
    root.set("refreshOnLoad", "1")
    root.attrib.pop("refreshedBy", None)  # son yenileyen kullanıcının adı
    if root.get("recordCount") is not None:
        root.set("recordCount", "0")  # kayıtlar boşaltıldı
    found: list[str] = []
    for shared in root.iter(S + "sharedItems"):
        for attr in ("minValue", "maxValue", "minDate", "maxDate"):
            value = shared.get(attr)
            if value and _mask_free_text(value, rules, pairs)[1]:
                found += _mask_free_text(value, rules, pairs)[1]
                del shared.attrib[attr]
        seen: dict[str, int] = {}
        for item in shared:
            value = item.get("v")
            if not value or item.tag not in (S + "s", S + "n"):
                continue
            new, values = _mask_free_text(value, rules, pairs)
            if not values:
                seen[value] = seen.get(value, 0) + 1
                continue
            found += values
            if item.tag == S + "n":
                item.set("v", "0")
                continue
            n = seen.get(new, 0) + 1
            seen[new] = n
            item.set("v", new if n == 1 else f"{new} ({n})")
    return _dump(root), found


def _is_thumbnail(name: str) -> bool:
    return name.startswith("docProps/thumbnail.")


def _drop_thumbnail_rels(data: bytes) -> bytes:
    """Kök ilişkilerden docProps/thumbnail.* hedefli ilişkiyi kaldırır."""
    root = parse(data)
    for rel in list(root):
        if _is_thumbnail(rel.get("Target", "").lstrip("/")):
            root.remove(rel)
    return _dump(root)


def _scrub_rels(data: bytes, rules: Rules) -> bytes:
    """Dış bağlantı hedeflerinde (mailto:, web adresi) bulgu varsa hedefi kaldırır."""
    root = parse(data)
    for rel in root:
        if rel.get("TargetMode") == "External" and detect(rel.get("Target", ""), rules):
            rel.set("Target", "#")
    return _dump(root)


# ---------------------------------------------------------------- aktif içerik

# Maskeli kopyada bulunmaması gereken parçalar: makro, OLE/gömülü nesne, ActiveX, dış çalışma kitabı bağlantıları.
_AKTIF_PARCA = re.compile(
    r"(^|/)(vbaProject\.bin|vbaData\.xml|vbaProjectSignature\.bin|[^/]*\.vml|[^/]*\.wll)$|"
    r"/(embeddings|activeX|externalLinks|customUI|oleObjects)/|^(customUI)/",
    re.IGNORECASE,
)
# Bu ilişki türleri (son bölüm) bağlantı hedefi dış olsun ya da olmasın atılır; köprüler (hyperlink) kalır.
_AKTIF_ILISKI = (
    "vbaproject", "vbaprojectsignature", "oleobject", "package", "activexcontrol", "activexcontrolbinary",
    "externallink", "externallinkpath", "attachedtemplate", "subdocument", "frame", "customui", "extensibility",
    "ole", "control", "macrosheet", "dialogsheet", "vbadata",
)
# Makro etkin ana parça içerik türleri → makrosuz karşılığı.
_MAKROSUZ_TUR = {
    "application/vnd.ms-word.document.macroenabled.main+xml":
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml",
    "application/vnd.ms-word.template.macroenabledtemplate.main+xml":
        "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
    "application/vnd.ms-excel.sheet.macroenabled.main+xml":
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
    "application/vnd.ms-excel.template.macroenabled.main+xml":
        "application/vnd.openxmlformats-officedocument.spreadsheetml.template.main+xml",
    "application/vnd.ms-powerpoint.presentation.macroenabled.main+xml":
        "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml",
    "application/vnd.ms-powerpoint.slideshow.macroenabled.main+xml":
        "application/vnd.openxmlformats-officedocument.presentationml.slideshow.main+xml",
}
# Gövdeden atılan öğeler (yerel adlarıyla): gömülü nesne, ActiveX denetimi, dış kitap başvurusu, ekli şablon,
# alanların otomatik güncellenmesi.
_AKTIF_OGE = frozenset(
    {"object", "OLEObject", "control", "oleObj", "oleObjects", "controls", "externalReferences", "attachedTemplate",
     "updateFields"}
)
_ALAN_RISKLI = re.compile(r"^\s*(DDE|DDEAUTO|LINK|INCLUDETEXT|INCLUDEPICTURE|IMPORT|AUTOTEXT)\b", re.IGNORECASE)
_AKTIF_XML = re.compile(
    r"^(word/[^/]+|xl/workbook|xl/worksheets/[^/]+|ppt/slides/[^/]+|ppt/presentation)\.xml$"
)


def _aktif_parca_mi(name: str) -> bool:
    return bool(_AKTIF_PARCA.search(name))


def _aktif_oge_temizle(root: etree._Element) -> bool:
    """Gövdeden gömülü nesne/ActiveX/dış başvuru öğelerini ve riskli alan kodlarını atar; değişirse True."""
    changed = False
    for el in list(root.iter()):
        if not isinstance(el.tag, str):
            continue
        local = etree.QName(el).localname
        if local in _AKTIF_OGE and el.getparent() is not None:
            _kaldir(el)
            changed = True
        elif local == "instrText" and el.text and _ALAN_RISKLI.match(el.text):
            el.text = ""
            changed = True
    return changed


def _kaldir(el: etree._Element) -> None:
    parent = el.getparent()
    tail = el.tail
    if tail:
        prev = el.getprevious()
        if prev is not None:
            prev.tail = (prev.tail or "") + tail
        else:
            parent.text = (parent.text or "") + tail
    parent.remove(el)


def _aktif_rels(data: bytes) -> bytes:
    """İlişkilerden makro, OLE, ActiveX, dış bağlantı ve şablon ilişkilerini atar; köprüler kalır."""
    root = parse(data)
    for rel in list(root):
        kind = rel.get("Type", "").rsplit("/", 1)[-1].lower()
        target = rel.get("Target", "")
        if kind in _AKTIF_ILISKI or (
            rel.get("TargetMode") != "External" and _aktif_parca_mi(target.lstrip("/").replace("../", ""))
        ):
            root.remove(rel)
    return _dump(root)


def _aktif_content_types(data: bytes, dropped: set[str]) -> bytes:
    root = parse(data)
    for el in list(root):
        part = el.get("PartName", "").lstrip("/")
        if part and (part in dropped or _aktif_parca_mi(part)):
            root.remove(el)
            continue
        ct = el.get("ContentType", "")
        if ct.lower() in _MAKROSUZ_TUR:
            el.set("ContentType", _MAKROSUZ_TUR[ct.lower()])
        elif "macroenabled" in ct.lower() or "vbaproject" in ct.lower():
            root.remove(el)
    return _dump(root)


def aktif_icerik_kaldi(data: bytes) -> list[str]:
    """Maskeli Office baytlarında hâlâ duran aktif içerik izlerini listeler (doğrulama; boş liste = temiz)."""
    kalan = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if _aktif_parca_mi(name):
                kalan.append(name)
            elif name.endswith(".rels"):
                for rel in parse(z.read(name)):
                    if rel.get("Type", "").rsplit("/", 1)[-1].lower() in _AKTIF_ILISKI:
                        kalan.append(f"{name}:{rel.get('Id')}")
            elif name == "[Content_Types].xml" and b"macroEnabled" in z.read(name):
                kalan.append(name)
    return kalan



def _manual_method(rules: Rules) -> str:
    method = rules.method_for("elle") if "elle" in rules.types else BLACKOUT
    return LABEL if method == LABEL else BLACKOUT


def line_replacement(text: str, method: str, rules: Rules) -> str:
    """Elle seçilen satır/sütundaki bir hücrenin yerine yazılacak metin."""
    if method == LABEL:
        return "[GIZLI]"
    if method == KEEP_LAST4:
        d = digits_only(text)
        return "**** " + d[-4:] if len(d) > 4 else "****"
    if method == INITIALS:
        return initials(text) if text.strip() else BLACKOUT_TEXT
    if method == PSEUDONYM:
        if rules.pseudonyms is None:
            raise PdfError("Takma ad için önce özel ifade kasasının kilidini açın")
        return rules.pseudonyms.label("elle", text) if text.strip() else BLACKOUT_TEXT
    return BLACKOUT_TEXT


def _cell_text(c: etree._Element, shared: list[str]) -> str:
    t, v = c.get("t"), c.find(S + "v")
    if t == "s" and v is not None and (v.text or "").isdigit() and int(v.text) < len(shared):
        return shared[int(v.text)]
    if t == "inlineStr" and c.find(S + "is") is not None:
        return "".join(x.text or "" for x in c.find(S + "is").iter(S + "t"))
    return (v.text or "") if v is not None else ""


def _blank_unused_shared(roots: dict[str, etree._Element]) -> None:
    """Hiçbir hücrenin kullanmadığı paylaşılan metinleri boşaltır (silinen değer dosyada kalmasın)."""
    shared = roots.get("xl/sharedStrings.xml")
    if shared is None:
        return
    used: set[int] = set()
    for name, root in roots.items():
        if not name.startswith("xl/worksheets/"):
            continue
        for c in root.iter(S + "c"):
            v = c.find(S + "v")
            if c.get("t") == "s" and v is not None and (v.text or "").isdigit():
                used.add(int(v.text))
    for i, si in enumerate(shared.iter(S + "si")):
        if i in used:
            continue
        for t in si.iter(S + "t"):
            t.text = ""


def _set_inline_text(c: etree._Element, text: str) -> None:
    for child in list(c):
        c.remove(child)
    c.set("t", "inlineStr")
    t = etree.SubElement(etree.SubElement(c, S + "is"), S + "t")
    t.text = text
    t.set(XML_SPACE, "preserve")


def _apply_column_rules(
    z: zipfile.ZipFile, roots: dict[str, etree._Element], rules: Rules, stats: dict[str, int]
) -> int:
    """Başlığı bir sütun kuralıyla eşleşen sütunların dolu hücrelerini türün yöntemiyle değiştirir.

    Başlık, sayfadaki ilk dolu satırdır. Hücre içeriğe bakılmadan o türden sayılır; değer, formül ve
    satır içi metin kaldırılır. Sayılar `stats`'a tür bazında yazılır.
    """
    names = z.namelist()
    shared = (
        [unit_text(seg) for _u, seg in units(EXCEL, parse(z.read("xl/sharedStrings.xml")))]
        if "xl/sharedStrings.xml" in names
        else []
    )
    total = 0
    for _name, part in sheet_list(z):
        if part not in roots:
            continue
        # Özgün değerler zip'ten okunur; otomatik bulgular `roots`'u çoktan değiştirmiş olabilir.
        original = {oc.get("r") or "": _cell_text(oc, shared) for oc in parse(z.read(part)).iter(S + "c")}
        shared_now = (
            [unit_text(seg) for _u, seg in units(EXCEL, roots["xl/sharedStrings.xml"])]
            if "xl/sharedStrings.xml" in roots
            else shared
        )
        cells = []
        for c in roots[part].iter(S + "c"):
            m = re.fullmatch(r"([A-Z]+)(\d+)", c.get("r") or "")
            if m:
                cells.append((int(m.group(2)), _col_index(m.group(1)), c, original.get(c.get("r") or "", "")))
        filled = [row for row, _col, _c, text in cells if text.strip()]
        if not filled:
            continue
        # Başlık satırı: ilk 15 dolu satır içinde sütun sözlüğüyle en çok eşleşen satır (yoksa ilk dolu satır).
        # Gerçek tablolarda ilk satır çoğu zaman "PERSONEL LİSTESİ" gibi bir başlıktır; sütun başlıkları
        # birkaç satır aşağıdadır (28 Kasım personel belgeleri denemesi).
        header_row = _baslik_satiri([(row, text) for row, _col, _c, text in cells], rules)
        kinds = {col: rules.column_type(text) for row, col, _c, text in cells if row == header_row}
        acts = {
            col: rules.column_action(text)
            for row, col, _c, text in cells
            if row == header_row and not kinds.get(col)
        }
        for row, col, c, text in cells:
            act = acts.get(col)
            if row > header_row and act in (tablo.ACTION_AGE, tablo.ACTION_DATE) and text.strip():
                numeric = False
                if act == tablo.ACTION_AGE:
                    new = tablo.top_code_age(text, rules.age_limit)
                else:
                    new = tablo.shift_date(text, rules.shift_days())
                    if new is None and c.get("t") in (None, "n") and c.find(S + "v") is not None:
                        new = tablo.shift_serial(text, rules.shift_days())  # Excel tarih seri numarası
                        numeric = new is not None
                if new is not None:
                    if numeric:  # sayı ve hücre biçimi kalır
                        c.find(S + "v").text = new
                        for f_el in c.findall(S + "f"):
                            c.remove(f_el)
                    else:
                        _set_inline_text(c, new)
                    stats["dogum_tarihi"] = stats.get("dogum_tarihi", 0) + 1
                    total += 1
                continue
            kind = kinds.get(col)
            if row <= header_row or not kind:
                continue
            if c.find(S + "v") is None and c.find(S + "is") is None and c.find(S + "f") is None:
                continue  # boş (yalnızca biçimli) hücre
            # Otomatik bulgu hücreyi zaten değiştirdiyse o bulgu sayılmıştır; aynı hücre ikinci kez sayılmaz.
            counted = _cell_text(c, shared_now) != text
            f = Finding(kind, 0, len(text), text, "yuksek", "sütun")
            _set_inline_text(c, _replacement(f, rules))
            if not counted:
                stats[kind] = stats.get(kind, 0) + 1
            total += 1
    if total:
        _blank_unused_shared(roots)
    return total


def _table_k_warnings(z: zipfile.ZipFile, rules: Rules) -> list[str]:
    """Dolaylı sütun eylemi olan sayfalar için k-anonimlik uyarıları (özgün değerler üzerinden)."""
    names = z.namelist()
    shared = (
        [unit_text(seg) for _u, seg in units(EXCEL, parse(z.read("xl/sharedStrings.xml")))]
        if "xl/sharedStrings.xml" in names
        else []
    )
    out: list[str] = []
    for _name, part in sheet_list(z):
        grid: dict[int, dict[int, str]] = {}
        for c in parse(z.read(part)).iter(S + "c"):
            m = re.fullmatch(r"([A-Z]+)(\d+)", c.get("r") or "")
            if m:
                grid.setdefault(int(m.group(2)), {})[_col_index(m.group(1))] = _cell_text(c, shared)
        filled = [r for r, row in grid.items() if any(v.strip() for v in row.values())]
        if len(filled) < 2:
            continue
        header_row = min(filled)
        heads = grid[header_row]
        quasi = sorted(
            col for col, h in heads.items() if rules.column_action(h) == tablo.ACTION_QUASI and not rules.column_type(h)
        )
        if not quasi:
            continue
        width = max(heads) + 1
        rows = [[grid[r].get(col, "") for col in range(width)] for r in sorted(filled) if r != header_row]
        w = tablo.k_anonymity_warning(rows, quasi, rules.k_threshold, [heads[c] for c in quasi])
        if w:
            out.append(w)
    return out


_REF = re.compile(
    r"(?<![\w.])(?:(?:'((?:[^']|'')+)'|([\w.]+))!)?"
    r"(\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?|\$?[A-Z]{1,3}:\$?[A-Z]{1,3}|\$?\d+:\$?\d+)(?![\w(])"
)


def _ref_bounds(ref: str) -> tuple[int | None, int | None, int | None, int | None]:
    """Başvurunun (ilk sütun, son sütun, ilk satır, son satır) sınırları; belirtilmeyen None."""
    cols: list[int] = []
    rows: list[int] = []
    for p in ref.replace("$", "").split(":"):
        m = re.fullmatch(r"([A-Z]*)(\d*)", p)
        if m and m.group(1):
            cols.append(_col_index(m.group(1)))
        if m and m.group(2):
            rows.append(int(m.group(2)))
    return (
        min(cols) if cols else None,
        max(cols) if cols else None,
        min(rows) if rows else None,
        max(rows) if rows else None,
    )


def _dependent_formulas(
    z: zipfile.ZipFile,
    wanted: dict[str, tuple[dict[int, str], dict[int, str]]],
    names: dict[str, str],
) -> list[str]:
    """Seçilen satır/sütunlara başvuran ama kendisi silinmeyen formül hücrelerinin adresleri ("Sayfa!D3").

    Bu hücrelerin önbellekteki son değerleri seçilen verinin türevi olabilir. Yalnızca ilk formül
    metinleri taranır (paylaşılan formülün devam hücreleri ve adlandırılmış aralıklar kapsanmaz).
    """
    out: list[str] = []
    for part, sheet in names.items():
        for c in parse(z.read(part)).iter(S + "c"):
            f = c.find(S + "f")
            addr = c.get("r") or ""
            m = re.fullmatch(r"([A-Z]+)(\d+)", addr)
            if f is None or not f.text or not m:
                continue
            own_rows, own_cols = wanted.get(part, ({}, {}))
            if int(m.group(2)) in own_rows or _col_index(m.group(1)) in own_cols:
                continue  # hücre zaten siliniyor
            text = re.sub(r'"(?:[^"]|"")*"', '""', f.text)
            for r in _REF.finditer(text):
                target = (r.group(1) or r.group(2) or "").replace("''", "'")
                tpart = next((p for p, n in names.items() if n == target), None) if target else part
                if tpart not in wanted:
                    continue
                c1, c2, r1, r2 = _ref_bounds(r.group(3))
                rows, cols = wanted[tpart]
                row_hit = any((r1 is None or r1 <= x) and (r2 is None or x <= r2) for x in rows)
                col_hit = any((c1 is None or c1 <= x) and (c2 is None or x <= c2) for x in cols)
                if (r1 is not None and row_hit) or (c1 is not None and col_hit):
                    out.append(f"{sheet}!{addr}")
                    break
    return out


def _clear_cells(
    z: zipfile.ZipFile,
    roots: dict[str, etree._Element],
    selections: list[CellSelection],
    rules: Rules,
    dependents: list[str] | None = None,
) -> int:
    """Seçilen satır/sütunlardaki hücreleri, yönteme göre yazılan metinle satır içi hücreye çevirir.

    Değer, formül ve satır içi metin kaldırılır (maskeleme gerçek silmedir). Ardından hiçbir hücrenin
    kullanmadığı paylaşılan metinler boşaltılır; yoksa silinen değer `sharedStrings.xml`'de kalırdı.
    Bir hücre hem satır hem sütun seçimindeyse daha sıkı yöntem uygulanır
    (karartma > etiket > takma ad > baş harfler > son 4 hane).
    """
    by_name = {name: part for name, part in sheet_list(z)}
    default = _manual_method(rules)
    wanted: dict[str, tuple[dict[int, str], dict[int, str]]] = {}
    for sel in selections:
        sheet, axis, index = sel[0], sel[1], sel[2]
        method = sel[3] if len(sel) > 3 and sel[3] else default
        if method not in LINE_METHODS:
            raise PdfError(f"Satır/sütun için geçersiz yöntem: {method}")
        part = by_name.get(sheet)
        if part is None or part not in roots:
            raise PdfError(f"Excel sayfası bulunamadı: {sheet}")
        rows, cols = wanted.setdefault(part, ({}, {}))
        if axis == "row" and isinstance(index, int) and index >= 1:
            rows[index] = method
        elif axis == "col" and isinstance(index, int) and index >= 0:
            cols[index] = method
        else:
            raise PdfError("Satır ya da sütun seçimi geçersiz")

    if dependents is not None:
        dependents.extend(_dependent_formulas(z, wanted, {part: name for name, part in by_name.items()}))

    # Yöntem (son 4 hane, baş harfler, takma ad) hücrenin özgün değerine uygulanır; `roots` otomatik
    # bulgularla çoktan değişmiş olabilir, bu yüzden değerler zip'teki özgün parçalardan okunur.
    names = z.namelist()
    shared = (
        [unit_text(seg) for _u, seg in units(EXCEL, parse(z.read("xl/sharedStrings.xml")))]
        if "xl/sharedStrings.xml" in names
        else []
    )
    original: dict[tuple[str, str], str] = {}
    for part in wanted:
        for oc in parse(z.read(part)).iter(S + "c"):
            original[(part, oc.get("r") or "")] = _cell_text(oc, shared)
    strict = {m: i for i, m in enumerate((BLACKOUT, LABEL, PSEUDONYM, INITIALS, KEEP_LAST4))}
    cleared = 0
    for part, (rows, cols) in wanted.items():
        for c in list(roots[part].iter(S + "c")):
            m = re.fullmatch(r"([A-Z]+)(\d+)", c.get("r") or "")
            if not m:
                continue
            hit = [x for x in (rows.get(int(m.group(2))), cols.get(_col_index(m.group(1)))) if x]
            if not hit:
                continue
            if c.find(S + "v") is None and c.find(S + "is") is None and c.find(S + "f") is None:
                continue  # boş (yalnızca biçimli) hücre
            method = min(hit, key=lambda x: strict[x])
            text = line_replacement(original.get((part, c.get("r") or ""), ""), method, rules)
            for child in list(c):
                c.remove(child)
            c.set("t", "inlineStr")
            is_ = etree.SubElement(c, S + "is")
            t = etree.SubElement(is_, S + "t")
            t.text = text
            t.set(XML_SPACE, "preserve")
            cleared += 1

    if cleared:
        _blank_unused_shared(roots)
    return cleared


def _dump(root: etree._Element) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


# Elle seçilen Excel satırı ya da sütunu: (sayfa adı, "row" | "col", sıra[, yöntem]). Satır 1'den,
# sütun 0'dan (A=0). Yöntem verilmezse kural takımındaki "Elle seçilen alan" yöntemi kullanılır.
CellSelection = tuple  # (str, str, int) ya da (str, str, int, str)

# Satır/sütun seçiminde kullanılabilen yöntemler (hücrenin ne tür bilgi taşıdığı bilinmez).
LINE_METHODS = (BLACKOUT, LABEL, KEEP_LAST4, INITIALS, PSEUDONYM)


def _sanitize_excel_parts(
    name: str,
    root_bytes: bytes | None,
    raw_bytes: bytes,
    options: dict,
) -> bytes | None:
    """İsteğe bağlı Excel güvenli redaksiyon dönüşümleri (None dönerse parça arşivden atılır)."""
    if options.get("flatten_formulas") and name == "xl/calcChain.xml":
        return None
    if options.get("unhide_sheets") and name == "xl/workbook.xml":
        wb = parse(root_bytes if root_bytes is not None else raw_bytes)
        for s in wb.iter(S + "sheet"):
            s.attrib.pop("state", None)
        return _dump(wb)
    if options.get("flatten_formulas") and name.startswith("xl/worksheets/sheet") and name.endswith(".xml"):
        ws = parse(root_bytes if root_bytes is not None else raw_bytes)
        for c in ws.iter(S + "c"):
            for f in list(c.findall(S + "f")):
                c.remove(f)
        return _dump(ws)
    if options.get("strip_comments") and ("comment" in name.lower()) and name.endswith(".xml"):
        cm = parse(root_bytes if root_bytes is not None else raw_bytes)
        for tag in (S + "t", TC + "text"):
            for el in cm.iter(tag):
                el.text = ""
        return _dump(cm)
    if options.get("strip_charts") and name.startswith("xl/charts/chart") and name.endswith(".xml"):
        ch = parse(root_bytes if root_bytes is not None else raw_bytes)
        for el in ch.iter(A + "t", C + "t"):
            if el.text:
                el.text = ""
        for el in ch.iter(C + "v"):
            if el.text and el.text.strip():
                el.text = "0" if el.text.replace(".", "").replace("-", "").isdigit() else ""
        return _dump(ch)
    return root_bytes if root_bytes is not None else raw_bytes


def mask_bytes(
    source: str | os.PathLike,
    fmt: OfficeFormat,
    rules: Rules,
    excluded_ids: set[str] | None = None,
    manual_cells: list[CellSelection] | None = None,
    stats: dict[str, int] | None = None,
    options: dict | None = None,
    hidden_out: list[str] | None = None,
    require_ocr: bool = True,
) -> tuple[bytes, list[str], list[OfficeFinding], list[OfficeFinding]]:
    """Maskeli belgeyi bellekte üretir: (veri, uyarılar, dahil edilenler, tüm bulgular).

    `manual_cells` (yalnızca Excel): bu satır ve sütunlardaki dolu hücrelerin tamamı silinir.
    `stats` verilirse elle silinen hücre sayısı "elle" anahtarına yazılır.
    `options` (yalnızca Excel): unhide_sheets, flatten_formulas, strip_comments, strip_charts (isteğe bağlı güvenli temizlik).
    `hidden_out`: verilirse gizli yerlerde (belge özellikleri, pivot önbelleği) maskelenen özgün değerler eklenir
    (kaçak denetimi için; yalnızca bellekte).
    `require_ocr`: taranabilen görsel varsa ve OCR yapılamıyorsa OcrUnavailable (K3; bkz. pdf.mask_pdf).
    """
    excluded_ids = excluded_ids or set()
    opts = options or {}
    if manual_cells and fmt is not EXCEL:
        raise PdfError("Satır ve sütun seçimi yalnızca Excel için")
    with open_zip(Path(source), fmt) as z:
        roots, findings, removed = load(z, fmt, rules)
        warnings = warnings_for(z, fmt, roots, removed)
        included = [f for f in findings if f.id not in excluded_ids]
        _apply(fmt, roots, included)
        if (rules.column_rules or rules.column_actions) and fmt is EXCEL:
            if stats is None:
                stats = {}
            warnings.extend(_table_k_warnings(z, rules))
            if _apply_column_rules(z, roots, rules, stats):
                warnings.append(
                    "Başlığa göre sütun kuralı uygulanan hücreler silindi. Bu hücrelere başvuran formüllerin "
                    "son hesaplanan değerleri başka hücrelerde kalabilir."
                )
        if manual_cells:
            dependents: list[str] = []
            cleared = _clear_cells(z, roots, manual_cells, rules, dependents)
            if stats is not None:
                stats["elle"] = stats.get("elle", 0) + cleared
            if cleared:
                warnings.append(
                    f"Seçilen satır ve sütunlarda {cleared} hücre silindi. Bu hücrelere başvuran formüllerin "
                    "son hesaplanan değerleri başka hücrelerde kalabilir; gerekirse o hücreleri de seçin."
                )
            if dependents:
                shown = ", ".join(dependents[:10]) + (f" ve {len(dependents) - 10} hücre daha" if len(dependents) > 10 else "")
                warnings.append(
                    f"{len(dependents)} formül hücresi silinen alana başvuruyor ({shown}). Önbellekteki son "
                    "değerleri seçilen verinin türevi olabilir; bu hücreleri de seçin ya da dosyayı açıp kontrol edin."
                )
        for root in roots.values():
            _scrub_people(fmt, root)
        _sweep_attributes(roots, included, rules)
        for root in roots.values():
            _aktif_oge_temizle(root)
        dropped = {n for n in z.namelist() if _aktif_parca_mi(n)}
        if dropped:
            warnings.append(
                f"Belgedeki {len(dropped)} aktif içerik parçası (makro, gömülü nesne, ActiveX, dış kitap bağlantısı) "
                "maskeli kopyadan silindi."
            )

        from .ocr import ocr_available

        scannable = [n for n in z.namelist() if _is_scannable_media(n)]
        if scannable and require_ocr and not ocr_available():
            # Görseldeki yazı okunamaz; görsel sessizce maskesiz kalmasın (K3).
            raise OcrUnavailable(ocr_refusal(f"belgedeki {len(scannable)} görselin"))
        media: dict[str, bytes] = {}
        media_masked = media_failed = media_scanned = 0
        for name in scannable:
            data, n, ok = _mask_media(z.read(name), Path(name).suffix.lower(), rules, require_ocr)
            if not ok:
                media_failed += 1
                continue
            media_scanned += 1
            media[name] = data  # bulgu yoksa da: meta verisi silinmiş hâli
            media_masked += n
        if media_masked and stats is not None:
            stats["görsel"] = stats.get("görsel", 0) + media_masked
        warnings += _media_warnings(media_scanned, media_masked, media_failed)

        # Gizli kopyalar: belge özellikleri (TitlesOfParts) ve pivot önbellek tanımı. Bulunan değerler kaçak
        # denetimine eklenir (hidden_values).
        pairs = _value_pairs(included)
        hidden: dict[str, bytes] = {}
        hidden_values: list[str] = []
        for name in z.namelist():
            if name in _PROPS_PARTS:
                hidden[name], values = _scrub_props(name, z.read(name), rules, pairs)
            elif fmt is EXCEL and PIVOT_DEFINITION.match(name):
                hidden[name], values = _mask_pivot_definition(z.read(name), rules, pairs)
            else:
                continue
            hidden_values += values

        yeniden_adli: dict[str, bytes] = {}
        if fmt is EXCEL:
            yeniden_adli = _sayfa_adlarini_maskele(z, roots, hidden, pairs, rules, warnings)

        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in z.infolist():
                name = info.filename
                if name in dropped:
                    continue  # makro, OLE/gömülü nesne, ActiveX, dış bağlantı parçaları atılır
                if name in yeniden_adli and name not in roots and name not in hidden:
                    data = yeniden_adli[name]
                    if opts:
                        data = _sanitize_excel_parts(name, data, z.read(name), opts)
                        if data is None:
                            continue
                    new = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    new.compress_type = zipfile.ZIP_DEFLATED
                    dst.writestr(new, data)
                    continue
                if _is_thumbnail(name):
                    continue  # önizleme görseli özgün sayfayı gösterir; atılır, ilişkisi aşağıda silinir
                if name == "_rels/.rels":
                    data = _aktif_rels(_scrub_rels(_drop_thumbnail_rels(z.read(name)), rules))
                elif name == "[Content_Types].xml":
                    data = _aktif_content_types(z.read(name), dropped)
                elif name in roots:
                    data = _dump(roots[name])
                elif name in media:
                    data = media[name]
                elif name in hidden:
                    data = hidden[name]
                elif fmt is EXCEL and PIVOT_RECORDS.match(name):
                    data = _empty_pivot_records(z.read(name))
                elif name in fmt.people_parts:
                    data = _scrub_people_part(fmt.people_parts[name], z.read(name))
                elif name.endswith(".rels"):
                    data = _aktif_rels(_scrub_rels(z.read(name), rules))
                elif _AKTIF_XML.match(name):
                    root = parse(z.read(name))
                    data = _dump(root) if _aktif_oge_temizle(root) else z.read(name)
                else:
                    data = z.read(name)
                if fmt is EXCEL and opts and name not in _PROPS_PARTS and not name.endswith(".rels"):
                    # İşlenmiş veri verilir: özgün bayt verilseydi maskelenmiş görsel, yazar listesi ve pivot
                    # önbelleği güvenli temizlik seçenekleri açıkken kopyaya özgün hâliyle geri girerdi.
                    data = _sanitize_excel_parts(name, data, z.read(name), opts)
                    if data is None:
                        continue  # örn. calcChain.xml: formüller düzleştirilince gereksiz
                # Sabit zaman damgası; orijinal ZIP'in ek alanları (kişisel olabilir) taşınmaz.
                new = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                new.compress_type = zipfile.ZIP_DEFLATED
                dst.writestr(new, data)
    if hidden_out is not None:
        hidden_out.extend(hidden_values)
    return out.getvalue(), warnings, included, findings


_SAYFA_ADI_YASAK = re.compile(r"[\[\]:*?/\\]")


def _sayfa_adlarini_maskele(
    z: zipfile.ZipFile,
    roots: dict[str, etree._Element],
    hidden: dict[str, bytes],
    pairs: list[tuple[str, str]],
    rules: Rules,
    warnings: list[str],
) -> dict[str, bytes]:
    """Kişisel veri içeren Excel sayfa adlarını "Sayfa N" yapar ve adı her başvuru yerinde değiştirir.

    Bordro gibi kitaplarda her çalışana adıyla bir sayfa açılır; ad `workbook.xml` içinde kalıyor, kaçak
    denetimi de dosyayı haklı olarak reddediyordu (28 Kasım personel belgeleri denemesi). Yer tutucu sayfa adı
    olamaz ("[" yasak) ve benzersiz olmalıdır. Başvurular: formüller, tanımlı adlar, koşullu biçim ve doğrulama
    formülleri, grafik serileri (`'Eski Ad'!A1`, `EskiAd!A1`) ve pivot kaynağı (`sheet="Eski Ad"`). Değişen ve
    `roots`/`hidden` dışında kalan parçaların yeni baytı döner; `roots` ve `hidden` yerinde güncellenir.
    """
    if "xl/workbook.xml" not in z.namelist():
        return {}
    wb = parse(z.read("xl/workbook.xml"))
    sayfalar = [el for el in wb.iter(S + "sheet")]
    adlar = [el.get("name") or "" for el in sayfalar]
    degerler = [old for old, _repl in pairs if len(_normalize(old)) >= 3]
    harita: dict[str, str] = {}
    kullanilan = {a.casefold() for a in adlar}
    for i, ad in enumerate(adlar, 1):
        kisisel = any(re.search(sozcuk_deseni(v) or "(?!)", ad, re.IGNORECASE) for v in degerler)
        if not kisisel and len(ad) >= 3:
            kisisel = any(f.type != "tutar" for f in detect(ad, rules))
        if not kisisel:
            continue
        n = i
        while f"sayfa {n}" in kullanilan:
            n += 1
        harita[ad] = f"Sayfa {n}"
        kullanilan.add(f"sayfa {n}")
    if not harita:
        return {}
    desenler = []
    for eski, yeni in sorted(harita.items(), key=lambda p: -len(p[0])):
        tirnakli = re.escape("'" + eski.replace("'", "''") + "'!")
        desenler.append((re.compile(tirnakli, re.IGNORECASE), f"'{yeni}'!"))
        if re.fullmatch(r"[^\W\d][\w.]*", eski):
            desenler.append((re.compile(r"(?<![\w.'])" + re.escape(eski) + "!", re.IGNORECASE), f"'{yeni}'!"))

    def metinleri_degistir(root: etree._Element) -> bool:
        degisti = False
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            if el.text and "!" in el.text:
                t = el.text
                for rx, yeni in desenler:
                    t = rx.sub(yeni, t)
                if t != el.text:
                    el.text = t
                    degisti = True
            for key in ("sheet",):  # pivot kaynağı: <worksheetSource sheet="...">
                if el.get(key) in harita:
                    el.set(key, harita[el.get(key)])
                    degisti = True
        return degisti

    for el, ad in zip(sayfalar, adlar):
        if ad in harita:
            el.set("name", harita[ad])
    metinleri_degistir(wb)
    out = {"xl/workbook.xml": _dump(wb)}
    for name, root in roots.items():
        metinleri_degistir(root)
    for name in list(hidden):
        if name.endswith(".xml") and name not in _PROPS_PARTS:
            root = parse(hidden[name])
            if metinleri_degistir(root):
                hidden[name] = _dump(root)
    for name in z.namelist():
        if name in out or name in roots or name in hidden or not name.endswith(".xml"):
            continue
        if not name.startswith(("xl/worksheets/", "xl/charts/", "xl/pivotCache/", "xl/pivotTables/", "xl/tables/")):
            continue
        root = parse(z.read(name))
        if metinleri_degistir(root):
            out[name] = _dump(root)
    warnings.append(
        f"Kişisel veri içeren {len(harita)} sayfa adı \"Sayfa N\" olarak değiştirildi; formül ve grafik başvuruları "
        "yeni ada göre güncellendi."
    )
    return out


def mask(
    source: str | os.PathLike,
    target: str | os.PathLike,
    fmt: OfficeFormat,
    rules: Rules,
    excluded_ids: set[str] | None = None,
    make_dirs: bool = False,
    counts: dict[str, int] | None = None,
    manual_cells: list[CellSelection] | None = None,
    options: dict | None = None,
    require_ocr: bool = True,
) -> tuple[str, int, list[str]]:
    """Maskeli kopyayı yazar; (hedef yol, maskelenen sayısı, uyarılar) döner.

    `counts`: verilirse maskelenenler tür bazında buraya sayılır.
    """
    src = Path(source).resolve()
    dst = Path(target).resolve()
    if src == dst:
        raise PdfError("Hedef, kaynak dosyanın kendisi olamaz")
    if dst.suffix.lower() != src.suffix.lower():
        dst = dst.with_suffix(src.suffix)
    if make_dirs:
        dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.parent.is_dir():
        raise PdfError("Hedef klasör bulunamadı")
    dst = unique_path(dst)

    stats: dict[str, int] = {}
    hidden: list[str] = []
    data, warnings, included, findings = mask_bytes(
        src, fmt, rules, excluded_ids, manual_cells, stats, options=options, hidden_out=hidden, require_ocr=require_ocr
    )
    verify(data, included, findings, hidden)

    tmp_fd, tmp_name = tempfile.mkstemp(suffix=dst.suffix, dir=dst.parent)
    try:
        with os.fdopen(tmp_fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_name, dst)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    if counts is not None:
        count_types(counts, (f.finding.type for f in included))
        for key, n in stats.items():
            counts[key] = counts.get(key, 0) + n
    return str(dst), len(included) + sum(stats.values()), warnings


def all_text(data: bytes) -> str:
    """Arşivdeki tüm XML parçalarının metni ve öznitelik değerleri (kaçak denetimi için)."""
    parts = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if not name.endswith((".xml", ".rels", ".vml")):
                continue
            try:
                root = parse(z.read(name))
            except PdfError:
                # Ayrıştırılamayan parça: ham metni denetle (gizli değer kaçmasın).
                parts.append(z.read(name).decode("utf-8", "replace"))
                continue
            for el in root.iter():
                if name == "docProps/core.xml" and isinstance(el.tag, str) and etree.QName(el).localname in ("created", "modified"):
                    # Korunan makine zaman damgası; "2024/11" gibi bir değerin rakamları burada rastlantıyla
                    # bulunup dosyayı reddettiriyordu (28 Kasım personel belgeleri denemesi).
                    continue
                if isinstance(el.tag, str) and el.text:
                    parts.append(el.text)
                parts.extend(el.attrib.values())
                parts.append("\n")
    return "".join(parts)


def verify(
    data: bytes, included: list[OfficeFinding], findings: list[OfficeFinding], hidden: list[str] | None = None
) -> None:
    """Kaçak denetimi: maskelenen her değer (gizli yerlerde maskelenenler, `hidden`, dahil) çıktının hiçbir XML
    parçasında (grafik ve pivot önbelleği, belge özellikleri, yazar listeleri dahil) okunmamalı."""
    text = all_text(data)
    included_ids = {f.id for f in included}
    kept = {_normalize(f.finding.value) for f in findings if f.id not in included_ids}
    must_be_gone: dict[str, str] = {}
    for f in included:
        v = _normalize(f.finding.value)
        # Kısa parçalar ve tek sözcüklük soyad yayması rastlantıyla geçer (bkz. jsonmetin.SOYAD_YAYMA).
        if v not in _normalize(f.replacement) and f.finding.source not in (SPLIT_NOTE, SOYAD_YAYMA):
            must_be_gone.setdefault(v, f.finding.type)
    for v in hidden or []:
        if len(v.strip()) >= 3:
            must_be_gone.setdefault(_normalize(v), "Gizli alan")
    for v in kept:
        must_be_gone.pop(v, None)
    kalan = aktif_icerik_kaldi(data)
    if kalan:
        raise PdfError(f"Aktif içerik kaldı ({', '.join(kalan[:3])}). Dosya yazılmadı.")
    leaked = kalan_turler(must_be_gone, text)
    if leaked and not kacak_kabul(leaked):
        raise PdfError(kacak_iletisi(leaked, "belgenin başka bir yerinde (gizli alan, bağlantı, formül, özellik)"))


# ---------------------------------------------------------------- önizleme yardımcıları


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """Bir parçanın ilişkileri: rId → hedef parça yolu."""
    folder, name = part.rsplit("/", 1)
    rels_name = f"{folder}/_rels/{name}.rels"
    if rels_name not in z.namelist():
        return {}
    out = {}
    for rel in parse(z.read(rels_name)):
        target = rel.get("Target", "")
        if rel.get("TargetMode") == "External":
            continue
        path = target.lstrip("/") if target.startswith("/") else _join(folder, target)
        out[rel.get("Id")] = path
    return out


def _join(folder: str, target: str) -> str:
    parts = folder.split("/") + target.split("/")
    out: list[str] = []
    for p in parts:
        if p == "..":
            if out:
                out.pop()
        elif p and p != ".":
            out.append(p)
    return "/".join(out)


R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def slide_order(z: zipfile.ZipFile) -> list[str]:
    """Sunumdaki slaytların gösterim sırası (dosya adı sırası değil)."""
    pres = parse(z.read("ppt/presentation.xml"))
    rels = _rels(z, "ppt/presentation.xml")
    return [rels[s.get(R + "id")] for s in pres.iter(P + "sldId") if s.get(R + "id") in rels]


def hidden_sheets(z: zipfile.ZipFile) -> dict[str, str]:
    """Gizli ya da çok gizli çalışma sayfaları: {parça_yolu: state}."""
    wb = parse(z.read("xl/workbook.xml"))
    rels = _rels(z, "xl/workbook.xml")
    out: dict[str, str] = {}
    for s in wb.iter(S + "sheet"):
        st = s.get("state")
        rid = s.get(R + "id")
        if st in ("hidden", "veryHidden") and rid in rels:
            out[rels[rid]] = st
    return out


def sheet_list(z: zipfile.ZipFile) -> list[tuple[str, str]]:
    """Excel sayfaları: (sayfa adı, parça yolu) çalışma kitabındaki sırayla."""
    wb = parse(z.read("xl/workbook.xml"))
    rels = _rels(z, "xl/workbook.xml")
    return [(s.get("name", ""), rels[s.get(R + "id")]) for s in wb.iter(S + "sheet") if s.get(R + "id") in rels]



def _col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


def sheet_preview(path: str | os.PathLike, max_rows: int = 300, max_cols: int = 40) -> list[dict]:
    """Excel sayfalarının önizleme ızgarası.

    Her hücre: görünen metin ve "birim" anahtarı ("parça:sıra"). Bulgular aynı anahtarla
    gelir; arayüz hücredeki değeri bu anahtar ve karakter aralığıyla işaretler. Paylaşılan
    metin birden çok hücrede kullanılıyorsa hepsi aynı birimi gösterir (birlikte maskelenir).
    """
    with open_zip(Path(path), EXCEL) as z:
        shared: list[tuple[str, str]] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = parse(z.read("xl/sharedStrings.xml"))
            for ui, (_el, segments) in enumerate(units(EXCEL, root)):
                shared.append((unit_text(segments), f"xl/sharedStrings.xml:{ui}"))
        out = []
        hidden = hidden_sheets(z)
        for name, part in sheet_list(z):
            if part not in z.namelist():
                continue
            root = parse(z.read(part))
            # Liste canlı kalmalı: lxml öğe nesneleri ancak bir başvuru varken aynı kalır.
            sheet_units = units(EXCEL, root)
            index = {el: ui for ui, (el, _s) in enumerate(sheet_units)}
            rows: dict[int, dict[int, dict]] = {}
            max_c = 0
            for c in root.iter(S + "c"):
                ref = c.get("r") or ""
                m = re.fullmatch(r"([A-Z]+)(\d+)", ref)
                if not m:
                    continue
                r, col = int(m.group(2)), _col_index(ref)
                if r > max_rows or col >= max_cols:
                    continue
                t = c.get("t")
                v = c.find(S + "v")
                cell = {"text": "", "unit": None}
                if t == "s" and v is not None and (v.text or "").isdigit() and int(v.text) < len(shared):
                    cell["text"], cell["unit"] = shared[int(v.text)]
                elif t == "inlineStr" and c.find(S + "is") is not None:
                    is_ = c.find(S + "is")
                    cell["text"] = "".join(x.text or "" for x in is_.iter(S + "t"))
                    cell["unit"] = f"{part}:{index[is_]}" if is_ in index else None
                elif t == "b" and v is not None:
                    cell["text"] = "DOĞRU" if v.text == "1" else "YANLIŞ"
                elif v is not None:
                    cell["text"] = v.text or ""
                    if v in index:
                        cell["unit"] = f"{part}:{index[v]}"
                rows.setdefault(r, {})[col] = cell
                max_c = max(max_c, col + 1)
            grid = []
            for r in sorted(rows):
                grid.append({"row": r, "cells": [rows[r].get(ci, {"text": "", "unit": None}) for ci in range(max_c)]})
            out.append({"name": name, "cols": max_c, "rows": grid, "hidden": part in hidden})
    return out
