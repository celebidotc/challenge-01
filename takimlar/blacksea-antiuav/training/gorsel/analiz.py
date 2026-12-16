#!/usr/bin/env python3
"""Drone dedektörü için görsel analiz raporu (PC'de çalışır; matplotlib + opencv).

Girdi:
  --test-seti     yarışma biçiminde test seti (goruntuler/, etiketler/)
  --tahminler     kartta src/degerlendir.py --tahminler ile yazılan JSON
                  [{"goruntu": "00002.jpg", "kutular": [[x0,y0,x1,y1,skor], ...]}, ...]
  --egitim        (isteğe bağlı) ModelMaker eğitim klasörü (.../training); run.log ya da vis_data/scalars.json okunur
Çıktı (--cikti klasörü):
  pr_egrisi.png, esik_f1.png, tp_fp_fn.png, boyut_basari.png, skor_dagilimi.png, iou_dagilimi.png,
  egitim_egrileri.png, ornek_dogru.jpg, ornek_yanlis_alarm.jpg, ornek_kacirilan.jpg, ozet.md, ozet.json

Not: TIDL derlemesi tespitleri derleme eşiğinin (detection_threshold) altında döndürmez; PR eğrisi bu
eşikten başlar. Eşleştirme IoU >= 0,5 ile yapılır (degerlendir.py ile aynı kural).
"""
import argparse
import glob
import json
import os
import re

import cv2
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RENK = {"tp": "#2e7d32", "fp": "#c62828", "fn": "#ef6c00", "ana": "#1565c0", "ikinci": "#6a1b9a"}


# ---------------------------------------------------------------- yardımcılar
def iou(a, b):
    x0 = np.maximum(a[:, None, 0], b[None, :, 0]); y0 = np.maximum(a[:, None, 1], b[None, :, 1])
    x1 = np.minimum(a[:, None, 2], b[None, :, 2]); y1 = np.minimum(a[:, None, 3], b[None, :, 3])
    k = (x1 - x0).clip(0) * (y1 - y0).clip(0)
    aa = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1]); ab = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return k / (aa[:, None] + ab[None, :] - k + 1e-9)


def yukle(test_seti, tahmin_yolu):
    tahmin = {t["goruntu"]: np.array(t["kutular"], np.float32).reshape(-1, 5) for t in json.load(open(tahmin_yolu))}
    kayitlar = []
    for yol in sorted(glob.glob(os.path.join(test_seti, "goruntuler", "*"))):
        ad = os.path.basename(yol)
        img = cv2.imread(yol)
        if img is None:
            continue
        h, w = img.shape[:2]
        gt = []
        ey = os.path.join(test_seti, "etiketler", os.path.splitext(ad)[0] + ".txt")
        if os.path.exists(ey):
            for s in open(ey):
                p = s.split()
                if len(p) >= 5:
                    xc, yc, bw, bh = (float(v) for v in p[1:5])
                    gt.append([(xc - bw / 2) * w, (yc - bh / 2) * h, (xc + bw / 2) * w, (yc + bh / 2) * h])
        kayitlar.append(dict(ad=ad, yol=yol, w=w, h=h, gt=np.array(gt, np.float32).reshape(-1, 4),
                             tahmin=tahmin.get(ad, np.zeros((0, 5), np.float32))))
    return kayitlar


def esle(kayitlar, iou_esigi=0.5):
    """Her tahmine (skor, tp?, iou, görüntü no) ve her gt'ye (eşleşen en iyi skor ya da -1) atar."""
    tahminler, gt_bilgi = [], []
    for gno, k in enumerate(kayitlar):
        t = k["tahmin"][np.argsort(-k["tahmin"][:, 4])] if len(k["tahmin"]) else k["tahmin"]
        g = k["gt"]
        kullanildi = np.zeros(len(g), bool)
        en_iyi_skor = -np.ones(len(g))
        ious = iou(t[:, :4], g) if len(t) and len(g) else np.zeros((len(t), len(g)))
        for i in range(len(t)):
            tp, best = False, 0.0
            if len(g):
                j = int(np.argmax(ious[i])); best = float(ious[i, j])
                if best >= iou_esigi and not kullanildi[j]:
                    kullanildi[j] = True; tp = True; en_iyi_skor[j] = t[i, 4]
            tahminler.append(dict(gno=gno, skor=float(t[i, 4]), tp=tp, iou=best, kutu=t[i, :4]))
        for j in range(len(g)):
            bw, bh = g[j, 2] - g[j, 0], g[j, 3] - g[j, 1]
            gt_bilgi.append(dict(gno=gno, kutu=g[j], skor=float(en_iyi_skor[j]),
                                 kenar_640=max(bw, bh) * 640 / max(k["w"], k["h"]), alan=bw * bh))
    return tahminler, gt_bilgi


