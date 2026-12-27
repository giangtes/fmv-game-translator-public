#!/usr/bin/env python3
"""Translate The Serena Villa Files' String.db (UI, chapter titles, achievements, credits, choice buttons) with Claude.

Korean is the source, English the reference. Strings go out in batches with the glossary and, when given, the chapter
bibles; placeholders such as {0}, \\n and <tags> must come back unchanged, which the script checks. The output JSON
{"<StringUnique>": "vi"} is what serena_patch.py --strings reads. An existing output file is resumed: keys already
there are kept, so a reviewed string is never retranslated.

  python3 scripts/serena_strings.py --mdb <backup_mdb_pristine> --glossary examples/serena_villa_glossary.yaml \
      --bible <draft>/bible_1.md [--bible ...] --out <work>/strings_vi.json [--model claude-opus-5-5]
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

TOKEN = re.compile(r"\{\d+\}|<[^>]+>|\\n|\n|%[sd]")
HANGUL = re.compile(r"[가-힣]")

PROMPT = """Bạn là người Việt hoá game FMV tình cảm Hàn Quốc hiện đại "The Serena Villa Files".
Dịch các CHUỖI sau sang tiếng Việt. "ko" là nguồn chuẩn, "en" chỉ để đối chiếu nghĩa, "key" cho biết nhóm chuỗi (khóa gần nhau thuộc cùng một màn hình).

Quy tắc:
- Chuỗi giao diện (menu, cài đặt, nút, thông báo): ngắn gọn, đúng thuật ngữ game tiếng Việt thông dụng (Tiếp tục, Cài đặt, Thoát, Âm lượng, Phụ đề...).
- Nút lựa chọn trong truyện: người chọn là nhân vật chính Joo Jihyuk (nam); ngắn như một nút bấm; nếu là câu Jihyuk nói ra thì dùng đúng xưng hô trong bảng relationships và sổ tay cốt truyện.
- Tên chương, tên thành tựu, mô tả: tự nhiên, giữ ý chơi chữ nếu có.
- Tên riêng giữ romaja như bản tiếng Anh (Jihyuk, Hyeji, Yeonwoo, Gyeoul, Woohyun, Sohan, Eunbi...). Chữ Latin vốn có trong bản gốc (tên công ty, chữ trang trí như CAST, STAFF, START) thì giữ nguyên nếu không có nghĩa cần dịch.
- Giữ NGUYÊN mọi placeholder và thẻ: {0}, {1}, \\n, xuống dòng, <...>, %s, %d.
- Không dùng "bạn" làm đại từ cho nhân vật; trong câu nhắn người chơi ở giao diện thì được bỏ chủ ngữ.
- Không để sót chữ Hàn.
Chỉ trả về MỘT đối tượng JSON {"<key>": "<tiếng Việt>"} đủ mọi key, không viết gì khác.
"""


def call(model: str, prompt: str, timeout: int) -> str:
    out = subprocess.run(["claude", "-p", "--model", model, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
                          "--disable-slash-commands", "--no-session-persistence"],
                         input=prompt, capture_output=True, text=True, timeout=timeout, cwd="/tmp")
    if out.returncode:
        raise RuntimeError(f"{model} failed: {out.stderr[-500:]}")
    return out.stdout


def check(src: dict, vi: str) -> str | None:
    if not vi.strip() and (src["ko"] or src["en"]).strip():
        return "empty"
    if HANGUL.search(vi):
        return "hangul left"
    if sorted(TOKEN.findall(src["ko"] or src["en"])) != sorted(TOKEN.findall(vi)):
        return f"tokens {TOKEN.findall(src['ko'] or src['en'])} -> {TOKEN.findall(vi)}"
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mdb", type=Path, required=True)
    ap.add_argument("--glossary", type=Path, required=True)
    ap.add_argument("--bible", type=Path, action="append", default=[])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--batch", type=int, default=150)
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()

    db = sqlite3.connect(f"file:{args.mdb / 'String.db'}?mode=ro", uri=True)
    rows = {k: {"ko": kr or "", "en": en or ""} for k, kr, en in db.execute("select StringUnique, ScriptKR, ScriptEN from String")}
    done = json.loads(args.out.read_text(encoding="utf-8")) if args.out.exists() else {}
    todo = [k for k in sorted(rows, key=lambda k: (len(k), k)) if k not in done and (rows[k]["ko"] or rows[k]["en"]).strip()
            and k != "1705"]
    context = "## Glossary\n" + args.glossary.read_text(encoding="utf-8")
    for b in args.bible:
        context += f"\n\n## {b.name}\n" + b.read_text(encoding="utf-8")
    print(f"{len(rows)} strings, {len(done)} already translated, {len(todo)} to do", flush=True)
    bad = {}
    for i in range(0, len(todo), args.batch):
        keys = todo[i:i + args.batch]
        items = json.dumps({k: rows[k] for k in keys}, ensure_ascii=False, indent=0)
        for attempt in (1, 2):
            raw = call(args.model, f"{PROMPT}\n{context}\n\n## Các chuỗi\n{items}", args.timeout)
            m = re.search(r"\{.*\}", raw, re.S)
            try:
                got = json.loads(m.group(0)) if m else {}
                break
            except json.JSONDecodeError:
                got = {}
        for k in keys:
            vi = str(got.get(k, ""))
            problem = check(rows[k], vi)
            if problem:
                bad[k] = {**rows[k], "vi": vi, "problem": problem}
            else:
                done[k] = vi
        args.out.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"batch {i // args.batch + 1}: {len(keys)} strings, total {len(done)}, problems {len(bad)}", flush=True)
    if bad:
        args.out.with_suffix(".problems.json").write_text(json.dumps(bad, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{len(bad)} strings need a look: {args.out.with_suffix('.problems.json')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
