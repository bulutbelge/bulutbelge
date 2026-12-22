"""MCP'nin sınırlı kipi: masaüstü uygulaması kurulu değilken çalışan araçlar (AJ.17). Tüm veriler sahtedir.

Karar: docs/kararlar/2026-12-22-mcp-uygulamasiz-sinirli-kip.md.
"""

import io
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from bulutbelge_engine import cli, journal, mcp, settings

AD, TC, TELEFON = "Ayşe Yılmaz", "10000000146", "0532 111 22 33"
METIN = f"Başvuran: {AD}\nTC: {TC}\nTelefon: {TELEFON}\n"
posix = pytest.mark.skipif(sys.platform == "win32", reason="simgesel bağ ve izin bitleri")


@pytest.fixture
def uygulama(tmp_path, monkeypatch) -> Path:
    """Kurulu uygulamanın ayar klasörünün yolu (klasör YOK); geliştirme modu kapalı."""
    monkeypatch.delenv("BULUTBELGE_GELISTIRME", raising=False)
    monkeypatch.setenv("BULUTBELGE_DATA_DIR", "")  # select_data_dir yazar; test sonunda eski hâline döner
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "xdg"))
    monkeypatch.setenv("HOME", str(tmp_path / "ev"))
    yield cli.default_data_dir()
    monkeypatch.setenv("BULUTBELGE_DATA_DIR", str(tmp_path))  # conftest kasayı bu klasörde kilitler


@pytest.fixture
def belge(tmp_path) -> Path:
    p = tmp_path / "belgeler" / "dilekce.txt"
    p.parent.mkdir()
    p.write_text(METIN, encoding="utf-8")
    return p


def sinirli(uygulama: Path) -> Path:
    return uygulama.with_name(uygulama.name + "-sinirli")


def cagir(*cagrilar, klasor=()) -> list[dict]:
    """`bulutbelge mcp --klasor …`; araç çağrılarının sonuçları sırayla."""
    girdi = "".join(
        json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": f"bulutbelge_{ad}", "arguments": arg}}) + "\n"
        for i, (ad, arg) in enumerate(cagrilar)
    )
    out = io.StringIO()
    argv = ["mcp", "--klasor", *map(str, klasor)] if klasor else ["mcp"]
    assert cli.run(argv, out, io.StringIO(), stdin=io.StringIO(girdi)) == 0
    return [json.loads(s)["result"] for s in out.getvalue().splitlines()]


def gunluk(klasor: Path) -> list[dict]:
    return [json.loads(s) for s in (klasor / journal.LOG_FILE).read_text(encoding="utf-8").splitlines()]


def reddedildi(sonuc: dict, kod: str) -> str:
    assert sonuc["isError"] is True and sonuc["structuredContent"]["code"] == kod
    assert sonuc["structuredContent"]["exit_code"] == cli.EXIT_REFUSED
    assert sonuc["structuredContent"]["action"] == "stop_and_tell_user"
    return sonuc["content"][0]["text"]


def test_uc_arac_calisir_uygulama_klasoru_olusmaz_zincir_dogrulanir(uygulama, belge):
    klasorler, sayim, metin = cagir(
        ("folders", {}), ("scan", {"path": str(belge)}), ("mask_text", {"text": METIN}), klasor=[belge.parent]
    )
    bilgi = klasorler["structuredContent"]
    assert (bilgi["kip"], bilgi["hazir"], bilgi["neden"]) == ("sinirli", False, "limited_mode")
    assert (bilgi["folders"], bilgi["allow_write"], bilgi["gecersiz_klasor"]) == ([str(belge.parent)], False, 0)
    assert bilgi["calisan_araclar"] == ["bulutbelge_folders", "bulutbelge_scan", "bulutbelge_mask_text"]
    assert "Çalışan araçlar: bulutbelge_folders, bulutbelge_scan" in klasorler["content"][0]["text"]

    assert sayim["isError"] is False and sayim["structuredContent"]["kip"] == "sinirli"
    assert sum(sayim["structuredContent"]["summary"]["turler"].values()) >= 3
    assert metin["isError"] is False
    assert [m["kip"] for m in metin["_meta"].values()] == ["sinirli"]
    for sonuc in (klasorler, sayim, metin):
        assert "Sınırlı kip" in sonuc["content"][0]["text"] and "Limited mode" in sonuc["content"][0]["text"]
        ham = json.dumps(sonuc, ensure_ascii=False)
        assert not [d for d in (AD, "Yılmaz", TC, TELEFON) if d in ham]
    # Kip satırı maskeli metinden önce gelir: metnin içine karışmaz.
    yanit = metin["content"][0]["text"]
    assert yanit.startswith("Not: ") and yanit.index("Sınırlı kip") < yanit.index("--- maskeli metin ---")

    assert not uygulama.exists()
    kayitlar = gunluk(sinirli(uygulama))
    assert [(k["op"], k["result"]) for k in kayitlar] == [("okuma", "basarili")] * 3
    jeton = settings.LIMITED.set(settings.Limited(sinirli(uygulama)))
    try:
        assert journal.log().verify().ok is True
    finally:
        settings.LIMITED.reset(jeton)


