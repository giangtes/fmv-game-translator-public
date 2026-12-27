#!/usr/bin/env python3
"""Find translated UGUI Text components whose Vietnamese text will not fit their box, for yooasset_repack.py --fit.

For every prefab bundle in ui_bundles_all.txt (pristine copy from backup_yoo) this measures each Text whose m_Text is
translated by ui_strings_vi.json, using the glyph data the game will actually render with (the font map in
examples/yincangzhentan_fonts.json applied to assets__resources_font.bundle). A component is listed when the
Vietnamese text overflows a fixed-size box that the Chinese text fitted. Components whose size comes from layout
(ContentSizeFitter, LayoutElement, a parent layout group controlling child size, stretched anchors) are skipped,
because Best Fit fights those.

Output: <work-dir>/ui_bestfit.json = {bundle: [path_id, ...]}; repack turns Best Fit on for them (max size = the
original size, so text that fits is unchanged, longer text shrinks instead of being clipped).

  uv run --no-project --with UnityPy --with pillow python3 scripts/yincang_ui_fit.py --work-dir <game>/_yincang_i18n
"""
from __future__ import annotations

import argparse
import io
import json
import re
import struct
from pathlib import Path

import UnityPy
from PIL import ImageFont

REPO = Path(__file__).resolve().parent.parent
CJK = re.compile(r"[一-鿿]")
TAG = re.compile(r"<[^>]+>")


def bundle_files(manifest: bytes) -> dict[str, str]:
    out = {}
    for mt in re.finditer(rb"(assets__[\w\-]+?\.bundle)", manifest):
        out[mt.group(1).decode()] = struct.unpack_from("<I16sIQ", manifest, mt.end())[1].hex() + ".bundle"
    return out


class Fonts:
    """Font path_id -> glyph data, before (original) or after (swapped) the font map is applied."""

    def __init__(self, backup: Path, files: dict[str, str], fmap: dict[str, str]):
        self.datas, self.names, self.fmap = {}, {}, fmap
        for obj in UnityPy.load(str(backup / files["assets__resources_font.bundle"])).objects:
            if obj.type.name == "Font":
                t = obj.read_typetree()
                self.names[obj.path_id] = t["m_Name"]
                if t.get("m_FontData"):
                    self.datas[t["m_Name"]] = bytes(t["m_FontData"])
        self.cache: dict = {}

    def get(self, path_id: int, size: int, swapped: bool):
        name = self.names.get(path_id, "")  # fonts outside this bundle (e.g. builtin Arial) -> a VN-capable serif
        target = self.fmap.get(name, name) if swapped else name
        key = (target, size)
        if key not in self.cache:
            data = self.datas.get(target) or self.datas["SourceHanSerifSC-Regular"]
            self.cache[key] = ImageFont.truetype(io.BytesIO(data), max(size, 1))
        return self.cache[key]


def needed_lines(text: str, font, width: float, wrap: bool) -> tuple[int, float]:
    lines, widest = 0, 0.0
    for para in TAG.sub("", text).split("\n"):
        if not wrap:
            widest = max(widest, font.getlength(para))
            lines += 1
            continue
        cur = ""
        for word in re.split(r"(\s+)", para) if not CJK.search(para) else list(para):
            if font.getlength(cur + word) <= width or not cur.strip():
                cur += word
            else:
                lines += 1
                cur = word.lstrip()
        lines += 1
    return lines, widest


def fits(text: str, font, size: int, w: float, h: float, wrap: bool, spacing: float) -> bool:
    lines, widest = needed_lines(text, font, w, wrap)
    return lines * size * 1.2 * spacing <= h * 1.05 and (wrap or widest <= w * 1.02)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--fonts", type=Path, default=REPO / "examples/yincangzhentan_fonts.json")
    args = ap.parse_args()
    W = args.work_dir
    backup = W / "backup_yoo"
    files = bundle_files(next(backup.glob("DefaultPackage_*.bytes")).read_bytes())
    fonts = Fonts(backup, files, json.loads(args.fonts.read_text(encoding="utf-8"))["map"])
    strings = json.loads((W / "ui_strings_vi.json").read_text(encoding="utf-8"))

    out: dict[str, list[int]] = {}
    too_long: dict[str, dict] = {}
    total = 0
    for bundle in [b.strip() for b in (W / "ui_bundles_all.txt").read_text().split() if b.strip()]:
        objs = {o.path_id: o for o in UnityPy.load(str(backup / files[bundle])).objects}
        trees: dict[int, dict] = {}

        def tree(pid: int):
            if pid not in trees:
                try:
                    trees[pid] = objs[pid].read_typetree() if pid in objs else {}
                except Exception:
                    trees[pid] = {}
            return trees[pid]

        def components(go_pid: int) -> list[dict]:
            return [tree(c["component"]["m_PathID"]) for c in tree(go_pid).get("m_Component", [])]

        for pid, obj in objs.items():
            if obj.type.name != "MonoBehaviour":
                continue
            t = tree(pid)
            fd, zh = t.get("m_FontData"), t.get("m_Text")
            if not isinstance(fd, dict) or not zh or zh not in strings:
                continue
            total += 1
            comps = components(t["m_GameObject"]["m_PathID"])
            if any("m_HorizontalFit" in c or "m_IgnoreLayout" in c for c in comps):
                continue  # ContentSizeFitter / LayoutElement
            rt = next((c for c in comps if "m_AnchorMin" in c), None)
            if not rt or rt["m_AnchorMin"] != rt["m_AnchorMax"]:
                continue
            father = rt.get("m_Father", {}).get("m_PathID")
            if father and any(c.get("m_ChildControlWidth") or c.get("m_ChildControlHeight")
                              for c in components(tree(father).get("m_GameObject", {}).get("m_PathID", 0))):
                continue
            w, h = rt["m_SizeDelta"]["x"], rt["m_SizeDelta"]["y"]
            if w <= 0 or h <= 0 or fd.get("m_BestFit"):
                continue
            size, wrap = fd["m_FontSize"], fd.get("m_HorizontalOverflow", 0) == 0
            spacing = fd.get("m_LineSpacing") or 1.0
            fid = fd["m_Font"]["m_PathID"]
            vi = strings[zh]
            if fits(vi, fonts.get(fid, size, True), size, w, h, wrap, spacing):
                continue
            if not fits(zh, fonts.get(fid, size, False), size, w, h, wrap, spacing):
                continue  # the original did not fit either: the designer relies on overflow there
            out.setdefault(bundle, []).append(pid)
            small = max(10, round(size * 0.5))  # yooasset_repack.BEST_FIT_MIN
            if not fits(vi, fonts.get(fid, small, True), small, w, h, True, spacing):
                too_long[zh] = {"vi": vi, "box": [round(w), round(h)], "size": size, "bundle": bundle}
    (W / "ui_bestfit.json").write_text(json.dumps(out, indent=0), encoding="utf-8")
    (W / "ui_too_long.json").write_text(json.dumps(too_long, ensure_ascii=False, indent=1), encoding="utf-8")
    n = sum(len(v) for v in out.values())
    print(f"{n} of {total} translated text components need Best Fit; {len(too_long)} strings "
          f"still overflow at half size (ui_too_long.json); wrote {W / 'ui_bestfit.json'}")
    for b, v in sorted(out.items(), key=lambda x: -len(x[1])):
        print(f"  {b}: {len(v)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
