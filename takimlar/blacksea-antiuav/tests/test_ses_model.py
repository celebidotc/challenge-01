"""ses_model (drone sesi modeli canlı çıkarımı) ve ses_yon_servo'daki model kapısı için testler.

onnxruntime ve scipy gerektiren testler, paket yoksa atlanır; diğerleri sahte oturumla çalışır.
Çalıştırma (repo kökünden):  python3 -m pytest takimlar/blacksea-antiuav/tests -q
"""
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import ses_model  # noqa: E402
import ses_ozellik as so  # noqa: E402
import servo_pwm  # noqa: E402
import ses_yon_servo  # noqa: E402
from test_ses_yon import BLOK, kart_stereo, sessizlik  # noqa: E402

FS = 44100


class SahteOturum:
    """onnxruntime.InferenceSession yerine: sabit logit döndürür, girişleri saklar."""

    class _Giris:
        name = "logmel"

    def __init__(self, logit=(0.0, 0.0)):
        self.logit = np.array([logit], dtype=np.float32)
        self.girisler = []

    def get_inputs(self):
        return [self._Giris()]

    def run(self, _, besle):
        self.girisler.append(besle["logmel"])
        return [self.logit]


def test_numpy_yeniden_ornekleme_scipy_ile_ayni():
    sig = pytest.importorskip("scipy.signal")
    x = np.random.default_rng(0).standard_normal(FS)
    for n in (FS, FS - 1, 5000):
        a = sig.resample_poly(x[:n], 160, 441)
        b = ses_model._resample_poly_numpy(x[:n], 160, 441)
        assert a.shape == b.shape
        assert np.max(np.abs(a - b)) < 1e-9


def test_numpy_yeniden_ornekleme_bant_ici_sinus():
    t = np.arange(FS) / FS
    y = ses_model._resample_poly_numpy(np.sin(2 * np.pi * 1000 * t), 160, 441)
    assert y.shape == (16000,)
    beklenen = np.sin(2 * np.pi * 1000 * np.arange(16000) / 16000)
    assert np.max(np.abs(y[500:-500] - beklenen[500:-500])) < 5e-3  # Kaiser (beta=5) geçiş bandı dalgalanması ~1e-3


def test_dedektor_tampon_ve_aralik():
    oturum = SahteOturum(logit=(0.0, np.log(3.0)))  # softmax[1] = 0.75
    d = ses_model.SesDedektor(fs=FS, aralik_s=0.5, oturum=oturum)
    blok = np.zeros((BLOK, 2), dtype=np.float32)
    sonuc = [d.ekle(blok) for _ in range(20)]  # 20 * 4096 ≈ 1,86 sn
    ilk = FS // BLOK  # 10 blok = 0,93 sn: henüz 1 sn dolmadı
    assert all(p is None for p in sonuc[:ilk])
    assert sonuc[ilk] == pytest.approx(0.75)
    assert d.drone_var
    assert len(oturum.girisler) == 2  # ilk dolumda bir kez, ~0,5 sn sonra bir kez daha
    assert oturum.girisler[0].shape == so.GIRIS_SEKLI and oturum.girisler[0].dtype == np.float32


def test_dedektor_esik_altinda_drone_yok():
    d = ses_model.SesDedektor(fs=FS, esik=0.5, oturum=SahteOturum(logit=(2.0, 0.0)))
    for _ in range(12):
        d.ekle(np.zeros((BLOK, 2), dtype=np.float32))
    assert d.olasilik < 0.5 and not d.drone_var


def _canli(tmp_path, ses_dedektor):
    from test_ses_yon import wav_yaz
    x = np.concatenate([sessizlik(BLOK * 12), kart_stereo(35, n=BLOK * 30)])
    wav = tmp_path / "d.wav"
    wav_yaz(wav, x)
    args = ses_yon_servo.arguman_ayristir(["--wav", str(wav), "--kuru"])
    pan = servo_pwm.SahteServo()
    assert ses_yon_servo.calistir(args, pan=pan, ses_dedektor=ses_dedektor) == 0
    return pan


def test_model_drone_yok_derse_servo_donmez(tmp_path):
    d = ses_model.SesDedektor(fs=FS, oturum=SahteOturum(logit=(3.0, 0.0)))
    pan = _canli(tmp_path, d)
    assert pan.komutlar == [90.0]  # yalnızca başlangıçtaki merkez komutu


def test_model_drone_var_derse_servo_doner(tmp_path):
    d = ses_model.SesDedektor(fs=FS, oturum=SahteOturum(logit=(0.0, 3.0)))
    pan = _canli(tmp_path, d)
    assert pan.komutlar[-1] == pytest.approx(125.0, abs=3.0)


def test_gercek_model_calisir():
    pytest.importorskip("onnxruntime")
    if not os.path.exists(ses_model.VARSAYILAN_MODEL):
        pytest.skip("model dosyası yok")
    d = ses_model.SesDedektor(fs=FS)
    p = d.tahmin(np.random.default_rng(3).standard_normal(FS).astype(np.float32) * 0.01)
    assert 0.0 <= p <= 1.0
