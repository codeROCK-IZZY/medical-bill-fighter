#!/usr/bin/env bash
# Build the AWS Lambda package for the public demo: build/lambda/itemize-lambda.zip
# Linux wheels are downloaded for Python 3.12 / x86_64, so this works from Windows or macOS without Docker.
# The OCR models (PaddleOCR PP-OCRv6 small, ONNX, Apache-2.0) ship inside the zip; nothing is fetched at run time.
#   PY=.venv/Scripts/python.exe bash scripts/build_lambda.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-python}
case "$PY" in */*) PY="$(cd "$(dirname "$PY")" && pwd)/$(basename "$PY")";; esac
OUT=build/lambda
PKG=$OUT/package
rm -rf "$OUT" && mkdir -p "$PKG"
PIP=("$PY" -m pip install --quiet --target "$PKG" --implementation cp --python-version 3.12 --only-binary=:all:
     --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --platform manylinux_2_17_x86_64)

echo "1/4 Linux wheels"
"${PIP[@]}" fastapi mangum pdfplumber pypdfium2 pillow rapidocr
# onnxruntime without sympy and friends: they are only used by its offline graph tools, never for inference.
"${PIP[@]}" --no-deps onnxruntime flatbuffers packaging protobuf coloredlogs humanfriendly

echo "2/4 OCR models"
MODELS=$("$PY" -c "import rapidocr, pathlib; print(pathlib.Path(rapidocr.__file__).parent / 'models')")
mkdir -p "$PKG/rapidocr/models"
cp "$MODELS"/PP-OCRv6_det_small.onnx "$MODELS"/PP-OCRv6_rec_small.onnx "$PKG/rapidocr/models/"

echo "3/4 app"
cp -r src/itemize "$PKG/itemize"
find "$PKG" -name "__pycache__" -type d -prune -exec rm -rf {} +
rm -rf "$PKG"/numpy/*/tests "$PKG"/onnxruntime/tools "$PKG"/onnxruntime/transformers \
  "$PKG"/onnxruntime/quantization "$PKG"/onnxruntime/datasets "$PKG"/shapely/tests "$PKG"/bin

# OpenCV and onnxruntime alone are ~235 MB, which with everything else passes Lambda's 250 MB unzipped limit.
# They ship as one xz archive instead and are unpacked to /tmp on a cold start (see itemize/lambda_handler.py).
(cd "$PKG" && "$PY" -c "
import shutil, tarfile
names = ['cv2', 'opencv_python_headless.libs', 'onnxruntime']
with tarfile.open('heavy.tar.xz', 'w:xz', preset=6) as t:
    for n in names:
        t.add(n)
for n in names:
    shutil.rmtree(n)
")
rm -f "$PKG"/rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx

echo "4/4 zip"
(cd "$PKG" && "$PY" -c "
import os, zipfile
with zipfile.ZipFile('../itemize-lambda.zip', 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for root, _, files in os.walk('.'):
        for f in files:
            p = os.path.join(root, f)
            z.write(p, os.path.relpath(p, '.'))
")
SIZE=$(stat -c %s "$OUT/itemize-lambda.zip")
UNZ=$(du -sb "$PKG" | cut -f1)
echo "zip: $((SIZE / 1024 / 1024)) MB, unzipped: $((UNZ / 1024 / 1024)) MB"
[ "$UNZ" -lt 262144000 ] || { echo "too big for Lambda (250 MB unzipped)"; exit 1; }
[ "$SIZE" -lt 52428800 ] || echo "over 50 MB: deploy with UPLOAD_VIA_S3=1"
