#!/usr/bin/env python3
"""Collect the hard-coded Chinese UI text from the game's prefab bundles into ui_src/UiStrings.csv.

Only on-screen text fields are collected (the same TEXT_FIELDS that yooasset_repack.py replaces).
Existing rows of UiStrings.csv keep their position, because translations are cached by row number
(r1, r2, ...); strings that are new (e.g. after a game update) are appended at the end. Also writes
ui_bundles_all.txt: every bundle that contains at least one collected string.

Usage:
  uv run --no-project --with UnityPy python3 scripts/yincang_scan_ui.py \
      --package-dir <game>/Yinmi_Data/StreamingAssets/yoo/DefaultPackage --work-dir <game>/_yincang_i18n
"""
from __future__ import annotations

import argparse
import csv
import re
import struct
import sys
from pathlib import Path

import UnityPy

sys.path.insert(0, str(Path(__file__).parent))
from yooasset_repack import TEXT_FIELDS  # noqa: E402

CJK = re.compile(r"[一-鿿]")
WANT = ("profabs", "_ui", "mainpanel", "chapterline", "storyline", "minigame", "setting")


def bundle_files(manifest: bytes) -> dict[str, str]:
    out = {}
    for mt in re.finditer(rb"(assets__[\w\-]+?\.bundle)", manifest):
        md5 = struct.unpack_from("<I16sIQ", manifest, mt.end())[1]
        out[mt.group(1).decode()] = md5.hex() + ".bundle"
    return out


def walk(node, field: str, acc: set[str]) -> None:
    if isinstance(node, str):
        if field in TEXT_FIELDS and CJK.search(node):
            acc.add(node)
    elif isinstance(node, dict):
        for k, v in node.items():
            walk(v, k, acc)
    elif isinstance(node, list):
        for v in node:
            walk(v, field, acc)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package-dir", type=Path, required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    args = ap.parse_args()

    manifest = next((args.work_dir / "backup_yoo").glob("DefaultPackage_*.bytes")).read_bytes()
    files = bundle_files(manifest)
    found: dict[str, str] = {}
    bundles: set[str] = set()
    for name in sorted(n for n in files if any(k in n for k in WANT)):
        src = args.work_dir / "backup_yoo" / files[name]  # pristine copy if this bundle was ever patched
        env = UnityPy.load(str(src if src.exists() else args.package_dir / files[name]))
        acc: set[str] = set()
        for obj in env.objects:
            if obj.type.name == "MonoBehaviour":
                try:
                    walk(obj.read_typetree(), "", acc)
                except Exception:
                    continue
        if acc:
            bundles.add(name)
        for s in sorted(acc):
            found.setdefault(s, name.replace("assets__resources_", "").replace(".bundle", ""))

    out = args.work_dir / "ui_src" / "UiStrings.csv"
    out.parent.mkdir(exist_ok=True)
    rows = list(csv.reader(out.open(encoding="utf-8"))) if out.exists() else [["zh", "bundle"]]
    known = {r[0] for r in rows[1:]}
    new = [[s, b] for s, b in found.items() if s not in known]
    with out.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows + new)
    (args.work_dir / "ui_bundles_all.txt").write_text("".join(f"{b}\n" for b in sorted(bundles)), encoding="utf-8")
    print(f"{len(found)} UI strings in {len(bundles)} bundles; {len(new)} new rows appended to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
