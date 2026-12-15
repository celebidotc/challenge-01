#!/usr/bin/env python3
"""test-seti/ üzerinde drone tespiti ve drone sesi sınıflandırma başarımını ölçüp sonuc.json yazar.

Ana metrik: görüntü modelinin mAP@0.5 değeri. Ses modelinin doğruluk ve F1 değerleri
ek_metrikler altında raporlanır.

İSKELET: Modeller ve çıkarım kodu henüz eklenmedi. Bu betik bilerek hata verir; sahte bir
sonuç yazmaz. Modeller hazır olduğunda doldurulacak.
"""
import argparse
import sys


def main() -> int:
    ayristirici = argparse.ArgumentParser()
    ayristirici.add_argument("--test-seti", required=True)
    ayristirici.add_argument("--sonuc", required=True)
    ayristirici.parse_args()
    print("Modeller ve değerlendirme kodu henüz eklenmedi (iskelet).", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
