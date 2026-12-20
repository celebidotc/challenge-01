"""takip_mantik.Karar: tarama, ses kararlılık kuralı, görüntü takibi (donanımsız)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import takip_mantik as tm  # noqa: E402
from takip_mantik import SES, TAKIP, TARAMA, Karar, SesOlayi  # noqa: E402

DT = 1 / 30      # kamera karesi
BLOK = 0.093     # ses bloğu


def kos(k, bas, sure, ses=None, tespit=None):
    """``sure`` saniye boyunca kareler ve ses blokları üretir. ses(t) -> (aci, olas) ya da None."""
    t, sonraki_ses = bas, bas
    while t < bas + sure:
        while sonraki_ses <= t:
            a = ses(sonraki_ses) if ses else None
            k.ses_ekle(SesOlayi(sonraki_ses, None if a is None else a[0], None if a is None else a[1]))
            sonraki_ses += BLOK
        k.adim(t, tespit(t, k) if tespit else None)
        t += DT
    return t


def test_sessizlikte_tarama_rotasini_izler():
    k = Karar()
    kos(k, 0, 30)
    assert k.durum == TARAMA and not k.gecisler
    # tarama köşelerine uğradı: x her iki uca, y her iki uca gitti
    k2, xs, ys = Karar(), [], []
    t = 0.0
    while t < 25:
        x, y = k2.adim(t, None)
        xs.append(x); ys.append(y); t += DT
    assert max(xs) == pytest.approx(90) and min(xs) == pytest.approx(-90)
    assert max(ys) == pytest.approx(45) and min(ys) == pytest.approx(-45)


def test_kisa_gurultu_taramayi_bozmaz():
    k = Karar()
    # 0,3 sn kapı sesi, sonra dağınık yönlerden tekil sesler
    t = kos(k, 0, 5, ses=lambda t: (40.0, None) if 2.0 < t < 2.3 else None)
    t = kos(k, t, 5, ses=lambda t: ((-60.0 if int(t * 10) % 2 else 50.0), None) if int(t * 3) % 2 else None)
    assert all(d != SES for _, d in k.gecisler)
    assert k.durum == TARAMA


def test_kararli_ses_pani_o_yone_dondurur_sonra_taramaya_doner():
    k = Karar()
    t = kos(k, 0, 3, ses=lambda t: (-60.0 + (t * 7) % 6, None))
    assert k.durum == SES
    assert k.konum[0] == pytest.approx(-58, abs=5)
    t = kos(k, t, tm.SES_ZAMAN_ASIMI_S + 1)  # ses kesildi
    assert k.durum == TARAMA


def test_ses_modeli_drone_degil_derse_donmez():
    k = Karar()
    kos(k, 0, 3, ses=lambda t: (30.0, 0.1))
    assert k.durum == TARAMA
    k = Karar()
    kos(k, 0, 3, ses=lambda t: (30.0, 0.9))
    assert k.durum == SES


def test_goreli_modda_aci_kameraya_gore():
    k = Karar(mik_sabit=False)
    k.konum = (40.0, 0.0)
    # gimbal +40'ta; ses kameraya göre +10 -> mutlak +50
    for i in range(12):
        k.ses_ekle(SesOlayi(i * BLOK, 10.0))
    assert k.kararli_ses() == pytest.approx(50.0)


def test_goruntu_takibi_kutuyu_ortaya_getirir():
    """Drone sabit bir yönde (x=+20, y=+15): kutu konumu gimbal'in o yöne uzaklığından hesaplanır."""
    hedef = (20.0, 15.0)

    def tespit(t, k):
        ex = (hedef[0] - k.konum[0]) / tm.KAMERA_YARI_FOV[0]
        ey = -(hedef[1] - k.konum[1]) / tm.KAMERA_YARI_FOV[1]
        return (ex, ey) if abs(ex) < 1 and abs(ey) < 1 else None

    k = Karar()
    k.konum = (10.0, 5.0)
    kos(k, 0, 3, tespit=tespit)
    assert k.durum == TAKIP
    assert k.konum[0] == pytest.approx(20, abs=2) and k.konum[1] == pytest.approx(15, abs=2)
    # karede en fazla TAKIP_MAKS_ADIM derece
    k2 = Karar()
    k2.konum = (0.0, 0.0)
    k2.adim(0, (0.9, 0.0)); k2.adim(DT, (0.9, 0.0))
    once = k2.konum[0]
    k2.adim(2 * DT, (0.9, 0.0))
    assert k2.konum[0] - once <= tm.TAKIP_MAKS_ADIM + 1e-9


def test_tek_kare_yanlis_alarm_takibe_gecirmez():
    k = Karar()
    kos(k, 0, 2, tespit=lambda t, k: (0.5, 0.0) if abs(t - 1.0) < DT / 2 else None)
    assert all(d != TAKIP for _, d in k.gecisler)


