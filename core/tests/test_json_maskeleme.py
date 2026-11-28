"""JSON maskeleme (28 Kasım CISO denemesi bulguları, sahte veriyle): yapı bozulmaz, alan adına göre tespit,
değer yayma, kimlik içindeki rastlantısal eşleşme kaçak sayılmaz, sayı belirteci tırnaklanır, iki tarih kart
sanılmaz."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from bulutbelge_core.detect import detect
from bulutbelge_core.validators import luhn_valid
from bulutbelge_core.pdf import PdfError
from bulutbelge_core.profiles import builtin_profiles
from bulutbelge_core.rules import Rules
from bulutbelge_core.textdoc import mask_text_doc, scan_text_doc

from fake_data import fake_tc


def _kurallar(kimlik: str = "musteri") -> Rules:
    return Rules.from_dict(next(p for p in builtin_profiles() if p["id"] == kimlik))


def _maskele(tmp_path: Path, veri, kimlik: str = "musteri") -> tuple[str, object]:
    src = tmp_path / "kayitlar.json"
    src.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")
    out, _n, _w = mask_text_doc(src, tmp_path / "maskeli.json", _kurallar(kimlik))
    metin = Path(out).read_text(encoding="utf-8")
    return metin, json.loads(metin)  # geçerli JSON olmalı


def test_kurum_unvani_json_yapisini_bozmaz(tmp_path: Path):
    """entities bulgusu: unvanın yerine yazılan değer tırnağı ve virgülü silip JSON'u bozuyordu."""
    veri = [
        {"name": "Örnek Yazılım Danışmanlık A.Ş.", "description": "Tedarikçi \"Örnek Yazılım Danışmanlık A.Ş.\"", "ref_id": "x1"},
        {"name": "Deneme Lojistik Ltd. Şti.", "description": "", "ref_id": "x2"},
    ]
    metin, sonuc = _maskele(tmp_path, veri, "efatura")
    assert len(sonuc) == 2 and [k["ref_id"] for k in sonuc] == ["x1", "x2"]
    assert "Örnek Yazılım" not in metin and "Deneme Lojistik" not in metin


def test_alan_adina_gore_tespit(tmp_path: Path):
    veri = [{"first_name": "Zeynep", "last_name": "Kaya", "email": "zeynep.kaya@example.com", "username": "zkaya", "is_active": True}]
    metin, sonuc = _maskele(tmp_path, veri)
    assert all(s not in metin for s in ("Zeynep", "Kaya", "zeynep.kaya@example.com", "zkaya"))
    assert sonuc[0]["is_active"] is True


def test_deger_yayma_ayni_degerin_her_gecisini_maskeler(tmp_path: Path):
    """Bağlamıyla bulunan ad, başka alanda bağlamsız (küçük harfle, yol içinde) geçince de maskelenir."""
    veri = [
        {"owner": "Sorumlu: Zeynep Kaya", "description": "Yedekler ortak/zeynep kaya/arsiv klasöründe."},
        {"owner": "Sorumlu: Zeynep Kaya", "observation": "Zeynep Kaya izindeyken Kaya'ya devredildi."},
    ]
    metin, _ = _maskele(tmp_path, veri)
    assert "zeynep kaya" not in metin.casefold()


def test_uuid_icindeki_kisa_ad_kacak_sayilmaz(tmp_path: Path):
    """Kaçak denetimi ham metinde noktalamasız aradığında kısa ad (ör. "Ece") onaltılık kimlik içinde
    rastlantıyla "bulunuyor" ve kaydı engelliyordu; artık yalnızca değerlerde sözcük sınırıyla aranır."""
    veri = [{"id": "3ece9a10-0000-4000-8000-000000000001", "first_name": "Ece", "last_name": "Demir"}]
    metin, sonuc = _maskele(tmp_path, veri)
    assert sonuc[0]["id"] == "3ece9a10-0000-4000-8000-000000000001"
    assert "Demir" not in metin


