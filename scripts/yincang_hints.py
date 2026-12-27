#!/usr/bin/env python3
"""Mini-game hint texts of 隐藏真探 (MiniGameHintDatabase in assets_tpgame__resources_minigamehints.bundle).

  extract  write <work-dir>/ui_src/HintStrings.csv (zh, ctx) from the pristine bundle. Placeholders the game fills
           at runtime ({目标字}, {词组1}, ...) are swapped for ASCII names so the translator keeps them and its
           leaked-Chinese check does not trip on them.
  map      write <work-dir>/hint_strings_vi.json {original zh: vi} from the translated table (placeholders restored),
           with examples/yincangzhentan_wording.json taking precedence; yincang_patch_all.sh merges it into the
           prefab string map (the hint texts sit in fields named "Text").

Usage:
  uv run --no-project --with UnityPy python3 scripts/yincang_hints.py extract --work-dir <game>/_yincang_i18n
  python3 scripts/yincang_hints.py map --work-dir <game>/_yincang_i18n
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path

BUNDLE = "assets_tpgame__resources_minigamehints.bundle"
CJK = re.compile(r"[㐀-鿿]")
PLACEHOLDERS = {
    "{目标字}": "{TARGET_CHAR}", "{内容1}": "{GLYPH_1}", "{内容2}": "{GLYPH_2}", "{词组1}": "{WORD_1}",
    "{词组2}": "{WORD_2}", "{词组}": "{WORD}", "{目标位置}": "{TARGET_PLACE}", "{字1}": "{CHAR_1}", "{字2}": "{CHAR_2}",
    "{组织名称}": "{ORGANIZATION}", "{职能名称}": "{FUNCTION}", "{完整方向序列}": "{DIRECTIONS}",
    "{未对齐环}": "{RING}", "{题目序号}": "{RIDDLE_NO}", "{正确字}": "{ANSWER_CHAR}",
}


def to_ascii(text: str) -> str:
    for zh, name in PLACEHOLDERS.items():
        text = text.replace(zh, name)
    return text


def from_ascii(text: str) -> str:
    for zh, name in PLACEHOLDERS.items():
        text = text.replace(name, zh)
    return text


def extract(work: Path) -> None:
    import UnityPy

    from yooasset_repack import manifest_entry

    manifest = next((work / "backup_yoo").glob("DefaultPackage_*.bytes")).read_bytes()
    name = manifest_entry(manifest, BUNDLE)["file_name"]
    path = work / "backup_yoo" / name
    if not path.exists():
        path = work.parent / "Yinmi_Data/StreamingAssets/yoo/DefaultPackage" / name
    rows: dict[str, str] = {}
    for obj in UnityPy.load(str(path)).objects:
        if obj.type.name != "MonoBehaviour":
            continue
        tree = obj.read_typetree()
        if tree.get("m_Name") != "MiniGameHintDatabase":
            continue
        used: dict[int, list[str]] = {}  # TextId -> "MiniGame: rule name" of the rules that show it
        for profile in tree["Profiles"]:
            for rule in profile["Rules"]:
                for action in rule["Actions"]:
                    used.setdefault(action["TextId"], []).append(f"{profile['MiniGameId']}: {rule['DisplayName']}")
        for item in tree["TextContents"]:
            if CJK.search(item["Text"]):
                where = "; ".join(sorted(set(used.get(item["TextId"], []))))[:200] or "?"
                rows.setdefault(item["Text"], f"gợi ý ngắn hiện khi ({where})")
        for item in tree["InteractiveHints"]:
            if CJK.search(item["Text"]):
                rows.setdefault(item["Text"], f"gợi ý khi bấm nút gợi ý, mini-game {item['MiniGameId']} giai đoạn {item['PhaseId']}")
    out = work / "ui_src/HintStrings.csv"
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["zh", "ctx"])
        for zh, ctx in rows.items():
            w.writerow([to_ascii(zh), ctx])
    print(f"{len(rows)} hint texts -> {out}")


def build_map(work: Path, model_dir: str, wording: Path) -> None:
    src = [r["zh"] for r in csv.DictReader(open(work / "ui_src/HintStrings.csv", encoding="utf-8"))]
    vi = [r["zh"] for r in csv.DictReader(open(work / "csv_vi" / model_dir / "HintStrings.csv", encoding="utf-8"))]
    if len(src) != len(vi):
        raise SystemExit("HintStrings row count mismatch")
    reviewed = {k: v for k, v in json.loads(wording.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    m = {}
    for a, b in zip(src, vi):
        zh = from_ascii(a)
        if zh in reviewed:
            m[zh] = reviewed[zh]
        elif b != a and not CJK.search(b):
            m[zh] = from_ascii(b)
    left = [from_ascii(a) for a in src if from_ascii(a) not in m]
    (work / "hint_strings_vi.json").write_text(json.dumps(m, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"hint map: {len(m)} of {len(src)} texts" + (f"; untranslated: {left[:3]}" if left else ""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["extract", "map"])
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--model-dir", default="zai_glm-5.4")
    ap.add_argument("--wording", type=Path,
                    default=Path(__file__).resolve().parent.parent / "examples/yincangzhentan_wording.json")
    args = ap.parse_args()
    if args.command == "extract":
        extract(args.work_dir)
    else:
        build_map(args.work_dir, args.model_dir, args.wording)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
