#!/usr/bin/env python3
"""ModelMaker icin hazir bolunmus veri klasoru kurar (dataset.enable: False ile kullanilir).

ModelMaker'in liste halinde train/val verme modu bu surumde bolumleri yazmiyor
(instances_train.json olusmuyor). Bu betik ayni duzeni kendisi kurar:

  <proje>/dataset/train/<kaynak>_<dosya>.jpg   (sembolik baglar)
  <proje>/dataset/val/...
  <proje>/dataset/annotations/instances_train.json, instances_val.json

Birden fazla kaynak birlestirilebilir: --train ve --val tekrar verilebilir,
her biri  AD:GORUNTU_KLASORU:COCO_JSON  bicimindedir.

Ornek (deneme, kucuk alt kume):
  python3 modelmaker_veri_hazirla.py --proje ~/edgeai-tensorlab/edgeai-modelmaker/data/projects/dut_drone_deneme \
     --train dut:$HOME/veri/dut/train/img:$HOME/veri/dut/coco/train.json \
     --val   dut:$HOME/veri/dut/val/img:$HOME/veri/dut/coco/val.json --max-train 200 --max-val 100
"""
import argparse
import json
import os
import random
import shutil


def kaynak_oku(tanim):
    ad, img_dir, js = tanim.split(":", 2)
    with open(os.path.expanduser(js)) as f:
        return ad, os.path.abspath(os.path.expanduser(img_dir)), json.load(f)


def bolum_kur(tanimlar, hedef_dir, ann_yol, en_fazla, tohum):
    if os.path.isdir(hedef_dir) or os.path.islink(hedef_dir):
        shutil.rmtree(hedef_dir) if not os.path.islink(hedef_dir) else os.unlink(hedef_dir)
    os.makedirs(hedef_dir)
    images, anns = [], []
    kategoriler = None
    for tanim in tanimlar:
        ad, img_dir, coco = kaynak_oku(tanim)
        if kategoriler is None:
            kategoriler = coco["categories"]
        assert [c["name"] for c in coco["categories"]] == [c["name"] for c in kategoriler], "sinif listeleri farkli"
        by_img = {}
        for a in coco["annotations"]:
            by_img.setdefault(a["image_id"], []).append(a)
        for im in coco["images"]:
            images.append((ad, img_dir, im, by_img.get(im["id"], [])))
    if en_fazla and len(images) > en_fazla:
        random.Random(tohum).shuffle(images)
        images = images[:en_fazla]
    out_images, out_anns = [], []
    for yeni_id, (ad, img_dir, im, a_list) in enumerate(images, start=1):
        yeni_ad = f"{ad}_{os.path.basename(im['file_name'])}"
        os.symlink(os.path.join(img_dir, im["file_name"]), os.path.join(hedef_dir, yeni_ad))
        out_images.append(dict(id=yeni_id, file_name=yeni_ad, width=im["width"], height=im["height"]))
        for a in a_list:
            b = dict(a)
            b["id"] = len(out_anns) + 1
            b["image_id"] = yeni_id
            out_anns.append(b)
    os.makedirs(os.path.dirname(ann_yol), exist_ok=True)
    with open(ann_yol, "w") as f:
        json.dump(dict(info=dict(description="drone"), images=out_images, annotations=out_anns,
                       categories=kategoriler), f)
    print(f"{os.path.basename(hedef_dir)}: {len(out_images)} goruntu, {len(out_anns)} kutu -> {ann_yol}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--proje", required=True, help="ModelMaker proje klasoru (data/projects/<dataset_name>)")
    p.add_argument("--train", action="append", required=True)
    p.add_argument("--val", action="append", required=True)
    p.add_argument("--max-train", type=int, default=0)
    p.add_argument("--max-val", type=int, default=0)
    a = p.parse_args()
    ds = os.path.join(os.path.abspath(os.path.expanduser(a.proje)), "dataset")
    bolum_kur(a.train, os.path.join(ds, "train"), os.path.join(ds, "annotations", "instances_train.json"), a.max_train, 0)
    bolum_kur(a.val, os.path.join(ds, "val"), os.path.join(ds, "annotations", "instances_val.json"), a.max_val, 1)


if __name__ == "__main__":
    main()
