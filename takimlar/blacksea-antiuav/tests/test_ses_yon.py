"""ses_yon, servo_pwm ve ses_yon_servo için donanımsız testler.

Sentetik stereo sinyaller kartın gerçek kanal düzeniyle üretilir:
kanal 0 = SAĞDAKİ mikrofon, kanal 1 = SOLDAKİ mikrofon. Seviye farkı olan durumlar ayrı
testlerde (kanal1_kazanc) denenir.

Çalıştırma (repo kökünden):  python3 -m pytest takimlar/blacksea-antiuav/tests -q
"""
import os
import sys
import wave

import numpy as np
import pytest

KOK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(KOK, "src"))

import ses_yon  # noqa: E402
import servo_pwm  # noqa: E402
import ses_yon_servo  # noqa: E402
from ses_yon import (AciYumusatici, PanServoEsleme, SesYonAyar,  # noqa: E402
                     SesYonKestirici, aci_to_tau, gcc_phat, s32_to_float, tau_to_aci)

FS = 44100
D = 0.21  # final düzenekteki mikrofon arası
BLOK = 4096


def drone_sesi(n, fs=FS, rng=None, f0=180.0):
    """Pervane benzeri ses: f0'ın harmonikleri (hafif frekans kayması) + geniş bant gürültü."""
    rng = rng or np.random.default_rng(0)
    t = np.arange(n) / fs
    f = f0 * (1 + 0.01 * np.sin(2 * np.pi * 0.7 * t))
    faz = 2 * np.pi * np.cumsum(f) / fs
    x = sum(np.sin(k * faz + rng.uniform(0, 2 * np.pi)) / k for k in range(1, 25))
    x = x + 0.5 * rng.standard_normal(n)
    return x / np.max(np.abs(x))


def kesirli_gecikme(x, gecikme_s, fs=FS):
    """x'i FFT faz kaydırmasıyla gecikme_s saniye geciktirir (kesirli örnek desteklenir)."""
    n = len(x)
    nfft = 1 << (2 * n - 1).bit_length()
    X = np.fft.rfft(x, nfft)
    f = np.fft.rfftfreq(nfft, 1 / fs)
    return np.fft.irfft(X * np.exp(-2j * np.pi * f * gecikme_s), nfft)[:n]


def kart_stereo(aci_der, n=BLOK * 8, genlik=0.3, gurultu=0.003, kanal1_kazanc=1.0, seed=1,
                mik_arasi=D):
    """Kartın vereceği ham (n, 2) bloğu: kanal 0 = sağ mikrofon, kanal 1 = sol mikrofon."""
    rng = np.random.default_rng(seed)
    kaynak = drone_sesi(n + 2000, rng=rng)
    tau = aci_to_tau(aci_der, mik_arasi)  # t_sol - t_sağ
    # Sağdaki mikrofona referans olarak tau/2 erken, soldakine tau/2 geç ulaşsın.
    sag = kesirli_gecikme(kaynak, 1e-3 - tau / 2)[1000:1000 + n]
    sol = kesirli_gecikme(kaynak, 1e-3 + tau / 2)[1000:1000 + n]
    sag = genlik * sag + gurultu * rng.standard_normal(n)
    sol = genlik * sol + gurultu * rng.standard_normal(n)
    return np.stack([sag, kanal1_kazanc * sol], axis=1)


def sessizlik(n=BLOK, seviye=0.003, seed=7, kanal1_kazanc=1.0):
    rng = np.random.default_rng(seed)
    x = seviye * rng.standard_normal((n, 2))
    x[:, 1] *= kanal1_kazanc
    return x


# Beyaz gürültünün 200-8000 Hz bandına düşen RMS payı (44100 Hz'de)
BEYAZ_BANT = float(np.sqrt((8000 - 200) / (FS / 2)))


def bloklara_bol(x, blok=BLOK):
    return [x[i:i + blok] for i in range(0, len(x) - blok + 1, blok)]


# ---------------------------------------------------------------------------

