# Drone dedektörü analizi

Test seti: 500 görüntü, 513 gerçek drone kutusu, 564 model tespiti.

| Ölçüt | Değer |
|---|---|
| AP@0.5 (PR eğrisinin altı) | 0.857 |
| Çalışma eşiği 0.30: precision / recall / F1 | 0.812 / 0.893 / 0.851 |
| TP / FP / FN (eşik 0.30) | 458 / 106 / 55 |
| En iyi F1 (eşik 0.38) | 0.857 |
| Doğru tespitlerde ortalama IoU | 0.724 |

Drone boyutuna göre recall (640×640 girişte kutunun uzun kenarı):

| Boyut | Drone sayısı | Recall |
|---|---|---|
| <8 px | 28 | 0.857 |
| 8-16 | 175 | 0.823 |
| 16-32 | 103 | 0.942 |
| 32-64 | 73 | 0.918 |
| ≥64 px | 134 | 0.940 |

Eğitim: 50 doğrulama noktası, en iyi val mAP@0.5 = 0.881 (epoch 50).

Grafikler: `pr_egrisi.png`, `esik_f1.png`, `tp_fp_fn.png`, `boyut_basari.png`, `skor_dagilimi.png`, `iou_dagilimi.png`, `egitim_egrileri.png`; örnekler: `ornek_dogru.jpg`, `ornek_yanlis_alarm.jpg`, `ornek_kacirilan.jpg`.
