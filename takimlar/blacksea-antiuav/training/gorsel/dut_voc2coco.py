#!/usr/bin/env python3
"""DUT Anti-UAV (Pascal VOC XML) -> TI ModelMaker COCO JSON + yarisma test-seti bicimi.

DUT Anti-UAV tespit seti (Apache-2.0, https://github.com/wangdongdut/DUT-Anti-UAV):
  <kok>/{train,val,test}/img/*.jpg ve <kok>/{train,val,test}/xml/*.xml

Uretilenler (<kok>/coco/ altinda):
  train.json, val.json, test.json   COCO bicimi, tek sinif "drone" (id=1).
                                    file_name goruntu klasorune gore goreli.
  ozet.txt                          goruntu / kutu sayilari ve kutu boyutu dagilimi

--yolo-test <klasor> verilirse test bolumu yarisma bicimine de yazilir:
  <klasor>/siniflar.txt, goruntuler/*.jpg, etiketler/*.txt (YOLO: sinif xc yc w h, 0-1)
  --yolo-test-n ile en fazla N goruntu (varsayilan 500, sartname siniri), sabit tohumla rastgele.

Kullanim:
  python3 dut_voc2coco.py ~/veri/dut
  python3 dut_voc2coco.py ~/veri/dut --yolo-test ~/veri/test-seti-drone
"""
import argparse
import json
import os
import random
import shutil
import statistics
import xml.etree.ElementTree as ET

SINIF = "drone"


def xml_oku(yol):
    kok = ET.parse(yol).getroot()
    boyut = kok.find("size")
    w = int(float(boyut.find("width").text))
    h = int(float(boyut.find("height").text))
    kutular = []
    for obj in kok.findall("object"):
        bb = obj.find("bndbox")
        x0, y0, x1, y1 = (float(bb.find(k).text) for k in ("xmin", "ymin", "xmax", "ymax"))
        x0, y0 = max(0.0, x0), max(0.0, y0)
        x1, y1 = min(float(w), x1), min(float(h), y1)
        if x1 - x0 < 1 or y1 - y0 < 1:
            continue
        kutular.append((x0, y0, x1, y1))
    return w, h, kutular


def bolum_cevir(kok, bolum):
    img_dir = os.path.join(kok, bolum, "img")
    xml_dir = os.path.join(kok, bolum, "xml")
    images, anns, kenarlar = [], [], []
    ann_id = 1
    for i, ad in enumerate(sorted(os.listdir(img_dir)), start=1):
        if not ad.lower().endswith((".jpg", ".jpeg", ".png")):
            continue
        xml_yol = os.path.join(xml_dir, os.path.splitext(ad)[0] + ".xml")
        if not os.path.exists(xml_yol):
            print(f"UYARI: etiket yok, atlandi: {bolum}/{ad}")
            continue
        w, h, kutular = xml_oku(xml_yol)
        images.append(dict(id=i, file_name=ad, width=w, height=h))
        for x0, y0, x1, y1 in kutular:
            bw, bh = x1 - x0, y1 - y0
            anns.append(dict(id=ann_id, image_id=i, category_id=1, bbox=[x0, y0, bw, bh],
                             area=bw * bh, iscrowd=0))
            kenarlar.append(max(bw, bh) / max(w, h))
            ann_id += 1
    coco = dict(info=dict(description=f"DUT Anti-UAV {bolum} (Apache-2.0)"),
                licenses=[dict(name="Apache-2.0", url="https://github.com/wangdongdut/DUT-Anti-UAV")],
                images=images, annotations=anns,
                categories=[dict(id=1, name=SINIF, supercategory="object")])
    return coco, kenarlar


def ozet_satiri(bolum, coco, kenarlar):
    n_img, n_ann = len(coco["images"]), len(coco["annotations"])
    bos = n_img - len({a["image_id"] for a in coco["annotations"]})
    s = f"{bolum}: {n_img} goruntu, {n_ann} kutu, {bos} bos goruntu"
    if kenarlar:
        k = sorted(kenarlar)
        # 416 girise olceklenince uzun kenar kac piksel kaliyor
        px = [x * 416 for x in k]
        s += (f" | kutu uzun kenari (416 giriste px): medyan {statistics.median(px):.1f},"
              f" %10 {px[len(px)//10]:.1f}, %90 {px[len(px)*9//10]:.1f},"
              f" <8px olan kutu orani %{100*sum(p < 8 for p in px)/len(px):.0f}")
    return s


def yolo_test_yaz(kok, coco, hedef, n, tohum=0):
    img_dir = os.path.join(kok, "test", "img")
    os.makedirs(os.path.join(hedef, "goruntuler"), exist_ok=True)
    os.makedirs(os.path.join(hedef, "etiketler"), exist_ok=True)
    with open(os.path.join(hedef, "siniflar.txt"), "w") as f:
        f.write(SINIF + "\n")
    kutular = {}
    for a in coco["annotations"]:
        kutular.setdefault(a["image_id"], []).append(a["bbox"])
    secim = list(coco["images"])
    random.Random(tohum).shuffle(secim)
    secim = sorted(secim[:n], key=lambda im: im["file_name"])
    for im in secim:
        shutil.copy2(os.path.join(img_dir, im["file_name"]), os.path.join(hedef, "goruntuler", im["file_name"]))
        W, H = im["width"], im["height"]
        with open(os.path.join(hedef, "etiketler", os.path.splitext(im["file_name"])[0] + ".txt"), "w") as f:
            for x, y, w, h in kutular.get(im["id"], []):
                f.write(f"0 {(x + w/2)/W:.6f} {(y + h/2)/H:.6f} {w/W:.6f} {h/H:.6f}\n")
    print(f"test-seti yazildi: {hedef} ({len(secim)} goruntu)")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("kok", help="DUT klasoru (train/ val/ test/ iceren)")
    p.add_argument("--yolo-test", default=None)
    p.add_argument("--yolo-test-n", type=int, default=500)
    a = p.parse_args()
    kok = os.path.abspath(os.path.expanduser(a.kok))
    cikti = os.path.join(kok, "coco")
    os.makedirs(cikti, exist_ok=True)
    satirlar = []
    for bolum in ("train", "val", "test"):
        coco, kenarlar = bolum_cevir(kok, bolum)
        with open(os.path.join(cikti, f"{bolum}.json"), "w") as f:
            json.dump(coco, f)
        satirlar.append(ozet_satiri(bolum, coco, kenarlar))
        print(satirlar[-1])
        if bolum == "test" and a.yolo_test:
            yolo_test_yaz(kok, coco, os.path.abspath(os.path.expanduser(a.yolo_test)), a.yolo_test_n)
    with open(os.path.join(cikti, "ozet.txt"), "w") as f:
        f.write("\n".join(satirlar) + "\n")


if __name__ == "__main__":
    main()
