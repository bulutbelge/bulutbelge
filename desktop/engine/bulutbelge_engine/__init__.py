"""BulutBelge masaüstü motoru: Tauri kabuğunun yan süreci.

Kabukla stdin/stdout üzerinden satır başına bir JSON mesajla konuşur.
Tespit ve maskeleme işi `core/` kütüphanesine bırakılır; bu paket yalnızca
protokolü ve komut yönlendirmesini taşır.
"""

__version__ = "0.2.0"

import os
import sys
from pathlib import Path


# RapidOCR'ın Latin tanıma modeli (tessdata_indir.py indirir; Intel Mac paketinde RapidOCR yok).
RAPIDOCR_LATIN = "latin_PP-OCRv5_rec_mobile.onnx"


def _base() -> Path:
    # Paketlenmiş motorda OCR dosyaları PyInstaller'ın açtığı klasördedir; geliştirmede `desktop/engine`.
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))


def _tessdata() -> Path:
    # Dil dosyaları `tessdata/`, Latin tanıma modeli `ocr_modelleri/`; geliştirmede eksikse tessdata_indir.py indirir.
    base = _base()
    dest = base / "tessdata"
    eksik = not (dest / "tur.traineddata").is_file() or not (base / "ocr_modelleri" / RAPIDOCR_LATIN).is_file()
    if not getattr(sys, "_MEIPASS", None) and eksik:
        try:
            import subprocess
            script = base / "tessdata_indir.py"
            if script.is_file():
                subprocess.run([sys.executable, str(script)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        except Exception:
            pass
    return dest


# OCR dil dosyalarının ve Latin tanıma modelinin yeri çekirdeğe ortam değişkeniyle bildirilir.
os.environ.setdefault("BULUTBELGE_TESSDATA", str(_tessdata()))
os.environ.setdefault("BULUTBELGE_RAPIDOCR_REC", str(_base() / "ocr_modelleri" / RAPIDOCR_LATIN))
