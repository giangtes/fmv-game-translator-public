#!/usr/bin/env python3
"""Check translated lines against their speaker labels and the glossary's forms of address.

story_translate.py asks the model for the speaker and listener of every line ("speaker", "to" in final/<scene>.json).
Those labels are the evidence a reviewer can check quickly, and with the glossary's `relationships` table they decide
the forms of address mechanically. This reports four things:

  missing pair  speaker -> listener pairs with several lines but no row in `relationships`: the model had nothing to
                go by and guessed (fill the table, then retranslate those lines)
  address       a line uses a pronoun the relationship row for its pair does not list (Tào -> Cố allows chú/cháu/ta,
                so "Sao cô biết?" is flagged)
  label         a name one or two letters off a cast name (a misspelt label; speaker == listener is a monologue)
  (benchmark)   with --wording: how many cues the reviewed wording changed are among the flags

Matching is lenient on purpose: every row whose names match the pair (all stages of a relationship) adds its terms,
so only pronouns no stage allows are flagged. Third-person forms (cô ấy, anh ta), compounds (cô dâu, chú ý) and titles
before a name (cô Lãnh) are ignored.

  uv run --no-project --with pyyaml python3 scripts/speaker_check.py --final <out>/final --glossary examples/<game>_glossary.yaml \
      [--srt-dir <reviewed srt>] [--review-out review.json] [--wording examples/<game>_subtitle_wording.json]

--srt-dir checks reviewed subtitles (same cue numbers) instead of the raw translation in the JSON.
--review-out writes the address flags as {scene: [{id, note}]} for story_translate.py --review.
"""
from __future__ import annotations

import argparse
import collections
import difflib
import json
import re
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vi_address_lint import TAG, WORD, cues  # noqa: E402

# pronouns that decide a pair's register; "ông", "thầy", "ta", "mình", "con" are left out because Vietnamese also uses them
# bare for a third person or for "we", which a word check cannot tell apart
PRONOUNS = {"tôi", "tớ", "anh", "em", "cô", "cậu", "chú", "cháu", "bác", "chị", "mày", "tao", "ngươi", "huynh", "muội", "tỷ"}
# a pronoun followed by one of these is third person or part of a compound word
THIRD = {"ấy", "ta", "kia", "này", "nọ", "của"}
COMPOUND_NEXT = {
    "chú": {"ý", "thích", "trọng", "tâm", "giải", "rể", "thuật", "ngữ", "ruột"},
    "cháu": {"chắt", "gái", "trai", "nội", "ngoại", "ruột"},
    "huynh": {"đệ", "trưởng"},
    "chị": {"em", "gái", "dâu", "ruột", "họ", "cả", "hai", "ba"},
    "cậu": {"ruột", "bé", "chủ", "ấm"},
    "cô": {"nương", "gái", "giáo", "bé", "dâu", "độc", "đơn", "lập", "hồn", "nhi", "quạnh", "tịch", "đọng", "đặc",
           "hành", "phụ", "mẫu", "ruột", "chiêu"},
    "anh": {"em", "chị", "trai", "hùng", "linh", "tuấn", "minh", "dũng", "hào", "kiệt", "quốc", "rể", "họ", "ruột",
            "cả", "hai", "ba"},
    "em": {"gái", "trai", "út", "ruột", "họ", "bé", "rể", "dâu"},
    "con": {"người", "đường", "dao", "đường", "số", "trai", "gái", "cái", "mắt", "tim", "chó", "mèo", "ngựa", "đó",
            "đâu", "tàu", "thuyền", "đê", "sông", "chữ", "bài", "bạc", "tin", "ốc", "rối", "nợ", "nuôi", "cháu"},
    "ông": {"trời", "bà", "nội", "ngoại", "chủ", "lão"},
    "bà": {"con", "nội", "ngoại", "chủ", "lão"},
    "mình": {"mẩy"},
    "ta": {"thán"},
}
COMPOUND_PREV = {"chú": {"ghi", "bùa", "thần"}, "cậu": {"các"}, "bác": {"đại", "pháo"}, "cháu": {"con"}, "em": {"anh", "chị"}, "anh": {"tinh", "anh"},
                 "ta": {"chúng", "bọn"}, "mình": {"chúng", "bọn"}, "con": {"vợ", "các"}, "tôi": {"chúng", "bọn"},
                 "ông": {"các"}, "bà": {"đàn", "các", "ông"}, "cô": {"các"}, "chị": {"các"}}
SPLIT_NAME = re.compile(r"\s*(?:\(|—|↔|→|;|,| - )")


def pronouns(line: str) -> set[str]:
    """Pronouns a line uses for its speaker or listener."""
    words = WORD.findall(TAG.sub("", line))
    found = set()
    for i, word in enumerate(words):
        low = word.lower()
        if low not in PRONOUNS:
            continue
        nxt = words[i + 1] if i + 1 < len(words) else ""
        prev = words[i - 1].lower() if i else ""
        if nxt.lower() in THIRD | COMPOUND_NEXT.get(low, set()) or prev in COMPOUND_PREV.get(low, ()):
            continue
        if nxt[:1].isupper() and low != "tôi":  # title before a name: someone else is named
            continue
        if low != "tôi" and nxt.lower() in PRONOUNS:  # "cậu tôi" = my uncle: a kinship noun, not an address
            continue
        found.add(low)
    return found


