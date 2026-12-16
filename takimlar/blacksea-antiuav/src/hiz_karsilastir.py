#!/usr/bin/env python3
"""Aynı drone dedektörünü C7x hızlandırıcısında ve yalnızca ARM CPU'da çalıştırıp FPS / gecikme tablosu üretir.

Ölçülen süreler:
  - model: yalnızca onnxruntime oturum çağrısı (çıkarım)
  - uctan_uca: görüntü ön işleme + çıkarım + son işleme (dosya okuma hariç)

Kullanım (kartta, edgeai ortamı açıkken):
  python3 hiz_karsilastir.py --test-seti ../test-seti --n-c7x 200 --n-cpu 30 --cikti ../docs/hiz_tablosu.md
"""
import argparse
import glob
import json
import os
import platform
import sys
import time

import numpy as np

BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BURASI)


def olc(kip, model, goruntuler, n, isinma=5):
    from dedektor import Dedektor
    d = Dedektor(model, kip=kip, skor_esigi=0.3)
    for _ in range(isinma):
        d.calistir(goruntuler[0])
    model_ms, uc_ms = [], []
    for i in range(n):
        img = goruntuler[i % len(goruntuler)]
        t0 = time.perf_counter()
        _, ms = d.calistir(img)
        uc_ms.append((time.perf_counter() - t0) * 1000.0)
        model_ms.append(ms)
    m, u = np.array(model_ms), np.array(uc_ms)
    return dict(kip=kip, n=n, saglayicilar=d.oturum.get_providers(),
                model_ort_ms=float(m.mean()), model_p95_ms=float(np.percentile(m, 95)),
                uctan_uca_ort_ms=float(u.mean()), uctan_uca_p95_ms=float(np.percentile(u, 95)),
                model_fps=float(1000 / m.mean()), uctan_uca_fps=float(1000 / u.mean()))


def main():
    import cv2
    p = argparse.ArgumentParser()
    p.add_argument("--test-seti", default=os.path.join(BURASI, "..", "test-seti"))
    p.add_argument("--model", default=os.path.join(BURASI, "..", "model", "drone_dedektor"))
    p.add_argument("--n-c7x", type=int, default=200)
    p.add_argument("--n-cpu", type=int, default=30)
    p.add_argument("--cikti", default=None, help="Markdown tablo dosyası (yanına .json da yazılır)")
    a = p.parse_args()

    yollar = sorted(glob.glob(os.path.join(a.test_seti, "goruntuler", "*.jpg")))[:max(a.n_c7x, a.n_cpu)]
    goruntuler = [cv2.imread(y) for y in yollar]
    sonuclar = []
    for kip, n in (("c7x", a.n_c7x), ("cpu", a.n_cpu)):
        print(f"ölçülüyor: {kip} ({n} kare)...", flush=True)
        sonuclar.append(olc(kip, a.model, goruntuler, n))
        print(json.dumps(sonuclar[-1], indent=1), flush=True)

    c7x, cpu = sonuclar
    satirlar = [
        "| Çalıştığı yer | Model gecikmesi ort. (ms) | p95 (ms) | Model FPS | Uçtan uca ort. (ms) | Uçtan uca FPS | Ölçülen kare |",
        "|---|---|---|---|---|---|---|",
    ]
    for s, ad in ((c7x, "C7x/MMA hızlandırıcı (TIDL)"), (cpu, "Yalnızca ARM Cortex-A53 CPU")):
        satirlar.append(f"| {ad} | {s['model_ort_ms']:.1f} | {s['model_p95_ms']:.1f} | {s['model_fps']:.1f} | "
                        f"{s['uctan_uca_ort_ms']:.1f} | {s['uctan_uca_fps']:.1f} | {s['n']} |")
    satirlar.append("")
    satirlar.append(f"Hızlanma (model): **{cpu['model_ort_ms'] / c7x['model_ort_ms']:.1f}x**. "
                    f"Model: yolox_tiny_lite 640x640, 8-bit TIDL. Ölçüm: {platform.node()}, {time.strftime('%Y-%m-%d %H:%M')}.")
    tablo = "\n".join(satirlar)
    print("\n" + tablo)
    if a.cikti:
        os.makedirs(os.path.dirname(os.path.abspath(a.cikti)), exist_ok=True)
        with open(a.cikti, "w") as f:
            f.write(tablo + "\n")
        with open(os.path.splitext(a.cikti)[0] + ".json", "w") as f:
            json.dump(sonuclar, f, indent=2)


if __name__ == "__main__":
    main()
