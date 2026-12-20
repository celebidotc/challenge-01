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


def test_tarama_acikken_rotayi_izler():
    k = Karar(tarama=True)
    kos(k, 0, 30)
    assert k.durum == TARAMA and not k.gecisler
    # tarama sıralarına uğradı: x her iki uca, y üç sıranın hepsine gitti
    k2, xs, ys = Karar(tarama=True), [], []
    t = 0.0
    while t < 40:
        x, y = k2.adim(t, None)
        xs.append(x); ys.append(y); t += DT
    assert max(xs) == pytest.approx(90) and min(xs) == pytest.approx(-90)
    assert max(ys) == pytest.approx(10) and min(ys) == pytest.approx(-30)
    # sıralar arası boşluk kameranın dikey görüşünden küçük: arada görülmeyen bant yok
    sira = sorted({n[1] for n in tm.TARAMA_NOKTALARI})
    assert all(b - a <= 2 * tm.KAMERA_YARI_FOV[1] for a, b in zip(sira, sira[1:]))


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
    """Drone sabit bir yönde (x=+20, y=+5): kutu konumu gimbal'in o yöne uzaklığından hesaplanır."""
    hedef = (20.0, 5.0)

    def tespit(t, k):
        ex = (hedef[0] - k.konum[0]) / tm.KAMERA_YARI_FOV[0]
        ey = -(hedef[1] - k.konum[1]) / tm.KAMERA_YARI_FOV[1]
        return (ex, ey) if abs(ex) < 1 and abs(ey) < 1 else None

    k = Karar()
    k.konum = (10.0, -5.0)
    kos(k, 0, 3, tespit=tespit)
    assert k.durum == TAKIP
    assert k.konum[0] == pytest.approx(20, abs=2) and k.konum[1] == pytest.approx(5, abs=2)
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
    k = Karar(goruntu_gecikme_s=0.0, takip_kip="surekli")  # bu testte kamera gecikmesiz
    k.konum = (10.0, 10.0)
    kos(k, 0, 4, tespit=_hareketli_tespit(15.0))
    assert k.durum == TAKIP
    assert k.konum[0] == pytest.approx(10 + 15 * 4, abs=5)  # hızlı drone'u görüş içinde tutuyor
    assert k._kf[0].x[1] == pytest.approx(15, abs=4)         # hızı öğrendi


def test_kalman_tespit_kacinca_tahminle_devam_eder():
    k = Karar(goruntu_gecikme_s=0.0, takip_kip="surekli")
    k.konum = (10.0, 10.0)
    # 2,0-2,6 sn arası model drone'u görmüyor
    kos(k, 0, 3, tespit=_hareketli_tespit(15.0, kayip=lambda t: 2.0 < t < 2.6))
    assert k.durum == TAKIP
    assert k.konum[0] == pytest.approx(10 + 15 * 3, abs=6)


def test_taramada_bulanik_tek_tespitte_durup_dogrular_ve_takibe_gecer():
    # Drone dünyada sabit (40, 20). Gimbal hareket ederken bulanıklık yüzünden yalnızca her 4 karede bir
    # görülür (3 karede 2 kuralı tek başına asla sağlanmaz); gimbal durunca her karede görülür.
    k = Karar(tarama=True)
    drone = (40.0, 5.0)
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


@pytest.mark.parametrize("fps,fov_orani,gecikme_s", [(10, 1.0, 0.15), (10, 0.63, 0.3), (25, 1.0, 0.3), (25, 0.63, 0.05)])
def test_surekli_kipte_hizlanan_droneu_kacirmadan_izler(fps, fov_orani, gecikme_s):
    # Drone ±40° arasında gidip gelir (en hızlı ~33°/s). Kamera gecikmesi ve görüş açısı ayardakinden farklı
    # olabilir (fov_orani: ayardaki / gerçek). Gimbal karede 4°'den hızlı dönerse görüntü bulanır.
    import math
    dt, lag = 1 / fps, max(1, round(gecikme_s * fps))
    drone = lambda t: (40 * math.sin(t / 1.2), -10 + 10 * math.sin(t / 1.5))  # noqa: E731
    k = Karar(takip_kip="surekli")
    k.konum = (drone(0)[0] + 10, drone(0)[1] + 4)
    gercek_fov = (k.yari_fov[0] / fov_orani, k.yari_fov[1] / fov_orani)
    gecmis = [k.konum] * (lag + 2)
    t, gorulen, n, en_kotu = 0.0, 0, 0, 0.0
    while t < 20:
        d = drone(t)
        (gx, gy), (px, py) = gecmis[-1 - lag], gecmis[-2 - lag]
        ex, ey = (d[0] - gx) / gercek_fov[0], -(d[1] - gy) / gercek_fov[1]
        tespit = (ex, ey) if abs(ex) < 1 and abs(ey) < 1 and abs(gx - px) + abs(gy - py) < 4 else None
        k.adim(t, tespit)
        gecmis.append(k.konum)
        if t > 3:
            n += 1
            gorulen += tespit is not None
            en_kotu = max(en_kotu, math.hypot(k.konum[0] - d[0], k.konum[1] - d[1]))
        t += dt
    assert gorulen / n > 0.4
    assert en_kotu < 12
    assert all(d == TAKIP for _, d in k.gecisler)