def head_name(text: str) -> str:
    return SPLIT_NAME.split(str(text or ""), 1)[0].strip()


def load_relationships(glossary: dict) -> dict[tuple[str, str], set[str]]:
    """(speaker, listener) -> pronouns any matching row allows; 'A ↔ B' rows with to 'nhau' count both ways."""
    out: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    for row in glossary.get("relationships") or []:
        src, dst = str(row.get("from", "")), str(row.get("to", ""))
        allowed = {w.lower() for w in WORD.findall(f"{row.get('vi_self', '')} {row.get('vi_other', '')}")} & PRONOUNS
        if dst.strip() == "nhau" and "↔" in src:
            a, b = (head_name(x) for x in src.split("↔", 1))
            out[(a, b)] |= allowed
            out[(b, a)] |= allowed
        else:
            out[(head_name(src), head_name(dst))] |= allowed
    return out


def cast_names(glossary: dict) -> set[str]:
    names = set()
    for c in glossary.get("characters") or []:
        for part in str(c.get("vi", "")).split("/"):
            name = head_name(part)
            if name:
                names.add(name)
    return names


def check(final_dir: Path, glossary: dict, srt_dir: Path | None):
    rel = load_relationships(glossary)
    cast = cast_names(glossary)
    pair_lines: collections.Counter = collections.Counter()
    typos: collections.Counter = collections.Counter()
    flags = []  # (scene, id, kind, note, line)
    for path in sorted(final_dir.glob("*.json")):
        rows = json.loads(path.read_text(encoding="utf-8"))
        reviewed = {}
        if srt_dir and (srt_dir / f"{path.stem}.srt").exists():
            reviewed = {n: text for n, _, text in cues(srt_dir / f"{path.stem}.srt")}
        for i, row in enumerate(rows, 1):
            spk, to = head_name(row.get("speaker")), head_name(row.get("to"))
            line = reviewed.get(i, row.get("vi", ""))
            if not spk or spk == "?" or not to or to == "?":
                continue
            if spk == to:  # inner monologue
                continue
            fixed = []
            for name in (spk, to):
                if name not in cast:
                    near = difflib.get_close_matches(name, cast, n=1, cutoff=0.85)
                    if near and near[0] != name and not name.endswith(near[0]):
                        typos[(name, near[0])] += 1
                        name = near[0]  # check the line as the label surely meant
                fixed.append(name)
            spk, to = fixed
            allowed = rel.get((spk, to))
            if allowed is None:
                pair_lines[(spk, to)] += 1
                continue
            bad = pronouns(line) - allowed
            if bad:
                flags.append((path.stem, i, "address",
                              f"{spk} → {to}: '{', '.join(sorted(bad))}' không có trong bảng quan hệ ({', '.join(sorted(allowed))})",
                              line))
    return flags, pair_lines, typos


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--final", type=Path, required=True, help="story_translate.py output final/ directory")
    ap.add_argument("--glossary", type=Path, required=True)
    ap.add_argument("--srt-dir", type=Path, help="reviewed subtitles to check instead of the JSON translation")
    ap.add_argument("--min-lines", type=int, default=3, help="report a missing pair from this many lines (default 3)")
    ap.add_argument("--review-out", type=Path, help="write flags as {scene: [{id, note}]} for story_translate --review")
    ap.add_argument("--wording", type=Path, help="reviewed wording file: count how many of its fixes are flagged")
    args = ap.parse_args()

    glossary = yaml.safe_load(args.glossary.read_text(encoding="utf-8"))
    flags, pair_lines, typos = check(args.final, glossary, args.srt_dir)
    missing = [(p, n) for p, n in pair_lines.most_common() if n >= args.min_lines]
    if missing:
        print("## missing pair (no row in relationships)")
        for (spk, to), n in missing:
            print(f"  {n:4d}  {spk} → {to}")
    if typos:
        print("## label (name one or two letters off a cast name)")
        for (name, near), n in typos.most_common():
            print(f"  {n:4d}  '{name}' (≈ '{near}')")
    if flags:
        print("## address")
        for scene, i, _, note, line in flags:
            print(f"  {scene}:{i}  {note}  |  {line}")
    print(f"speaker check: {len(flags)} address flags, {len(missing)} missing pairs, {len(typos)} misspelt names",
          file=sys.stderr)

    if args.review_out:
        review: dict[str, list] = collections.defaultdict(list)
        for scene, i, kind, note, _ in flags:
            review[scene].append({"id": i, "note": note})
        args.review_out.write_text(json.dumps(review, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if args.wording:
        spec = json.loads(args.wording.read_text(encoding="utf-8"))
        known = set()
        for scene, fixes in spec.items():
            final = args.final / f"{scene}.json"
            if not isinstance(fixes, dict) or not final.exists():
                continue
            rows = json.loads(final.read_text(encoding="utf-8"))
            for n, (_, vi) in fixes.items():
                n = int(n)
                if 1 <= n <= len(rows) and pronouns(rows[n - 1].get("vi", "")) != pronouns(vi):
                    known.add((scene, n))
        hit = {k for k in known if any((f[0], f[1]) == k for f in flags)}
        print(f"benchmark: {len(hit)}/{len(known)} reviewed address fixes are flagged", file=sys.stderr)
        for scene, n in sorted(known - hit):
            print(f"  missed {scene}:{n}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
