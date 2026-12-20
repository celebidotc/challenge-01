# src/

Kart üzerinde çalışan uygulamanın ve çıkarım kodunun kaynak kodu. Çıkarımın tamamı T3-GEM-O1 üzerinde yapılır; kurulum tamamlandıktan sonra uygulama internet bağlantısı olmadan çalışır.

Planlanan dosyalar:

| Dosya | Görev |
|---|---|
| `degerlendir.py` | `test-seti/` üzerinde metrikleri ölçüp `sonuc.json` yazar (`degerlendir.sh` çağırır) |
| `drone_takip.py` | Canlı uygulama: ses yoksa tarama, kararlı ses gelince o yöne dönme, kamera drone'u görünce takip. Ses modeli `model/drone_ses/ses_dedektor.onnx` varsayılan olarak yüklenir (`--ses-model ''` ile kapatılır; `ses_ozellik.py` `training/ses/` ya da `src/` altında olmalı). Görüş açısı ölçümü `--fov-olc`, takip ayarı `--fov`, `--gecikme`, `--kamera-ters-x/-y`; `--en-buyuk-kutu`: aynı karede birden fazla aday kutu olursa alanı en büyüğü takip edilir; `--ogren-s`/`--yoksay`: sabit yanlış alarmları yok say; `--min-alan`: küçük kutuları at |
| `takip_mantik.py` | Bu kararların donanımdan bağımsız mantığı (tarama, ses kararlılık kuralı, görüntü takibi); `tests/test_takip_mantik.py` ile test edilir |
| `izci.py` | Model drone'u birkaç kare kaçırınca kutuyu sürdüren şablon izci ve takipteyken yakın zayıf kutuları kabul eden seçim; `tests/test_izci.py` |
| `kamera.py` (yapılacak) | CSI kameradan görüntü okuma, ayrı thread, yalnızca en son kare |
| `ses_yon.py` | Stereo sesten GCC-PHAT ile yön bulma (kanal takası, kazanç eşitleme, sessizlik eşiği), açı yumuşatma ve açıyı pan servo komutuna çevirme. Yalnızca numpy, donanımdan bağımsız |
| `servo_pwm.py` | Servoları sysfs PWM ile sürme. Tilt: HAT pin 32 (ECAP0), 1075 us yukarı, 1500 orta, 1850 aşağı sınırı (kırpılır). Pan: HAT pin 33 (EPWM1 kanal B). pwmchip denetleyici adresinden bulunur |
| `gimbal_senaryo.py` | İki servo birlikte: x (pan, -90..+90) / y (tilt, -45..+45) koordinatlarıyla tarama turu, sese hızlı ama yumuşak dönüş, dairesel drone takibi. Ses yokken sürekli tarama `tarama_dongusu` ile |
| `canli.py` | Canlı kamera + görüntü modeli (C7x), tarayıcıda MJPEG yayını (`--yayin 8080`) |
| `tilt_ayar.py` | Tilt sıfır ayarı: canlı kamera (ortada artı işareti) + klavyede `+` yukarı / `-` aşağı, son darbe değerini yazar |
| `servo_deneme.py` | Tilt servosu denemesi (onaylı son hal): ortadan yukarı, aşağı, tekrar orta; yumuşak 50 adım |
| `ses_yon_servo.py` | Canlı: `arecord` ile mikrofonları okur; drone sesi modeli "drone var" derse pan servosunu sesin yönüne çevirir (`--ses-model-yok` ile model kapatılır) |
| `ses_model.py` | Drone sesi modelinin canlı çıkarımı: son 1 sn → tek kanal, 16 kHz (eğitimdeki `resample_poly` ile birebir aynı numpy uygulaması) → log-mel (`training/ses/ses_ozellik.py`) → onnxruntime, ARM CPU. Varsayılan 0,5 sn'de bir çalışır |
| `gimbal.py` (yapılacak) | Görüntüdeki kutuya göre PID ile pan-tilt takibi |

## Tilt servosu denemesi (`servo_deneme.py`)

