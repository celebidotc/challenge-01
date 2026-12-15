# Sesle yönelen, görüntüyle doğrulayan drone tespit ve takip sistemi

> **Durum:** Bu klasör iskelet aşamasındadır. "(yapılacak)" yazan bölümler kod, model ve test seti hazırlandıkça doldurulacaktır.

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

(yapılacak: kesin bağlantılar ve fotoğraf eklenecek)

- **T3 Gemstone O1 geliştirme kartı:** Kamera, iki yapay zekâ modeli, yön hesabı, takip ve PID.
- **Kamera:** Raspberry Pi Camera Module v2 NoIR (Sony IMX219, 62° yatay görüş açısı), MIPI CSI ile karta bağlı. Pan-tilt düzeneğinin üstüne monte edilir.
- **Mikrofonlar:** 2 adet INMP441 I2S MEMS mikrofon, aralarında 10–15 cm mesafe, aynı I2S hattında sol ve sağ kanal (stereo, ortak saat).
- **Mikrofon arabirimi:** STM32 Nucleo-G4 kartı, yalnızca iki mikrofonun I2S sesini USB'ye aktaran bir ses arabirimi olarak kullanılır. Ayrıntısı aşağıda.
- **Gimbal:** 2 adet MG90S servo (pan: alt, 180°; tilt: üst) ve SG90/MG90S uyumlu pan-tilt braketi. Servolar doğrudan T3-GEM-O1'in 5V güç hattından beslenir ve kartın PWM pinlerinden sürülür. Servo besleme hattında 470–1000 µF kondansatör.

### Mikrofonlar için neden STM32 kullanıldı

Bu ara kart bir tercih değil, mecburiyettir:

- **Yön bulmak için iki mikrofonun aynı saatle örneklenmesi gerekir.** Sesin iki mikrofona ulaşma arasındaki fark mikrosaniyeler mertebesindedir. İki ayrı USB mikrofonun saatleri birbirinden bağımsız kaydığı için bu fark güvenilir ölçülemez; bu yüzden iki ayrı USB mikrofon kullanılamaz.
- **Hazır USB mikrofon dizileri Türkiye'de bulunamadı.** İki kanalı aynı saatle veren ve Linux'ta sürücüsüz çalışan USB mikrofon dizileri (ör. ReSpeaker USB Mic Array) yurt içi satış sitelerinde bulunamadı. Bulunabilen ReSpeaker modelleri Raspberry Pi'ye özel sürücü isteyen I2S HAT'lerdi.
- **I2S mikrofonları doğrudan T3-GEM-O1'e bağlamak doğrulanamadı.** Kullandığımız INMP441 mikrofonlar ortak saatli stereo kayıt için uygundur ama I2S arabirimiyle çalışır. T3-GEM-O1'in pin başlığında I2S (McASP) girişinin hazır ve belgelenmiş bir şekilde açılabildiğini doğrulayamadık. Teslim süresi içinde bu riski almamak için I2S sesi USB'ye aktaran bir ara kart kullandık.
- **Elde bulunan kart kullanıldı.** STM32 Nucleo-G4'te I2S arabirimi ve USB sanal seri port (ST-LINK) hazır olduğu için ek bir parça almaya gerek kalmadı.

**STM32 hiçbir hesap yapmaz.** Yalnızca iki mikrofonun ham ses örneklerini okuyup değiştirmeden USB üzerinden T3-GEM-O1'e aktarır; işlevi bir USB ses kartınınkiyle aynıdır. Servoları sürmez, yapay zekâ modeli ya da sinyal işleme çalıştırmaz. Spektrogram, drone sesi modeli, GCC-PHAT yön hesabı, görüntü modeli, takip, PID ve servo kontrolü dahil tüm hesaplama T3-GEM-O1 üzerinde yapılır (şartname: çıkarım işlemlerinin tamamı yalnızca T3-GEM-O1 üzerinde yapılır). Jüri Heyeti'nin çalıştırdığı `degerlendir.sh` de STM32 olmadan, yalnızca `test-seti/` ile çalışır.
- **Hedef:** Gerçek bir drone (demo videosunda canlı uçuş).

Düzenek fotoğrafı: (yapılacak: `docs/duzenek.jpg`)

## Kurulum ve çalıştırma

Referans ortam: T3 Gemstone OS Minimal v2026.1 (Ubuntu 22.04) + t3-gem-o1-edgeai 11.0.

Kurulum tamamlandıktan sonra uygulama internet bağlantısı olmadan çalışmalıdır.

```bash
# Kurulum (repo kök dizininden)
pip install -r takimlar/blacksea-antiuav/requirements.txt
# (yapılacak: model dosyası indirme / kurulum.sh adımları, STM32 ses aktarım yazılımının yüklenmesi)

# Uygulamayı çalıştırma
# (yapılacak: ör. sudo python3 takimlar/blacksea-antiuav/src/drone_takip.py)

# test-seti/ ile değerlendirme (repo kök dizininden; degerlendir.sh'ı çalıştırır)
sudo python3 olcum/calistir.py --takim blacksea-antiuav
```

## Model

Sistemde kendi eğittiğimiz iki model hızlandırıcıda çalışır.

**1. Görüntü modeli: drone tespiti**