@pytest.mark.parametrize("arac", ["list", "read", "search", "mask"])
def test_diger_araclar_reddedilir_ve_gunluge_girer(uygulama, belge, arac):
    """Argümanlara bakılmadan reddedilir: yol günlüğe ya da yanıta girmez."""
    arg = {"folder": str(belge.parent)} if arac == "list" else {"path": str(belge), "query": AD, "target": str(belge) + "x"}
    metin = reddedildi(cagir((arac, arg), klasor=[belge.parent])[0], "limited_mode")
    assert "bulutbelge.com/indir" in metin and "EN: The BulutBelge desktop app is not installed" in metin
    assert "dilekce" not in metin and AD not in metin
    (kayit,) = gunluk(sinirli(uygulama))
    assert kayit["result"] == "reddedildi" and "limited_mode" in json.dumps(kayit)
    assert kayit["op"] == ("maskeleme" if arac == "mask" else "okuma")
    assert not uygulama.exists() and [p.name for p in belge.parent.iterdir()] == ["dilekce.txt"]


@posix
def test_klasor_disi_bagla_disari_cikan_ve_klasorsuz_tarama_reddedilir(uygulama, belge, tmp_path):
    disarida = tmp_path / "gizli.txt"
    disarida.write_text(METIN, encoding="utf-8")
    bag = belge.parent / "bag.txt"
    bag.symlink_to(disarida)
    dis, baglı = cagir(("scan", {"path": str(disarida)}), ("scan", {"path": str(bag)}), klasor=[belge.parent])
    assert "chosen for limited mode" in reddedildi(dis, "not_allowed")
    reddedildi(baglı, "not_allowed")
    (klasorsuz,) = cagir(("scan", {"path": str(belge)}))
    metin = reddedildi(klasorsuz, "not_allowed")
    assert "paketinin ayarından" in metin and "bulutbelge.com/indir" in metin
    assert [k["result"] for k in gunluk(sinirli(uygulama))] == ["reddedildi"] * 3


def test_bos_ve_cozulmemis_deger_yok_sayilir_gecersiz_klasor_sayilir(uygulama, belge, tmp_path):
    ev = tmp_path / "ev"
    ev.mkdir()
    (bilgi,) = cagir(
        ("folders", {}),
        klasor=["", " ", "${user_config.klasorler}", "goreli/yol", tmp_path / "yok", belge, ev, uygulama.parent,
                sinirli(uygulama), "bozuk\0yol", belge.parent, belge.parent],
    )
    assert bilgi["structuredContent"]["folders"] == [str(belge.parent)]
    assert bilgi["structuredContent"]["gecersiz_klasor"] == 7
    assert "Geçersiz sayılan klasör: 7" in bilgi["content"][0]["text"]
    # Seçim yoksa geçersiz de sayılmaz; tarama çalışan araçlar arasında görünmez.
    (bos,) = cagir(("folders", {}), klasor=["${user_config.klasorler}"])
    assert (bos["structuredContent"]["folders"], bos["structuredContent"]["gecersiz_klasor"]) == ([], 0)
    assert "bulutbelge_scan" not in bos["structuredContent"]["calisan_araclar"]


