"""izci.py: düşük skorlu yakın kutu kabulü ve şablon izci."""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from izci import SablonIzci, kutu_sec  # noqa: E402


def test_esigi_gecen_kutu_secilir():
    k = np.array([[10, 10, 30, 30, 0.6], [100, 100, 120, 120, 0.2]])
    assert kutu_sec(k, 0.3, None)[4] == 0.6


def test_takipte_yakin_zayif_kutu_kabul_uzak_zayif_ret():
    onceki = (100, 100, 130, 130)
    yakin = np.array([[110, 105, 140, 135, 0.24]])
    uzak = np.array([[400, 300, 430, 330, 0.27]])
    cok_zayif = np.array([[110, 105, 140, 135, 0.15]])
    assert kutu_sec(yakin, 0.3, onceki) is not None
    assert kutu_sec(uzak, 0.3, onceki) is None
    assert kutu_sec(cok_zayif, 0.3, onceki) is None  # 0,21 altı parazit sayılır
    assert kutu_sec(yakin, 0.3, None) is None  # takip yokken zayıf kutu kabul edilmez


def _sahne(cx, cy, rng):
    g = (rng.random((360, 640)) * 60).astype(np.uint8)
    yy, xx = np.mgrid[-15:15, -20:20]
    leke = (120 + 100 * np.sin(xx / 3.0) * np.cos(yy / 4.0)).clip(0, 255).astype(np.uint8)
    g[cy - 15:cy + 15, cx - 20:cx + 20] = leke
    return g


def test_sablon_izci_hareket_eden_nesneyi_surer():
    pytest.importorskip("cv2")
    rng = np.random.default_rng(0)
    iz = SablonIzci()
    iz.baslat(_sahne(200, 150, rng), (180, 135, 220, 165))
    cx = 200
    for _ in range(10):  # kare başına 8 piksel sağa
        cx += 8
        r = iz.guncelle(_sahne(cx, 150, rng))
        assert r is not None
        (x0, y0, x1, y1), skor = r
        assert abs((x0 + x1) / 2 - cx) <= 2 and abs((y0 + y1) / 2 - 150) <= 2


def test_sablon_izci_nesne_yoksa_kaybeder():
    pytest.importorskip("cv2")
    rng = np.random.default_rng(1)
    iz = SablonIzci()
    iz.baslat(_sahne(200, 150, rng), (180, 135, 220, 165))
    bos = (rng.random((360, 640)) * 60).astype(np.uint8)
    assert iz.guncelle(bos) is None


def test_en_buyuk_kutu_secenegi():
    # skoru yüksek ama küçük yanlış alarm + skoru biraz düşük büyük drone
    k = np.array([[500, 50, 510, 60, 0.7], [100, 100, 180, 160, 0.5], [300, 300, 305, 305, 0.2]])
    assert kutu_sec(k, 0.3, None)[4] == 0.7                      # varsayılan: en yüksek skor
    assert kutu_sec(k, 0.3, None, en_buyuk=True)[4] == 0.5       # seçenek: en büyük alan
    assert kutu_sec(k[2:], 0.3, None, en_buyuk=True) is None     # eşiği geçmeyen büyük de olsa seçilmez


def test_yanlis_alarm_maskesi_sabit_nesneyi_yok_sayar():
    from izci import YanlisAlarmMaskesi, kutu_acisi
    W, H, fov = 640, 360, (45.7, 17.3)
    alarm = [400, 20, 430, 50, 0.8]           # tavandaki yangın alarmı, gimbal (0, 0) iken
    m = YanlisAlarmMaskesi()
    m.ekle(kutu_acisi(alarm, (0, 0), fov, W, H))
    # gimbal sağa 10° dönünce alarm görüntüde sola kayar ama mutlak açısı aynı: yine maskeli
    kayik = [400 - 10 / fov[0] * W / 2, 20, 430 - 10 / fov[0] * W / 2, 50, 0.8]
    assert m.maskeli_mi(kutu_acisi(kayik, (10, 0), fov, W, H))
    drone = [300, 160, 340, 200, 0.6]
    assert not m.maskeli_mi(kutu_acisi(drone, (0, 0), fov, W, H))
