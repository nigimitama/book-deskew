#!/usr/bin/env bash
# DISE 2021 の ±15° 版(dise2021_15.zip, 約1.7GB)を Zenodo から落として展開する。
# ライセンス: CC BY 4.0(元データ DISEC 2013 / RDCL 2017 / RVL-CDIP のライセンスにも従う)。
# https://zenodo.org/records/12570649
# 使い方: bash scripts/download_dise.sh [OUT_DIR]   (既定 data/dise)
set -euo pipefail
OUT="${1:-data/dise}"
mkdir -p "$OUT"
ZIP="$OUT/dise2021_15.zip"
if [ ! -f "$ZIP" ]; then
  curl -L --fail --retry 3 -o "$ZIP" "https://zenodo.org/records/12570649/files/dise2021_15.zip?download=1"
fi
unzip -q -n "$ZIP" -d "$OUT"
ls -d "$OUT"/dise2021_15/dise2021_test && echo "test images: $(ls "$OUT"/dise2021_15/dise2021_test | wc -l)"
