#!/usr/bin/env python3
"""Video tabanlı drone setlerinden seyrek kare çıkarıp ModelMaker COCO JSON'u üretir.

Art arda kareler neredeyse aynı olduğu için her --adim karede bir kare alınır (çeşitlilik / disk dengesi).
Hedef görünmeyen karelerden de --negatif-oran kadarı "boş görüntü" olarak eklenir (yanlış alarmı azaltır).

Desteklenen biçimler:
  antiuav300   Anti-UAV300 (MIT repo, akademik kullanım, atıf gerekli; https://github.com/ZhaoJ9014/Anti-UAV)
               <kok>/<bolum>/<dizi>/visible.mp4 + visible.json {"exist": [0/1...], "gt_rect": [[x,y,w,h]...]}
               Yalnızca RGB (visible) kullanılır; termal (infrared) kameramızla uyumsuz.
  kare_dizisi  Kare klasörü + satır başına bir kutu içeren gt dosyası (ör. DUT Anti-UAV takip seti):
               <img_kok>/<dizi>/*.jpg ve <gt_kok>/<dizi>.txt  satırlar: "x,y,w,h" ya da "x y w h"
               (0 0 0 0 ya da boş/NaN satır = hedef yok)

Örnek:
  python3 video_kare_cikar.py antiuav300 ~/veri/antiuav300/Anti-UAV300 ~/veri/antiuav300_kare --bolumler train val --adim 15
  python3 video_kare_cikar.py kare_dizisi ~/veri/dut_takip/img ~/veri/dut_takip_kare --gt-kok ~/veri/dut_takip/gt --adim 10
Çıktı: <cikti>/img/*.jpg ve <cikti>/coco.json, <cikti>/ozet.txt
"""
import argparse
import glob
import json
import math
import os
import random

import cv2


def kutu_gecerli(r):
    if r is None or len(r) < 4:
        return False
    try:
        x, y, w, h = (float(v) for v in r[:4])
    except (TypeError, ValueError):
        return False
    return all(math.isfinite(v) for v in (x, y, w, h)) and w >= 2 and h >= 2


class Yazici:
    def __init__(self, cikti, kaynak_adi):
        self.img_dir = os.path.join(cikti, "img")
        os.makedirs(self.img_dir, exist_ok=True)
        self.cikti = cikti
        self.kaynak = kaynak_adi
        self.images, self.anns = [], []

    def ekle(self, dizi, kare_no, bgr, kutular):
        ad = f"{dizi}_{kare_no:06d}.jpg".replace(os.sep, "_")
        cv2.imwrite(os.path.join(self.img_dir, ad), bgr, [cv2.IMWRITE_JPEG_QUALITY, 92])
        h, w = bgr.shape[:2]
        iid = len(self.images) + 1
        self.images.append(dict(id=iid, file_name=ad, width=w, height=h, dizi=dizi))
        for x, y, bw, bh in kutular:
            x0, y0 = max(0.0, x), max(0.0, y)
            x1, y1 = min(float(w), x + bw), min(float(h), y + bh)
            if x1 - x0 >= 1 and y1 - y0 >= 1:
                self.anns.append(dict(id=len(self.anns) + 1, image_id=iid, category_id=1,
                                      bbox=[x0, y0, x1 - x0, y1 - y0], area=(x1 - x0) * (y1 - y0), iscrowd=0))

    def bitir(self):
        coco = dict(info=dict(description=self.kaynak), images=self.images, annotations=self.anns,
                    categories=[dict(id=1, name="drone", supercategory="object")])
        with open(os.path.join(self.cikti, "coco.json"), "w") as f:
            json.dump(coco, f)
        diziler = {im["dizi"] for im in self.images}
        bos = len(self.images) - len({a["image_id"] for a in self.anns})
        ozet = f"{self.kaynak}: {len(diziler)} dizi, {len(self.images)} kare, {len(self.anns)} kutu, {bos} bos kare"
        with open(os.path.join(self.cikti, "ozet.txt"), "w") as f:
            f.write(ozet + "\n")
        print(ozet)


def secilecek_kareler(var_mi, adim, negatif_oran, rng):
    pozitif = [i for i in range(0, len(var_mi), adim) if var_mi[i]]
    negatif_aday = [i for i in range(0, len(var_mi), adim) if not var_mi[i]]
    n_neg = min(len(negatif_aday), int(round(len(pozitif) * negatif_oran)))
    return sorted(pozitif + rng.sample(negatif_aday, n_neg))


