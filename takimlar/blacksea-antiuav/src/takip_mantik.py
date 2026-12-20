"""Gimbal karar mantığı: tarama -> ses yönü -> görüntü takibi (donanımdan bağımsız).

Durumlar:
    TARAMA  Ses ve görüntü yokken gimbal tarama rotasını sürekli tekrarlar.
    SES     Kararlı bir ses (ve ses modeli varsa "drone var") geldi: pan sesin yönüne döner,
            ses yükseklik vermediği için tilt yukarı-aşağı yavaşça tarar. Kamera arar.
    TAKIP   Kamera drone'u art arda gördü: kutunun merkezi görüntü merkezine getirilir.
            Kalman filtresi drone'un açısını ve açısal hızını tahmin eder: model birkaç karede
            drone'u kaçırırsa gimbal tahmin edilen yöne gitmeye devam eder, hızlı harekette
            biraz önüne bakar (servo gecikmesini telafi eder).

Geçişler:
    TARAMA -> SES    son SES_PENCERE_S saniyedeki blokların en az SES_ORAN'ı sesli, açıları
                     birbirine yakın (aralık <= SES_ACI_ARALIK) ve model varsa olasılık yüksek.
                     Kısa, dağınık sesler (kapı, konuşma) bu kuralı geçemez.
    *      -> TAKIP  son 3 karenin en az 2'sinde tespit.
    TAKIP  -> SES    KAYIP_S boyunca tespit yok ama yakın zamanda kararlı ses var.
    TAKIP/SES -> TARAMA  KAYIP_S / SES_ZAMAN_ASIMI_S boyunca ne tespit ne kararlı ses.

Bütün açılar derece: x = pan (-90 sol .. +90 sağ), y = tilt (-45 aşağı .. +45 yukarı).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, List, Optional, Tuple

Nokta = Tuple[float, float]

TARAMA, SES, TAKIP = "TARAMA", "SES", "TAKIP"

# Tarama rotası (gimbal_senaryo ile aynı köşeler) ve hızı
# Kameranın dikey görüşü dar (~±11°): tarama, aralarında 20° olan üç yatay sıra halinde yapılır
# (drone genelde ufkun üstünde olur). Eski köşe rotası (±45) aradaki bantları hiç görmüyordu.
TARAMA_NOKTALARI: List[Nokta] = [(-90.0, 10.0), (90.0, 10.0), (90.0, -10.0), (-90.0, -10.0), (-90.0, -30.0), (90.0, -30.0)]
TARAMA_HIZ_DPS = 30.0
# Varsayılan: tarama yok (20 Aralık, Ömer'in isteği). Gimbal ortada başlar, ses gelince döner; ORIJINE_DON_S
# boyunca ne kararlı ses ne tespit olursa orijine döner. TARAMA durumu bu kipte "bekleme" demektir.
ORIJINE_DON_S = 5.0
ORIJIN_HIZ_DPS = 30.0

# Ses kararlılık kuralı
SES_PENCERE_S = 1.0
SES_ORAN = 0.6
SES_ACI_ARALIK = 20.0
SES_MODEL_ESIK = 0.5
SES_ZAMAN_ASIMI_S = 4.0
SES_HIZ_DPS = 90.0          # sese dönüş hızı
SES_TILT_SEVIYELER = (0.0,)  # yalnızca 0: ses yönündeyken tilt kendi kendine inip kalkmaz (20 Aralık)  # sesin yönündeyken tilt bu seviyelerde sırayla bekler
SES_TILT_BEKLE_S = 1.5    # her seviyede bekleme (servo dururken mikrofon temiz dinler, kamera net görür)
SES_TILT_HIZ_DPS = 30.0
SES_SUSTUR_S = 0.3        # SES durumunda gimbal son bu kadar sürede döndüyse ses açısı yok sayılır:
                          # servonun kendi vızıltısı yakın mikrofona daha yüksek gelip açıyı kendi
                          # yönüne çekiyor, pan da o yöne dönüp uca kadar gidiyordu (20 Aralık).

# Görüntü takibi
KAMERA_YARI_FOV = (45.7, 17.3)  # yatay/dikey yarım görüş açısı, gimbal komut derecesi cinsinden. Kartta
                                # drone_takip.py --fov-olc ile ölçüldü (20 Aralık 2026). Servo komut edilen
                                # açının tamamını dönmüyorsa bu değer lensin gerçek açısından büyük çıkar; takip
                                # için doğru olan budur. Küçük vermek güvenlidir (yavaşlar), büyük vermek aşar.
TAKIP_KAZANC = 3.0              # 1/s: hata her saniye e^-3 oranında kapanır (kare hızından bağımsız)
TAKIP_OLU_BOLGE = 1.0           # derece: bundan küçük hata yok sayılır (titreşmesin)
TAKIP_MAKS_ADIM = 60.0          # derece/s takip dönüş hızı sınırı (çok hızlı dönüş bulanıklık yapar, tespit kaçar)
KAYIP_S = 1.5
TESPIT_BEKLE_S = 1.0            # tarama/ses sırasında tek kare tespit gelirse gimbal bu kadar durur:
                                # hareket bulanıklığı olmadan sonraki kareler tespiti doğrulayabilsin
# Kalman filtresi (sabit hız modeli, eksen başına): drone'un mutlak açısı ve açısal hızı
KALMAN_IVME = 60.0      # süreç gürültüsü: drone'un açısal ivmesi, derece/s² (büyük = hızlı manevraya uyar)
KALMAN_OLCUM = 1.5      # ölçüm gürültüsü: kutu merkezinin açısal hatası, derece
KALMAN_ONGORU_S = 0.1   # kamera gecikmesine ek olarak bu kadar ileriyi hedefle (servo gecikmesi)
KALMAN_SONUM = 0.9      # tespit yokken hız her karede bu oranla söner (tahmin sonsuza kaçmasın)
KALMAN_MAKS_HIZ = 40.0  # kestirilen açısal hız bununla sınırlı, derece/s
TAHMIN_S = 0.3          # tespit kaçınca en fazla bu kadar süre tahmine göre dön; sonra olduğun yerde bekle
# Dur-bak-dön takibi (varsayılan): gimbal durur, kamera gecikmesi geçince taze karedeki kutuya göre
# hedefi hesaplar, oraya hızla döner, yine durur. Sürekli takipte gecikme ve bulanıklık yüzünden elde
# yavaş gezdirilen drone bile kaçıyordu (20 Aralık kart denemesi).
ADIM_HIZ_DPS = 60.0      # hedefe dönüş hızı (yumuşak başlayıp yavaşlayarak)
ADIM_YERLESME_S = 0.25   # durduktan sonra servo titreşiminin sönmesi için bekleme (kamera gecikmesine ek)
ADIM_OLU_BOLGE = 2.0     # derece: hedef bundan yakınsa dönme
ADIM_ONGORU_S = 0.3      # iki bakış arasındaki drone hızıyla bu kadar ileriyi hedefle
ADIM_MAKS_HIZ = 30.0     # bakışlar arası kestirilen hız sınırı, derece/s
GORUNTU_GECIKME_S = 0.2   # kamera + model gecikmesi: kare, gimbal'in bu kadar önceki konumunda çekildi.
                          # Bunu hesaba katmazsak gimbal dönerken drone da aynı yöne kayıyormuş gibi görünür
                          # ve takip kendini besleyip drone'u aşar (20 Aralık kart denemesi).


Y_UST = 10.0  # tilt yukarı sınırı: +45 tavana bakıyordu; kartta 35 -> 30 -> 10'a indirildi (20 Aralık)


Y_ALT = -30.0  # tilt aşağı sınırı: düzenekte y=0'da kamera yerden ~30° yukarı bakıyor ve servoların arkası
               # tilt'in yere paralelden aşağı inmesini mekanik olarak engelliyor (20 Aralık). -30'un altı
               # servoyu takoza bastırır (zorlanma, vızıltı, komut edilen ile gerçek açı farkı).


def _kirp(n: Nokta) -> Nokta:
    return (max(-90.0, min(90.0, n[0])), max(Y_ALT, min(Y_UST, n[1])))


def _yaklas(a: float, b: float, maks: float) -> float:
    return a + max(-maks, min(maks, b - a))


class Kalman1B:
    """Tek eksen sabit hız Kalman filtresi: durum (açı, açısal hız)."""

    def __init__(self, z: float):
        self.x = [z, 0.0]
        self.P = [[KALMAN_OLCUM ** 2, 0.0], [0.0, 30.0 ** 2]]

    def tahmin(self, dt: float, olcum_var: bool) -> None:
        (p, v), P = self.x, self.P
        if not olcum_var:
            v *= KALMAN_SONUM
        self.x = [p + v * dt, v]
        q = KALMAN_IVME ** 2
        q11, q12, q22 = q * dt ** 4 / 4, q * dt ** 3 / 2, q * dt ** 2
        p11 = P[0][0] + dt * (P[1][0] + P[0][1]) + dt * dt * P[1][1] + q11
        p12 = P[0][1] + dt * P[1][1] + q12
        p22 = P[1][1] + q22
        self.P = [[p11, p12], [p12, p22]]

    def guncelle(self, z: float) -> None:
        (p, v), P = self.x, self.P
        s = P[0][0] + KALMAN_OLCUM ** 2
        k0, k1 = P[0][0] / s, P[1][0] / s
        y = z - p
        self.x = [p + k0 * y, v + k1 * y]
        self.P = [[(1 - k0) * P[0][0], (1 - k0) * P[0][1]],
                  [P[1][0] - k1 * P[0][0], P[1][1] - k1 * P[0][1]]]

    def ongoru(self, s: float) -> float:
        v = max(-KALMAN_MAKS_HIZ, min(KALMAN_MAKS_HIZ, self.x[1]))
        return self.x[0] + v * s


@dataclass
class SesOlayi:
    t: float
    aci: Optional[float]           # GCC-PHAT açısı (pozitif sağ), sessizse None
    drone_olasiligi: Optional[float] = None  # ses modeli yoksa None


@dataclass
class Karar:
    mik_sabit: bool = True         # True: mikrofonlar tabanda; False: pan ile birlikte dönüyor
    goruntu_gecikme_s: float = GORUNTU_GECIKME_S
    yari_fov: Nokta = KAMERA_YARI_FOV
    kazanc: float = TAKIP_KAZANC
    maks_adim: float = TAKIP_MAKS_ADIM
    tarama: bool = False           # False: tarama yok; olduğu yerde bekler, 5 sn hiçbir şey yoksa orijine döner
    takip_kip: str = "adim"        # "adim": dur-bak-dön; "surekli": her karede düzelt (Kalman)
    _adim_hedef: Optional[Nokta] = None
    _son_bakis: Optional[Tuple[float, Nokta]] = None
    _adim_bas: Optional[Nokta] = None
    olaylar: List[str] = field(default_factory=list)   # teşhis satırları (canlı uygulama ekrana yazar)
    durum: str = TARAMA
    konum: Nokta = (0.0, 0.0)
    _ses: Deque[Tuple[float, Optional[float], Optional[float], float]] = field(default_factory=deque)
    _son_kararli_ses_t: float = -1e9
    _ses_hedef_x: float = 0.0
    _tilt_sira: int = 0
    _tilt_vardi_t: Optional[float] = None
    _tespitler: Deque[bool] = field(default_factory=lambda: deque(maxlen=3))
    _kf: Optional[Tuple[Kalman1B, Kalman1B]] = None
    _son_tespit_t: float = -1e9
    _tarama_hedef: int = 0
    _son_t: Optional[float] = None
    _gecmis: Deque[Tuple[float, Nokta]] = field(default_factory=lambda: deque(maxlen=200))
    gecisler: List[Tuple[float, str]] = field(default_factory=list)

    # ------------------------------------------------------------------ girişler
    def ses_ekle(self, o: SesOlayi) -> None:
        # Mikrofonlar pan ile dönüyorsa açı kameraya göredir: mutlak yöne çevir.
        mutlak = None
        if self.durum == SES and self._gimbal_dondu_mu(o.t, SES_SUSTUR_S):
            return
        if o.aci is not None:
            mutlak = o.aci if self.mik_sabit else self.konum[0] + o.aci
        self._ses.append((o.t, mutlak, o.drone_olasiligi, self.konum[0]))
        while self._ses and o.t - self._ses[0][0] > SES_PENCERE_S:
            self._ses.popleft()
        hedef = self.kararli_ses()
        if hedef is not None:
            self._son_kararli_ses_t = o.t
            self._ses_hedef_x = max(-90.0, min(90.0, hedef))

    def kararli_ses(self) -> Optional[float]:
        """Kural sağlanıyorsa sesin (mutlak) pan açısı, değilse None."""
        if len(self._ses) < 3:
            return None
        acilar = [a for _, a, _, _ in self._ses if a is not None]
        if len(acilar) < SES_ORAN * len(self._ses):
            return None
        if max(acilar) - min(acilar) > SES_ACI_ARALIK:
            return None
        olas = [p for _, a, p, _ in self._ses if a is not None and p is not None]
        if olas and sum(olas) / len(olas) < SES_MODEL_ESIK:
            return None
        acilar.sort()
        return acilar[len(acilar) // 2]

    # ------------------------------------------------------------------ adım
    def adim(self, t: float, tespit: Optional[Tuple[float, float]]) -> Nokta:
        """Bir kare: ``tespit`` = kutu merkezinin görüntü merkezine göre konumu, (-1..1, -1..1),
        x sağa, y aşağı pozitif; tespit yoksa None. Yeni gimbal hedefini döndürür."""
        dt = 0.0 if self._son_t is None else max(0.0, min(0.2, t - self._son_t))
        self._son_t = t
        self._tespitler.append(tespit is not None)
        if tespit is not None:
            self._son_tespit_t = t

        onceki = self.durum
        ses_taze = t - self._son_kararli_ses_t < SES_ZAMAN_ASIMI_S
        if sum(self._tespitler) >= 2 and tespit is not None:
            self.durum = TAKIP
        elif self.durum == TAKIP and t - self._son_tespit_t > KAYIP_S:
            self.durum = SES if ses_taze else TARAMA
        elif self.durum == TARAMA and t - self._son_kararli_ses_t < 0.2:
            self.durum = SES
        elif self.durum == SES and not ses_taze:
            self.durum = TARAMA
        if self.durum != onceki:
            self.gecisler.append((t, self.durum))
            if self.durum == TARAMA:
                self._tarama_hedef = 0

        x, y = self.konum
        if self.durum != TAKIP:
            self._kf = None
            self._adim_hedef = None
            self._son_bakis = None
        if self.durum == TAKIP and self.takip_kip == "adim":
            x, y = self._adim_takip(t, dt, tespit, x, y)
        elif self.durum == TAKIP:
            # Ölçüm: drone'un mutlak açısı = gimbal açısı + kutunun merkezden açısal kayması
            # Kare gecikmeli geldiği için kutunun kayması, gimbal'in kare çekildiği andaki konumuna göredir.
            z = None
            if tespit is not None:
                kx, ky = self._konum_once(t - self.goruntu_gecikme_s)
                z = (kx + tespit[0] * self.yari_fov[0], ky - tespit[1] * self.yari_fov[1])
            if self._kf is None:
                self._kf = (Kalman1B(z[0]), Kalman1B(z[1])) if z else None
            elif dt > 0:
                for i, kf in enumerate(self._kf):
                    kf.tahmin(dt, z is not None)
                    if z is not None:
                        kf.guncelle(z[i])
            if self._kf is not None and t - self._son_tespit_t <= TAHMIN_S:
                # Tespit kısa süre kaçarsa tahmin edilen yöne gitmeye devam eder; uzun kaçarsa bekler.
                hx, hy = (kf.ongoru(self.goruntu_gecikme_s + KALMAN_ONGORU_S) for kf in self._kf)
                m = self.maks_adim * dt
                oran = 1.0 - math.exp(-self.kazanc * dt)
                # Hız ileri beslemesi bilerek yok: gecikme/FOV hatasında hız kestirimi gimbal'in kendi
                # dönüşünü içerir ve takibi kendi kendine besler (benzetimde drone'u 30-60° aşıyordu).
                hata_x, hata_y = hx - x, hy - y
                if abs(hata_x) > TAKIP_OLU_BOLGE:
                    x += max(-m, min(m, oran * hata_x))
                if abs(hata_y) > TAKIP_OLU_BOLGE:
                    y += max(-m, min(m, oran * hata_y))
        elif t - self._son_tespit_t < TESPIT_BEKLE_S:
            pass  # bir an drone görüldü: dur ve sonraki karelerde doğrula
        elif self.durum == SES:
            x = _yaklas(x, self._ses_hedef_x, SES_HIZ_DPS * dt)
            if abs(x - self._ses_hedef_x) < 1.0:  # pan yerine varınca tilt seviyeler arasında bekle-dön
                hedef_y = SES_TILT_SEVIYELER[self._tilt_sira % len(SES_TILT_SEVIYELER)]
                if abs(y - hedef_y) > 1e-6:
                    y = _yaklas(y, hedef_y, SES_TILT_HIZ_DPS * dt)
                    self._tilt_vardi_t = None
                elif self._tilt_vardi_t is None:
                    self._tilt_vardi_t = t
                elif t - self._tilt_vardi_t >= SES_TILT_BEKLE_S:
                    self._tilt_sira += 1
                    self._tilt_vardi_t = None
        elif self.tarama:
            hedef = TARAMA_NOKTALARI[self._tarama_hedef]
            uzak = math.hypot(hedef[0] - x, hedef[1] - y)
            adim = TARAMA_HIZ_DPS * dt
            if uzak <= adim:
                x, y = hedef
                self._tarama_hedef = (self._tarama_hedef + 1) % len(TARAMA_NOKTALARI)
            elif uzak > 0:
                x += (hedef[0] - x) / uzak * adim
                y += (hedef[1] - y) / uzak * adim
        elif t - max(self._son_kararli_ses_t, self._son_tespit_t) >= ORIJINE_DON_S:
            # Bekleme: ne ses ne drone -> yavaşça orijine dön, orada bekle
            x, y = _yaklas(x, 0.0, ORIJIN_HIZ_DPS * dt), _yaklas(y, 0.0, ORIJIN_HIZ_DPS * dt)
        self.konum = _kirp((x, y))
        self._gecmis.append((t, self.konum))
        return self.konum

    def _adim_takip(self, t: float, dt: float, tespit: Optional[Tuple[float, float]], x: float, y: float) -> Nokta:
        if self._adim_hedef is not None:  # hedefe dönülüyor: bu sırada gelen kareler eski/bulanık, yok say
            hx, hy = self._adim_hedef
            # yumuşak hareket: hedefe yaklaştıkça yavaşla (en az %25 hız), servo sarsılmasın
            bx, by = self._adim_bas or (x, y)
            toplam = max(math.hypot(hx - bx, hy - by), 1e-6)
            kalan = math.hypot(hx - x, hy - y)
            m = ADIM_HIZ_DPS * dt * max(0.25, min(1.0, 2.0 * kalan / toplam))
            x, y = _yaklas(x, hx, m), _yaklas(y, hy, m)
            if abs(x - hx) < 1e-6 and abs(y - hy) < 1e-6:
                self._adim_hedef = None
            return x, y
        if tespit is None or not self._sabit_mi(t, self.goruntu_gecikme_s + ADIM_YERLESME_S):
            return x, y  # gimbal yeni durdu: kare gimbal dururken çekilmiş olsun diye bekle
        z = (x + tespit[0] * self.yari_fov[0], y - tespit[1] * self.yari_fov[1])
        vx = vy = 0.0
        if self._son_bakis is not None and 0.05 < t - self._son_bakis[0] < KAYIP_S:
            (t0, (x0, y0)) = self._son_bakis
            sinir = ADIM_MAKS_HIZ
            vx = max(-sinir, min(sinir, (z[0] - x0) / (t - t0)))
            vy = max(-sinir, min(sinir, (z[1] - y0) / (t - t0)))
        self._son_bakis = (t, z)
        hedef = _kirp((z[0] + vx * ADIM_ONGORU_S, z[1] + vy * ADIM_ONGORU_S))
        if abs(hedef[0] - x) > ADIM_OLU_BOLGE or abs(hedef[1] - y) > ADIM_OLU_BOLGE:
            self._adim_hedef = hedef
            self._adim_bas = (x, y)
            self.olaylar.append(f"bakış: kutu x {tespit[0]:+.2f} y {tespit[1]:+.2f} | gimbal ({x:+.0f},{y:+.0f}) -> "
                                f"hedef ({hedef[0]:+.0f},{hedef[1]:+.0f}) hız ({vx:+.0f},{vy:+.0f})°/s")
        else:
            self.olaylar.append(f"bakış: kutu x {tespit[0]:+.2f} y {tespit[1]:+.2f} | ortada, dönmüyor")
        return x, y

    def _sabit_mi(self, t: float, sure: float) -> bool:
        """Gimbal son ``sure`` saniyedir aynı yerde mi (komut geçmişine göre)?"""
        if not self._gecmis or self._gecmis[0][0] > t - sure:
            return False
        for tt, k in reversed(self._gecmis):
            if abs(k[0] - self.konum[0]) + abs(k[1] - self.konum[1]) > 0.3:
                return False
            if tt <= t - sure:
                return True
        return True

    def _gimbal_dondu_mu(self, t: float, sure: float) -> bool:
        a, b = self._konum_once(t - sure), self.konum
        return abs(a[0] - b[0]) + abs(a[1] - b[1]) > 0.5

    def _konum_once(self, t: float) -> Nokta:
        """Gimbal'in ``t`` anındaki (komut) konumu; geçmiş yetmezse en eskisi."""
        for tt, k in reversed(self._gecmis):
            if tt <= t:
                return k
        return self._gecmis[0][1] if self._gecmis else self.konum
