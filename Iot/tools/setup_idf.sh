#!/usr/bin/env bash
# ESP-IDF v5.5.6 설치 (make setup-idf) — 실험실 펌웨어(esp32c3·esp32c5) 빌드용. 이미 있으면 버전만 확인한다.
# 시스템 패키지(apt)는 sudo 가 필요해 직접 실행하지 않고 명령만 안내한다.
set -euo pipefail
VER=v5.5.6
DIR="${IDF_PATH:-$HOME/esp/esp-idf}"
if [ -f "$DIR/export.sh" ]; then
  have=$(cat "$DIR/version.txt" 2>/dev/null || git -C "$DIR" describe --tags 2>/dev/null || echo "?")
  echo "ESP-IDF 있음: $DIR ($have)"
  [ "$have" = "$VER" ] || echo "⚠ 실험실 기준은 $VER 입니다(다른 버전은 빌드·필드명이 다를 수 있음)"
  exit 0
fi
need=""
for c in git wget flex bison gperf python3 cmake ninja ccache; do command -v "$c" >/dev/null || need="$need $c"; done
python3 -c "import venv" 2>/dev/null || need="$need python3-venv"
if [ -n "$need" ]; then
  echo "먼저 설치하세요(sudo 필요):"
  echo "  sudo apt-get update && sudo apt-get install -y git wget flex bison gperf python3 python3-pip python3-venv cmake ninja-build ccache libffi-dev libssl-dev dfu-util libusb-1.0-0"
  echo "부족: $need"
  exit 1
fi
mkdir -p "$(dirname "$DIR")"
echo "ESP-IDF $VER 받는 중 → $DIR (수 분, 약 1–2 GB)"
git clone -b "$VER" --recursive --depth 1 --shallow-submodules https://github.com/espressif/esp-idf.git "$DIR"
"$DIR/install.sh" esp32c3,esp32c5
echo "완료. 다음: make fw-build"
