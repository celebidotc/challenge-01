#!/bin/bash
# T3 Gemstone O1: 2x INMP441 I2S mikrofon kurulumu (McASP0, 40-pin 12/35/38).
#
# Yaptiklari:
#   1. Gerekli paketleri kurar (dtc, alsa-utils, ses cekirdek modulleri).
#   2. Overlay'i .dts'den .dtbo'ya derler ve /boot/overlays/ altina kopyalar.
#   3. /boot/uEnv.txt'yi uEnv.txt.bak-i2s olarak yedekler ve overlay'i
#      overlays= satirina (yoksa) ekler.
#   4. Ses modullerinin acilista yuklenmesini saglar, kullaniciyi audio grubuna ekler.
#
# Overlay'i U-Boot acilista uygular; degisiklik yeniden baslatmadan sonra gecerli olur.
# Geri donus: sudo cp /boot/uEnv.txt.bak-i2s /boot/uEnv.txt && sudo reboot
#
# Kullanim (kartta, bu klasorden):  sudo bash kurulum.sh
#
# NOT: Bu betik takim klasorunun kokundeki kurulum.sh DEGILDIR; Jüri Heyeti'nin
# degerlendirmesinde calismaz. Yalnizca demo duzenegini kurmak icin elle calistirilir.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Root olarak calistirin: sudo bash $0" >&2
    exit 1
fi

DIZIN="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AD="k3-am67a-t3-gem-o1-i2s-mic-inmp441"
DTS="$DIZIN/$AD.dts"
DTBO="/boot/overlays/$AD.dtbo"
UENV="/boot/uEnv.txt"
YEDEK="/boot/uEnv.txt.bak-i2s"
KVER="6.12.24-ti"

[ -f "$DTS" ] || { echo "HATA: $DTS bulunamadi" >&2; exit 1; }
[ -f "$UENV" ] || { echo "HATA: $UENV bulunamadi" >&2; exit 1; }
if [ "$(uname -r)" != "$KVER" ]; then
    echo "UYARI: cekirdek $(uname -r), betik $KVER icin hazirlandi; modul paket adlari farkli olabilir." >&2
fi

echo "== 1) Paketler"
apt-get update
apt-get install -y \
    device-tree-compiler \
    alsa-utils \
    "kernel-module-snd-soc-davinci-mcasp-$KVER" \
    "kernel-module-snd-soc-simple-card-$KVER" \
    "kernel-module-snd-soc-simple-card-utils-$KVER" \
    "kernel-module-snd-soc-adau7002-$KVER" \
    "kernel-module-snd-soc-ti-udma-$KVER" \
    "kernel-module-snd-soc-ti-edma-$KVER" \
    "kernel-module-snd-soc-ti-sdma-$KVER" \
    "kernel-module-snd-pcm-dmaengine-$KVER" \
    "kernel-module-snd-soc-core-$KVER"

echo "== 2) Overlay derleniyor: $DTBO"
TMP="$(mktemp)"
dtc -@ -I dts -O dtb -o "$TMP" "$DTS"
mkdir -p /boot/overlays
install -m 0644 "$TMP" "$DTBO"
rm -f "$TMP"

echo "== 3) $UENV"
if [ ! -f "$YEDEK" ]; then
    cp -p "$UENV" "$YEDEK"
    echo "   yedek: $YEDEK"
else
    echo "   yedek zaten var, dokunulmadi: $YEDEK"
fi
if ! grep -qE '^[[:space:]]*overlays=' "$UENV"; then
    echo "HATA: $UENV icinde overlays= satiri yok; elle ekleyin: overlays=$AD.dtbo" >&2
    exit 1
fi
if grep -E '^[[:space:]]*overlays=' "$UENV" | grep -qw -- "$AD.dtbo"; then
    echo "   overlay zaten listede, degisiklik yok"
else
    sed -i -E "/^[[:space:]]*overlays=/ s/[[:space:]]*\$/ $AD.dtbo/" "$UENV"
    echo "   overlay eklendi"
fi
grep -nE '^[[:space:]]*overlays=' "$UENV"

echo "== 4) Moduller ve kullanici"
cat > /etc/modules-load.d/i2s-mic.conf <<'EOF'
snd-soc-davinci-mcasp
snd-soc-simple-card
snd-soc-adau7002
EOF
depmod -a || true
KULLANICI="${SUDO_USER:-}"
if [ -n "$KULLANICI" ] && [ "$KULLANICI" != "root" ]; then
    usermod -aG audio "$KULLANICI"
    echo "   $KULLANICI audio grubuna eklendi"
fi

echo
echo "Kurulum tamam. Simdi yeniden baslatin:  sudo reboot"
echo "Acildiktan sonra deneme:  arecord -l   ve   arecord -D hw:0,0 -c 2 -f S32_LE -r 44100 -d 5 deneme.wav"
echo "Kart acilmazsa geri donus icin README'deki 'Geri donus' bolumune bakin."
