#!/usr/bin/env python3
"""Birleşik canlı uygulama: ses yönü + kamera tespiti + pan/tilt gimbal (kartta, sudo ile).

    Ses/drone yok    -> gimbal ortada bekler (5 sn sonra orijine döner; --tarama ile rota dolaşılır)
    Kararlı ses      -> pan sesin yönüne döner (tilt sabit)
    Kamera drone'u görür -> kutu görüntünün ortasına getirilir (takip)

Karar mantığı ``takip_mantik.py``'dedir (donanımsız test edilir). Ses modeli
(``model/drone_ses/ses_dedektor.onnx``, varsayılan olarak yüklenir) "drone var" olasılığını
kararlılık kuralına ekler: ortalama olasılık 0,5'in altındaysa ses yönüne dönülmez.
``--ses-model ''`` ile kapatılırsa yalnızca ses yönünün kararlılığına bakılır.

Kartta (~/kart, repo src/ ve model/ ile):
    sudo bash -c 'source /opt/edgeai-gst-apps/scripts/setup_cameras.sh; source /opt/t3-edgeai-env; \\
        python3 src/drone_takip.py --yayin 8080'
Canlı görüntü: http://192.168.7.2:8080  (kutu + durum yazısı). Ctrl+C: gimbal ortaya döner, PWM kapanır.
İlk 1 saniye ortam sessiz olmalı (gürültü tabanı ölçülür).
"""
import argparse
import gc
import os
import signal
import sys
import threading
import time

import numpy as np

BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BURASI)
VARSAYILAN_SES_MODELI = os.path.join(BURASI, "..", "model", "drone_ses", "ses_dedektor.onnx")

from gimbal_senaryo import Gimbal, yumusak_git  # noqa: E402
from servo_pwm import PAN_MAKS_US, PAN_MIN_US, PAN_PIN, TILT_PIN, SahteServo, SysfsServo  # noqa: E402
from ses_yon import AciYumusatici, SesYonAyar, SesYonKestirici  # noqa: E402
from ses_yon_servo import arecord_bloklari  # noqa: E402
from izci import DUSUK_ESIK, IZCI_SURE_S, SablonIzci, YanlisAlarmMaskesi, kutu_acisi, kutu_sec  # noqa: E402
from takip_mantik import KAMERA_YARI_FOV, Karar, SesOlayi  # noqa: E402

# Kartta 20 Aralık 2026: final düzenekte mikrofon açısının işareti ters çıktı (sağdaki ses negatif).
# --ses-ters bunu geri çevirir.
SES_YON = -1.0