def test_s32_donusumu_ust_24_bit():
    ornekler = np.array([[0x7FFFFF00, -0x80000000], [0x00000100, -0x00000100],
                         [0x000000FF, 0]], dtype="<i4")
    x = s32_to_float(ornekler.tobytes())
    assert x.shape == (3, 2)
    assert x[0, 0] == pytest.approx(1 - 2 ** -23)
    assert x[0, 1] == -1.0
    assert x[1, 0] == pytest.approx(2 ** -23)
    assert x[1, 1] == pytest.approx(-(2 ** -23))
    assert x[2, 0] == 0.0  # alt 8 bit atılır


def test_s32_eksik_cerceve_atilir():
    ham = np.zeros(5, dtype="<i4").tobytes()  # 2.5 stereo çerçeve
    assert s32_to_float(ham).shape == (2, 2)


@pytest.mark.parametrize("gecikme_ornek", [-7.5, -3.25, 0.0, 2.0, 6.6])
def test_gcc_phat_kesirli_gecikme(gecikme_ornek):
    x = drone_sesi(BLOK)
    y = kesirli_gecikme(x, gecikme_ornek / FS)
    tau, guven = gcc_phat(y, x, FS, maks_tau=20 / FS, interp=16)
    assert tau * FS == pytest.approx(gecikme_ornek, abs=0.15)
    assert guven > 0.3


def test_tau_aci_ters_donusum():
    for a in (-80, -30, 0, 12.5, 60, 89):
        assert tau_to_aci(aci_to_tau(a, D), D) == pytest.approx(a, abs=1e-9)
    assert tau_to_aci(1.0, D) == 90.0  # fiziksel sınır dışı değer kırpılır


@pytest.mark.parametrize("aci", [-70, -45, -20, -5, 0, 5, 20, 45, 70])
def test_kestirici_aci_dogrulugu(aci):
    k = SesYonKestirici(SesYonAyar(baslangic_taban=0.004))
    sonuclar = [k.isle(b) for b in bloklara_bol(kart_stereo(aci))]
    acilar = [s.aci for s in sonuclar if s.aci is not None]
    assert len(acilar) == len(sonuclar)
    tolerans = 2.0 if abs(aci) <= 45 else 4.0  # kenarlara doğru çözünürlük düşer
    assert np.median(acilar) == pytest.approx(aci, abs=tolerans)


def test_sag_kaynak_pozitif_aci_kanal_takasiyla():
    """Kanal 0 sağdaki mikrofon: takas açıkken sağdaki kaynak pozitif açı vermeli."""
    blok = kart_stereo(40)[:BLOK]
    dogru = SesYonKestirici(SesYonAyar(baslangic_taban=0.004)).isle(blok)
    yanlis = SesYonKestirici(SesYonAyar(baslangic_taban=0.004, kanal_takas=False)).isle(blok)
    assert dogru.aci == pytest.approx(40, abs=2)
    assert yanlis.aci == pytest.approx(-40, abs=2)


def test_kazanc_esitleme_ve_olcumu():
    blok = kart_stereo(0, kanal1_kazanc=0.7, gurultu=0.0)
    k0, k1 = ses_yon.kazanc_olc(bloklara_bol(blok))
    assert k0 == 1.0 and k1 == pytest.approx(1 / 0.7, rel=0.03)
    sol, sag = SesYonKestirici(SesYonAyar(kazanclar=(1.0, k1))).sol_sag(blok)
    assert np.sqrt(np.mean(sol ** 2)) == pytest.approx(np.sqrt(np.mean(sag ** 2)), rel=0.03)


def test_kazanc_farki_yonu_bozmaz():
    """Kazanç yanlış ayarlanmış olsa da GCC-PHAT yalnızca fazı kullandığından açı doğru kalır."""
    blok = kart_stereo(25, kanal1_kazanc=0.5)[:BLOK]
    s = SesYonKestirici(SesYonAyar(baslangic_taban=0.004, kazanclar=(1.0, 1.0))).isle(blok)
    assert s.aci == pytest.approx(25, abs=2)


