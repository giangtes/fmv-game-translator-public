#!/usr/bin/env python3
"""Repack translated TextAssets into YooAsset bundles and patch the package manifest.

Always reads the pristine bundles and manifest from <work-dir>/backup_yoo (made by
yooasset_unpack.py), never from the live game folder, so reruns are idempotent.

Steps:
  1. For each requested bundle, replace TextAssets whose name matches <name>.srt / <name>.csv
     in the given source directory, save with the original compression into <work-dir>/patched/.
  2. Reload the patched bundle and verify every replaced asset round-trips byte-for-byte.
  3. Rewrite the bundle's manifest entry: FileCRC32 and FileSize change; the MD5 FileHash
     (= BundleGuid = file name used by BuiltinCatalog) and UnityCRC are kept so the catalog
     still resolves the bundle by its original name.
  4. Recompute the .hash file (CRC32 LE of the manifest bytes).
  5. With --apply (game must be closed): copy patched bundles, manifest and hash into the
     package directory.

Usage:
  uv run --no-project --with UnityPy python3 scripts/yooasset_repack.py \
      --package-dir <game>/Yinmi_Data/StreamingAssets/yoo/DefaultPackage \
      --work-dir <game>/_yincang_i18n \
      --bundle assets__resources_videosrts_00.bundle=<dir with translated .srt> [--bundle ...] \
      [--apply]
"""
from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import UnityPy

ENTRY_TAIL = struct.Struct("<I16sIQ")
SUFFIX = {"srt": ".srt", "csv": ".csv"}


