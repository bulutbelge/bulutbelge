"""Kimlik kartı gibi "etiket üstte, değer altta" alanlar (TAKIP MB.7). Değerler sahtedir."""

from bulutbelge_core.kart_alanlari import Kutu, kart_alanlari


def _degerler(satirlar, kutular=None):
    return [(b.tur, satirlar[b.satir][b.bas:b.son]) for b in kart_alanlari(satirlar, kutular)]


def test_konumsuz_alt_satir():
    satirlar = ["T.C. Kimlik No / TR Identity No", "10000000146", "Soyadı / Surname", "YILMAZ",
                "Adı / Given Name(s)", "AYŞE", "Doğum Tarihi / Date of Birth", "14.03.1988"]
    assert _degerler(satirlar) == [("kisi_adi", "YILMAZ"), ("kisi_adi", "AYŞE"), ("dogum_tarihi", "14.03.1988")]


def test_iki_sutun_konumla():
    # Yeni kimlik: "Doğum Tarihi" ile "Cinsiyet" yan yana; değerleri de yan yana. OCR sırası satır satır.
    satirlar = ["Soyadı / Surname", "YILMAZ", "Adı / Given Name(s)", "AYŞE NUR",
                "Doğum Tarihi / Date of Birth", "Cinsiyet / Gender", "14.03.1988", "K/F",
                "Seri No / Document No", "Son Geçerlilik / Valid Until", "A12K45678", "14.03.2033"]
    kutular = [Kutu(0.35, 0.20, 0.20, 0.03), Kutu(0.35, 0.24, 0.15, 0.05),
               Kutu(0.35, 0.32, 0.22, 0.03), Kutu(0.35, 0.36, 0.20, 0.05),
               Kutu(0.35, 0.44, 0.25, 0.03), Kutu(0.68, 0.44, 0.18, 0.03),
               Kutu(0.35, 0.48, 0.18, 0.05), Kutu(0.68, 0.48, 0.05, 0.05),
               Kutu(0.35, 0.56, 0.22, 0.03), Kutu(0.68, 0.56, 0.25, 0.03),
               Kutu(0.35, 0.60, 0.18, 0.05), Kutu(0.68, 0.60, 0.18, 0.05)]
    # Son geçerlilik tarihi doğum tarihi sayılmaz; seri no bu adımın konusu değil.
    assert _degerler(satirlar, kutular) == [("kisi_adi", "YILMAZ"), ("kisi_adi", "AYŞE NUR"),
                                            ("dogum_tarihi", "14.03.1988")]


def test_ayni_satirda_deger_varsa_cekirdege_birakir():
    assert _degerler(["Adı Soyadı: Ayşe Yılmaz", "Telefon"]) == []


def test_ad_olmayan_deger_alinmaz():
    satirlar = ["Adı / Given Name(s)", "12345", "Soyadı", "Doğum Tarihi / Date of Birth", "bilinmiyor"]
    assert _degerler(satirlar) == []


def test_anne_baba_adi():
    assert _degerler(["Anne Adı / Mother's Name", "FATMA", "Baba Adı / Father's Name", "ALİ"]) == [
        ("kisi_adi", "FATMA"), ("kisi_adi", "ALİ")]


# Gerçek bir kart fotoğrafının değersiz tanısındaki düzen (konum, yazı boyu, satır sırası, harf sayısı);
# metinler sahte, OCR bozulmaları tanıdaki biçime uygun: "Soyadl/ Sumame", "Ad 1 Gven Name(s)", Türkçe
# kısmı okunmamış ve sağa kaymış "Dogum Tarihi" etiketi. Görsel 3723x2372.
_GERCEK_DUZEN = [
    (0.16, 0.08, 0.062, "TÜRKİYE CUMHURİYETİ KİMLİK KARTI"),
    (0.26, 0.14, 0.043, "REPUBLIC OF TURKIYE IDENTITY CARD"),
    (0.03, 0.20, 0.046, "TC KIMLK NO IDENTITY NO"),
    (0.06, 0.26, 0.059, "10000000146"),
    (0.35, 0.38, 0.038, "Soyadl/ Sumame"),
    (0.34, 0.42, 0.053, "KARAKAYA"),
    (0.35, 0.49, 0.039, "Ad 1 Gven Name(s)"),
    (0.34, 0.53, 0.050, "SELİN"),
    (0.46, 0.61, 0.030, "1l Dafte of Birth"),
    (0.61, 0.60, 0.034, "Cinsiyeti / Gender"),
    (0.34, 0.65, 0.053, "14.03.1988"),
    (0.60, 0.65, 0.059, "K/E"),
    (0.82, 0.66, 0.040, "A1234B"),
    (0.35, 0.72, 0.036, "Sen No / Da"),
    (0.49, 0.72, 0.027, "Dcument No"),
    (0.61, 0.71, 0.038, "Uyruğu / Nationality"),
    (0.34, 0.76, 0.051, "A12K45678"),
    (0.60, 0.76, 0.058, "T.C./TUR"),
    (0.35, 0.82, 0.039, "Son Gecerk"),
    (0.47, 0.82, 0.034, "/ Valid Unti"),
    (0.61, 0.82, 0.034, "Anne Adi / Mothers"),
    (0.34, 0.87, 0.057, "14.03.2034"),
]


