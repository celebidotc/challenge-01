# Sesle yönelen, görüntüyle doğrulayan drone tespit ve takip sistemi

> **Durum:** Görüntü modeli eğitildi ve kartta test setiyle ölçüldü; mikrofonlar, ses yönü kodu ve servolar kartta denendi. "(yapılacak)" yazan bölümler henüz tamamlanmamış işlerdir.

İki mikrofonla pervane sesinin geldiği yönü bulup kamerayı o yöne çeviren, görüntüde drone'u tespit edip iki servolu pan-tilt düzeneğiyle kadrajın ortasında tutan, iki yapay zekâ modelini (ses ve görüntü) T3 Gemstone O1'in hızlandırıcısında çalıştıran bir sistem.

## Problem ve kullanım senaryosu

Küçük drone'lar tesis, kamp alanı ya da etkinlik alanı gibi korunması gereken yerlerin üzerinde fark edilmeden uçabilir. Sabit bir kamera dar bir açıyı görür; drone kadraj dışındayken onu fark edemez. Bu proje iki duyuyu birleştirir:

1. **Ses:** İki mikrofonlu dizi sürekli dinler. Kendi eğittiğimiz ses modeli "drone sesi var mı?" sorusunu yanıtlar, sinyal işleme (GCC-PHAT) sesin sağdan mı soldan mı, hangi açıdan geldiğini bulur.
2. **Yönelme:** Pan servosu kamerayı sesin geldiği yöne çevirir.
3. **Görüntü:** Kendi eğittiğimiz görüntü modeli kameradaki drone'u tespit eder ve doğrular.
4. **Takip:** Drone'un kutusu ile görüntü merkezi arasındaki fark PID kontrolcüsüyle servolara verilir; drone kadrajın ortasında tutulur. Drone kaybolursa sistem kısa bir süre son yönde arar, sonra ses ile yeniden yönelir.

Çıkarımın kartta (uçta) yapılmasının gerekçeleri:

- **Gecikme:** Takip döngüsünde her karede tespit gerekir. Görüntüyü buluta gönderip yanıt beklemek drone'un kadrajdan kaçmasına yol açar; yüksek FPS ancak yerel hızlandırıcıyla sağlanır.
- **Bağlantısız çalışma:** Sahada internet olmayabilir; sistem tamamen kendi başına çalışır.
- **Gizlilik ve güvenlik:** Görüntü ve ses cihazdan dışarı çıkmaz.
- **Düşük güç ve boyut:** Tek bir küçük kart, ayrı bir bilgisayar gerektirmeden iki modeli aynı anda çalıştırır.

## Donanım düzeneği

- **T3 Gemstone O1 geliştirme kartı:** Kamera, iki yapay zekâ modeli, yön hesabı, takip ve PID.
- **Kamera:** Raspberry Pi Camera Module v2 NoIR (Sony IMX219, 62° yatay görüş açısı), MIPI CSI ile karta bağlı. Pan-tilt düzeneğinin üstüne monte edilir.
- **Mikrofonlar:** 2 adet INMP441 I2S MEMS mikrofon, aralarında 21 cm mesafe, aynı I2S hattında sol ve sağ kanal (stereo, ortak saat). Doğrudan T3-GEM-O1'in 40-pin başlığındaki McASP0 (I2S) girişine bağlıdır; ara kart yoktur.
- **Gimbal:** 2 servo (pan: alt, tilt: üst) ve plastik pan-tilt braketi. Servolar T3-GEM-O1'in 5V hattından beslenir ve kartın PWM pinlerinden sürülür: pan pin 33 (EPWM1), tilt pin 32 (ECAP0). Kalibrasyon sınırları [`src/README.md`](src/README.md) içinde. Servo besleme hattında 470–1000 µF kondansatör.
- **Hedef:** Gerçek bir drone (demo videosunda canlı uçuş).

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

Spektrogram, drone sesi modeli, GCC-PHAT yön hesabı, görüntü modeli, takip, PID ve servo kontrolü dahil tüm hesaplama T3-GEM-O1 üzerinde yapılır. Jüri Heyeti'nin çalıştırdığı `degerlendir.sh` mikrofon olmadan, yalnızca `test-seti/` ile çalışır.

