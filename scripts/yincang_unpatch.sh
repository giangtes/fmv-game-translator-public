#!/usr/bin/env bash
# Remove the Vietnamese patch: copy every pristine file in backup_yoo back into the game package.
# Only files we ever patched are in backup_yoo, so nothing else is touched.
set -euo pipefail
G=${GAME_DIR:-/mnt/d/SteamLibrary/steamapps/common/yincangzhentan}
B=$G/_yincang_i18n/backup_yoo
P=$G/Yinmi_Data/StreamingAssets/yoo/DefaultPackage
if tasklist.exe /FI "IMAGENAME eq Yinmi.exe" < /dev/null | grep -qi yinmi.exe; then
  echo "Yinmi.exe is running; close the game first" >&2; exit 1
fi
n=0
for f in "$B"/*; do
  case "$f" in *.partial) continue;; esac
  cp -f "$f" "$P/$(basename "$f")"; n=$((n+1))
done
echo "restored $n original files into $P"
M=$G/_yincang_i18n/backup_meta/global-metadata.dat
if [ -f "$M" ]; then
  cp -f "$M" "$G/Yinmi_Data/il2cpp_data/Metadata/global-metadata.dat"; echo "restored global-metadata.dat"
fi
