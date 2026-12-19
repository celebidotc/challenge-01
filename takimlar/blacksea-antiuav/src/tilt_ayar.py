#!/usr/bin/env python3
"""Tilt (y ekseni) sıfır ayarı: canlı kamera + klavyeyle ince ayar (kartta, sudo ile).

Kamera görüntüsü tarayıcıda izlenir (http://192.168.7.2:PORT), ortasına artı işareti çizilir.
Terminalde:
    +   tilt yukarı (darbe küçülür)
    -   tilt aşağı  (darbe büyür)
    Ctrl+C  çık
Her tuşta yeni darbe (us) ve karşılık gelen y açısı yazılır. Çıkışta son değer yazdırılır; kamera
yatay hizadayken okunan değer, servo_pwm.py'deki TILT_MERKEZ_US için kullanılır.

Pan servosuna dokunulmaz. Tilt, servo_pwm.py'deki kalibre sınırların (1075-1850 us) dışına çıkmaz.
Çıkışta PWM açık bırakılır: servo son konumda durur (--birak ile serbest bırakılır).

Önce kamerayı bir kez ayarla:  sudo bash -c 'source /opt/edgeai-gst-apps/scripts/setup_cameras.sh'
Çalıştırma (kart, ~/kart):     sudo bash -c 'source /opt/t3-edgeai-env; python3 src/tilt_ayar.py'
"""
import argparse
import os
import select
import sys
import termios
import threading
import time
import tty

import cv2

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from canli import Yayin, boru_hatti, isp_ayarla, kare_al  # noqa: E402
from servo_pwm import (TILT_ASAGI_US, TILT_MERKEZ_US, TILT_PIN, TILT_YUKARI_US,  # noqa: E402
                       Y_SINIR, SysfsServo)


def tilt_us_den_y(us):
    """Darbe (us) -> y açısı (derece, + yukarı); servo_pwm.y_den_tilt_us'nin tersi."""
    if us <= TILT_MERKEZ_US:
        return (TILT_MERKEZ_US - us) / (TILT_MERKEZ_US - TILT_YUKARI_US) * Y_SINIR
    return -(us - TILT_MERKEZ_US) / (TILT_ASAGI_US - TILT_MERKEZ_US) * Y_SINIR


def arti_ciz(bgr, metin):
    h, w = bgr.shape[:2]
    cx, cy = w // 2, h // 2
    cv2.line(bgr, (0, cy), (w - 1, cy), (0, 255, 255), 1)           # yatay orta çizgi
    cv2.line(bgr, (cx, 0), (cx, h - 1), (0, 255, 255), 1)           # dikey orta çizgi
    cv2.circle(bgr, (cx, cy), 12, (0, 0, 255), 1)
    cv2.putText(bgr, metin, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 255, 0), 1)
    return bgr


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baslangic", type=float, default=TILT_MERKEZ_US, help="başlangıç tilt darbesi (us)")
    p.add_argument("--adim", type=float, default=5.0, help="her tuşta darbe değişimi (us); 5 us ≈ 0,5 derece")
    p.add_argument("--yayin", type=int, default=8080, help="canlı görüntü HTTP portu")
    p.add_argument("--cihaz", default="/dev/video-imx219-cam0")
    p.add_argument("--alt-cihaz", default="/dev/v4l-imx219-subdev0")
    p.add_argument("--genislik", type=int, default=640)
    p.add_argument("--yukseklik", type=int, default=360)
    p.add_argument("--birak", action="store_true", help="çıkışta PWM'i kapat (servo serbest kalır)")
    a = p.parse_args()

    if not sys.stdin.isatty():
        sys.exit("HATA: tuşları okumak için betik bir terminalde (ssh oturumunda) çalıştırılmalı.")

    servo = SysfsServo(TILT_PIN)
    us = servo.darbe_yaz_us(a.baslangic)

    Gst.init(None)
    hat = Gst.parse_launch(boru_hatti(a.cihaz, a.genislik, a.yukseklik))
    isp_ayarla(hat, a.alt_cihaz)
    appsink = hat.get_by_name("cikis")
    hat.set_state(Gst.State.PLAYING)
    yayin = Yayin(a.yayin)

    print(f"Canlı görüntü: http://192.168.7.2:{a.yayin}", flush=True)
    print("Tuşlar: + yukarı, - aşağı, Ctrl+C çık. (Enter gerekmez.)", flush=True)

    def durum():
        return f"tilt {us:.0f} us  (y = {tilt_us_den_y(us):+.1f} derece)"

    sys.stdout.write(f"\r\033[K{durum()}")
    sys.stdout.flush()
    eski_ayar = termios.tcgetattr(sys.stdin)
    try:
        tty.setcbreak(sys.stdin.fileno())        # tuşlar Enter beklemeden gelir; Ctrl+C çalışmaya devam eder
        while True:
            while select.select([sys.stdin], [], [], 0)[0]:
                tus = sys.stdin.read(1)
                if tus in "+=":                  # '=' : ABD klavyesinde Shift'siz '+' tuşu
                    yeni = us - a.adim
                elif tus in "-_":
                    yeni = us + a.adim
                else:
                    continue
                onceki = us
                us = servo.darbe_yaz_us(yeni)    # kalibre sınıra kırpılır
                ek = "  [SINIR]" if us == onceki else ""
                sys.stdout.write(f"\r\033[K{durum()}{ek}")
                sys.stdout.flush()
            bgr = kare_al(appsink, a.genislik, a.yukseklik)
            if bgr is None:
                sys.stdout.write("\r\033[KKare gelmedi (1 sn). Kamera ayarlandı mı? setup_cameras.sh")
                sys.stdout.flush()
                continue
            yayin.gonder(arti_ciz(bgr, durum()))
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, eski_ayar)

    print(f"\n\nSon tilt değeri: {us:.0f} us (y = {tilt_us_den_y(us):+.1f} derece)", flush=True)
    if a.birak:
        servo.kapat()
        print("PWM kapatıldı, servo serbest.", flush=True)
    else:
        print("PWM açık bırakıldı, servo bu konumda duruyor.", flush=True)
    # tiovx elemanları kapanışta takılabiliyor (canli.py ile aynı): en fazla 3 sn bekle, sonra çık.
    threading.Thread(target=lambda: hat.set_state(Gst.State.NULL), daemon=True).start()
    time.sleep(3)
    os._exit(0)


if __name__ == "__main__":
    main()
