#!/usr/bin/env python3
"""Patch Vietnamese into The Serena Villa Files' MDB, in the Bahasa Indonesia slot, keeping English untouched.

Every run rebuilds SceneSubtitle.db and String.db from the pristine backup, so a patch never stacks on an older one:
  1. ScriptID := ScriptEN for every row (anything not yet translated shows in English, never Indonesian);
  2. subtitles: each final/<Mov_scene>.json from story_translate.py replaces that scene's ScriptID, cue by cue,
     in the same ShowTime order serena_extract.py used; a scene whose Korean does not match cue for cue is skipped;
  3. strings: a JSON {"<StringUnique>": "vi"} for choices and UI;
  4. the language picker's "BAHASA INDONESIA" (String 1705) becomes "TIẾNG VIỆT".
Run only while the game is closed.

  python3 scripts/serena_patch.py --pristine <backup_mdb_pristine> --mdb "<LocalLow>/Storytaco/The Serena Villa Files/MDB" \
      --final <draft>/claude-opus-5-5/final [--final ...] [--strings strings_vi.json]
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from pathlib import Path

COL = "ScriptID"
LANG_NAME_KEY, LANG_NAME = "1705", "TIẾNG VIỆT"


def norm(text: str) -> str:
    return " ".join(str(text or "").split())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pristine", type=Path, required=True)
    ap.add_argument("--mdb", type=Path, required=True)
    ap.add_argument("--final", type=Path, action="append", default=[])
    ap.add_argument("--strings", type=Path)
    args = ap.parse_args()

    for name in ("SceneSubtitle.db", "String.db"):
        shutil.copy2(args.pristine / name, args.mdb / name)

    sub = sqlite3.connect(args.mdb / "SceneSubtitle.db")
    sub.execute(f"update SceneSubtitle set {COL}=ScriptEN")
    scenes = cues = 0
    skipped = []
    for final in args.final:
        for path in sorted(final.glob("Mov_*.json")):
            scene = path.stem.removeprefix("Mov_")
            rows = json.loads(path.read_text(encoding="utf-8"))
            db = sub.execute("select rowid, ShowTime, ScriptKR from SceneSubtitle where SceneName=?", (scene,)).fetchall()
            db.sort(key=lambda r: float(r[1]))
            if len(db) != len(rows) or any(norm(d[2]) != norm(r["zh"]) for d, r in zip(db, rows)):
                skipped.append(scene)
                continue
            for d, r in zip(db, rows):
                if str(r.get("vi") or "").strip():
                    sub.execute(f"update SceneSubtitle set {COL}=? where rowid=?", (r["vi"], d[0]))
                    cues += 1
            scenes += 1
    sub.commit()

    st = sqlite3.connect(args.mdb / "String.db")
    st.execute(f"update String set {COL}=ScriptEN")
    strings = json.loads(args.strings.read_text(encoding="utf-8")) if args.strings else {}
    n = sum(st.execute(f"update String set {COL}=? where StringUnique=?", (v, k)).rowcount for k, v in strings.items() if v)
    cols = [r[1] for r in st.execute("pragma table_info(String)") if r[1].startswith("Script")]
    st.execute(f"update String set {', '.join(f'{c}=?' for c in cols)} where StringUnique=?", [LANG_NAME] * len(cols) + [LANG_NAME_KEY])
    st.commit()

    print(f"subtitles: {scenes} scenes, {cues} cues; strings: {n}/{len(strings)}; skipped (Korean mismatch): {skipped or 'none'}")
    return 1 if skipped else 0


if __name__ == "__main__":
    raise SystemExit(main())
