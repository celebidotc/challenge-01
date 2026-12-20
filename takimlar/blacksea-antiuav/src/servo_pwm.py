"""T3 Gemstone O1 üzerinde servoları Linux sysfs PWM arabirimiyle sürer.

Pin eşlemesi (/boot/uEnv.txt'de açık olan overlay'ler, t3gemstone/linux 6.12):

    HAT pin 32  GPIO12  ECAP0          denetleyici 23100000.pwm  kanal 0   <-- TILT (yukarı/aşağı)
    HAT pin 33  GPIO13  EPWM1 kanal B  denetleyici 23010000.pwm  kanal 1   <-- PAN  (sağa/sola)

Kartta denendiğinde pwmchip0 = ECAP0 (pin 32), pwmchip4 = EPWM1 (pin 33) çıktı; ancak
``pwmchipN`` numarası açılışta değişebildiği için hiçbir yerde sabit yazılmaz, her zaman
denetleyici adresinden bulunur (``pwmchip_bul``).

Tilt sınırları (1075 / 1500 / 1850 us) aşağıdaki TILT_* sabitlerindedir.
Tilt servosuna giden her komut bu aralığa kırpılır.
sysfs'e yazmak root ister: betiği ``sudo`` ile çalıştırın.
"""
from __future__ import annotations

import glob
import os
import time
from typing import Dict, Optional, Tuple

TILT_PIN = 32  # ECAP0, 23100000.pwm
PAN_PIN = 33   # EPWM1 kanal B, 23010000.pwm

# HAT pin numarası --> (denetleyici adresi, kanal). Kanal sürücüye göre sabittir:
# EPWM1'de pin 33 B çıkışı = pwm1; ECAP0'ın tek kanalı = pwm0.
PIN_PWM: Dict[int, tuple] = {
    PAN_PIN: ("23010000", 1),
    TILT_PIN: ("23100000", 0),
}

SERVO_PERIYOT_NS = 20_000_000  # 50 Hz

# PROJENİN NİHAİ TİLT SINIRLARI (kartta denendi, 20 ms periyot). Final sürümde de tilt
# bu aralığın dışına çıkmaz; ayar gerekirse yalnızca bu iki kısaltma oranı değiştirilir.
# Küçük darbe = yukarı, büyük darbe = aşağı. Servonun tam yolu 1000-2000 us.
#   Yukarı: %15 kısa -> 1500 - 500 * 0.85 = 1075 us
#   Aşağı : %30 kısa -> 1500 + 500 * 0.70 = 1850 us (servo 2000'e mekanik olarak inemiyor)
TILT_MERKEZ_US = 1500.0
TILT_YUKARI_KISALTMA = 0.15
TILT_ASAGI_KISALTMA = 0.30
TILT_YUKARI_US = TILT_MERKEZ_US - 500.0 * (1.0 - TILT_YUKARI_KISALTMA)  # 1075 us
TILT_ASAGI_US = TILT_MERKEZ_US + 500.0 * (1.0 - TILT_ASAGI_KISALTMA)    # 1850 us

# Pan darbe sınırları (us), kartta denendi (16.12.2026):
#   1500 us = tam orta (gözle doğrulandı)
#   Küçük darbe = SAĞ: 600 us'ye kadar zorlanma yok
#   Büyük darbe = SOL: 2400 us'de ~1 s vızıldama (mekanik sona dayandı); 2200 us sorunsuz
# PAN_YON = -1: +x (sağ) küçük darbe (kartta doğrulandı: +90 komutu büyük darbeyle sola dönüyordu).
PAN_MIN_US = 600.0
PAN_MERKEZ_US = 1500.0
PAN_MAKS_US = 2200.0

# Hız sınırı: bir komut aralığında (20 ms) bir servonun darbesi en fazla bu kadar değişir.
# 25 us / 20 ms = 1250 us/s; tilt için ~145 derece/s. Ani sıçramaları servoya iletmez.
MAKS_ADIM_US = 25.0
PAN_YON = -1

