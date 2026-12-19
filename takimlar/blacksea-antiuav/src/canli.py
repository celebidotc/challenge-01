#!/usr/bin/env python3
"""IMX219 kamerasından canlı drone tespiti (kartta, sudo ile).

Görüntü yolu tamamen donanımda: kamera (CSI) -> ISP (tiovxisp, Bayer -> NV12) -> donanım ölçekleyici
(tiovxmultiscaler, 1920x1080 -> 640x360) -> tiovxdlcolorconvert (NV12 -> RGB, TI'nin kendi demosundaki dönüştürücü) -> appsink. CPU'da yalnızca
küçük renk dönüşümü ve son işleme kalır; model C7x'te çalışır. (Renk sırası TI demosuyla aynı sahnede yan yana
karşılaştırılarak doğrulandı; ayrıntı kare_al() içinde.)

--yayin PORT verilirse kutular çizilmiş canlı görüntü bilgisayardan tarayıcıyla izlenebilir:
http://192.168.7.2:PORT  (MJPEG akışı, ek program gerekmez).

Her karede terminale tek satır yazar (FPS, model süresi, en iyi tespit). --kayit verilirse
tespit olan kareler kutular çizilerek o klasöre kaydedilir; ayrıca her saniye son kare
canli_son.jpg olarak yazılır.

Önce kamerayı bir kez ayarla:  sudo bash -c 'source /opt/edgeai-gst-apps/scripts/setup_cameras.sh'
Çalıştırma (kart, ~/kart):     sudo bash -c 'source /opt/t3-edgeai-env; python3 src/canli.py --sure 60'
"""
import argparse
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dedektor import Dedektor  # noqa: E402

# ISP ayar dosyaları: TI edgeai-gst-apps (app_edgeai.py) ile aynı.
DCC = "/opt/imaging/imx219/linear"


def boru_hatti(cihaz, w, h):
    # TI edgeai-gst-apps (gst_wrapper.py) ile aynı hat. tiovxisp'in sink_0:: ayarları (2A dosyası, alt cihaz)
    # burada DEĞİL, hat kurulduktan sonra isp_ayarla() ile verilir: istek pad'i bağlanmadan önce bu ayarlar
    # sessizce yok sayılıyor ve otomatik beyaz dengesi / pozlama (2A) çalışmıyor -> soluk, yeşil görüntü.
    return (
        f"v4l2src device={cihaz} io-mode=5 ! queue leaky=2 ! "
        f"video/x-bayer,width=1920,height=1080,format=rggb ! "
        f"tiovxisp name=isp sensor-name=SENSOR_SONY_IMX219_RPI dcc-isp-file={DCC}/dcc_viss.bin format-msb=7 ! "
        f"video/x-raw,format=NV12 ! tiovxmultiscaler ! video/x-raw,format=NV12,width={w},height={h} ! "
        f"tiovxdlcolorconvert ! video/x-raw,format=RGB ! "
        f"appsink name=cikis max-buffers=1 drop=true sync=false"
    )


def isp_ayarla(hat, alt_cihaz):
    isp = hat.get_by_name("isp")
    Gst.ChildProxy.set_property(isp, "sink_0::dcc-2a-file", f"{DCC}/dcc_2a.bin")
    Gst.ChildProxy.set_property(isp, "sink_0::device", alt_cihaz)


def kare_al(appsink, w, h):
    ornek = appsink.emit("try-pull-sample", Gst.SECOND)
    if ornek is None:
        return None
    tampon = ornek.get_buffer()
    ok, harita = tampon.map(Gst.MapFlags.READ)
    if not ok:
        return None
    try:
        # BGR, 640x360. Satır sonu hizalama (stride) olabilir: satır uzunluğunu tampon boyundan bul.
        veri = np.frombuffer(harita.data, np.uint8)
        satir = len(veri) // h
        # Not: tiovxdlcolorconvert "RGB" çıkışı bu SDK'da bellekte B,G,R sırasıyla geliyor; TI demosuyla aynı
        # sahnede yan yana karşılaştırarak doğrulandı (RGB2BGR uygulandığında sarı kutu camgöbeği çıkıyordu).
        # Bu yüzden tampon doğrudan BGR (cv2/model sırası) olarak kullanılıyor.
        return veri[: satir * h].reshape(h, satir)[:, : w * 3].reshape(h, w, 3).copy()
    finally:
        tampon.unmap(harita)


def ciz(bgr, kutular):
    for x0, y0, x1, y1, s in kutular:
        cv2.rectangle(bgr, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 255), 2)
        cv2.putText(bgr, f"drone {s:.2f}", (int(x0), max(12, int(y0) - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
    return bgr


class Yayin:
    """Son kareyi MJPEG olarak tarayıcıya veren küçük HTTP sunucusu."""

    def __init__(self, port):
        self.jpg = None
        self.kosul = threading.Condition()
        yayin = self

        class Isleyici(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path != "/":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=kare")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                try:
                    while True:
                        with yayin.kosul:
                            yayin.kosul.wait(timeout=2)
                            jpg = yayin.jpg
                        if jpg is None:
                            continue
                        self.wfile.write(b"--kare\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                         + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.sunucu = ThreadingHTTPServer(("0.0.0.0", port), Isleyici)
        self.sunucu.daemon_threads = True
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()

    def gonder(self, bgr):
        ok, b = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            with self.kosul:
                self.jpg = b.tobytes()
                self.kosul.notify_all()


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
    p.add_argument("--yayin", type=int, default=0, help="canlı görüntüyü bu HTTP portundan yayınla (ör. 8080)")
    a = p.parse_args()

    d = Dedektor(a.model, kip="c7x", skor_esigi=a.esik)
    Gst.init(None)
    hat = Gst.parse_launch(boru_hatti(a.cihaz, a.genislik, a.yukseklik))
    isp_ayarla(hat, a.alt_cihaz)
    appsink = hat.get_by_name("cikis")
    hat.set_state(Gst.State.PLAYING)
    if a.kayit:
        os.makedirs(a.kayit, exist_ok=True)
    yayin = Yayin(a.yayin) if a.yayin else None
    if yayin:
        print(f"Canlı görüntü: http://192.168.7.2:{a.yayin}", flush=True)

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
            if yayin:
                g = ciz(bgr.copy(), kutular)
                cv2.putText(g, f"{fps:.1f} FPS  model {ms:.1f} ms", (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1)
                yayin.gonder(g)
            if len(kutular) and a.kayit:
                cv2.imwrite(os.path.join(a.kayit, f"tespit_{n:05d}.jpg"), ciz(bgr.copy(), kutular))
            if time.time() - son_yaz > 1:
                cv2.imwrite("canli_son.jpg", ciz(bgr, kutular))
                son_yaz = time.time()
    except KeyboardInterrupt:
        pass
    gecen = time.time() - bas
    if n:
        print(f"\n\n{n} kare, {gecen:.1f} sn, ortalama {n / gecen:.1f} FPS (uçtan uca), "
              f"model ort. {np.mean(sureler):.1f} ms, tespit olan kare: {n_tespit}", flush=True)
    # tiovx elemanları kapanışta (NULL durumuna geçerken) takılabiliyor: kapanışı en fazla 3 sn bekle,
    # sonra süreci doğrudan bitir (tüm çıktılar yazıldı).
    threading.Thread(target=lambda: hat.set_state(Gst.State.NULL), daemon=True).start()
    time.sleep(3)
    os._exit(0)


if __name__ == "__main__":
    main()
