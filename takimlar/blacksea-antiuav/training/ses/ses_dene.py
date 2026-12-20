"""Eğitilmiş ses modelini herhangi bir kayıt üzerinde dener (PC ya da kart, onnxruntime CPU).

  python3 ses_dene.py --model ~/drone/ses_model/ses_dedektor.onnx kayit1.wav kayit2.m4a

Kayıt 16 kHz tek kanala çevrilir (WAV doğrudan okunur; m4a/mp3 gibi biçimler için ffmpeg gerekir),
0,5 sn adımla 1 sn'lik pencerelere bölünür ve her pencere için drone olasılığı yazılır. Telefon ya da
INMP441 kaydı gibi modelin hiç görmediği bir kayıt düzeneğinde hızlı bir sağlama içindir; jüriye
sunulan metrik değildir.
"""
import argparse
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ses_ozellik as so  # noqa: E402


def oku(yol):
    if yol.lower().endswith(".wav"):
        from veri_hazirla import wav_oku, yeniden_ornekle
        x, hz = wav_oku(yol)
        return yeniden_ornekle(x.mean(axis=1), hz)
    try:
        ham = subprocess.run(["ffmpeg", "-v", "error", "-i", yol, "-ac", "1", "-ar", str(so.ORNEK_HIZI),
                              "-f", "s16le", "-"], check=True, capture_output=True).stdout
    except FileNotFoundError:
        sys.exit("HATA: WAV olmayan dosyalar için ffmpeg gerekli: sudo apt install -y ffmpeg")
    return np.frombuffer(ham, dtype="<i2").astype(np.float32) / 32768.0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dosyalar", nargs="+")
    ap.add_argument("--model", required=True)
    ap.add_argument("--esik", type=float, default=0.5)
    ap.add_argument("--adim", type=float, default=0.5, help="pencere adımı (sn)")
    ap.add_argument("--atla", type=float, default=0.0,
                    help="kaydın başından atlanacak süre (sn); INMP441 kayıtlarında ilk ~1 sn DC oturma geçişi var")
    a = ap.parse_args()

    import onnxruntime as ort
    s = ort.InferenceSession(a.model, providers=["CPUExecutionProvider"])
    adim = int(a.adim * so.ORNEK_HIZI)
    for yol in a.dosyalar:
        x = oku(yol)[int(a.atla * so.ORNEK_HIZI):]
        if x.size < so.SURE:
            print(f"{yol}: 1 saniyeden kısa, atlandı")
            continue
        olas = []
        for bas in range(0, x.size - so.SURE + 1, adim):
            lm = so.logmel(x[bas:bas + so.SURE])[None, None]
            logit = s.run(None, {"logmel": lm})[0][0]
            e = np.exp(logit - logit.max())
            olas.append(float(e[1] / e.sum()))
        olas = np.array(olas)
        seviye = 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
        print(f"\n{yol}: {x.size / so.ORNEK_HIZI:.1f} sn, seviye {seviye:.1f} dBFS, {len(olas)} pencere")
        satir = []
        for i, p in enumerate(olas):
            satir.append(f"{i * a.adim:5.1f}s {p:.2f}{'*' if p >= a.esik else ' '}")
            if len(satir) == 6:
                print("   ".join(satir)); satir = []
        if satir:
            print("   ".join(satir))
        print(f"ÖZET: drone dediği pencere {np.mean(olas >= a.esik) * 100:.0f}% "
              f"(eşik {a.esik}), ortalama olasılık {olas.mean():.2f}, en yüksek {olas.max():.2f}")


if __name__ == "__main__":
    main()
