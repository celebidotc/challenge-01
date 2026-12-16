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