def pr_egrisi(tahminler, n_gt):
    t = sorted(tahminler, key=lambda d: -d["skor"])
    tp = np.cumsum([d["tp"] for d in t]); fp = np.cumsum([not d["tp"] for d in t])
    recall = tp / max(n_gt, 1); precision = tp / np.maximum(tp + fp, 1)
    skor = np.array([d["skor"] for d in t])
    zarf = precision.copy()
    for i in range(len(zarf) - 2, -1, -1):
        zarf[i] = max(zarf[i], zarf[i + 1])
    ap = np.mean([zarf[np.searchsorted(recall, r, side="left")] if np.searchsorted(recall, r, side="left") < len(zarf) else 0
                  for r in np.linspace(0, 1, 101)]) if len(t) else 0.0
    return recall, precision, zarf, skor, float(ap)


def esik_tablosu(tahminler, n_gt, esikler):
    satirlar = []
    for e in esikler:
        tp = sum(d["tp"] and d["skor"] >= e for d in tahminler)
        fp = sum((not d["tp"]) and d["skor"] >= e for d in tahminler)
        fn = n_gt - tp
        p = tp / (tp + fp) if tp + fp else float("nan"); r = tp / max(n_gt, 1)
        f1 = 2 * p * r / max(p + r, 1e-9) if tp + fp else 0.0
        satirlar.append(dict(esik=float(e), tp=tp, fp=fp, fn=fn, precision=p, recall=r, f1=f1))
    return satirlar


# ---------------------------------------------------------------- grafikler
def kaydet(fig, cikti, ad):
    fig.tight_layout(); fig.savefig(os.path.join(cikti, ad), dpi=140); plt.close(fig)


def ciz_pr(recall, precision, zarf, skor, ap, calisma, cikti):
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.plot(recall, precision, color=RENK["ana"], alpha=0.35, lw=1, label="ham")
    ax.plot(recall, zarf, color=RENK["ana"], lw=2, label=f"interpolasyonlu (AP50 = {ap:.3f})")
    ax.scatter([calisma["recall"]], [calisma["precision"]], color=RENK["fp"], zorder=5,
               label=f"çalışma noktası (skor ≥ {calisma['esik']:.2f})")
    ax.set_xlabel("Recall (bulunan drone oranı)"); ax.set_ylabel("Precision (doğru tespit oranı)")
    ax.set_xlim(0, 1); ax.set_ylim(0, 1.02); ax.grid(alpha=0.3); ax.legend(loc="lower left")
    ax.set_title("Precision-Recall eğrisi (IoU ≥ 0,5)")
    kaydet(fig, cikti, "pr_egrisi.png")


def ciz_esik(tablo, en_iyi, cikti):
    e = [s["esik"] for s in tablo]
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot(e, [s["precision"] for s in tablo], label="Precision", color=RENK["ana"])
    ax.plot(e, [s["recall"] for s in tablo], label="Recall", color=RENK["tp"])
    ax.plot(e, [s["f1"] for s in tablo], label="F1", color=RENK["ikinci"], lw=2)
    ax.axvline(en_iyi["esik"], ls="--", color="gray")
    ax.text(en_iyi["esik"], 0.05, f" en iyi F1={en_iyi['f1']:.3f}\n eşik={en_iyi['esik']:.2f}", fontsize=9)
    ax.set_xlabel("Skor eşiği"); ax.set_ylim(0, 1.02); ax.grid(alpha=0.3); ax.legend()
    ax.set_title("Eşiğe göre precision / recall / F1")
    kaydet(fig, cikti, "esik_f1.png")


