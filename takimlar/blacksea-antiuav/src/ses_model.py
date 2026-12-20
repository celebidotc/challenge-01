"""Drone sesi modeli (``model/drone_ses/ses_dedektor.onnx``) için canlı çıkarım.

Mikrofonlardan gelen stereo blokları (44,1 kHz) biriktirir; son 1 saniyeyi tek kanala indirip
16 kHz'e örnekler, eğitimdeki aynı log-mel özniteliğini (``training/ses/ses_ozellik.py``) hesaplar
ve modeli onnxruntime ile ARM CPU'da çalıştırır. Çıkış: drone olasılığı (softmax'in 2. elemanı).

Yeniden örnekleme: eğitimde ``scipy.signal.resample_poly`` kullanıldı. Kartta scipy varsa aynısı
kullanılır; yoksa aynı filtreyi uygulayan numpy sürümü kullanılır (eşitliği
``tests/test_ses_model.py`` içinde sınanır).
"""
from __future__ import annotations

import os
import sys
import time
from math import gcd
from typing import Optional

import numpy as np

_KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_KOK, "training", "ses"))
import ses_ozellik as so  # noqa: E402

VARSAYILAN_MODEL = os.path.join(_KOK, "model", "drone_ses", "ses_dedektor.onnx")

try:  # eğitimle birebir aynı yeniden örnekleme
    from scipy.signal import resample_poly as _resample_poly
except ImportError:  # pragma: no cover - kartta scipy yoksa
    _resample_poly = None


def yeniden_ornekle(x: np.ndarray, hz: int) -> np.ndarray:
    """Tek kanal sesi ``hz``'den 16 kHz'e indirir."""
    if hz == so.ORNEK_HIZI:
        return x.astype(np.float32)
    if _resample_poly is not None:
        g = gcd(hz, so.ORNEK_HIZI)
        return _resample_poly(x, so.ORNEK_HIZI // g, hz // g).astype(np.float32)
    g = gcd(hz, so.ORNEK_HIZI)
    return _resample_poly_numpy(x, so.ORNEK_HIZI // g, hz // g).astype(np.float32)


_FILTRE_ONBELLEK = {}


def _resample_poly_numpy(x: np.ndarray, up: int, down: int) -> np.ndarray:
    """``scipy.signal.resample_poly(x, up, down)`` (varsayılan Kaiser beta=5 penceresi,
    sıfır dolgu) ile aynı sonucu veren numpy uygulaması. scipy'ı olmayan kartlar için."""
    x = np.asarray(x, dtype=np.float64)
    n_in = len(x)
    anahtar = (up, down)
    if anahtar not in _FILTRE_ONBELLEK:
        maks = max(up, down)
        yari = 10 * maks
        n_tap = 2 * yari + 1
        m = np.arange(n_tap) - (n_tap - 1) / 2.0
        kesim = 1.0 / maks
        h = kesim * np.sinc(kesim * m) * np.kaiser(n_tap, 5.0)
        h = h / h.sum() * up
        on_dolgu = down - yari % down
        on_atla = (yari + on_dolgu) // down
        _FILTRE_ONBELLEK[anahtar] = (np.concatenate((np.zeros(on_dolgu), h)), on_atla)
    h, on_atla = _FILTRE_ONBELLEK[anahtar]
    n_out = n_in * up // down + bool(n_in * up % down)
    j = (np.arange(n_out) + on_atla) * down          # tam konvolüsyondaki indisler
    n_son = j // up                                  # katkı veren son giriş örneği
    L = -(-len(h) // up) + 1
    n = n_son[:, None] - np.arange(L)[None, :]       # (n_out, L) giriş indisleri
    hi = j[:, None] - n * up                         # filtre indisleri
    gecerli = (n >= 0) & (n < n_in) & (hi >= 0) & (hi < len(h))
    deger = np.where(gecerli, x[np.clip(n, 0, n_in - 1)] * h[np.clip(hi, 0, len(h) - 1)], 0.0)
    return deger.sum(axis=1)


class SesDedektor:
    """Son 1 saniyelik sesten drone olasılığı.

    ``ekle(blok)`` her stereo blokta çağrılır; ``aralik_s`` saniyede bir model çalışır ve
    ``olasilik`` güncellenir. İlk 1 saniye dolana kadar ``olasilik`` None'dır.
    """

    def __init__(self, model_yolu: str = VARSAYILAN_MODEL, fs: int = 44100,
                 esik: float = 0.5, aralik_s: float = 0.5, oturum=None):
        self.fs = fs
        self.esik = esik
        self.aralik = max(1, int(aralik_s * fs))
        self.tampon = np.zeros(fs, dtype=np.float32)  # son 1 sn, tek kanal, fs örnekleme hızında
        self.dolu = 0
        self.son_calisma = 0
        self.olasilik: Optional[float] = None
        self.gecikme_ms: Optional[float] = None
        if oturum is None:
            import onnxruntime as ort
            oturum = ort.InferenceSession(model_yolu, providers=["CPUExecutionProvider"])
        self.oturum = oturum
        self.giris = oturum.get_inputs()[0].name

    def ekle(self, blok: np.ndarray) -> Optional[float]:
        tek = blok.astype(np.float32).mean(axis=1) if blok.ndim == 2 else blok.astype(np.float32)
        n = len(tek)
        if n >= self.fs:
            self.tampon[:] = tek[-self.fs:]
        else:
            self.tampon[:-n] = self.tampon[n:]
            self.tampon[-n:] = tek
        self.dolu = min(self.fs, self.dolu + n)
        self.son_calisma += n
        if self.dolu >= self.fs and (self.olasilik is None or self.son_calisma >= self.aralik):
            self.son_calisma = 0
            self.olasilik = self.tahmin(self.tampon)
        return self.olasilik

    def tahmin(self, saniye: np.ndarray) -> float:
        t0 = time.perf_counter()
        x16 = yeniden_ornekle(saniye, self.fs)
        if len(x16) != so.SURE:  # yuvarlama farkı olursa 16000'e tamamla/kırp
            x16 = np.pad(x16, (0, max(0, so.SURE - len(x16))))[:so.SURE]
        oz = so.logmel(x16).reshape(so.GIRIS_SEKLI)
        logit = self.oturum.run(None, {self.giris: oz})[0][0].astype(np.float64)
        e = np.exp(logit - logit.max())
        self.gecikme_ms = (time.perf_counter() - t0) * 1000.0
        return float(e[1] / e.sum())

    @property
    def drone_var(self) -> bool:
        return self.olasilik is not None and self.olasilik >= self.esik