def test_sessizlik_yok_sayilir_ve_drone_algilanir():
    k = SesYonKestirici(SesYonAyar())
    taban = k.sessizlik_kalibre([sessizlik(seed=i) for i in range(10)])
    assert taban == pytest.approx(BEYAZ_BANT * 0.003, rel=0.1)  # yalnızca 200-8000 Hz sayılır
    for i in range(20):
        s = k.isle(sessizlik(seed=100 + i))
        assert not s.sesli and s.aci is None
    # Oda denemesinde 5 m'deki gibi sessizliğin yalnızca 4-5 katı olan ses de algılanmalı
    drone = kart_stereo(-30, genlik=0.044, gurultu=0.003)
    sonuclar = [k.isle(b) for b in bloklara_bol(drone)]
    oranlar = [s.rms / s.taban for s in sonuclar]
    assert 3.0 < np.median(oranlar) < 6.0
    assert all(s.sesli for s in sonuclar)
    assert np.median([s.aci for s in sonuclar]) == pytest.approx(-30, abs=4)


def test_gurultu_tabani_uyum():
    """Kalibrasyon olmadan başlayınca taban sessizlikte iner, sürekli seste çok yavaş yükselir."""
    k = SesYonKestirici(SesYonAyar())
    k.isle(sessizlik(seviye=0.02))  # yüksek bir ilk değer
    for i in range(40):
        k.isle(sessizlik(seed=i))
    assert k.taban == pytest.approx(BEYAZ_BANT * 0.003, rel=0.15)
    taban_once = k.taban
    for b in bloklara_bol(kart_stereo(10, n=BLOK * 30)):
        assert k.isle(b).sesli
    assert k.taban < 1.5 * taban_once


def test_dagnik_gurultude_yon_uretilmez():
    """İki kanalda ilişkisiz gürültü (ör. rüzgar) yüksek olsa da güven düşük kalmalı."""
    k = SesYonKestirici(SesYonAyar(baslangic_taban=0.003))
    rng = np.random.default_rng(3)
    s = k.isle(0.05 * rng.standard_normal((BLOK, 2)))
    assert s.sesli
    assert s.guven < k.ayar.min_guven
    assert s.aci is None


def test_mikrofon_araligi_parametresi():
    blok = kart_stereo(30, mik_arasi=0.15)[:BLOK]
    dogru = SesYonKestirici(SesYonAyar(mik_arasi_m=0.15, baslangic_taban=0.004)).isle(blok)
    assert dogru.aci == pytest.approx(30, abs=2)


# ---------------------------------------------------------------------------

def test_yumusatici_tekil_sicramayi_atar_ve_hizi_sinirlar():
    y = AciYumusatici(medyan_pencere=5, alfa=1.0, maks_adim=10.0)
    for _ in range(5):
        y.guncelle(0.0)
    assert y.guncelle(80.0) == pytest.approx(0.0)  # tek sıçrama medyanda kaybolur
    degerler = [y.guncelle(60.0) for _ in range(10)]
    farklar = np.diff([0.0] + degerler)
    assert np.all(farklar <= 10.0 + 1e-9)
    assert degerler[-1] == pytest.approx(60.0)


def test_yumusatici_seste_yerinde_kalir_ve_unutur():
    y = AciYumusatici(unutma_blok=3)
    y.guncelle(20.0)
    assert y.guncelle(None) == 20.0
    y.guncelle(None)
    y.guncelle(None)
    assert len(y._gecmis) == 0 and y.deger == 20.0


def test_servo_esleme_mutlak():
    e = PanServoEsleme()
    assert e.komut(0.0) == 90.0
    assert e.komut(1.0) is None  # ölü bölge
    assert e.komut(30.0) == 120.0
    assert e.komut(-89.0) == 10.0  # sınır
    assert PanServoEsleme(yon=-1).komut(30.0) == 60.0
    assert e.darbe_us(90.0) == pytest.approx(1500.0)
    assert e.darbe_us(0.0) == pytest.approx(e.darbe_us(10.0))  # sınır dışı darbe gönderilmez


def test_servo_esleme_goreli_kaynaga_yakinsar():
    """Mikrofonlar kamerayla dönüyorsa: servo, kaynak tam öne gelene kadar döner."""
    e = PanServoEsleme(mod="goreli", kazanc=0.5, olu_bolge=0.5)
    e.son_komut = 90.0
    kaynak = 130.0  # servo açısı cinsinden kaynağın yeri
    for _ in range(30):
        e.komut(kaynak - e.son_komut)
    assert e.son_komut == pytest.approx(kaynak, abs=1.0)


def test_servo_esleme_gecersiz_mod():
    with pytest.raises(ValueError):
        PanServoEsleme(mod="x")


# ---------------------------------------------------------------------------