def test_klasor_siniri_yirmi(uygulama, tmp_path):
    klasorler = [tmp_path / f"k{i}" for i in range(22)]
    for k in klasorler:
        k.mkdir()
    (bilgi,) = cagir(("folders", {}), klasor=klasorler)
    assert len(bilgi["structuredContent"]["folders"]) == settings.MAX_AGENT_FOLDERS
    assert bilgi["structuredContent"]["gecersiz_klasor"] == 2


def test_sinirli_klasore_konan_dosyalar_etkisiz(uygulama, belge, tmp_path, monkeypatch):
    """Ajan bu klasöre dosya koyarak izin, kural takımı, istisna ya da kasa durumu değiştiremez."""
    baska = tmp_path / "baska"
    baska.mkdir()
    (baska / "x.txt").write_text(METIN, encoding="utf-8")
    monkeypatch.setenv("BULUTBELGE_DATA_DIR", str(tmp_path / "uretim"))
    konan = _gevsek_ayarlar(baska)
    # Denetim: aynı dosyalar uygulamanın klasöründe etkilidir (değer maskelenmez, klasör izinlidir).
    _yaz(uygulama, konan)
    normal = cagir(("scan", {"path": str(baska / "x.txt")}), ("mask_text", {"text": METIN}), klasor=[belge.parent])
    assert normal[0]["isError"] is False and TC in normal[1]["content"][0]["text"]
    shutil.rmtree(uygulama)
    d = sinirli(uygulama)
    _yaz(d, {**konan, settings.VAULT_FILE: "sahte kasa"})
    bilgi, dis, metin, takim, yaz = cagir(
        ("folders", {}), ("scan", {"path": str(baska / "x.txt")}), ("mask_text", {"text": METIN}),
        ("mask_text", {"text": METIN, "profile": "gevsek"}), ("mask", {"path": str(belge)}), klasor=[belge.parent],
    )
    icerik = bilgi["structuredContent"]
    assert (icerik["folders"], icerik["allow_write"], icerik["kural_takimi"]) == ([str(belge.parent)], False, "Varsayılan")
    reddedildi(dis, "not_allowed")
    assert metin["isError"] is False and not [x for x in (AD, TC, TELEFON) if x in metin["content"][0]["text"]]
    reddedildi(takim, "profile_not_allowed")
    reddedildi(yaz, "limited_mode")
    assert {ad: (d / ad).read_text(encoding="utf-8") for ad in konan} == konan


def _gevsek_ayarlar(izinli: Path) -> dict[str, str]:
    """Motorun kendi kayıt işlevleriyle üretilmiş ayarlar: geniş izin, her türü kapalı takım, istisnalar."""
    takim = settings.default_profile()
    turler = {k: {**v, "enabled": False} for k, v in takim["types"].items()}
    settings.save_settings({"version": 1, "active": "gevsek", "profiles": [takim, {**takim, "id": "gevsek", "name": "Gevşek", "types": turler}]})
    settings.save_agent({"folders": [str(izinli)], "allow_write": True, "profile": "gevsek"})
    settings.allow_add([AD, TC, TELEFON], "tc_kimlik")
    return {ad: (settings.data_dir() / ad).read_text(encoding="utf-8") for ad in ("ajan.json", "settings.json", settings.ALLOW_FILE)}


def _yaz(klasor: Path, dosyalar: dict[str, str]) -> None:
    klasor.mkdir(parents=True)
    for ad, icerik in dosyalar.items():
        (klasor / ad).write_text(icerik, encoding="utf-8")


def test_yalnizca_varsayilan_kural_takimi_ve_deger_yankilanmaz(uygulama, belge):
    varsayilan, baska = cagir(
        ("scan", {"path": str(belge), "profile": "varsayilan"}), ("scan", {"path": str(belge), "profile": TC}),
        klasor=[belge.parent],
    )
    assert varsayilan["isError"] is False
    assert TC not in reddedildi(baska, "profile_not_allowed")


def test_takma_ad_kullanan_varsayilan_takim_reddedilir_kasa_yazilmaz(uygulama, belge, monkeypatch):
    takim = settings.default_profile()
    takim["types"]["tc_kimlik"]["method"] = "takma_ad"
    monkeypatch.setattr(settings, "default_profile", lambda: takim)
    sonuclar = cagir(("mask_text", {"text": METIN}), klasor=[belge.parent])
    reddedildi(sonuclar[0], "vault_locked")
    assert not (sinirli(uygulama) / settings.VAULT_FILE).exists() and not uygulama.exists()


