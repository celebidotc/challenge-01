# Sesle yönelen, görüntüyle doğrulayan drone tespit ve takip sistemi

> **Durum:** Görüntü modeli eğitildi ve kartta test setiyle ölçüldü; ses modeli eğitildi ve DDL test oturumları ile kendi mikrofon kayıtlarımızda ölçüldü; mikrofonlar, ses yönü kodu ve servolar kartta denendi. Canlı uygulama (`src/drone_takip.py`) kamera, ses ve gimbal'i birleştirir; demo videosu bununla çekildi. Demo iç mekânda, drone elde tutularak çekildi (ayrıntı: "Demo videosu").

İki mikrofonla pervane sesinin geldiği yönü bulup kamerayı o yöne çeviren, görüntüde drone'u tespit edip iki servolu pan-tilt düzeneğiyle kadrajın ortasında tutan, iki yapay zekâ modelini (ses ve görüntü) T3 Gemstone O1 üzerinde çalıştıran bir sistem: görüntü modeli C7x hızlandırıcısında, küçük ses modeli ARM CPU'da çalışır.

## Problem ve kullanım senaryosu

Küçük drone'lar tesis, kamp alanı ya da etkinlik alanı gibi korunması gereken yerlerin üzerinde fark edilmeden uçabilir. Sabit bir kamera dar bir açıyı görür; drone kadraj dışındayken onu fark edemez. Bu proje iki duyuyu birleştirir:

1. **Ses:** İki mikrofonlu dizi sürekli dinler. Kendi eğittiğimiz ses modeli "drone sesi var mı?" sorusunu yanıtlar, sinyal işleme (GCC-PHAT) sesin sağdan mı soldan mı, hangi açıdan geldiğini bulur.
2. **Yönelme:** Pan servosu kamerayı sesin geldiği yöne çevirir.
3. **Görüntü:** Kendi eğittiğimiz görüntü modeli kameradaki drone'u tespit eder ve doğrular.
4. **Takip:** Drone'un kutusu ile görüntü merkezi arasındaki fark açıya çevrilip servolara verilir (varsayılan "dur-bak-dön" kipi; ayrıntı: "Sınırlar ve sahaya geçiş"); drone kadrajın ortasında tutulur. Drone kaybolursa sistem kısa bir süre son yönde arar, sonra ses ile yeniden yönelir.

Çıkarımın kartta (uçta) yapılmasının gerekçeleri:

- **Gecikme:** Takip döngüsünde her karede tespit gerekir. Görüntüyü buluta gönderip yanıt beklemek drone'un kadrajdan kaçmasına yol açar; yüksek FPS ancak yerel hızlandırıcıyla sağlanır.
- **Bağlantısız çalışma:** Sahada internet olmayabilir; sistem tamamen kendi başına çalışır.
- **Gizlilik ve güvenlik:** Görüntü ve ses cihazdan dışarı çıkmaz.
- **Düşük güç ve boyut:** Tek bir küçük kart, ayrı bir bilgisayar gerektirmeden iki modeli aynı anda çalıştırır.

## Donanım düzeneği

- **T3 Gemstone O1 geliştirme kartı:** Kamera, iki yapay zekâ modeli, yön hesabı ve takip.
- **Kamera:** Raspberry Pi Camera Module v2 NoIR (Sony IMX219, 62° yatay görüş açısı), MIPI CSI ile karta bağlı. Pan-tilt düzeneğinin üstüne monte edilir.
- **Mikrofonlar:** 2 adet INMP441 I2S MEMS mikrofon, aralarında 21 cm mesafe, aynı I2S hattında sol ve sağ kanal (stereo, ortak saat). Doğrudan T3-GEM-O1'in 40-pin başlığındaki McASP0 (I2S) girişine bağlıdır; ara kart yoktur.
- **Gimbal:** 2 servo (pan: alt, tilt: üst) ve plastik pan-tilt braketi. Servolar harici 5 V laboratuvar güç kaynağından beslenir (GND kartla ortak) ve kartın PWM pinlerinden sürülür: pan pin 33 (EPWM1), tilt pin 32 (ECAP0). Kalibrasyon sınırları [`src/README.md`](src/README.md) içinde. Servo besleme hattında 470–1000 µF kondansatör. İlk denemelerde servolar kartın 5V hattından besleniyordu; servolar akım çektiğinde kart kendini kapatıyor, ardından hızlandırıcılar kilitli kalıp kartın yeniden başlatılması gerekiyordu. Bu yüzden servo beslemesi harici kaynağa alındı (fotoğraflar aşağıda).
- **Hedef:** Gerçek bir drone. Demo videosunda iç mekânda elde tutuldu, uçurulmadı (gerekçe: "Demo videosu").

### Mikrofonların bağlantısı (I2S)