def sahte_sysfs(tmp_path):
    """/sys/class/pwm benzeri bir ağaç: pwmchip0 -> 23100000.pwm, pwmchip5 -> 23010000.pwm."""
    aygitlar = tmp_path / "devices"
    sinif = tmp_path / "class_pwm"
    sinif.mkdir()
    for no, adres in ((0, "23100000"), (5, "23010000")):
        cip = aygitlar / f"{adres}.pwm" / "pwm" / f"pwmchip{no}"
        cip.mkdir(parents=True)
        os.symlink(aygitlar / f"{adres}.pwm", cip / "device")
        for kanal in (0, 1):
            k = cip / f"pwm{kanal}"
            k.mkdir()
            for ad in ("period", "duty_cycle", "enable"):
                (k / ad).write_text("0")
        (cip / "export").write_text("")
        os.symlink(cip, sinif / f"pwmchip{no}")
    return str(sinif)


def test_pwmchip_adresten_bulunur(tmp_path):
    kok = sahte_sysfs(tmp_path)
    assert servo_pwm.pwmchip_bul("23010000", kok).endswith("pwmchip5")
    assert servo_pwm.pwmchip_bul("23100000", kok).endswith("pwmchip0")
    with pytest.raises(FileNotFoundError):
        servo_pwm.pwmchip_bul("deadbeef", kok)


def test_sysfs_servo_pin33_yazar(tmp_path):
    kok = sahte_sysfs(tmp_path)
    s = servo_pwm.SysfsServo(33, sysfs_kok=kok)
    assert s.yol.endswith(os.path.join("pwmchip5", "pwm1"))  # EPWM1 kanal B
    s.aci_yaz(90)
    oku = lambda ad: open(os.path.join(s.yol, ad)).read()  # noqa: E731
    assert oku("period") == "20000000"
    assert oku("duty_cycle") == "1500000"
    assert oku("enable") == "1"
    s.kapat()
    assert oku("enable") == "0"


def test_tilt_pin32_kalibre_sinira_kirpar(tmp_path):
    kok = sahte_sysfs(tmp_path)
    s = servo_pwm.SysfsServo(servo_pwm.TILT_PIN, sysfs_kok=kok)
    assert s.yol.endswith(os.path.join("pwmchip0", "pwm0"))  # ECAP0
    oku = lambda: int(open(os.path.join(s.yol, "duty_cycle")).read())  # noqa: E731
    assert servo_pwm.TILT_YUKARI_US == pytest.approx(1075.0)
    assert servo_pwm.TILT_ASAGI_US == pytest.approx(1850.0)
    assert s.darbe_yaz_us(2000) == pytest.approx(1850.0) and oku() == 1_850_000
    assert s.darbe_yaz_us(1000) == pytest.approx(1075.0) and oku() == 1_075_000
    s.darbe_yaz_us(1500)
    assert oku() == 1_500_000
    s.aci_yaz(180)  # açı yolu da kırpılır
    assert oku() == 1_850_000
    # pan (pin 33) kırpılmaz
    p = servo_pwm.SysfsServo(servo_pwm.PAN_PIN, sysfs_kok=kok)
    assert p.darbe_yaz_us(2000) == pytest.approx(2000.0)


def test_servo_deneme_sirasi():
    import servo_deneme
    kuru = servo_deneme._KuruServo(yazdir=False)
    servo_deneme.calistir(kuru, uyku=lambda s: None, yazdir=False)
    d = kuru.darbeler
    assert len(d) == 1 + 3 * servo_deneme.ADIM_SAYISI
    assert d[0] == 1500 and d[50] == pytest.approx(1075) and d[100] == pytest.approx(1850) and d[-1] == 1500
    assert min(d) == pytest.approx(1075) and max(d) == pytest.approx(1850)


# ---------------------------------------------------------------------------