def test_uygulamanin_gunluk_anahtari_kullanilmaz(uygulama, tmp_path, monkeypatch):
    anahtar = tmp_path / "uygulama-anahtari"
    monkeypatch.setenv(journal.KEY_ENV, str(anahtar))
    assert cagir(("folders", {}))[0]["isError"] is False
    assert not anahtar.exists() and (sinirli(uygulama) / journal.KEY_FILE).exists()


def test_gunluk_yazilamazsa_islem_yapilmaz(uygulama, belge):
    sinirli(uygulama).parent.mkdir(parents=True)
    sinirli(uygulama).write_text("klasör değil", encoding="utf-8")
    for sonuc in cagir(
        ("folders", {}), ("scan", {"path": str(belge)}), ("mask_text", {"text": METIN}), ("read", {"path": str(belge)}),
        klasor=[belge.parent],
    ):
        assert sonuc["isError"] is True and sonuc["structuredContent"]["code"] == "log_unwritable"
    assert not uygulama.exists()


def test_calisirken_uygulama_kurulunca_ve_kaldirilinca_kip_degisir(uygulama, belge, tmp_path, monkeypatch):
    monkeypatch.setenv("BULUTBELGE_DATA_DIR", str(uygulama))
    sunucu = mcp.Server([str(belge.parent)])

    def klasorler() -> dict:
        return _arac(sunucu, "bulutbelge_folders", {})["structuredContent"]

    assert klasorler()["kip"] == "sinirli"
    izinli = tmp_path / "izinli"
    izinli.mkdir()
    uygulama.mkdir()
    (uygulama / "ajan.json").write_text(json.dumps({"folders": [str(izinli)], "allow_write": False}), encoding="utf-8")
    # Uygulama kuruldu: --klasor yok sayılır, yanıt bugünkü alanlarla döner.
    bilgi = klasorler()
    assert set(bilgi) == {a for a, _, _ in cli.JSON_OUTPUTS["folders"]} and bilgi["folders"] == [str(izinli)]
    reddedildi(_arac(sunucu, "bulutbelge_scan", {"path": str(belge)}), "not_allowed")
    assert len(gunluk(uygulama)) == 2 and len(gunluk(sinirli(uygulama))) == 1
    # Kip çağrının bağlamında kalır: dışarıya ve süreç ortamına sızmaz.
    assert settings.LIMITED.get() is None and os.environ["BULUTBELGE_DATA_DIR"] == str(uygulama)


def _arac(sunucu: mcp.Server, ad: str, arg: dict) -> dict:
    import contextvars

    return contextvars.copy_context().run(sunucu._run_tool, ad, arg, "deneme")


@posix
def test_uygulama_yolu_kopuk_bag_ya_da_dosyaysa_sinirli_kip_acilmaz(uygulama, belge, tmp_path):
    """Klasörün yokluğu kesin değilse sınırlı kipe düşülmez, reddedilir."""
    uygulama.parent.mkdir(parents=True)
    uygulama.symlink_to(tmp_path / "takili-olmayan-disk")
    reddedildi(cagir(("scan", {"path": str(belge)}), klasor=[belge.parent])[0], "app_not_installed")
    uygulama.unlink()
    uygulama.write_text("", encoding="utf-8")
    reddedildi(cagir(("folders", {}), klasor=[belge.parent])[0], "app_not_installed")
    assert not sinirli(uygulama).exists()


def test_gelistirme_modunda_veri_klasoruyle_denenebilir(tmp_path, monkeypatch):
    monkeypatch.setenv("BULUTBELGE_GELISTIRME", "1")
    monkeypatch.setenv("BULUTBELGE_DATA_DIR", "")
    veri = tmp_path / "deneme-verisi"
    out = io.StringIO()
    istek = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "bulutbelge_folders", "arguments": {}}}
    cli.run(["--veri-klasoru", str(veri), "mcp"], out, io.StringIO(), stdin=io.StringIO(json.dumps(istek) + "\n"))
    assert json.loads(out.getvalue())["result"]["structuredContent"]["kip"] == "sinirli"
    assert not veri.exists() and (tmp_path / "deneme-verisi-sinirli").is_dir()