def antiuav300(a, rng):
    yz = Yazici(a.cikti, "Anti-UAV300 RGB (visible)")
    jsonlar = []
    for b in a.bolumler:
        jsonlar += sorted(glob.glob(os.path.join(a.kok, b, "*", "visible.json")))
    if not jsonlar:
        jsonlar = sorted(glob.glob(os.path.join(a.kok, "**", "visible.json"), recursive=True))
        jsonlar = [j for j in jsonlar if any(f"{os.sep}{b}{os.sep}" in j for b in a.bolumler)] or jsonlar
    for j in jsonlar:
        dizi_dir = os.path.dirname(j)
        dizi = os.path.basename(dizi_dir)
        etiket = json.load(open(j))
        rects = etiket.get("gt_rect", [])
        exist = etiket.get("exist", [1] * len(rects))
        var_mi = [bool(e) and kutu_gecerli(r) for e, r in zip(exist, rects)]
        secim = set(secilecek_kareler(var_mi, a.adim, a.negatif_oran, rng))
        cap = cv2.VideoCapture(os.path.join(dizi_dir, "visible.mp4"))
        i = 0
        while secim:
            ok, kare = cap.read()
            if not ok:
                break
            if i in secim:
                yz.ekle(dizi, i, kare, [rects[i][:4]] if var_mi[i] else [])
                secim.discard(i)
            i += 1
        cap.release()
    yz.bitir()


def gt_oku(yol):
    satirlar = []
    for s in open(yol):
        p = s.replace(",", " ").split()
        try:
            r = [float(v) for v in p[:4]]
        except ValueError:
            r = None
        satirlar.append(r if r and kutu_gecerli(r) else None)
    return satirlar


def kare_dizisi(a, rng):
    yz = Yazici(a.cikti, a.kaynak_adi)
    for dizi_dir in sorted(d for d in glob.glob(os.path.join(a.kok, "*")) if os.path.isdir(d)):
        dizi = os.path.basename(dizi_dir)
        kareler = sorted(glob.glob(os.path.join(dizi_dir, "*.jpg")) + glob.glob(os.path.join(dizi_dir, "*.png")))
        gt_yol = None
        for aday in (os.path.join(a.gt_kok, dizi + ".txt"), os.path.join(a.gt_kok, dizi, "groundtruth.txt"),
                     os.path.join(dizi_dir, "groundtruth.txt"), os.path.join(dizi_dir, "groundtruth_rect.txt")):
            if aday and os.path.exists(aday):
                gt_yol = aday
                break
        if gt_yol is None and a.gt_kok:
            adaylar = sorted(glob.glob(os.path.join(a.gt_kok, "**", f"{dizi}*.txt"), recursive=True))
            gt_yol = adaylar[0] if adaylar else None
        if gt_yol is None:
            print(f"UYARI: gt bulunamadi, atlandi: {dizi}")
            continue
        rects = gt_oku(gt_yol)
        n = min(len(rects), len(kareler))
        if len(rects) != len(kareler):
            print(f"UYARI: {dizi}: {len(kareler)} kare, {len(rects)} gt satiri; ilk {n} kullaniliyor")
        var_mi = [rects[i] is not None for i in range(n)]
        for i in secilecek_kareler(var_mi, a.adim, a.negatif_oran, rng):
            yz.ekle(dizi, i, cv2.imread(kareler[i]), [rects[i]] if var_mi[i] else [])
    yz.bitir()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("bicim", choices=["antiuav300", "kare_dizisi"])
    p.add_argument("kok")
    p.add_argument("cikti")
    p.add_argument("--gt-kok", default="")
    p.add_argument("--bolumler", nargs="+", default=["train", "val"])
    p.add_argument("--adim", type=int, default=15)
    p.add_argument("--negatif-oran", type=float, default=0.05)
    p.add_argument("--kaynak-adi", default="DUT Anti-UAV takip (Apache-2.0)")
    p.add_argument("--tohum", type=int, default=0)
    a = p.parse_args()
    a.kok, a.cikti = os.path.expanduser(a.kok), os.path.expanduser(a.cikti)
    a.gt_kok = os.path.expanduser(a.gt_kok)
    rng = random.Random(a.tohum)
    (antiuav300 if a.bicim == "antiuav300" else kare_dizisi)(a, rng)


if __name__ == "__main__":
    main()
