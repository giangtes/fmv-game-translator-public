#!/usr/bin/env bash
# Build a self-contained installer zip of the current Vietnamese patch for another PC (same game build).
# Run after scripts/yincang_patch_all.sh has applied the patch on this machine: the zip holds the staged
# bundles + manifest (_yincang_i18n/patched), the patched global-metadata.dat, scripts/yincang_portable/ and a
# package.json with the game data version and the MD5 of the original and patched manifest / metadata, which the
# installer checks before touching the other PC's game.
# Output: _yincang_i18n/laptop_patch/YinmiVietHoa-<data version>.zip
set -euo pipefail
G=${GAME_DIR:-/mnt/d/SteamLibrary/steamapps/common/yincangzhentan}
W=$G/_yincang_i18n
P=$G/Yinmi_Data/StreamingAssets/yoo/DefaultPackage
META=$G/Yinmi_Data/il2cpp_data/Metadata/global-metadata.dat
REPO=$(cd "$(dirname "$0")/.." && pwd)
VERSION=$(tr -d '\r\n ' < "$P/DefaultPackage.version")
MANIFEST=DefaultPackage_$VERSION.bytes
OUT=$W/laptop_patch
PKG=$OUT/YinmiVietHoa

for f in "$W/patched/$MANIFEST" "$W/backup_yoo/$MANIFEST" "$W/backup_meta/global-metadata.dat"; do
  [ -f "$f" ] || { echo "missing $f" >&2; exit 1; }
done
# the game must carry exactly the staged patch, or the zip would ship something nobody tested
for f in "$W"/patched/*; do
  cmp -s "$f" "$P/$(basename "$f")" || { echo "$(basename "$f"): game copy differs from patched/; run yincang_patch_all.sh first" >&2; exit 1; }
done
cmp -s "$META" "$W/backup_meta/global-metadata.dat" && { echo "global-metadata.dat is not patched" >&2; exit 1; }

mkdir -p "$PKG"
find "$PKG" -mindepth 1 -delete
mkdir -p "$PKG/files/DefaultPackage" "$PKG/files/Metadata"
cp "$W"/patched/* "$PKG/files/DefaultPackage/"
cp "$META" "$PKG/files/Metadata/"
cp "$REPO"/scripts/yincang_portable/* "$PKG/"
sed -i 's/\r\?$/\r/' "$PKG"/*.bat "$PKG"/*.txt  # Windows line endings
md5() { md5sum "$1" | cut -c1-32; }
BUILD=$(sed -n 's/.*"buildid"[[:space:]]*"\([0-9]*\)".*/\1/p' "$G/../../appmanifest_1647220.acf" 2>/dev/null || true)
cat > "$PKG/package.json" <<JSON
{
 "version": "$VERSION",
 "build": "${BUILD:-unknown}",
 "manifest_original": "$(md5 "$W/backup_yoo/$MANIFEST")",
 "manifest_patched": "$(md5 "$W/patched/$MANIFEST")",
 "meta_original": "$(md5 "$W/backup_meta/global-metadata.dat")",
 "meta_patched": "$(md5 "$META")"
}
JSON
ZIP=$OUT/YinmiVietHoa-$VERSION.zip
python3 - "$OUT" "$ZIP" <<'PY'
import os, sys, zipfile
root, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out + ".tmp", "w", zipfile.ZIP_STORED) as z:  # bundles are already compressed
    for d, _, files in os.walk(os.path.join(root, "YinmiVietHoa")):
        for f in sorted(files):
            p = os.path.join(d, f)
            z.write(p, os.path.relpath(p, root))
os.replace(out + ".tmp", out)
PY
echo "$ZIP ($(du -h "$ZIP" | cut -f1)), data version $VERSION, build ${BUILD:-unknown}"
