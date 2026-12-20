# model/

Derlenmiş model dosyaları. Hepsi repoda (100 MB sınırının altında); indirme gerekmez.

| Klasör | Görev | Çalıştığı yer |
|---|---|---|
| `drone_dedektor/` | Kamera görüntüsünde drone tespiti (YOLOX-tiny-lite, 640×640, 8-bit TIDL) | C7x hızlandırıcı (271/271 düğüm) |
| `drone_ses/` | Log-mel spektrogramdan "drone sesi var / yok" sınıflandırması (küçük CNN, 293.970 parametre) | ARM CPU (onnxruntime); TIDL ile derlenmedi |

`drone_ses/`:

| Dosya | İçerik |
|---|---|
| `ses_dedektor.onnx` | Eğitilmiş model (ONNX opset 11). Giriş `logmel` [1,1,64,96] (`training/ses/ses_ozellik.py` ile 1 sn, 16 kHz ses), çıkış `logit` [1,2]; softmax'in 2. elemanı drone olasılığı, eşik 0,5. |
| `sonuc.json` | Doğrulama ve test (DDL test oturumları) sonuçları, menzile / drone modeline göre recall, drone'suz ses türüne göre yanlış alarm, 0 dB gürültülü test |
| `gecmis.json` | Epoch başına kayıp ve doğrulama metrikleri (30 epoch; en iyi epoch 8) |

`drone_dedektor/` TI ModelMaker'ın derleme paketidir:

| Dosya | İçerik |
|---|---|
| `model/model.onnx` | Eğitilmiş model (NMS dahil), CPU'da da çalışır |
| `artifacts/` | TIDL 11.0 derlemesi (`subgraph_0_tidl_net.bin`, `subgraph_0_tidl_io_1.bin`); `t3-gem-o1-edgeai 11.0` ile uyumlu |
| `param.yaml` | Ön/son işleme ve oturum ayarları |
| `config.yaml`, `dataset.yaml`, `run.log` | Derleme ayarları ve kaydı (PC'deki mutlak yollar yalnızca bilgi amaçlıdır) |

Not: ModelMaker derleme paketinde `param.yaml` ön işleme boyutunu modelin şablon değeri olan 416 olarak yazdı (kalibrasyon 640 ile yapıldı, yalnızca etiket eski kaldı; ayrıntı: `training/gorsel/README.md`). ONNX girişi 640×640 olduğu için `preprocess.resize` / `crop` değerleri 640'a düzeltildi. `src/dedektor.py` giriş boyutunu zaten doğrudan ONNX'ten okur.

SHA256:

```
4adb76fcf73cca7c4c370e6343ca3758685e648231663315feb1173c670f5300  drone_dedektor/model/model.onnx
73dce8a6a7e17cc13fea64c2542146b99912ab657d2bbb1cc295a08404dcdc8d  drone_dedektor/artifacts/subgraph_0_tidl_net.bin
6a352673a690afeeccd015d835bb94947c74e01dc6bdd604ab7b31b72a91132b  drone_ses/ses_dedektor.onnx
```