def test_kacak_denetimi_gercek_kacagi_yine_yakalar(tmp_path: Path):
    """Değerin bir geçişi elle dışarıda bırakılırsa değil; maskelenen değer başka alanda kalırsa durdurur."""
    from bulutbelge_core.textdoc import _verify, TextFinding
    from bulutbelge_core.detect import Finding

    f = Finding("kisi_adi", 0, 11, "Zeynep Kaya", "yüksek")
    tf = TextFinding("t:0:11", f, "[AD SOYAD]")

    class _Tarama:
        fmt = "json"
        findings = [tf]

    with pytest.raises(PdfError, match="Kişi adı"):
        _verify('{"a": "[AD SOYAD]", "b": "zeynep  kaya geldi"}', _Tarama(), [tf])
    with pytest.raises(PdfError, match="JSON yapısını bozacaktı"):
        _verify('{"a": [AD SOYAD], "b": 1}', _Tarama(), [tf])


def test_sayi_belirtecindeki_deger_tirnakli_dizeye_cevrilir(tmp_path: Path):
    tc = int(fake_tc())
    metin, sonuc = _maskele(tmp_path, [{"kimlik": tc, "adet": 3}])
    assert str(tc) not in metin
    assert isinstance(sonuc[0]["kimlik"], str) and sonuc[0]["adet"] == 3


def test_bozuk_json_duz_metin_olarak_taranir(tmp_path: Path):
    src = tmp_path / "bozuk.json"
    src.write_text('{"ad": "Zeynep Kaya", ', encoding="utf-8")
    scan = scan_text_doc(src, _kurallar())
    assert scan.fmt == "txt"


def test_yan_yana_iki_tarih_kart_sanilmaz():
    """İki tarihin rakamları Luhn'dan rastlantıyla geçse de "karışık yazım" kartı olmaz."""
    kurallar = _kurallar()
    bulundu = False
    for gun in range(1, 29):
        for gun2 in range(1, 29):
            metin = f"Dönem {gun:02d}.01.2025 ({gun2:02d}.02.2025 tarihine kadar)"
            rakam = "".join(c for c in metin if c.isdigit())
            if 13 <= len(rakam) <= 19 and luhn_valid(rakam):
                bulundu = True
                assert "kredi_karti" not in {f.type for f in detect(metin, kurallar)}, metin
    assert bulundu  # sınama gerçekten Luhn'dan geçen bir örnek içermeli


def test_onaltilik_kimlik_icindeki_rakamlar_kisisel_veri_sayilmaz(tmp_path: Path):
    """UUID ya da özet içindeki rakam dizisi geçerli TC/VKN olsa da bulgu olmaz; aynı numara düz metinde bulunur."""
    tc = fake_tc()
    kurallar = _kurallar()
    uuid = f"3f2a9c10-0000-4000-8000-e{tc}"
    ozet = f"a{tc}{tc}bc"  # 25 karakter, harf ve rakam karışık
    assert len(uuid.split("-")[-1]) == 12 and len(ozet) >= 24
    for metin in (f"kayıt {uuid} güncellendi", f"özet {ozet} doğrulandı"):
        assert "tc_kimlik" not in {f.type for f in detect(metin, kurallar)}, metin
    assert "tc_kimlik" in {f.type for f in detect(f"TC: {tc}", kurallar)}
    metin, sonuc = _maskele(tmp_path, [{"id": uuid, "aciklama": f"TC {tc}"}])
    assert sonuc[0]["id"] == uuid and tc not in sonuc[0]["aciklama"]


def test_ettn_acikken_uuid_yine_ettn_olur():
    kurallar = Rules.from_dict(next(p for p in builtin_profiles() if p["id"] == "efatura"))
    uuid = "3f2a9c10-0000-4000-8000-000000000001"
    assert "ettn" in {f.type for f in detect(f"ETTN {uuid}", kurallar)}
