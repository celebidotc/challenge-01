"""Drone sesi var / yok sınıflandırıcısını eğitir (PC, NVIDIA GPU), en iyi modeli ONNX'e aktarır.

  python3 egitim.py --veri ~/veri/ses/hazir --cikti ~/drone/ses_model

Veri `veri_hazirla.py` çıktısıdır. Her epoch'ta eğitim örnekleri rastgele üretilir:
  * drone var : DDL eğitim oturumlarından rastgele 1 sn, rastgele 1 kanal (8 mikrofondan biri);
                %70 olasılıkla üstüne drone'suz bir ses (MUSAN) -5..20 dB SNR ile karıştırılır.
  * drone yok : MUSAN gürültü / konuşma / müzik ve Speech Commands arka plan sesinden rastgele 1 sn;
                %30 olasılıkla iki drone'suz ses karıştırılır.
Karıştırma iki sınıfta da yapıldığı için "karışık ses = drone" gibi bir kısayol oluşmaz; drone
kayıtlarının üstüne de aynı gürültüler bindiği için model ayrımı drone sesinin kendisinden yapmak
zorunda kalır. Öznitelikte ses seviyesi çıkarıldığı için (ses_ozellik.logmel) seviye de ipucu değildir.

Model seçimi yalnızca doğrulama bölümüyle (F1) yapılır. Test bölümü en sonda bir kez ölçülür.
"""
import argparse
import glob
import json
import math
import os
import sys
import time

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ses_ozellik as so  # noqa: E402

N = so.SURE
# Drone yok kaynaklarının seçilme ağırlıkları. "kendi_ortam": kendi mikrofonumuzla (INMP441) alınmış drone'suz
# kayıtlar (yalnızca eğitimde var). "sentetik": anında üretilen renkli gürültü (beyazdan kahverengiye),
# mikrofon hışırtısı ve sessiz ortamın "drone" sanılmaması için. İkisi de doğrulama/test setlerinde yoktur.
NEG_AGIRLIK = {"musan_noise": 0.30, "sc_noise": 0.05, "musan_speech": 0.20, "musan_music": 0.15,
               "kendi_ortam": 0.20, "sentetik": 0.10}
# Kendi mikrofonumuzla (INMP441) kendi drone'umuzun kaydı varsa, "drone var" örneklerinin bu oranı ondan alınır.
# DDL'deki drone'lar 20-250 m uzakta, dış ortamda; bizim drone'umuz yakında ve farklı model.
KENDI_DRONE_ORANI = 0.3
MENZIL_ARALIK = [(0, 25), (25, 50), (50, 100), (100, 150), (150, 10000)]


# ----------------------------------------------------------------------------- model
def blok(ci, co):
    return nn.Sequential(
        nn.Conv2d(ci, co, 3, padding=1, bias=False), nn.BatchNorm2d(co), nn.ReLU(inplace=True),
        nn.Conv2d(co, co, 3, padding=1, bias=False), nn.BatchNorm2d(co), nn.ReLU(inplace=True))


class SesCNN(nn.Module):
    """Giriş (B, 1, 64, 96) log-mel. Yalnızca TIDL'in desteklediği katmanlar: Conv, BN, ReLU,
    MaxPool 2x2, GlobalAveragePool, Gemm."""

    def __init__(self):
        super().__init__()
        self.govde = nn.Sequential(blok(1, 16), nn.MaxPool2d(2), blok(16, 32), nn.MaxPool2d(2),
                                   blok(32, 64), nn.MaxPool2d(2), blok(64, 128), nn.AdaptiveAvgPool2d(1))
        self.birak = nn.Dropout(0.2)
        self.cikis = nn.Linear(128, 2)

    def forward(self, x):
        return self.cikis(self.birak(torch.flatten(self.govde(x), 1)))


