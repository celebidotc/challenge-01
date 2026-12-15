# model/

Derlenmiş model dosyaları burada durur (ya da HuggingFace/Kaggle bağlantıları `indir.txt` içinde, SHA256 özetleriyle).

Planlanan modeller:

| Dosya | Görev | Çalıştığı yer |
|---|---|---|
| `drone_dedektor` (ONNX + TIDL derlemesi) | Kamera görüntüsünde drone tespiti | C7x hızlandırıcı |
| `drone_ses` (ONNX + TIDL derlemesi) | Log-mel spektrogramdan "drone sesi var / yok" sınıflandırması | C7x hızlandırıcı |

Model dosyaları henüz eklenmedi. 100 MB'tan büyük dosyalar repoya konmaz; HuggingFace ya da Kaggle'a yüklenip `indir.txt`'ye yazılır.
