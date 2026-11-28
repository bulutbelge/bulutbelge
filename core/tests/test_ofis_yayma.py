"""Office'te değer yayma ve kişisel veri içeren Excel sayfa adları (28 Kasım personel belgeleri denemesi
bulguları, sahte veriyle): bir hücrede etiketiyle bulunan değer başka hücrede de maskelenir; çalışan adını
taşıyan sayfa "Sayfa N" olur ve formül başvuruları yeni ada göre çalışır; korunan zaman damgası kaçak sayılmaz."""
from __future__ import annotations

from pathlib import Path

import docx
import openpyxl

from bulutbelge_core import office
from bulutbelge_core.profiles import builtin_profiles
from bulutbelge_core.rules import Rules

KOD = "AB12CD34EF"  # sahte müşteri numarası


def _kurallar() -> Rules:
    return Rules.from_dict(next(p for p in builtin_profiles() if p["id"] == "ik"))


def test_hucrede_etiketiyle_bulunan_deger_baska_hucrede_de_maskelenir(tmp_path: Path):
    src = tmp_path / "liste.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([f"Müşteri No: {KOD}"])
    ws.append([f"Başvuru {KOD} onaylandı"])
    wb.save(src)
    scan = office.scan(src, office.EXCEL, _kurallar())
    assert any(f.finding.source == "yayma" for f in scan.findings)
    out, _n, _w = office.mask(src, tmp_path / "m.xlsx", office.EXCEL, _kurallar())
    assert KOD not in office.all_text(Path(out).read_bytes())


def test_paragrafta_yayma_word(tmp_path: Path):
    src = tmp_path / "form.docx"
    d = docx.Document()
    d.add_paragraph(f"Müşteri No: {KOD}")
    d.add_paragraph(f"Ek belgede {KOD} numarası geçer.")
    d.save(src)
    out, _n, _w = office.mask(src, tmp_path / "m.docx", office.WORD, _kurallar())
    assert KOD not in office.all_text(Path(out).read_bytes())


def test_kisi_adi_tasiyan_sayfa_adi_degisir_ve_formul_baglanir(tmp_path: Path):
    src = tmp_path / "bordro.xlsx"
    wb = openpyxl.Workbook()
    ozet = wb.active
    ozet.title = "Özet"
    kisi = wb.create_sheet("Zeynep Kaya")
    kisi.append(["Ad Soyad", "Zeynep Kaya"])
    kisi.append(["Net", 1000])
    ozet["A1"] = "Toplam"
    ozet["B1"] = "='Zeynep Kaya'!B2*2"
    wb.save(src)
    out, _n, uyarilar = office.mask(src, tmp_path / "m.xlsx", office.EXCEL, _kurallar())
    metin = office.all_text(Path(out).read_bytes())
    assert "Zeynep" not in metin and "Kaya" not in metin
    assert any("sayfa adı" in u for u in uyarilar)
    sonuc = openpyxl.load_workbook(out)
    assert sonuc.sheetnames[0] == "Özet" and sonuc.sheetnames[1].startswith("Sayfa ")
    assert sonuc["Özet"]["B1"].value == f"='{sonuc.sheetnames[1]}'!B2*2"


def test_zaman_damgasi_kacak_denetimine_girmez(tmp_path: Path):
    src = tmp_path / "donem.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["Dönem", "Rapor"])
    wb.save(src)
    veri = src.read_bytes()
    metin = office.all_text(veri)
    assert "created" not in metin  # öğe adı zaten yazılmaz; değer de girmemeli
    import zipfile, io

    with zipfile.ZipFile(io.BytesIO(veri)) as z:
        core = z.read("docProps/core.xml").decode()
    import re

    damga = re.search(r"<dcterms:created[^>]*>([^<]+)<", core).group(1)
    assert damga not in metin


def test_turlu_ozel_ozellik_dosyayi_gecersiz_birakmaz(tmp_path: Path):
    """custom.xml'deki tamsayı özelliğinin değeri boşaltılınca dosya açılamıyordu; özellikler kaldırılır."""
    from openpyxl.packaging.custom import IntProperty, StringProperty

    src = tmp_path / "ozel.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["Rapor"])
    wb.custom_doc_props.append(IntProperty(name="Sürüm", value=3))
    wb.custom_doc_props.append(StringProperty(name="Hazırlayan", value="Zeynep Kaya"))
    wb.save(src)
    out, _n, _w = office.mask(src, tmp_path / "m.xlsx", office.EXCEL, _kurallar())
    openpyxl.load_workbook(out)  # açılabilmeli
    assert "Zeynep" not in office.all_text(Path(out).read_bytes())


def test_baslik_satiri_tablo_basliginin_altindaysa_da_bulunur(tmp_path: Path):
    """İlk satır tablo başlığıyken sütun sözlüğü ilk satırı başlık sayıyor ve sütunları tanımıyordu."""
    import datetime

    src = tmp_path / "liste.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["PERSONEL LİSTESİ 2025"])
    ws.append([])
    ws.append(["SIRA", "ADI SOYADI", "T.C. KİMLİK NO", "DOĞUM TARİHİ", "GÖREVİ"])
    ws.append([1, "Xorlin Qavtup", "11111111110", datetime.datetime(1990, 5, 17), "Teknisyen"])
    wb.save(src)
    out, _n, _w = office.mask(src, tmp_path / "m.xlsx", office.EXCEL, _kurallar())
    sonuc = openpyxl.load_workbook(out).active
    assert sonuc["A1"].value == "PERSONEL LİSTESİ 2025"  # başlığın üstü değişmez
    assert sonuc["B3"].value == "ADI SOYADI" and sonuc["E4"].value == "Teknisyen"
    assert "Xorlin" not in office.all_text(Path(out).read_bytes())
    assert not isinstance(sonuc["D4"].value, datetime.datetime)  # doğum tarihi değeri kalmaz


def test_sutun_kuraliyla_bulunan_ad_aciklama_sutununda_da_maskelenir(tmp_path: Path):
    """Sütun kuralı yalnızca maskeleme anında çalıştığından değer yayılmıyor, açıklamadaki ad kalıyordu."""
    src = tmp_path / "izin.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["İZİN TAKİP"])
    ws.append(["ADI SOYADI", "AÇIKLAMA"])
    ws.append(["Xorlin Qavtup", "Xorlin Qavtup raporlu; Qavtup yerine bakılacak"])
    wb.save(src)
    scan = office.scan(src, office.EXCEL, _kurallar())
    assert any(f.finding.source == "sütun" for f in scan.findings)
    out, _n, _w = office.mask(src, tmp_path / "m.xlsx", office.EXCEL, _kurallar())
    metin = office.all_text(Path(out).read_bytes())
    assert "Xorlin" not in metin and "Qavtup" not in metin
    sonuc = openpyxl.load_workbook(out).active
    assert sonuc["A2"].value == "ADI SOYADI" and "raporlu" in sonuc["B3"].value
