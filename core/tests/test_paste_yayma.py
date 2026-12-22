"""Yapıştırılan metinde değer yayma ve eleme (TAKIP AJ.20). Tüm veriler sahtedir."""

import pytest

from bulutbelge_core.allowlist import AllowMatcher, value_hash
from bulutbelge_core.paste import clean_text, expand_excluded, scan_paste
from bulutbelge_core.pseudonym import Pseudonyms
from bulutbelge_core.rules import Rules

METIN = "Ad Soyad: Ayşe Yılmaz\nYılmaz dilekçe verdi. ayşe yılmaz imzaladı."


def _id(bulgular, deger):
    return next(p.id for p in bulgular if p.finding.value == deger)


def _temiz(metin, bulgular, *elenen):
    return clean_text(metin, bulgular, expand_excluded(bulgular, {_id(bulgular, d) for d in elenen}))


def test_bulunan_adin_oteki_gecisleri_de_maskelenir():
    bulgular = scan_paste(METIN, Rules.default())
    assert [p.finding.value for p in bulgular] == ["Ayşe Yılmaz", "Yılmaz", "ayşe yılmaz"]
    assert all(p.id == f"p:{p.finding.start}:{p.finding.end}" for p in bulgular)
    assert clean_text(METIN, bulgular) == "Ad Soyad: [AD SOYAD]\n[AD SOYAD] dilekçe verdi. [AD SOYAD] imzaladı."


def test_siradan_sozcuk_ve_baska_sozcugun_ici_maskelenmez():
    metin = "Ad Soyad: Ayşe Kaya\nkaya zemin üzerinde Kayalar mevkii."
    assert clean_text(metin, scan_paste(metin, Rules.default())).endswith("\nkaya zemin üzerinde Kayalar mevkii.")


@pytest.mark.parametrize("elenen", ["Ayşe Yılmaz", "ayşe yılmaz"])
def test_elenen_degerin_oteki_gecisleri_acik_kalir(elenen):
    assert _temiz(METIN, scan_paste(METIN, Rules.default()), elenen) == METIN


def test_yalniz_soyad_elenirse_tam_ad_maskeli_kalir():
    cikti = _temiz(METIN, scan_paste(METIN, Rules.default()), "Yılmaz")
    assert cikti == "Ad Soyad: [AD SOYAD]\nYılmaz dilekçe verdi. [AD SOYAD] imzaladı."


def test_soyadi_maskeli_baska_kisi_de_tasiyorsa_soyad_acilmaz():
    metin = "Ad Soyad: Ayşe Yılmaz\nAd Soyad: Mehmet Yılmaz\nYılmaz dilekçe verdi."
    bulgular = scan_paste(metin, Rules.default())
    assert _temiz(metin, bulgular, "Ayşe Yılmaz") == "Ad Soyad: Ayşe Yılmaz\nAd Soyad: [AD SOYAD]\n[AD SOYAD] dilekçe verdi."
    assert _temiz(metin, bulgular, "Ayşe Yılmaz", "Mehmet Yılmaz") == metin


def test_bilinmeyen_kimlik_elemeyi_etkilemez():
    bulgular = scan_paste(METIN, Rules.default())
    assert expand_excluded(bulgular, {"p:999:1000"}) == set()


def test_takma_adda_ayni_deger_ayni_takma_adi_alir():
    metin = "Ad Soyad: Ayşe Yılmaz\nAYŞE YILMAZ aradı, ayşe yılmaz yazdı. Yılmaz geldi, YILMAZ gitti."
    rules = Rules.from_dict({"types": {"kisi_adi": {"enabled": True, "method": "takma_ad"}}})
    rules.pseudonyms = Pseudonyms()
    cikti = clean_text(metin, scan_paste(metin, rules))
    assert cikti == "Ad Soyad: Kişi-1\nKişi-1 aradı, Kişi-1 yazdı. Kişi-2 geldi, Kişi-2 gitti."
    # Yazılış farkı kasaya ayrı bir giriş bırakmaz.
    assert [v[1] for v in rules.pseudonyms.table["kisi_adi"]["values"].values()] == ["Ayşe Yılmaz", "Yılmaz"]


def test_ozel_kalip_kendi_etiketiyle_yayilir():
    rules = Rules.from_dict({"patterns": [{"name": "Proje", "pattern": r"(?<=Kod: )Mavi Kartal", "method": "etiket"}]})
    metin = "Kod: Mavi Kartal\nmavi kartal sürüyor."
    assert clean_text(metin, scan_paste(metin, rules)) == "Kod: [PROJE]\n[PROJE] sürüyor."


def test_bir_daha_maskeleme_denen_soyad_yayilmaz():
    salt = b"0123456789abcdef"
    rules = Rules.default()
    rules.allow = AllowMatcher({value_hash("Yılmaz", salt)}, salt)
    cikti = clean_text(METIN, scan_paste(METIN, rules))
    assert cikti == "Ad Soyad: [AD SOYAD]\nYılmaz dilekçe verdi. [AD SOYAD] imzaladı."


def test_ayracli_tablo_dosya_yolundaki_taramayla_ayni_kalir():
    from bulutbelge_core.textdoc import _scan_text

    metin = "ad,soyad,not\nZeynep,Örnekoğlu,zeynep aradı\nKemal,Denemeli,y\n"
    rules = Rules.from_dict({"column_rules": [{"header": "ad", "type": "kisi_adi"}, {"header": "soyad", "type": "kisi_adi"}]})
    beklenen = [(f.finding, f.replacement) for f in _scan_text(metin, "csv", "utf-8", rules).findings]
    assert [(p.finding, p.replacement) for p in scan_paste(metin, rules)] == beklenen


def test_ayracli_tabloda_eleme_hucre_hucredir():
    metin = "ad,not\nZeynep Örnek,x\nZeynep Örnek,y\n"
    bulgular = scan_paste(metin, Rules.from_dict({"column_rules": [{"header": "ad", "type": "kisi_adi"}]}))
    assert expand_excluded(bulgular, {bulgular[0].id}, table=True) == {bulgular[0].id}
