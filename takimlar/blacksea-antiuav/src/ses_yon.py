"""İki mikrofonlu ses yönü kestirimi (GCC-PHAT) ve pan servosu komutu.

Bu modül donanımdan bağımsızdır: yalnızca numpy kullanır, ses okumaz ve servoyu
kendisi sürmez. Canlı kullanım için ``ses_yon_servo.py`` betiğine, servo sürücüsü
için ``servo_pwm.py`` dosyasına bakın.

Akış (her ses bloğu için):

    ham S32_LE baytları --> s32_to_float() --> (n, 2) dizisi, değerler [-1, 1]
    --> SesYonKestirici.isle(blok)
          1. kanal takası: fiziksel SOL ve SAĞ mikrofon sırasına getirir
          2. kazanç eşitleme: iki kanalın seviyesini eşitler
          3. sessizlik eşiği: blok gürültü tabanının yeterince üstünde değilse yön üretmez
          4. GCC-PHAT: sol ve sağ mikrofon arasındaki varış zamanı farkı (tau)
          5. tau --> açı: asin(tau * c / d)
    --> AciYumusatici.guncelle(aci) (medyan + üstel ortalama + hız sınırı)
    --> PanServoEsleme.servo_acisi(aci) --> servo açısı (0-180) --> darbe genişliği

Açı kuralı: 0 derece dizinin tam önü, POZİTİF açı SAĞ, negatif açı SOL. İki mikrofonlu
dizi önü ve arkayı ayırt edemez; arkadan gelen ses aynanın öndeki karşılığı gibi görünür.

Doğrulanmış kartlama (T3 Gemstone O1, ALSA hw:0,0, stereo S32_LE 44100 Hz):
    kanal 0 (sol slot) = mikrofon 1, fiziksel olarak SAĞDA
    kanal 1 (sağ slot) = mikrofon 2, fiziksel olarak SOLDA
    kanal seviyeleri arasındaki oran denemeden denemeye değişti (kanal 1 / kanal 0: 16 Aralık'ta
    ~0,7; 20 Aralık'taki iki denemede ~1,4 ve ~0,5). Sabit bir mikrofon farkı görülmediği için
    kazanç düzeltmesi yapılmaz. GCC-PHAT faz farkına baktığı için yön zaten seviyeden etkilenmez.
Bu yüzden varsayılanlar ``kanal_takas=True`` ve ``kazanclar=(1.0, 1.0)`` şeklindedir.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Optional, Sequence, Tuple

import numpy as np

SES_HIZI_M_S = 343.0  # yaklaşık 20 °C hava


# ---------------------------------------------------------------------------
# Ham ses dönüşümü
# ---------------------------------------------------------------------------

def s32_to_float(ham: bytes, kanal_sayisi: int = 2) -> np.ndarray:
    """ALSA S32_LE (iç içe kanallı) baytlarını (n, kanal) float32 dizisine çevirir.

    INMP441 24 bit veri verir ve bu veri 32 bitlik örneğin üst bitlerindedir; alt 8 bit
    atılır (>> 8) ve sonuç 2**23 ile bölünerek [-1, 1) aralığına getirilir.
    """
    ornek_bayt = 4 * kanal_sayisi
    tam = len(ham) - (len(ham) % ornek_bayt)
    x = np.frombuffer(ham[:tam], dtype="<i4")
    x = (x >> 8).astype(np.float32) / float(1 << 23)
    return x.reshape(-1, kanal_sayisi)


# ---------------------------------------------------------------------------
# GCC-PHAT
# ---------------------------------------------------------------------------

def gcc_phat(
    sinyal: np.ndarray,
    referans: np.ndarray,
    fs: float,
    maks_tau: Optional[float] = None,
    interp: int = 16,
    bant_hz: Optional[Tuple[float, float]] = None,
) -> Tuple[float, float]:
    """``sinyal``in ``referans``a göre gecikmesini (saniye) ve tepe gücünü döndürür.

    Pozitif tau: ses ``sinyal``e ``referans``tan SONRA ulaşmıştır.

    Tepe gücü (0-1 arası, ``interp`` ile ölçeklenmiş korelasyon) bir güven ölçüsüdür:
    tek bir baskın kaynak varken yüksek, dağınık gürültüde düşüktür.
    """
    n = len(sinyal) + len(referans)
    nfft = 1 << (n - 1).bit_length()
    S = np.fft.rfft(sinyal, n=nfft)
    R = np.fft.rfft(referans, n=nfft)
    capraz = S * np.conj(R)
    capraz /= np.abs(capraz) + 1e-12  # PHAT ağırlığı: yalnızca faz kalır
    if bant_hz is not None:
        frek = np.fft.rfftfreq(nfft, d=1.0 / fs)
        capraz[(frek < bant_hz[0]) | (frek > bant_hz[1])] = 0.0
        etkin = max(int(np.count_nonzero(capraz)), 1)
    else:
        etkin = len(capraz)

    cc = np.fft.irfft(capraz, n=nfft * interp)
    maks_kayma = int(interp * nfft / 2)
    if maks_tau is not None:
        maks_kayma = min(int(math.ceil(interp * fs * maks_tau)), maks_kayma)
    cc = np.concatenate((cc[-maks_kayma:], cc[: maks_kayma + 1]))
    tepe = int(np.argmax(np.abs(cc)))
    kayma = tepe - maks_kayma
    # Tepe gücünü 0-1 aralığına çek: tam eşleşmede ters FFT'nin tepe değeri etkin/(nfft*interp/2)
    guc = float(np.abs(cc[tepe]) * (nfft * interp) / (2.0 * etkin))
    return kayma / float(interp * fs), min(guc, 1.0)


def tau_to_aci(tau: float, mik_arasi_m: float, ses_hizi: float = SES_HIZI_M_S) -> float:
    """Sol-sağ varış farkını (tau = t_sol - t_sağ) dereceye çevirir. Pozitif = sağ."""
    oran = max(-1.0, min(1.0, tau * ses_hizi / mik_arasi_m))
    return math.degrees(math.asin(oran))


def aci_to_tau(aci_der: float, mik_arasi_m: float, ses_hizi: float = SES_HIZI_M_S) -> float:
    """``tau_to_aci``nin tersi; testlerde ve sentetik sinyal üretiminde kullanılır."""
    return mik_arasi_m * math.sin(math.radians(aci_der)) / ses_hizi


# ---------------------------------------------------------------------------
# Yön kestirici
# ---------------------------------------------------------------------------

@dataclass
class SesYonAyar:
    fs: int = 44100
    mik_arasi_m: float = 0.21  # final düzenekte ölçüldü (20 Aralık 2026)
    ses_hizi: float = SES_HIZI_M_S
    # Ham kanal sırasını (sol, sağ) fiziksel sıraya çevirmek için True: kanal 0 sağdaki mikrofon.
    kanal_takas: bool = True
    # Ham kanal sırasına göre kazançlar (takastan ÖNCE uygulanır): (kanal 0, kanal 1).
    # Ölçülen oran denemeden denemeye değiştiği için düzeltme yok (bkz. modül açıklaması).
    kazanclar: Tuple[float, float] = (1.0, 1.0)
    # Drone pervane sesinin baskın olduğu bant. Alt sınır oda uğultusunu ve DC'yi keser.
    bant_hz: Tuple[float, float] = (200.0, 8000.0)
    interp: int = 16
    # Sessizlik eşiği: blok RMS'i gürültü tabanının bu katı değilse yön üretilmez.
    # Oda denemesinde drone sesi 5 m'de bile sessizliğin 4-6 katıydı; 2.5 güvenli bir orta değer.
    esik_orani: float = 2.5
    # Mutlak alt sınır (tam ölçeğe göre RMS). Gürültü tabanı bundan küçük kabul edilmez.
    min_rms: float = 1e-4
    # GCC-PHAT tepe gücü bunun altındaysa (dağınık/yankılı ses) yön üretilmez.
    min_guven: float = 0.08
    # Gürültü tabanı izleyici: sessiz bloklarda ölçülen seviyeye hızla uyar (üstel ortalama),
    # sesli bloklarda blok başına en çok bu oranda yükselir. 0.0005 ile 4096 örneklik bloklarda
    # (~11 blok/s) taban, sürekli seste ancak ~2 dakikada iki katına çıkar; böylece ortam
    # gürültüsü (fan vb.) kalıcı olarak artarsa sistem buna uyar ama yakındaki drone unutulmaz.
    taban_inis: float = 0.2
    taban_yukselis: float = 0.0005
    baslangic_taban: Optional[float] = None


@dataclass
class YonSonucu:
    aci: Optional[float]  # derece, pozitif sağ; ses yoksa ya da güvensizse None
    tau: float  # saniye, t_sol - t_sağ
    guven: float  # GCC-PHAT tepe gücü (0-1)
    rms: float  # kazanç eşitlemesinden sonra iki kanalın ortalama RMS'i
    taban: float  # o anki gürültü tabanı
    sesli: bool  # blok sessizlik eşiğini geçti mi


class SesYonKestirici:
    """Stereo bloklardan yön kestirir; gürültü tabanını kendi içinde izler."""

    def __init__(self, ayar: Optional[SesYonAyar] = None):
        self.ayar = ayar or SesYonAyar()
        self.taban: Optional[float] = self.ayar.baslangic_taban

    @property
    def maks_tau(self) -> float:
        return self.ayar.mik_arasi_m / self.ayar.ses_hizi

    def sol_sag(self, blok: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
        """Ham (n, 2) bloğu kazanç eşitlenmiş (sol, sağ) fiziksel sıraya çevirir."""
        if blok.ndim != 2 or blok.shape[1] != 2:
            raise ValueError("blok (n, 2) biçiminde olmalı")
        k0 = blok[:, 0].astype(np.float64) * self.ayar.kazanclar[0]
        k1 = blok[:, 1].astype(np.float64) * self.ayar.kazanclar[1]
        k0 -= k0.mean()
        k1 -= k1.mean()
        return (k1, k0) if self.ayar.kanal_takas else (k0, k1)

    def _taban_guncelle(self, rms: float, sesli: bool) -> None:
        a = self.ayar
        if self.taban is None:
            self.taban = max(rms, a.min_rms)
            return
        if sesli:
            self.taban = min(rms, self.taban * (1.0 + a.taban_yukselis))
        else:
            self.taban += a.taban_inis * (rms - self.taban)
        self.taban = max(a.min_rms, self.taban)

    def sessizlik_kalibre(self, bloklar: Sequence[np.ndarray]) -> float:
        """Sessiz ortamda alınmış bloklardan gürültü tabanını doğrudan ayarlar."""
        degerler = []
        for b in bloklar:
            sol, sag = self.sol_sag(b)
            degerler.append(self._seviye(sol, sag))
        self.taban = max(float(np.median(degerler)), self.ayar.min_rms)
        return self.taban

    def _seviye(self, sol: np.ndarray, sag: np.ndarray) -> float:
        """Ses seviyesi: yalnızca bant_hz içindeki (200-8000 Hz) enerjinin RMS'i.

        INMP441 çıkışındaki DC kayması ve şebeke/elektrik uğultusu ham RMS'i şişirip
        gerçek sesi gürültü tabanının içinde boğuyordu; bant dışını saymamak bunu önler.
        """
        b = self.ayar.bant_hz
        return 0.5 * (_bant_rms(sol, self.ayar.fs, b) + _bant_rms(sag, self.ayar.fs, b))

    def isle(self, blok: np.ndarray) -> YonSonucu:
        a = self.ayar
        sol, sag = self.sol_sag(blok)
        rms = self._seviye(sol, sag)
        taban = self.taban if self.taban is not None else max(rms, a.min_rms)
        sesli = rms >= a.esik_orani * max(taban, a.min_rms)
        self._taban_guncelle(rms, sesli)

        if not sesli:
            return YonSonucu(None, 0.0, 0.0, rms, self.taban, False)

        tau, guven = gcc_phat(sol, sag, a.fs, maks_tau=self.maks_tau,
                              interp=a.interp, bant_hz=a.bant_hz)
        aci = tau_to_aci(tau, a.mik_arasi_m, a.ses_hizi) if guven >= a.min_guven else None
        return YonSonucu(aci, tau, guven, rms, self.taban, True)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else 0.0


def _bant_rms(x: np.ndarray, fs: int, bant_hz: Optional[Tuple[float, float]]) -> float:
    """Sinyalin yalnızca ``bant_hz`` aralığındaki bileşenlerinin RMS'i (DC ve uğultu hariç)."""
    if len(x) == 0:
        return 0.0
    if bant_hz is None:
        return _rms(x - np.mean(x))
    # Ortalama çıkarılır ve Hann penceresi uygulanır: büyük DC/uğultu bileşeni pencere
    # kenarlarından bant içine sızmasın. 1.633 Hann'ın RMS kaybını telafi eder.
    w = np.hanning(len(x))
    X = np.fft.rfft((x - np.mean(x)) * w)
    f = np.fft.rfftfreq(len(x), 1.0 / fs)
    X[(f < bant_hz[0]) | (f > bant_hz[1])] = 0.0
    return 1.633 * _rms(np.fft.irfft(X, len(x)))


