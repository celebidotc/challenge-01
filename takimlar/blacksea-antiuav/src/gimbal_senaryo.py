#!/usr/bin/env python3
"""İki servolu gimbal (pan + tilt) senaryo denemesi.

Koordinatlar (derece): x = pan, -90 (sol) .. +90 (sağ); y = tilt, -45 (aşağı) .. +45 (yukarı).
Pan HAT pin 33'te (EPWM1, 23010000.pwm), tilt HAT pin 32'de (ECAP0, 23100000.pwm).
x/y --> darbe dönüşümü ve sınırlar ``servo_pwm.py``'dedir; her komut sınırlara kırpılır.

Senaryo (mikrofondan veri geliyormuş gibi):
    1. Gimbal 0x,0y'de başlar.
    2. Ses yok: bir tur otomatik tarama
         0,0 -> +90,-45 -> -90,-45 -> -90,+45 -> +90,+45 -> 0,0
    3. -90x,0y'den ses geldi: oraya hızlı ama yumuşak (ivmelenip yavaşlayarak) döner.
    4. Daire çizen drone: elips yay üzerinde
         -90,0 -> 0,+45 -> +90,0 -> 0,-45 -> -90,0
    5. Yavaşça 0,0'a dönülür (park): sonraki açılışta servo ortaya fırlamaz.
    6. PWM'ler kapatılır.

Final davranış: ses ya da görüntü yokken ``tarama_dongusu`` taramayı origin'e dönüp
sürekli tekrarlar; bir tespit olunca döngü kesilir. Bu senaryoda yalnızca bir tur atılır.

Kartta (repo kökünden, sysfs PWM root ister):

    sudo python3 takimlar/blacksea-antiuav/src/gimbal_senaryo.py
    python3 takimlar/blacksea-antiuav/src/gimbal_senaryo.py --kuru     # donanımsız, yazdırır
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time
from typing import Callable, List, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from servo_pwm import (MAKS_ADIM_US, PAN_MAKS_US, PAN_MIN_US, PAN_PIN, PAN_YON,  # noqa: E402
                       TILT_PIN, X_SINIR, Y_SINIR, SahteServo, SysfsServo,
                       x_den_pan_us, y_den_tilt_us)

Nokta = Tuple[float, float]

DT = 0.02  # komut aralığı, s (PWM periyoduyla aynı: 50 Hz)

ORIGIN: Nokta = (0.0, 0.0)
# Ses/görüntü yokken tarama sırası (origin'den başlar, origin'e döner).
TARAMA_NOKTALARI: List[Nokta] = [(90.0, -45.0), (-90.0, -45.0), (-90.0, 45.0),
                                 (90.0, 45.0), ORIGIN]
TARAMA_HIZ_DPS = 30.0     # tarama ortalama hızı, derece/s (bir tur ~22 s; gözle izlenebilir)
SES_HIZ_DPS = 40.0        # sese dönüş ortalama hızı (90 derece ~2.3 s); tepe ~1.6 katı
SES_MIN_SURE_S = 0.4
DAIRE_SURE_S = 16.0       # dairesel drone turu
BEKLE_S = 0.5             # aşamalar arası duraklama
PARK_SURE_S = 3.0         # bitişte origin'e yavaş dönüş


def _yumusak(u: float) -> float:
    """0..1 --> 0..1, başta ve sonda hızı sıfır (kosinüs rampası): servoyu sarsmaz."""
    return 0.5 - 0.5 * math.cos(math.pi * u)


def kirp(n: Nokta) -> Nokta:
    return (max(-X_SINIR, min(X_SINIR, n[0])), max(-Y_SINIR, min(Y_SINIR, n[1])))


def yumusak_git(bas: Nokta, bit: Nokta, sure_s: float) -> List[Nokta]:
    """``bas``tan ``bit``e düz çizgide, ivmelenip yavaşlayarak; başlangıç noktası hariç."""
    adim = max(1, int(round(sure_s / DT)))
    return [(bas[0] + (bit[0] - bas[0]) * _yumusak(i / adim),
             bas[1] + (bit[1] - bas[1]) * _yumusak(i / adim)) for i in range(1, adim + 1)]


def _mesafe(a: Nokta, b: Nokta) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def tarama_turu(bas: Nokta = ORIGIN, hiz_dps: float = TARAMA_HIZ_DPS) -> List[Nokta]:
    """Bir tarama turu: ``bas`` --> TARAMA_NOKTALARI (origin'de biter)."""
    yol: List[Nokta] = []
    simdi = bas
    for hedef in TARAMA_NOKTALARI:
        yol += yumusak_git(simdi, hedef, _mesafe(simdi, hedef) / hiz_dps)
        simdi = hedef
    return yol


def hedefe_don(bas: Nokta, hedef: Nokta, hiz_dps: float = SES_HIZ_DPS) -> List[Nokta]:
    """Ses/görüntü yönüne hızlı ama yumuşak dönüş."""
    return yumusak_git(bas, kirp(hedef), max(SES_MIN_SURE_S, _mesafe(bas, hedef) / hiz_dps))


def daire_yolu(sure_s: float = DAIRE_SURE_S) -> List[Nokta]:
    """Elips yay: x = -90 cos t, y = 45 sin t, t = 0..2pi.

    -90,0 (t=0) -> 0,+45 (pi/2) -> +90,0 (pi) -> 0,-45 (3pi/2) -> -90,0 (2pi).
    """
    adim = max(4, int(round(sure_s / DT)))
    return [(-X_SINIR * math.cos(2 * math.pi * i / adim), Y_SINIR * math.sin(2 * math.pi * i / adim))
            for i in range(1, adim + 1)]


class Gimbal:
    """Pan ve tilt servolarını x/y (derece) ile sürer.

    Her komutta: x/y sınırlara kırpılır, darbe sınırlara kırpılır ve bir öncekinden en fazla
    ``maks_adim_us`` farklı olabilir (hız sınırı). İlk komut doğrudan yazılır.
    """

    def __init__(self, pan, tilt, pan_yon: int = PAN_YON, maks_adim_us: float = MAKS_ADIM_US):
        self.pan = pan
        self.tilt = tilt
        self.pan_yon = pan_yon
        self.maks_adim_us = maks_adim_us
        self.konum: Nokta = ORIGIN
        self._son: Optional[Tuple[float, float]] = None

    def _sinirla(self, hedef: float, son: Optional[float]) -> float:
        if son is None:
            return hedef
        return son + max(-self.maks_adim_us, min(self.maks_adim_us, hedef - son))

    def git(self, n: Nokta) -> Tuple[float, float]:
        self.konum = kirp(n)
        p_hedef = x_den_pan_us(self.konum[0], self.pan_yon)
        t_hedef = y_den_tilt_us(self.konum[1])
        p_son, t_son = self._son if self._son else (None, None)
        p = self.pan.darbe_yaz_us(self._sinirla(p_hedef, p_son))
        t = self.tilt.darbe_yaz_us(self._sinirla(t_hedef, t_son))
        self._son = (p, t)
        return p, t

    def kapat(self) -> None:
        try:
            self.pan.kapat()
        finally:
            self.tilt.kapat()


def oynat(gimbal: Gimbal, yol: Sequence[Nokta], gercek_zaman: bool = True,
          kesildi: Callable[[], bool] = lambda: False,
          log: Optional[Callable[[str], None]] = None) -> bool:
    """Yolu DT aralıklarla oynatır. ``kesildi()`` True dönerse durur ve True döndürür."""
    sonraki = time.monotonic()
    for i, n in enumerate(yol):
        if kesildi():
            return True
        p, t = gimbal.git(n)
        if log and i % 10 == 0:
            log(f"   x {gimbal.konum[0]:+6.1f}  y {gimbal.konum[1]:+5.1f}   pan {p:6.0f} us  tilt {t:6.0f} us")
        if gercek_zaman:
            sonraki += DT
            time.sleep(max(0.0, sonraki - time.monotonic()))
    return False


def tarama_dongusu(gimbal: Gimbal, kesildi: Callable[[], bool] = lambda: False,
                   tur_sayisi: Optional[int] = None, **kw) -> bool:
    """Ses/görüntü yokken taramayı tekrarlar (final davranış).

    ``tur_sayisi`` None ise ``kesildi()`` True olana kadar sürer. Kesildiyse True döndürür;
    o anda gimbal ``gimbal.konum``dadır, tespit yönüne ``hedefe_don`` ile oradan gidilir.
    """
    tur = 0
    while tur_sayisi is None or tur < tur_sayisi:
        if oynat(gimbal, tarama_turu(gimbal.konum), kesildi=kesildi, **kw):
            return True
        tur += 1
    return False


def senaryo(gimbal: Gimbal, gercek_zaman: bool = True, yazdir: bool = True) -> None:
    log = print if yazdir else None
    bekle = (lambda s: time.sleep(s)) if gercek_zaman else (lambda s: None)
    kw = dict(gercek_zaman=gercek_zaman, log=log)

    def baslik(metin: str) -> None:
        if yazdir:
            print(metin, flush=True)

    try:
        baslik("1) Başlangıç: 0x, 0y")
        gimbal.git(ORIGIN)
        bekle(1.0)

        baslik("2) Ses yok: bir tur tarama (0,0 > +90,-45 > -90,-45 > -90,+45 > +90,+45 > 0,0)")
        tarama_dongusu(gimbal, tur_sayisi=1, **kw)
        bekle(BEKLE_S)

        baslik("3) Ses geldi: -90x, 0y yönüne dönüş")
        oynat(gimbal, hedefe_don(gimbal.konum, (-X_SINIR, 0.0)), **kw)
        bekle(BEKLE_S)

        baslik("4) Daire çizen drone: -90,0 > 0,+45 > +90,0 > 0,-45 > -90,0 (elips yay)")
        oynat(gimbal, daire_yolu(), **kw)
        bekle(BEKLE_S)

        # PWM kapanınca servo bulunduğu yerde kalır; bir sonraki açılışta 1500'e tam hızla
        # fırlamasın diye her zaman yavaşça origin'de park edilir.
        baslik("5) Park: yavaşça 0,0'a dönüş")
        oynat(gimbal, yumusak_git(gimbal.konum, ORIGIN, PARK_SURE_S), **kw)
    finally:
        gimbal.kapat()
        baslik("6) PWM'ler kapatıldı")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--kuru", action="store_true", help="Servo sürme, yalnızca yazdır (beklemeden)")
    p.add_argument("--pan-ters", action="store_true", help="Pan +x'te sola dönüyorsa")
    args = p.parse_args(argv)
    yon = -PAN_YON if args.pan_ters else PAN_YON
    if args.kuru:
        g = Gimbal(SahteServo("pan"), SahteServo("tilt"), pan_yon=yon)
    else:
        pan = SysfsServo(PAN_PIN, darbe_siniri=(PAN_MIN_US, PAN_MAKS_US))
        tilt = SysfsServo(TILT_PIN)  # 1075-1850 us'ye kırpılır
        print(f"Pan: pin {PAN_PIN}, {pan.yol}   Tilt: pin {TILT_PIN}, {tilt.yol}")
        g = Gimbal(pan, tilt, pan_yon=yon)
    try:
        senaryo(g, gercek_zaman=not args.kuru)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
