#!/usr/bin/env python3
"""IMX219 kamerasından canlı drone tespiti (kartta, sudo ile).

Görüntü yolu tamamen donanımda: kamera (CSI) -> ISP (tiovxisp, Bayer -> NV12) -> donanım ölçekleyici
(tiovxmultiscaler, 1920x1080 -> 640x360) -> appsink. CPU'da yalnızca küçük NV12 -> BGR dönüşümü ve
son işleme kalır; model C7x'te çalışır.

Her karede terminale tek satır yazar (FPS, model süresi, en iyi tespit). --kayit verilirse
tespit olan kareler kutular çizilerek o klasöre kaydedilir; ayrıca her saniye son kare
canli_son.jpg olarak yazılır.

Önce kamerayı bir kez ayarla:  sudo bash -c 'source /opt/edgeai-gst-apps/scripts/setup_cameras.sh'
Çalıştırma (kart, ~/kart):     sudo bash -c 'source /opt/t3-edgeai-env; python3 src/canli.py --sure 60'
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dedektor import Dedektor  # noqa: E402

DCC = "/opt/imaging/imx219/linear"


def boru_hatti(cihaz, alt_cihaz, w, h):
    return (
        f"v4l2src device={cihaz} io-mode=dmabuf-import ! "
        f"video/x-bayer,width=1920,height=1080,framerate=30/1,format=rggb ! "
        f"tiovxisp sink_0::device={alt_cihaz} sensor-name=SENSOR_SONY_IMX219_RPI "
        f"dcc-isp-file={DCC}/dcc_viss_1920x1080.bin sink_0::dcc-2a-file={DCC}/dcc_2a_1920x1080.bin format-msb=7 ! "
        f"video/x-raw,format=NV12 ! tiovxmultiscaler ! video/x-raw,format=NV12,width={w},height={h} ! "
        f"appsink name=cikis max-buffers=1 drop=true sync=false"
    )


def kare_al(appsink, w, h):
    ornek = appsink.emit("try-pull-sample", Gst.SECOND)
    if ornek is None:
        return None
    tampon = ornek.get_buffer()
    ok, harita = tampon.map(Gst.MapFlags.READ)
    if not ok:
        return None
    try:
        veri = np.frombuffer(harita.data, np.uint8)
        satir = len(veri) // (h * 3 // 2)  # donanım satır hizalaması (stride) olabilir
        yuv = veri[: satir * h * 3 // 2].reshape(h * 3 // 2, satir)[:, :w]
        return cv2.cvtColor(np.ascontiguousarray(yuv), cv2.COLOR_YUV2BGR_NV12)
    finally:
        tampon.unmap(harita)


def ciz(bgr, kutular):
    for x0, y0, x1, y1, s in kutular:
        cv2.rectangle(bgr, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 255), 2)
        cv2.putText(bgr, f"drone {s:.2f}", (int(x0), max(12, int(y0) - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
    return bgr


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=os.path.join(os.path.dirname(__file__), "..", "model", "drone_dedektor"))
    p.add_argument("--esik", type=float, default=0.3)
    p.add_argument("--cihaz", default="/dev/video-imx219-cam0")
    p.add_argument("--alt-cihaz", default="/dev/v4l-imx219-subdev0")
    p.add_argument("--genislik", type=int, default=640)
    p.add_argument("--yukseklik", type=int, default=360)
    p.add_argument("--sure", type=float, default=60, help="saniye (0 = Ctrl+C'ye kadar)")
    p.add_argument("--kayit", default=None, help="tespit olan kareleri bu klasöre kaydet")
    a = p.parse_args()

    d = Dedektor(a.model, kip="c7x", skor_esigi=a.esik)
    Gst.init(None)
    hat = Gst.parse_launch(boru_hatti(a.cihaz, a.alt_cihaz, a.genislik, a.yukseklik))
    appsink = hat.get_by_name("cikis")
    hat.set_state(Gst.State.PLAYING)
    if a.kayit:
        os.makedirs(a.kayit, exist_ok=True)

    print("Canlı tespit başladı (Ctrl+C ile dur).", flush=True)
    bas = son_yaz = time.time()
    n = n_tespit = 0
    sureler = []
    try:
        while a.sure <= 0 or time.time() - bas < a.sure:
            bgr = kare_al(appsink, a.genislik, a.yukseklik)
            if bgr is None:
                print("\nKare gelmedi (1 sn). Kamera ayarlandı mı? setup_cameras.sh", flush=True)
                continue
            kutular, ms = d.calistir(bgr)
            n += 1
            sureler.append(ms)
            fps = n / max(time.time() - bas, 1e-6)
            if len(kutular):
                n_tespit += 1
                x0, y0, x1, y1, s = kutular[0]
                durum = f"DRONE skor {s:.2f} merkez ({(x0 + x1) / 2:.0f},{(y0 + y1) / 2:.0f}) boyut {x1 - x0:.0f}x{y1 - y0:.0f}"
            else:
                durum = "drone yok"
            sys.stdout.write(f"\r\033[Kkare {n:5d} | {fps:4.1f} FPS | model {ms:4.1f} ms | {durum}")
            sys.stdout.flush()
            if len(kutular) and a.kayit:
                cv2.imwrite(os.path.join(a.kayit, f"tespit_{n:05d}.jpg"), ciz(bgr.copy(), kutular))
            if time.time() - son_yaz > 1:
                cv2.imwrite("canli_son.jpg", ciz(bgr, kutular))
                son_yaz = time.time()
    except KeyboardInterrupt:
        pass
    finally:
        hat.set_state(Gst.State.NULL)
    gecen = time.time() - bas
    if n:
        print(f"\n\n{n} kare, {gecen:.1f} sn, ortalama {n / gecen:.1f} FPS (uçtan uca), "
              f"model ort. {np.mean(sureler):.1f} ms, tespit olan kare: {n_tespit}")


if __name__ == "__main__":
    main()