def kazanc_olc(bloklar: Sequence[np.ndarray]) -> Tuple[float, float]:
    """Aynı sesi duyan iki ham kanal için kazançları (kanal 0, kanal 1) önerir.

    Kanal 0 referans alınır (kazancı 1.0). Kalibrasyon için mikrofonların tam önünden
    (ortadan) gelen sürekli bir ses kullanın.
    """
    r0 = float(np.sqrt(np.mean([np.mean(np.square(b[:, 0] - b[:, 0].mean())) for b in bloklar])))
    r1 = float(np.sqrt(np.mean([np.mean(np.square(b[:, 1] - b[:, 1].mean())) for b in bloklar])))
    if r1 <= 0:
        raise ValueError("kanal 1 sessiz; kablolamayı kontrol edin")
    return 1.0, r0 / r1


# ---------------------------------------------------------------------------
# Yumuşatma
# ---------------------------------------------------------------------------

@dataclass
class AciYumusatici:
    """Gürültülü açı ölçümlerini servoya uygun, sakin bir hedefe çevirir.

    - Son ``medyan_pencere`` geçerli ölçümün medyanı tekil sıçramaları atar.
    - Üstel ortalama (``alfa``) titremeyi azaltır.
    - ``maks_adim`` her güncellemede açının en çok ne kadar değişebileceğini sınırlar.
    - ``unutma_blok`` kadar ardışık blok ses gelmezse geçmiş silinir; çıktı son değerde kalır.
    """

    medyan_pencere: int = 5
    alfa: float = 0.35
    maks_adim: float = 15.0
    unutma_blok: int = 20
    deger: Optional[float] = None
    _gecmis: deque = field(default_factory=deque, repr=False)
    _sessiz: int = 0

    def guncelle(self, aci: Optional[float]) -> Optional[float]:
        if aci is None:
            self._sessiz += 1
            if self._sessiz >= self.unutma_blok:
                self._gecmis.clear()
            return self.deger
        self._sessiz = 0
        self._gecmis.append(float(aci))
        while len(self._gecmis) > self.medyan_pencere:
            self._gecmis.popleft()
        medyan = float(np.median(self._gecmis))
        if self.deger is None:
            self.deger = medyan
            return self.deger
        hedef = self.deger + self.alfa * (medyan - self.deger)
        adim = max(-self.maks_adim, min(self.maks_adim, hedef - self.deger))
        self.deger += adim
        return self.deger


