#!/usr/bin/env python3
"""Copy the translated subtitles to a staging dir and apply reviewed cue wording on top.

examples/yincangzhentan_subtitle_wording.json holds {video: {cue number: [Chinese cue, Vietnamese cue]}}. Each Chinese
cue is checked against the pristine extracted .srt, so a game update that changes the line makes the patch stop
instead of overwriting a different line. The translation caches are left untouched.

examples/yincangzhentan_subtitle_cards.json adds cues for text burned into the video (character name cards):
{video: [[start, end, Vietnamese text], ...]}. A card must not overlap a dialogue cue; cues are renumbered.

Usage:
  stage:  python3 scripts/yincang_subtitle_wording.py --work-dir W --srt-dir DIR --out DIR
  review: python3 scripts/yincang_subtitle_wording.py --work-dir W --srt-dir DIR --show Mov_21_201_00[:40-50]
  edit:   python3 scripts/yincang_subtitle_wording.py --work-dir W --set "Mov_21_201_00:45=Nếu ông khai bây giờ,"
--show prints cue number, Chinese source and current Vietnamese (wording file applied). --set records reviewed
wording: the Chinese cue is read from the source, <b>...</b> is added when the source cue has it, and the file keeps
its own format so a diff shows only the change.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

BLOCK_SPLIT = re.compile(r"\n\s*\n")


def blocks(text: str) -> list[list[str]]:
    """Cues as [index, timing, text lines...]."""
    return [b.split("\n") for b in BLOCK_SPLIT.split(text.replace("\r\n", "\n").lstrip("﻿").strip())
            if "-->" in b]


def ms(stamp: str) -> int:
    h, m, rest = stamp.strip().split(":")
    sec, milli = rest.split(",")
    return ((int(h) * 60 + int(m)) * 60 + int(sec)) * 1000 + int(milli)


def source_srt(work_dir: Path, video: str) -> Path:
    src = next((work_dir / "extracted_srt").glob(f"*/{video}.srt"), None)
    if src is None:
        raise SystemExit(f"{video}: source subtitle not found")
    return src


def load_spec(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def set_cues(args, spec: dict) -> int:
    for item in args.set:
        ref, sep, text = item.partition("=")
        video, _, number = ref.partition(":")
        if not sep or not number.isdigit():
            raise SystemExit(f"--set {item!r}: expected VIDEO:CUE=TEXT")
        zh = blocks(source_srt(args.work_dir, video).read_text(encoding="utf-8-sig"))
        if not 0 < int(number) <= len(zh):
            raise SystemExit(f"{video}: no cue {number} ({len(zh)} cues)")
        want_zh = "\n".join(zh[int(number) - 1][2:])
        bold = want_zh.startswith("<b>") and want_zh.endswith("</b>") and not text.startswith("<b>")
        spec.setdefault(video, {})[number] = [want_zh, f"<b>{text}</b>" if bold else text]
        spec[video] = dict(sorted(spec[video].items(), key=lambda kv: int(kv[0])))
        print(f"{video} cue {number}: {want_zh} -> {spec[video][number][1]}")
    args.wording.write_text(json.dumps(spec, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return 0


def show(args, spec: dict) -> int:
    video, _, span = args.show.partition(":")
    lo, _, hi = span.partition("-")
    zh = blocks(source_srt(args.work_dir, video).read_text(encoding="utf-8-sig"))
    vi = blocks((args.srt_dir / f"{video}.srt").read_text(encoding="utf-8-sig"))
    reviewed = spec.get(video, {})
    for i, cue in enumerate(zh, 1):
        if (lo and i < int(lo)) or (hi and i > int(hi)) or (lo and not hi and i != int(lo)):
            continue
        text = reviewed[str(i)][1] if str(i) in reviewed else " ".join(vi[i - 1][2:]) if i <= len(vi) else "?"
        strip = lambda t: re.sub(r"</?b>", "", t)
        print(f"{i:>4} {'*' if str(i) in reviewed else ' '} {strip(' '.join(cue[2:]))} | {strip(text)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--srt-dir", type=Path, help="translated .srt files")
    ap.add_argument("--out", type=Path, help="staging dir (recreated)")
    ap.add_argument("--show", metavar="VIDEO[:N|:A-B]", help="print source and current wording of a video's cues")
    ap.add_argument("--set", action="append", metavar="VIDEO:CUE=TEXT", help="record reviewed wording for a cue")
    ap.add_argument("--wording", type=Path,
                    default=Path(__file__).resolve().parent.parent / "examples/yincangzhentan_subtitle_wording.json")
    ap.add_argument("--cards", type=Path,
                    default=Path(__file__).resolve().parent.parent / "examples/yincangzhentan_subtitle_cards.json")
    args = ap.parse_args()
    if args.set:
        return set_cues(args, load_spec(args.wording))
    if not args.srt_dir:
        ap.error("--srt-dir is required")
    if args.show:
        return show(args, load_spec(args.wording))
    if not args.out:
        ap.error("--out is required to stage")

    shutil.rmtree(args.out, ignore_errors=True)
    shutil.copytree(args.srt_dir, args.out)
    spec = {k: v for k, v in load_spec(args.wording).items() if not k.startswith("_")}
    done = 0
    for video, cues in spec.items():
        src = source_srt(args.work_dir, video)
        dst = args.out / f"{video}.srt"
        if not dst.exists():
            raise SystemExit(f"{video}: translated subtitle not found")
        zh, vi = blocks(src.read_text(encoding="utf-8-sig")), blocks(dst.read_text(encoding="utf-8-sig"))
        if len(zh) != len(vi):
            raise SystemExit(f"{video}: {len(vi)} translated cues for {len(zh)} source cues")
        for number, (want_zh, text) in cues.items():
            i = int(number) - 1
            if "\n".join(zh[i][2:]) != want_zh:
                raise SystemExit(f"{video} cue {number}: expects {want_zh!r}, source has {chr(10).join(zh[i][2:])!r}")
            vi[i] = vi[i][:2] + text.split("\n")
            done += 1
        dst.write_text("\n\n".join("\n".join(b) for b in vi) + "\n\n", encoding="utf-8")
    print(f"subtitle wording: {done} cues in {len(spec)} videos")
    cards = {k: v for k, v in json.loads(args.cards.read_text(encoding="utf-8")).items() if not k.startswith("_")} \
        if args.cards.exists() else {}
    for video, items in cards.items():
        dst = args.out / f"{video}.srt"
        if not dst.exists():
            raise SystemExit(f"{video}: translated subtitle not found for a card")
        cues = blocks(dst.read_text(encoding="utf-8-sig"))
        for start, end, text in items:
            a, b = ms(start), ms(end)
            for cue in cues:
                s0, s1 = (ms(t) for t in cue[1].split(" --> "))
                if a < s1 and s0 < b:
                    raise SystemExit(f"{video}: card {start}-{end} overlaps cue {cue[1]}")
            cues.append(["", f"{start} --> {end}", *text.split("\n")])
        cues.sort(key=lambda c: ms(c[1].split(" --> ")[0]))
        for n, cue in enumerate(cues, 1):
            cue[0] = str(n)
        dst.write_text("\n\n".join("\n".join(c) for c in cues) + "\n\n", encoding="utf-8")
    if cards:
        print(f"subtitle cards: {sum(map(len, cards.values()))} in {len(cards)} videos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
