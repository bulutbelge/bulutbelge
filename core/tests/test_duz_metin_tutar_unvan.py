"""Fatura dışı düz metinde (risk, kontrol ve sözleşme kayıtları) tutar ve kurum unvanı kuralları cümleyi yutmaz.

28 Kasım 2026: CISO kayıtlarının maskelenmesinde "yalnızca ..." cümleleri 140 karaktere kadar "tutar",
içinde "A.Ş." geçen paragraflar baştan sona "kurum unvanı" sayılıyordu; çift yönlü maskelemede bu uzun
parçalar kurum tablosuna yazılıyordu. Tüm değerler sahtedir.
"""

from __future__ import annotations

import pytest

from bulutbelge_core.paste import scan_paste
from bulutbelge_core.rules import Rules


def _kurallar() -> Rules:
    r = Rules.default()
    for k in r.types:
        r.types[k].enabled = True
    return r


def _bulgular(metin: str, tur: str) -> list[str]:
    return [b.finding.value for b in scan_paste(metin, _kurallar()) if b.finding.type == tur]


@pytest.mark.parametrize(
    "metin",
    [
        "Yönetim arayüzüne yalnızca BT ekibinin bilgisayarlarından erişilebilir; diğer bütün adresler engellenir.",
        "Yedek diski yalnız iş süresince bağlı kalır ve kontrol edilir.",
        "Bu klasöre yalnız bir kişi erişebilir, on dakikada bir kontrol edilir.",
    ],
)
def test_yalniz_cumlesi_tutar_sayilmaz(metin):
    assert _bulgular(metin, "tutar") == []


@pytest.mark.parametrize(
    ("metin", "beklenen"),
    [
        ("Yalnız DörtBin AltıYüz TL Sıfır Kuruş", "DörtBin AltıYüz TL Sıfır Kuruş"),
        ("YALNIZ: #YÜZELLİBİN TÜRK LİRASI#", "#YÜZELLİBİN TÜRK LİRASI#"),
        ("Yalnız: Dört Bin Altı Yüz", "Dört Bin Altı Yüz"),
        ("Yalnız İki Bin Beş Yüz TL olarak ödenmiştir.", "İki Bin Beş Yüz TL"),
    ],
)
def test_yaziyla_tutar_hala_bulunur_ve_yalnizca_tutar_alinir(metin, beklenen):
    assert beklenen in _bulgular(metin, "tutar")
    assert all(len(v) <= len(beklenen) for v in _bulgular(metin, "tutar"))


def test_cumle_icindeki_unvan_yalnizca_ad_obegi_olarak_alinir():
    metin = (
        "Zafiyet ZF-07: Örnek Yazılım A.Ş. tarafından sağlanan modülde CVE-2024-12345 var; "
        "sözleşme bedeli yıllık 45.000 USD. Deneme Danışmanlık Ltd. Şti. ile gizlilik sözleşmesi yok."
    )
    unvanlar = _bulgular(metin, "kurum_unvani")
    assert "Örnek Yazılım A.Ş." in unvanlar
    assert "Deneme Danışmanlık Ltd. Şti." in unvanlar
    assert all(len(v) < 40 for v in unvanlar), unvanlar
    # Unvanın yuttuğu tutar artık ayrıca bulunur.
    assert "45.000 USD" in _bulgular(metin, "tutar")


def test_baglacli_unvan_ve_tek_satir_unvan():
    assert "Örnek Yazılım San. ve Tic. A.Ş." in _bulgular(
        "Ödeme yapılacak firma: Örnek Yazılım San. ve Tic. A.Ş. hesabına yapılır.", "kurum_unvani"
    )
    assert _bulgular("ÖRNEK BİLİŞİM A.Ş.", "kurum_unvani") == ["ÖRNEK BİLİŞİM A.Ş."]
    # Ad sözcüğü olmayan sonek tek başına unvan değildir.
    assert _bulgular("şirket türü a.ş. olarak seçildi", "kurum_unvani") == []
