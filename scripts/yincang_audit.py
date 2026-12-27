#!/usr/bin/env python3
"""Count Chinese characters left in the Vietnamese subtitles and data tables.

A translated table cell still containing CJK is listed with its source text, so the row can be sent back
through `csv_translate.py --redo`. Columns that are not translated (ids, file names) are skipped by only
checking cells whose source cell was translated, i.e. the columns named in csv_translate.SPECS.
Exit code 1 when anything is left.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from csv_translate import SPECS  # noqa: E402

CJK = re.compile(r"[㐀-鿿豈-﫿]")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--model-slug", default="zai_glm-5.4")
    ap.add_argument("--json", type=Path, help="write the per-row findings here")
    args = ap.parse_args()
    W = args.work_dir
    found: dict[str, list] = {}

    srt_dir = W / "pilot_v2" / args.model_slug / "srt"
    n_srt = n_lines = 0
    for f in sorted(srt_dir.glob("*.srt")):
        n_srt += 1
        for line in f.read_text(encoding="utf-8").splitlines():
            if line and not line[0].isdigit():
                n_lines += 1
                if CJK.search(line):
                    found.setdefault("srt", []).append([f.name, line])
    print(f"subtitles: {n_srt} files, {n_lines} text lines, {len(found.get('srt', []))} with CJK")

    csv_dir = W / "csv_vi" / args.model_slug
    for table, spec in SPECS.items():
        out = csv_dir / f"{table}.csv"
        if not out.exists():
            print(f"{table}: not translated yet")
            continue
        rows = list(csv.reader(out.open(encoding="utf-8-sig", newline="")))
        header = rows[0]
        cols = [header.index(c) for c in spec["columns"] if c in header]
        cells = bad = 0
        for n, r in enumerate(rows[1:], 1):
            for i in cols:
                if i < len(r) and r[i].strip():
                    cells += 1
                    if CJK.search(r[i]):
                        bad += 1
                        found.setdefault(table, []).append([f"r{n}", header[i], r[i][:120]])
        print(f"{table}: {cells} cells, {bad} with CJK")

    total = sum(len(v) for v in found.values())
    print(f"TOTAL with CJK: {total}")
    if args.json:
        args.json.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if total else 0


if __name__ == "__main__":
    raise SystemExit(main())
