#!/usr/bin/env python3
"""test-seti/ üzerinde drone tespiti başarımını ölçüp sonuc.json yazar.

Ana metrik: görüntü modelinin mAP@0.5 değeri (tek sınıf "drone", 101 noktalı COCO tarzı AP, IoU >= 0.5).
Neden mAP@0.5: takipte drone'un kadrajda doğru yerde bulunması gerekir; kutunun kabaca doğru olması
(IoU >= 0,5) servoyu doğru yöne çevirmeye yeter. Ek metrikler: precision, recall (skor >= 0,3),
mAP@0.5:0.95, FPS, ortalama ve p95 gecikme (yalnızca model çağrısı, C7x).

Ses modeli eklendiğinde doğruluk ve F1 değerleri ek_metrikler altına eklenecek.

Test seti biçimi (yarışma "nesne tespiti" biçimi):
  test-seti/siniflar.txt, test-seti/goruntuler/*.jpg, test-seti/etiketler/*.txt (YOLO, 0-1 normalize)
"""
import argparse
import glob
import json
import os
import sys
import time

import numpy as np

BURASI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BURASI)

VARSAYILAN_MODEL = os.path.join(BURASI, "..", "model", "drone_dedektor")
ISTENEN_ESIK = 0.3


def yolo_oku(yol, w, h):
    kutular = []
    if os.path.exists(yol):
        for satir in open(yol):
            p = satir.split()
            if len(p) < 5:
                continue
            xc, yc, bw, bh = (float(v) for v in p[1:5])
            kutular.append([(xc - bw / 2) * w, (yc - bh / 2) * h, (xc + bw / 2) * w, (yc + bh / 2) * h])
    return np.array(kutular, dtype=np.float32).reshape(-1, 4)


def iou(a, b):
    """a [N,4], b [M,4] -> [N,M]"""
    x0 = np.maximum(a[:, None, 0], b[None, :, 0])
    y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2])
    y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    kesisim = (x1 - x0).clip(0) * (y1 - y0).clip(0)
    alan_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    alan_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return kesisim / (alan_a[:, None] + alan_b[None, :] - kesisim + 1e-9)


def ap_hesapla(tahminler, gercekler, iou_esigi):
    """tahminler: [(goruntu_no, skor, kutu)], gercekler: {goruntu_no: [M,4]} -> AP (101 nokta)."""
    toplam_gt = sum(len(g) for g in gercekler.values())
    if toplam_gt == 0:
        return 0.0
    sirali = sorted(tahminler, key=lambda t: -t[1])
    kullanildi = {k: np.zeros(len(g), bool) for k, g in gercekler.items()}
    tp = np.zeros(len(sirali))
    for i, (gno, _, kutu) in enumerate(sirali):
        g = gercekler.get(gno)
        if g is None or len(g) == 0:
            continue
        ious = iou(kutu[None], g)[0]
        j = int(np.argmax(ious))
        if ious[j] >= iou_esigi and not kullanildi[gno][j]:
            tp[i] = 1
            kullanildi[gno][j] = True
    tp_k = np.cumsum(tp)
    fp_k = np.cumsum(1 - tp)
    recall = tp_k / toplam_gt
    precision = tp_k / np.maximum(tp_k + fp_k, 1e-9)
    for i in range(len(precision) - 2, -1, -1):
        precision[i] = max(precision[i], precision[i + 1])
    ap = 0.0
    for r in np.linspace(0, 1, 101):
        idx = np.searchsorted(recall, r, side="left")
        ap += precision[idx] if idx < len(precision) else 0.0
    return ap / 101


def pr_hesapla(tahminler, gercekler, esik, iou_esigi=0.5):
    tp = fp = 0
    for gno, g in gercekler.items():
        t = np.array([k for (n, s, k) in tahminler if n == gno and s >= esik]).reshape(-1, 4)
        if len(t) == 0:
            continue
        if len(g) == 0:
            fp += len(t)
            continue
        ious = iou(t, g)
        eslesti = np.zeros(len(g), bool)
        for i in range(len(t)):
            j = int(np.argmax(ious[i]))
            if ious[i, j] >= iou_esigi and not eslesti[j]:
                eslesti[j] = True
                tp += 1
            else:
                fp += 1
    toplam_gt = sum(len(g) for g in gercekler.values())
    return tp / max(tp + fp, 1), tp / max(toplam_gt, 1)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--test-seti", required=True)
    p.add_argument("--sonuc", required=True)
    p.add_argument("--model", default=VARSAYILAN_MODEL)
    p.add_argument("--kip", default="c7x", choices=["c7x", "cpu"])
    p.add_argument("--tahminler", default=None, help="tahminleri JSON olarak da yaz (isteğe bağlı)")
    a = p.parse_args()

    import cv2
    from dedektor import Dedektor

    d = Dedektor(a.model, kip=a.kip, skor_esigi=0.001)
    print("model:", d.bilgi(), flush=True)

    goruntuler = sorted(glob.glob(os.path.join(a.test_seti, "goruntuler", "*")))
    goruntuler = [g for g in goruntuler if g.lower().endswith((".jpg", ".jpeg", ".png", ".bmp"))]
    if not goruntuler:
        print("test-seti/goruntuler boş", file=sys.stderr)
        return 1

    ilk = cv2.imread(goruntuler[0])
    for _ in range(5):  # ısınma (ilk çağrılar ölçüme katılmaz)
        d.calistir(ilk)

    tahminler, gercekler, sureler, kayit = [], {}, [], []
    t_basla = time.perf_counter()
    for gno, yol in enumerate(goruntuler):
        img = cv2.imread(yol)
        h, w = img.shape[:2]
        ad = os.path.splitext(os.path.basename(yol))[0]
        gercekler[gno] = yolo_oku(os.path.join(a.test_seti, "etiketler", ad + ".txt"), w, h)
        kutular, ms = d.calistir(img)
        sureler.append(ms)
        for x0, y0, x1, y1, s in kutular:
            tahminler.append((gno, float(s), np.array([x0, y0, x1, y1], np.float32)))
        if a.tahminler:
            kayit.append(dict(goruntu=os.path.basename(yol), kutular=[[round(float(v), 2) for v in k] for k in kutular]))
    toplam_sn = time.perf_counter() - t_basla

    map50 = ap_hesapla(tahminler, gercekler, 0.5)
    map5095 = float(np.mean([ap_hesapla(tahminler, gercekler, t) for t in np.arange(0.5, 0.96, 0.05)]))
    precision, recall = pr_hesapla(tahminler, gercekler, ISTENEN_ESIK)
    sureler = np.array(sureler)
    sonuc = {
        "metrik_adi": "mAP@0.5",
        "metrik_degeri": round(float(map50), 4),
        "fps": round(float(1000.0 / sureler.mean()), 2),
        "gecikme_ort_ms": round(float(sureler.mean()), 2),
        "gecikme_p95_ms": round(float(np.percentile(sureler, 95)), 2),
        "ornek_sayisi": len(goruntuler),
        "ek_metrikler": {
            "mAP@0.5:0.95": round(map5095, 4),
            f"precision@{ISTENEN_ESIK}": round(float(precision), 4),
            f"recall@{ISTENEN_ESIK}": round(float(recall), 4),
            "uctan_uca_fps": round(len(goruntuler) / toplam_sn, 2),
        },
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.sonuc)), exist_ok=True)
    with open(a.sonuc, "w") as f:
        json.dump(sonuc, f, indent=2, ensure_ascii=False)
    if a.tahminler:
        with open(a.tahminler, "w") as f:
            json.dump(kayit, f, ensure_ascii=False)
    print(json.dumps(sonuc, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
