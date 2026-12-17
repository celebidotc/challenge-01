"""T3 Gemstone O1 üzerinde servoları Linux sysfs PWM arabirimiyle sürer.

Pin eşlemesi (/boot/uEnv.txt'de açık olan overlay'ler, t3gemstone/linux 6.12):

    HAT pin 33  GPIO13  EPWM1 kanal B  denetleyici 23010000.pwm  kanal 1   <-- PAN (sağlam)
    HAT pin 32  GPIO12  ECAP0          denetleyici 23100000.pwm  kanal 0   <-- arızalı, kullanmayın

``pwmchipN`` numarası açılışta değişebildiği için denetleyici adresinden bulunur.
sysfs'e yazmak root ister: betiği ``sudo`` ile çalıştırın.
"""
from __future__ import annotations

import glob
import os
import time
from typing import Dict, Optional

# HAT pin numarası --> (denetleyici adresi, kanal)
PIN_PWM: Dict[int, tuple] = {
    33: ("23010000", 1),
    32: ("23100000", 0),
}

SERVO_PERIYOT_NS = 20_000_000  # 50 Hz


def pwmchip_bul(adres: str, sysfs_kok: str = "/sys/class/pwm") -> str:
    """Denetleyici adresi (ör. "23010000") verilen pwmchip dizinini döndürür."""
    for yol in sorted(glob.glob(os.path.join(sysfs_kok, "pwmchip*"))):
        hedef = os.path.realpath(os.path.join(yol, "device"))
        if os.path.basename(hedef).startswith(adres):
            return yol
        # Bazı çekirdeklerde device bağlantısı yok; pwmchip bağlantısının kendisine bak.
        if adres in os.path.realpath(yol):
            return yol
    raise FileNotFoundError(
        f"{adres}.pwm denetleyicisi {sysfs_kok} altında yok. /boot/uEnv.txt'de PWM "
        "overlay'inin açık olduğunu kontrol edin."
    )


class SysfsServo:
    """Tek bir servoyu sysfs PWM ile sürer."""

    def __init__(self, pin: int = 33, sysfs_kok: str = "/sys/class/pwm",
                 min_darbe_us: float = 500.0, maks_darbe_us: float = 2500.0,
                 bekleme_s: float = 0.1):
        if pin not in PIN_PWM:
            raise ValueError(f"desteklenen pinler: {sorted(PIN_PWM)}")
        adres, kanal = PIN_PWM[pin]
        self.pin = pin
        self.min_darbe_us = min_darbe_us
        self.maks_darbe_us = maks_darbe_us
        self.chip = pwmchip_bul(adres, sysfs_kok)
        self.yol = os.path.join(self.chip, f"pwm{kanal}")
        if not os.path.isdir(self.yol):
            _yaz(os.path.join(self.chip, "export"), str(kanal))
            # udev izinleri ayarlanana kadar kısa bekle
            for _ in range(20):
                if os.path.exists(os.path.join(self.yol, "period")):
                    break
                time.sleep(bekleme_s / 20)
        # Periyot değiştirilmeden önce duty, yeni periyottan küçük olmalı.
        try:
            _yaz(os.path.join(self.yol, "duty_cycle"), "0")
        except OSError:
            pass
        _yaz(os.path.join(self.yol, "period"), str(SERVO_PERIYOT_NS))
        self.acik = False

    def darbe_us(self, aci: float) -> float:
        aci = max(0.0, min(180.0, aci))
        return self.min_darbe_us + aci / 180.0 * (self.maks_darbe_us - self.min_darbe_us)

    def aci_yaz(self, aci: float) -> None:
        ns = int(round(self.darbe_us(aci) * 1000))
        _yaz(os.path.join(self.yol, "duty_cycle"), str(ns))
        if not self.acik:
            _yaz(os.path.join(self.yol, "enable"), "1")
            self.acik = True

    def kapat(self) -> None:
        """PWM'i durdurur; servo serbest kalır."""
        if self.acik:
            try:
                _yaz(os.path.join(self.yol, "enable"), "0")
            finally:
                self.acik = False


class SahteServo:
    """Donanımsız deneme: komutları yalnızca kaydeder (ve istenirse yazdırır)."""

    def __init__(self, ad: str = "pan", yazdir: bool = False):
        self.ad = ad
        self.yazdir = yazdir
        self.komutlar = []

    def aci_yaz(self, aci: float) -> None:
        self.komutlar.append(aci)
        if self.yazdir:
            print(f"[sahte-servo {self.ad}] {aci:6.1f}°")

    def kapat(self) -> None:
        pass


def servo_ac(pin: Optional[int], kuru: bool, ad: str, **kw):
    """``kuru`` ise ya da pin verilmemişse sahte servo, aksi halde gerçek servo döndürür."""
    if pin is None:
        return None
    if kuru:
        return SahteServo(ad, yazdir=False)
    return SysfsServo(pin, **kw)


def _yaz(yol: str, deger: str) -> None:
    with open(yol, "w") as f:
        f.write(deger)