Düzenek fotoğrafı: (yapılacak: `docs/duzenek.jpg`)

## Kurulum ve çalıştırma

Referans ortam: T3 Gemstone OS Minimal v2026.1 (Ubuntu 22.04) + t3-gem-o1-edgeai 11.0.

Kurulum tamamlandıktan sonra uygulama internet bağlantısı olmadan çalışmalıdır.

```bash
# Kurulum (repo kök dizininden)
pip install -r takimlar/blacksea-antiuav/requirements.txt
# (yapılacak: model dosyası indirme / kurulum.sh adımları)
# Demo düzeneği için mikrofon kurulumu: donanim/i2s-mikrofon/kurulum.sh (yukarıya bakın)

# Canlı uygulama (kamera + ses + gimbal). Canlı görüntü: http://<kart-ip>:8080
# İlk 1 sn ortam sessiz olmalı. --ses-model ile drone sesi modeli (ONNX) eklenir.
sudo bash -c 'source /opt/edgeai-gst-apps/scripts/setup_cameras.sh; source /opt/t3-edgeai-env; \
    python3 takimlar/blacksea-antiuav/src/drone_takip.py'

# test-seti/ ile değerlendirme (repo kök dizininden; degerlendir.sh'ı çalıştırır)
sudo python3 olcum/calistir.py --takim blacksea-antiuav
```

## Model

Sistemde kendi eğittiğimiz iki model hızlandırıcıda çalışır.

**1. Görüntü modeli: drone tespiti**

