# Ses modeli: drone sesi var / yok (eğitim)

1 saniyelik tek kanal sesi (16 kHz) log-mel spektrograma çevirip küçük bir CNN ile "drone sesi var mı?" sorusunu yanıtlar. Eğitim PC'de (WSL2, NVIDIA GPU) yapılır, model ONNX olarak dışa aktarılır ve kartta onnxruntime ile ARM CPU'da çalışır (TIDL ile C7x için derlenmedi; C7x görüntü modelinde). Eğitilmiş model: [`model/drone_ses/`](../../model/drone_ses/).

| Dosya | Görevi |
|---|---|
| `ses_ozellik.py` | 1 sn ses → (64 mel × 96 kare) log-mel. Yalnızca numpy; kartta da aynı dosya kullanılır, böylece eğitim ve çıkarım birebir aynı özniteliği üretir. |
| `veri_hazirla.py` | DDL'yi 96 kHz → 16 kHz'e indirir, oturum bazında böler; MUSAN ve Speech Commands arka plan seslerini dosya bazında böler. |
| `egitim.py` | Eğitim, doğrulama ile model seçimi, test bölümünde bir kez ölçüm, ONNX dışa aktarma. |
| `ses_dene.py` | Eğitilmiş ONNX modeli herhangi bir kayıtta (WAV ya da ffmpeg'in açtığı mp4 vb.) 1 sn pencerelerle dener, pencere başına olasılığı ve özeti yazar. |

## Veri

| Sınıf | Kaynak | Lisans |
|---|---|---|
| Drone var | DDL gerçek kayıtları ([Zenodo 6459183](https://zenodo.org/record/6459183)): 36 oturum, 62.103 adet 100 ms'lik parça (≈1,7 saat), 96 kHz, 8 mikrofon. DJI Mini 2 (37.238) ve DJI Phantom 4 Pro (24.854), 0–250 m. | CC BY 4.0 |
| Drone yok | MUSAN ([openslr.org/17](https://openslr.org/17)): `noise` (≈6 saat; rüzgâr, yağmur, araba rölantisi, gök gürültüsü, ayak sesi, hayvan sesleri, teknik sesler) tamamı; `speech` ve `music` bölüm başına sınırlı (eğitim 4 saat, doğrulama ve test 0,5'er saat). | CC BY 4.0 / kamu malı |
| Drone yok | Speech Commands v0.02 `_background_noise_` (6 dosya, ≈5 dk) | CC BY 4.0 |
| Drone yok | Kendi INMP441 kayıtlarımız (`--kendi`): 4 × 45 sn sessiz oda, konuşma, fan, müzik; her birinin ilk 1,5 sn'si (mikrofon açılış geçişi) ve müzik kaydının son 5 sn'si atıldı, ≈2,8 dk. Yalnızca eğitimde. | Kendimiz kaydettik; kişisel ses içerdiği için repoda yok |
| Drone yok | Sentetik renkli gürültü (beyazdan kahverengiye, spektrum eğimi f^b, b ∈ [-2; 0,5]), eğitim sırasında anında üretilir | - |
| Drone var | Kendi drone'umuzun INMP441 kayıtları (`--kendi-drone`): 3 × 45 sn (yakın, orta ≈3–4 m, uzak), ilk 1,5 sn atıldı, ≈2,2 dk. Eğitimde "drone var" örneklerinin %30'u buradan. | Kendimiz kaydettik; repoda yok |

Drone yok örnekleri seçilirken kaynak ağırlıkları: MUSAN noise 0,30, MUSAN speech 0,20, kendi ortam 0,20, MUSAN music 0,15, sentetik 0,10, Speech Commands 0,05.

**DDL arşivinde kullanılmayan dosyalar** (PC'de bütün dosyaların başlığı okunarak sayıldı):
- 3.945 boş dosya (yalnızca 44 baytlık WAV başlığı) ve 100 ms olmayan ~20 dosya. Uzun olanlar (ör. T012'de 79,8 sn'lik tek dosya) oturumun ortasında duruyor ama süreleri oturum sonundaki boş dosya sayısıyla örtüşüyor; yani zamanları ve hangi mesafeye ait oldukları belirsiz. Bu yüzden kullanılmadı.
- İrtifası 5 m ve altında ya da okunamayan 184 dosya (yalnızca `290321-T005`, kalkış/iniş): drone yerdeyken motorun çalıştığı garanti olmadığı için "drone var" etiketi şüpheli.
- Atlanan bir dosyada kayıt bölünür; iki yanı birleştirilmez, araya ses eklenmez. Kalan: 57.953 dosya (≈1,6 saat).

**DDL'de drone'suz kayıt yoktur** (arşivdeki bütün dosya adları `MINI` ya da `PRO4`; PC'de sayılarak doğrulandı). Bu yüzden "drone yok" sınıfı başka kaynaklardan gelir. Bu, modelin drone sesi yerine kayıt düzeneğini (mikrofon, ortam) öğrenmesi riskini doğurur. Alınan önlemler:

- Drone kayıtlarının %70'ine de MUSAN'dan drone'suz ses (-5 ile 20 dB SNR) karıştırılır; drone'suz örneklerin %30'u da iki drone'suz sesin karışımıdır. Böylece aynı gürültüler iki sınıfta da bulunur.
- Öznitelikten ses seviyesi çıkarılır (her pencerenin log-mel ortalaması sıfırlanır), rastgele ton eğimi ve SpecAugment maskeleri uygulanır.
- Her drone örneği 8 mikrofondan rastgele birinden alınır.

Bu önlemler riski azaltır ama ortadan kaldırmaz; aşağıdaki "Eğitim denemeleri" bölümü bunun gerçekte de yaşandığını gösteriyor.

## Bölme

- **DDL, oturum bazında** (aynı kaydın parçaları iki bölüme düşmez; sabit liste `veri_hazirla.py` içinde):
  - Doğrulama: `290321-T006`, `310321-T011`, `310321-T013`, `310321-T019`, `310321-T035`
  - Test: `290321-T007`, `310321-T008`, `310321-T014`, `310321-T021`, `310321-T027`, `310321-T034`
  - Eğitim: kalan 25 oturum. Her bölümde iki drone modeli ve yakın/uzak mesafeler var.
- **MUSAN / Speech Commands, dosya bazında**, dosya yolunun MD5 özetine göre %70 / %15 / %15.
- Model seçimi (en iyi epoch) yalnızca doğrulama F1'i ile yapılır; test bölümü eğitim bittikten sonra bir kez ölçülür.

## Metrik

**F1 (eşik 0,5)**, yanında precision, recall, ROC AUC. Ses modeli kamerayı çevirme kararını verir: yanlış alarm kamerayı boşa çevirir, kaçırma drone'u fark etmemek demektir; F1 ikisini birlikte ölçer. Ayrıca test bölümünde menzile ve drone modeline göre recall, drone'suz ses türüne göre yanlış alarm oranı ve 0 dB gürültü eklenmiş drone kayıtlarında başarı raporlanır.

## Çalıştırma (PC, `~/ti-env`)

```bash
# DDL (MUSAN inerken de çalıştırılabilir)
python3 veri_hazirla.py --yalniz ddl --ddl ~/veri/ses/ddl/real_data --cikti ~/veri/ses/hazir
# drone yok verisi
cd ~/veri/ses && tar -xzf musan.tar.gz && cd -
python3 veri_hazirla.py --yalniz negatif --musan ~/veri/ses/musan --sc ~/veri/ses/sc/_background_noise_ --cikti ~/veri/ses/hazir
# kendi INMP441 kayıtları (drone yok / drone var klasörleri)
python3 veri_hazirla.py --yalniz kendi --kendi ~/veri/ses/kendi/egitim --kendi-drone ~/veri/ses/kendi/drone --son-kes muzik.wav=5 --cikti ~/veri/ses/hazir
python3 egitim.py --veri ~/veri/ses/hazir --cikti ~/drone/ses_model
# eğitilmiş modeli bir kayıtta dene
python3 ses_dene.py --model ~/drone/ses_model/ses_dedektor.onnx --atla 1.5 kayit.wav
```

Ses verisi belleğe alınmaz, diskten okunur (WSL'de bellek ~3 GB). Çıktılar: `en_iyi.pt`, `ses_dedektor.onnx` (giriş `logmel` [1,1,64,96], çıkış `logit` [1,2]), `gecmis.json` (epoch başına doğrulama), `sonuc.json` (doğrulama ve test).

## Sonuçlar (kullanılan model, 3. eğitim)

DDL test oturumları (PC'de ONNX, eşik 0,5; test bölümü model seçiminde kullanılmadı), `model/drone_ses/sonuc.json`:

| | Değer |
|---|---|
| F1 / precision / recall | **0,989** / 0,984 / 0,994 |
| ROC AUC | 0,999 |
| Pencere (tp / fp / fn / tn) | 1.154 / 19 / 7 / 1.142 |
| Recall, menzile göre | 0–25 m 1,00 · 25–50 m 1,00 · 50–100 m 0,99 · 100–150 m 1,00 · 150 m+ 1,00 |
| Recall, drone modeline göre | DJI Mini 2 0,989 · DJI Phantom 4 Pro 1,00 |
| Yanlış alarm, drone'suz ses türüne göre | müzik %0 · gürültü %3,2 · konuşma %0,6 |
| 0 dB gürültü eklenmiş drone kayıtları | F1 0,770 (precision 0,970, recall 0,638) |

Kendi INMP441 mikrofonumuzla, eğitimde kullanılmamış kayıtlar (`ses_dene.py`, 1 sn pencere, 0,5 sn adım, ilk 1,5 sn atlandı):

| Kayıt | Pencere | Sonuç |
|---|---|---|
| Drone'suz oda, 30 sn | 60 | %32 yanlış alarm (ortalama olasılık 0,43, en yüksek 0,83) |
| Kendi drone'umuz, 30 sn | 56 | %100 yakalandı (ortalama olasılık 0,98) |

İkisi birlikte: precision ≈ 0,75, recall 1,0, F1 ≈ 0,86. Telefon kaydında (mp4) drone'lu pencerelerin çoğu 0,5'in üstünde, drone'suz ilk 10 sn'de 3 pencere yanlış alarm.

## Eğitim denemeleri

| | Eğitim verisi | DDL test F1 | Oda (drone yok) yanlış alarm | Kendi drone'umuz, INMP441 | Telefon kaydı, drone'lu pencereler |
|---|---|---|---|---|---|
| 1 | DDL + MUSAN + Speech Commands | 0,985 | %97 | - | - |
| 2 | + kendi ortam kayıtları, sentetik gürültü | 0,986 | %2 | %5 | %8 |
| 3 (kullanılan) | + kendi drone kayıtlarımız | 0,989 | %32 | %100 | ≈%73 |

1. model DDL testinde çok iyi olmasına rağmen hiç duymadığı bir mikrofonda neredeyse her pencereye "drone" dedi: drone sesini değil, kayıt düzeneğini (DDL mikrofon dizisi vs. MUSAN) ayırt etmeyi öğrenmişti. 2. model INMP441'in kendisini "drone yok" ile ilişkilendirdi ve kendi drone'umuzu kaçırdı. 3. modelde iki sınıfta da INMP441 kaydı olduğu için ayrım yeniden sesin kendisine kaldı; yanlış alarm arttı ama drone kaçırılmıyor. Sistemde ses modeli yalnızca kamerayı çevirdiği, drone'u görüntü modeli doğruladığı için kaçırmamayı öncelikli tuttuk.

**Sınırlar:** Üç model arasındaki seçim gerçek mikrofon test kayıtlarına bakılarak yapıldı; bu kayıtlardaki sonuçlar seçim yanlılığı taşır. Bu kayıtlar çok kısadır (30'ar sn, tek oda, tek gün, tek drone) ve kendi drone kayıtlarının eğitim ve test kısımları aynı gün, aynı odada alındı; dış mekânda ve farklı drone'larda başarı ölçülmedi.

## Atıf

- S. Safavi, Ö. Çaylı, M. A. Safavi, B. Cook, W. Wang, "DDL: Dataset and Baseline Methods for Drone Detection and Localization Using Sound", Zenodo, 2023, DOI 10.5281/zenodo.6459183.
- D. Snyder, G. Chen, D. Povey, "MUSAN: A Music, Speech, and Noise Corpus", arXiv:1510.08484, 2015.
- P. Warden, "Speech Commands: A Dataset for Limited-Vocabulary Speech Recognition", arXiv:1804.03209, 2018.
