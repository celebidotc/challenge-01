| Çalıştığı yer | Model gecikmesi ort. (ms) | p95 (ms) | Model FPS | Uçtan uca ort. (ms) | Uçtan uca FPS | Ölçülen kare |
|---|---|---|---|---|---|---|
| C7x/MMA hızlandırıcı (TIDL) | 33.7 | 34.8 | 29.7 | 40.9 | 24.5 | 200 |
| Yalnızca ARM Cortex-A53 CPU | 1489.8 | 1500.5 | 0.7 | 1499.2 | 0.7 | 30 |

Hızlanma (model): **44.2x**. Model: yolox_tiny_lite 640x640, 8-bit TIDL. Ölçüm: T3-GEM-O1, 2026-12-16.
