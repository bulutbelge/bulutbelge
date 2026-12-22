"""Takma adda I/ı ve İ/i farkı aynı değer sayılır; yayılan özel kalıp kendi etiketini alır (TAKIP AJ.21).
Eski tablolar değişmeden okunur, verilmiş numaralar geri çevrilebilir kalır. Tüm veriler sahtedir."""

from __future__ import annotations

import copy
from pathlib import Path

import docx
import openpyxl
import pymupdf
import pytest

from bulutbelge_core import office
from bulutbelge_core.pdf import mask_pdf
from bulutbelge_core.pseudonym import Pseudonyms, clean_table, restore_text
from bulutbelge_core.rules import Rules
from bulutbelge_core.textdoc import mask_text_doc

SATIRLAR = ["Ad Soyad: Ayşe Yılmaz", "AYŞE YILMAZ aradı."]
PROJE = ["Kod: Mavi Kartal", "mavi kartal sürüyor."]
# Düzeltmeden önce yazılmış tablo: aynı kişinin iki yazılışı ayrı numara almış.
ESKI = {"kisi_adi": {"next": 4, "values": {
    "ayşe yılmaz": [1, "Ayşe Yılmaz"], "ayşe yilmaz": [2, "AYŞE YILMAZ"], "can örnek": [3, "Can Örnek"],
}}}


def _takma_ad(tablo=None, **ek) -> Rules:
    rules = Rules.from_dict({"types": {"kisi_adi": {"enabled": True, "method": "takma_ad"}}})
    rules.pseudonyms = Pseudonyms(tablo, **ek)
    return rules


def _proje(yontem: str = "etiket") -> Rules:
    return Rules.from_dict({"patterns": [{"name": "Proje", "pattern": r"(?<=Kod: )Mavi Kartal", "method": yontem}]})


def _txt(tmp_path: Path, satirlar: list[str], rules: Rules) -> str:
    src = tmp_path / "a.txt"
    src.write_text("\n".join(satirlar), encoding="utf-8")
    out, _n, _w = mask_text_doc(src, tmp_path / "m.txt", rules)
    return Path(out).read_text(encoding="utf-8")


def _docx(tmp_path: Path, satirlar: list[str], rules: Rules) -> str:
    src = tmp_path / "a.docx"
    d = docx.Document()
    for s in satirlar:
        d.add_paragraph(s)
    d.save(src)
    out, _n, _w = office.mask(src, tmp_path / "m.docx", office.WORD, rules)
    return "\n".join(p.text for p in docx.Document(out).paragraphs)


def _xlsx(tmp_path: Path, satirlar: list[str], rules: Rules) -> str:
    src = tmp_path / "a.xlsx"
    wb = openpyxl.Workbook()
    for s in satirlar:
        wb.active.append([s])
    wb.save(src)
    out, _n, _w = office.mask(src, tmp_path / "m.xlsx", office.EXCEL, rules)
    return "\n".join(str(r[0].value) for r in openpyxl.load_workbook(out).active.iter_rows())


def _pdf(tmp_path: Path, satirlar: list[str], rules: Rules) -> str:
    src = tmp_path / "a.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for i, s in enumerate(satirlar):  # insert_htmlbox: standart yazı tipinde "ı" ve "ş" yok
        page.insert_htmlbox(pymupdf.Rect(72, 72 + i * 40, 500, 102 + i * 40), s)
    doc.save(src)
    doc.close()
    out = tmp_path / "m.pdf"
    mask_pdf(src, out, rules)
    with pymupdf.open(out) as d:
        return "\n".join(p.get_text() for p in d)


BICIMLER = pytest.mark.parametrize("maskele", [_txt, _docx, _xlsx, _pdf])


@BICIMLER
def test_buyuk_harfli_yazilis_ayni_takma_adi_alir(tmp_path, maskele):
    rules = _takma_ad()
    cikti = maskele(tmp_path, SATIRLAR, rules).replace("Kisi-", "Kişi-")
    assert cikti.count("Kişi-1") == 2 and "Kişi-2" not in cikti
    assert [v[0] for v in rules.pseudonyms.table["kisi_adi"]["values"].values()] == [1]


@BICIMLER
def test_eski_tabloda_iki_numara_varsa_kucugu_kullanilir_oteki_geri_cevrilir(tmp_path, maskele):
    rules = _takma_ad(clean_table(ESKI))
    # Büyük harfli yazılış başta: seçim belgedeki sıraya bağlı değil
    cikti = maskele(tmp_path, ["Ad Soyad: AYŞE YILMAZ", "Ayşe Yılmaz aradı."], rules).replace("Kisi-", "Kişi-")
    assert cikti.count("Kişi-1") == 2 and "Kişi-2" not in cikti
    assert rules.pseudonyms.table == ESKI and not rules.pseudonyms.changed
    # Eskiden maskelenmiş belgedeki iki numara da geri çevrilir
    assert restore_text("Kişi-1, Kişi-2, Kisi-3", rules.pseudonyms) == ("Ayşe Yılmaz, AYŞE YILMAZ, Can Örnek", 3)


@BICIMLER
@pytest.mark.parametrize("yontem, beklenen", [("etiket", "[PROJE]"), ("karartma", None)])
def test_yayilan_ozel_kalip_kendi_yontemini_alir(tmp_path, maskele, yontem, beklenen):
    cikti = maskele(tmp_path, PROJE, _proje(yontem))
    assert "kartal" not in cikti.casefold()
    assert cikti.count("[PROJE]") == (2 if beklenen else 0)


@pytest.mark.parametrize("a, b", [
    ("Işıl Irmak", "IŞIL IRMAK"),
    ("İlker İnci", "ilker inci"),
    ("İlker İnci", "ILKER INCI"),
    ("AYŞE YILMAZ", "Ayşe  Yılmaz"),
])
def test_yazilis_ciftleri_ayni_numara(a, b):
    p = Pseudonyms()
    assert p.label("kisi_adi", a) == p.label("kisi_adi", b) == "Kişi-1"
    assert p.lookup("Kişi-1")["value"] == a  # ilk görülen yazılış


def test_farkli_adlar_ve_turler_karismaz():
    p = Pseudonyms()
    assert p.label("kisi_adi", "Işık Örnek") == "Kişi-1"
    assert p.label("kisi_adi", "Isak Örnek") == "Kişi-2"
    assert p.label("kurum_unvani", "IŞIK ÖRNEK") == "Kurum-1"


def test_kayitli_anahtar_bicimi_degismez():
    """Tablo biçimi aynı kalır: önceki sürüm bu tabloyu okur ve aynı yazılışa aynı numarayı verir."""
    p = Pseudonyms()
    p.label("kisi_adi", "Ayşe Yılmaz")
    p.label("kisi_adi", "AYŞE YILMAZ")
    assert p.table == {"kisi_adi": {"next": 2, "values": {"ayşe yılmaz": [1, "Ayşe Yılmaz"]}}}


def test_belge_basina_kapsamda_yazilis_farki_tek_numara():
    p = Pseudonyms(copy.deepcopy(ESKI), belge_basina=True)
    assert p.label("kisi_adi", "AYŞE YILMAZ") == p.label("kisi_adi", "Ayşe Yılmaz") == "Kişi-4"
    son = Pseudonyms(clean_table(p.table))
    assert [son.lookup(f"Kişi-{n}")["value"] for n in (1, 2, 4)] == ["Ayşe Yılmaz", "AYŞE YILMAZ", "AYŞE YILMAZ"]
