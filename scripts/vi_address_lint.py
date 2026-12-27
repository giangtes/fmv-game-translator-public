#!/usr/bin/env python3
"""Flag Vietnamese subtitle lines whose forms of address clash with the lines around them.

Chinese dialogue uses 你/我 for everyone, and subtitles carry no speaker, so a translator who guesses the wrong
speaker writes the wrong pair: an uncle talking to his niece as "cô" while she answers "cháu ... chú". Vietnamese
address terms come in pairs (chú ↔ cháu, anh ↔ em, tôi ↔ cô), so a kinship pair and a stranger pair close together
in one exchange usually means one of the lines is wrong. This lists those spots for review; it does not decide who
is right and changes nothing.

Rule: within `--window` cues and `--seconds` seconds, one line using a kinship term and another addressing someone as
"cô" (CONFLICTS). Terms in compounds (chú ý, cô dâu, con cháu, cháu gái) and titles before a name (cô Lãnh, Chú Tống)
are ignored. Swapped roles inside one pair (anh/em said by the wrong person) and lines far from any kinship term are
out of reach: those need speaker labels.

  python3 scripts/vi_address_lint.py <srt-dir> [--accept reviewed.json] [--strict]
  python3 scripts/vi_address_lint.py <srt-dir> --benchmark <raw-srt-dir> --wording <subtitle_wording.json>

--accept: JSON list of "VIDEO:A-B" flags already reviewed as correct (different speakers); they are not reported.
--benchmark: score the rule on a finished game. Cues whose reviewed wording (the wording file) changed an address
term are the known errors; recall = how many of them the rule flags in the raw translation, and the flag count on
<srt-dir> (the reviewed subtitles) is the review cost.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

CUE = re.compile(r"(\d+)\s*\n(\d\d):(\d\d):(\d\d)[,.](\d+) --> [^\n]*\n(.*?)(?:\n\s*\n|\Z)", re.S)
TAG = re.compile(r"<[^>]+>")
WORD = re.compile(r"\w+")
# an address term is skipped when the next word (lower case) or the previous word makes it part of a compound
NOT_NEXT = {
    "chú": {"ý", "thích", "trọng", "tâm", "giải", "rể", "thuật", "ngữ"},
    "cháu": {"chắt", "gái", "trai", "nội", "ngoại"},
    "cô": {"ấy", "ta", "nương", "gái", "giáo", "bé", "dâu", "độc", "đơn", "lập", "hồn", "nhi", "quạnh", "tịch",
           "đọng", "đặc", "hành", "phụ", "mẫu", "ruột", "chiêu"},
}
NOT_PREV = {"chú": {"ghi", "bùa", "thần"}, "cháu": {"con"}}
TERMS = set(NOT_NEXT)
CONFLICTS = [({"cháu"}, {"cô"}), ({"chú"}, {"cô"})]


def cues(path: Path) -> list[tuple[int, float, str]]:
    text = path.read_text(encoding="utf-8-sig").replace("\r", "")
    out = []
    for m in CUE.finditer(text):
        start = int(m[2]) * 3600 + int(m[3]) * 60 + int(m[4]) + int(m[5]) / 1000
        out.append((int(m[1]), start, TAG.sub("", m[6]).replace("\n", " ").strip()))
    return out


def terms(line: str) -> set[str]:
    """Address terms used as pronouns in one subtitle line."""
    words = WORD.findall(line)
    found = set()
    for i, word in enumerate(words):
        low = word.lower()
        if low not in TERMS:
            continue
        nxt = words[i + 1] if i + 1 < len(words) else ""
        prev = words[i - 1].lower() if i else ""
        if nxt.lower() in NOT_NEXT[low] or prev in NOT_PREV.get(low, ()):
            continue
        if nxt[:1].isupper():  # title before a name: someone else is meant or addressed
            continue
        found.add(low)
    return found


def lint(srt_dir: Path, window: int, seconds: float) -> list[tuple[str, int, int, str, str]]:
    flags = []
    for path in sorted(srt_dir.glob("*.srt")):
        cs = cues(path)
        found = [terms(c[2]) for c in cs]
        for i in range(len(cs)):
            for j in range(i + 1, min(i + 1 + window, len(cs))):
                if cs[j][1] - cs[i][1] > seconds:
                    break
                if any(found[i] & a and found[j] & b or found[i] & b and found[j] & a for a, b in CONFLICTS):
                    flags.append((path.stem, cs[i][0], cs[j][0], cs[i][2], cs[j][2]))
    return flags


def known_errors(raw_dir: Path, wording: Path) -> set[tuple[str, int]]:
    """Cues whose reviewed wording uses different address terms than the raw translation."""
    spec = json.loads(wording.read_text(encoding="utf-8"))
    out = set()
    for video, fixes in spec.items():
        path = raw_dir / f"{video}.srt"
        if not isinstance(fixes, dict) or not path.exists():
            continue
        raw = {n: text for n, _, text in cues(path)}
        for n, (_, vi) in fixes.items():
            n = int(n)
            if n in raw and terms(raw[n]) != terms(TAG.sub("", vi)):
                out.add((video, n))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("srt_dir", type=Path)
    ap.add_argument("--window", type=int, default=10, help="cues after a line to compare it with (default 10)")
    ap.add_argument("--seconds", type=float, default=40, help="max time between compared lines (default 40)")
    ap.add_argument("--accept", type=Path, help="JSON list of reviewed flags 'VIDEO:A-B' to leave out")
    ap.add_argument("--strict", action="store_true", help="exit 1 while flags remain to review")
    ap.add_argument("--benchmark", type=Path, metavar="RAW_DIR", help="raw translation to score the rule against")
    ap.add_argument("--wording", type=Path, help="reviewed wording file (with --benchmark)")
    args = ap.parse_args()

    flags = lint(args.srt_dir, args.window, args.seconds)
    accepted = set(json.loads(args.accept.read_text(encoding="utf-8"))) if args.accept else set()
    report = [f for f in flags if f"{f[0]}:{f[1]}-{f[2]}" not in accepted]
    for video, a, b, line_a, line_b in report:
        print(f"{video}:{a}-{b}  {line_a}  ||  {line_b}")
    print(f"address lint: {len(report)} flags to review ({len(flags) - len(report)} accepted)", file=sys.stderr)

    if args.benchmark:
        if not args.wording:
            ap.error("--benchmark needs --wording")
        known = known_errors(args.benchmark, args.wording)
        raw_flags = lint(args.benchmark, args.window, args.seconds)
        hit = {k for k in known if any(k in ((f[0], f[1]), (f[0], f[2])) for f in raw_flags)}
        print(f"benchmark: {len(hit)}/{len(known)} known address errors flagged in the raw translation "
              f"({len(raw_flags)} raw flags); {len(flags)} flags on the reviewed subtitles", file=sys.stderr)
        for video, n in sorted(known - hit):
            print(f"  missed {video}:{n}", file=sys.stderr)
    return 1 if args.strict and report else 0


if __name__ == "__main__":
    sys.exit(main())
