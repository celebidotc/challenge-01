#!/usr/bin/env python3
"""Drone dedektörü: TIDL ile derlenmiş YOLOX-tiny-lite modelini T3-GEM-O1 üzerinde çalıştırır.

İki çalışma kipi vardır:
  - "c7x": onnxruntime TIDLExecutionProvider; sinir ağının tamamı C7x/MMA hızlandırıcısında koşar.
  - "cpu": aynı ONNX modeli yalnızca ARM CPU'da (CPUExecutionProvider) koşar; karşılaştırma tablosu için.

Model klasörü (ModelMaker paketinin açılmış hali) şunları içerir:
  param.yaml, model/model.onnx, artifacts/ (TIDL derleme çıktıları)

Ön işleme ModelMaker/edgeai-benchmark derleme ayarlarıyla aynıdır: BGR görüntü, en-boy oranı korunarak
640x640'a sığdırılır, sağ/alt kenar 114 ile doldurulur ("corner" pad), ortalama 0, ölçek 1.
Çıktı: [x0, y0, x1, y1, skor] (orijinal görüntü pikselleri), skora göre azalan.
"""
import os
import time

import numpy as np

try:
    import cv2
except ImportError:  # pragma: no cover
    cv2 = None

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


def _param_oku(model_dizini):
    yol = os.path.join(model_dizini, "param.yaml")
    if yaml is None or not os.path.exists(yol):
        return {}
    with open(yol) as f:
        return yaml.safe_load(f) or {}


def _giris_boyutu(param, varsayilan=640):
    pre = param.get("preprocess", {}) if isinstance(param, dict) else {}
    for anahtar in ("crop", "resize"):
        v = pre.get(anahtar)
        if isinstance(v, (list, tuple)) and v:
            return int(v[0]), int(v[-1])
        if isinstance(v, (int, float)):
            return int(v), int(v)
    return varsayilan, varsayilan