# ----------------------------------------------------------------------------- veri
class Havuz:
    def __init__(self, kok):
        with open(os.path.join(kok, "manifest.json"), encoding="utf-8") as f:
            self.manifest = json.load(f)
        if not self.manifest["ddl"] or not self.manifest["negatif"]:
            sys.exit("HATA: manifest.json'da DDL ya da drone yok verisi eksik; veri_hazirla.py'yi tamamlayın.")
        self.ddl = {"egitim": [], "dogrulama": [], "test": []}
        # Ses verisi belleğe alınmaz, diskten (mmap) okunur; WSL'de bellek ~3 GB.
        for k in self.manifest["ddl"]:
            self.ddl[k["bolum"]].append({
                "ad": k["ad"], "model": k["model"],
                "audio": np.load(os.path.join(kok, "ddl", k["ad"] + ".npy"), mmap_mode="r"),
                "menzil": np.load(os.path.join(kok, "ddl", k["ad"] + "_menzil.npy"))})
        self.neg = {"egitim": {}, "dogrulama": {}, "test": {}}
        for p in sorted(glob.glob(os.path.join(kok, "neg", "*.f16"))):
            kat, bolum = os.path.basename(p)[:-4].rsplit("_", 1)
            self.neg[bolum][kat] = {"ses": np.memmap(p, dtype="<f2", mode="r"),
                                    "sinir": np.load(p[:-4] + "_sinir.npy")}
        self.poz = {"egitim": {}, "dogrulama": {}, "test": {}}
        for p in sorted(glob.glob(os.path.join(kok, "poz", "*.f16"))):
            kat, bolum = os.path.basename(p)[:-4].rsplit("_", 1)
            self.poz[bolum][kat] = {"ses": np.memmap(p, dtype="<f2", mode="r"),
                                    "sinir": np.load(p[:-4] + "_sinir.npy")}
        for b in self.ddl:
            sn = sum(s["audio"].shape[1] for s in self.ddl[b]) / so.ORNEK_HIZI
            ng = {k: round(v["ses"].size / so.ORNEK_HIZI / 60, 1) for k, v in self.neg[b].items()}
            kp = {k: round(v["ses"].size / so.ORNEK_HIZI / 60, 1) for k, v in self.poz[b].items()}
            print(f"  {b}: DDL {len(self.ddl[b])} parça {sn / 60:.1f} dk | kendi drone (dk): {kp} | "
                  f"drone yok (dk): {ng}", flush=True)


def kes(ses, bas):
    x = ses[bas:bas + N].astype(np.float32)
    if x.size < N:
        x = np.pad(x, (0, N - x.size))
    return x


def renkli_gurultu(rng):
    """Güç spektrumu f^b olan gürültü, b ~ U(-2, 0.5): -2 kahverengi, -1 pembe, 0 beyaz."""
    X = np.fft.rfft(rng.standard_normal(N))
    f = np.arange(X.size, dtype=np.float64); f[0] = 1.0
    x = np.fft.irfft(X * f ** (rng.uniform(-2.0, 0.5) / 2.0), n=N).astype(np.float32)
    return x / (np.std(x) + 1e-12) * 0.01


def rastgele_kes(rng, d):
    """{'ses','sinir'} havuzundan, dosyası süresiyle orantılı seçilmiş rastgele 1 sn."""
    sinir = d["sinir"]
    uz = np.diff(sinir)
    i = rng.choice(len(uz), p=uz / uz.sum())
    bas = sinir[i] + (rng.integers(0, uz[i] - N + 1) if uz[i] > N else 0)
    x = kes(d["ses"], bas)
    if uz[i] < N:
        x[uz[i]:] = 0.0
    return x


def rastgele_negatif(rng, havuz_neg, sentetik=True):
    katlar = [k for k in NEG_AGIRLIK if k in havuz_neg or (sentetik and k == "sentetik")]
    p = np.array([NEG_AGIRLIK[k] for k in katlar])
    kat = katlar[rng.choice(len(katlar), p=p / p.sum())]
    if kat == "sentetik":
        return renkli_gurultu(rng)
    d = havuz_neg[kat]
    sinir = d["sinir"]
    uz = np.diff(sinir)
    i = rng.choice(len(uz), p=uz / uz.sum())                    # dosyayı süresiyle orantılı seç
    bas = sinir[i] + (rng.integers(0, uz[i] - N + 1) if uz[i] > N else 0)
    x = kes(d["ses"], bas)
    if uz[i] < N:
        x[uz[i]:] = 0.0                                          # sonraki dosyaya taşma
    return x


def karistir(rng, x, gurultu, snr_alt, snr_ust):
    ps, pn = float(np.mean(x ** 2)), float(np.mean(gurultu ** 2))
    if ps <= 1e-12 or pn <= 1e-12:
        return x + gurultu
    snr = rng.uniform(snr_alt, snr_ust)
    return x + gurultu * math.sqrt(ps / (pn * 10 ** (snr / 10)))


def spek_artirim(rng, lm):
    lm = lm + rng.uniform(-1.0, 1.0) * np.linspace(-1, 1, so.N_MEL, dtype=np.float32)[:, None]  # ton eğimi
    if rng.random() < 0.5:
        g = rng.integers(1, 9); b = rng.integers(0, so.N_MEL - g); lm[b:b + g] = 0.0
    if rng.random() < 0.5:
        g = rng.integers(1, 11); b = rng.integers(0, so.N_KARE - g); lm[:, b:b + g] = 0.0
    return lm


