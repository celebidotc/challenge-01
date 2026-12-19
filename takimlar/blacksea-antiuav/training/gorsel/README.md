# Görüntü modeli: drone tespiti (eğitim ve derleme)

TI edgeai-tensorlab / ModelMaker ile `yolox_*_lite` dedektörü eğitilir ve AM67A (C7x/MMA) için TIDL ile derlenir. Eğitim PC'de yapılır: Windows + WSL2 Ubuntu 22.04, NVIDIA RTX 3050 (4 GB).

## Ortam (PC)

- T3 Gemstone çatalı: `github.com/t3gemstone/edgeai-tensorlab` (r11.x araçları, TIDL 11.0 = kartta `t3-gem-o1-edgeai 11.0`).
- Python 3.10 venv (`~/ti-env`), `edgeai-modelmaker/setup_gpu.sh` (PyTorch 2.4 + CUDA 12.4).
- Kurulumda karşılaşılan sorunlar ve çözümleri:
  - `mmcv==2.2.0` kaynak koddan derlenmeye çalışıp `CUDA_HOME` hatası verdi. Hazır paket: `pip install --only-binary=mmcv mmcv==2.2.0 -f https://download.openmmlab.com/mmcv/dist/cu121/torch2.4/index.html`, sonra `pip install -r requirements_freeze.txt`.
  - `edgeai-mmdeploy` derlemesi bellek yetersizliğinden öldü: `MAX_JOBS=1 pip install -e .`
  - WSL DNS'i `software-dl.ti.com` ve `developer.arm.com` adreslerini çözemedi: `/etc/wsl.conf` içinde `generateResolvConf = false`, `/etc/resolv.conf` içine `1.1.1.1` ve `8.8.8.8`.
  - ARM GCC arşivi Python'un `tarfile` güvenlik filtresine takıldı: arşiv `tar xf` ile elle açıldı, sonra `download-tidl-tools` yeniden çalıştırıldı.

## Veri

- **DUT Anti-UAV (tespit)**, Apache-2.0, https://github.com/wangdongdut/DUT-Anti-UAV
- Bölümler: train 5.200, val 2.600, test 2.200 görüntü; tek sınıf (`UAV` → `drone`); Pascal VOC XML kutular.
- `dut_voc2coco.py` XML'leri ModelMaker'ın COCO JSON biçimine çevirir ve kutu boyutu özetini (`coco/ozet.txt`) yazar. `--yolo-test` ile test bölümünden yarışma biçiminde (`siniflar.txt`, `goruntuler/`, `etiketler/` YOLO) en fazla 500 görüntülük test seti üretir.
- **DUT test bölümü eğitimde ve model seçiminde kullanılmaz.** Eğitim train, erken durdurma/seçim val bölümüyle yapılır.

## Adımlar

```bash
python3 dut_voc2coco.py ~/veri/dut
python3 modelmaker_veri_hazirla.py --proje ~/edgeai-tensorlab/edgeai-modelmaker/data/projects/dut_drone_deneme \
   --train dut:$HOME/veri/dut/train/img:$HOME/veri/dut/coco/train.json \
   --val dut:$HOME/veri/dut/val/img:$HOME/veri/dut/coco/val.json --max-train 200 --max-val 100
cd ~/edgeai-tensorlab/edgeai-modelmaker
./run_modelmaker.sh AM67A ~/drone/config_drone_deneme.yaml   # 1 epoch deneme + derleme
```

## Ek veri (video setlerinden seyrek kare)

`video_kare_cikar.py` Anti-UAV300'ün RGB videolarından ve DUT takip setinin kare dizilerinden her N karede bir kare alıp COCO JSON üretir. Bu kaynaklar `modelmaker_veri_hazirla.py`'ye ek `--train` girdisi olarak verilir; doğrulama yine DUT val ile yapılır, test yine DUT test'ten ayrılan 500 görüntüdür.

```bash
python3 video_kare_cikar.py antiuav300 ~/veri/antiuav300/<acilan_klasor> ~/veri/antiuav300_kare --bolumler train val --adim 15
python3 video_kare_cikar.py kare_dizisi ~/veri/dut_takip/img ~/veri/dut_takip_kare --gt-kok ~/veri/dut_takip/gt --adim 10
```

## Sonuç (ilk eğitim, 16 Aralık 2026)

| Model | Giriş | Epoch | Veri | Derlenmiş 8-bit model, DUT val (300 kare) AP50 | AP50:95 | TIDL alt grafik |
|---|---|---|---|---|---|---|
| yolox_tiny_lite | 640×640 | 50 | DUT train 5.200 | %95,5 | %58,8 | 1 (ağın tamamı C7x'te) |
| yolox_tiny_lite (ikinci eğitim, kullanılmadı) | 640×640 | 40 | DUT train 5.200 + DUT takip 4.557 kare | %94,5 | %54,1 | 1 |

Test setinde (eğitimde hiç kullanılmamış 500 görüntü) ölçüm kartta `src/degerlendir.py` ile yapılır. Kartta test mAP@0.5: ilk eğitim 0,857, ikinci eğitim 0,835 (precision@0,3 0,812 → 0,672); ilk model kullanılıyor.

### Not: `param.yaml` içindeki 416 değeri

Derleme paketindeki `param.yaml`, ön işleme boyutunu (`resize` / `crop`) 416 olarak yazıyor. Bu yalnızca dosyaya yazılan etiket; kalibrasyon ve derleme doğruluk ölçümü 640 ile yapıldı. Kanıt:

- ModelMaker derlemede ön işlemeyi eğitim boyutuna çeviriyor: `edgeai_modelmaker/ai_modules/vision/compilation/edgeai_benchmark.py` → `preprocess.set_input_size(resize=params.training.input_resize, crop=params.training.input_cropsize)`. Çalıştırmanın `run.yaml` dosyasında bu değerler 640.
- `set_input_size` (edgeai-benchmark `preprocess/__init__.py`) yalnızca `ImageResize` / `ImageCenterCrop` nesnelerinin boyutunu değiştiriyor; `param.yaml`'a yazılan ayar sözlüğünü güncellemiyor. Dosyada şablon değeri (416) kalıyor.
- ONNX girişi sabit `[1, 3, 640, 640]`.

Bu yüzden `model/drone_dedektor/param.yaml` içindeki `resize` / `crop` değerleri elle 640 yapıldı (kartta `src/dedektor.py` giriş boyutunu zaten ONNX'ten okur). Daha önce bu değeri kalibrasyonun 416'da yapıldığı şeklinde yorumlamıştık; kaynak kod incelemesiyle bunun yanlış olduğu görüldü. `detection.py` üzerinde değişiklik gerekmiyor.

## Sorun giderme (kart)

- **`IPC: ERROR: Unable to create TX channels for CPU [c7x_1]` / `Create state function failed`:** C7x çekirdekleri açılmış ama yazılımları kanallarını bildirmemiş (`ls /sys/bus/rpmsg/devices/` altında `virtio0.rpmsg_chrdev.*` yok). `sudo reboot` (sıcak yeniden başlatma) sonrası görüldü ve tekrar `reboot` ile düzelmedi; kartı `sudo poweroff` ile kapatıp elektriğini kesip açmak (soğuk açılış) sorunu giderdi (18 Aralık). `79000000.r5f` çekirdeğinin `offline` görünmesi normal, hızlandırıcıyla ilgisi yok.
- **`Unable to open /dev/mem`:** TIDL / tiovx `sudo` ile çalıştırılmalı.
