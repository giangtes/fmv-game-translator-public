#!/usr/bin/env bash
# Patch every finished translation into the game in one run.
# yooasset_repack.py rebuilds the manifest from the pristine backup each time, so a partial run
# would silently revert bundles patched earlier; this script always passes the full set.
set -euo pipefail
G=${GAME_DIR:-/mnt/d/SteamLibrary/steamapps/common/yincangzhentan}
W=$G/_yincang_i18n
P=$G/Yinmi_Data/StreamingAssets/yoo/DefaultPackage
OUT=$W/pilot_v2/zai_glm-5.4
CSV=$W/csv_vi/zai_glm-5.4
REPO=$(cd "$(dirname "$0")/.." && pwd)
UI_LIST=${UI_BUNDLES:-$W/ui_bundles.txt}  # prefab bundles to patch; yincang_scan_ui.py writes them all to ui_bundles_all.txt
APPLY=--apply; [ -n "${DRY_RUN:-}" ] && APPLY=  # DRY_RUN=1: build and verify everything in stage/, touch nothing in the game

args=()
# subtitles: every chapter with at least one translated scene (scenes not yet translated stay Chinese),
# staged with the reviewed cue wording of examples/yincangzhentan_subtitle_wording.json on top
python3 "$REPO/scripts/yincang_subtitle_wording.py" --work-dir "$W" --srt-dir "$OUT/srt" --out "$W/stage_srt"
# forms of address that clash with the next lines stop the patch until reviewed: fix the wording, or add the flag to
# examples/yincangzhentan_address_lint_ok.json when the lines belong to different speakers
python3 "$REPO/scripts/vi_address_lint.py" "$W/stage_srt" --strict --accept "$REPO/examples/yincangzhentan_address_lint_ok.json"
for ch in $(ls "$W/stage_srt" | sed -n 's/^Mov_\([0-9A-Za-z]*\)_.*/\1/p' | sort -u); do
  args+=(--bundle "assets__resources_videosrts_${ch,,}.bundle=$W/stage_srt")
done
# data tables: every translated CSV
rm -rf "$W/stage_csv" && mkdir -p "$W/stage_csv"
for f in "$CSV"/*.csv; do
  case "$(basename "$f")" in UiStrings.csv|CodeStrings.csv|DllStrings.csv|HintStrings.csv) ;; *) cp "$f" "$W/stage_csv/";; esac
done
# the game's CSV reader mangles "" escapes inside a quoted cell (a stray quote stays on screen), so straight double
# quotes in cell text become curly ones and the cell needs no escaping
python3 - "$W/stage_csv" <<'PY'
import csv, io, sys
from pathlib import Path

def curly(cell: str) -> str:
    out, open_ = [], True
    for ch in cell:
        if ch == '"':
            out.append("“" if open_ else "”")
            open_ = not open_
        else:
            out.append(ch)
    return "".join(out)

for path in sorted(Path(sys.argv[1]).glob("*.csv")):
    raw = path.read_bytes().decode("utf-8")
    rows = list(csv.reader(io.StringIO(raw, newline="")))
    fixed = [[curly(c) for c in r] for r in rows]
    if fixed != rows:
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\r\n").writerows(fixed)
        path.write_bytes(buf.getvalue().encode("utf-8"))
        print(f"{path.name}: curly quotes in {sum(a != b for r, s in zip(rows, fixed) for a, b in zip(r, s))} cells")
PY
args+=(--bundle "assets__resources_csv.bundle=$W/stage_csv")
# prefab UI text: zh -> vi map from the UiStrings table (same row order as ui_src/UiStrings.csv);
# $UI_LIST lists which prefab bundles to patch (start small, then all of ui_bundles_all.txt)
if [ -f "$CSV/UiStrings.csv" ] && [ -f "$UI_LIST" ]; then
  python3 - "$W/ui_src/UiStrings.csv" "$CSV/UiStrings.csv" "$W/ui_strings_vi.json" "$REPO/examples/yincangzhentan_wording.json" <<'PY'
import csv, json, re, sys
src = list(csv.reader(open(sys.argv[1], encoding="utf-8")))[1:]
vi = list(csv.reader(open(sys.argv[2], encoding="utf-8")))[1:]
assert len(src) == len(vi), "UiStrings row count mismatch"
cjk = re.compile(r"[\u3400-\u9fff]")
m = {a[0]: b[0] for a, b in zip(src, vi) if a[0] != b[0] and not cjk.search(b[0])}
import os
fixed = os.path.join(os.path.dirname(sys.argv[3]), "ui_fixed_terms.json")
if os.path.exists(fixed):  # labels that data tables also use (tab names); both sides must match exactly
    m.update(json.load(open(fixed, encoding="utf-8")))
m.update({k: v for k, v in json.load(open(sys.argv[4], encoding="utf-8")).items() if not k.startswith("_")})  # reviewed wording (may keep Chinese glyphs: character riddles)
json.dump(m, open(sys.argv[3], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
print(f"prefab string map: {len(m)} of {len(src)} strings")
PY
  while read -r b; do args+=(--bundle "$b=@strings"); done < "$UI_LIST"
  args+=(--strings "$W/ui_strings_vi.json" --overrides "$REPO/examples/yincangzhentan_ui_overrides.json")
  # labels whose Vietnamese text outgrows their box shrink to fit instead of being clipped
  uv run --no-project --with UnityPy --with pillow python3 "$REPO/scripts/yincang_ui_fit.py" --work-dir "$W" | head -1
  args+=(--fit "$W/ui_bestfit.json")
fi

# mini-game hints (MiniGameHintDatabase): their own zh -> vi map, reviewed wording first
if [ -f "$CSV/HintStrings.csv" ]; then
  python3 "$REPO/scripts/yincang_hints.py" map --work-dir "$W"
  args+=(--bundle "assets_tpgame__resources_minigamehints.bundle=@strings:$W/hint_strings_vi.json")
fi

# fonts without Vietnamese glyphs get the data of a same-style font that has them
# (Latin display fonts such as Urbanist only ever show English labels and digits, so they keep their own data)
args+=(--bundle "assets__resources_font.bundle=@fonts" --fonts "$REPO/examples/yincangzhentan_fonts.json")

# texts built by the game code (HybridCLR hot-update assembly tpgame.dll): only the ldstr sites that display them
if [ -f "$CSV/DllStrings.csv" ]; then
  (cd "$REPO/scripts" && uv run --no-project --with UnityPy --with pefile --with dnfile python3 yincang_dll_patch.py \
    --work-dir "$W" --package-dir "$P" --out "$W/stage_dll/tpgame.dll")
  args+=(--bundle "assets_aot_hotupdatedlls_tpgame_dll.bundle=@binary:$W/stage_dll/tpgame.dll")
fi

uv run --no-project --with UnityPy python3 "$REPO/scripts/yooasset_repack.py" \
  --package-dir "$P" --work-dir "$W" "${args[@]}" $APPLY | grep -v '^applied'

# texts shown by the game code itself (loading screen, search box, puzzle hints)
if [ -f "$CSV/CodeStrings.csv" ]; then
  python3 "$REPO/scripts/il2cpp_literals.py" --metadata "$G/Yinmi_Data/il2cpp_data/Metadata/global-metadata.dat" \
    --backup "$W/backup_meta/global-metadata.dat" --csv-src "$W/ui_src/CodeStrings.csv" --csv-vi "$CSV/CodeStrings.csv" $APPLY
fi