def game_running() -> bool:
    try:
        out = subprocess.run(["tasklist.exe", "/FI", "IMAGENAME eq Yinmi.exe"], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        sys.exit("cannot run tasklist.exe to check whether the game is closed; refusing to apply")
    return "Yinmi.exe" in out


def to_game_text(text: str, kind: str = "csv") -> bytes:
    """Original TextAssets use LF line endings without BOM.

    The game reads subtitles with a regex that needs every cue, the last one included, to end in a blank line
    (index, time, text, blank, each closed by LF); without it the last line of each video never shows."""
    out = text.lstrip("\ufeff").replace("\r\n", "\n")
    if kind == "srt":
        out = out.rstrip("\n") + "\n\n"
    return out.encode("utf-8")


def repack(src_bundle: Path, info: dict, src_dir: Path, dst_bundle: Path) -> dict[str, bytes]:
    env = UnityPy.load(str(src_bundle))
    wanted = {a["path_id"]: a["name"] for a in info["assets"]}
    replaced: dict[str, bytes] = {}
    for obj in env.objects:
        if obj.type.name != "TextAsset" or obj.path_id not in wanted:
            continue
        name = wanted[obj.path_id]
        path = src_dir / f"{name}{SUFFIX[info['kind']]}"
        if not path.exists():
            continue
        data = obj.read()
        payload = to_game_text(path.read_text(encoding="utf-8"), info["kind"])
        data.m_Script = payload.decode("utf-8", "surrogateescape")
        data.save()
        replaced[name] = payload
    if not replaced:
        raise SystemExit(f"{src_bundle.name}: no matching translated files in {src_dir}")
    dst_bundle.write_bytes(env.file.save(packer="original"))
    return replaced


def repack_binary(src_bundle: Path, path: Path, dst_bundle: Path) -> dict[str, bytes]:
    """Replace the TextAsset named like `path` (e.g. a HybridCLR tpgame.dll.bytes payload) with its raw bytes."""
    env = UnityPy.load(str(src_bundle))
    payload = path.read_bytes()
    hits = [o for o in env.objects if o.type.name == "TextAsset" and o.read().m_Name == path.name]
    if len(hits) != 1:
        raise SystemExit(f"{src_bundle.name}: expected one TextAsset named {path.name}, found {len(hits)}")
    data = hits[0].read()
    data.m_Script = payload.decode("utf-8", "surrogateescape")
    data.save()
    dst_bundle.write_bytes(env.file.save(packer="original"))
    got = [o.read().m_Script for o in UnityPy.load(str(dst_bundle)).objects
           if o.type.name == "TextAsset" and o.read().m_Name == path.name][0]
    if (got.encode("utf-8", "surrogateescape") if isinstance(got, str) else bytes(got)) != payload:
        raise SystemExit(f"verify failed: {path.name} differs after repack")
    return {path.name: payload}


def manifest_entry(manifest: bytes, name: str) -> dict:
    """Locate a bundle's entry in the raw manifest (for bundles outside bundle_map.json)."""
    key = struct.pack("<H", len(name)) + name.encode()
    pos = manifest.find(key)
    if pos < 0 or manifest.find(key, pos + 1) >= 0:
        raise SystemExit(f"{name}: not found exactly once in the manifest")
    off = pos + len(key)
    unity_crc, md5, crc32, size = ENTRY_TAIL.unpack_from(manifest, off)
    return {"unity_crc": unity_crc, "file_hash": md5.hex(), "file_crc32": crc32, "file_size": size,
            "manifest_offset": off, "file_name": md5.hex() + ".bundle", "kind": "prefab", "assets": []}


def ensure_backup(package_dir: Path, backup: Path, info: dict) -> None:
    """Back up a not-yet-backed-up bundle, but only while the game copy is still pristine."""
    dst = backup / info["file_name"]
    if dst.exists():
        return
    data = (package_dir / info["file_name"]).read_bytes()
    if zlib.crc32(data) & 0xFFFFFFFF != info["file_crc32"] or len(data) != info["file_size"]:
        raise SystemExit(f"{info['file_name']}: game copy is not pristine and no backup exists; refusing")
    tmp = dst.with_suffix(".partial")
    tmp.write_bytes(data)
    tmp.rename(dst)


# Fields that hold on-screen text. Other string fields (object names like SectionDivider_第一节_第二节, sprite
# paths, lookup keys) may be matched by code and must keep their Chinese value.
TEXT_FIELDS = {"m_Text", "m_text", "TitleText", "ContentText", "previousSectionText", "nextSectionText", "m_TitleName",
               "title", "songDisplayNames", "newGameLabel", "continueLabel"}


HINT_FIELDS = TEXT_FIELDS | {"Text"}  # bundles given their own string map (NAME=@strings:FILE), e.g. the mini-game hint database


def walk_replace(node, strings: dict[str, str], hits: list[str], field: str = "", fields: set[str] = TEXT_FIELDS):
    if isinstance(node, str):
        if field in fields and node in strings:
            hits.append(node)
            return strings[node]
        return node
    if isinstance(node, dict):
        return {k: walk_replace(v, strings, hits, k, fields) for k, v in node.items()}
    if isinstance(node, list):
        return [walk_replace(v, strings, hits, field, fields) for v in node]
    return node


SPACING_FIELDS = ("Tracking", "_textSpacing")  # the game's letter-spacing components (mainpanel, profabs_ui)
BEST_FIT_MIN = 0.5  # Best Fit may shrink a translated label down to half its designed size


def best_fit(tree: dict, minimum: float = BEST_FIT_MIN) -> None:
    """Let UGUI shrink a Text that no longer fits its box instead of clipping it (never larger than designed)."""
    fd = tree["m_FontData"]
    size = fd["m_FontSize"]
    fd.update(m_BestFit=True, m_MaxSize=size, m_MinSize=max(10, round(size * minimum)),
              m_HorizontalOverflow=0, m_VerticalOverflow=0)


def repack_prefab(src_bundle: Path, strings: dict[str, str], dst_bundle: Path,
                  fit: set[int] = frozenset(), overrides: dict[str, dict] | None = None,
                  fields: set[str] = TEXT_FIELDS) -> tuple[int, int]:
    """Replace exact-match UI strings inside MonoBehaviour fields; returns (objects changed, strings replaced).

    Text components whose path_id is in `fit` also get Best Fit (see yincang_ui_fit.py)."""
    env = UnityPy.load(str(src_bundle))
    objs = strs = 0
    translated: set[int] = set()  # GameObjects whose text was replaced
    overrides = overrides or {}
    for obj in env.objects:
        ov = overrides.get(str(obj.path_id))
        if obj.type.name != "MonoBehaviour" and ov is None:
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        hits: list[str] = []
        new = walk_replace(tree, strings, hits, fields=fields)
        if hits and obj.path_id in fit and isinstance(new.get("m_FontData"), dict):
            best_fit(new)
        if ov is not None:  # one object whose text or layout depends on its role (see the overrides file)
            if "zh" in ov:
                if tree.get("m_Text") != ov["zh"]:
                    raise SystemExit(f"{src_bundle.name}: override {obj.path_id} expects {ov['zh']!r}, found {tree.get('m_Text')!r}")
                new["m_Text"] = ov["text"]
                best_fit(new, 0.3)
                hits.append(ov["zh"])
            for field, (was, value) in ov.get("set", {}).items():  # "a.b": [designed value, new value]
                *parents, leaf = field.split(".")
                node = new
                for key in parents:
                    node = node[key]
                if node.get(leaf) != was:
                    raise SystemExit(f"{src_bundle.name}: override {obj.path_id} expects {field}={was!r}, found {node.get(leaf)!r}")
                node[leaf] = value
                hits.append(field)
        if hits:
            obj.save_typetree(new)
            objs += 1
            strs += len(hits)
            if isinstance(new.get("m_GameObject"), dict):
                translated.add(new["m_GameObject"]["m_PathID"])
    # letter-spacing effects tuned for Chinese glyphs spread Latin text apart ("C h â n  T h á m") and push it past its
    # box; on a translated label they are switched off
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:
            continue
        key = next((k for k in SPACING_FIELDS if k in tree), None)
        if key and tree["m_GameObject"]["m_PathID"] in translated and tree[key]:
            tree[key] = 0.0
            obj.save_typetree(tree)
    dst_bundle.write_bytes(env.file.save(packer="original"))
    return objs, strs


def verify_prefab(bundle: Path, strings: dict[str, str], fields: set[str] = TEXT_FIELDS) -> int:
    env = UnityPy.load(str(bundle))
    left = 0
    for obj in env.objects:
        if obj.type.name == "MonoBehaviour":
            try:
                hits: list[str] = []
                walk_replace(obj.read_typetree(), strings, hits, fields=fields)
                left += len(hits)
            except Exception:
                continue
    return left


FONT_FIELDS = ("m_FontData", "m_Ascent", "m_Descent", "m_LineSpacing", "m_FontNames", "m_KerningValues", "m_PixelScale")


def font_sources(backup: Path, bmap_manifest: bytes, source_bundle: str, wanted: set[str]) -> dict[str, dict]:
    info = manifest_entry(bmap_manifest, source_bundle)
    out = {}
    for obj in UnityPy.load(str(backup / info["file_name"])).objects:
        if obj.type.name == "Font":
            tree = obj.read_typetree()
            if tree["m_Name"] in wanted:
                out[tree["m_Name"]] = {k: tree[k] for k in FONT_FIELDS if k in tree}
    missing = wanted - out.keys()
    if missing:
        raise SystemExit(f"font sources not found in {source_bundle}: {sorted(missing)}")
    return out


def repack_fonts(src_bundle: Path, fmap: dict[str, str], sources: dict[str, dict], dst_bundle: Path) -> list[str]:
    """Swap the glyph data of fonts lacking Vietnamese for a same-style font that has it (dynamic fonts only)."""
    env = UnityPy.load(str(src_bundle))
    done = []
    for obj in env.objects:
        if obj.type.name != "Font":
            continue
        tree = obj.read_typetree()
        target = fmap.get(tree["m_Name"])
        if not target:
            continue
        if tree.get("m_CharacterRects"):
            raise SystemExit(f"{tree['m_Name']} is a static font; swapping its data would break it")
        tree.update(sources[target])
        obj.save_typetree(tree)
        done.append(f"{tree['m_Name']}->{target}")
    dst_bundle.write_bytes(env.file.save(packer="original"))
    return done


def verify(bundle: Path, info: dict, replaced: dict[str, bytes]) -> None:
    env = UnityPy.load(str(bundle))
    ids = {a["path_id"]: a["name"] for a in info["assets"]}
    seen = 0
    for obj in env.objects:
        if obj.type.name == "TextAsset" and ids.get(obj.path_id) in replaced:
            got = obj.read().m_Script
            got = got.encode("utf-8", "surrogateescape") if isinstance(got, str) else bytes(got)
            if got != replaced[ids[obj.path_id]]:
                raise SystemExit(f"verify failed: {ids[obj.path_id]} differs after repack")
            seen += 1
    if seen != len(replaced):
        raise SystemExit(f"verify failed: found {seen} of {len(replaced)} replaced assets")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--package-dir", type=Path, required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--bundle", action="append", required=True, metavar="NAME=DIR",
                    help="DIR of translated TextAssets, or @strings, @strings:FILE (its own JSON {zh: vi}, also replacing "
                         "fields named Text), @fonts, @binary:FILE (TextAsset named like FILE)")
    ap.add_argument("--strings", type=Path, help="JSON {zh: vi} for bundles given as NAME=@strings (prefab UI text)")
    ap.add_argument("--fonts", type=Path, help='JSON {"source_bundle": NAME, "map": {font: replacement}} for NAME=@fonts')
    ap.add_argument("--fit", type=Path, help="JSON {bundle: [path_id]} of Text components to give Best Fit (yincang_ui_fit.py)")
    ap.add_argument("--overrides", type=Path,
                    help="JSON {bundle: {path_id: {zh, text} and/or {set: {field.path: [designed, new]}}}}: per-object text or "
                         "layout where one string or box needs different handling")
    ap.add_argument("--apply", action="store_true", help="copy the patched files into the game (game must be closed)")
    args = ap.parse_args()

    bmap = json.loads((args.work_dir / "bundle_map.json").read_text(encoding="utf-8"))
    backup = args.work_dir / "backup_yoo"
    staged = args.work_dir / "patched"
    shutil.rmtree(staged, ignore_errors=True)  # every run restages from the pristine backup
    staged.mkdir()

    manifest = bytearray((backup / bmap["manifest"]).read_bytes())
    for spec in args.bundle:
        name, _, src = spec.partition("=")
        info = bmap["bundles"].get(name) or manifest_entry(bytes(manifest), name)
        ensure_backup(args.package_dir, backup, info)
        src_bundle = backup / info["file_name"]
        orig = ENTRY_TAIL.unpack_from(manifest, info["manifest_offset"])
        if orig != (info["unity_crc"], bytes.fromhex(info["file_hash"]), info["file_crc32"], info["file_size"]):
            raise SystemExit(f"{name}: manifest entry does not match bundle_map; refusing to patch")
        pristine = src_bundle.read_bytes()
        if zlib.crc32(pristine) & 0xFFFFFFFF != info["file_crc32"] or len(pristine) != info["file_size"]:
            raise SystemExit(f"{name}: backup bundle CRC/size differ from the manifest; refusing to patch")
        dst = staged / info["file_name"]
        if src == "@fonts":
            spec_f = json.loads(args.fonts.read_text(encoding="utf-8"))
            ensure_backup(args.package_dir, backup, manifest_entry(bytes(manifest), spec_f["source_bundle"]))
            sources = font_sources(backup, bytes(manifest), spec_f["source_bundle"], set(spec_f["map"].values()))
            done = repack_fonts(src_bundle, spec_f["map"], sources, dst)
            if not done:
                raise SystemExit(f"{name}: no fonts matched the font map")
            replaced = {d: b"" for d in done}
            print(f"{name}: fonts swapped: {', '.join(done)}")
        elif src == "@strings" or src.startswith("@strings:"):
            own = src.startswith("@strings:")
            fields = HINT_FIELDS if own else TEXT_FIELDS
            strings = json.loads((Path(src[len("@strings:"):]) if own else args.strings).read_text(encoding="utf-8"))
            fit = set(json.loads(args.fit.read_text(encoding="utf-8")).get(name, [])) if args.fit else set()
            overrides = json.loads(args.overrides.read_text(encoding="utf-8")).get(name, {}) if args.overrides else {}
            objs, n = repack_prefab(src_bundle, strings, dst, fit, overrides, fields)
            left = verify_prefab(dst, strings, fields)
            if left:
                raise SystemExit(f"verify failed: {left} source strings still present in {name}")
            replaced = {f"{objs} objects": b""} if objs else {}
            if not objs:
                raise SystemExit(f"{name}: no translatable strings matched")
            print(f"{name}: {n} strings in {objs} objects" + (f", best fit on {len(fit)}" if fit else ""))
        elif src.startswith("@binary:"):
            replaced = repack_binary(src_bundle, Path(src[len("@binary:"):]), dst)
            print(f"{name}: {next(iter(replaced))} replaced ({len(next(iter(replaced.values())))} bytes)")
        else:
            replaced = repack(src_bundle, info, Path(src), dst)
            verify(dst, info, replaced)
        data = dst.read_bytes()
        ENTRY_TAIL.pack_into(manifest, info["manifest_offset"], info["unity_crc"], bytes.fromhex(info["file_hash"]),
                             zlib.crc32(data) & 0xFFFFFFFF, len(data))
        print(f"{name}: {len(replaced)}/{len(info['assets'])} assets replaced, {info['file_size']} -> {len(data)} bytes")

    (staged / bmap["manifest"]).write_bytes(manifest)
    (staged / bmap["hash_file"]).write_text(struct.pack("<I", zlib.crc32(manifest) & 0xFFFFFFFF).hex(), encoding="ascii")
    print(f"staged in {staged}")

    if args.apply:
        if game_running():
            raise SystemExit("Yinmi.exe is running; close the game before applying")
        for f in sorted(staged.iterdir()):
            shutil.copyfile(f, args.package_dir / f.name)
            print(f"applied {f.name}")
        # a bundle patched by an earlier run but left out of this one goes back to its pristine copy,
        # since the manifest written above describes the original file again
        for f in sorted(backup.glob("*.bundle")):
            game = args.package_dir / f.name
            if not (staged / f.name).exists() and game.exists() and (
                    game.stat().st_size != f.stat().st_size or game.read_bytes() != f.read_bytes()):
                shutil.copyfile(f, game)
                print(f"restored {f.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