def ciz_tp_fp_fn(calisma, en_iyi, cikti):
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.8))
    for ax, s, baslik in ((axes[0], calisma, f"Çalışma eşiği {calisma['esik']:.2f}"),
                          (axes[1], en_iyi, f"En iyi F1 eşiği {en_iyi['esik']:.2f}")):
        m = np.array([[s["tp"], s["fn"]], [s["fp"], np.nan]])
        ax.imshow(np.nan_to_num(m, nan=0), cmap="Blues")
        etiketler = [["TP\n(doğru tespit)", "FN\n(kaçırılan)"], ["FP\n(yanlış alarm)", "TN\n(tanımsız)"]]
        for i in range(2):
            for j in range(2):
                v = "" if np.isnan(m[i, j]) else f"{int(m[i, j])}"
                ax.text(j, i, f"{etiketler[i][j]}\n{v}", ha="center", va="center", fontsize=10)
        ax.set_xticks([0, 1]); ax.set_xticklabels(["model: drone", "model: yok"])
        ax.set_yticks([0, 1]); ax.set_yticklabels(["gerçek: drone", "gerçek: yok"])
        ax.set_title(f"{baslik}\nP={s['precision']:.3f}  R={s['recall']:.3f}  F1={s['f1']:.3f}", fontsize=10)
    kaydet(fig, cikti, "tp_fp_fn.png")


def ciz_boyut(gt_bilgi, esik, cikti):
    kovalar = [(0, 8, "<8 px"), (8, 16, "8-16"), (16, 32, "16-32"), (32, 64, "32-64"), (64, 1e9, "≥64 px")]
    etiket, recall, sayi = [], [], []
    for a, b, ad in kovalar:
        g = [x for x in gt_bilgi if a <= x["kenar_640"] < b]
        etiket.append(ad); sayi.append(len(g))
        recall.append(sum(x["skor"] >= esik for x in g) / len(g) if g else np.nan)
    fig, ax = plt.subplots(figsize=(6.5, 4))
    cubuk = ax.bar(etiket, recall, color=RENK["ana"])
    for c, n, r in zip(cubuk, sayi, recall):
        ax.text(c.get_x() + c.get_width() / 2, (0 if np.isnan(r) else r) + 0.02,
                f"{'-' if np.isnan(r) else f'{r:.2f}'}\n(n={n})", ha="center", fontsize=9)
    ax.set_ylim(0, 1.15); ax.set_ylabel(f"Recall (skor ≥ {esik:.2f})")
    ax.set_xlabel("Drone kutusunun uzun kenarı (640×640 model girişinde, piksel)")
    ax.set_title("Drone boyutuna göre bulunma oranı"); ax.grid(alpha=0.3, axis="y")
    kaydet(fig, cikti, "boyut_basari.png")
    return [dict(kova=e, n=n, recall=None if np.isnan(r) else float(r)) for e, n, r in zip(etiket, sayi, recall)]


def ciz_skor_iou(tahminler, cikti):
    tp = [d["skor"] for d in tahminler if d["tp"]]; fp = [d["skor"] for d in tahminler if not d["tp"]]
    fig, ax = plt.subplots(figsize=(6, 4))
    bins = np.linspace(min([d["skor"] for d in tahminler] + [0.3]), 1, 30)
    ax.hist(tp, bins=bins, alpha=0.7, label=f"doğru tespit (n={len(tp)})", color=RENK["tp"])
    ax.hist(fp, bins=bins, alpha=0.7, label=f"yanlış alarm (n={len(fp)})", color=RENK["fp"])
    ax.set_xlabel("Model güven skoru"); ax.set_ylabel("Tespit sayısı"); ax.legend(); ax.grid(alpha=0.3)
    ax.set_title("Skor dağılımı: doğru tespitler ve yanlış alarmlar")
    kaydet(fig, cikti, "skor_dagilimi.png")
    ious = [d["iou"] for d in tahminler if d["tp"]]
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(ious, bins=np.linspace(0.5, 1, 26), color=RENK["ana"])
    ax.axvline(np.mean(ious) if ious else 0, color="k", ls="--", label=f"ortalama {np.mean(ious) if ious else 0:.3f}")
    ax.set_xlabel("IoU (tahmin kutusu ile gerçek kutu örtüşmesi)"); ax.set_ylabel("Doğru tespit sayısı")
    ax.legend(); ax.grid(alpha=0.3); ax.set_title("Doğru tespitlerde kutu konum hassasiyeti")
    kaydet(fig, cikti, "iou_dagilimi.png")
    return float(np.mean(ious)) if ious else None