class SesModeli:
    """ONNX drone sesi modeli (training/ses/egitim.py çıktısı): 1 sn ses -> drone olasılığı."""

    def __init__(self, yol):
        import onnxruntime as ort
        # ses_ozellik.py: repoda training/ses/ altında; karta yalnız src/ kopyalandıysa src/ yanında da aranır
        sys.path.append(os.path.join(BURASI, "..", "training", "ses"))
        import ses_ozellik
        self.oz = ses_ozellik
        self.s = ort.InferenceSession(yol, providers=["CPUExecutionProvider"])
        self.giris = self.s.get_inputs()[0].name

    def olasilik(self, x, fs):
        # 1 sn'yi 16 kHz'e indir (FFT ile; 8 kHz üstü atılır)
        n = self.oz.SURE
        X = np.fft.rfft(np.asarray(x, np.float64)[:fs])
        y = np.fft.irfft(X[: n // 2 + 1], n) * (n / fs)
        lm = self.oz.logmel(y.astype(np.float32))[None, None]
        logit = self.s.run(None, {self.giris: lm})[0][0]
        e = np.exp(logit - logit.max())
        return float(e[1] / e.sum())


def ses_dongusu(a, karar, kilit, durum):
    try:
        _ses_dongusu(a, karar, kilit, durum)
    except Exception as e:  # ses durursa görüntü takibi sürsün; nedeni ekrana yazılsın
        print(f"\nSES HATASI: {e!r} (görüntü takibi sürüyor)", flush=True)


def _ses_dongusu(a, karar, kilit, durum):
    ayar = SesYonAyar(fs=a.fs, mik_arasi_m=a.mik_arasi_cm / 100.0, kanal_takas=True, kazanclar=(1.0, 1.0))
    kestirici = SesYonKestirici(ayar)
    yumusatici = AciYumusatici(alfa=0.6, medyan_pencere=3)
    model = None
    if a.ses_model:
        try:
            model = SesModeli(a.ses_model)
            print(f"Ses modeli yüklendi: {a.ses_model}", flush=True)
        except Exception as e:  # model açılmazsa yalnız yön kararlılığıyla sürsün
            print(f"\nSES MODELİ AÇILAMADI: {e!r} (yalnız yön kararlılığı kullanılıyor)", flush=True)
    bloklar = arecord_bloklari(a.ses_cihaz, a.fs, a.blok)
    n = max(1, int(1.0 / (a.blok / a.fs)))
    taban = kestirici.sessizlik_kalibre([next(bloklar) for _ in range(n)])
    durum["taban"] = taban
    tampon = np.zeros(a.fs, np.float32)
    son_model_t = 0.0
    olas = None
    yon = 1.0 if a.ses_ters else SES_YON
    for blok in bloklar:
        t = time.monotonic()
        s = kestirici.isle(blok)
        mono = blok.mean(axis=1).astype(np.float32)
        tampon = np.concatenate([tampon[len(mono):], mono])
        if model is not None and s.sesli and t - son_model_t > 0.5:
            olas, son_model_t = model.olasilik(tampon, a.fs), t
        elif not s.sesli:
            olas = None
        aci = yumusatici.guncelle(s.aci) if s.aci is not None else None
        with kilit:
            karar.ses_ekle(SesOlayi(t, None if aci is None else yon * aci, olas))
            durum["ses"] = (s.rms / max(s.taban, 1e-12), None if s.aci is None else yon * s.aci, olas)
        if durum.get("dur"):
            return


def _kesme(*_):
    raise KeyboardInterrupt


def temiz_cik(hat, Gst, d):
    """Kamera hattını ve hızlandırıcı oturumunu serbest bırakıp çıkar.

    Süreç os._exit ile oturum kapatılmadan bitince C7x bazen kilitli kalıyor, sonraki çalıştırma
    "Create state function failed" verip soğuk açılış gerektiriyordu (20 Aralık). Her adım en fazla
    birkaç saniye beklenir: tiovx elemanları kapanışta takılabiliyor.
    """
    def birak():
        try:
            hat.set_state(Gst.State.NULL)
        finally:
            d.oturum = None
            gc.collect()
    th = threading.Thread(target=birak, daemon=True)
    th.start()
    th.join(5.0)
    os._exit(0)


def fov_olc(a, d, gimbal, appsink, kare_al, W, H):
    """Gimbal'i bilinen açılarla döndürüp sabit nesnenin görüntüde ne kadar kaydığına bakar."""
    def kutu_merkezi():
        xs, ys = [], []
        bitis = time.monotonic() + 1.5
        while time.monotonic() < bitis:
            bgr = kare_al(appsink, W, H)
            if bgr is None:
                continue
            k, _ = d.calistir(bgr)
            if len(k):
                xs.append(((k[0][0] + k[0][2]) / 2 - W / 2) / (W / 2))
                ys.append(((k[0][1] + k[0][3]) / 2 - H / 2) / (H / 2))
        if len(xs) < 5:
            return None
        return float(np.median(xs)), float(np.median(ys))

    def git_bekle(n):
        for nokta in yumusak_git(gimbal.konum, n, 1.0):
            gimbal.git(nokta)
            time.sleep(0.02)
        time.sleep(1.0)  # titreşim sönsün, kamera gecikmesi geçsin

    adim = (8.0, 6.0)
    git_bekle((0.0, 0.0))
    print("Drone'u (ya da modelin gördüğü nesneyi) görüntünün ortasına koyun ve sabit tutun.", flush=True)
    c0 = kutu_merkezi()
    if c0 is None:
        print("Nesne görülmedi; ortaya koyup tekrar deneyin.")
        return
    git_bekle((adim[0], 0.0))
    cx = kutu_merkezi()
    git_bekle((0.0, adim[1]))
    cy = kutu_merkezi()
    git_bekle((0.0, 0.0))
    if cx is None or cy is None or abs(c0[0] - cx[0]) < 0.02 or abs(cy[1] - c0[1]) < 0.02:
        print(f"Ölçüm olmadı (merkezler: {c0} {cx} {cy}). Nesne görüntüde kalmalı.")
        return
    fx = adim[0] / (c0[0] - cx[0])  # pan sağa -> nesne görüntüde sola kayar
    fy = adim[1] / (cy[1] - c0[1])  # tilt yukarı -> nesne görüntüde aşağı kayar
    print(f"Ölçülen yarım görüş açısı: yatay {fx:.1f}°, dikey {fy:.1f}°")
    if fx < 0 or fy < 0:
        print("Eksi çıktı: kamera ters takılı. Eksi eksende --kamera-ters-x / --kamera-ters-y kullanın.")
    print(f"Takipte kullanın:  python3 src/drone_takip.py --fov {abs(fx):.1f},{abs(fy):.1f}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default=os.path.join(os.path.dirname(__file__), "..", "model", "drone_dedektor"))
    p.add_argument("--esik", type=float, default=0.3, help="görüntü tespit skoru eşiği")
    p.add_argument("--ses-model", default=VARSAYILAN_SES_MODELI if os.path.exists(VARSAYILAN_SES_MODELI) else "",
                   help="drone sesi ONNX modeli (varsayılan: model/drone_ses/ses_dedektor.onnx varsa o; "
                        "'' verilirse model kullanılmaz, yalnız yön kararlılığı)")
    p.add_argument("--mod", choices=("mutlak", "goreli"), default="mutlak",
                   help="mutlak: mikrofonlar tabanda sabit; goreli: pan ile birlikte dönüyor")
    p.add_argument("--ses-ters", action="store_true", help="ses açısının işaretini çevir")
    p.add_argument("--ses-cihaz", default="hw:0,0")
    p.add_argument("--fs", type=int, default=44100)
    p.add_argument("--blok", type=int, default=4096)
    p.add_argument("--mik-arasi-cm", type=float, default=21.0)
    p.add_argument("--cihaz", default="/dev/video-imx219-cam0")
    p.add_argument("--alt-cihaz", default="/dev/v4l-imx219-subdev0")
    p.add_argument("--yayin", type=int, default=8080, help="canlı görüntü HTTP portu (0: kapalı)")
    p.add_argument("--sure", type=float, default=0, help="saniye (0 = Ctrl+C'ye kadar)")
    p.add_argument("--kuru", action="store_true", help="servo sürme")
    p.add_argument("--gecikme", type=float, default=0.15,
                   help="kamera+model gecikmesi, sn (takip drone'u aşıp salınıyorsa büyüt, geç kalıyorsa küçült)")
    p.add_argument("--fov", default=f"{KAMERA_YARI_FOV[0]},{KAMERA_YARI_FOV[1]}",
                   help="kameranın yatay,dikey yarım görüş açısı (derece); --fov-olc ile ölçülür")
    p.add_argument("--tarama", action="store_true", help="ses/drone yokken tarama rotasını dolaş (varsayılan: bekle)")
    p.add_argument("--takip", choices=("adim", "surekli"), default="adim",
                   help="adim: dur-bak-dön (varsayılan, gecikmeye dayanıklı); surekli: her karede düzelt")
    p.add_argument("--en-buyuk-kutu", action="store_true",
                   help="aynı karede eşiği geçen birden fazla kutu varsa alanı en büyük olanı takip et")
    p.add_argument("--min-alan", type=float, default=1000.0,
                   help="640x360 görüntüde bundan küçük alanlı kutular (piksel²) hiç işlenmez/gösterilmez. Kartta "
                        "tavandaki yangın alarmı ~21x12 = ~250 px² ile drone sanılıyordu; varsayılan bunun 4 katı")
    p.add_argument("--ogren-s", type=float, default=3.0,
                   help="açılışta bu kadar sn görülen kutular sabit yanlış alarm sayılıp yok sayılır (drone'u sokmayın)")
    p.add_argument("--yoksay", default="", help="elle yok sayılacak mutlak açılar: 'x,y;x,y' (derece)")
    p.add_argument("--fov-olc", action="store_true",
                   help="görüş açısını ölç: drone (ya da modelin gördüğü bir nesne) karşıda sabit dururken çalıştır")
    p.add_argument("--kamera-ters-x", action="store_true",
                   help="takip sağ-sol ters gidiyorsa (kamera aynalı/ters takılı)")
    p.add_argument("--kamera-ters-y", action="store_true",
                   help="takip yukarı-aşağı ters gidiyorsa (kamera baş aşağı takılı)")
    a = p.parse_args()
    # SSH kopunca (SIGHUP) ya da kill ile (SIGTERM) de Ctrl+C gibi düzgün kapan: gimbal ortaya döner,
    # PWM ve hızlandırıcı serbest kalır.
    signal.signal(signal.SIGHUP, _kesme)
    signal.signal(signal.SIGTERM, _kesme)

    import cv2
    from canli import Gst, Yayin, boru_hatti, isp_ayarla, kare_al
    from dedektor import Dedektor

    W, H = 640, 360
    # Model düşük eşikle çalışır; asıl eşik (a.esik) kutu_sec'te uygulanır (takipteyken yakın zayıf kutular da sayılır)
    d = Dedektor(a.model, kip="c7x", skor_esigi=min(a.esik, DUSUK_ESIK))
    if a.kuru:
        gimbal = Gimbal(SahteServo("pan"), SahteServo("tilt"))
    else:
        # Takipte karede ~5°'ye kadar dönülebilsin: darbe adımı sınırı 60 us (varsayılan 25 us ~2,8°)
        gimbal = Gimbal(SysfsServo(PAN_PIN, darbe_siniri=(PAN_MIN_US, PAN_MAKS_US)), SysfsServo(TILT_PIN),
                        maks_adim_us=60.0)
    gimbal.git((0.0, 0.0))

    yari_fov = tuple(float(v) for v in a.fov.split(","))
    karar = Karar(mik_sabit=(a.mod == "mutlak"), goruntu_gecikme_s=a.gecikme, yari_fov=yari_fov,
                  takip_kip=a.takip, tarama=a.tarama)
    kilit = threading.Lock()
    durum = {"ses": (0.0, None, None)}
    if not a.fov_olc:
        print("Gürültü tabanı ölçülüyor: 1 sn sessiz olun...", flush=True)
        threading.Thread(target=ses_dongusu, args=(a, karar, kilit, durum), daemon=True).start()

    Gst.init(None)
    hat = Gst.parse_launch(boru_hatti(a.cihaz, W, H))
    isp_ayarla(hat, a.alt_cihaz)
    appsink = hat.get_by_name("cikis")
    hat.set_state(Gst.State.PLAYING)
    yayin = Yayin(a.yayin) if a.yayin else None
    if yayin:
        print(f"Canlı görüntü: http://192.168.7.2:{a.yayin}", flush=True)

    if a.fov_olc:
        try:
            fov_olc(a, d, gimbal, appsink, kare_al, W, H)
        finally:
            gimbal.kapat()
        temiz_cik(hat, Gst, d)

    bas = time.monotonic()
    n = 0
    fps, son_kare_t = 0.0, time.monotonic()
    izci = SablonIzci()
    maske = YanlisAlarmMaskesi()
    for parca in filter(None, a.yoksay.split(";")):
        maske.ekle(tuple(float(v) for v in parca.split(",")))
    if a.ogren_s > 0:
        print(f"İlk {a.ogren_s:.0f} sn drone'u görüntüye sokmayın: sabit yanlış alarmlar öğreniliyor...", flush=True)
    son_kutu, son_gercek_t = None, -1e9
    try:
        while a.sure <= 0 or time.monotonic() - bas < a.sure:
            bgr = kare_al(appsink, W, H)
            if bgr is None:
                print("\nKare gelmedi (1 sn). Kamera ayarlandı mı? setup_cameras.sh", flush=True)
                continue
            kutular, ms = d.calistir(bgr)
            n += 1
            simdi = time.monotonic()
            fps = 0.9 * fps + 0.1 / max(simdi - son_kare_t, 1e-3)
            son_kare_t = simdi
            # Küçük kutular (uzak/küçük yanlış alarmlar) hiç işlenmez
            if len(kutular) and a.min_alan > 0:
                alan = (kutular[:, 2] - kutular[:, 0]) * (kutular[:, 3] - kutular[:, 1])
                kutular = kutular[alan >= a.min_alan]
            # Sabit yanlış alarmlar: açılışta öğren, sonra o açılara düşen kutuları at
            if len(kutular):
                acilar = [kutu_acisi(k, gimbal.konum, yari_fov, W, H) for k in kutular]
                if simdi - bas < a.ogren_s:
                    for k, aci in zip(kutular, acilar):
                        if k[4] >= a.esik and not maske.maskeli_mi(aci):
                            maske.ekle(aci)
                            print(f"\n[{simdi - bas:6.1f} s] yanlış alarm öğrenildi: açı ({aci[0]:+.0f},{aci[1]:+.0f}) "
                                  f"skor {k[4]:.2f} (elle: --yoksay {aci[0]:.0f},{aci[1]:.0f})", flush=True)
                    kutular = kutular[:0]
                else:
                    kutular = kutular[[not maske.maskeli_mi(aci) for aci in acilar]]
            # Kutu seçimi: model (eşik + takipte yakın zayıf kutular), yoksa şablon izci (en fazla 1 sn)
            gri = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            takipte = simdi - son_gercek_t < IZCI_SURE_S
            secilen = kutu_sec(kutular, a.esik, son_kutu if takipte else None, en_buyuk=a.en_buyuk_kutu)
            kaynak = None
            if secilen is not None:
                izci.baslat(gri, secilen[:4])
                son_kutu, kaynak = tuple(secilen[:4]), f"DRONE {secilen[4]:.2f}"
                if secilen[4] >= a.esik:  # yalnızca eşiği geçen tespit takip süresini uzatır: zayıf
                    son_gercek_t = simdi  # kutular zincirleme parazite kilitlenmesin
            elif takipte:
                r = izci.guncelle(gri)
                if r is not None:
                    son_kutu, kaynak = r[0], f"izci {r[1]:.2f}"
                    secilen = np.array([*r[0], r[1]])
            tespit = None
            if kaynak is not None:
                x0, y0, x1, y1 = secilen[:4]
                tespit = (((x0 + x1) / 2 - W / 2) / (W / 2) * (-1 if a.kamera_ters_x else 1),
                          ((y0 + y1) / 2 - H / 2) / (H / 2) * (-1 if a.kamera_ters_y else 1))
            with kilit:
                onceki_ds = karar.durum
                hedef = karar.adim(time.monotonic(), tespit)
                ds = karar.durum
                seviye, aci, olas = durum["ses"]
                olaylar, karar.olaylar = karar.olaylar, []
            for o in olaylar:
                print(f"\n[{time.monotonic() - bas:6.1f} s] {o}", flush=True)
            if ds != onceki_ds:  # geçişler kalıcı satır olarak yazılsın (teşhis için)
                kutu = "" if tespit is None else f" (kutu x {tespit[0]:+.2f} y {tespit[1]:+.2f})"
                if ds == "SES":
                    kutu += f" (ses yönü {karar._ses_hedef_x:+.0f}°)"
                print(f"\n[{time.monotonic() - bas:6.1f} s] {onceki_ds} -> {ds}{kutu}", flush=True)
            p_us, t_us = gimbal.git(hedef)
            aci_y = "--" if aci is None else f"{aci:+.0f}"
            olas_y = "" if olas is None else f" drone-ses {olas:.2f}"
            ds_y = "BEKLE" if ds == "TARAMA" and not a.tarama else ds
            satir = (f"{ds_y:6s} | gimbal x {hedef[0]:+5.0f} y {hedef[1]:+4.0f} | ses {seviye:4.1f}x açı {aci_y}{olas_y}"
                     f" | {kaynak or 'görüntü yok'} | model {ms:4.1f} ms | {fps:4.1f} fps")
            sys.stdout.write("\r\033[K" + satir)
            sys.stdout.flush()
            if yayin:
                g = bgr.copy()
                if kaynak is not None:
                    renk = (0, 0, 255) if kaynak.startswith("DRONE") else (0, 255, 255)  # kırmızı model, sarı izci
                    x0, y0, x1, y1 = (int(v) for v in secilen[:4])
                    cv2.rectangle(g, (x0, y0), (x1, y1), renk, 2)
                    cv2.putText(g, kaynak, (x0, max(12, y0 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, renk, 1)
                cv2.drawMarker(g, (W // 2, H // 2), (0, 255, 255), cv2.MARKER_CROSS, 20, 1)
                cv2.putText(g, satir[:70], (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 0), 1)
                yayin.gonder(g)
    except KeyboardInterrupt:
        pass
    finally:
        durum["dur"] = True
        print("\nGimbal ortaya dönüyor...", flush=True)
        for nokta in yumusak_git(gimbal.konum, (0.0, 0.0), 2.0):
            gimbal.git(nokta)
            time.sleep(0.02)
        gimbal.kapat()
        print("PWM kapalı.", flush=True)
    temiz_cik(hat, Gst, d)


if __name__ == "__main__":
    main()