class Dedektor:
    def __init__(self, model_dizini, kip="c7x", skor_esigi=0.3):
        import onnxruntime as ort

        self.model_dizini = os.path.abspath(model_dizini)
        self.kip = kip
        self.skor_esigi = skor_esigi
        param = _param_oku(self.model_dizini)
        self.giris_h, self.giris_w = _giris_boyutu(param)
        sess_p = param.get("session", {}) if isinstance(param, dict) else {}
        model_yolu = sess_p.get("model_path", "model/model.onnx")
        if isinstance(model_yolu, (list, tuple)):
            model_yolu = model_yolu[0]
        if not os.path.isabs(model_yolu):
            model_yolu = os.path.join(self.model_dizini, model_yolu)
        if not os.path.exists(model_yolu):
            model_yolu = os.path.join(self.model_dizini, "model", "model.onnx")
        artifacts = sess_p.get("artifacts_folder", "artifacts")
        if not os.path.isabs(artifacts):
            artifacts = os.path.join(self.model_dizini, artifacts)

        so = ort.SessionOptions()
        if kip == "c7x":
            self.oturum = ort.InferenceSession(
                model_yolu,
                providers=["TIDLExecutionProvider", "CPUExecutionProvider"],
                provider_options=[{"artifacts_folder": artifacts}, {}],
                sess_options=so)
        elif kip == "cpu":
            self.oturum = ort.InferenceSession(model_yolu, providers=["CPUExecutionProvider"], sess_options=so)
        else:
            raise ValueError(f"bilinmeyen kip: {kip}")
        if kip == "c7x" and "TIDLExecutionProvider" not in self.oturum.get_providers():
            raise RuntimeError("TIDLExecutionProvider yüklenemedi: model hızlandırıcıda çalışmıyor. "
                               "Kartta 'source /opt/t3-edgeai-env' ile onnxruntime-tidl ortamını açın.")
        giris = self.oturum.get_inputs()[0]
        self.giris_adi = giris.name
        self.giris_uint8 = "uint8" in giris.type
        if isinstance(giris.shape, (list, tuple)) and len(giris.shape) == 4 and all(isinstance(d, int) for d in giris.shape[2:]):
            self.giris_h, self.giris_w = giris.shape[2], giris.shape[3]
        self.cikis_adlari = [o.name for o in self.oturum.get_outputs()]

    def bilgi(self):
        return dict(kip=self.kip, giris=(self.giris_h, self.giris_w), giris_uint8=self.giris_uint8,
                    saglayicilar=self.oturum.get_providers(), cikislar=self.cikis_adlari)

    # --- ön işleme -------------------------------------------------------------------------
    def on_isle(self, bgr):
        h, w = bgr.shape[:2]
        olcek = min(self.giris_w / w, self.giris_h / h)
        yw, yh = int(round(w * olcek)), int(round(h * olcek))
        tuval = np.full((self.giris_h, self.giris_w, 3), 114, dtype=np.uint8)
        tuval[:yh, :yw] = cv2.resize(bgr, (yw, yh), interpolation=cv2.INTER_LINEAR)
        x = tuval.transpose(2, 0, 1)[None]  # NCHW, BGR
        x = x if self.giris_uint8 else x.astype(np.float32)
        return x, olcek

    # --- son işleme ------------------------------------------------------------------------
    @staticmethod
    def _kutulari_bul(cikislar):
        """mmdet ONNX çıkışı: dets [1,N,5] (x0,y0,x1,y1,skor) + labels [1,N]. TIDL meta-arch
        çıktısı da aynı biçimdedir; yine de son boyutu 5/6 olan diziyi arayarak sağlam davranır."""
        for c in cikislar:
            a = np.asarray(c)
            if a.ndim >= 2 and a.shape[-1] in (5, 6):
                a = a.reshape(-1, a.shape[-1]).astype(np.float32)
                if a.shape[-1] == 6:  # [x0,y0,x1,y1,skor,etiket] ya da [x0,y0,x1,y1,etiket,skor]
                    skor_sutunu = 4 if a[:, 4].max(initial=0) <= 1.0 else 5
                    a = a[:, [0, 1, 2, 3, skor_sutunu]]
                return a
        raise RuntimeError(f"kutu çıkışı bulunamadı: {[np.asarray(c).shape for c in cikislar]}")

    def calistir(self, bgr):
        """(kutular [N,5], çıkarım_ms) döndürür. çıkarım_ms yalnızca oturum çağrısının süresidir."""
        x, olcek = self.on_isle(bgr)
        t0 = time.perf_counter()
        cikislar = self.oturum.run(None, {self.giris_adi: x})
        sure_ms = (time.perf_counter() - t0) * 1000.0
        k = self._kutulari_bul(cikislar)
        k = k[k[:, 4] >= self.skor_esigi]
        k[:, :4] /= olcek
        h, w = bgr.shape[:2]
        k[:, [0, 2]] = k[:, [0, 2]].clip(0, w)
        k[:, [1, 3]] = k[:, [1, 3]].clip(0, h)
        k = k[(k[:, 2] - k[:, 0] > 0) & (k[:, 3] - k[:, 1] > 0)]
        return k[np.argsort(-k[:, 4])], sure_ms


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Tek görüntüde drone tespiti (hızlı deneme)")
    p.add_argument("--model", required=True, help="model klasörü (param.yaml, model/, artifacts/)")
    p.add_argument("--kip", default="c7x", choices=["c7x", "cpu"])
    p.add_argument("--esik", type=float, default=0.3)
    p.add_argument("--cikti", default=None, help="kutuların çizildiği görüntüyü buraya yaz")
    p.add_argument("goruntu")
    a = p.parse_args()
    d = Dedektor(a.model, a.kip, a.esik)
    print(d.bilgi())
    img = cv2.imread(a.goruntu)
    for _ in range(3):  # ısınma
        d.calistir(img)
    kutular, ms = d.calistir(img)
    print(f"{len(kutular)} tespit, çıkarım {ms:.1f} ms")
    for x0, y0, x1, y1, s in kutular[:10]:
        print(f"  drone {s:.2f}  [{x0:.0f} {y0:.0f} {x1:.0f} {y1:.0f}]")
    if a.cikti:
        for x0, y0, x1, y1, s in kutular:
            cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 255), 2)
            cv2.putText(img, f"drone {s:.2f}", (int(x0), max(0, int(y0) - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
        cv2.imwrite(a.cikti, img)
        print("yazıldı:", a.cikti)