- **Mimari:** (yapılacak) Hızlandırıcıya uygun küçük bir nesne dedektörü (ör. TI edgeai-tensorlab YOLOX-nano/tiny-lite), giriş boyutu kesinleşecek.
- **Model biçimi:** ONNX, TIDL ile AM67A (C7x) için derlenmiş.
- **Model dosyaları:** (yapılacak) `model/` altında ya da `model/indir.txt` içindeki HuggingFace/Kaggle bağlantısı.
- **Görev türü:** Nesne tespiti.
- **Başarım metriği ve gerekçesi:** (yapılacak, önerilen) **mAP@0.5.** Takip için drone'un kadrajda doğru yerde bulunması gerekir; kutunun kabaca doğru olması (IoU ≥ 0,5) servoyu doğru yöne çevirmeye yeter. Ek metrikler: precision, recall, FPS, ortalama ve p95 gecikme.
- **Eğitim verisi:** (yapılacak) Açık drone tespit veri setleri; seçim ve lisans kontrolü sürüyor. Kendi drone'umuzun görüntüleri de eklenecek.
- **Test verisi:** (yapılacak) `test-seti/` altında, nesne tespiti biçiminde (`siniflar.txt`, `goruntuler/`, YOLO `etiketler/`). Eğitimde hiç kullanılmamış görüntülerden oluşur.
- **Eğitim süreci:** (yapılacak) PC'de (NVIDIA GPU, WSL2 Ubuntu 22.04) ince ayar; betikler `training/` altında.
- **Hızlandırıcıya derleme:** (yapılacak) TI edgeai-tidl-tools ile ONNX → TIDL derlemesi.
- **Hızlandırıcıda / CPU'da çalışan kısım:** (yapılacak) Dedektör C7x'te; kamera okuma, ön işleme, takip ve PID ARM CPU'da.
- **Hazır model kullanıldıysa:** (yapılacak) Başlangıç ağırlıklarının kaynağı ve lisansı yazılacak.

**2. Ses modeli: drone sesi sınıflandırma**

- **Mimari:** (yapılacak) Log-mel spektrogram girişli küçük bir CNN.
- **Model biçimi:** ONNX, TIDL ile AM67A (C7x) için derlenmiş.
- **Görev türü:** Ses sınıflandırma (drone sesi var / yok).
- **Başarım metriği ve gerekçesi:** (yapılacak, önerilen) **Doğruluk ve F1.** Ses modeli kamerayı yönlendirme kararını verir; yanlış alarm kamerayı boşa çevirir, kaçırma ise drone'u fark etmemek demektir. F1 ikisini birlikte ölçer.
- **Eğitim verisi:** (yapılacak) Açık drone sesi veri setleri; seçim ve lisans kontrolü sürüyor. Kendi drone'umuzun ses kayıtları da eklenecek.
- **Test verisi:** (yapılacak) `test-seti/ses/` altında, eğitimde kullanılmamış kayıtlar.
- **Eğitim süreci:** (yapılacak) PC'de; betikler `training/` altında.
- **Hızlandırıcıda / CPU'da çalışan kısım:** (yapılacak) CNN C7x'te; spektrogram hesabı ve GCC-PHAT yön bulma ARM CPU'da; servo PWM üretimi de T3-GEM-O1'de; STM32 yalnızca ham sesi USB'ye aktarır.

## Sonuçlar

(yapılacak) `olcum/calistir.py` ile `test-seti/` üzerinde elde edilen sonuçlar (`sonuc.json`).

| | Değer |
|---|---|
| Drone tespiti mAP@0.5 | (yapılacak) |
| Drone sesi F1 | (yapılacak) |
| FPS | (yapılacak) |
| Gecikme ortalama / p95 (ms) | (yapılacak) |

### Hızlandırıcı ile yalnız CPU karşılaştırması

Aynı modeller, aynı test verisi ve aynı giriş boyutuyla üç farklı çalışma biçiminde ölçülmüştür. Değerler `olcum/calistir.py` ile alınacaktır.

| Çalışma biçimi | Görüntü modeli FPS | Görüntü gecikmesi ort. / p95 (ms) | Ses modeli gecikmesi ort. / p95 (ms) | Uçtan uca takip döngüsü FPS | mAP@0.5 | Ses F1 |
|---|---|---|---|---|---|---|
| Yalnız CPU (4× ARM Cortex-A53) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) |
| Tek C7x hızlandırıcı çekirdeği (iki model aynı çekirdekte) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) |
| İki C7x çekirdeği (görüntü ve ses modeli ayrı çekirdeklerde) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) | (ölçülecek) |

(yapılacak) Sonuçların yorumu: hız kazanımı, hızlandırıcıya derlemenin (nicemleme) doğruluğa etkisi ve FPS'in takip kalitesine etkisi (yüksek FPS'te drone'un kadrajdan kaçmadan izlenmesi).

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
- **Danışman:** (yapılacak: var / yok; lise takımları için zorunludur)
- **Lisans:** Bu repodaki çalışmalar referans repodaki lisans koşullarına tabidir; [LICENSE](LICENSE) dosyasına bakın.
- **Üçüncü taraf model, veri seti ve kütüphaneler:** (yapılacak: adı, kaynağı, lisansı)
