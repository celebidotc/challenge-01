#!/usr/bin/env bash
# Değerlendirme betiği. olcum/calistir.py bu dosyayı takım klasöründe çalıştırır
# (ayrıntılar: olcum/README.md). Betik internet bağlantısı olmadan çalışır.
#
# Tanımlı ortam değişkenleri:
#   TAKIM_DIZINI   takım klasörünün çalışma kopyası (betik bu klasörde başlar)
#   TEST_SETI      test-seti/ klasörünün yolu
#   CIKTI_DIZINI   sonuçların yazılacağı klasör
#
# src/degerlendir.py görüntü modelini (drone tespiti) TEST_SETI üzerinde C7x'te çalıştırıp
# CIKTI_DIZINI/sonuc.json yazar. Ses modeli burada değerlendirilmez; sonuçları README'dedir.
set -euo pipefail

# T3 edgeai ortamı (onnxruntime-tidl, TIDL kütüphaneleri) varsa yükle.
if [ -f /opt/t3-edgeai-env ]; then
    set +u
    # shellcheck disable=SC1091
    source /opt/t3-edgeai-env
    set -u
fi

python3 src/degerlendir.py --test-seti "$TEST_SETI" --sonuc "$CIKTI_DIZINI/sonuc.json" \
    --tahminler "$CIKTI_DIZINI/tahminler.json"
