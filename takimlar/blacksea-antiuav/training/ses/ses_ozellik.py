"""Ses modeli için öznitelik: 1 saniyelik 16 kHz tek kanal ses -> log-mel spektrogram.

Bu dosya hem PC'deki eğitimde hem karttaki çıkarımda aynen kullanılır; yalnızca numpy
gerektirir. Eğitim ile çıkarımın birebir aynı öznitelikleri üretmesi için değerler burada
sabittir; değiştirilirse model yeniden eğitilmelidir.
"""
import numpy as np

ORNEK_HIZI = 16000          # Hz
SURE = ORNEK_HIZI           # 1 saniye = 16000 örnek
N_FFT = 512                 # 32 ms pencere
HOP = 160                   # 10 ms adım
N_MEL = 64
FMIN = 50.0
FMAX = 8000.0
N_KARE = 96                 # (16000 - 512) // 160 + 1 = 97 kare; ağda 2'ye bölünebilsin diye ilk 96 alınır
GIRIS_SEKLI = (1, 1, N_MEL, N_KARE)


def _hz_mel(f):
    return 2595.0 * np.log10(1.0 + np.asarray(f, dtype=np.float64) / 700.0)


def _mel_hz(m):
    return 700.0 * (10.0 ** (np.asarray(m, dtype=np.float64) / 2595.0) - 1.0)


def mel_filtreleri():
    """(N_MEL, N_FFT//2+1) üçgen filtre bankası (HTK mel ölçeği, alan normalizasyonu)."""
    frek = np.linspace(0.0, ORNEK_HIZI / 2.0, N_FFT // 2 + 1)
    noktalar = _mel_hz(np.linspace(_hz_mel(FMIN), _hz_mel(FMAX), N_MEL + 2))
    fb = np.zeros((N_MEL, frek.size), dtype=np.float64)
    for i in range(N_MEL):
        sol, orta, sag = noktalar[i], noktalar[i + 1], noktalar[i + 2]
        yukselen = (frek - sol) / (orta - sol)
        dusen = (sag - frek) / (sag - orta)
        fb[i] = np.maximum(0.0, np.minimum(yukselen, dusen))
        fb[i] *= 2.0 / (sag - sol)
    return fb.astype(np.float32)


_FB = mel_filtreleri()
_PENCERE = (0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)  # periyodik Hann


def logmel(x):
    """x: (16000,) float ses, [-1, 1] aralığında. Dönüş: (N_MEL, N_KARE) float32.

    Her pencerenin log-mel değerlerinden ortalaması çıkarılır. Böylece ses seviyesi
    (mikrofon kazancı, uzaklık) tek başına bir ipucu olmaz; model spektrumun biçimine bakar.
    """
    x = np.asarray(x, dtype=np.float32)
    if x.shape != (SURE,):
        raise ValueError(f"1 saniyelik ({SURE} örnek) tek kanal ses bekleniyor, gelen: {x.shape}")
    x = x - x.mean()
    kareler = np.lib.stride_tricks.sliding_window_view(x, N_FFT)[::HOP][:N_KARE]
    spek = np.abs(np.fft.rfft(kareler * _PENCERE, axis=1)) ** 2       # (N_KARE, 257)
    mel = spek.astype(np.float32) @ _FB.T                               # (N_KARE, N_MEL)
    lm = np.log(mel + 1e-10).T                                          # (N_MEL, N_KARE)
    return (lm - lm.mean()).astype(np.float32)
