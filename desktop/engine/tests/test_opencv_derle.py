"""OpenCV derlemesi: yalıtılmış derleme ortamındaki araçlar sabit sürümle kurulur."""

import importlib.util
import urllib.request
from pathlib import Path


def _modul():
    yol = Path(__file__).resolve().parents[1] / "opencv_derle.py"
    spec = importlib.util.spec_from_file_location("opencv_derle", yol)
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def test_derleme_araclari_sabit(tmp_path):
    klasor = tmp_path / "bosluklu klasor"
    klasor.mkdir()
    ortam = _modul().derleme_ortami(klasor)
    # Eski ve yeni pip ayrı değişken okur; pip değeri boşluktan böler, bu yüzden adres boşluk içermemeli.
    assert ortam["PIP_CONSTRAINT"] == ortam["PIP_BUILD_CONSTRAINT"]
    assert " " not in ortam["PIP_CONSTRAINT"]
    with urllib.request.urlopen(ortam["PIP_CONSTRAINT"]) as dosya:
        assert dosya.read().decode() == "scikit-build==0.19.1\n"
    assert ortam["ENABLE_HEADLESS"] == "1" and "-DWITH_FFMPEG=OFF" in ortam["CMAKE_ARGS"]
