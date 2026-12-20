# İki INMP441 I2S mikrofonun T3 Gemstone O1'e doğrudan bağlanması

İki INMP441 MEMS mikrofon, kartın 40-pin başlığındaki McASP0 (I2S) hattına doğrudan bağlanır ve
ALSA'da tek bir stereo ses kartı olarak görünür. İki kanal aynı saatle örneklendiği için sesin
iki mikrofona varış farkı (GCC-PHAT ile yön hesabı) güvenilir ölçülür. Ara kart gerekmez.

Kartta denendi: T3 Gemstone O1, Ubuntu 22.04.5, çekirdek 6.12.24-ti (Aralık 2026).

| Dosya | İçerik |
|---|---|
| [`k3-am67a-t3-gem-o1-i2s-mic-inmp441.dts`](k3-am67a-t3-gem-o1-i2s-mic-inmp441.dts) | Aygıt ağacı overlay kaynağı (McASP0 I2S master, yalnızca kayıt, 2 × 32 bit slot) |
| [`kurulum.sh`](kurulum.sh) | Paketleri kurar, overlay'i derleyip `/boot/uEnv.txt`'ye ekler, modülleri açılışta yükletir |

## Kablolama

40-pin numaraları Raspberry Pi ile aynıdır.

| INMP441 pini | Mikrofon 1 (ALSA kanal 0) | Mikrofon 2 (ALSA kanal 1) |
|---|---|---|
| VDD | pin 1 (3.3V) | pin 17 (3.3V) |
| GND | GND (ör. pin 9) | GND (ör. pin 14) |
| SCK | pin 12 (GPIO18, MCASP0_ACLKX), ortak | pin 12, ortak |
| WS | pin 35 (GPIO19, MCASP0_AFSX), ortak | pin 35, ortak |
| SD | pin 38 (GPIO20, MCASP0_AXR0), ortak | pin 38, ortak |
| L/R | GND | 3.3V (düzenekte modülün kendi VDD pinine kısa kabloyla bağlı) |
| 16 Aralık testindeki yeri | **sağdaki** mikrofon | **soldaki** mikrofon |

- VDD'yi **5V'a bağlamayın.**
- İki mikrofonun SD çıkışı aynı pin 38'e bağlanır. Her mikrofon yalnızca kendi kanalının yarı
  periyodunda veri gönderir; L/R pini hangi kanal olduğunu belirler, boşta bırakılmamalıdır.
- 3.3V pinleri (1 ve 17) doluysa L/R için ayrı pin gerekmez: mikrofon 2'nin L/R pinini aynı
  modülün VDD pinine bağlamak yeterlidir.