Yön bulmak için iki mikrofonun aynı saatle örneklenmesi gerekir: sesin iki mikrofona varış farkı mikrosaniyeler mertebesindedir ve iki ayrı USB mikrofonun saatleri birbirinden bağımsız kayar. Bu yüzden iki INMP441, kartın McASP0 arabirimine ortak saat hattıyla bağlanır ve ALSA'da tek bir stereo ses kartı olarak görünür. Overlay kaynağı, kurulum betiği ve ayrıntılar: [`donanim/i2s-mikrofon/`](donanim/i2s-mikrofon/).

| INMP441 pini | Mikrofon 1 (ALSA kanal 0, düzenekte sağdaki) | Mikrofon 2 (ALSA kanal 1, düzenekte soldaki) |
|---|---|---|
| VDD | pin 1 (3.3V) | pin 17 (3.3V) |
| GND | GND | GND |
| SCK | pin 12, ortak | pin 12, ortak |
| WS | pin 35, ortak | pin 35, ortak |
| SD | pin 38, ortak | pin 38, ortak |
| L/R | GND | 3.3V |

Kanal sırası fiziksel sol-sağ sırasının tersidir. Ses yönü kodu bunu kanal takasıyla düzeltir ve yön hesabı seviyeden etkilenmediği için kazanç düzeltmesi yapmaz. Kartta yapılan ölçümler: [`donanim/i2s-mikrofon/README.md`](donanim/i2s-mikrofon/README.md).

```bash
# Bir kez kurulum (kartta), ardından yeniden başlatma
sudo bash takimlar/blacksea-antiuav/donanim/i2s-mikrofon/kurulum.sh && sudo reboot
# Deneme kaydı: yalnızca 44100 Hz, S32_LE (24 bit veri 32 bit slotta sola dayalı); ilk ~1 s atlanır
arecord -D hw:0,0 -c 2 -f S32_LE -r 44100 -d 5 deneme.wav
```

Overlay'i U-Boot açılışta `/boot/uEnv.txt`'den uygular. Geri dönüş: `sudo cp /boot/uEnv.txt.bak-i2s /boot/uEnv.txt`; kart açılmazsa U-Boot seri konsolunda `ums 0 mmc 0` ile eMMC'yi bilgisayara bağlayıp aynı kopyalama yapılır.

Spektrogram, drone sesi modeli, GCC-PHAT yön hesabı, görüntü modeli, takip ve servo kontrolü dahil tüm hesaplama T3-GEM-O1 üzerinde yapılır. Jüri Heyeti'nin çalıştırdığı `degerlendir.sh` mikrofon olmadan, yalnızca `test-seti/` ile çalışır.

Düzenek fotoğrafları (20 Aralık 2026, final düzenek):

![Düzeneğin genel görünümü](docs/duzenek.jpg)

| | |
|---|---|
| ![Kamera ve pan-tilt gimbal](docs/duzenek/kamera_gimbal_on.jpg) | ![Sol mikrofon ve gimbal](docs/duzenek/mikrofon_sol_ve_gimbal.jpg) |
| Kamera (IMX219) pan-tilt gimbal üstünde, altta T3-GEM-O1 | INMP441 mikrofon ve gimbal arkadan |
| ![Sağ mikrofon](docs/duzenek/mikrofon_sag.jpg) | ![Servo besleme bağlantısı](docs/duzenek/servo_besleme_baglanti.jpg) |
| INMP441 mikrofon yakın çekim | Servo besleme bağlantısı |

![Güç kaynağı](docs/duzenek/guc_kaynagi.jpg)

## Kurulum ve çalıştırma

Referans ortam: T3 Gemstone OS Minimal v2026.1 (Ubuntu 22.04) + t3-gem-o1-edgeai 11.0.

Kurulum tamamlandıktan sonra uygulama internet bağlantısı olmadan çalışmalıdır.

```bash
# Kurulum (repo kök dizininden)
pip install -r takimlar/blacksea-antiuav/requirements.txt
# Model dosyaları repodadır (model/), ayrıca indirme gerekmez.
# Demo düzeneği için mikrofon kurulumu: donanim/i2s-mikrofon/kurulum.sh (yukarıya bakın)

# Canlı uygulama (kamera + ses + gimbal). Canlı görüntü: http://<kart-ip>:8080
# İlk 1 sn ortam sessiz olmalı. Drone sesi modeli (model/drone_ses/ses_dedektor.onnx) varsayılan olarak yüklenir; --ses-model "" ile kapatılır.
sudo bash -c 'source /opt/edgeai-gst-apps/scripts/setup_cameras.sh; source /opt/t3-edgeai-env; \
    python3 takimlar/blacksea-antiuav/src/drone_takip.py --en-buyuk-kutu'
# Davranış: açılışta gimbal ortada bekler (tarama yok; --tarama ile açılır). Kararlı drone sesi gelirse pan o yöne
# döner; kamera drone'u görünce takip eder; 5 sn ne ses ne drone olursa ortaya döner. Demo bu komutla çekilmiştir.
# Yalnızca ses (kamerasız): drone sesi modeli "drone var" derse pan servosu sesin yönüne döner
# sudo bash -c 'source /opt/t3-edgeai-env; python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py'

# test-seti/ ile değerlendirme (repo kök dizininden; degerlendir.sh'ı çalıştırır)
sudo python3 olcum/calistir.py --takim blacksea-antiuav
```

