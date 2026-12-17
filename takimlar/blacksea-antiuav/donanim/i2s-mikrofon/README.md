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

| INMP441 pini | Mikrofon 1 (sol kanal) | Mikrofon 2 (sağ kanal) |
|---|---|---|
| VDD | pin 1 (3.3V) | pin 17 (3.3V) |
| GND | GND (ör. pin 9) | GND (ör. pin 14) |
| SCK | pin 12 (GPIO18, MCASP0_ACLKX), ortak | pin 12, ortak |
| WS | pin 35 (GPIO19, MCASP0_AFSX), ortak | pin 35, ortak |
| SD | pin 38 (GPIO20, MCASP0_AXR0), ortak | pin 38, ortak |
| L/R | GND | 3.3V |

- VDD'yi **5V'a bağlamayın.**
- İki mikrofonun SD çıkışı aynı pin 38'e bağlanır. Her mikrofon yalnızca kendi kanalının yarı
  periyodunda veri gönderir; L/R pini hangi kanal olduğunu belirler, boşta bırakılmamalıdır.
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