Pin 32'deki servo fiziksel olarak tilt eksenidir (küçük darbe yukarı, büyük darbe aşağı).
Projenin nihai tilt sınırları: 1075 us (yukarı, yol %15 kısa) / 1500 us (orta) /
1850 us (aşağı, yol %30 kısa; servo 2000'e inemiyor), periyot 20 ms. Değerler `servo_pwm.py`'de.

```bash
sudo python3 takimlar/blacksea-antiuav/src/servo_deneme.py
```

## Ses yönü ile pan servosu (`ses_yon_servo.py`)

Mikrofonlar: iki INMP441, doğrudan kartın I2S (McASP0) hattında (kurulum: `../donanim/i2s-mikrofon/`), ALSA `hw:0,0`, stereo S32_LE 44100 Hz (24 bit veri üst bitlerde).
Kartta doğrulanan kanal düzeni: kanal 0 fiziksel olarak SAĞDAKİ, kanal 1 SOLDAKİ mikrofon;
iki kanalın seviye oranı denemeden denemeye değiştiği için kazanç düzeltmesi yapılmaz. Betiğin varsayılanları
buna göredir (kanal takası açık, `--kazanc1 1.0`). Açı kuralı: 0° tam ön, pozitif açı sağ.

Drone sesi modeli (`model/drone_ses/ses_dedektor.onnx`) varsayılan olarak açıktır: son 1 saniyede
drone olasılığı `--ses-esik` (0,5) altındaysa servo dönmez, böylece konuşma gibi drone olmayan seslere
dönülmez. Model 0,5 sn'de bir, son 1 sn'ye bakarak ARM CPU'da çalışır; ekranda `drone 0.87` gibi
olasılık yazılır. onnxruntime ya da model dosyası bulunamazsa uyarı yazılır ve yalnızca ses yönüyle
çalışılır. Ses modeli kendi oda kaydımızda %32 yanlış alarm verdiği için kamerayı yalnızca yönlendirir;
drone'u görüntü modeli doğrular.

```bash
# Servo olmadan açıları ve drone olasılığını izle (ilk 1 saniye ortam sessiz olmalı: gürültü tabanı ölçülür)
bash -c 'source /opt/t3-edgeai-env; python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --kuru'

# Pan servosu pin 33'te (sysfs PWM root ister)
sudo bash -c 'source /opt/t3-edgeai-env; python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py'

# Modelsiz, her sese dönen eski davranış
sudo python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --ses-model-yok

# Kanal kazancını ölç: ses kaynağını iki mikrofonun tam ortasının önüne koy
python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --kazanc-olc 5
```

Sık kullanılan ayarlar:

- `--mik-arasi-cm`: iki mikrofonun ses delikleri arası (varsayılan 21, final düzenekte ölçülen değer). Mikrofonlar yer değiştirirse yeniden ölçüp girin.
- Pan, kartta kalibre edilen eşlemeyle sürülür (orta 1500 us, sağ 600, sol 2200; `servo_pwm.py`). `--maks-adim`: pan'ın bir blokta (~93 ms) en fazla döneceği derece (varsayılan 12). Çıkışta (Ctrl+C) pan yavaşça ortaya döner, sonra PWM kapanır.
- `--ters`: servo sesin tersi yöne dönüyorsa.
- `--mod goreli`: mikrofonlar kamerayla birlikte dönüyorsa (varsayılan `mutlak`: mikrofonlar sabit).
- `--esik`: sessizlik eşiği, gürültü tabanının katı (varsayılan 2.5; oda denemesinde drone sesi 5 m'de 4-6x idi).
- `--tilt-pin 32`, `--tilt-aci`: tilt servosu (pin 32) için. Tilt darbesi 1075-1850 us'ye kırpılır. İki mikrofon yalnızca yatay yön verdiği için tilt sabit açıda tutulur.
- `--ses-esik`, `--ses-aralik`, `--ses-model-yok`: drone sesi modeli kapısı (varsayılan 0,5 olasılık, 0,5 sn'de bir).
- `--csv log.csv`: her bloğun seviye, güven, açı ve drone olasılığını kaydeder. `--wav kayit.wav`: canlı yerine kayıttan oynatır.

İki mikrofonlu dizi önü ve arkayı ayırt edemez; arkadan gelen ses öndeki ayna açısında görünür.

Testler (donanım gerekmez, sentetik stereo sinyallerle):

```bash
python3 -m pytest takimlar/blacksea-antiuav/tests -q
```
