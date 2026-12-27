#!/usr/bin/env python3
"""Build a translated tpgame.dll (隐藏真探's HybridCLR hot-update assembly) for yooasset_repack.py @binary.

--plan (examples/yincangzhentan_dll_plan.json) lists, per literal, the uses that display it ("Type::Method", n-th use);
uses that compare, look up or load by the literal keep the Chinese value. It was made from
`dotnet_ldstr_patch.py list` output, classified by reading each use's method and the calls that follow it.

Inputs in <work-dir>:
  ui_src/DllStrings.csv     the literals sent to translation (same order as the translated table)
  csv_vi/<model>/DllStrings.csv
  ui_strings_vi.json        prefab translations; a literal the prefabs also show uses the same wording
The pristine DLL comes from backup_yoo (or the game copy while it still matches the manifest).

  uv run --no-project --with UnityPy --with pefile --with dnfile python3 scripts/yincang_dll_patch.py \
      --work-dir <game>/_yincang_i18n --out <game>/_yincang_i18n/stage_dll/tpgame.dll
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import struct
import zlib
from pathlib import Path

import UnityPy

from dotnet_ldstr_patch import Assembly
from yooasset_repack import manifest_entry

BUNDLE = "assets_aot_hotupdatedlls_tpgame_dll.bundle"
CJK = re.compile(r"[㐀-鿿]")


# wording the settings screen uses for its on/off values (the prefab map has 关闭 as "Đóng", for close buttons)
FIXED = {"关闭": "Tắt", "开启": "Bật"}
# (literal, (method, n-th site of that literal in the method), text) for number glue around ToChineseNumber
SITE_FIX = [
    ("第", ("ChapterLabel", 0), "Chương "), ("章", ("ChapterLabel", 0), ""),
    (" · 第", ("ChapterLabel", 0), " · Tiết "), ("节", ("ChapterLabel", 0), ""),
    (" · ", ("FormatCurrentProgressValueText", 1), " · Tiết "), ("节", ("FormatCurrentProgressValueText", 0), ""),
    ("主线", ("FormatCurrentProgressValueText", 0), "Tuyến chính"),
    (" · 第", ("RefreshChapterDesc", 0), " · Tiết "), ("节", ("RefreshChapterDesc", 0), ""),
]


def glue(zh: str, vi: str) -> str:
    """Keep the edges the code concatenates against: surrounding whitespace, and a trailing colon (：) gets a space."""
    core = vi.strip()
    lead = zh[:len(zh) - len(zh.lstrip())]
    trail = zh[len(zh.rstrip()):]
    if zh.rstrip().endswith(("：", ":")):
        core = core.rstrip("：:").rstrip() + ":"
        trail = trail or " "
    return lead + core + trail


# Character portraits (profile screen, flower leaderboard) print the name large, surname above given name. The game
# takes the first character as the surname, which for Vietnamese names cuts "Lý Minh Nguyệt" into "L" and
# "ý Minh Nguyệt". CharacterInfo.Surname/Firstname now split at the first space (no space: whole name / empty), and
# the leaderboard, which split the name inline, calls them.
STR_INDEXOF_CHAR, STR_SUBSTRING_1, STR_SUBSTRING_2 = "20010803", "20010e08", "20020e0808"


def name_field(asm) -> bytes:
    code, size = asm.method_code("CharacterInfo", "get_Surname")
    body = bytes(asm.data[code:code + size])
    if size != 14 or body[:2] != b"\x02\x7b":
        raise SystemExit(f"CharacterInfo::get_Surname: unexpected IL {body.hex()}")
    return body[2:6]  # ldfld CharacterInfo::name token


def name_split_bodies(asm) -> dict[tuple[str, str], bytes]:
    name = b"\x02\x7b" + name_field(asm)  # ldarg.0; ldfld name
    index = name + b"\x1f\x20\x6f" + struct.pack("<I", asm.member_ref("String", "IndexOf", STR_INDEXOF_CHAR))
    length = b"\x6f" + struct.pack("<I", asm.member_ref("String", "get_Length"))
    sub1 = b"\x6f" + struct.pack("<I", asm.member_ref("String", "Substring", STR_SUBSTRING_1))
    sub2 = b"\x6f" + struct.pack("<I", asm.member_ref("String", "Substring", STR_SUBSTRING_2))
    empty = b"\x7e" + struct.pack("<I", asm.member_ref("String", "Empty"))
    # name.Substring(0, i < 0 ? name.Length : i)
    tail = b"\x26" + name + length  # pop; name.Length
    surname = name + b"\x16" + index + b"\x25\x16\x2f" + bytes([len(tail)]) + tail + sub2 + b"\x2a"
    # i < 0 ? "" : name.Substring(i + 1)
    miss = b"\x26\x26" + empty + b"\x2a"
    firstname = name + index + b"\x25\x16\x2f" + bytes([len(miss)]) + miss + b"\x17\x58" + sub1 + b"\x2a"
    return {("CharacterInfo", "get_Surname"): surname, ("CharacterInfo", "get_Firstname"): firstname}


def name_split_edits(asm) -> dict[int, bytes]:
    code, size = asm.method_code("LeaderboardDetailPanelView", "RefreshAllCore")
    body = bytes(asm.data[code:code + size])
    if b"\x11\x04\x7b" + name_field(asm) not in body:  # local 4 is the CharacterInfo whose name sits in local 5
        raise SystemExit("LeaderboardDetailPanelView::RefreshAllCore: CharacterInfo local not found")
    sub1 = struct.pack("<I", asm.member_ref("String", "Substring", STR_SUBSTRING_1))
    sub2 = struct.pack("<I", asm.member_ref("String", "Substring", STR_SUBSTRING_2))
    surname = struct.pack("<I", asm.method_token("CharacterInfo", "get_Surname"))
    firstname = struct.pack("<I", asm.method_token("CharacterInfo", "get_Firstname"))
    return asm.il_edits("LeaderboardDetailPanelView", "RefreshAllCore", [
        (b"\x11\x05\x16\x17\x6f" + sub2, b"\x11\x04\x6f" + surname + b"\x00\x00"),  # name.Substring(0, 1)
        (b"\x11\x05\x17\x6f" + sub1, b"\x11\x04\x6f" + firstname + b"\x00"),  # name.Substring(1)
    ])


def game_clear_edits(asm) -> dict[int, bytes]:
    """The ending ("thông quan") screen is built in code with boxes sized for 4-6 Chinese characters; the Vietnamese
    ending names, the label above them and the buttons wrapped into masked boxes and were clipped. Widen them so each
    stays on one line (widest at the game's font sizes: ending name 1153 px, label 336 px, button 708 px)."""
    def r4(*values: float) -> bytes:
        return b"".join(b"\x22" + struct.pack("<f", v) for v in values)
    edits = asm.il_edits("ChapterEndPanel", "BuildGameClearRoot", [
        (r4(616.0, 134.0), r4(1400.0, 134.0)),  # EndingTitle size, 108 px text
        (r4(205.0, 48.0), r4(380.0, 48.0)),  # SmallTitle ("Đã đạt kết thúc") size, 46 px text
        (r4(234.5, -157.0), r4(310.0, -157.0)),  # heading lines either side of SmallTitle move out with it
        (r4(-234.5, -157.0), r4(-310.0, -157.0)),
    ])
    edits.update(asm.il_edits("ChapterEndPanel", "CreateButton", [(r4(420.0, 110.0), r4(760.0, 110.0))]))
    return edits


def pristine_dll(work: Path, package: Path) -> bytes:
    manifest = next((work / "backup_yoo").glob("DefaultPackage_*.bytes")).read_bytes()
    info = manifest_entry(manifest, BUNDLE)
    path = work / "backup_yoo" / info["file_name"]
    if not path.exists():
        path = package / info["file_name"]
        data = path.read_bytes()
        if zlib.crc32(data) & 0xFFFFFFFF != info["file_crc32"] or len(data) != info["file_size"]:
            raise SystemExit(f"{BUNDLE}: no backup and the game copy is not pristine")
    for obj in UnityPy.load(str(path)).objects:
        if obj.type.name == "TextAsset":
            ta = obj.read()
            if ta.m_Name == "tpgame.dll":
                s = ta.m_Script
                return s.encode("utf-8", "surrogateescape") if isinstance(s, str) else bytes(s)
    raise SystemExit(f"{BUNDLE}: TextAsset tpgame.dll not found")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--package-dir", type=Path)
    ap.add_argument("--model-dir", default="zai_glm-5.4")
    ap.add_argument("--plan", type=Path, default=Path(__file__).resolve().parent.parent / "examples/yincangzhentan_dll_plan.json",
                    help="JSON {literal: [[method, n-th use in method], ...]}: the uses that display the literal")
    ap.add_argument("--wording", type=Path, default=Path(__file__).resolve().parent.parent / "examples/yincangzhentan_wording.json",
                    help="JSON {zh: vi}: reviewed wording applied as is (may keep Chinese glyphs, e.g. character riddles)")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    w = args.work_dir
    package = args.package_dir or w.parent / "Yinmi_Data/StreamingAssets/yoo/DefaultPackage"

    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    src = [r[0] for r in list(csv.reader(open(w / "ui_src/DllStrings.csv", encoding="utf-8")))[1:]]
    vi = [r[0] for r in list(csv.reader(open(w / "csv_vi" / args.model_dir / "DllStrings.csv", encoding="utf-8")))[1:]]
    if len(src) != len(vi):
        raise SystemExit("DllStrings row count differs between source and translation")
    ui = json.loads((w / "ui_strings_vi.json").read_text(encoding="utf-8"))
    tr = {}
    ui = {**ui, **FIXED}
    for zh, v in zip(src, vi):
        if zh in FIXED or len(zh) >= 4 and zh in ui:  # same wording as the prefab label (short words like 关闭 depend on context)
            v = ui[zh]
        if v != zh and not CJK.search(v):
            tr[zh] = glue(zh, v)
    tr.update({k: v for k, v in json.loads(args.wording.read_text(encoding="utf-8")).items()
               if not k.startswith("_")})  # reviewed wording wins, Chinese glyphs allowed

    asm = Assembly(pristine_dll(w, package))
    found: dict[tuple[str, str, int], int] = {}  # (literal, method, n-th use in that method) -> ldstr file offset
    seen: dict[tuple[str, str], int] = {}
    for site, _, text, method, _ in asm.ldstr_sites():
        n = seen.get((text, method), 0)
        seen[(text, method)] = n + 1
        found[(text, method, n)] = site
    sites, missing, stale = {}, [], []
    for zh, uses in plan.items():
        if zh not in tr:
            missing.append(zh)
            continue
        for method, n in uses:
            if (zh, method, n) in found:
                sites[found[(zh, method, n)]] = tr[zh]
            else:
                stale.append(f"{zh!r} in {method}")
    if stale:  # the game was updated and moved code around: re-run the listing and review the plan
        print(f"warning: {len(stale)} planned uses no longer found, e.g. {stale[:3]}")
    # Chapter and section numbers: the game spells them in Chinese numerals (一节, 第十二章) and glues 第/章/节 around
    # them. ToChineseNumber has display callers only (chapter labels, progress line, video chapter caption), so it
    # returns Arabic digits; the section-label builder returns "Tiết N"; the glue at those call sites is reworded.
    for key, (method, nth), text in SITE_FIX:
        hits = [site for (t, m, n), site in found.items() if t == key and m.endswith("::" + method) and n == nth]
        if len(hits) != 1:
            raise SystemExit(f"site fix: {key!r} in {method} not found")
        sites[hits[0]] = text
    # Deduction screens (question and the four floating options): the style helper forces 35/100 em letter spacing,
    # made for square Chinese glyphs, and keeps every line on one row. Vietnamese lines run 3-5x longer and left the
    # screen, so spacing drops to 4 and long lines wrap (box widths and sizes come from the prefab overrides).
    spacing = asm.member_ref("TMP_Text", "set_characterSpacing")
    wrapping = asm.member_ref("TMP_Text", "set_enableWordWrapping")
    raw = asm.il_edits("NewDetectiveMomentQuestionTypewriterSetup", "ApplyStyle", [
        (b"\x22" + struct.pack("<f", 35.0) + b"\x6f" + struct.pack("<I", spacing),
         b"\x22" + struct.pack("<f", 4.0) + b"\x6f" + struct.pack("<I", spacing)),
        (b"\x02\x16\x6f" + struct.pack("<I", wrapping), b"\x02\x17\x6f" + struct.pack("<I", wrapping)),
    ])
    raw.update(name_split_edits(asm))
    raw.update(game_clear_edits(asm))
    out = asm.patch(sites, {("StaticExtendMethod", "ToChineseNumber"): "",
                            ("ChapterLineVirtualRenderer", "FormatSectionLabel"): "Tiết "}, raw, name_split_bodies(asm))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(out)
    print(f"tpgame.dll: {len(sites)} sites of {len(plan) - len(missing)} literals translated"
          + (f"; {len(missing)} literals without a usable translation" if missing else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