def test_ses_durumunda_servo_vizilti_pani_uca_goturmez():
    # Ses gerçekte +5°'de. Pan ya da tilt dönerken servonun vızıltısı sağ mikrofona yakın: açı +70 okunuyor.
    k = Karar()
    t = 0.0
    sonraki_ses = 0.0
    while t < 8:
        while sonraki_ses <= t:
            once = k._konum_once(sonraki_ses - 0.2)
            dondu = abs(once[0] - k.konum[0]) + abs(once[1] - k.konum[1]) > 0.3
            k.ses_ekle(SesOlayi(sonraki_ses, 70.0 if dondu else 5.0))
            sonraki_ses += BLOK
        k.adim(t, None)
        t += DT
    assert k.durum == SES
    assert k.konum[0] == pytest.approx(5, abs=3)


@pytest.mark.parametrize("fps,fov_orani,gecikme_s", [(8, 1.0, 0.3), (15, 0.63, 0.1), (15, 1.2, 0.3), (25, 1.0, 0.4)])
def test_dur_bak_don_elde_gezdirilen_droneu_izler(fps, fov_orani, gecikme_s):
    # Varsayılan kip. Drone elde yavaşça gezdiriliyor (en hızlı ~10°/s); gimbal dönerken kare bulanık.
    import math
    dt, lag = 1 / fps, max(1, round(gecikme_s * fps))
    drone = lambda t: (30 * math.sin(t / 3), -8 + 8 * math.sin(t / 4))  # noqa: E731
    k = Karar()
    assert k.takip_kip == "adim"
    k.konum = (drone(0)[0] + 10, drone(0)[1] + 4)
    gercek_fov = (k.yari_fov[0] / fov_orani, k.yari_fov[1] / fov_orani)
    gecmis = [k.konum] * (lag + 2)
    t, en_kotu = 0.0, 0.0
    while t < 30:
        d = drone(t)
        (gx, gy), (px, py) = gecmis[-1 - lag], gecmis[-2 - lag]
        ex, ey = (d[0] - gx) / gercek_fov[0], -(d[1] - gy) / gercek_fov[1]
        tespit = (ex, ey) if abs(ex) < 1 and abs(ey) < 1 and abs(gx - px) + abs(gy - py) < 2 else None
        k.adim(t, tespit)
        gecmis.append(k.konum)
        if t > 3:
            en_kotu = max(en_kotu, math.hypot(k.konum[0] - d[0], k.konum[1] - d[1]))
        t += dt
    assert all(d == TAKIP for _, d in k.gecisler)
    assert en_kotu < 8


def test_tilt_yukari_sinir_10():
    k = Karar()
    k.konum = (0.0, 5.0)
    kos(k, 0, 2, tespit=lambda t, k: (0.0, -0.9))  # drone hep yukarıda
    assert k.konum[1] == pytest.approx(tm.Y_UST)
    assert tm.Y_UST == 10.0


def test_varsayilan_tarama_yok_ortada_bekler():
    k = Karar()
    kos(k, 0, 20)
    assert k.konum == (0.0, 0.0) and not k.gecisler


def test_ses_bitince_5_sn_bekler_sonra_orijine_doner():
    k = Karar()
    t = kos(k, 0, 3, ses=lambda t: (-40.0, None))
    assert k.durum == SES and k.konum[0] == pytest.approx(-40, abs=2)
    son_ses = t
    # ses kesildi: 5 sn dolmadan yerinde kalır (yalnızca SES'teki tilt bekleme seviyesi)
    t = kos(k, t, 4.5)
    assert k.konum[0] == pytest.approx(-40, abs=2)
    t = kos(k, t, 4)  # 5 sn geçti + dönüş süresi
    assert t - son_ses > tm.ORIJINE_DON_S
    assert k.konum == pytest.approx((0.0, 0.0), abs=1e-6)


def test_drone_kaybolunca_5_sn_sonra_orijine_doner():
    k = Karar()
    k.konum = (20.0, 10.0)
    t = kos(k, 0, 1, tespit=lambda t, k: (0.0, 0.0))
    assert k.durum == TAKIP
    t = kos(k, t, 4)
    assert k.konum == pytest.approx((20.0, 10.0), abs=1)
    kos(k, t, 3)
    assert k.konum == pytest.approx((0.0, 0.0), abs=1e-6)


def test_ses_durumunda_tilt_inip_kalkmaz():
    k = Karar()
    kos(k, 0, 1, ses=lambda t: (20.0, None))
    ys = []
    t = 1.0
    while t < 8:
        k.ses_ekle(SesOlayi(t, 20.0))
        ys.append(k.adim(t, None)[1])
        t += DT
    assert k.durum == SES
    assert max(ys) - min(ys) < 1e-6 and ys[-1] == 0.0


def test_tilt_asagi_sinir_mekanik_takozdan_once():
    k = Karar()
    k.konum = (0.0, -25.0)
    kos(k, 0, 2, tespit=lambda t, k: (0.0, 0.9))  # drone hep aşağıda
    assert k.konum[1] == pytest.approx(tm.Y_ALT) and tm.Y_ALT == -30.0
