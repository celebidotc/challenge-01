#!/usr/bin/env python3
"""ModelMaker eğitimini canlı izler: yüzde çubuğu, epoch, kalan süre, kayıp ve son doğrulama mAP'i.

Eğitim arka planda (nohup) çalışırken bu betik sadece günlük dosyalarını okur; Ctrl+C ile
kapatmak eğitimi DURDURMAZ.

Kullanım:
  python3 egitim_izle.py --proje ~/edgeai-tensorlab/edgeai-modelmaker/data/projects/dut_drone_takip \
      --gunluk ~/drone/egitim2.log --epoch 40
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import time

TRAIN = re.compile(r"Epoch\(train\)\s+\[(\d+)\]\[\s*(\d+)/(\d+)\].*?eta: ((?:\d+ days?, )?[0-9:]+).*?\bloss: ([0-9.]+)")
VAL = re.compile(r"bbox_mAP: ([0-9.]+).*?bbox_mAP_50: ([0-9.]+)")


def son_satirlar(yol, bayt=400_000):
    try:
        with open(yol, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - bayt))
            return f.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []


def egitim_gunlugu(proje):
    adaylar = glob.glob(os.path.join(proje, "run", "**", "training", "**", "*.log"), recursive=True)
    return max(adaylar, key=os.path.getmtime) if adaylar else None


def calisiyor():
    return subprocess.run(["pgrep", "-f", "run_modelmaker|edgeai_modelmaker|tools/train.py"],
                          capture_output=True).returncode == 0


def cubuk(oran, genislik=30):
    dolu = int(round(oran * genislik))
    return "[" + "#" * dolu + "-" * (genislik - dolu) + "]"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--proje", required=True)
    p.add_argument("--gunluk", required=True, help="nohup çıktısı (ör. ~/drone/egitim2.log)")
    p.add_argument("--epoch", type=int, default=40)
    p.add_argument("--aralik", type=float, default=10)
    a = p.parse_args()
    baslangic = time.time()
    son_val = None
    print("Eğitim izleniyor (Ctrl+C sadece bu ekranı kapatır, eğitim devam eder).\n")
    while True:
        egt = egitim_gunlugu(a.proje)
        satirlar = (son_satirlar(egt) if egt else []) + son_satirlar(a.gunluk)
        tr = None
        for s in satirlar:
            m = TRAIN.search(s)
            if m:
                tr = m
            v = VAL.search(s)
            if v:
                son_val = (float(v[2]), float(v[1]))
        gecen = time.strftime("%H:%M:%S", time.gmtime(time.time() - baslangic))
        if tr:
            e, i, n = int(tr[1]), int(tr[2]), int(tr[3])
            oran = min(1.0, ((e - 1) * n + i) / (a.epoch * n))
            durum = f"{cubuk(oran)} %{oran * 100:5.1f}  epoch {e}/{a.epoch}  kalan {tr[4]}  kayıp {float(tr[5]):.3f}"
            if son_val:
                durum += f"  val mAP50 {son_val[0]:.3f}"
            if oran >= 1.0:
                durum = "Eğitim bitti, ONNX'e çevirme ve TIDL derleme sürüyor...  " + (f"val mAP50 {son_val[0]:.3f}" if son_val else "")
        else:
            son = next((s.strip() for s in reversed(son_satirlar(a.gunluk)) if s.strip()), "(günlük henüz boş)")
            durum = "Hazırlanıyor: " + son[:90]
        sys.stdout.write("\r\033[K" + durum + f"  ({gecen})")
        sys.stdout.flush()
        if not calisiyor() and time.time() - baslangic > 60:
            print("\n\nEğitim süreci artık çalışmıyor. Son satırlar:")
            for s in son_satirlar(a.gunluk)[-8:]:
                print("  " + s[:160])
            return
        time.sleep(a.aralik)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nİzleme kapatıldı. Eğitim arka planda sürüyor; tekrar izlemek için aynı komutu çalıştır.")
