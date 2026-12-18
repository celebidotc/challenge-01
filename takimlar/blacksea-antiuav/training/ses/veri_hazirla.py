"""Ses modeli verisini hazırlar (PC'de, bir kez çalıştırılır).

Girdi:
  --ddl    DDL gerçek kayıtları (MLSP_2022_Real_Data.zip açılmış hali, içinde oturum klasörleri)
  --musan  MUSAN kök klasörü (içinde noise/ music/ speech/)
  --sc     (isteğe bağlı) Speech Commands v0.02 _background_noise_ klasörü
Çıktı (--cikti):
  ddl/<oturum>_<parca>.npz   audio: (8, N) float16, 16 kHz; menzil: her 100 ms için uzaklık (m)
  neg/<kategori>_<bolum>.npz ses: birleştirilmiş float16, 16 kHz; sinir: dosya başlangıçları
  manifest.json              hangi oturum/dosya hangi bölümde, süreler

Bölme kuralları (test verisi eğitimde ve model seçiminde hiç kullanılmaz):
  * DDL oturum bazında bölünür; aynı kaydın parçaları iki bölüme düşmez. Bölme aşağıda sabittir
    ve iki drone modelini ve farklı uzaklıkları her bölümde temsil edecek şekilde seçilmiştir.
  * MUSAN ve Speech Commands dosya bazında, dosya yolunun MD5 özetine göre bölünür (sabit, tohumsuz).
"""
import argparse
import glob
import hashlib
import json
import os
import re
import sys
import time
import wave

import numpy as np
from scipy.signal import resample_poly

ORNEK_HIZI = 16000

# DDL oturum bölmesi. Kalan bütün oturumlar eğitim.
DDL_DOGRULAMA = ["290321-T006", "310321-T011", "310321-T013", "310321-T019", "310321-T035"]
DDL_TEST = ["290321-T007", "310321-T008", "310321-T014", "310321-T021", "310321-T027", "310321-T034"]

# Dosya adı: zaman(14) model(4) yön(3) uzaklık(3) irtifa(3) sıcaklık(4) tür(1) oturum - sıra(6)
# İrtifa alanı iniş anında "0-0" gibi eksi işaret içerebildiği için serbest bırakıldı.
DDL_DESEN = re.compile(r"^(\d{14})(MINI|PRO4|XXXX)(.{3})(.{3})(.{3})(.{4})([RS])(.+)-(\d{6})\.wav$")

# MUSAN'da kategori başına bölüm süresi üst sınırı (saat). noise tamamı alınır (~6 saat).
MUSAN_UST_SINIR_SAAT = {
    "noise": {"egitim": None, "dogrulama": None, "test": None},
    "music": {"egitim": 4.0, "dogrulama": 0.5, "test": 0.5},
    "speech": {"egitim": 4.0, "dogrulama": 0.5, "test": 0.5},
}


def ozet_bolum(yol):
    """Dosya yolundan sabit bölüm: %70 eğitim, %15 doğrulama, %15 test."""
    v = int(hashlib.md5(yol.encode("utf-8")).hexdigest(), 16) % 100
    return "egitim" if v < 70 else ("dogrulama" if v < 85 else "test")


def wav_oku(yol):
    """(örnek, kanal) float32 [-1, 1] ve örnekleme hızı döndürür."""
    with wave.open(yol, "rb") as w:
        hz, kanal, genislik, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        ham = w.readframes(n)
    if genislik == 2:
        x = np.frombuffer(ham, dtype="<i2").astype(np.float32) / 32768.0
    elif genislik == 4:
        x = np.frombuffer(ham, dtype="<i4").astype(np.float32) / 2147483648.0
    elif genislik == 3:
        b = np.frombuffer(ham, dtype=np.uint8).reshape(-1, 3)
        x = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        x = np.where(x >= 1 << 23, x - (1 << 24), x).astype(np.float32) / 8388608.0
    else:
        raise ValueError(f"{yol}: desteklenmeyen örnek genişliği {genislik}")
    return x.reshape(-1, kanal), hz


