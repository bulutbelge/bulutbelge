"""PDF'te değer yayma ve sınırlı kaçak denetimi (28 Kasım personel belgeleri denemesi bulguları, sahte veriyle):
bağlamıyla bulunan değerin bağlamsız öteki geçişi de maskelenir; kısa bir değerin başka sözcüklerin ya da
sayıların birleşmesinden "bulunması" kaçak sayılmaz; gerçek kaçak yine yakalanır."""
from __future__ import annotations

from pathlib import Path

import pymupdf

from bulutbelge_core.pdf import kalan_turler, mask_pdf, scan_pdf, _normalize
from bulutbelge_core.profiles import builtin_profiles
from bulutbelge_core.rules import Rules

KOD = "AB12CD34EF"  # sahte müşteri numarası


def _kurallar() -> Rules:
    return Rules.from_dict(next(p for p in builtin_profiles() if p["id"] == "musteri"))


def _pdf(tmp_path: Path, sayfalar: list[list[str]]) -> Path:
    yol = tmp_path / "belge.pdf"
    doc = pymupdf.open()
    for satirlar in sayfalar:
        page = doc.new_page()
        for i, s in enumerate(satirlar):
            page.insert_text((72, 72 + i * 20), s, fontsize=11)
    doc.save(yol)
    doc.close()
    return yol


def _metin(yol: Path) -> str:
    with pymupdf.open(yol) as d:
        return "\n".join(p.get_text() for p in d)


def test_baglamiyla_bulunan_deger_baglamsiz_geciste_de_maskelenir(tmp_path: Path):
    """Müşteri numarası "Müşteri No:" etiketinden sonra bulunuyor, ikinci sayfadaki cümle içinde bulunmuyordu;
    maskeli kopyada kalıyor ve kaçak denetimi dosyayı reddediyordu."""
    src = _pdf(tmp_path, [[f"Musteri No: {KOD}", "Tarih: 01.02.2025"], [f"Basvurunuz {KOD} ile alinmistir."]])
    tarama = scan_pdf(src, _kurallar())
    yayma = [f for f in tarama.findings if f.finding.source == "yayma"]
    assert [(f.page, f.finding.type) for f in yayma] == [(2, "musteri_no")]
    out = tmp_path / "maskeli.pdf"
    mask_pdf(src, out, _kurallar())
    assert KOD not in _metin(out)


def test_kisa_deger_komsu_sozcuklerin_birlesmesinden_kacak_sayilmaz():
    # "ing" tek başına geçmiyor; yalnızca "Toplanti ngi..." gibi birleşimde ya da sözcük içinde var.
    ham = "Toplanti\ningörnek\nMarketing ekibi\nSoyadi: [AD SOYAD]"
    assert kalan_turler({_normalize("ING"): "banka_bilgisi"}, ham) == []
    assert kalan_turler({_normalize("ING"): "banka_bilgisi"}, "Banka: ING / Sube 12") == ["banka_bilgisi"]


def test_kisa_tutar_tablodaki_komsu_sayilardan_olusmaz():
    ham = "Kesinti\n0\n0,0\n10,00 TL\n0/A"
    assert kalan_turler({_normalize("0,00"): "tutar"}, ham) == []
    assert kalan_turler({_normalize("0,00"): "tutar"}, "Toplam\n0,00 TL") == ["tutar"]


def test_ayracli_yazilan_uzun_deger_yine_kacaktir():
    """Telefon ya da kimlik numarası boşluklu, satır bölünmüş ya da parçalı yazılsa da kaçak sayılır."""
    v = _normalize("05321112233")
    assert kalan_turler({v: "telefon"}, "Cep: 0532 111 22 33") == ["telefon"]
    assert kalan_turler({v: "telefon"}, "Cep: 0532111\n2233") == ["telefon"]
    assert kalan_turler({v: "telefon"}, "Seri 9905321112233 kayitli") == []  # daha uzun bir sayının içi


def test_iki_karakterden_kisa_deger_denetlenmez():
    assert kalan_turler({"10": "tutar"}, "Madde 10") == []


def test_pdf_tablosunda_baslik_altindaki_sutun_maskelenir(tmp_path: Path):
    """"AD SOYAD", "SGK NO", "BABA ADI" başlıklı listede etiketsiz değerler (sözlükte olmayan ad, numara)
    kalıyordu; başlığın altındaki hücreler o sütunun türünden bulgu olur."""
    yol = tmp_path / "liste.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    sutunlar = [50, 90, 230, 340, 450]
    basliklar = ["SIRA", "AD SOYAD", "SGK NO", "BABA ADI", "GOREVI"]
    satirlar = [
        ["1", "Xorlin Qavtup", "1234567890123", "Melvo", "Teknisyen"],
        ["2", "Draven Ulsik", "9876543210987", "Kortan", "Muhendis"],
    ]
    for x, b in zip(sutunlar, basliklar):
        page.insert_text((x, 100), b, fontsize=9)
    for r, satir in enumerate(satirlar):
        for x, v in zip(sutunlar, satir):
            page.insert_text((x, 116 + r * 14), v, fontsize=9)
    page.insert_text((50, 300), "Liste Teknisyen kadrosu icin hazirlanmistir.", fontsize=9)
    doc.save(yol)
    doc.close()
    bulgular = {(f.finding.type, f.finding.value) for f in scan_pdf(yol, _kurallar()).findings}
    for beklenen in [("kisi_adi", "Xorlin Qavtup"), ("kisi_adi", "Melvo"), ("sgk", "1234567890123")]:
        assert beklenen in bulgular, beklenen
    assert not any(v in ("AD SOYAD", "GOREVI", "SGK NO") for _t, v in bulgular)  # başlıklar değer değildir
    out = tmp_path / "m.pdf"
    mask_pdf(yol, out, _kurallar())
    kalan = _metin(out)
    for v in ("Xorlin", "Draven", "Melvo", "Kortan", "1234567890123", "9876543210987"):
        assert v not in kalan, v
    assert "AD SOYAD" in kalan and "Teknisyen" in kalan and "hazirlanmistir" in kalan


def test_tablo_sutununa_dusen_uygunsuz_deger_alinmaz(tmp_path: Path):
    """Sayısal sütunun altına düşen sözcük (başka alanın etiketi) bulgu olmaz; dosya da reddedilmez."""
    yol = tmp_path / "form.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    for x, b in zip([50, 200, 350], ["PERSONEL ADI", "SIGORTA NO", "ISE GIRIS TARIHI"]):
        page.insert_text((x, 100), b, fontsize=9)
    for x, v in zip([50, 200, 350], ["Xorlin Qavtup", "1234567890123", "01.02.2024"]):
        page.insert_text((x, 116), v, fontsize=9)
    for x, v in zip([50, 200, 350], ["Adresi", "Telefon", "Imza"]):
        page.insert_text((x, 130), v, fontsize=9)
    doc.save(yol)
    doc.close()
    bulgular = {(f.finding.type, f.finding.value) for f in scan_pdf(yol, _kurallar()).findings}
    assert ("kisi_adi", "Xorlin Qavtup") in bulgular and ("sgk", "1234567890123") in bulgular
    assert not any(v in ("Adresi", "Telefon") for _t, v in bulgular)
    mask_pdf(yol, tmp_path / "m.pdf", _kurallar())