def wav_yaz(yol, x):
    ham = (np.clip(x, -1, 1 - 2 ** -23) * (1 << 23)).astype("<i4") << 8
    with wave.open(str(yol), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(4)
        w.setframerate(FS)
        w.writeframes(ham.tobytes())


def test_canli_betik_wav_ile_uctan_uca(tmp_path, capsys):
    """Sessizlik, sonra sağdan drone, sonra sessizlik: servo sağa döner ve orada kalır."""
    x = np.concatenate([sessizlik(BLOK * 12), kart_stereo(35, n=BLOK * 30),
                        sessizlik(BLOK * 10, seed=9)])
    wav = tmp_path / "deneme.wav"
    wav_yaz(wav, x)
    csv = tmp_path / "log.csv"
    args = ses_yon_servo.arguman_ayristir(["--wav", str(wav), "--kuru", "--csv", str(csv),
                                          "--ses-model-yok"])
    pan = servo_pwm.SahteServo()
    assert ses_yon_servo.calistir(args, pan=pan) == 0
    assert pan.komutlar[0] == 90.0
    assert pan.komutlar[-1] == pytest.approx(125.0, abs=3.0)
    assert len(pan.komutlar) < 15  # ölü bölge gereksiz komutları engeller
    satirlar = csv.read_text().strip().splitlines()
    assert len(satirlar) - 1 == len(x) // BLOK - 10  # ilk 10 blok taban ölçümü
    son = satirlar[-1].split(",")
    assert son[3] == "0" and float(son[-1]) == pytest.approx(125.0, abs=3.0)


def test_canli_betik_kazanc_olcumu(tmp_path, capsys):
    wav = tmp_path / "orta.wav"
    wav_yaz(wav, kart_stereo(0, n=BLOK * 12, gurultu=0.0, kanal1_kazanc=0.7))
    args = ses_yon_servo.arguman_ayristir(["--wav", str(wav), "--kazanc-olc", "1"])
    assert ses_yon_servo.calistir(args, pan=servo_pwm.SahteServo()) == 0
    assert "--kazanc1 1.43" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# İki servolu gimbal senaryosu

import gimbal_senaryo as gs  # noqa: E402


def test_xy_darbe_eslemesi_ve_kirpma():
    assert servo_pwm.x_den_pan_us(0) == 1500
    assert servo_pwm.x_den_pan_us(90) == 600 and servo_pwm.x_den_pan_us(-90) == 2200  # sağ = küçük darbe
    assert servo_pwm.x_den_pan_us(200) == 600  # kırpılır
    assert servo_pwm.x_den_pan_us(90, yon=+1) == 2200
    assert servo_pwm.y_den_tilt_us(0) == 1500
    assert servo_pwm.y_den_tilt_us(45) == pytest.approx(1075)   # yukarı
    assert servo_pwm.y_den_tilt_us(-45) == pytest.approx(1850)  # aşağı
    assert servo_pwm.y_den_tilt_us(-90) == pytest.approx(1850)


def _kosu():
    g = gs.Gimbal(servo_pwm.SahteServo("pan"), servo_pwm.SahteServo("tilt"))
    gs.senaryo(g, gercek_zaman=False, yazdir=False)
    return g


def test_senaryo_sinirlarda_kalir_ve_yumusak():
    g = _kosu()
    pan, tilt = g.pan.komutlar, g.tilt.komutlar
    assert len(pan) == len(tilt) > 100
    assert min(pan) >= 600 and max(pan) <= 2200
    assert min(tilt) >= 1075 - 1e-6 and max(tilt) <= 1850 + 1e-6  # her adımda
    assert pan[0] == 1500 and tilt[0] == 1500  # origin'de başlar
    assert g.konum == pytest.approx((0.0, 0.0), abs=1e-9)  # origin'de park eder
    assert pan[-1] == pytest.approx(1500) and tilt[-1] == pytest.approx(1500)
    # ardışık iki komut (20 ms) arasında hiçbir servo hız sınırından fazla değişmez
    for d in (pan, tilt):
        assert max(abs(b - a) for a, b in zip(d, d[1:])) <= servo_pwm.MAKS_ADIM_US + 1e-9


def test_daire_sirasinda_tilt_sicramaz():
    g = gs.Gimbal(servo_pwm.SahteServo("pan"), servo_pwm.SahteServo("tilt"))
    g.git((-90, 0))
    gs.oynat(g, gs.daire_yolu(), gercek_zaman=False)
    t = g.tilt.komutlar
    adimlar = [abs(b - a) for a, b in zip(t, t[1:])]
    assert max(adimlar) < 15  # daire yolunun kendisi zaten yumuşak, sınıra hiç dayanmaz
    assert min(t) == pytest.approx(1075, abs=1) and max(t) == pytest.approx(1850, abs=1)


def test_hiz_siniri_ani_komutu_boler():
    g = gs.Gimbal(servo_pwm.SahteServo("pan"), servo_pwm.SahteServo("tilt"))
    g.git((0, 0))
    for _ in range(40):
        g.git((0, 45))  # tek seferde en üste: 425 us'lik sıçrama
    t = g.tilt.komutlar
    assert t[1] == pytest.approx(1500 - servo_pwm.MAKS_ADIM_US)
    assert t[-1] == pytest.approx(1075)


def test_tarama_turu_kose_noktalari():
    yol = gs.tarama_turu()
    for kose in gs.TARAMA_NOKTALARI:
        assert any(n == pytest.approx(kose) for n in yol)
    assert yol[-1] == pytest.approx(gs.ORIGIN)
    toplam = len(yol) * gs.DT
    assert 16.0 < toplam < 30.0  # gözle izlenebilir, ama çok yavaş değil


def test_daire_yolu_elips_uzerinde():
    yol = gs.daire_yolu()
    for x, y in yol:
        assert (x / 90) ** 2 + (y / 45) ** 2 == pytest.approx(1.0)
    n = len(yol)
    assert yol[n // 4 - 1] == pytest.approx((0, 45), abs=1e-6)
    assert yol[n // 2 - 1] == pytest.approx((90, 0), abs=1e-6)
    assert yol[3 * n // 4 - 1] == pytest.approx((0, -45), abs=1e-6)
    assert yol[-1] == pytest.approx((-90, 0), abs=1e-6)


def test_tarama_dongusu_kesilince_durur():
    g = gs.Gimbal(servo_pwm.SahteServo("pan"), servo_pwm.SahteServo("tilt"))
    sayac = {"n": 0}

    def kesildi():
        sayac["n"] += 1
        return sayac["n"] > 1000  # tur sayısı verilmedi: sonsuz, tespit gelince keser

    assert gs.tarama_dongusu(g, kesildi=kesildi, gercek_zaman=False) is True
    assert len(g.pan.komutlar) == 1000


def test_pan_aci_kalibre_darbeye_cevrilir(tmp_path):
    kok = sahte_sysfs(tmp_path)
    s = servo_pwm.SysfsServo(servo_pwm.PAN_PIN, sysfs_kok=kok)
    assert s.darbe_us(90) == 1500
    assert s.darbe_us(180) == pytest.approx(600)   # +90: sağ (küçük darbe)
    assert s.darbe_us(0) == pytest.approx(2200)    # -90: sol (büyük darbe)


def test_canli_betik_pan_adimi_sinirli(tmp_path):
    x = np.concatenate([sessizlik(BLOK * 12), kart_stereo(60, n=BLOK * 30)])
    wav = tmp_path / "sag.wav"
    wav_yaz(wav, x)
    args = ses_yon_servo.arguman_ayristir(["--wav", str(wav), "--kuru", "--ses-model-yok"])
    pan = servo_pwm.SahteServo()
    ses_yon_servo.calistir(args, pan=pan)
    k = pan.komutlar
    assert max(abs(b - a) for a, b in zip(k, k[1:])) <= args.maks_adim + 1e-9
    assert k[-1] > 130  # sağdaki sese döndü


def test_dc_kaymasi_ve_ugultu_seviyeyi_sisirmez():
    """INMP441 DC kayması ve 50 Hz uğultu varken uzaktaki zayıf ses yine algılanmalı."""
    t = np.arange(BLOK) / FS
    def kirli(x):
        x = x.copy()
        x += 0.008 + 0.006 * np.sin(2 * np.pi * 50 * t)[:, None]  # DC + şebeke uğultusu
        return x
    k = SesYonKestirici(SesYonAyar())
    k.sessizlik_kalibre([kirli(sessizlik(seed=i, seviye=0.0005)) for i in range(10)])
    drone = kart_stereo(40, genlik=0.004, gurultu=0.0005)
    sonuclar = [k.isle(kirli(b)) for b in bloklara_bol(drone)]
    assert all(s.sesli for s in sonuclar)
    assert np.median([s.aci for s in sonuclar]) == pytest.approx(40, abs=6)