- Kabloları kısa tutun (15 cm'nin altı). Servo pinlerine (32, 33) ve seri konsola (8, 10)
  dokunulmaz.

## Kurulum

Kartta, repo içinden:

```bash
cd takimlar/blacksea-antiuav/donanim/i2s-mikrofon
sudo bash kurulum.sh
sudo reboot
```

Bu betik takım klasörünün kökündeki `kurulum.sh` değildir; Jüri Heyeti'nin değerlendirmesinde
çalışmaz ve `degerlendir.sh` mikrofona ihtiyaç duymaz. Yalnızca canlı demo düzeneği için elle
çalıştırılır.

### Overlay nasıl uygulanıyor

Bu çekirdekte çalışırken overlay yükleme (configfs) yoktur. Overlay'i **U-Boot açılışta**
`/boot/uEnv.txt` dosyasındaki `overlays=` satırından okuyup uygular. Bu yüzden değişiklik
yeniden başlatmadan sonra geçerli olur. Betik overlay'i bu satırın sonuna, yalnızca listede
yoksa ekler ve önce `/boot/uEnv.txt.bak-i2s` yedeğini alır.

### Geri dönüş

Kart açılıyor ama bir sorun varsa:

```bash
sudo cp /boot/uEnv.txt.bak-i2s /boot/uEnv.txt && sudo reboot
```

Kart açılmıyorsa: seri konsoldan U-Boot'u durdurup `ums 0 mmc 0` komutuyla eMMC'yi USB-C
üzerinden bir Linux bilgisayara disk olarak açın, kök bölümünü bağlayın ve
`/boot/uEnv.txt.bak-i2s` dosyasını `/boot/uEnv.txt` üzerine kopyalayın.

## Kayıt ve ses biçimi

```bash
arecord -l                                                     # INMP441-Stereo kartı görünmeli
arecord -D hw:0,0 -c 2 -f S32_LE -r 44100 -d 5 deneme.wav     # 5 saniyelik stereo deneme
```

- **Yalnızca 44100 Hz çalışır.** McASP saatini dahili saatten böldüğü için 48 kHz kabul edilmez.
- Biçim `S32_LE`, 2 kanal: 24 bit ses verisi 32 bitlik slotun üst bitlerine (sola dayalı)
  yerleşir. Gerekirse 8 bit sağa kaydırarak 24 bit değere çevrilebilir.
- Kayıt başladıktan sonraki ilk **~1 saniyede** mikrofonların DC oturma geçişi vardır; bu kısım
  atlanmalıdır.
- Ses kartı numarası başka bir ses aygıtı takılıysa değişebilir; `arecord -l` ile kontrol edin.

### `rx-num-evt = <0>` hakkında

Overlay'de McASP FIFO eşikleri (`tx-num-evt`, `rx-num-evt`) `0` olarak ayarlıdır. `32` ile
kayıtta her 125 ms'de bir bozulma oluyordu ve küçük tamponla `arecord` I/O hatası veriyordu.
`0` ile kayıt temizdir.

## Kartta yapılan ölçümler (16 Aralık 2026)

- **Kanal eşleşmesi doğrulandı:** Mikrofonlara sırayla dokunularak ölçüldü. Kanal 0 = mikrofon 1
  (L/R=GND, fiziksel olarak sağda). Kanal 1 = mikrofon 2 (L/R=3.3V, fiziksel olarak solda). ALSA
  kanal sırası fiziksel sol-sağ sırasının tersidir. Ses yönü kodu (`src/ses_yon.py`) bu yüzden
  varsayılan olarak kanalları takas eder (`kanal_takas=True`). Mikrofonlar düzenekte yer
  değiştirirse bu test tekrarlanmalıdır.
- **Kanal seviyeleri farklı:** Aynı ses kaynağında kanal 1, kanal 0'dan yaklaşık %25-35 düşük
  çıktı. Final düzenekte bu oran denemeden denemeye değişti (aşağıda); kod kazanç düzeltmesi yapmaz. Ölçmek için:
  `python3 takimlar/blacksea-antiuav/src/ses_yon_servo.py --kazanc-olc 5`.
- **Uzaktan duyma (kapalı oda, telefondan orta seste drone sesi):** Sessizlikte RMS yaklaşık 850
  çıktı (24 bit ölçekte). Drone sesi 1 m'de 5-7 bin, 3 m'de 3,4-5 bin, 5 m'de 3,3-4,9 bin
  çıktı. 5 m'de bile sinyal sessizliğin 4-6 katı. Odadaki yansımalar seviyeyi taşıdığı için
  açık havada daha düşük olması beklenir. Gerçek drone ile açık havada henüz denenmedi.
- **Mikrofonlar arası mesafe 21 cm** (final düzenek, ses delikleri arası, 20 Aralık 2026). Kodun
  varsayılanı bu değerdir (`mik_arasi_m = 0.21`, `--mik-arasi-cm 21`). Mikrofonlar yer değiştirirse
  yeniden ölçülüp girilmelidir, çünkü yön açısı doğrudan bu değere bağlıdır. 21 cm'de iki mikrofon
  arasındaki en büyük gecikme yaklaşık 27 örnektir (44100 Hz). Tam öndeki açı çözünürlüğü yaklaşık 2°'dir.

## Final düzenekte yön testi (20 Aralık 2026)

Mikrofonlar 21 cm arayla son yerlerine monte edildikten sonra kapalı odada telefondan drone sesi
çalınarak 45 saniyelik kayıt alındı. Analiz 1 saniyelik bloklarla, GCC-PHAT ile yapıldı. Senaryo:
sağ mikrofona yakın başla ve aynı hizada uzaklaş, aynı uzaklıkta sola geç, sola yaklaş, sonra
ortadan yaklaşıp uzaklaş.

| Aşama | Ölçülen açı (pozitif = sağ) |
|---|---|
| Sağ mikrofonun önünden uzaklaşma (1–10 s) | +31° → +7° (uzaklaştıkça öne doğru) |
| Aynı uzaklıkta sola geçiş (yaklaşık 11–13 s, 2–3 s sürdü) | +4° → −9° |
| Sol mikrofona yaklaşma (14–22 s) | −12° → −53° (yaklaştıkça sola doğru) |
| Ortaya geçiş (23–25 s) | −53° → −22° |
| Orta hizada uzaklaşma (26–39 s) | −3° ile +2° arası |

- **Kanal eşleşmesi değişmedi:** Ses önce kanal 0'a ulaşıyor; kanal 0 sağdaki mikrofon.
  `kanal_takas=True` doğru.
- **Kanal seviyeleri:** Bu denemede kanal 1 kanal 0'dan yaklaşık 1,4 kat yüksekti; aşağıdaki
  ikinci denemede ise tersine yaklaşık 0,5 katıydı (16 Aralık'ta ~0,7). Oran ses kaynağının
  konumuna ve oda yansımalarına göre değişiyor, sabit bir mikrofon farkı görülmedi. Bu yüzden kod
  kazanç düzeltmesi yapmaz (`kazanclar=(1.0, 1.0)`). GCC-PHAT faz farkına baktığı için yön hesabı
  seviyeden etkilenmez.
- **İlk kayıtta kanal 1 tamamen sıfırdı** (mikrofon 2 veri göndermiyordu). Bağlantılar kontrol
  edildikten sonraki ikinci kayıtta iki kanal da çalıştı; yukarıdaki sonuçlar bu kayıttandır.
- Ses kesildikten sonraki sessiz saniyelerde düşük güvenle sabit −70° civarı bir yön çıktı
  (ortamdaki başka bir gürültü kaynağı). Canlı koddaki sessizlik eşiği bu tür düşük seviyeli blokları
  elemek içindir.

### İkinci deneme: sabit noktalar

Aynı düzenekte, telefon yaklaşık sabit uzaklıkta tutularak sırayla tam sağ, sağ çapraz, sol çapraz
ve tam sol noktalarında beklendi (konumlar göz kararı; kaydın ilk ve son 2–3 saniyesi yürüme).

| Nokta | Beklenen | Ölçülen |
|---|---|---|
| Tam sağ (1–4 s) | +90° | +65° ile +73° |
| Sağ çapraz (5–11 s) | yaklaşık +45° | +17° ile +29° |
| Sol çapraz (13–20 s) | yaklaşık −45° | −28° ile −63° (çoğu −55° ile −63°) |
| Tam sol (21–30 s) | −90° | −51° ile −74° (çoğu −67° ile −74°) |

- **Yön işareti her noktada doğru:** sağdaki noktalar pozitif, soldakiler negatif.
- **Tam yanlarda açı ±70° civarında kalıyor.** İki mikrofonlu dizide yana yakın açılarda gecikme
  çok az değiştiği için (asin eğrisinin düz kısmı) bu beklenen bir sınırdır.
- **Çaprazlar simetrik çıkmadı** (sağ ~+20°, sol ~−60°). Konumlar göz kararı olduğu ve oda
  yansımaları olduğu için bunun ne kadarı ölçüm hatası, ne kadarı konum farkı ayrılamadı.
- **Sonuç:** Ölçülen açı yönü ve kabaca büyüklüğü verir; hassas bir açı ölçümü değildir. Pan
  servosu sesi tam öne getirene kadar küçük adımlarla döndüğü için asıl önemli olan tam öndeki
  doğruluktur; ilk denemede orta hiza −3° ile +2° arasında ölçüldü.
