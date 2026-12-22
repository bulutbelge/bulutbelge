"""Paketleme sonrası içerik denetimi (build.py): yasak dosyalar derlemeyi durdurur, düzen modülü silinir.

Yalnızca sahte dosya adları; gerçek paketleme yapılmaz.
"""

import importlib.util
from pathlib import Path

import pytest

_BUILD = Path(__file__).resolve().parents[1] / "build.py"
_spec = importlib.util.spec_from_file_location("bb_build", _BUILD)
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)


def _paket(kok: Path, dosyalar: list[str]) -> Path:
    for ad in dosyalar:
        yol = kok / ad
        yol.parent.mkdir(parents=True, exist_ok=True)
        yol.write_bytes(b"sahte")
    return kok


def test_temiz_paket_gecer_ve_duzen_modulu_silinir(tmp_path):
    kok = _paket(tmp_path, [
        "_internal/cv2/cv2.abi3.so",
        "_internal/pymupdf/_mupdf.so",
        "_internal/pymupdf/layout/onnx/model.onnx",
        "_internal/pymupdf/mupdf-devel/include/fitz.h",
    ])
    build.paket_icerigini_denetle(kok)
    assert not (kok / "_internal/pymupdf/layout").exists()
    assert not (kok / "_internal/pymupdf/mupdf-devel").exists()
    assert (kok / "_internal/cv2/cv2.abi3.so").exists()


@pytest.mark.parametrize("yasak", [
    "_internal/cv2/.dylibs/libx264.164.dylib",
    "_internal/cv2/.dylibs/libavcodec.61.19.101.dylib",
    "_internal/cv2/opencv_videoio_ffmpeg4140_64.dll",
    "_internal/opencv_python_headless.libs/libavformat-1a2b3c.so.61",
    "_internal/pymupdf4llm/__init__.py",
])
def test_yasak_dosya_derlemeyi_durdurur(tmp_path, yasak):
    kok = _paket(tmp_path, ["_internal/cv2/cv2.abi3.so", yasak])
    with pytest.raises(SystemExit) as hata:
        build.paket_icerigini_denetle(kok)
    assert Path(yasak).name in str(hata.value) or Path(yasak).parent.name in str(hata.value)


_RAPIDOCR = [f"_internal/rapidocr_onnxruntime/models/{m}" for m in build.RAPIDOCR_MODELLERI] + [
    f"_internal/ocr_modelleri/{build.RAPIDOCR_LATIN}",
    "_internal/rapidocr_onnxruntime/config.yaml",
    "_internal/onnxruntime/capi/onnxruntime_pybind11_state.so",
    "_internal/onnxruntime/ThirdPartyNotices.txt",
]


def test_onnxruntime_artik_yasak_degil(tmp_path):
    kok = _paket(tmp_path, ["_internal/cv2/cv2.abi3.so", *_RAPIDOCR])
    build.paket_icerigini_denetle(kok)
    build.rapidocr_denetle(kok, "aarch64-apple-darwin")


@pytest.mark.parametrize("eksik", range(len(_RAPIDOCR)))
def test_rapidocr_eksikse_derleme_durur(tmp_path, eksik):
    kok = _paket(tmp_path, [d for i, d in enumerate(_RAPIDOCR) if i != eksik])
    with pytest.raises(SystemExit, match="RapidOCR pakette eksik"):
        build.rapidocr_denetle(kok, "x86_64-pc-windows-msvc")


def test_eski_tanima_modeli_paketten_cikar(tmp_path):
    eski = f"_internal/rapidocr_onnxruntime/models/{build.RAPIDOCR_ESKI_TANIMA}"
    kok = _paket(tmp_path, ["_internal/cv2/cv2.abi3.so", *_RAPIDOCR, eski])
    build.eski_tanima_modelini_cikar(kok)
    assert not (kok / eski).exists()
    build.rapidocr_denetle(kok, "x86_64-unknown-linux-gnu")  # Latin modeli ve diğerleri yerinde
    build.eski_tanima_modelini_cikar(kok)  # ikinci kez çağrılınca hata vermez


def test_rapidocr_kuruluysa_latin_modeli_yoksa_derleme_durur(tmp_path, monkeypatch):
    import importlib.util

    monkeypatch.setattr(importlib.util, "find_spec", lambda ad: object())
    monkeypatch.setattr(build, "ENGINE_DIR", tmp_path)
    with pytest.raises(SystemExit, match="Latin tanıma modeli yok"):
        build.rapidocr_latin_modeli()
    (tmp_path / "ocr_modelleri").mkdir()
    (tmp_path / "ocr_modelleri" / build.RAPIDOCR_LATIN).write_bytes(b"sahte")
    assert build.rapidocr_latin_modeli()[0] == "--add-data"


def test_intel_macte_rapidocr_aranmaz(tmp_path):
    # onnxruntime'ın Intel Mac tekerleği yok; motor orada yalnızca Tesseract'la çalışır.
    build.rapidocr_denetle(_paket(tmp_path, ["_internal/cv2/cv2.abi3.so"]), "x86_64-apple-darwin")
