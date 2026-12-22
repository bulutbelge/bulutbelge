"""MB.8: "Vergi Kimlik No" etiketli, 5 ile başlayan 10 haneli değer telefon değil VKN'dir.

Cep telefonu kalıbı (5xx xxx xx xx, başta 0 olmadan) 5 ile başlayan VKN'ye de uyar; etiket hemen
önünde VKN diyorsa tür VKN olur. Değer her durumda maskelenir; düzeltme yalnızca türü ilgilendirir.
Numaralar üretilmiş sahte değerlerdir.
"""

import pytest

from bulutbelge_core.detect import MEDIUM, HIGH, detect
from bulutbelge_core.rules import Rules
from bulutbelge_core.validators import vkn_valid

# 5 ile başlayan, kontrol hanesi tutan ve tutmayan sahte VKN'ler.
VKN5 = next(f"{i:010d}" for i in range(5123456000, 5123459999) if vkn_valid(f"{i:010d}"))
VKN5_GECERSIZ = next(f"{i:010d}" for i in range(5123456000, 5123459999) if not vkn_valid(f"{i:010d}"))


def _bul(metin: str, rules: Rules | None = None):
    return [(f.type, f.value, f.confidence) for f in detect(metin, rules or Rules.from_dict(None))]


@pytest.mark.parametrize(
    "etiket",
    ["Vergi Kimlik No:", "Vergi No:", "VKN:", "VERGİ KİMLİK NO:", "Vergi Kimlik Numarası", "V.K.N."],
)
def test_vkn_etiketli_5_ile_baslayan_deger_vkn_sayilir(etiket):
    bulgular = _bul(f"Satıcı {etiket} {VKN5}")
    assert ("vkn", VKN5, HIGH) in bulgular
    assert not any(t == "telefon" for t, _, _ in bulgular)


def test_kontrol_hanesi_tutmasa_da_vkn_etiketliyse_vkn_olarak_maskelenir():
    bulgular = _bul(f"Vergi Kimlik No: {VKN5_GECERSIZ}")
    assert ("vkn", VKN5_GECERSIZ, MEDIUM) in bulgular
    assert not any(t == "telefon" for t, _, _ in bulgular)


def test_etiket_onceki_satirda_ise_de_vkn_sayilir():
    assert ("vkn", VKN5, HIGH) in _bul(f"Vergi Kimlik No:\n{VKN5}")


def test_vergi_dairesi_satirindaki_telefon_telefon_kalir():
    bulgular = _bul(f"Vergi Dairesi: Kadıköy Tel: {VKN5}")
    assert any(t == "telefon" and v == VKN5 for t, v, _ in bulgular)


def test_etiketsiz_cep_telefonu_telefon_kalir():
    assert any(t == "telefon" for t, _, _ in _bul("Bize 0532 123 45 67 numarasından ulaşın."))


def test_vkn_turu_kapaliysa_deger_telefon_olarak_yine_maskelenir():
    kurallar = Rules.from_dict({"types": {"vkn": {"enabled": False}}})
    bulgular = _bul(f"Vergi Kimlik No: {VKN5}", kurallar)
    assert any(v == VKN5 for _, v, _ in bulgular)
