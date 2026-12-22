"""text.scan: bulunan değerin öteki geçişleri de gelir; arayüz elemeyi bu alanlarla yapar (TAKIP AJ.20). Sahte veri."""

import json

from bulutbelge_engine.protocol import handle_line

METIN = "Ad Soyad: Ayşe Yılmaz\nYılmaz dilekçe verdi. AYŞE YILMAZ imzaladı."


def _tara(metin):
    return handle_line(json.dumps({"id": 1, "method": "text.scan", "params": {"text": metin}}))["result"]["findings"]


def test_oteki_gecisler_ve_eleme_alanlari_gelir():
    tam, soyad, buyuk = _tara(METIN)
    assert [METIN[f["span"][0]:f["span"][1]] for f in (tam, soyad, buyuk)] == ["Ayşe Yılmaz", "Yılmaz", "AYŞE YILMAZ"]
    assert {f["replacement"] for f in (tam, soyad, buyuk)} == {"[AD SOYAD]"}
    # Aynı değer tek anahtar: birini elemek ötekini de eler. Soyad, kaynağı elenince açılır.
    assert tam["value_key"] == buyuk["value_key"] != soyad["value_key"]
    assert soyad["sources"] == [tam["value_key"]] and tam["sources"] == buyuk["sources"] == []
