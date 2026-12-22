"""Metin ucunda ayraçlı tablo. Tüm veriler sahtedir."""

import pytest

from bulutbelge_core.paste import clean_text, is_delimited_table, scan_paste
from bulutbelge_core.rules import Rules

RULES = {"column_rules": [
    {"header": "ad", "type": "kisi_adi"},
    {"header": "soyad", "type": "kisi_adi"},
    {"header": "email", "type": "eposta"},
]}


def _maskele(text: str) -> str:
    rules = Rules.from_dict(RULES)
    return clean_text(text, scan_paste(text, rules))


def test_csv_sutun_basligi_kurali_metinde_uygulanir():
    metin = "ad,soyad,email,not\nZeynep,Örnekoğlu,sahte1@example.test,x\nKemal,Denemeli,sahte2@example.test,y\n"
    cikti = _maskele(metin)
    for sahte in ("Zeynep", "Örnekoğlu", "Kemal", "Denemeli", "sahte1@example.test"):
        assert sahte not in cikti
    assert cikti.splitlines()[0] == "ad,soyad,email,not"
    assert [len(s.split(",")) for s in cikti.splitlines()] == [4, 4, 4]


def test_tsv_ayni_sekilde_islenir():
    metin = "ad\tsoyad\temail\nZeynep\tÖrnekoğlu\tsahte1@example.test\n"
    cikti = _maskele(metin)
    assert "Zeynep" not in cikti and "Örnekoğlu" not in cikti
    assert cikti.splitlines()[0] == "ad\tsoyad\temail" and cikti.count("\t") == 4


def test_tablo_algilama_temkinli():
    assert is_delimited_table("ad,soyad\nA,B\n")
    assert not is_delimited_table("ad,soyad\n")  # tek satır
    assert not is_delimited_table("Merhaba, nasılsınız\nİyiyim\n")  # tutarsız sütun
    assert not is_delimited_table("Sayın Zeynep Örnek, toplantı yarın.\nSaygılar, Kemal Deneme\n")  # düz metin


def test_duz_metin_davranisi_degismez():
    metin = "Merhaba, sahte1@example.test adresine yazın."
    assert "sahte1@example.test" not in _maskele(metin)


def test_mask_paste_yayar_ve_dosya_okumayla_ayni_sonucu_verir(tmp_path):
    from bulutbelge_core.paste import mask_paste
    from bulutbelge_core.readout import read_masked

    metin = "Başvuran: Ayşe Yılmaz, TC 12345678950.\nYılmaz dün aradı, ayşe yılmaz yine arayacak.\n"
    dosya = tmp_path / "not.txt"
    dosya.write_text(metin, encoding="utf-8")
    rules = Rules.default()
    temiz, bulgular = mask_paste(metin, rules)
    assert temiz == read_masked(str(dosya), rules).text
    assert "ılmaz" not in temiz and len(bulgular) == 4


def test_mask_paste_ortusen_bulguda_durur(monkeypatch):
    from bulutbelge_core import paste
    from bulutbelge_core.detect import HIGH, Finding
    from bulutbelge_core.pdf import PdfError

    ic_ice = [paste.PasteFinding(f"p:{a}:{b}", Finding("adres", a, b, "x", HIGH), "[ADRES]") for a, b in ((0, 20), (5, 9))]
    monkeypatch.setattr(paste, "scan_paste", lambda *_a: list(ic_ice))
    with pytest.raises(PdfError, match="örtüşüyor"):
        paste.mask_paste("sahte adres satırı burada", Rules.default())
