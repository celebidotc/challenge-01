#!/usr/bin/env python3
"""Canlı ses yönü --> pan servosu.

İki INMP441 mikrofondan ``arecord`` ile stereo ses okur, her blokta GCC-PHAT ile sesin
yönünü bulur ve pan servosunu (HAT pin 33) o yöne çevirir. Sessizlikte servo yerinde kalır.

Drone sesi modeli (``model/drone_ses/ses_dedektor.onnx``, ARM CPU'da onnxruntime) varsayılan olarak
açıktır: son 1 saniyede drone olasılığı ``--ses-esik`` (0,5) altındaysa servo dönmez. Böylece
konuşma, kapı sesi gibi drone olmayan seslere dönülmez. Model yüklenemezse uyarı yazılır ve
yalnızca ses yönüyle çalışılır. Kapatmak için ``--ses-model-yok``.

Kartta örnek kullanım (repo kökünden):

    # 1) Servo olmadan, yalnızca açıları ekrana yaz
    python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --kuru

    # 2) Servoyla (sysfs PWM root ister)
    sudo python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py

    # 3) Kanal kazancını ölç: telefonu iki mikrofonun tam ortasının önüne koyup ses çalın
    python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --kazanc-olc 5

    # 4) Kayıtlı bir stereo WAV'ı (arecord -f S32_LE -c 2 -r 44100) servo olmadan oynat
    python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --wav kayit.wav --kuru

Başlangıçta ilk ``--sessizlik-s`` saniye gürültü tabanı ölçülür; bu sürede ortam sessiz
olmalıdır. Ctrl+C ile çıkılır; PWM kapatılır.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import wave
from typing import Iterator, Optional

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ses_yon import (AciYumusatici, PanServoEsleme, SesYonAyar,  # noqa: E402
                     SesYonKestirici, kazanc_olc, s32_to_float)
from servo_pwm import PAN_PIN, servo_ac  # noqa: E402
from ses_model import VARSAYILAN_MODEL, SesDedektor  # noqa: E402


def arecord_bloklari(cihaz: str, fs: int, blok: int) -> Iterator[np.ndarray]:
    komut = ["arecord", "-D", cihaz, "-c", "2", "-f", "S32_LE", "-r", str(fs),
             "-t", "raw", "-q"]
    surec = subprocess.Popen(komut, stdout=subprocess.PIPE)
    bayt = blok * 2 * 4
    try:
        while True:
            ham = surec.stdout.read(bayt)
            if not ham or len(ham) < bayt:
                hata = surec.poll()
                raise RuntimeError(f"arecord durdu (çıkış kodu {hata}); cihaz: {cihaz}")
            yield s32_to_float(ham)
    finally:
        surec.terminate()
        try:
            surec.wait(timeout=2)
        except subprocess.TimeoutExpired:
            surec.kill()


def wav_bloklari(yol: str, blok: int, gercek_zaman: bool) -> Iterator[np.ndarray]:
    with wave.open(yol, "rb") as w:
        if w.getnchannels() != 2:
            raise ValueError("WAV stereo olmalı")
        genislik = w.getsampwidth()
        fs = w.getframerate()
        while True:
            ham = w.readframes(blok)
            if len(ham) < blok * 2 * genislik:
                return
            if genislik == 4:
                x = s32_to_float(ham)
            elif genislik == 2:
                x = (np.frombuffer(ham, "<i2").astype(np.float32) / 32768.0).reshape(-1, 2)
            else:
                raise ValueError(f"desteklenmeyen örnek genişliği: {genislik} bayt")
            if gercek_zaman:
                time.sleep(blok / fs)
            yield x


def arguman_ayristir(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cihaz", default="hw:0,0", help="ALSA cihazı (varsayılan hw:0,0)")
    p.add_argument("--wav", help="Mikrofon yerine bu stereo WAV dosyasını oku")
    p.add_argument("--fs", type=int, default=44100)
    p.add_argument("--blok", type=int, default=4096, help="Blok uzunluğu, örnek (4096 ≈ 93 ms)")
    p.add_argument("--mik-arasi-cm", type=float, default=21.0, help="İki mikrofonun ses delikleri arası (final düzenekte 21 cm ölçüldü)")
    p.add_argument("--kazanc1", type=float, default=1.0, help="Kanal 1 kazancı (kanal 0 = 1.0)")
    p.add_argument("--takas-yok", action="store_true",
                   help="Kanal takasını kapat (kanal 0 fiziksel olarak SOLDAYSA)")
    p.add_argument("--esik", type=float, default=2.5, help="Sessizlik eşiği: gürültü tabanının katı")
    p.add_argument("--min-guven", type=float, default=0.08)
    p.add_argument("--sessizlik-s", type=float, default=1.0,
                   help="Başlangıçta gürültü tabanının ölçüleceği süre (0: ölçme)")
    p.add_argument("--taban", type=float, help="Gürültü tabanını elle ver (RMS, tam ölçek=1)")
    p.add_argument("--pan-pin", type=int, default=PAN_PIN, help="Pan (sağ/sol) servosu pini")
    p.add_argument("--tilt-pin", type=int,
                   help="Tilt servosu pini (takılıysa 32); verilmezse tilt sürülmez. "
                        "Tilt darbesi 1075-1850 us'ye kırpılır")
    p.add_argument("--tilt-aci", type=float, default=90.0, help="Tilt servosunun sabit açısı")
    p.add_argument("--mod", choices=("mutlak", "goreli"), default="mutlak",
                   help="mutlak: mikrofonlar sabit; goreli: mikrofonlar kamerayla döner")
    p.add_argument("--ters", action="store_true", help="Servo ters yöne dönüyorsa")
    p.add_argument("--merkez", type=float, default=90.0)
    p.add_argument("--min-aci", type=float, default=10.0)
    p.add_argument("--maks-aci", type=float, default=170.0)
    p.add_argument("--maks-adim", type=float, default=12.0,
                   help="Bir blokta (~93 ms) pan'ın en fazla dönebileceği derece (servoyu sarsmaz)")
    p.add_argument("--kuru", action="store_true", help="Servo sürme, yalnızca yazdır")
    p.add_argument("--kazanc-olc", type=float, metavar="SANIYE",
                   help="Kanal kazancını ölç ve çık (ses kaynağı ortada olmalı)")
    p.add_argument("--csv", help="Her bloğun sonucunu bu CSV dosyasına yaz")
    p.add_argument("--sessiz-cikti", action="store_true", help="Sessiz blokları yazdırma")
    p.add_argument("--ses-model", default=VARSAYILAN_MODEL, help="Drone sesi modeli (ONNX)")
    p.add_argument("--ses-model-yok", action="store_true",
                   help="Drone sesi modelini kullanma; her sese dön (yalnızca ses yönü)")
    p.add_argument("--ses-esik", type=float, default=0.5,
                   help="Drone olasılığı bu değerin altındaysa servo dönmez")
    p.add_argument("--ses-aralik", type=float, default=0.5,
                   help="Ses modelinin kaç saniyede bir çalışacağı (son 1 sn'ye bakar)")
    return p.parse_args(argv)


def calistir(args: argparse.Namespace, bloklar: Optional[Iterator[np.ndarray]] = None,
             pan=None, tilt=None, ses_dedektor=None) -> int:
    if bloklar is None:
        bloklar = (wav_bloklari(args.wav, args.blok, gercek_zaman=False) if args.wav
                   else arecord_bloklari(args.cihaz, args.fs, args.blok))
    blok_s = args.blok / args.fs

    if args.kazanc_olc:
        n = max(1, int(args.kazanc_olc / blok_s))
        toplanan = [next(bloklar) for _ in range(n)]
        k0, k1 = kazanc_olc(toplanan)
        print(f"Önerilen kazanç: --kazanc1 {k1:.2f}  (kanal 1 seviyesi kanal 0'ın %{100 / k1:.0f}'i)")
        return 0

    ayar = SesYonAyar(fs=args.fs, mik_arasi_m=args.mik_arasi_cm / 100.0,
                      kanal_takas=not args.takas_yok, kazanclar=(1.0, args.kazanc1),
                      esik_orani=args.esik, min_guven=args.min_guven,
                      baslangic_taban=args.taban)
    kestirici = SesYonKestirici(ayar)
    yumusatici = AciYumusatici()
    esleme = PanServoEsleme(merkez=args.merkez, yon=-1.0 if args.ters else 1.0,
                            min_aci=args.min_aci, maks_aci=args.maks_aci, mod=args.mod)

    if ses_dedektor is None and not args.ses_model_yok:
        try:
            ses_dedektor = SesDedektor(args.ses_model, fs=args.fs, esik=args.ses_esik,
                                       aralik_s=args.ses_aralik)
            print(f"Ses modeli: {args.ses_model} (eşik {args.ses_esik})")
        except Exception as e:  # onnxruntime ya da model dosyası yoksa
            print(f"UYARI: ses modeli yüklenemedi ({e}); yalnızca ses yönüyle çalışılıyor",
                  file=sys.stderr)

    if pan is None:
        pan = servo_ac(args.pan_pin, args.kuru, "pan")
    if tilt is None and args.tilt_pin is not None:
        tilt = servo_ac(args.tilt_pin, args.kuru, "tilt")

    csv = open(args.csv, "w") if args.csv else None
    if csv:
        csv.write("zaman_s,rms,taban,sesli,guven,aci,yumusak,drone_olas,servo\n")

    try:
        pan.aci_yaz(args.merkez)
        esleme.son_komut = args.merkez
        if tilt is not None:
            tilt.aci_yaz(args.tilt_aci)

        if args.taban is None and args.sessizlik_s > 0:
            n = max(1, int(args.sessizlik_s / blok_s))
            taban = kestirici.sessizlik_kalibre([next(bloklar) for _ in range(n)])
            print(f"Gürültü tabanı: {taban:.6f} RMS (eşik {args.esik:.1f}x = {taban * args.esik:.6f})")

        t = 0.0
        for blok in bloklar:
            s = kestirici.isle(blok)
            yumusak = yumusatici.guncelle(s.aci)
            onceki = esleme.son_komut
            olas = ses_dedektor.ekle(blok) if ses_dedektor is not None else None
            izin = ses_dedektor is None or ses_dedektor.drone_var
            komut = esleme.komut(yumusak) if (s.aci is not None and izin) else None
            if komut is not None:
                # hız sınırı: tek blokta en fazla --maks-adim derece; kalanı sonraki bloklarda
                komut = onceki + max(-args.maks_adim, min(args.maks_adim, komut - onceki))
                esleme.son_komut = komut
                pan.aci_yaz(komut)
            if csv:
                csv.write(f"{t:.3f},{s.rms:.6f},{s.taban:.6f},{int(s.sesli)},{s.guven:.3f},"
                          f"{'' if s.aci is None else f'{s.aci:.1f}'},"
                          f"{'' if yumusak is None else f'{yumusak:.1f}'},"
                          f"{'' if olas is None else f'{olas:.3f}'},{esleme.son_komut:.1f}\n")
            if s.sesli or not args.sessiz_cikti:
                oran = s.rms / max(s.taban, 1e-12)
                aci_yazi = "   --  " if s.aci is None else f"{s.aci:+6.1f}°"
                yum_yazi = "   --  " if yumusak is None else f"{yumusak:+6.1f}°"
                drone_yazi = "" if ses_dedektor is None else (
                    "  drone  -- " if olas is None else f"  drone {olas:.2f}")
                print(f"{t:7.2f}s  seviye {oran:5.1f}x  güven {s.guven:.2f}  açı {aci_yazi}  "
                      f"yumuşak {yum_yazi}{drone_yazi}  servo {esleme.son_komut:5.1f}°"
                      f"{'  <-' if komut is not None else ''}", flush=True)
            t += blok_s
    except KeyboardInterrupt:
        pass
    finally:
        if csv:
            csv.close()
        if not args.kuru and esleme.son_komut is not None:
            # Çıkışta yavaşça ortaya park: sonraki açılışta servo ortaya fırlamaz.
            simdi = esleme.son_komut
            while abs(simdi - args.merkez) > 0.5:
                simdi += max(-1.0, min(1.0, args.merkez - simdi))
                pan.aci_yaz(simdi)
                time.sleep(0.02)
            pan.aci_yaz(args.merkez)
        pan.kapat()
        if tilt is not None:
            tilt.kapat()
    return 0


if __name__ == "__main__":
    sys.exit(calistir(arguman_ayristir()))
