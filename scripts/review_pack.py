#!/usr/bin/env python3
"""Pack one translated chapter into a single Markdown file for an independent reviewer (e.g. Gemini web).

The file starts with the instructions, then the address table (glossary `relationships`), the chapter bible, and
every scene in story order as a table: id, speaker -> listener, source, reference, Vietnamese. The reviewer answers
with JSON in the same shape story_translate.py --review reads:

    {"<scene>": [{"id": 7, "type": "PRONOUN", "note": "...", "speaker": "...", "vi": "full corrected line"}]}

Reviewer notes are evidence, not instructions: check each one against the scene before applying it.

  python3 scripts/review_pack.py --result <out>/result_1.json --bible <out>/bible_1.md \
      --glossary examples/<game>_glossary.yaml --game "The Serena Villa Files" --source-lang ko --out review_1.md \
      [--max-chars 180000]   # split into review_1.part1.md, part2... when the chapter is larger
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

LANG = {"ko": "tiếng Hàn", "zh": "tiếng Trung", "ja": "tiếng Nhật"}
NAME_RULE = "Tên giữ romaja như bản tiếng Anh (Jihyuk, Hyeji…); không phiên Hán-Việt."
NAME_RULE_JA = "Tên người Nhật giữ romaji theo glossary, họ đứng trước (Sato Yui…); không phiên Hán-Việt, không để hậu tố -san/-kun/-chan."


def brief(game: str, lang: str, part: str) -> str:
    return f"""# Soát bản dịch phụ đề {lang} → tiếng Việt — {game}{part}

Bạn là biên tập viên độc lập. Đọc HẾT các cảnh bên dưới (không đọc lướt, không lấy mẫu) và chỉ ra LỖI THẬT của bản dịch tiếng Việt.

## Cột trong bảng
`id` số câu trong cảnh · `nói → nghe` là PHỎNG ĐOÁN của người dịch, có thể sai · `gốc` là câu {lang} (CHUẨN) · `EN` là bản tiếng Anh chính thức, chỉ để đối chiếu nghĩa · `vi` là bản dịch cần soát.

## Quyết định đã chốt (KHÔNG báo là lỗi)
- Xưng hô theo bảng XƯNG HÔ bên dưới, kể cả các mốc đổi theo cảnh. Chỉ báo lỗi khi bản dịch trái bảng, hoặc khi bản gốc cho thấy rõ người nói/người nghe khác với cột `nói → nghe`.
- {NAME_RULE_JA if lang == LANG["ja"] else NAME_RULE}
- Không dùng "bạn" làm đại từ. Một câu bị cắt giữa chừng sang câu sau là bình thường.

## Chỉ báo các loại lỗi sau
- MEANING: sai nghĩa, thiếu hoặc thừa ý, dịch từng chữ thành vô nghĩa, sai phủ định, sai chủ ngữ.
- PRONOUN: xưng hô sai quan hệ, giới tính hoặc mốc; không nhất quán trong một cuộc nói chuyện.
- SPEAKER: câu rõ ràng là của người khác (căn cứ vào bản gốc: kính ngữ/반말, 오빠/언니/형/누나, ngữ cảnh).
- TERM: tên riêng hoặc thuật ngữ trái glossary hoặc không thống nhất.
- FLOW: câu làm gãy mạch cảnh (câu trả lời không khớp câu hỏi vì một bên dịch sai).
KHÔNG báo sở thích diễn đạt, dấu câu hay độ dài. Ưu tiên chính xác hơn số lượng: mỗi ghi chú sẽ được kiểm tra và sửa.

## Cách trả lời
Chỉ trả về MỘT khối JSON, không viết gì khác:
```json
{{"<tên cảnh>": [{{"id": 7, "type": "PRONOUN", "note": "lý do ngắn bằng tiếng Việt", "speaker": "người nói đúng", "vi": "bản sửa đầy đủ của riêng câu đó"}}]}}
```
`vi` chỉ dịch câu gốc của chính id đó (giữ cách cắt câu, không kéo chữ từ câu bên cạnh), giữ nguyên mọi thẻ `<...>`. Khi sửa xưng hô, kiểm tra các câu cùng cuộc nói chuyện và sửa luôn nếu cùng lỗi. Không có lỗi thì trả `{{}}`.
"""


def cell(text: str) -> str:
    return re.sub(r"\s*\n\s*", " / ", str(text or "")).replace("|", "\\|")


def scene_block(scene: dict) -> str:
    rows = ["| id | nói → nghe | gốc | EN | vi |", "|---|---|---|---|---|"]
    for i, r in enumerate(scene["rows"], 1):
        rows.append(f"| {i} | {cell(r.get('speaker'))} → {cell(r.get('to'))} | {cell(r['zh'])} | {cell(r.get('en'))} | {cell(r['vi'])} |")
    return f"### {scene['name']}\nDiễn biến: {' → '.join(scene.get('bridge') or [])}\n\n" + "\n".join(rows) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--result", type=Path, required=True)
    ap.add_argument("--bible", type=Path, required=True)
    ap.add_argument("--glossary", type=Path, required=True)
    ap.add_argument("--game", required=True)
    ap.add_argument("--source-lang", default="ko", choices=LANG)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--max-chars", type=int, default=180_000)
    args = ap.parse_args()

    result = json.loads(args.result.read_text(encoding="utf-8"))
    glossary = args.glossary.read_text(encoding="utf-8")
    m = re.search(r"^relationships:.*", glossary, re.S | re.M)
    context = ("## XƯNG HÔ (glossary, chuẩn)\n```yaml\n" + (m.group(0) if m else "") + "\n```\n\n"
               "## SỔ TAY CỐT TRUYỆN CHƯƠNG\n" + args.bible.read_text(encoding="utf-8") + "\n\n## CÁC CẢNH (theo thứ tự cốt truyện)\n")
    blocks = [scene_block(s) for s in result["scenes"] if s["rows"]]
    parts, cur = [], []
    budget = args.max_chars - len(brief(args.game, LANG[args.source_lang], "")) - len(context)
    for b in blocks:
        if cur and sum(map(len, cur)) + len(b) > budget:
            parts.append(cur)
            cur = []
        cur.append(b)
    parts.append(cur)
    for n, blk in enumerate(parts, 1):
        tag = f" (phần {n}/{len(parts)})" if len(parts) > 1 else ""
        path = args.out if len(parts) == 1 else args.out.with_suffix(f".part{n}.md")
        path.write_text(brief(args.game, LANG[args.source_lang], tag) + "\n" + context + "\n".join(blk), encoding="utf-8")
        print(f"{path}: {len(blk)} scenes, {sum(map(len, blk))} chars")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
