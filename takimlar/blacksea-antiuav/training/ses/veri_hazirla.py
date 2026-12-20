"""Ses modeli verisini hazırlar (PC'de, bir kez çalıştırılır).

Girdi:
  --ddl    DDL gerçek kayıtları (MLSP_2022_Real_Data.zip açılmış hali, içinde oturum klasörleri)
  --musan  MUSAN kök klasörü (içinde noise/ music/ speech/)
  --sc     (isteğe bağlı) Speech Commands v0.02 _background_noise_ klasörü
Çıktı (--cikti):
  ddl/<oturum>_<parca>.npy         (8, N) float16, 16 kHz, 8 mikrofon
  ddl/<oturum>_<parca>_menzil.npy  her 100 ms için drone uzaklığı (m)
  neg/<kategori>_<bolum>.f16       birleştirilmiş tek kanal ses, ham float16 (little-endian), 16 kHz
  neg/<kategori>_<bolum>_sinir.npy dosya başlangıçları (+ toplam uzunluk)
  Eğitim bu dosyaları belleğe almadan diskten (mmap) okur.
  manifest.json              hangi oturum/dosya hangi bölümde, süreler

Bölme kuralları (test verisi eğitimde ve model seçiminde hiç kullanılmaz):
  * DDL oturum bazında bölünür; aynı kaydın parçaları iki bölüme düşmez. Bölme aşağıda sabittir
    ve iki drone modelini ve farklı uzaklıkları her bölümde temsil edecek şekilde seçilmiştir.
  * MUSAN ve Speech Commands dosya bazında, dosya yolunun MD5 özetine göre bölünür (sabit, tohumsuz).
"""
import argparse
import collections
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
BLOK = 300  # DDL okuma bloğu (dosya sayısı)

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
    toplam_atlanan = collections.Counter()
    for eski in glob.glob(os.path.join(cikti, "ddl", "*.npy")):    # önceki (yarım) çalıştırmanın çıktıları
        os.remove(eski)
    for oi, otr in enumerate(oturumlar):
        bolum = "dogrulama" if otr in DDL_DOGRULAMA else ("test" if otr in DDL_TEST else "egitim")
        kayitlar, atlanan = [], collections.Counter()
        for f in os.listdir(os.path.join(kok, otr)):
            m = DDL_DESEN.match(f)
            if not m:
                sys.exit(f"HATA: dosya adı beklenen biçimde değil: {otr}/{f}")
            if m.group(7) != "R":
                sys.exit(f"HATA: gerçek kayıt beklenirken sentetik dosya: {otr}/{f}")
            with wave.open(os.path.join(kok, otr, f), "rb") as w:
                bicim = (w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes())
            try:
                menzil, irtifa = int(m.group(4)), int(m.group(5))
            except ValueError:
                menzil, irtifa = -1, -1
            # Atlanan dosyalar (arşivde doğrulandı, bkz. README):
            #  * 100 ms / 96 kHz / 8 kanal / 32 bit olmayanlar: 3.945 boş (yalnız başlık) dosya ve ~20 adet
            #    uzun ya da kısa dosya. Uzun dosyaların oturum içindeki zamanı belirsiz.
            #  * İrtifası 5 m ve altı ya da okunamayan (eksi) dosyalar: drone yerde / kalkış-iniş;
            #    motorun çalıştığı garanti değil, "drone var" etiketi şüpheli.
            if bicim != (96000, 8, 4, 9600):
                neden = "bos" if bicim[3] == 0 else "uzunluk_100ms_degil"
            elif irtifa <= 5:
                neden = "irtifa_5m_alti"
            else:
                neden = None
            if neden:
                atlanan[neden] += 1
            kayitlar.append((int(m.group(9)), m.group(2), menzil, f, neden))
        kayitlar.sort()
        modeller = sorted({k[1] for k in kayitlar})
        if len(modeller) != 1:
            sys.exit(f"HATA: {otr} oturumunda birden fazla drone modeli var: {modeller}")
        for k, v in atlanan.items():
            toplam_atlanan[k] += v
        # Sıra numarası kesintisiz ve dosyaları geçerli olan parçaları birleştir; sıra boşluğunda ya da
        # atlanan bir dosyada kayıt bölünür (araya ses eklenmez, iki yanı birleştirilmez).
        parcalar, simdiki, onceki_sira = [], [], None
        for k in kayitlar:
            if k[4] is not None or (onceki_sira is not None and k[0] - onceki_sira != 1):
                if simdiki:
                    parcalar.append(simdiki)
                simdiki = []
            if k[4] is None:
                simdiki.append(k)
            onceki_sira = k[0]
        if simdiki:
            parcalar.append(simdiki)
        for pi, parca in enumerate(parcalar):
            # Bellek için (WSL'de ~3 GB): parça BLOK (300) dosyalık bloklar halinde okunur, her blok iki
            # yanındaki birer dosyayla (100 ms) birlikte yeniden örneklenir ve kenarlar atılır.
            # Böylece sonuç, tüm parçayı tek seferde yeniden örneklemekle aynıdır (blok sınırında bozulma yok).
            ad = f"{otr}_{pi}"
            n_dosya = len(parca)
            hedef = np.lib.format.open_memmap(os.path.join(cikti, "ddl", ad + ".npy"), mode="w+",
                                              dtype=np.float16, shape=(8, n_dosya * 1600))
            for j0 in range(0, n_dosya, BLOK):
                j1 = min(n_dosya, j0 + BLOK)
                a0, a1 = max(0, j0 - 1), min(n_dosya, j1 + 1)
                ham = np.empty(((a1 - a0) * 9600, 8), dtype=np.int32)
                for j in range(a0, a1):
                    f = parca[j][3]
                    with wave.open(os.path.join(kok, otr, f), "rb") as w:
                        ham[(j - a0) * 9600:(j - a0 + 1) * 9600] = np.frombuffer(w.readframes(9600), dtype="<i4").reshape(9600, 8)
                for c in range(8):
                    y = yeniden_ornekle(ham[:, c].astype(np.float32) / 2147483648.0, 96000)
                    bas = (j0 - a0) * 1600
                    hedef[c, j0 * 1600:j1 * 1600] = y[bas:bas + (j1 - j0) * 1600].astype(np.float16)
                del ham
            hedef.flush()
            del hedef
            np.save(os.path.join(cikti, "ddl", ad + "_menzil.npy"), np.array([k[2] for k in parca], dtype=np.int16))
            sure = n_dosya * 1600 / ORNEK_HIZI
            toplam[bolum] += sure
            manifest["ddl"].append({"ad": ad, "oturum": otr, "bolum": bolum, "model": modeller[0],
                                    "sure_sn": round(sure, 1), "dosya_sayisi": len(parca),
                                    "menzil_min": int(min(k[2] for k in parca)),
                                    "menzil_max": int(max(k[2] for k in parca))})
        print(f"[DDL {oi + 1}/{len(oturumlar)}] {otr} {modeller[0]} {bolum}: {len(kayitlar)} dosya, "
              f"{sum(len(p) for p in parcalar)} kullanıldı, {len(parcalar)} parça, atlanan {dict(atlanan)}", flush=True)
    print("DDL süre (sn):", {k: round(v) for k, v in toplam.items()}, "| atlanan dosya:", dict(toplam_atlanan), flush=True)
    manifest["ddl_atlanan"] = dict(toplam_atlanan)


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
            yol = os.path.join(cikti, "neg", f"{kat}_{bolum}.f16")
            sinir, adlar, n = [], [], 0
            with open(yol, "wb") as cik:                  # belleğe toplamadan diske ekle
                for goreli, tam in liste:
                    if ust_ornek is not None and n >= ust_ornek:
                        break
                    x, hz = wav_oku(tam)
                    x = yeniden_ornekle(x.mean(axis=1), hz)
                    if x.size == 0:
                        continue
                    sinir.append(n)
                    adlar.append(goreli)
                    cik.write(x.astype("<f2").tobytes())
                    n += x.size
            if not adlar:
                os.remove(yol)
                print(f"  {kat}/{bolum}: dosya yok", flush=True)
                continue
            np.save(os.path.join(cikti, "neg", f"{kat}_{bolum}_sinir.npy"), np.array(sinir + [n], dtype=np.int64))
            manifest["negatif"].append({"kategori": kat, "bolum": bolum, "dosya_sayisi": len(adlar),
                                        "sure_sn": round(n / ORNEK_HIZI, 1), "dosyalar": adlar})
            print(f"  {kat}/{bolum}: {len(adlar)} dosya, {n / ORNEK_HIZI / 60:.1f} dk", flush=True)