def egitim_kayitlari(egitim):
    kayip, val = [], []
    sj = sorted(glob.glob(os.path.join(egitim, "**", "vis_data", "scalars.json"), recursive=True))
    if sj:
        for s in open(sj[-1]):
            d = json.loads(s)
            if "loss" in d:
                kayip.append((d.get("epoch", 0), d.get("iter", d.get("step", 0)), d["loss"], d.get("loss_cls"), d.get("loss_bbox"), d.get("lr")))
            for k in ("coco/bbox_mAP_50", "bbox_mAP_50"):
                if k in d:
                    val.append((d.get("step", len(val) + 1), d[k], d.get(k.replace("_50", ""), np.nan)))
        return kayip, val
    log = os.path.join(egitim, "run.log")
    if os.path.exists(log):
        for s in open(log, errors="ignore"):
            m = re.search(r"Epoch\(train\)\s+\[(\d+)\]\[\s*(\d+)/(\d+)\].*?\blr: ([0-9.e-]+).*?\bloss: ([0-9.]+)", s)
            if m:
                e, i, n = int(m[1]), int(m[2]), int(m[3])
                kayip.append((e, (e - 1) * n + i, float(m[5]), None, None, float(m[4])))
            m = re.search(r"Epoch\(val\)\s+\[(\d+)\].*?bbox_mAP: ([0-9.-]+)\s+.*?bbox_mAP_50: ([0-9.-]+)", s)
            if m:
                val.append((int(m[1]), float(m[3]), float(m[2])))
    return kayip, val


def ciz_egitim(egitim, cikti):
    kayip, val = egitim_kayitlari(egitim)
    if not kayip and not val:
        return None
    fig, axes = plt.subplots(1, 3, figsize=(14, 4))
    if kayip:
        it = [k[1] for k in kayip]
        axes[0].plot(it, [k[2] for k in kayip], color=RENK["ana"], lw=0.8, label="toplam kayıp")
        if kayip[0][3] is not None:
            axes[0].plot(it, [k[3] for k in kayip], lw=0.8, label="sınıf kaybı", alpha=0.7)
            axes[0].plot(it, [k[4] for k in kayip], lw=0.8, label="kutu kaybı", alpha=0.7)
        axes[0].set_xlabel("İterasyon"); axes[0].set_title("Eğitim kaybı"); axes[0].legend(); axes[0].grid(alpha=0.3)
        axes[1].plot(it, [k[5] for k in kayip], color=RENK["ikinci"])
        axes[1].set_xlabel("İterasyon"); axes[1].set_title("Öğrenme hızı"); axes[1].grid(alpha=0.3)
    if val:
        axes[2].plot([v[0] for v in val], [v[1] for v in val], "o-", ms=3, label="mAP@0.5", color=RENK["tp"])
        axes[2].plot([v[0] for v in val], [v[2] for v in val], "o-", ms=3, label="mAP@0.5:0.95", color=RENK["ana"])
        axes[2].set_xlabel("Epoch"); axes[2].set_ylim(0, 1); axes[2].legend(); axes[2].grid(alpha=0.3)
        axes[2].set_title("Doğrulama (DUT val) başarımı")
    kaydet(fig, cikti, "egitim_egrileri.png")
    return dict(son_kayip=kayip[-1][2] if kayip else None,
                en_iyi_val_map50=max(v[1] for v in val) if val else None,
                en_iyi_epoch=max(val, key=lambda v: v[1])[0] if val else None, epoch_sayisi=len(val))


