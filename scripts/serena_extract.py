#!/usr/bin/env python3
"""Export The Serena Villa Files subtitles into the layout story_translate.py reads.

The game keeps its text in SQLite tables it downloads to LocalLow (MDB): SceneSubtitle.db holds every subtitle
(ShowTime/HideTime in seconds, one column per language), String.db holds UI and choice text, and Select.db maps a
choice to its String key. The story graph (which scene leads to which, where the choices are) is the Chapter0N JSON
TextAssets from sharedassets1.assets.

Output, in the work folder:
  extracted_srt/<chapter>/Mov_<scene>.srt      source language (default Korean)
  extracted_srt_<ref>/<chapter>/Mov_<scene>.srt reference language (default English), same cue numbers
  extracted_csv/StoryLine.csv, ChooseText.csv  the story graph in the columns load_storyline() reads

Scene keys get a "Mov_" prefix so story_translate.py's ordering code works unchanged.

  python3 scripts/serena_extract.py --mdb <backup of MDB folder> --chapter-json <dir with Chapter01..06> \
      --out <work folder> --chapters 1 2
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from pathlib import Path

LANG_COLUMNS = {"ko": "ScriptKR", "en": "ScriptEN", "zh": "ScriptCNS"}


def srt_time(sec: float) -> str:
    ms = round(sec * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_srt(path: Path, cues: list[tuple[float, float, str]]) -> None:
    blocks = [f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{text.strip()}" for i, (a, b, text) in enumerate(cues, 1)]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def load_graph(chapter_json: Path, chapter: str) -> list[dict]:
    path = chapter_json / f"Chapter{int(chapter):02}.bin"
    return json.loads(path.read_text(encoding="utf-8-sig"))["Node"]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mdb", type=Path, required=True, help="folder holding SceneSubtitle.db, String.db, Select.db")
    ap.add_argument("--chapter-json", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--chapters", nargs="+", required=True)
    ap.add_argument("--source", default="ko", choices=LANG_COLUMNS)
    ap.add_argument("--ref", default="en", choices=LANG_COLUMNS)
    args = ap.parse_args()

    sub = sqlite3.connect(f"file:{args.mdb / 'SceneSubtitle.db'}?mode=ro", uri=True)
    strings = sqlite3.connect(f"file:{args.mdb / 'String.db'}?mode=ro", uri=True)
    select = sqlite3.connect(f"file:{args.mdb / 'Select.db'}?mode=ro", uri=True)
    src_col, ref_col = LANG_COLUMNS[args.source], LANG_COLUMNS[args.ref]

    def string(key: str) -> tuple[str, str]:
        row = strings.execute(f"select {src_col}, {ref_col} from String where StringUnique=?", (key,)).fetchone()
        return row or ("", "")

    story, choose = [], []
    total = 0
    for chapter in args.chapters:
        nodes = load_graph(args.chapter_json, chapter)
        by_stage = {n["StageIndex"]: n for n in nodes}
        for n in nodes:
            scene = n["SceneName"]
            rows = sub.execute(f"select ShowTime, HideTime, {src_col}, {ref_col} from SceneSubtitle where SceneName=?",
                               (scene,)).fetchall()
            rows.sort(key=lambda r: float(r[0]))
            if rows:
                key = f"Mov_{scene}"
                write_srt(args.out / "extracted_srt" / chapter / f"{key}.srt",
                          [(float(a), float(b), s or "") for a, b, s, _ in rows])
                write_srt(args.out / f"extracted_srt_{args.ref}" / chapter / f"{key}.srt",
                          [(float(a), float(b), r or "") for a, b, _, r in rows])
                total += len(rows)
            nxt = [f"Mov_{by_stage[i]['SceneName']}" for i in n["NextStageIndex"] if i in by_stage]
            choose_id = ""
            if n["Choices"]:
                choose_id = str(n["StageIndex"])
                options = []
                for c in n["Choices"]:
                    sel = select.execute('select SelectString from "Select" where SelectUnique=?',
                                         (str(c["NextStageIndex"]),)).fetchone()
                    if sel:
                        s, r = string(sel[0])
                        options.append(f"{s} ({r})")
                choose.append({"KEY": choose_id, "Qustion": "Lựa chọn của người chơi", "CN": " / ".join(options)})
            story.append({"KEY": f"Mov_{scene}", "LoadMov": ";".join(nxt), "VideoName": f"cảnh {scene}",
                          "Choose_ID": choose_id})
        known = {n["SceneName"] for n in nodes}
        # side scenes with subtitles that no graph node names; story_translate.py appends them after the graph
        for (scene,) in sub.execute("select distinct SceneName from SceneSubtitle where SceneName like ? escape '!'",
                                    (f"{chapter}!_%",)).fetchall():
            if scene in known:
                continue
            rows = sorted(sub.execute(f"select ShowTime, HideTime, {src_col}, {ref_col} from SceneSubtitle where SceneName=?",
                                      (scene,)).fetchall(), key=lambda r: float(r[0]))
            key = f"Mov_{scene}"
            write_srt(args.out / "extracted_srt" / chapter / f"{key}.srt", [(float(a), float(b), s or "") for a, b, s, _ in rows])
            write_srt(args.out / f"extracted_srt_{args.ref}" / chapter / f"{key}.srt",
                      [(float(a), float(b), r or "") for a, b, _, r in rows])
            total += len(rows)

    csv_dir = args.out / "extracted_csv"
    csv_dir.mkdir(parents=True, exist_ok=True)
    for name, rows, cols in (("StoryLine.csv", story, ["KEY", "LoadMov", "VideoName", "Choose_ID"]),
                             ("ChooseText.csv", choose, ["KEY", "Qustion", "CN"])):
        with open(csv_dir / name, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    print(f"chapters {args.chapters}: {len(story)} nodes, {len(choose)} choices, {total} cues")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
