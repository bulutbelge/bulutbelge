"""Personel formlarındaki alanlar (28 Kasım personel belgeleri denemesi bulguları, sahte veriyle): anne/baba adı,
doğum yeri, ISO biçimli doğum tarihi, "AD, SOYAD" etiketi ve değeri alt satırda olan etiket."""
from __future__ import annotations

from bulutbelge_core.detect import detect
from bulutbelge_core.profiles import builtin_profiles
from bulutbelge_core.rules import Rules


def _kurallar() -> Rules:
    return Rules.from_dict(next(p for p in builtin_profiles() if p["id"] == "ik"))


def _degerler(metin: str, tur: str) -> list[str]:
    return [f.value for f in detect(metin, _kurallar()) if f.type == tur]


def test_anne_baba_adi():
    assert "Ayşe" in _degerler("Anne Adı: Ayşe\nBaba Adı: Mehmet", "kisi_adi")
    assert "Mehmet" in _degerler("Anne Adı: Ayşe\nBaba Adı: Mehmet", "kisi_adi")
    assert "AYŞE / ALİ" in _degerler("ANNE / BABA ADI : AYŞE / ALİ\nDOĞUM YERİ : KONYA", "kisi_adi")
    assert _degerler("Baba Adı: Telefon", "kisi_adi") == []


def test_dogum_yeri_adres_olarak_bulunur():
    assert "KONYA" in _degerler("DOĞUM YERİ / TARİHİ : KONYA / 01.01.1990", "adres")
    assert "Ankara" in _degerler("Doğum Yeri: Ankara", "adres")


def test_iso_dogum_tarihi():
    assert _degerler("Doğum Tarihi\n1990-05-17", "dogum_tarihi") == ["1990-05-17"]
    assert _degerler("Kayıt tarihi 2024-01-15", "dogum_tarihi") == []


def test_virgullu_ad_soyad_etiketi_ve_alt_satirdaki_deger():
    assert "Zeynep Kaya" in _degerler("AD, SOYAD : Zeynep Kaya", "kisi_adi")
    assert "Zeynep Kaya" in _degerler("Ad / Soyad:\nZeynep Kaya", "kisi_adi")
    assert "Zeynep Kaya" in _degerler("AD, SOYAD\n : \n, Zeynep Kaya", "kisi_adi")


def test_form_alanlarinda_tek_sozcuk_ad_ve_soyad():
    metin = "1 Adı Zeynep\n2 Soyadı Kaya\nÜrün Adı Kalem\nFirma Adı Örnek"
    bulunan = _degerler(metin, "kisi_adi")
    assert "Zeynep" in bulunan and "Kaya" in bulunan
    assert "Kalem" not in bulunan and "Örnek" not in bulunan
    # Başlık satırındaki etiketler değer değildir.
    for baslik in ("Adı Soyadı\nZeynep Kaya", "ADI SOYADI", "1 Adı / Soyadı"):
        assert not any(v.casefold() in ("soyadı", "soyadi") for v in _degerler(baslik, "kisi_adi")), baslik


def test_guclu_etiketten_sonra_virgulle_ikinci_ad():
    bulunan = " | ".join(_degerler("AD, SOYAD : Zeynep Kaya, Mehmet Demir", "kisi_adi"))
    assert "Zeynep Kaya" in bulunan and "Mehmet Demir" in bulunan


def test_gruplu_vkn_etiketle():
    from fake_data import fake_vkn

    v = fake_vkn()
    gruplu = f"{v[:3]} {v[3:6]} {v[6:]}"
    assert _degerler(f"Vergi No: {gruplu}", "vkn") == [gruplu]
    assert _degerler(f"Sipariş {gruplu}", "vkn") == []