def yeniden_ornekle(x, hz):
    if hz == ORNEK_HIZI:
        return x
    from math import gcd
    g = gcd(hz, ORNEK_HIZI)
    return resample_poly(x, ORNEK_HIZI // g, hz // g, axis=0).astype(np.float32)


def ddl_hazirla(kok, cikti, manifest):
    os.makedirs(os.path.join(cikti, "ddl"), exist_ok=True)
    oturumlar = sorted(d for d in os.listdir(kok) if os.path.isdir(os.path.join(kok, d)))
    bilinmeyen = set(DDL_DOGRULAMA + DDL_TEST) - set(oturumlar)
    if bilinmeyen:
        sys.exit(f"HATA: bölmede adı geçen oturum(lar) bulunamadı: {sorted(bilinmeyen)}")
    toplam = {"egitim": 0.0, "dogrulama": 0.0, "test": 0.0}
    for oi, otr in enumerate(oturumlar):
        bolum = "dogrulama" if otr in DDL_DOGRULAMA else ("test" if otr in DDL_TEST else "egitim")
        kayitlar = []
        for f in os.listdir(os.path.join(kok, otr)):
            m = DDL_DESEN.match(f)
            if not m:
                sys.exit(f"HATA: dosya adı beklenen biçimde değil: {otr}/{f}")
            if m.group(7) != "R":
                sys.exit(f"HATA: gerçek kayıt beklenirken sentetik dosya: {otr}/{f}")
            try:
                menzil = int(m.group(4))
            except ValueError:
                menzil = -1
            kayitlar.append((int(m.group(9)), m.group(2), menzil, f))
        kayitlar.sort()
        modeller = sorted({k[1] for k in kayitlar})
        if len(modeller) != 1:
            sys.exit(f"HATA: {otr} oturumunda birden fazla drone modeli var: {modeller}")
        # Sıra numarası kesintisiz olan parçaları birleştir; boşlukta yeni parça başlat.
        parcalar, simdiki = [], [kayitlar[0]]
        for onceki, k in zip(kayitlar, kayitlar[1:]):
            if k[0] - onceki[0] != 1:
                parcalar.append(simdiki)
                simdiki = []
            simdiki.append(k)
        parcalar.append(simdiki)
        for pi, parca in enumerate(parcalar):
            # Bellek için: tüm parçayı tek bir int32 diziye oku, sonra kanal kanal yeniden örnekle.
            # (Dosyaları tek tek yeniden örneklemek her 100 ms'de sınır bozulması yaratırdı.)
            ham = np.empty((len(parca) * 9600, 8), dtype=np.int32)
            for j, (_, _, _, f) in enumerate(parca):
                with wave.open(os.path.join(kok, otr, f), "rb") as w:
                    if (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()) != (96000, 8, 4, 9600):
                        sys.exit(f"HATA: {otr}/{f} beklenen 96 kHz, 8 kanal, 32 bit, 9600 örnek değil")
                    ham[j * 9600:(j + 1) * 9600] = np.frombuffer(w.readframes(9600), dtype="<i4").reshape(9600, 8)
            x16 = np.stack([yeniden_ornekle(ham[:, c].astype(np.float32) / 2147483648.0, 96000)
                            for c in range(8)], axis=1)                          # (N, 8)
            del ham
            ad = f"{otr}_{pi}"
            np.savez(os.path.join(cikti, "ddl", ad + ".npz"),
                     audio=x16.T.astype(np.float16),
                     menzil=np.array([k[2] for k in parca], dtype=np.int16),
                     model=np.array(modeller[0]))
            sure = x16.shape[0] / ORNEK_HIZI
            toplam[bolum] += sure
            manifest["ddl"].append({"ad": ad, "oturum": otr, "bolum": bolum, "model": modeller[0],
                                    "sure_sn": round(sure, 1), "dosya_sayisi": len(parca),
                                    "menzil_min": int(min(k[2] for k in parca)),
                                    "menzil_max": int(max(k[2] for k in parca))})
        print(f"[DDL {oi + 1}/{len(oturumlar)}] {otr} {modeller[0]} {bolum}: {len(kayitlar)} dosya, "
              f"{len(parcalar)} parça", flush=True)
    print("DDL süre (sn):", {k: round(v) for k, v in toplam.items()}, flush=True)


def negatif_hazirla(kategori_dosyalari, cikti, manifest):
    """kategori_dosyalari: {kategori: [(goreli_yol, tam_yol), ...]}"""
    os.makedirs(os.path.join(cikti, "neg"), exist_ok=True)
    for kat, dosyalar in kategori_dosyalari.items():
        bolumler = {"egitim": [], "dogrulama": [], "test": []}
        for goreli, tam in dosyalar:
            bolumler[ozet_bolum(goreli)].append((goreli, tam))
        for bolum, liste in bolumler.items():
            # Sabit sıra: yolun özetine göre (rastgele görünür ama tohumdan bağımsız, tekrarlanabilir).
            liste.sort(key=lambda t: hashlib.md5(("sira:" + t[0]).encode()).hexdigest())
            ust = MUSAN_UST_SINIR_SAAT.get(kat, {}).get(bolum)
            ust_ornek = None if ust is None else int(ust * 3600 * ORNEK_HIZI)
            parcalar, sinir, adlar, n = [], [], [], 0
            for goreli, tam in liste:
                if ust_ornek is not None and n >= ust_ornek:
                    break
                x, hz = wav_oku(tam)
                x = yeniden_ornekle(x.mean(axis=1, keepdims=True), hz)[:, 0]
                if x.size == 0:
                    continue
                sinir.append(n)
                adlar.append(goreli)
                parcalar.append(x.astype(np.float16))
                n += x.size
            if not parcalar:
                print(f"  {kat}/{bolum}: dosya yok", flush=True)
                continue
            np.savez(os.path.join(cikti, "neg", f"{kat}_{bolum}.npz"),
                     ses=np.concatenate(parcalar), sinir=np.array(sinir + [n], dtype=np.int64))
            manifest["negatif"].append({"kategori": kat, "bolum": bolum, "dosya_sayisi": len(adlar),
                                        "sure_sn": round(n / ORNEK_HIZI, 1), "dosyalar": adlar})
            print(f"  {kat}/{bolum}: {len(adlar)} dosya, {n / ORNEK_HIZI / 60:.1f} dk", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ddl", required=True)
    ap.add_argument("--musan", required=True)
    ap.add_argument("--sc", default=None)
    ap.add_argument("--cikti", required=True)
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.cikti, exist_ok=True)
    manifest = {"ornek_hizi": ORNEK_HIZI, "ddl": [], "negatif": [],
                "ddl_dogrulama": DDL_DOGRULAMA, "ddl_test": DDL_TEST}

    kat = {}
    for k in ("noise", "music", "speech"):
        kd = os.path.join(a.musan, k)
        if not os.path.isdir(kd):
            sys.exit(f"HATA: MUSAN klasörü eksik: {kd}")
        kat["musan_" + k] = [(os.path.relpath(p, a.musan), p)
                             for p in sorted(glob.glob(os.path.join(kd, "**", "*.wav"), recursive=True))]
        print(f"MUSAN {k}: {len(kat['musan_' + k])} dosya", flush=True)
    if a.sc:
        kat["sc_noise"] = [("sc/" + os.path.basename(p), p) for p in sorted(glob.glob(os.path.join(a.sc, "*.wav")))]
        print(f"Speech Commands arka plan: {len(kat['sc_noise'])} dosya", flush=True)
    # Üst sınır tablosu MUSAN adlarıyla eşleşsin
    for k in ("noise", "music", "speech"):
        MUSAN_UST_SINIR_SAAT["musan_" + k] = MUSAN_UST_SINIR_SAAT[k]

    print("Negatif (drone yok) veri hazırlanıyor...", flush=True)
    negatif_hazirla(kat, a.cikti, manifest)
    print("DDL hazırlanıyor (96 kHz -> 16 kHz)...", flush=True)
    ddl_hazirla(a.ddl, a.cikti, manifest)

    with open(os.path.join(a.cikti, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"Bitti: {a.cikti} ({(time.time() - t0) / 60:.1f} dk)", flush=True)


if __name__ == "__main__":
    main()