# Gimbal koordinatları (derece): x = pan, -90 (sol) .. +90 (sağ), servonun 0-180'i;
# y = tilt, -45 (aşağı) .. +45 (yukarı), servonun 0-90'ı. 0,0 = orta (1500 us, 1500 us).
X_SINIR = 90.0
Y_SINIR = 45.0


def x_den_pan_us(x: float, yon: int = PAN_YON) -> float:
    """Pan açısı x (-90..+90) --> darbe (us); aralık dışı kırpılır."""
    x = max(-X_SINIR, min(X_SINIR, x)) * yon
    if x >= 0:
        return PAN_MERKEZ_US + x / X_SINIR * (PAN_MAKS_US - PAN_MERKEZ_US)
    return PAN_MERKEZ_US + x / X_SINIR * (PAN_MERKEZ_US - PAN_MIN_US)


def y_den_tilt_us(y: float) -> float:
    """Tilt açısı y (-45 aşağı..+45 yukarı) --> darbe (us); her yarı kendi sınırına ölçeklenir."""
    y = max(-Y_SINIR, min(Y_SINIR, y))
    if y >= 0:
        return TILT_MERKEZ_US - y / Y_SINIR * (TILT_MERKEZ_US - TILT_YUKARI_US)
    return TILT_MERKEZ_US - y / Y_SINIR * (TILT_ASAGI_US - TILT_MERKEZ_US)


# Pin --> (en küçük, en büyük) izin verilen darbe, us. Listede olmayan pin kırpılmaz.
PIN_DARBE_SINIRI: Dict[int, Tuple[float, float]] = {
    TILT_PIN: (TILT_YUKARI_US, TILT_ASAGI_US),
}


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

    def __init__(self, pin: int = PAN_PIN, sysfs_kok: str = "/sys/class/pwm",
                 min_darbe_us: float = 500.0, maks_darbe_us: float = 2500.0,
                 bekleme_s: float = 0.1, darbe_siniri: Optional[Tuple[float, float]] = None):
        """``darbe_siniri`` verilmezse pinin kalibre sınırı (tilt için TILT_YUKARI_US-TILT_ASAGI_US) kullanılır."""
        if pin not in PIN_PWM:
            raise ValueError(f"desteklenen pinler: {sorted(PIN_PWM)}")
        adres, kanal = PIN_PWM[pin]
        self.pin = pin
        self.min_darbe_us = min_darbe_us
        self.maks_darbe_us = maks_darbe_us
        self.darbe_siniri = darbe_siniri if darbe_siniri is not None else PIN_DARBE_SINIRI.get(pin)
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
        """Servo açısı (0-180, 90 orta) --> darbe. Pan kalibre eşlemeyi kullanır:
        90 + x derece, x > 0 sağ; sınırlar ve yön PAN_* sabitlerinden (600 sağ / 2200 sol)."""
        aci = max(0.0, min(180.0, aci))
        if self.pin == PAN_PIN:
            return x_den_pan_us(aci - 90.0)
        return self.min_darbe_us + aci / 180.0 * (self.maks_darbe_us - self.min_darbe_us)

    def kirp_us(self, us: float) -> float:
        """Darbeyi pinin mekanik sınırına kırpar (tilt: TILT_YUKARI_US-TILT_ASAGI_US)."""
        if self.darbe_siniri is None:
            return us
        alt, ust = self.darbe_siniri
        return max(alt, min(ust, us))

    def darbe_yaz_us(self, us: float) -> float:
        """Darbe genişliğini mikrosaniye olarak yazar (sınıra kırpılmış); yazılan değeri döndürür."""
        us = self.kirp_us(us)
        _yaz(os.path.join(self.yol, "duty_cycle"), str(int(round(us * 1000))))
        if not self.acik:
            _yaz(os.path.join(self.yol, "enable"), "1")
            self.acik = True
        return us

    def aci_yaz(self, aci: float) -> None:
        self.darbe_yaz_us(self.darbe_us(aci))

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

    def darbe_yaz_us(self, us: float) -> float:
        self.komutlar.append(us)
        if self.yazdir:
            print(f"[sahte-servo {self.ad}] {us:7.1f} us")
        return us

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