def test_pdf_formunda_etiket_ve_deger_ayri_bloklarda(tmp_path):
    """Etiketler bir sütunda, değerler başka sütunda ve biraz kaymış satırda yazılır; metin sırasında
    etiketler alt alta geldiği için bulunmuyordu. Görsel satır taramasıyla bulunur ve silinir."""
    import pymupdf
    from bulutbelge_core.pdf import mask_pdf, scan_pdf

    yol = tmp_path / "form.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    etiketler = ["Adi", "Soyadi", "Baba Adi", "Dogum Yeri", "Dogum Tarihi"]  # varsayılan yazı tipi ASCII
    degerler = ["Zeynep", "Kaya", "Mehmet", "Konya", "1990-05-17"]
    for i, e in enumerate(etiketler):  # önce bütün etiketler (bir blok)
        page.insert_text((70, 120 + i * 15), e, fontsize=9)
    for i, d in enumerate(degerler):  # sonra bütün değerler, 3 nokta yukarıda
        page.insert_text((200, 117 + i * 15), d, fontsize=9)
    doc.save(yol)
    doc.close()
    tarama = scan_pdf(yol, _kurallar())
    bulunan = {f.finding.value for f in tarama.findings}
    assert {"Zeynep", "Kaya", "Mehmet", "Konya", "1990-05-17"} <= bulunan
    out = tmp_path / "m.pdf"
    mask_pdf(yol, out, _kurallar())
    with pymupdf.open(out) as d:
        kalan = d[0].get_text()
    # Adres yöntemi İK takımında "Sadece il": doğum yeri ili bilerek bırakılır; doğum tarihinden yalnızca yıl kalır.
    assert all(v not in kalan for v in ("Zeynep", "Kaya", "Mehmet", "1990-05-17"))
    assert "Dogum Tarihi" in kalan.replace("\n", " ") or "Tarihi" in kalan  # etiketler maskelenmez


def test_soyadi_adi_sirasi_ve_virgullu_deger():
    assert "Kaya Zeynep" in _degerler("SOYADI ADI : Kaya Zeynep", "kisi_adi")
    assert "Kaya, Zeynep" in _degerler("AD, SOYAD : Kaya, Zeynep", "kisi_adi")


def test_anne_baba_tire_ayraci_ve_alt_satirdaki_iki_nokta():
    bulunan = _degerler("BABA ADI- ANNE ADI\n : MEHMET - AYŞE", "kisi_adi")
    assert "MEHMET - AYŞE" in bulunan


def test_etiketli_hesap_numarasi():
    efatura = Rules.from_dict(next(p for p in builtin_profiles() if p["id"] == "efatura"))
    bulunan = [f.value for f in detect("Hesap : 12345678 9012", efatura) if f.type == "banka_bilgisi"]
    assert "12345678 9012" in bulunan


def test_etiketle_numara_arasinda_ara_metin_olan_vkn():
    from fake_data import fake_vkn

    v = fake_vkn()
    gruplu = f"{v[:3]} {v[3:6]} {v[6:]}"
    assert gruplu in _degerler(f"Vergi No: Merkez {gruplu}", "vkn")


def test_tek_basina_gecen_soyad_buyuk_harfliyse_maskelenir(tmp_path):
    import json as _json
    from pathlib import Path

    from bulutbelge_core.textdoc import mask_text_doc

    src = tmp_path / "not.txt"
    src.write_text("Ad Soyad: Zeynep Kaya\nBelge Kaya tarafından imzalandı. Sağlam kaya zemin.\n", encoding="utf-8")
    out, _n, _w = mask_text_doc(src, tmp_path / "m.txt", _kurallar())
    metin = Path(out).read_text(encoding="utf-8")
    assert "Kaya tarafından" not in metin and "Zeynep" not in metin
    assert "kaya zemin" in metin  # küçük harfli sıradan sözcük kalır


def test_hitapla_anilan_kisi():
    assert "Ahmet" in _degerler("Ahmet Bey ile görüşüldü.", "kisi_adi")
    assert "Ayşe" in _degerler("Rapor Ayşe Hanım'a iletildi.", "kisi_adi")
    assert "Mehmet" in _degerler("Genel Müdür Mehmet Bey onayladı.", "kisi_adi")
    assert _degerler("Müdür Bey toplantıda.", "kisi_adi") == []
