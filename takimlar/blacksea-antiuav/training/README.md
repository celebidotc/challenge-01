# training/

Modelleri eğitmek, ince ayar yapmak ve TIDL hızlandırıcısı için derlemek (ONNX'e dönüştürme dahil) için kullanılan betikler. Eğitim kartta değil, PC'de (NVIDIA GPU, Windows + WSL2 Ubuntu 22.04) yapılır.

Eğitim verisi bu klasöre konmaz; niteliği ana README'nin "Model" başlığında yazılıdır.

- [`gorsel/`](gorsel/): görüntü modeli (drone tespiti), TI ModelMaker ile eğitim ve TIDL derleme.
- [`ses/`](ses/): ses modeli (drone sesi var / yok), PyTorch ile eğitim ve ONNX dışa aktarma.