class EgitimVeri(torch.utils.data.Dataset):
    def __init__(self, havuz, adet, tohum):
        self.ddl = havuz.ddl["egitim"]
        self.neg = havuz.neg["egitim"]
        self.kendi_drone = havuz.poz["egitim"].get("kendi_drone")
        self.adet, self.tohum, self.epoch = adet, tohum, 0
        uz = np.array([s["audio"].shape[1] - N for s in self.ddl], dtype=np.float64)
        self.ddl_p = np.clip(uz, 0, None) / np.clip(uz, 0, None).sum()

    def __len__(self):
        return self.adet

    def __getitem__(self, i):
        rng = np.random.default_rng([self.tohum, self.epoch, i])
        etiket = int(rng.random() < 0.5)
        if etiket:
            if self.kendi_drone is not None and rng.random() < KENDI_DRONE_ORANI:
                x = rastgele_kes(rng, self.kendi_drone)
            else:
                s = self.ddl[rng.choice(len(self.ddl), p=self.ddl_p)]
                bas = rng.integers(0, s["audio"].shape[1] - N + 1)
                x = s["audio"][rng.integers(0, 8), bas:bas + N].astype(np.float32)
            if rng.random() < 0.7:
                x = karistir(rng, x, rastgele_negatif(rng, self.neg), -5, 20)
        else:
            x = rastgele_negatif(rng, self.neg)
            if rng.random() < 0.3:
                x = karistir(rng, x, rastgele_negatif(rng, self.neg), 0, 20)
        lm = spek_artirim(rng, so.logmel(x))
        return torch.from_numpy(lm[None]), etiket