def test_gercek_kart_duzeni_ocr_bozuk_etiketler():
    satirlar = [s for *_, s in _GERCEK_DUZEN]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in _GERCEK_DUZEN]
    bul = {(satirlar[b.satir][b.bas:b.son], b.tur) for b in kart_alanlari(satirlar, kutular)}
    assert ("KARAKAYA", "kisi_adi") in bul
    assert ("SELİN", "kisi_adi") in bul
    assert ("14.03.1988", "dogum_tarihi") in bul
    # Son geçerlilik tarihi, cinsiyet, uyruk, seri no değer sayılmaz.
    assert {d for d, _ in bul} == {"KARAKAYA", "SELİN", "14.03.1988"}


def test_kart_kipi_kart_olmayan_belgede_acilmaz():
    # Sıradan yazıda "birth" geçmesi kart kipini açmaz; konumlu alt satır ad sayılmaz.
    satirlar = ["Please bring a copy of birth certificate", "Ahmet Bey"]
    kutular = [Kutu(0.1, 0.1, 0.6, 0.03), Kutu(0.1, 0.15, 0.2, 0.03)]
    assert kart_alanlari(satirlar, kutular) == []


def test_etiketi_hic_taninmayan_ad_konumdan_bulunur():
    # Soyadı etiketi tanınmayacak kadar bozuk ("Scvacl/ Sunarc"); altındaki büyük harfli satır yine ad.
    duzen = [(x, y, h, "Scvacl/ Sunarc" if s == "Soyadl/ Sumame" else s) for x, y, h, s in _GERCEK_DUZEN]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    bul = {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)}
    assert bul == {"KARAKAYA", "SELİN", "14.03.1988"}


def test_bozuk_etiket_yanlis_ture_benzese_de_ad_bulunur():
    # Soyadı etiketi "doğum"a benzer okunmuş ("Dogun/ Sunarc"); altındaki büyük harfli satır yine ad.
    duzen = [(x, y, h, "Dogun/ Sunarc" if s == "Soyadl/ Sumame" else s) for x, y, h, s in _GERCEK_DUZEN]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    bul = {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)}
    assert bul == {"KARAKAYA", "SELİN", "14.03.1988"}


def test_etikete_benzeyen_soyadi_elenmez():
    # "GENDERLİ" gibi bir soyadı ad dışı etikete %80 benzer; %90 eşiğinde değer olarak kalır.
    duzen = [(x, y, h, "GENDERLİ" if s == "KARAKAYA" else s) for x, y, h, s in _GERCEK_DUZEN]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    assert "GENDERLİ" in {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)}


def test_kiril_benzer_harfli_ve_aksanli_etiket():
    # OCR'ın Latin yerine Kiril benzerleri ve birleşik aksan verdiği etiket satırı da etiket adayıdır.
    duzen = [(x, y, h, "Ѕоуаdı̇ Ѕurnаmе" if s == "Soyadl/ Sumame" else s) for x, y, h, s in _GERCEK_DUZEN]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    assert "KARAKAYA" in {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)}


def test_etiketsiz_kural_gurultuyu_ad_saymaz():
    # Gürültülü OCR: kısa çöp satırların altındaki tek harflik parçalar ad sayılmaz.
    satirlar = ["TÜRKİYE CUMHURİYETİ KİMLİK KARTI", "xx”", "Ab c", "~ Ka", "Ze"]
    kutular = [Kutu(0.1, 0.05, 0.7, 0.06), Kutu(0.4, 0.40, 0.03, 0.016), Kutu(0.38, 0.42, 0.1, 0.03),
               Kutu(0.4, 0.60, 0.05, 0.02), Kutu(0.4, 0.63, 0.04, 0.04)]
    assert kart_alanlari(satirlar, kutular) == []


def test_soyad_etiketi_hic_okunmasa_ad_etiketinin_ustunden_bulunur():
    # OCR küçük "Soyadı / Surname" etiketini hiç vermedi; soyadı "Adı" etiketinin hemen üstünde.
    duzen = [d for d in _GERCEK_DUZEN if d[3] != "Soyadl/ Sumame"]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    assert {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)} == {"KARAKAYA", "SELİN", "14.03.1988"}


def test_bosluksuz_birlesmis_etiket_taninir():
    duzen = [(x, y, h, "AdıGivenName(s)" if s == "Ad 1 Gven Name(s)" else s) for x, y, h, s in _GERCEK_DUZEN
             if s != "Soyadl/ Sumame"]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    assert {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)} == {"KARAKAYA", "SELİN", "14.03.1988"}