def kendi_hazirla(klasor, cikti, manifest, son_kes, bas_atla=1.5, kategori="kendi_ortam", alt="neg",
                  anahtar="negatif"):
    """Kendi mikrofonumuzla (INMP441) alınmış kayıtlar: hepsi eğitim bölümüne.
    Varsayılan: drone'suz kayıtlar ('kendi_ortam', neg/). kategori='kendi_drone', alt='poz',
    anahtar='pozitif' ile drone çalışırken alınmış kayıtlar (drone var sınıfı).

    INMP441'in ilk ~1 sn'sinde DC oturma geçişi olduğu için her kaydın başından ``bas_atla`` sn atılır.
    ``son_kes``: {dosya_adı: saniye} kaydın sonundan atılacak süre. İki kanalın ortalaması alınır.
    Bu kayıtlar yalnızca eğitimde kullanılır; gerçek mikrofon testi ayrı bir kayıtla yapılır.
    """
    os.makedirs(os.path.join(cikti, alt), exist_ok=True)
    dosyalar = sorted(glob.glob(os.path.join(klasor, "*.wav")))
    if not dosyalar:
        sys.exit(f"HATA: {klasor} içinde WAV yok")
    bilinmeyen = set(son_kes) - {os.path.basename(d) for d in dosyalar}
    if bilinmeyen:
        sys.exit(f"HATA: --son-kes içindeki dosya(lar) bulunamadı: {sorted(bilinmeyen)}")
    yol = os.path.join(cikti, alt, f"{kategori}_egitim.f16")
    sinir, adlar, n = [], [], 0
    with open(yol, "wb") as cik:
        for d in dosyalar:
            ad = os.path.basename(d)
            x, hz = wav_oku(d)
            x = x[int(bas_atla * hz): x.shape[0] - int(son_kes.get(ad, 0) * hz)]
            x = yeniden_ornekle(x.mean(axis=1), hz)
            sinir.append(n); adlar.append(ad)
            cik.write(x.astype("<f2").tobytes())
            n += x.size
            print(f"  {kategori}/egitim: {ad} {x.size / ORNEK_HIZI:.1f} sn", flush=True)
    np.save(os.path.join(cikti, alt, f"{kategori}_egitim_sinir.npy"), np.array(sinir + [n], dtype=np.int64))
    manifest.setdefault(anahtar, [])
    manifest[anahtar] = [k for k in manifest[anahtar] if k["kategori"] != kategori]
    manifest[anahtar].append({"kategori": kategori, "bolum": "egitim", "dosya_sayisi": len(adlar),
                                "sure_sn": round(n / ORNEK_HIZI, 1), "dosyalar": adlar,
                                "bas_atla_sn": bas_atla, "son_kes_sn": son_kes})


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ddl", default=None)
    ap.add_argument("--musan", default=None)
    ap.add_argument("--kendi", default=None, help="kendi mikrofonumuzla drone'suz kayıtlar (WAV klasörü)")
    ap.add_argument("--kendi-drone", default=None,
                    help="kendi mikrofonumuzla drone çalışırken alınmış kayıtlar (WAV klasörü), drone var sınıfı")
    ap.add_argument("--son-kes", nargs="*", default=[], metavar="DOSYA=SN",
                    help="kendi kayıtlarının sonundan atılacak süre, ör. egitim_muzik.wav=5")
    ap.add_argument("--yalniz", choices=["hepsi", "ddl", "negatif", "kendi"], default="hepsi",
                    help="yalnızca bir kısmı hazırla (ör. MUSAN inerken DDL); manifest.json'daki diğer kısım korunur")
    ap.add_argument("--sc", default=None)
    ap.add_argument("--cikti", required=True)
    a = ap.parse_args()
    t0 = time.time()
    os.makedirs(a.cikti, exist_ok=True)
    mpath = os.path.join(a.cikti, "manifest.json")
    manifest = {"ornek_hizi": ORNEK_HIZI, "ddl": [], "negatif": [],
                "ddl_dogrulama": DDL_DOGRULAMA, "ddl_test": DDL_TEST}
    if a.yalniz != "hepsi" and os.path.exists(mpath):
        with open(mpath, encoding="utf-8") as f:
            eski = json.load(f)
        if a.yalniz == "kendi":
            manifest = eski
        else:
            diger = "ddl" if a.yalniz == "negatif" else "negatif"
            manifest[diger] = eski[diger]
            if diger == "ddl" and "ddl_atlanan" in eski:
                manifest["ddl_atlanan"] = eski["ddl_atlanan"]

    if a.yalniz in ("hepsi", "negatif"):
        if not a.musan:
            sys.exit("HATA: --musan gerekli")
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
        for k in ("noise", "music", "speech"):
            MUSAN_UST_SINIR_SAAT["musan_" + k] = MUSAN_UST_SINIR_SAAT[k]
        print("Negatif (drone yok) veri hazırlanıyor...", flush=True)
        negatif_hazirla(kat, a.cikti, manifest)

    if a.yalniz == "negatif" and os.path.exists(mpath):
        # MUSAN yeniden hazırlanırken önceden eklenmiş kendi kayıtlarımız manifestte kalsın
        manifest["negatif"] += [k for k in eski["negatif"] if k["kategori"] == "kendi_ortam"]

    son_kes = {}
    for t in a.son_kes:
        ad, sn = t.split("=")
        son_kes[ad] = float(sn)
    if a.yalniz in ("hepsi", "kendi") and a.kendi:
        print("Kendi mikrofon kayıtları (drone yok) hazırlanıyor...", flush=True)
        kendi_hazirla(a.kendi, a.cikti, manifest, {k: v for k, v in son_kes.items()
                                                    if os.path.exists(os.path.join(a.kendi, k))})
    if a.yalniz in ("hepsi", "kendi") and a.kendi_drone:
        print("Kendi mikrofon kayıtları (drone var) hazırlanıyor...", flush=True)
        kendi_hazirla(a.kendi_drone, a.cikti, manifest, {k: v for k, v in son_kes.items()
                                                          if os.path.exists(os.path.join(a.kendi_drone, k))},
                      kategori="kendi_drone", alt="poz", anahtar="pozitif")
    if a.yalniz == "kendi" and not (a.kendi or a.kendi_drone):
        sys.exit("HATA: --kendi ya da --kendi-drone gerekli")

    if a.yalniz in ("hepsi", "ddl"):
        if not a.ddl:
            sys.exit("HATA: --ddl gerekli")
        print("DDL hazırlanıyor (96 kHz -> 16 kHz)...", flush=True)
        ddl_hazirla(a.ddl, a.cikti, manifest)

    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"Bitti: {a.cikti} ({(time.time() - t0) / 60:.1f} dk)", flush=True)


if __name__ == "__main__":
    main()
