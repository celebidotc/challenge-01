# test-seti/

Jüri Heyeti'nin modelleri test etmesi için gereken test verisi (şartname md. 5). Biçim: [Test Seti Biçimleri](https://docs.t3gemstone.org/tr/competitions/t3-gemstone-challenge/edge-ai/test-set-formats).

Planlanan yapı (yapılacak, kesinleşince güncellenecek):

```
test-seti/
├── siniflar.txt      görüntü modelinin sınıfları (ör. drone)
├── goruntuler/       ornek_001.jpg ...
├── etiketler/        ornek_001.txt ... (YOLO: sinif_no x_merkez y_merkez genislik yukseklik)
└── ses/              drone sesi var/yok kısa kayıtlar (biçimi ana README'de açıklanacak)
```

Kurallar:

- Toplamda en fazla 500 örnek. Dosya adlarında yalnızca küçük harf, rakam, tire ve alt çizgi.
- Eğitimde kullanılan veri buraya konmaz.
- Kişiyi tanımlayabilecek bilgi (yüz vb.) bulunmaz.

(yapılacak: veri eklenecek)
