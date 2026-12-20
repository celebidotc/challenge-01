# test-seti/

Jüri Heyeti'nin modelleri test etmesi için test verisi (şartname md. 5). Biçim: [Test Seti Biçimleri](https://docs.t3gemstone.org/tr/competitions/t3-gemstone-challenge/edge-ai/test-set-formats), nesne tespiti.

```
test-seti/
├── siniflar.txt      drone
├── goruntuler/       500 görüntü (00002.jpg ...)
└── etiketler/        500 etiket (YOLO: sinif_no x_merkez y_merkez genislik yukseklik, 0-1)
```

- **Kaynak:** [DUT Anti-UAV tespit seti](https://github.com/wangdongdut/DUT-Anti-UAV) **test** bölümü (2.200 görüntü) içinden sabit tohumla (0) rastgele seçilen 500 görüntü; `training/gorsel/dut_voc2coco.py --yolo-test` ile üretildi. Lisans: Apache-2.0 (yeniden dağıtıma izin verir).
- **Eğitimde kullanılmadı.** Model yalnızca DUT train bölümüyle eğitildi, val bölümüyle seçildi.
- Görüntüler dış mekânda gökyüzü / bina / ağaç önünde drone'lar içerir; kişiyi tanımlayabilecek bilgi yoktur.
- Değerlendirme: `degerlendir.sh` → `src/degerlendir.py` (mAP@0.5, ana metrik).
- Ses modeli bu test setinde yoktur; ses modelinin test sonuçları ana README'nin "Model" ve "Sınırlar" bölümlerindedir.
