# model/

Derlenmiş model dosyaları. Hepsi repoda (100 MB sınırının altında); indirme gerekmez.

| Klasör | Görev | Çalıştığı yer |
|---|---|---|
| `drone_dedektor/` | Kamera görüntüsünde drone tespiti (YOLOX-tiny-lite, 640×640, 8-bit TIDL) | C7x hızlandırıcı (271/271 düğüm) |
| `drone_ses/` (yapılacak) | Log-mel spektrogramdan "drone sesi var / yok" sınıflandırması | C7x hızlandırıcı |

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
```