- **Mimari:** YOLOX-tiny-lite (TI edgeai-mmdetection), 640×640 giriş. "lite" sürüm, hızlandırıcıda desteklenmeyen aktivasyonları ReLU ile değiştirir; böylece ağın tamamı C7x'te çalışır (271/271 düğüm, tek TIDL alt grafiği). 640 giriş seçildi çünkü eğitim verisinde drone'lar çok küçük: 416 girişte kutuların ~%37'si 8 pikselden küçük kalıyor.
- **Model biçimi:** ONNX, TIDL ile AM67A (C7x) için derlenmiş.
- **Model dosyaları:** [`model/drone_dedektor/`](model/drone_dedektor/) (ModelMaker paketi: `model/model.onnx`, `artifacts/` TIDL derlemesi, `param.yaml`; ayrıntı ve SHA256: [`model/README.md`](model/README.md)).
- **Görev türü:** Nesne tespiti.
- **Başarım metriği ve gerekçesi:** **mAP@0.5.** Takip için drone'un kadrajda doğru yerde bulunması gerekir; kutunun kabaca doğru olması (IoU ≥ 0,5) servoyu doğru yöne çevirmeye yeter. Ek metrikler: precision, recall, FPS, ortalama ve p95 gecikme.
- **Eğitim verisi:** [DUT Anti-UAV tespit seti](https://github.com/wangdongdut/DUT-Anti-UAV) (Apache-2.0): eğitim bölümü 5.200 RGB görüntü (1920×1080 ağırlıklı), tek sınıf (UAV → `drone`), Pascal VOC XML kutular; COCO JSON'a `training/gorsel/dut_voc2coco.py` ile çevrildi. Doğrulama: aynı setin val bölümü (2.600 görüntü). (yapılacak: DUT takip setinden seyrek kareler ek eğitim verisi olarak denenecek.)
- **Test verisi:** `test-seti/` altında, nesne tespiti biçiminde (`siniflar.txt`, `goruntuler/`, YOLO `etiketler/`): DUT Anti-UAV **test** bölümünden (2.200 görüntü) sabit tohumla seçilen 500 görüntü. Bu bölüm eğitimde ve model seçiminde hiç kullanılmadı.
- **Eğitim süreci:** PC'de (RTX 3050 4 GB, WSL2 Ubuntu 22.04), TI edgeai-tensorlab ModelMaker ile COCO'da önceden eğitilmiş ağırlıktan ince ayar: 50 epoch, batch 8, çok ölçekli eğitim (448–768), mosaic/mixup/HSV/yatay çevirme (YOLOX varsayılanları), ~4 saat. Ayrıntı ve kurulum notları: [`training/gorsel/README.md`](training/gorsel/README.md).
- **Hızlandırıcıya derleme:** ModelMaker → edgeai-benchmark → TIDL 11.0 (`t3-gem-o1-edgeai 11.0` ile aynı sürüm), 8-bit nicemleme, 25 kare kalibrasyon. Kartta onnxruntime `TIDLExecutionProvider` ile çalışır (`src/dedektor.py`).
- **Hızlandırıcıda / CPU'da çalışan kısım:** Dedektörün tamamı (NMS dahil, 271/271 düğüm) C7x'te; görüntü okuma, yeniden boyutlandırma, takip ve PID ARM CPU'da.
- **Hazır model kullanıldıysa:** Başlangıç ağırlıkları TI'nin COCO'da eğittiği `yolox_tiny_lite_416x416_20220217_checkpoint.pth` (TI edgeai-modelzoo, BSD-3-Clause; mimari YOLOX, Apache-2.0). Drone sınıfı için tamamı kendimiz ince ayarladık.

**2. Ses modeli: drone sesi sınıflandırma**

- **Mimari:** (yapılacak) Log-mel spektrogram girişli küçük bir CNN.
- **Model biçimi:** ONNX, TIDL ile AM67A (C7x) için derlenmiş.
- **Görev türü:** Ses sınıflandırma (drone sesi var / yok).
- **Başarım metriği ve gerekçesi:** (yapılacak, önerilen) **Doğruluk ve F1.** Ses modeli kamerayı yönlendirme kararını verir; yanlış alarm kamerayı boşa çevirir, kaçırma ise drone'u fark etmemek demektir. F1 ikisini birlikte ölçer.
- **Eğitim verisi:** Drone var: DDL gerçek drone ses kayıtları (CC BY 4.0). Drone yok: MUSAN ve Speech Commands arka plan sesleri (DDL'de drone'suz kayıt yok). Ayrıntı, atıf ve kısayol öğrenmeye karşı alınan önlemler: [`training/ses/README.md`](training/ses/README.md). Kendi drone'umuzun INMP441 kayıtları alındığında eklenecek.
- **Test verisi:** (yapılacak) `test-seti/ses/` altında, eğitimde kullanılmamış kayıtlar.
- **Eğitim süreci:** (yapılacak) PC'de; betikler `training/` altında.
- **Hızlandırıcıda / CPU'da çalışan kısım:** (yapılacak) CNN C7x'te; spektrogram hesabı ve GCC-PHAT yön bulma ARM CPU'da; ses I2S ile doğrudan karta gelir; servo PWM üretimi de T3-GEM-O1'de.

### Veri setleri

Şu anki modeller yalnızca aşağıdaki veriyle eğitildi ve test edildi. Ham veri repoda yoktur, yalnızca `test-seti/` altındaki 500 görüntü repodadır.

| Veri seti | Kaynak | Boyut ve içerik | Etiket biçimi | Lisans | Nerede kullanıldı |
|---|---|---|---|---|---|
| DUT Anti-UAV, tespit bölümü | [github.com/wangdongdut/DUT-Anti-UAV](https://github.com/wangdongdut/DUT-Anti-UAV) | 10.000 RGB görüntü (5.200 eğitim, 2.600 doğrulama, 2.200 test), çoğu 1920×1080. Dış mekânda gökyüzü, bina ve ağaç önünde farklı boy ve uzaklıkta drone'lar. Tek sınıf (UAV). | Pascal VOC XML kutular. Eğitim için COCO JSON'a, test seti için YOLO biçimine çevrildi (`training/gorsel/dut_voc2coco.py`). | Apache-2.0 | Eğitim: train bölümü. Model seçimi: val bölümü. `test-seti/`: test bölümünden sabit tohumla 500 görüntü. |

| DDL: Drone Detection and Localization using sound, gerçek kayıtlar (`MLSP_2022_Real_Data.zip`) | [zenodo.org/record/6459183](https://zenodo.org/record/6459183), DOI [10.5281/zenodo.6459183](https://doi.org/10.5281/zenodo.6459183) | 12,6 GB. İngiltere'de kırsal (Port Talbot) ve banliyö (Guildford) ortamında, 8 kanallı mikrofon dizisiyle 96 kHz'te kaydedilmiş 100 ms'lik WAV parçaları. DJI Mini 2 ve DJI Phantom 4 Pro, 20–275 m uzaklıkta; ayrıca drone'suz arka plan oturumları. | Etiket dosya adında: drone modeli (`MINI` / `PRO4` / drone yok `XXXX`), yön, uzaklık, irtifa. | CC BY 4.0 | Ses modeli (yapılıyor): drone var / yok sınıfları. |

| MUSAN: `noise` tamamı, `speech` ve `music` bir kısmı | [openslr.org/17](https://openslr.org/17) | Toplam 11 GB'lık derlemeden: ≈6 saat ortam ve teknik gürültü (rüzgâr, yağmur, araba, gök gürültüsü, ayak sesi, hayvan sesleri), en çok 5'er saat konuşma ve müzik. 16 kHz WAV. | Klasör adı = tür; hepsi "drone yok". | CC BY 4.0 / kamu malı | Ses modeli: drone yok sınıfı. Dosya bazında %70 / %15 / %15 bölündü. |
| Speech Commands v0.02, `_background_noise_` | [arXiv:1804.03209](https://arxiv.org/abs/1804.03209) | 6 dosya, ≈5 dk arka plan sesi (beyaz/pembe gürültü, musluk, bulaşık, egzersiz bisikleti). | "Drone yok". | CC BY 4.0 | Ses modeli: drone yok sınıfı. |

- **DDL atfı (CC BY 4.0 gereği):** S. Safavi, Ö. Çaylı, M. A. Safavi, B. Cook, W. Wang, "DDL: Dataset and Baseline Methods for Drone Detection and Localization Using Sound", Zenodo, 2023, DOI 10.5281/zenodo.6459183; makale: IEEE MLSP 2025. Veri değiştirilmeden kullanılır; eğitim betiği kayıtları tek kanala indirip 16 kHz'e örnekler ve log-mel spektrograma çevirir. Ham veri repoda yoktur.
- **Ses modeli için kendi kayıtlarımız:** henüz yok. Kendi drone'umuzun ve ortamın INMP441 ile kayıtları alındığında bu tabloya eklenecek.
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
| Drone sesi F1 | (yapılacak) |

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

Hızlandırıcı model çıkarımını **44 kat** hızlandırıyor. CPU'da 0,7 FPS ile drone takibi mümkün değil (drone iki kare arasında kadrajdan çıkar); C7x'te ~30 FPS takip döngüsüne yetiyor. (yapılacak: ses modeli eklendiğinde iki modelin aynı / ayrı C7x çekirdeklerinde ölçümü.)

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
- **Kare kare değerlendirme:** Metrikler tek tek görüntüler içindir. Canlı uygulamada (`src/drone_takip.py`) kareler arası takip için her eksende sabit hızlı Kalman filtresi vardır. Kamera karesi yaklaşık 0,2 s geç geldiği için kutunun kayması gimbal'in kare çekildiği andaki konumuna eklenir; bu yapılmayınca ilk kart denemesinde takip kendini besleyip drone'u 20-50° aşıyordu. Tespit 0,3 s'den uzun kesilirse gimbal bekler. Takip ayarı benzetimle seçildi (kare hızı 8-25 fps, gecikme 0,05-0,3 s, görüş açısı hatası) ve kartta yalnızca elle denendi; tablodaki metrikler takipçisiz, tek kare sonuçlarıdır. Kameranın görüş açısı `--fov-olc` ile ölçülüp `--fov` ile verilmelidir. Aynı karede eşiği geçen birden fazla kutu olduğunda varsayılan olarak skoru en yüksek kutu takip edilir; `--en-buyuk-kutu` ile alanı en büyük kutu seçilir. Canlı denemede küçük yanlış alarmlar (ışık, desen) takibi drone'dan uzaklaştırdığı için demo bu seçenekle çekilmiştir. Model drone'u birkaç kare kaçırınca kutu, son görüntüsüyle şablon eşlemeyle en fazla 1 sn sürdürülür (`src/izci.py`). Sabit yanlış alarmlar (denemede tavandaki yangın alarmı 0,8 skorla drone sanılıyordu) için açılışın ilk 3 sn'sinde görülen kutuların mutlak açısı kaydedilir ve o açılara (±4°) düşen kutular takipte yok sayılır (`--ogren-s`, elle `--yoksay`). Ayrıca 640x360 görüntüde alanı 1000 piksel²'den küçük kutular hiç işlenmez (`--min-alan`; yangın alarmı ~250 piksel² idi). Bunun bedeli: drone uzaklaşıp ~32x32 pikselden küçük görünürse takip edilmez. Modeli bu tür nesnelerle (zor negatif örnekler) yeniden eğitmek sıradaki adımdır.
- **Kutu sınırı:** IoU ≥ 0,5 kuralı gereği drone'un üzerinde olup kutusu tam oturmayan tespitler hem yanlış alarm hem kaçırma sayılır. mAP@0.5:0.95'in (0,378) düşük olması kutu sınırlarının hassas olmadığını gösterir; kamerayı drone'a çevirmek için bu yeterlidir, hassas ölçüm için değildir.
- **Ses modeli:** Henüz eğitilmedi; ses ile yönelme ve görüntü ile doğrulama birlikte test edilmedi.

Sahaya geçiş için sıradaki adımlar: kendi kameramızla ayrı bir günde çekilmiş, eğitimde hiç kullanılmamış bir test seti; drone'suz videolarda yanlış alarm ölçümü; Kalman takipçisinin sahada ayarı; gün ışığında hareketli drone denemesi.

## Demo videosu

(yapılacak) YouTube bağlantısı (liste dışı ya da herkese açık), 30–90 saniye, kesintisiz ve kurgusuz canlı çekim.

Planlanan akış:

1. Drone kadraj dışındayken sistemin sesi duyup kamerayı o yöne çevirmesi.
2. Görüntü modelinin drone'u tespit edip doğrulaması ve pan-tilt ile takibe başlaması.
3. **Drone kadrajdan çıktığında sistemin onu sesle yeniden bulup tekrar kadraja alması.**

## Bu yarışmadaki katkı

Proje bu yarışma için geliştirilmiştir.

## Kullanılan yapay zekâ araçları

Claude (Anthropic): araştırma, planlama, donanım seçimi, repo kurulumu ve kod yazımında yardım. (yapılacak: kullanılan diğer araçlar eklenecek)

## Takım ve lisans

- **Takım:** BlackSea-AntiUAV
- **Takım Kaptanı:** celebidotc
- **Üyeler:** (yapılacak: GitHub kullanıcı adları)
- **Danışman:** Yok. Takımda lise öğrencisi yok (bir üniversite mezunu, bir üniversite öğrencisi), bu yüzden danışman zorunlu değildir.
- **Lisans:** Bu repodaki çalışmalar referans repodaki lisans koşullarına tabidir; [LICENSE](LICENSE) dosyasına bakın.
- **Üçüncü taraf model, veri seti ve kütüphaneler:**
  - DUT Anti-UAV tespit seti, Apache-2.0 (ayrıntı: "Veri setleri" bölümü).
  - YOLOX mimarisi, Apache-2.0.
  - TI edgeai-modelzoo `yolox_tiny_lite` COCO başlangıç ağırlıkları, BSD-3-Clause.
  - Kartta: TI onnxruntime (`TIDLExecutionProvider`), NumPy ve OpenCV. Bunlar referans ortamda (t3-gem-o1-edgeai) hazır gelir.