def sabit_set(havuz, bolum, tohum, snr=None):
    """Doğrulama / test için sabit (her çalıştırmada aynı) örnekler: DDL parçalarından üst üste
    binmeyen 1 sn pencereler (kanal sırayla), drone yok tarafında aynı sayıda pencere."""
    rng = np.random.default_rng(tohum)
    X, y, meta = [], [], []
    for s in havuz.ddl[bolum]:
        for k, bas in enumerate(range(0, s["audio"].shape[1] - N + 1, N)):
            x = s["audio"][k % 8, bas:bas + N].astype(np.float32)
            if snr is not None:
                x = karistir(rng, x, rastgele_negatif(rng, havuz.neg[bolum], sentetik=False), snr, snr)
            m = s["menzil"][bas // 1600: bas // 1600 + 10]
            X.append(so.logmel(x)); y.append(1)
            meta.append({"tur": "drone", "model": s["model"], "parca": s["ad"], "menzil": float(np.mean(m))})
    n_poz = len(y)
    # drone yok: kategorilerden ağırlıklarla, dosya içinde üst üste binmeyen pencereler
    katlar = [k for k in NEG_AGIRLIK if k in havuz.neg[bolum]]
    agirlik = np.array([NEG_AGIRLIK[k] for k in katlar]); agirlik /= agirlik.sum()
    for kat, a in zip(katlar, agirlik):
        d = havuz.neg[bolum][kat]
        adaylar = [(st + j * N) for st, bt in zip(d["sinir"][:-1], d["sinir"][1:])
                   for j in range(max(1, (bt - st) // N))]
        secim = rng.choice(len(adaylar), size=min(len(adaylar), int(round(a * n_poz))), replace=False)
        for i in sorted(secim):
            bas = adaylar[i]
            sonraki = d["sinir"][np.searchsorted(d["sinir"], bas, side="right")]
            x = kes(d["ses"], bas)
            if sonraki - bas < N:
                x[sonraki - bas:] = 0.0
            X.append(so.logmel(x)); y.append(0); meta.append({"tur": kat})
    return torch.from_numpy(np.stack(X)[:, None]), np.array(y), meta


# ----------------------------------------------------------------------------- ölçüm
@torch.no_grad()
def olasiliklar(model, X, cihaz):
    model.eval()
    p = []
    for i in range(0, len(X), 512):
        p.append(torch.softmax(model(X[i:i + 512].to(cihaz)), 1)[:, 1].cpu())
    return torch.cat(p).numpy()


def metrikler(p, y, esik=0.5):
    t = p >= esik
    tp = int(np.sum(t & (y == 1))); fp = int(np.sum(t & (y == 0)))
    fn = int(np.sum(~t & (y == 1))); tn = int(np.sum(~t & (y == 0)))
    pr = tp / (tp + fp) if tp + fp else float("nan")
    rc = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * pr * rc / (pr + rc) if (tp and pr + rc) else 0.0
    # ROC AUC (Mann-Whitney): rastgele bir drone örneğinin rastgele bir drone'suz örnekten yüksek puan alma olasılığı
    poz, neg = p[y == 1], p[y == 0]
    sira = np.argsort(np.concatenate([poz, neg]), kind="mergesort")
    r = np.empty(len(sira)); r[sira] = np.arange(1, len(sira) + 1)
    # eşit puanlara ortalama sıra
    tum = np.concatenate([poz, neg])
    _, ters, say = np.unique(tum, return_inverse=True, return_counts=True)
    ort = np.bincount(ters, weights=r) / say
    r = ort[ters]
    auc = (r[:len(poz)].sum() - len(poz) * (len(poz) + 1) / 2) / (len(poz) * len(neg)) if len(poz) and len(neg) else float("nan")
    return {"esik": esik, "dogruluk": (tp + tn) / len(y), "precision": pr, "recall": rc, "f1": f1,
            "roc_auc": float(auc), "tp": tp, "fp": fp, "fn": fn, "tn": tn}


def kirilim(p, y, meta, esik):
    out = {"drone_menzile_gore_recall": {}, "drone_modeline_gore_recall": {}, "drone_yok_turune_gore_yanlis_alarm": {}}
    for a, b in MENZIL_ARALIK:
        s = [i for i, m in enumerate(meta) if m["tur"] == "drone" and a <= m["menzil"] < b]
        if s:
            out["drone_menzile_gore_recall"][f"{a}-{b if b < 10000 else ''}m"] = {"adet": len(s), "recall": float(np.mean(p[s] >= esik))}
    for mod in sorted({m.get("model") for m in meta if m["tur"] == "drone"}):
        s = [i for i, m in enumerate(meta) if m.get("model") == mod]
        out["drone_modeline_gore_recall"][mod] = {"adet": len(s), "recall": float(np.mean(p[s] >= esik))}
    for kat in sorted({m["tur"] for m in meta if m["tur"] != "drone"}):
        s = [i for i, m in enumerate(meta) if m["tur"] == kat]
        out["drone_yok_turune_gore_yanlis_alarm"][kat] = {"adet": len(s), "oran": float(np.mean(p[s] >= esik))}
    return out


def yuvarla(o):
    if isinstance(o, dict):
        return {k: yuvarla(v) for k, v in o.items()}
    if isinstance(o, float):
        return None if math.isnan(o) else round(o, 4)
    return o


# ----------------------------------------------------------------------------- ana
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--veri", required=True)
    ap.add_argument("--cikti", required=True)
    ap.add_argument("--epoch", type=int, default=30)
    ap.add_argument("--epoch-ornek", type=int, default=25600, help="her epoch'ta üretilen eğitim örneği")
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--isci", type=int, default=4)
    ap.add_argument("--tohum", type=int, default=0)
    a = ap.parse_args()

    os.makedirs(a.cikti, exist_ok=True)
    torch.manual_seed(a.tohum)
    cihaz = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Cihaz: {cihaz} {torch.cuda.get_device_name(0) if cihaz == 'cuda' else ''}", flush=True)
    print("Veri yükleniyor...", flush=True)
    havuz = Havuz(a.veri)
    Xv, yv, mv = sabit_set(havuz, "dogrulama", tohum=1)
    print(f"Doğrulama seti: {int(yv.sum())} drone, {int((1 - yv).sum())} drone yok", flush=True)

    egt = EgitimVeri(havuz, a.epoch_ornek, a.tohum)
    model = SesCNN().to(cihaz)
    print(f"Parametre sayısı: {sum(p.numel() for p in model.parameters()):,}", flush=True)
    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-3)
    adim_sayisi = a.epoch * math.ceil(a.epoch_ornek / a.batch)
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=adim_sayisi, pct_start=0.1)

    gecmis, en_iyi = [], (-1.0, None)
    for ep in range(1, a.epoch + 1):
        egt.epoch = ep
        yukleyici = torch.utils.data.DataLoader(egt, batch_size=a.batch, shuffle=False, num_workers=a.isci,
                                                drop_last=True, pin_memory=(cihaz == "cuda"))
        model.train(); t0 = time.time(); kayip_t, n = 0.0, 0
        for b, (x, y) in enumerate(yukleyici, 1):
            x, y = x.to(cihaz, non_blocking=True), y.to(cihaz, non_blocking=True)
            kayip = F.cross_entropy(model(x), y, label_smoothing=0.05)
            opt.zero_grad(set_to_none=True); kayip.backward(); opt.step(); plan.step()
            kayip_t += kayip.item() * len(y); n += len(y)
            yuzde = 100 * ((ep - 1) * len(yukleyici) + b) / (a.epoch * len(yukleyici))
            print(f"\r[%{yuzde:5.1f}] epoch {ep}/{a.epoch} adım {b}/{len(yukleyici)} kayıp {kayip_t / n:.4f}",
                  end="", flush=True)
        pv = olasiliklar(model, Xv, cihaz)
        m = metrikler(pv, yv)
        gecmis.append({"epoch": ep, "kayip": kayip_t / n, **m, "sure_sn": time.time() - t0})
        iyi = m["f1"] > en_iyi[0]
        if iyi:
            en_iyi = (m["f1"], ep)
            torch.save(model.state_dict(), os.path.join(a.cikti, "en_iyi.pt"))
        print(f"\repoch {ep}/{a.epoch} kayıp {kayip_t / n:.4f} | doğrulama F1 {m['f1']:.4f} "
              f"P {m['precision']:.4f} R {m['recall']:.4f} AUC {m['roc_auc']:.4f} "
              f"({time.time() - t0:.0f} sn){'  *en iyi*' if iyi else ''}", flush=True)
        with open(os.path.join(a.cikti, "gecmis.json"), "w", encoding="utf-8") as f:
            json.dump(yuvarla({"gecmis": gecmis}), f, ensure_ascii=False, indent=1)

    print(f"En iyi epoch: {en_iyi[1]} (doğrulama F1 {en_iyi[0]:.4f}). Test ölçülüyor (yalnızca bir kez)...", flush=True)
    model.load_state_dict(torch.load(os.path.join(a.cikti, "en_iyi.pt"), map_location=cihaz))
    pv = olasiliklar(model, Xv, cihaz)
    Xt, yt, mt = sabit_set(havuz, "test", tohum=2)
    pt = olasiliklar(model, Xt, cihaz)
    Xg, yg, mg = sabit_set(havuz, "test", tohum=3, snr=0)
    pg = olasiliklar(model, Xg, cihaz)
    sonuc = {
        "en_iyi_epoch": en_iyi[1],
        "dogrulama": metrikler(pv, yv),
        "test": metrikler(pt, yt),
        "test_kirilim": kirilim(pt, yt, mt, 0.5),
        "test_drone_0dB_gurultulu": metrikler(pg, yg),
        "not": "Eşik 0,5. Test bölümü model seçiminde kullanılmadı. 0 dB testi: test drone kayıtlarına "
               "test bölümündeki drone'suz seslerden biri eşit güçte eklendi.",
    }
    with open(os.path.join(a.cikti, "sonuc.json"), "w", encoding="utf-8") as f:
        json.dump(yuvarla(sonuc), f, ensure_ascii=False, indent=1)
    print(json.dumps(yuvarla({k: sonuc[k] for k in ("dogrulama", "test", "test_drone_0dB_gurultulu")}),
                     ensure_ascii=False, indent=1), flush=True)
    print(json.dumps(yuvarla(sonuc["test_kirilim"]), ensure_ascii=False, indent=1), flush=True)

    # ONNX (TIDL derlemesi için sabit giriş boyutu)
    model.eval().cpu()
    ornek = torch.from_numpy(so.logmel(np.zeros(N, np.float32))[None, None])
    onnx_yol = os.path.join(a.cikti, "ses_dedektor.onnx")
    ayar = dict(input_names=["logmel"], output_names=["logit"], opset_version=11)
    try:
        torch.onnx.export(model, ornek, onnx_yol, dynamo=False, **ayar)   # klasik dışa aktarıcı (sabit şekil)
    except TypeError:                                                      # eski PyTorch'ta 'dynamo' yok
        torch.onnx.export(model, ornek, onnx_yol, **ayar)
    try:
        import onnxruntime as ort
        s = ort.InferenceSession(onnx_yol, providers=["CPUExecutionProvider"])
        with torch.no_grad():
            fark = max(float(np.max(np.abs(s.run(None, {"logmel": Xt[i:i + 1].numpy()})[0] - model(Xt[i:i + 1]).numpy())))
                       for i in range(min(32, len(Xt))))
        print(f"ONNX: {onnx_yol} (PyTorch ile en büyük fark {fark:.2e})", flush=True)
    except ImportError:
        print(f"ONNX: {onnx_yol} (onnxruntime yok, karşılaştırma atlandı)", flush=True)


if __name__ == "__main__":
    main()
