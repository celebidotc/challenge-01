"""Model drone'u birkaç kare kaçırdığında kutuyu sürdüren hafif görsel izci (şablon eşleme).

Kartta (20 Aralık) model elde tutulan/hareket eden drone'u her karede bulamıyordu: kutu bir an
görünüp kayboluyor, takip de bu yüzden kopuyordu. Burada iki şey yapılır:

1. ``kutu_sec``: modelin eşiği geçen kutusu yoksa, son bilinen konuma yakın daha düşük skorlu
   bir kutu da kabul edilir (histerezis). Uzaktaki zayıf kutular yanlış alarm sayılır.
2. ``SablonIzci``: her gerçek tespitte kutunun gri görüntüsü şablon olarak saklanır; tespit
   gelmeyen karelerde şablon, son konumun çevresinde ``cv2.matchTemplate`` ile aranır.
   Kartta ek kütüphane gerektirmez ve 640x360'ta birkaç ms sürer.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence, Tuple

import numpy as np

Kutu = Tuple[float, float, float, float]  # x0, y0, x1, y1 (piksel)

DUSUK_ESIK = 0.21      # takip sürerken son konuma yakın kutular için en düşük skor (0,12 parazit yapıyordu;
                       # 20 Aralık: eski eşik 0,3 ile 0,12'nin ortası)
YAKINLIK = 1.5         # "yakın": merkezler arası uzaklık <= YAKINLIK * kutu boyu
IZCI_ESIK = 0.55       # şablon eşleme benzerliği bunun altındaysa izci "kaybettim" der
IZCI_ARAMA = 1.5       # arama penceresi: son konumun çevresinde kutu boyunun bu katı
IZCI_SURE_S = 1.0      # son gerçek tespitten sonra izciye en fazla bu kadar güvenilir


def _merkez(k: Sequence[float]) -> Tuple[float, float]:
    return (k[0] + k[2]) / 2.0, (k[1] + k[3]) / 2.0


def _alan(k: Sequence[float]) -> float:
    return max(0.0, k[2] - k[0]) * max(0.0, k[3] - k[1])


def kutu_sec(kutular: np.ndarray, esik: float, onceki: Optional[Kutu],
             dusuk_esik: float = DUSUK_ESIK, en_buyuk: bool = False) -> Optional[np.ndarray]:
    """Skora göre azalan ``kutular`` [N,5] içinden kullanılacak kutuyu seçer (yoksa None).

    Eşiği geçen en iyi kutu her zaman kabul edilir. Geçen yoksa ve ``onceki`` (son bilinen kutu)
    varsa, ona yakın ve ``dusuk_esik``i geçen en iyi kutu kabul edilir.

    ``en_buyuk``: eşiği geçen birden fazla kutu varsa skoru en yüksek değil, alanı en büyük olan
    seçilir. Yakındaki drone, uzaktaki küçük yanlış alarmlardan (ışık, desen) genelde büyük görünür;
    canlı denemede küçük yanlış kutular takibi drone'dan uzaklaştırıyordu (20 Aralık).
    """
    gecen = [k for k in kutular if k[4] >= esik]
    if gecen:
        return max(gecen, key=_alan) if en_buyuk else gecen[0]
    if onceki is None:
        return None
    ox, oy = _merkez(onceki)
    boy = max(onceki[2] - onceki[0], onceki[3] - onceki[1], 1.0)
    for k in kutular:
        if k[4] < dusuk_esik:
            break
        kx, ky = _merkez(k)
        if math.hypot(kx - ox, ky - oy) <= YAKINLIK * boy:
            return k
    return None


class SablonIzci:
    def __init__(self, esik: float = IZCI_ESIK, arama: float = IZCI_ARAMA):
        self.esik = esik
        self.arama = arama
        self.sablon: Optional[np.ndarray] = None
        self.kutu: Optional[Kutu] = None

    def baslat(self, gri: np.ndarray, kutu: Sequence[float]) -> None:
        h, w = gri.shape[:2]
        x0, y0 = int(max(0, kutu[0])), int(max(0, kutu[1]))
        x1, y1 = int(min(w, kutu[2])), int(min(h, kutu[3]))
        if x1 - x0 < 6 or y1 - y0 < 6:
            self.sablon, self.kutu = None, None
            return
        self.sablon = gri[y0:y1, x0:x1].copy()
        self.kutu = (float(x0), float(y0), float(x1), float(y1))

    def guncelle(self, gri: np.ndarray) -> Optional[Tuple[Kutu, float]]:
        """Şablonu son konumun çevresinde arar; bulursa (kutu, benzerlik), bulamazsa None."""
        import cv2

        if self.sablon is None or self.kutu is None:
            return None
        h, w = gri.shape[:2]
        th, tw = self.sablon.shape[:2]
        cx, cy = _merkez(self.kutu)
        rx, ry = tw / 2 + self.arama * tw, th / 2 + self.arama * th
        ax0, ay0 = int(max(0, cx - rx)), int(max(0, cy - ry))
        ax1, ay1 = int(min(w, cx + rx)), int(min(h, cy + ry))
        if ax1 - ax0 < tw or ay1 - ay0 < th:
            return None
        sonuc = cv2.matchTemplate(gri[ay0:ay1, ax0:ax1], self.sablon, cv2.TM_CCOEFF_NORMED)
        _, en_iyi, _, (mx, my) = cv2.minMaxLoc(sonuc)
        if en_iyi < self.esik:
            return None
        self.kutu = (float(ax0 + mx), float(ay0 + my), float(ax0 + mx + tw), float(ay0 + my + th))
        return self.kutu, float(en_iyi)


MASKE_YARICAP = 4.0    # derece: öğrenilen yanlış alarmın bu kadar çevresindeki kutular yok sayılır


class YanlisAlarmMaskesi:
    """Sabit yanlış alarmları (tavandaki yangın alarmı gibi) gimbal'in mutlak açısıyla hatırlar.

    Kartta (20 Aralık) tavandaki yangın alarmı model tarafından 0,8 skorla drone sanılıyordu.
    Açılışta (drone yokken) birkaç saniye görülen kutuların mutlak açıları (gimbal açısı + kutunun
    merkezden açısal kayması) kaydedilir; sonra o açılara düşen kutular takipte kullanılmaz.
    ``--yoksay`` ile elle de açı verilebilir.
    """

    def __init__(self, yaricap: float = MASKE_YARICAP):
        self.yaricap = yaricap
        self.noktalar: list = []

    def ekle(self, aci: Tuple[float, float]) -> None:
        if not self.maskeli_mi(aci):
            self.noktalar.append((float(aci[0]), float(aci[1])))

    def maskeli_mi(self, aci: Tuple[float, float]) -> bool:
        return any(math.hypot(aci[0] - x, aci[1] - y) <= self.yaricap for x, y in self.noktalar)


def kutu_acisi(k: Sequence[float], gimbal: Tuple[float, float], yari_fov: Tuple[float, float],
               W: int, H: int) -> Tuple[float, float]:
    """Kutu merkezinin mutlak açısı (x sağ, y yukarı pozitif, derece)."""
    cx, cy = _merkez(k)
    ex, ey = (cx - W / 2) / (W / 2), (cy - H / 2) / (H / 2)
    return gimbal[0] + ex * yari_fov[0], gimbal[1] - ey * yari_fov[1]