def test_takip_kaybolunca_sese_ya_da_taramaya_doner():
    k = Karar()
    t = kos(k, 0, 1, tespit=lambda t, k: (0.0, 0.0))
    assert k.durum == TAKIP
    t = kos(k, t, tm.KAYIP_S + 0.5)
    assert k.durum == TARAMA
    k = Karar()
    t = kos(k, 0, 1.5, ses=lambda t: (-30.0, None), tespit=lambda t, k: (0.0, 0.0))
    assert k.durum == TAKIP
    t = kos(k, t, tm.KAYIP_S + 0.5, ses=lambda t: (-30.0, None))
    assert k.durum == SES


def _hareketli_tespit(hiz_dps, kayip=lambda t: False):
    """Drone x = 10 + hiz*t, y = 10 açısında; gimbal'e göre kutu konumu."""
    def tespit(t, k):
        if kayip(t):
            return None
        ex = (10 + hiz_dps * t - k.konum[0]) / tm.KAMERA_YARI_FOV[0]
        ey = -(10 - k.konum[1]) / tm.KAMERA_YARI_FOV[1]
        return (ex, ey) if abs(ex) < 1 and abs(ey) < 1 else None
    return tespit


def test_kalman_hareketli_droneu_geride_kalmadan_izler():
    k = Karar()
    k.konum = (10.0, 10.0)
    kos(k, 0, 4, tespit=_hareketli_tespit(15.0))
    assert k.durum == TAKIP
    assert k.konum[0] == pytest.approx(10 + 15 * 4, abs=3)  # hızlı drone'un gerisinde kalmıyor
    assert k._kf[0].x[1] == pytest.approx(15, abs=4)         # hızı öğrendi


def test_kalman_tespit_kacinca_tahminle_devam_eder():
    k = Karar()
    k.konum = (10.0, 10.0)
    # 2,0-2,6 sn arası model drone'u görmüyor
    kos(k, 0, 3, tespit=_hareketli_tespit(15.0, kayip=lambda t: 2.0 < t < 2.6))
    assert k.durum == TAKIP
    assert k.konum[0] == pytest.approx(10 + 15 * 3, abs=4)


def test_taramada_bulanik_tek_tespitte_durup_dogrular_ve_takibe_gecer():
    # Drone dünyada sabit (40, 20). Gimbal hareket ederken bulanıklık yüzünden yalnızca her 4 karede bir
    # görülür (3 karede 2 kuralı tek başına asla sağlanmaz); gimbal durunca her karede görülür.
    k = Karar()
    drone = (40.0, 20.0)
    onceki = [k.konum]
    sayac = [0]

    def tespit(t, k):
        ex = (drone[0] - k.konum[0]) / tm.KAMERA_YARI_FOV[0]
        ey = -(drone[1] - k.konum[1]) / tm.KAMERA_YARI_FOV[1]
        hareket = abs(k.konum[0] - onceki[0][0]) + abs(k.konum[1] - onceki[0][1])
        onceki[0] = k.konum
        sayac[0] += 1
        if abs(ex) > 1 or abs(ey) > 1:
            return None
        if hareket > 0.3 and sayac[0] % 4:
            return None
        return (ex, ey)

    kos(k, 0, 30, tespit=tespit)
    assert k.durum == TAKIP
    assert abs(k.konum[0] - drone[0]) < 3 and abs(k.konum[1] - drone[1]) < 3


@pytest.mark.parametrize("gecikme_kare", [2, 4, 6])
def test_gecikmeli_kamerada_takip_droneu_asmaz(gecikme_kare):
    # Kartta 20 Aralık: kare gecikmesi hesaba katılmayınca gimbal dönerken drone da aynı yöne kayıyormuş
    # gibi görünüyor, takip kendini besleyip drone'u 20-50° aşıyor ve kaçırıyordu.
    dt = 1 / 25
    drone = (30.0, 10.0)
    k = Karar()
    k.konum = (15.0, 0.0)
    gecmis = [k.konum] * (gecikme_kare + 2)
    t = 0.0
    en_uzak = 0.0
    while t < 15:
        gx, gy = gecmis[-1 - gecikme_kare]
        px, py = gecmis[-2 - gecikme_kare]
        ex = (drone[0] - gx) / tm.KAMERA_YARI_FOV[0]
        ey = -(drone[1] - gy) / tm.KAMERA_YARI_FOV[1]
        bulanik = abs(gx - px) + abs(gy - py) > 1.0
        tespit = (ex, ey) if abs(ex) < 1 and abs(ey) < 1 and not bulanik else None
        k.adim(t, tespit)
        gecmis.append(k.konum)
        if k.durum == TAKIP:
            en_uzak = max(en_uzak, abs(k.konum[0] - drone[0]), abs(k.konum[1] - drone[1]))
        t += dt
    assert k.gecisler == [(0.0, TAKIP)] or [d for _, d in k.gecisler] == [TAKIP]
    assert abs(k.konum[0] - drone[0]) < 2 and abs(k.konum[1] - drone[1]) < 2
    assert en_uzak < 17  # başlangıç hatası 15°; aşma yok
