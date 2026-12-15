# src/

Kart üzerinde çalışan uygulamanın ve çıkarım kodunun kaynak kodu. Çıkarımın tamamı T3-GEM-O1 üzerinde yapılır; kurulum tamamlandıktan sonra uygulama internet bağlantısı olmadan çalışır.

Planlanan dosyalar:

| Dosya | Görev |
|---|---|
| `degerlendir.py` | `test-seti/` üzerinde metrikleri ölçüp `sonuc.json` yazar (`degerlendir.sh` çağırır) |
| `drone_takip.py` (yapılacak) | Canlı uygulama: kamera, ses, iki model, takip ve gimbal kontrolü |
| `kamera.py` (yapılacak) | CSI kameradan görüntü okuma, ayrı thread, yalnızca en son kare |
| `ses.py` (yapılacak) | STM32'den gelen stereo sesi okuma, log-mel spektrogram, GCC-PHAT ile yön bulma |
| `gimbal.py` (yapılacak) | Hedef açıları PID ile hesaplayıp STM32'ye USB seri port üzerinden gönderme |
| `firmware/stm32/` (yapılacak) | STM32 Nucleo-G4 yazılımı: I2S ile iki INMP441 okuma, PWM ile iki servo sürme, USB sanal seri port |
