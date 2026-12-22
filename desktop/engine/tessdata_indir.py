"""OCR dosyalarını indirir (geliştirme ortamı ve paketleme için bir kez).

Kullanım: engine/.venv içindeki Python ile `python tessdata_indir.py`

- Tesseract dil dosyaları `desktop/engine/tessdata/` altına. Kaynak:
  github.com/tesseract-ocr/tessdata_fast (Apache 2.0).
- RapidOCR'ın Latin tanıma modeli `desktop/engine/ocr_modelleri/` altına. Kaynak:
  RapidOCR'ın resmî model listesi (github.com/RapidAI/RapidOCR,
  `python/rapidocr/default_models.yaml`, v3.10.0), dosyalar ModelScope
  RapidAI/RapidOCR deposunda; PaddleOCR modeli, Apache 2.0. Sözlüğü modelin
  içindedir. RapidOCR'ın paketle gelen Çince+İngilizce tanıma modeli ç, ğ, ı,
  İ, ö, ş tanımıyor (karar: docs/kararlar/2026-12-10-kart-ocr-rapidocr.md).

Dosyalar repoya konmaz (.gitignore). Bütünlük için SHA-256 özetleri aşağıda
sabitlenmiştir; uymayan dosya kaydedilmez.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent
TESSDATA = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/"
RAPIDOCR = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv5/rec/"
# (klasör, dosya adı, adres, SHA-256)
FILES = (
    ("tessdata", "tur.traineddata", TESSDATA, "7393381111e1152420fc4092cb44eef4237580d21b92bf30d7d221aad192c6b7"),
    ("tessdata", "eng.traineddata", TESSDATA, "7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2"),
    ("ocr_modelleri", "latin_PP-OCRv5_rec_mobile.onnx", RAPIDOCR,
     "b20bd37c168a570f583afbc8cd7925603890efbcdc000a59e22c269d160b5f5a"),
)


def main() -> int:
    for folder, name, base, sha in FILES:
        dest = ENGINE_DIR / folder
        dest.mkdir(exist_ok=True)
        path = dest / name
        if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
            print(f"{name}: zaten var")
            continue
        print(f"{name}: indiriliyor…")
        # nosemgrep: python.lang.security.audit.dynamic-urllib-use-detected.dynamic-urllib-use-detected -- sabit https adresi, özet doğrulanır
        with urllib.request.urlopen(base + name, timeout=120) as resp:
            data = resp.read()
        if hashlib.sha256(data).hexdigest() != sha:
            print(f"{name}: özet uyuşmadı, kaydedilmedi", file=sys.stderr)
            return 1
        path.write_bytes(data)
        print(f"{name}: tamam ({len(data) // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