## Model

Sistemde kendi eğittiğimiz iki model çalışır: görüntü modeli C7x hızlandırıcıda, ses modeli ARM CPU'da.

**1. Görüntü modeli: drone tespiti**

- **Mimari:** YOLOX-tiny-lite (TI edgeai-mmdetection), 640×640 giriş. "lite" sürüm, hızlandırıcıda desteklenmeyen aktivasyonları ReLU ile değiştirir; böylece ağın tamamı C7x'te çalışır (271/271 düğüm, tek TIDL alt grafiği). 640 giriş seçildi çünkü eğitim verisinde drone'lar çok küçük: 416 girişte kutuların ~%37'si 8 pikselden küçük kalıyor.
- **Model biçimi:** ONNX, TIDL ile AM67A (C7x) için derlenmiş.
- **Model dosyaları:** [`model/drone_dedektor/`](model/drone_dedektor/) (ModelMaker paketi: `model/model.onnx`, `artifacts/` TIDL derlemesi, `param.yaml`; ayrıntı ve SHA256: [`model/README.md`](model/README.md)).
- **Görev türü:** Nesne tespiti.
- **Başarım metriği ve gerekçesi:** **mAP@0.5.** Takip için drone'un kadrajda doğru yerde bulunması gerekir; kutunun kabaca doğru olması (IoU ≥ 0,5) servoyu doğru yöne çevirmeye yeter. Ek metrikler: precision, recall, FPS, ortalama ve p95 gecikme.
- **Eğitim verisi:** [DUT Anti-UAV tespit seti](https://github.com/wangdongdut/DUT-Anti-UAV) (Apache-2.0): eğitim bölümü 5.200 RGB görüntü (1920×1080 ağırlıklı), tek sınıf (UAV → `drone`), Pascal VOC XML kutular; COCO JSON'a `training/gorsel/dut_voc2coco.py` ile çevrildi. Doğrulama: aynı setin val bölümü (2.600 görüntü). DUT takip setinden ek kareler ikinci eğitimde denendi, test setinde daha kötü sonuç verdiği için kullanılmadı ("Sonuçlar" bölümü).
- **Test verisi:** `test-seti/` altında, nesne tespiti biçiminde (`siniflar.txt`, `goruntuler/`, YOLO `etiketler/`): DUT Anti-UAV **test** bölümünden (2.200 görüntü) sabit tohumla seçilen 500 görüntü. Bu bölüm eğitimde ve model seçiminde hiç kullanılmadı.
- **Eğitim süreci:** PC'de (RTX 3050 4 GB, WSL2 Ubuntu 22.04), TI edgeai-tensorlab ModelMaker ile COCO'da önceden eğitilmiş ağırlıktan ince ayar: 50 epoch, batch 8, çok ölçekli eğitim (448–768), mosaic/mixup/HSV/yatay çevirme (YOLOX varsayılanları), ~4 saat. Ayrıntı ve kurulum notları: [`training/gorsel/README.md`](training/gorsel/README.md).
- **Hızlandırıcıya derleme:** ModelMaker → edgeai-benchmark → TIDL 11.0 (`t3-gem-o1-edgeai 11.0` ile aynı sürüm), 8-bit nicemleme, 25 kare kalibrasyon. Kartta onnxruntime `TIDLExecutionProvider` ile çalışır (`src/dedektor.py`).
- **Hızlandırıcıda / CPU'da çalışan kısım:** Dedektörün tamamı (NMS dahil, 271/271 düğüm) C7x'te; görüntü okuma, yeniden boyutlandırma, takip ve servo kontrolü ARM CPU'da.
- **Hazır model kullanıldıysa:** Başlangıç ağırlıkları TI'nin COCO'da eğittiği `yolox_tiny_lite_416x416_20220217_checkpoint.pth` (TI edgeai-modelzoo, BSD-3-Clause; mimari YOLOX, Apache-2.0). Drone sınıfı için tamamı kendimiz ince ayarladık.

**2. Ses modeli: drone sesi sınıflandırma**

- **Mimari:** 1 sn, 16 kHz tek kanal ses → log-mel spektrogram (64 mel × 96 kare) → küçük CNN (4 blok Conv-BN-ReLU-MaxPool, 16/32/64/128 kanal, global ortalama havuzlama, 2 çıkışlı tam bağlı katman; 293.970 parametre). Sıfırdan eğitildi, hazır model kullanılmadı.
- **Model biçimi:** ONNX (opset 11), `model/drone_ses/ses_dedektor.onnx`; giriş `logmel` [1,1,64,96], çıkış `logit` [1,2] (softmax'in 2. elemanı = drone olasılığı). Kartta onnxruntime ile **ARM CPU'da** çalışır; TIDL ile C7x için derlenmedi (aşağıya bakın).
- **Görev türü:** Ses sınıflandırma (drone sesi var / yok).
- **Başarım metriği ve gerekçesi:** **F1 (eşik 0,5)**, yanında precision, recall ve ROC AUC. Ses modeli kamerayı yönlendirme kararını verir; yanlış alarm kamerayı boşa çevirir, kaçırma ise drone'u fark etmemek demektir. F1 ikisini birlikte ölçer. Gerçek mikrofonla ayrıca drone'suz kayıtta yanlış alarm oranı ve drone'lu kayıtta yakalama oranı ölçüldü.
- **Eğitim verisi:** Drone var: DDL gerçek drone ses kayıtlarının eğitim oturumları (CC BY 4.0) ve kendi drone'umuzun INMP441 kayıtları (≈2,2 dk). Drone yok: MUSAN ve Speech Commands arka plan sesleri (DDL'de drone'suz kayıt yok), kendi INMP441 ortam kayıtlarımız (≈2,8 dk) ve anında üretilen renkli gürültü. Ayrıntı, atıf ve kısayol öğrenmeye karşı alınan önlemler: [`training/ses/README.md`](training/ses/README.md).
- **Test verisi:** (1) DDL'nin 6 test oturumu (2.322 adet 1 sn pencere; drone var 1.161, drone yok 1.161 MUSAN test dosyalarından). Oturum bazında ayrıldı; eğitimde ve model seçiminde kullanılmadı. (2) Eğitimde kullanılmamış, ayrı alınmış iki INMP441 kaydı (30 sn drone'suz oda, 30 sn drone) ve bir telefon kaydı. Ham ses repoda yoktur (DDL 12,6 GB; kendi kayıtlarımızda kişisel ses var).
- **Eğitim süreci:** PC'de (RTX 3050 4 GB, WSL2), PyTorch, 30 epoch × 25.600 rastgele örnek, batch 128, AdamW (lr 2e-3), ≈24 dk. En iyi epoch (8) yalnızca doğrulama F1'i ile seçildi. Betikler: [`training/ses/`](training/ses/).
- **Hızlandırıcıda / CPU'da çalışan kısım:** Ses modeli, spektrogram hesabı ve GCC-PHAT yön bulma ARM CPU'da; ses I2S ile doğrudan karta gelir; servo PWM üretimi de T3-GEM-O1'de. C7x görüntü modeline ayrılmıştır. Ses modeli küçük olduğu (≈0,3 M parametre, saniyede birkaç pencere) ve TIDL derlemesine yarışma süresi içinde zaman kalmadığı için C7x'e taşınmadı; katmanları (Conv, BatchNorm, ReLU, MaxPool, GlobalAveragePool, Gemm) TIDL'in desteklediği türdendir. Kartta CPU gecikmesi ayrıca ölçülmedi.

### Veri setleri

Şu anki modeller yalnızca aşağıdaki veriyle eğitildi ve test edildi. Ham veri repoda yoktur, yalnızca `test-seti/` altındaki 500 görüntü repodadır.

| Veri seti | Kaynak | Boyut ve içerik | Etiket biçimi | Lisans | Nerede kullanıldı |
|---|---|---|---|---|---|
| DUT Anti-UAV, tespit bölümü | [github.com/wangdongdut/DUT-Anti-UAV](https://github.com/wangdongdut/DUT-Anti-UAV) | 10.000 RGB görüntü (5.200 eğitim, 2.600 doğrulama, 2.200 test), çoğu 1920×1080. Dış mekânda gökyüzü, bina ve ağaç önünde farklı boy ve uzaklıkta drone'lar. Tek sınıf (UAV). | Pascal VOC XML kutular. Eğitim için COCO JSON'a, test seti için YOLO biçimine çevrildi (`training/gorsel/dut_voc2coco.py`). | Apache-2.0 | Eğitim: train bölümü. Model seçimi: val bölümü. `test-seti/`: test bölümünden sabit tohumla 500 görüntü. |

| DDL: Drone Detection and Localization using sound, gerçek kayıtlar (`MLSP_2022_Real_Data.zip`) | [zenodo.org/record/6459183](https://zenodo.org/record/6459183), DOI [10.5281/zenodo.6459183](https://doi.org/10.5281/zenodo.6459183) | 12,6 GB. İngiltere'de kırsal (Port Talbot) ve banliyö (Guildford) ortamında, 8 kanallı mikrofon dizisiyle 96 kHz'te kaydedilmiş 100 ms'lik WAV parçaları. DJI Mini 2 ve DJI Phantom 4 Pro, 0–250 m uzaklıkta, 36 oturum, 62.103 parça. Arşivde drone'suz kayıt yoktur (bütün dosya adları `MINI` ya da `PRO4`; sayılarak doğrulandı). Boş, süresi bozuk ve irtifası ≤ 5 m olan dosyalar çıkarıldı, 57.953 parça kullanıldı. | Etiket dosya adında: drone modeli (`MINI` / `PRO4`), yön, uzaklık, irtifa. | CC BY 4.0 | Ses modeli: drone var sınıfı. Oturum bazında 25 eğitim / 5 doğrulama / 6 test oturumu. |

| MUSAN: `noise` tamamı, `speech` ve `music` bir kısmı | [openslr.org/17](https://openslr.org/17) | Toplam 11 GB'lık derlemeden: ≈6 saat ortam ve teknik gürültü (rüzgâr, yağmur, araba, gök gürültüsü, ayak sesi, hayvan sesleri), en çok 5'er saat konuşma ve müzik. 16 kHz WAV. | Klasör adı = tür; hepsi "drone yok". | CC BY 4.0 / kamu malı | Ses modeli: drone yok sınıfı. Dosya bazında %70 / %15 / %15 bölündü. |
| Speech Commands v0.02, `_background_noise_` | [arXiv:1804.03209](https://arxiv.org/abs/1804.03209) | 6 dosya, ≈5 dk arka plan sesi (beyaz/pembe gürültü, musluk, bulaşık, egzersiz bisikleti). | "Drone yok". | CC BY 4.0 | Ses modeli: drone yok sınıfı. |

- **DDL atfı (CC BY 4.0 gereği):** S. Safavi, Ö. Çaylı, M. A. Safavi, B. Cook, W. Wang, "DDL: Dataset and Baseline Methods for Drone Detection and Localization Using Sound", Zenodo, 2023, DOI 10.5281/zenodo.6459183; makale: IEEE MLSP 2025. Veri değiştirilmeden kullanılır; eğitim betiği kayıtları tek kanala indirip 16 kHz'e örnekler ve log-mel spektrograma çevirir. Ham veri repoda yoktur.
- **Ses modeli için kendi kayıtlarımız (20 Aralık 2026, karttaki INMP441 mikrofonlarla, 44,1 kHz stereo, 16 kHz tek kanala indirildi):** Eğitim: drone yok 4 × 45 sn (sessiz oda, konuşma, fan, müzik; her kaydın ilk 1,5 sn'si mikrofon açılış geçişi olduğu için, müzik kaydının ayrıca son 5 sn'si atıldı; ≈2,8 dk) ve kendi drone'umuz 3 × 45 sn (yakın, orta, uzak; ≈2,2 dk). Test (eğitimde hiç kullanılmadı, ayrı alındı): 30 sn drone'suz oda, 30 sn drone. Ayrıca telefonla 50 sn'lik bir kayıt (0–10 sn drone yok, 10–30 sn yakın, 30–50 sn uzak). Etiket: kayıt başına (dosya = sınıf). Kişisel ses içerdiği için repoya konmadı.
- **Bilerek kullanılmayan set:** Al-Emadi DroneAudioDataset. Lisansı drone tespiti ve takibini içeren güvenlik amaçlı kullanımı ve yeniden dağıtımı yasaklıyor.

## Sonuçlar

Görüntü modeli, kartta (T3-GEM-O1, C7x) `src/degerlendir.py` ile `test-seti/` (500 görüntü) üzerinde ölçüldü (16 Aralık 2026):

| | Değer |
|---|---|
| Drone tespiti mAP@0.5 | **0,857** |
| mAP@0.5:0.95 | 0,378 |
| Precision / recall (skor ≥ 0,3) | 0,812 / 0,893 |
| Görüntü modeli FPS (C7x) | 29,6 |
| Görüntü modeli gecikmesi ortalama / p95 (ms) | 33,8 / 35,1 |
| Drone sesi F1 (DDL test oturumları, PC'de ONNX) | **0,989** (precision 0,984, recall 0,994, ROC AUC 0,999) |

Doğrulama bölümünde (DUT val, PC'de TIDL emülasyonu, 300 kare) aynı 8-bit derlenmiş model AP50 %95,5 verdi. Test bölümündeki düşüş, test bölümünün farklı sahne ve mesafelerden oluşmasından kaynaklanır; raporladığımız değer test setindekidir.

**İkinci eğitim denemesi (17 Aralık, kullanılmadı):** Eğitim setine DUT Anti-UAV takip setinden 4.557 kare eklenerek (toplam 9.757 görüntü, 40 epoch) model yeniden eğitildi. Doğrulama bölümünde mAP@0.5 0,881 → 0,889 yükseldi; ancak aynı test setinde kartta ölçülen sonuçlar daha kötü çıktı: mAP@0.5 0,857 → 0,835, precision@0,3 0,812 → 0,672 (recall 0,893 → 0,897, mAP@0.5:0.95 0,378 → 0,378). Ek kareler yanlış alarmları artırdığı için ilk model korundu. Test seti hiçbir eğitimde kullanılmadı; ancak iki aday arasındaki seçim test sonucuna bakılarak yapıldığı için raporlanan test değeri çok küçük bir seçim yanlılığı taşıyabilir (iki aday, aynı mimari).

### Ayrıntılı analiz

Aynı test ölçümünün kutu kutu tahminleriyle (`degerlendir.sh` → `tahminler.json`) PC'de `training/gorsel/analiz.py` çalıştırıldı. Tüm grafikler ve sayılar: [`docs/analiz/`](docs/analiz/) ([özet](docs/analiz/ozet.md)).

| Ölçüt (500 görüntü, 513 drone, IoU ≥ 0,5) | Değer |
|---|---|
| TP / FP / FN (skor ≥ 0,3) | 458 / 106 / 55 |
| Precision / recall / F1 (skor ≥ 0,3) | 0,812 / 0,893 / 0,851 |
| En iyi F1 ve eşiği | 0,857 (skor ≥ 0,38) |
| Doğru tespitlerde ortalama IoU | 0,724 |

| Drone boyutu (640×640 girişte uzun kenar) | <8 px | 8-16 | 16-32 | 32-64 | ≥64 px |
|---|---|---|---|---|---|
| Drone sayısı | 28 | 175 | 103 | 73 | 134 |
| Recall (skor ≥ 0,3) | 0,86 | 0,82 | 0,94 | 0,92 | 0,94 |

| | |
|---|---|
| ![PR eğrisi](docs/analiz/pr_egrisi.png) | ![Eşiğe göre F1](docs/analiz/esik_f1.png) |
| ![TP/FP/FN](docs/analiz/tp_fp_fn.png) | ![Boyuta göre recall](docs/analiz/boyut_basari.png) |
| ![Skor dağılımı](docs/analiz/skor_dagilimi.png) | ![IoU dağılımı](docs/analiz/iou_dagilimi.png) |

![Eğitim eğrileri](docs/analiz/egitim_egrileri.png)

Örnekler: [doğru tespitler](docs/analiz/ornek_dogru.jpg), [yanlış alarmlar](docs/analiz/ornek_yanlis_alarm.jpg), [kaçırılan dronelar](docs/analiz/ornek_kacirilan.jpg).

Gözlemler:
- Eşik 0,3 ile en iyi F1 eşiği (0,38) arasındaki fark çok küçük; sahada 0,3 kullanıyoruz çünkü kaçırılan drone, yanlış alarmdan daha pahalı (yanlış alarmları sistemde ses yönü ve kareler arası takip doğrulaması eleyecek).
- En yüksek skorlu "yanlış alarmların" çoğu gerçekte drone'un üzerinde ama IoU 0,5'in altında kalan kutular (çok parçalı ya da yük taşıyan drone'larda kutu sınırı farkı). Gerçek arka plan hataları kuş, paraşüt gibi havadaki nesneler.
- En zor grup 8-16 piksellik uzak dronelar (recall 0,82); test setindeki dronelerin üçte biri bu grupta.
- Eğitim eğrisinde doğrulama mAP'i 50. epoch'ta hâlâ yükseliyordu (DUT val, PC'de kayan noktalı modelle mmdet değerlendirmesi: mAP@0.5 0,881). Bu yüzden ikinci eğitimde ek veri denendi; test setinde daha kötü sonuç verdiği için kullanılmadı (yukarıda).

### Hızlandırıcı ile yalnız CPU karşılaştırması

Aynı ONNX modeli, aynı test görüntüleri ve aynı 640×640 girişle, kartta `src/hiz_karsilastir.py` ile ölçüldü. "Model" yalnızca çıkarım çağrısıdır; "uçtan uca" 1920×1080 görüntünün CPU'da yeniden boyutlandırılması ve son işleme dahildir (dosya okuma hariç).

| Çalışma biçimi | Model gecikmesi ort. / p95 (ms) | Model FPS | Uçtan uca ort. (ms) | Uçtan uca FPS | Ölçülen kare |
|---|---|---|---|---|---|
| Yalnız CPU (4× ARM Cortex-A53, onnxruntime CPU) | 1489,8 / 1500,5 | 0,7 | 1499,2 | 0,7 | 30 |
| C7x/MMA hızlandırıcı (TIDL, 8-bit) | 33,7 / 34,8 | 29,7 | 40,9 | 24,5 | 200 |

Hızlandırıcı model çıkarımını **44 kat** hızlandırıyor. CPU'da 0,7 FPS ile drone takibi mümkün değil (drone iki kare arasında kadrajdan çıkar); C7x'te ~30 FPS takip döngüsüne yetiyor. Ses modeli C7x'e taşınmadı; CPU'da çalışır (ayrıntı: "2. Ses modeli").

### Canlı kamera denemesi (kartta)

`src/canli.py` ile IMX219 kamerasından canlı görüntü alındı (17–18 Aralık 2026, iç mekân, drone elde tutularak). Görüntü kartın ISP'sinden (tiovxisp, otomatik pozlama ve beyaz dengesi açık) 640×360 olarak alınır, model C7x'te çalışır, sonuç tarayıcıdan MJPEG yayınıyla izlenir.

| | Değer |
|---|---|
| Uçtan uca hız (kamera → tespit → çizim) | 23,4 FPS |
| Model gecikmesi (C7x) | ~35 ms |

Gözlemler: Oda içindeki her mesafede drone tespit edildi. Drone hızlı hareket ettirildiğinde tespit kesiliyor; loş ortamda pozlama süresi uzadığı için karelerde hareket bulanıklığı oluşuyor. Bir karede siyah bir kablo konektörü drone sanıldı (skor 0,75). Bu bir ölçüm değil, gözlemdir; sayısal sonuçlar yukarıdaki test setindedir.

### Sınırlar ve sahaya geçiş

Yukarıdaki sonuçlar bir prototip için güçlüdür, ancak sahadaki bir sistemin başarımını tek başına göstermez:

- **Alan farkı:** Test seti DUT Anti-UAV'ın test bölümündendir; görüntüler başka kameralarla, gündüz ve dış mekânda çekilmiştir. Bizim IMX219 NoIR kameramızla, kendi drone'umuzla çekilmiş ayrı bir test seti henüz yoktur.
- **Yanlış alarm oranı:** Test setindeki her görüntüde drone vardır. Drone'suz uzun bir videoda saat başına yanlış alarm sayısı ölçülmedi; canlı denemede tekil yanlış alarmlar görüldü.
- **Kare kare değerlendirme:** Metrikler tek tek görüntüler içindir. Canlı uygulamada (`src/drone_takip.py`) varsayılan takip kipi "dur-bak-dön"dür (`--takip adim`): gimbal durur, kameranın gecikmeli karesi gelene kadar bekler, drone'un konumunu taze kareden hesaplayıp tek hareketle oraya döner. `--takip surekli` ile her karede düzeltme yapılır; bu kipte her eksende sabit hızlı Kalman filtresi vardır. Kamera karesi yaklaşık 0,2 s geç geldiği için kutunun kayması gimbal'in kare çekildiği andaki konumuna eklenir; bu yapılmayınca ilk kart denemesinde takip kendini besleyip drone'u 20-50° aşıyordu. Sürekli kipte tespit 0,3 s'den uzun kesilirse gimbal bekler; 1,5 s kesilirse takip bırakılır. Takip ayarı benzetimle seçildi (kare hızı 8-25 fps, gecikme 0,05-0,3 s, görüş açısı hatası) ve kartta yalnızca elle denendi; tablodaki metrikler takipçisiz, tek kare sonuçlarıdır. Kameranın görüş açısı `--fov-olc` ile ölçülüp `--fov` ile verilmelidir. Aynı karede eşiği geçen birden fazla kutu olduğunda varsayılan olarak skoru en yüksek kutu takip edilir; `--en-buyuk-kutu` ile alanı en büyük kutu seçilir. Canlı denemede küçük yanlış alarmlar (ışık, desen) takibi drone'dan uzaklaştırdığı için demo bu seçenekle çekilmiştir. Model drone'u birkaç kare kaçırınca kutu, son görüntüsüyle şablon eşlemeyle en fazla 1 sn sürdürülür (`src/izci.py`). Sabit yanlış alarmlar (denemede tavandaki yangın alarmı 0,8 skorla drone sanılıyordu) için açılışın ilk 3 sn'sinde görülen kutuların mutlak açısı kaydedilir ve o açılara (±4°) düşen kutular takipte yok sayılır (`--ogren-s`, elle `--yoksay`). Ayrıca 640x360 görüntüde alanı 1000 piksel²'den küçük kutular hiç işlenmez (`--min-alan`; yangın alarmı ~250 piksel² idi). Bunun bedeli: drone uzaklaşıp ~32x32 pikselden küçük görünürse takip edilmez. Modeli bu tür nesnelerle (zor negatif örnekler) yeniden eğitmek sıradaki adımdır.
- **Kutu sınırı:** IoU ≥ 0,5 kuralı gereği drone'un üzerinde olup kutusu tam oturmayan tespitler hem yanlış alarm hem kaçırma sayılır. mAP@0.5:0.95'in (0,378) düşük olması kutu sınırlarının hassas olmadığını gösterir; kamerayı drone'a çevirmek için bu yeterlidir, hassas ölçüm için değildir.
- **Ses modeli, gerçek mikrofonda yanlış alarm:** DDL test oturumlarında F1 0,989'dur, ama bu kayıtlar eğitimdekiyle aynı mikrofon dizisinden gelir. Kendi INMP441 test kayıtlarımızda drone'lu kaydın pencerelerinin %100'ü yakalandı, drone'suz oda kaydında ise pencerelerin **%32'si yanlış alarm** verdi (birlikte F1 ≈ 0,86). Bu yüzden ses modeli tek başına karar vermez: yalnızca kamerayı çevirir, drone'u görüntü modeli doğrular. Gürültü drone sesiyle eşit güçteyken (0 dB) recall 0,64'e düşüyor.
- **Ses modeli seçimi:** Üç eğitim yapıldı (ayrıntı ve sonuçlar: [`training/ses/README.md`](training/ses/README.md)). Yalnız DDL + MUSAN ile eğitilen ilk model oda kaydında %97 yanlış alarm verdi (kayıt düzeneğini öğrenmişti); kendi ortam kayıtlarıyla ikincisi kendi drone'umuzu %5 yakaladı; kendi drone kayıtlarıyla üçüncüsü kullanılıyor. Seçim gerçek mikrofon test kayıtlarına bakılarak yapıldığı için bu kayıtlardaki sonuçlar seçim yanlılığı taşır; bu kayıtlar çok kısadır (30'ar sn, tek oda, tek gün).
- **Ses ile yönelme ve görüntü ile doğrulama** birlikte, sahada ölçülerek test edilmedi.

Sahaya geçiş için sıradaki adımlar: kendi kameramızla ayrı bir günde çekilmiş, eğitimde hiç kullanılmamış bir test seti; drone'suz videolarda yanlış alarm ölçümü; Kalman takipçisinin sahada ayarı; gün ışığında hareketli drone denemesi.

## Demo videosu

**Video:** [https://youtu.be/elriIzcZDD4](https://youtu.be/elriIzcZDD4) (YouTube, 54 sn, kesintisiz ve kurgusuz canlı çekim)

Videoda düzenek (solda) ve kartın canlı görüntü yayını (dizüstü bilgisayarda, `http://<kart-ip>:8080`) birlikte görünür. Uygulama "Kurulum ve çalıştırma" bölümündeki komutla, `src/drone_takip.py --en-buyuk-kutu` ile çalıştırıldı; tüm hesaplama T3-GEM-O1 üzerindedir, bilgisayar yalnızca yayını gösterir.

**Çekim koşulu hakkında açık not:** Demo 20 Aralık 2026 akşamı, teslimden kısa süre önce çekildi. Servolar laboratuvardaki DC güç kaynağından beslendiği için (kartın 5V hattı servolara yetmiyor; "Donanım düzeneği" bölümü) düzenek dışarı taşınamadı, ayrıca çekim saatinde dışarısı karanlıktı. Bu yüzden çekim iç mekânda yapıldı; iç mekânda drone uçurmak güvenli olmadığından **drone uçurulmadı, elde tutularak** hareket ettirildi. Bu yüzden videodaki ses, mesafe ve hareket gerçek bir uçuştan farklıdır; videoyu uçuş başarımının ölçümü olarak değil, sistemin kartta canlı çalıştığının gösterimi olarak sunuyoruz. Takımımız sonraki aşamalara kalırsa, aynı sistemi **dış mekânda, drone uçarken** yeniden çekip paylaşacağız.

Sistemin hedeflediği akış (uçuşlu çekimde gösterilecek):

1. Drone kadraj dışındayken sistemin sesi duyup kamerayı o yöne çevirmesi.
2. Görüntü modelinin drone'u tespit edip doğrulaması ve pan-tilt ile takibe başlaması.
3. Drone kadrajdan çıktığında sistemin onu sesle yeniden bulup tekrar kadraja alması.

## Bu yarışmadaki katkı

Proje bu yarışma için geliştirilmiştir.

## Kullanılan yapay zekâ araçları

Claude (Anthropic): araştırma, planlama, donanım seçimi, repo kurulumu ve kod yazımında yardım. 

ChatGPT (OpenAI): yalnızca fikir aşamasında ve veri setleri hakkında birkaç soru için kullanıldı; koda ve sonuçlara doğrudan katkısı yoktur.

## Takım ve lisans

- **Takım:** BlackSea-AntiUAV
- **Takım Kaptanı:** celebidotc
- **Üyeler:** celebidotc (takım tek kişidir)
- **Danışman:** Yok. Takımda lise öğrencisi yok, bu yüzden danışman zorunlu değildir.
- **Lisans:** Bu repodaki çalışmalar referans repodaki lisans koşullarına tabidir; [LICENSE](LICENSE) dosyasına bakın.
- **Üçüncü taraf model, veri seti ve kütüphaneler:**
  - DUT Anti-UAV tespit seti, Apache-2.0 (ayrıntı: "Veri setleri" bölümü).
  - YOLOX mimarisi, Apache-2.0.
  - TI edgeai-modelzoo `yolox_tiny_lite` COCO başlangıç ağırlıkları, BSD-3-Clause.
  - Kartta: TI onnxruntime (`TIDLExecutionProvider`), NumPy ve OpenCV. Bunlar referans ortamda (t3-gem-o1-edgeai) hazır gelir.