# ---------------------------------------------------------------------------
# Açı --> servo
# ---------------------------------------------------------------------------

@dataclass
class PanServoEsleme:
    """Ses açısını pan servosunun 0-180 derecelik açısına ve darbe genişliğine çevirir.

    ``mod="mutlak"``: mikrofonlar tabana sabit (kamerayla dönmez). Servo açısı
        merkez + yön * ses açısı olur.
    ``mod="goreli"``: mikrofonlar kamerayla birlikte döner. Ses açısı kameraya göre hatadır;
        servo her adımda ``kazanc`` * hata kadar o yöne kayar ve ses tam öne gelince durur.
    ``yon``: servo pozitif açıda sola dönüyorsa -1 yapın.
    ``olu_bolge``: bu dereceden küçük değişiklikler servoya gönderilmez (titreşimi önler).
    """

    merkez: float = 90.0
    yon: float = 1.0
    min_aci: float = 10.0
    maks_aci: float = 170.0
    mod: str = "mutlak"
    kazanc: float = 0.5
    olu_bolge: float = 2.0
    min_darbe_us: float = 500.0
    maks_darbe_us: float = 2500.0
    son_komut: Optional[float] = None

    def __post_init__(self) -> None:
        if self.mod not in ("mutlak", "goreli"):
            raise ValueError("mod 'mutlak' ya da 'goreli' olmalı")

    def _sinirla(self, x: float) -> float:
        return max(self.min_aci, min(self.maks_aci, x))

    def hedef(self, ses_acisi: Optional[float]) -> Optional[float]:
        """Ses açısına göre istenen servo açısı (henüz ölü bölge uygulanmamış)."""
        if ses_acisi is None:
            return self.son_komut
        if self.mod == "mutlak":
            return self._sinirla(self.merkez + self.yon * ses_acisi)
        simdiki = self.son_komut if self.son_komut is not None else self.merkez
        return self._sinirla(simdiki + self.yon * self.kazanc * ses_acisi)

    def komut(self, ses_acisi: Optional[float]) -> Optional[float]:
        """Servoya gönderilecek yeni açı; değişiklik gerekmiyorsa None."""
        h = self.hedef(ses_acisi)
        if h is None:
            return None
        if self.son_komut is not None and abs(h - self.son_komut) < self.olu_bolge:
            return None
        self.son_komut = h
        return h

    def darbe_us(self, servo_acisi: float) -> float:
        oran = self._sinirla(servo_acisi) / 180.0
        return self.min_darbe_us + oran * (self.maks_darbe_us - self.min_darbe_us)
