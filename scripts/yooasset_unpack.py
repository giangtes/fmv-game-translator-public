#!/usr/bin/env python3
"""Back up and unpack subtitle/CSV TextAssets from a YooAsset DefaultPackage.

Run with UnityPy available, e.g.:
    uv run --with UnityPy python3 scripts/yooasset_unpack.py \
        --package-dir <game>/Yinmi_Data/StreamingAssets/yoo/DefaultPackage \
        --work-dir <game>/_yincang_i18n

Outputs inside --work-dir:
    backup_yoo/        original bundles + manifest files (never overwritten)
    extracted_srt/<chapter>/<name>.srt
    extracted_csv/<name>.csv
    bundle_map.json    bundle name -> manifest fields + extracted assets (path_id)
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import sys
from pathlib import Path

BUNDLE_NAME_RE = re.compile(rb"assets__resources_(?:videosrts_[a-z0-9]+|csv)\.bundle")
# After <u16 len><name>: UnityCRC u32, MD5 16B, CRC32 u32, FileSize u64.
ENTRY_TAIL = struct.Struct("<I16sIQ")


def find_manifest(package_dir: Path) -> tuple[Path, Path]:
    version = (package_dir / f"{package_dir.name}.version").read_text().strip()
    return (
        package_dir / f"{package_dir.name}_{version}.bytes",
        package_dir / f"{package_dir.name}_{version}.hash",
    )


def parse_targets(manifest: bytes) -> dict[str, dict]:
    targets: dict[str, dict] = {}
    for m in BUNDLE_NAME_RE.finditer(manifest):
        name = m.group().decode()
        start = m.start()
        if manifest[start - 2:start] != struct.pack("<H", len(name)):
            continue  # substring of another string, not a length-prefixed entry
        unity_crc, md5, crc32, size = ENTRY_TAIL.unpack_from(manifest, m.end())
        if name in targets:
            raise SystemExit(f"duplicate manifest entry for {name}")
        targets[name] = {
            "unity_crc": unity_crc,
            "file_hash": md5.hex(),
            "file_crc32": crc32,
            "file_size": size,
            "manifest_offset": m.end(),
        }
    return targets


def chapter_of(bundle_name: str) -> str | None:
    m = re.fullmatch(r"assets__resources_videosrts_([a-z0-9]+)\.bundle", bundle_name)
    return m.group(1) if m else None


def backup(package_dir: Path, backup_dir: Path, files: list[Path]) -> None:
    if backup_dir.exists():
        print(f"backup exists, leaving untouched: {backup_dir}")
        return
    tmp = backup_dir.with_name(backup_dir.name + ".partial")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for f in files:
        shutil.copy2(f, tmp / f.name)
    tmp.rename(backup_dir)
    print(f"backed up {len(files)} files -> {backup_dir}")


def extract(bundle_path: Path, out_dir: Path, ext: str) -> list[dict]:
    import UnityPy

    env = UnityPy.load(str(bundle_path))
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = []
    seen: set[str] = set()
    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        data = obj.read()
        name = data.m_Name
        if name in seen:
            raise SystemExit(f"duplicate TextAsset name {name!r} in {bundle_path.name}")
        seen.add(name)
        raw = data.m_Script
        if isinstance(raw, str):
            raw = raw.encode("utf-8", "surrogateescape")
        (out_dir / f"{name}{ext}").write_bytes(raw)
        assets.append({"name": name, "path_id": obj.path_id, "bytes": len(raw)})
    return assets


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package-dir", type=Path, required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    args = ap.parse_args()

    pkg: Path = args.package_dir
    work: Path = args.work_dir
    manifest_path, hash_path = find_manifest(pkg)
    targets = parse_targets(manifest_path.read_bytes())
    if not targets:
        raise SystemExit("no target bundles found in manifest")

    bundle_files = []
    for name, info in targets.items():
        f = pkg / f"{info['file_hash']}.bundle"
        if not f.exists():
            raise SystemExit(f"missing bundle file for {name}: {f}")
        if f.stat().st_size != info["file_size"]:
            raise SystemExit(f"size mismatch for {name}: {f.stat().st_size} != {info['file_size']}")
        info["file_name"] = f.name
        bundle_files.append(f)

    meta_files = [manifest_path, hash_path, pkg / "BuiltinCatalog.json", pkg / "BuiltinCatalog.bytes"]
    backup(pkg, work / "backup_yoo", bundle_files + meta_files)

    for name in sorted(targets):
        info = targets[name]
        chapter = chapter_of(name)
        bundle_path = pkg / info["file_name"]
        try:
            if chapter is not None:
                info["kind"] = "srt"
                info["chapter"] = chapter
                info["assets"] = extract(bundle_path, work / "extracted_srt" / chapter, ".srt")
            else:
                info["kind"] = "csv"
                info["assets"] = extract(bundle_path, work / "extracted_csv", ".csv")
        except SystemExit:
            raise
        except Exception as exc:  # report bundle and stop, per failure protocol
            raise SystemExit(f"UnityPy failed on {name} ({info['file_name']}): {exc!r}")
        print(f"{name}: {len(info['assets'])} TextAssets")

    (work / "bundle_map.json").write_text(
        json.dumps(
            {"manifest": manifest_path.name, "hash_file": hash_path.name, "bundles": targets},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    total_srt = sum(len(i["assets"]) for i in targets.values() if i["kind"] == "srt")
    total_csv = sum(len(i["assets"]) for i in targets.values() if i["kind"] == "csv")
    print(f"bundles={len(targets)} srt={total_srt} csv={total_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