def test_etiketi_okunamayan_soyad_alttaki_etiketten_bulunur():
    # Soyadı etiketi yok, "Adı" etiketi de tanınmayacak kadar bozuk; soyadı altındaki küçük satırdan bulunur.
    duzen = [(x, y, h, "Qwzxkvbnmpty)" if s == "Ad 1 Gven Name(s)" else s) for x, y, h, s in _GERCEK_DUZEN
             if s != "Soyadl/ Sumame"]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    assert {satirlar[b.satir][b.bas:b.son] for b in kart_alanlari(satirlar, kutular)} == {"KARAKAYA", "SELİN", "14.03.1988"}


def test_rapid_metin_satir_kutularini_karakterlere_boler(monkeypatch):
    import pymupdf
    from bulutbelge_core import pdf

    class SahteMotor:
        def __call__(self, img):
            return [([[100, 50], [300, 50], [300, 90], [100, 90]], "AB CD", 0.9)], None

    monkeypatch.setattr(pdf, "_rapidocr", lambda: SahteMotor())
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=200)
    text, boxes = pdf._rapid_metin(page)
    assert text == "AB CD\n" and boxes[-1] is None
    assert boxes[0].x0 == 100 and abs(boxes[4].x1 - 300) < 1e-6 and boxes[0].y0 == 50 and boxes[0].y1 == 90


def test_iki_etiket_de_okunmasa_soyad_adin_ustunden_bulunur():
    # "Soyadı" ve "Adı" etiket satırları hiç algılanmadı; "Ad" değeri başka yoldan bulununca üstündeki soyadı.
    duzen = [d for d in _GERCEK_DUZEN if d[3] not in ("Soyadl/ Sumame", "Ad 1 Gven Name(s)")]
    satirlar = [s for *_, s in duzen]
    kutular = [Kutu(x, y, len(s) * h * 0.55 / 1.57, h) for x, y, h, s in duzen]
    from bulutbelge_core import kart_alanlari as ka
    i_ad = satirlar.index("SELİN")
    assert ka._etiket_ustundeki_ad(satirlar.index("KARAKAYA"), satirlar, kutular, set(), {i_ad})
    assert not ka._etiket_ustundeki_ad(satirlar.index("KARAKAYA"), satirlar, kutular, set(), set())


def _sahte_onnx(monkeypatch, kapat):
    import sys
    import types

    from bulutbelge_core import pdf

    sira = []
    ort = types.ModuleType("onnxruntime")
    ort.disable_telemetry_events = lambda: (sira.append("telemetri kapalı"), kapat())
    rapid = types.ModuleType("rapidocr_onnxruntime")
    rapid.RapidOCR = lambda **kw: sira.append(("RapidOCR", kw) if kw else "RapidOCR") or "motor"
    monkeypatch.setitem(sys.modules, "onnxruntime", ort)
    monkeypatch.delenv(pdf.RAPIDOCR_REC_ENV, raising=False)
    monkeypatch.setitem(sys.modules, "rapidocr_onnxruntime", rapid)
    monkeypatch.setattr(pdf, "_RAPID", None)
    return pdf, sira


def test_onnx_telemetrisi_rapidocr_yuklenmeden_kapatilir(monkeypatch):
    pdf, sira = _sahte_onnx(monkeypatch, lambda: None)
    assert pdf._rapidocr() == "motor"
    assert sira == ["telemetri kapalı", "RapidOCR"]


def test_latin_tanima_modeli_verilirse_kullanilir(monkeypatch, tmp_path):
    pdf, sira = _sahte_onnx(monkeypatch, lambda: None)
    model = tmp_path / "latin_PP-OCRv5_rec_mobile.onnx"
    model.write_bytes(b"sahte")
    monkeypatch.setenv(pdf.RAPIDOCR_REC_ENV, str(model))
    assert pdf._rapidocr() == "motor"
    assert sira == ["telemetri kapalı", ("RapidOCR", {"rec_model_path": str(model)})]


def test_latin_tanima_modeli_dosyasi_yoksa_paketteki_model(monkeypatch, tmp_path):
    pdf, sira = _sahte_onnx(monkeypatch, lambda: None)
    monkeypatch.setenv(pdf.RAPIDOCR_REC_ENV, str(tmp_path / "yok.onnx"))
    assert pdf._rapidocr() == "motor"
    assert sira == ["telemetri kapalı", "RapidOCR"]


def test_telemetri_kapatilamazsa_rapidocr_kullanilmaz(monkeypatch):
    def hata():
        raise RuntimeError("kapatılamadı")

    pdf, sira = _sahte_onnx(monkeypatch, hata)
    assert pdf._rapidocr() is None
    assert "RapidOCR" not in sira