def kirp(img, kutu, boyut=200):
    """Drone'lar çok küçük olduğu için kutunun çevresinden yakın plan kesit alır."""
    h, w = img.shape[:2]
    cx, cy = (kutu[0] + kutu[2]) / 2, (kutu[1] + kutu[3]) / 2
    yari = max(boyut / 2, (kutu[2] - kutu[0]) * 1.5, (kutu[3] - kutu[1]) * 1.5)
    x0, y0 = int(max(0, cx - yari)), int(max(0, cy - yari))
    x1, y1 = int(min(w, cx + yari)), int(min(h, cy + yari))
    return cv2.resize(img[y0:y1, x0:x1], (boyut, boyut)), (x0, y0, (x1 - x0) / boyut, (y1 - y0) / boyut)


def ornek_izgara(kayitlar, ogeler, renk, baslik, ad, cikti, n=12):
    if not ogeler:
        return
    hucreler = []
    for o in ogeler[:n]:
        k = kayitlar[o["gno"]]
        img = cv2.imread(k["yol"])
        kes, (ox, oy, sx, sy) = kirp(img, o["kutu"])
        cizilecek = [(g, (0, 200, 0)) for g in k["gt"]] + [(t[:4], (0, 0, 220)) for t in k["tahmin"] if t[4] >= 0.3]
        for kutu, c in cizilecek:
            p0 = (int((kutu[0] - ox) / sx), int((kutu[1] - oy) / sy)); p1 = (int((kutu[2] - ox) / sx), int((kutu[3] - oy) / sy))
            cv2.rectangle(kes, p0, p1, c, 1)
        etiket = f"{k['ad']}" + (f" s={o['skor']:.2f}" if o.get("skor", -1) >= 0 else "")
        cv2.putText(kes, etiket, (3, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA)
        hucreler.append(kes)
    while len(hucreler) % 4:
        hucreler.append(np.zeros_like(hucreler[0]))
    satirlar = [np.hstack(hucreler[i:i + 4]) for i in range(0, len(hucreler), 4)]
    izgara = np.vstack(satirlar)
    ust = np.full((36, izgara.shape[1], 3), 255, np.uint8)
    cv2.putText(ust, f"{baslik}  (yesil: gercek kutu, kirmizi: model)", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, renk, 2, cv2.LINE_AA)
    cv2.imwrite(os.path.join(cikti, ad), np.vstack([ust, izgara]), [cv2.IMWRITE_JPEG_QUALITY, 88])


# ---------------------------------------------------------------- ana akış
def _fmt(x):
    return '-' if x is None else f'{x:.3f}'


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--test-seti", required=True)
    p.add_argument("--tahminler", required=True)
    p.add_argument("--egitim", default=None)
    p.add_argument("--cikti", required=True)
    p.add_argument("--calisma-esigi", type=float, default=0.3)
    a = p.parse_args()
    os.makedirs(a.cikti, exist_ok=True)

    kayitlar = yukle(a.test_seti, a.tahminler)
    tahminler, gt_bilgi = esle(kayitlar)
    n_gt = len(gt_bilgi)
    recall, precision, zarf, skor, ap50 = pr_egrisi(tahminler, n_gt)
    esikler = np.round(np.arange(max(0.05, min([d["skor"] for d in tahminler] + [0.3])), 0.96, 0.01), 2)
    tablo = esik_tablosu(tahminler, n_gt, esikler)
    calisma = esik_tablosu(tahminler, n_gt, [a.calisma_esigi])[0]
    en_iyi = max(tablo, key=lambda s: s["f1"])

    ciz_pr(recall, precision, zarf, skor, ap50, calisma, a.cikti)
    ciz_esik(tablo, en_iyi, a.cikti)
    ciz_tp_fp_fn(calisma, en_iyi, a.cikti)
    boyut = ciz_boyut(gt_bilgi, a.calisma_esigi, a.cikti)
    ort_iou = ciz_skor_iou(tahminler, a.cikti)
    egitim = ciz_egitim(a.egitim, a.cikti) if a.egitim else None

    e = a.calisma_esigi
    # Yanlış alarmların türü: drone'un yanına ama yeterince örtüşmeyen kutu (yer hatası, IoU 0,1-0,5),
    # aynı drone'a ikinci kutu (tekrar) ya da droneun olmadığı yerde kutu (arka plan).
    fp_e = [d for d in tahminler if not d["tp"] and d["skor"] >= e]
    fp_tur = dict(yer_hatasi=sum(0.1 <= d["iou"] < 0.5 for d in fp_e),
                  tekrar=sum(d["iou"] >= 0.5 for d in fp_e),
                  arka_plan=sum(d["iou"] < 0.1 for d in fp_e))
    dogru = sorted([d for d in tahminler if d["tp"] and d["skor"] >= e], key=lambda d: d["skor"])
    yanlis = sorted([d for d in tahminler if not d["tp"] and d["skor"] >= e], key=lambda d: -d["skor"])
    kacan = sorted([g for g in gt_bilgi if g["skor"] < e], key=lambda g: g["kenar_640"])
    rng = np.random.default_rng(0)
    if len(dogru) > 12:
        dogru = [dogru[i] for i in sorted(rng.choice(len(dogru), 12, replace=False))]
    ornek_izgara(kayitlar, dogru, (0, 140, 0), "Dogru tespitler (rastgele)", "ornek_dogru.jpg", a.cikti)
    ornek_izgara(kayitlar, yanlis, (0, 0, 200), "Yanlis alarmlar (en yuksek skorlu)", "ornek_yanlis_alarm.jpg", a.cikti)
    ornek_izgara(kayitlar, [dict(gno=g["gno"], kutu=g["kutu"], skor=-1) for g in kacan],
                 (0, 110, 230), "Kacirilan dronelar (en kucukler)", "ornek_kacirilan.jpg", a.cikti)

    ozet = dict(goruntu=len(kayitlar), gercek_drone=n_gt, tahmin=len(tahminler), ap50=ap50,
                calisma_noktasi=calisma, yanlis_alarm_turu=fp_tur, en_iyi_f1=en_iyi, ortalama_iou_tp=ort_iou, boyut=boyut, egitim=egitim)
    with open(os.path.join(a.cikti, "ozet.json"), "w") as f:
        json.dump(ozet, f, indent=2, ensure_ascii=False, default=lambda o: o.item() if hasattr(o, "item") else str(o))
    md = [f"# Drone dedektörü analizi\n",
          f"Test seti: {len(kayitlar)} görüntü, {n_gt} gerçek drone kutusu, {len(tahminler)} model tespiti.\n",
          "| Ölçüt | Değer |", "|---|---|",
          f"| AP@0.5 (PR eğrisinin altı) | {ap50:.3f} |",
          f"| Çalışma eşiği {e:.2f}: precision / recall / F1 | {calisma['precision']:.3f} / {calisma['recall']:.3f} / {calisma['f1']:.3f} |",
          f"| TP / FP / FN (eşik {e:.2f}) | {calisma['tp']} / {calisma['fp']} / {calisma['fn']} |",
          f"| Yanlış alarmların türü: yer hatası (IoU 0,1-0,5) / tekrar / arka plan | {fp_tur['yer_hatasi']} / {fp_tur['tekrar']} / {fp_tur['arka_plan']} |",
          f"| En iyi F1 (eşik {en_iyi['esik']:.2f}) | {en_iyi['f1']:.3f} |",
          f"| Doğru tespitlerde ortalama IoU | {ort_iou:.3f} |" if ort_iou else "",
          "", "Drone boyutuna göre recall (640×640 girişte kutunun uzun kenarı):", "",
          "| Boyut | Drone sayısı | Recall |", "|---|---|---|"]
    md += [f"| {b['kova']} | {b['n']} | {_fmt(b['recall'])} |" for b in boyut]
    if egitim:
        md += ["", f"Eğitim: {egitim['epoch_sayisi']} doğrulama noktası, en iyi val mAP@0.5 = {egitim['en_iyi_val_map50']:.3f} (epoch {egitim['en_iyi_epoch']})."]
    md += ["", "Grafikler: `pr_egrisi.png`, `esik_f1.png`, `tp_fp_fn.png`, `boyut_basari.png`, `skor_dagilimi.png`, "
           "`iou_dagilimi.png`, `egitim_egrileri.png`; örnekler: `ornek_dogru.jpg`, `ornek_yanlis_alarm.jpg`, `ornek_kacirilan.jpg`."]
    with open(os.path.join(a.cikti, "ozet.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
