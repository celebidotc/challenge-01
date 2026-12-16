#!/usr/bin/env python3
"""Tilt servosu deneme betiği (kartta onaylanan son hal).

Servo HAT pin 32'de (ECAP0, denetleyici 23100000.pwm, kanal 0). Bu servo fiziksel olarak
TILT eksenidir: yukarı / aşağı bakar. Pan (sağ / sol) servosu pin 33'tedir.

Hareket sırası (20 ms periyot):
    1. PWM'i 1500 us (orta) ile aç
    2. Ortadan yukarıya, 1000 us      (50 küçük adım, 1.5 s)
    3. Yukarıdan aşağıya, 1850 us     (50 küçük adım, 3.0 s: tam tarama)
    4. Aşağıdan ortaya, 1500 us       (50 küçük adım, 1.5 s)
    5. PWM'i kapat (servo serbest kalır)

Aşağı sınırı 2000 us değil 1850 us: servo mekanik olarak sonuna kadar inemediği için aşağı
yol %30 kısaltıldı (1500 + 500 * 0.7). Sınırlar ``servo_pwm.py``'deki sabitlerdir ve
sürücü tilt komutlarını bu aralığa zaten kırpar.

``pwmchipN`` numarası sabit yazılmaz, denetleyici adresinden bulunur.

Kullanım (repo kökünden, sysfs PWM root ister):

    sudo python3 takimlar/blacksea-antiuav/src/servo_deneme.py
    python3 takimlar/blacksea-antiuav/src/servo_deneme.py --kuru    # donanımsız, yalnızca yazdırır
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from servo_pwm import (TILT_ASAGI_US, TILT_MERKEZ_US, TILT_PIN,  # noqa: E402
                       TILT_YUKARI_US, SysfsServo)

ADIM_SAYISI = 50        # her harekette küçük adım sayısı
YARIM_SURE_S = 1.5      # orta <-> uç
TAM_SURE_S = 3.0        # yukarı <-> aşağı (tam tarama)


class _KuruServo:
    """--kuru için: yazılan darbeleri yalnızca kaydeder."""

    def __init__(self, yazdir: bool = True):
        self.yazdir = yazdir
        self.darbeler = []

    def darbe_yaz_us(self, us: float) -> float:
        us = max(TILT_YUKARI_US, min(TILT_ASAGI_US, us))
        self.darbeler.append(us)
        return us

    def kapat(self) -> None:
        pass


def yumusak_git(servo, bas_us: float, bit_us: float, sure_s: float,
                adim: int = ADIM_SAYISI, uyku=time.sleep) -> None:
    """``bas_us``'den ``bit_us``'ye ``adim`` eşit adımda, toplam ``sure_s`` saniyede gider."""
    bekle = sure_s / adim
    for i in range(1, adim + 1):
        servo.darbe_yaz_us(bas_us + (bit_us - bas_us) * i / adim)
        uyku(bekle)


def calistir(servo, uyku=time.sleep, yazdir: bool = True) -> None:
    def log(metin: str) -> None:
        if yazdir:
            print(metin, flush=True)

    try:
        log(f"Orta: {TILT_MERKEZ_US:.0f} us, PWM açılıyor")
        servo.darbe_yaz_us(TILT_MERKEZ_US)
        uyku(0.5)

        log(f"Yukarı: {TILT_MERKEZ_US:.0f} -> {TILT_YUKARI_US:.0f} us")
        yumusak_git(servo, TILT_MERKEZ_US, TILT_YUKARI_US, YARIM_SURE_S, uyku=uyku)
        uyku(0.5)

        log(f"Aşağı: {TILT_YUKARI_US:.0f} -> {TILT_ASAGI_US:.0f} us")
        yumusak_git(servo, TILT_YUKARI_US, TILT_ASAGI_US, TAM_SURE_S, uyku=uyku)
        uyku(0.5)

        log(f"Ortaya dönüş: {TILT_ASAGI_US:.0f} -> {TILT_MERKEZ_US:.0f} us")
        yumusak_git(servo, TILT_ASAGI_US, TILT_MERKEZ_US, YARIM_SURE_S, uyku=uyku)
        uyku(0.5)
    finally:
        servo.kapat()
        log("PWM kapatıldı")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--kuru", action="store_true", help="Servo sürme, yalnızca yazdır")
    args = p.parse_args(argv)
    servo = _KuruServo() if args.kuru else SysfsServo(TILT_PIN)
    if not args.kuru:
        print(f"Tilt servosu: pin {TILT_PIN}, {servo.yol}")
    try:
        calistir(servo, uyku=(lambda s: None) if args.kuru else time.sleep)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
