#!/usr/bin/env python3
"""
Post-QA integrity, token/tag preservation, CPS/CPL pacing, and style linter
for translated FMV & game subtitles (.srt, .vtt, .ass/.ssa).

Supports both `bilingual` (VI + EN) and `vi-only` modes.
"""

import argparse
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import translate_fmv_srt as core

STYLE_FORBIDDEN_VI: Dict[str, List[str]] = {
    "cotrang": ["ok", "okay", "boss", "sếp", "crush", "team", "bạn", "mình", "anh ấy", "cô ấy"],
    "xianxia": ["ok", "okay", "boss", "sếp", "level", "skill", "mana", "buff", "bạn", "mình"],
    "modern": ["tại hạ", "bản tọa", "nô tỳ", "vi thần", "thần thiếp"],
    "western": ["tại hạ", "bản tọa", "nô tỳ", "vi thần", "thần thiếp"],
    "japanese-modern": ["tại hạ", "bản tọa", "nô tỳ", "ngươi", "-san", "-kun", "-chan", "-sama", "-senpai", "-sensei"],
}

# Valid Vietnamese compounds that should not trigger standalone forbidden-pronoun warnings
SAFE_COMPOUNDS_VI = re.compile(
    r"(?i)(?:bầu bạn|kết bạn|bạn bè|bạn đồng hành|làm bạn|thân mình|phần mình|một mình|tự mình|chính mình|cho mình|bên mình|quên mình|cứu mình|ẩn mình|giam mình|khép mình|mình mẩy)"
)


def extract_mt_bugs_from_glossary(glossary_path: Path) -> List[str]:
    if not glossary_path or not glossary_path.exists():
        return []
    text = glossary_path.read_text(encoding="utf-8", errors="replace")
    bugs: List[str] = []
    in_bugs = False
    for line in text.splitlines():
        if re.match(r"^\s*mt_bugs\s*:", line):
            in_bugs = True
            continue
        if in_bugs:
            m = re.match(r'^\s*-\s*["\']?(.+?)["\']?\s*$', line)
            if m:
                bugs.append(m.group(1).strip())
            elif line.strip() and not line.lstrip().startswith("#"):
                in_bugs = False
    return bugs


def strip_markup_for_metrics(text: str) -> str:
    return core.INLINE_TAG_RE.sub("", text)


def run_qa(
    backup_dir: Path,
    out_vi_dir: Path,
    out_en_dir: Optional[Path] = None,
    mode: str = "bilingual",
    style: str = "cotrang",
    mt_bugs: Optional[List[str]] = None,
    max_cps: float = 28.0,
    max_cpl: int = 65,
) -> Dict[str, object]:
    bak_files = core.list_subtitle_files(backup_dir)
    vi_files = core.list_subtitle_files(out_vi_dir)
    en_files = core.list_subtitle_files(out_en_dir) if (mode == "bilingual" and out_en_dir) else []

    hard_errors: List[str] = []
    if [p.name for p in bak_files] != [p.name for p in vi_files]:
        hard_errors.append(f"VI filename mismatch: backup={len(bak_files)}, out_vi={len(vi_files)}")
    if mode == "bilingual" and out_en_dir and [p.name for p in bak_files] != [p.name for p in en_files]:
        hard_errors.append(f"EN filename mismatch: backup={len(bak_files)}, out_en={len(en_files)}")

    total_cues = 0
    idx_err = ts_err = bold_err = tag_err = empty_vi = empty_en = 0
    tag_err_samples: List[str] = []

    bugs_norm = [b.lower() for b in (mt_bugs or []) if b.strip()]
    bug_hits: Dict[str, int] = {b: 0 for b in bugs_norm}

    forbidden = STYLE_FORBIDDEN_VI.get(style.lower(), [])
    forb_patterns: List[Tuple[str, re.Pattern]] = [
        (term, re.compile(rf"(?i){'' if term.startswith('-') else '(?<!\\w)'}{re.escape(term)}(?!\w)")) for term in forbidden
    ]
    style_warnings: Dict[str, List[str]] = {term: [] for term in forbidden}

    kana_left: List[str] = []
    cps_outliers = 0
    cpl_outliers = 0
    cps_samples: List[str] = []
    cpl_samples: List[str] = []

    for bf in bak_files:
        vp = out_vi_dir / bf.name
        ep = (out_en_dir / bf.name) if (mode == "bilingual" and out_en_dir) else None
        if not vp.exists() or (ep is not None and not ep.exists()):
            continue
        _, bc = core.parse_subtitle(bf)
        _, vc = core.parse_subtitle(vp)
        ec = core.parse_subtitle(ep)[1] if ep is not None else None

        total_cues += len(bc)
        if len(bc) != len(vc) or (ec is not None and len(bc) != len(ec)):
            hard_errors.append(
                f"Cue count mismatch in {bf.name}: bak={len(bc)}, vi={len(vc)}"
                + (f", en={len(ec)}" if ec is not None else "")
            )
            continue

        for i, (b, v) in enumerate(zip(bc, vc)):
            e = ec[i] if ec is not None else None
            if b["index"] != v["index"] or (e is not None and b["index"] != e["index"]):
                idx_err += 1
            if b["timestamp"] != v["timestamp"] or (e is not None and b["timestamp"] != e["timestamp"]):
                ts_err += 1
            if b["had_bold"] != v["had_bold"] or (e is not None and b["had_bold"] != e["had_bold"]):
                bold_err += 1
            if b["src"].strip():
                if not v["src"].strip():
                    empty_vi += 1
                if e is not None and not e["src"].strip():
                    empty_en += 1
                tok_vi = core.validate_cue_tokens(b["src"], v["src"])
                if tok_vi:
                    tag_err += 1
                    if len(tag_err_samples) < 5:
                        tag_err_samples.append(f"{bf.name}#{b['index']} (vi): {tok_vi}")
                if e is not None:
                    tok_en = core.validate_cue_tokens(b["src"], e["src"])
                    if tok_en:
                        tag_err += 1
                        if len(tag_err_samples) < 5:
                            tag_err_samples.append(f"{bf.name}#{b['index']} (en): {tok_en}")

            # MT bug check
            vl = v["src"].lower()
            el = e["src"].lower() if e is not None else ""
            for bug in bugs_norm:
                if bug in vl or (el and bug in el):
                    bug_hits[bug] += 1

            if core.KANA_RE.search(v["src"]):
                kana_left.append(f"{bf.name}#{b['index']}: {v['src']}")

            # Style forbidden term check (VI)
            vi_for_style = SAFE_COMPOUNDS_VI.sub("", v["src"])
            for term, rx in forb_patterns:
                if rx.search(vi_for_style):
                    if len(style_warnings[term]) < 10:
                        style_warnings[term].append(f"{bf.name}#{b['index']}: {v['src']}")

            # CPS & CPL pacing checks (VI)
            plain_vi = strip_markup_for_metrics(v["src"])
            dur = b.get("duration", 0.0)
            if dur >= 1.0 and plain_vi:
                cps = len(plain_vi.replace("\n", "")) / dur
                if cps > max_cps:
                    cps_outliers += 1
                    if len(cps_samples) < 5:
                        cps_samples.append(f"{bf.name}#{b['index']} ({cps:.1f} CPS, {dur:.1f}s): {plain_vi}")
            if plain_vi:
                longest_line = max(len(ln) for ln in plain_vi.split("\n"))
                if longest_line > max_cpl:
                    cpl_outliers += 1
                    if len(cpl_samples) < 5:
                        cpl_samples.append(f"{bf.name}#{b['index']} ({longest_line} CPL): {plain_vi}")

    if idx_err or ts_err or bold_err or tag_err or empty_vi or empty_en:
        hard_errors.append(
            f"Structural/token mismatches: idx={idx_err}, ts={ts_err}, bold={bold_err}, "
            f"placeholder_or_tag={tag_err}, empty_vi={empty_vi}, empty_en={empty_en}"
        )
        hard_errors.extend(tag_err_samples)

    return {
        "files": len(bak_files),
        "cues": total_cues,
        "mode": mode,
        "hard_errors": hard_errors,
        "bug_hits": {k: v for k, v in bug_hits.items() if v > 0},
        "style_warning_counts": {k: len(v) for k, v in style_warnings.items() if v},
        "style_warning_samples": {k: v[:3] for k, v in style_warnings.items() if v},
        "kana_left": kana_left,
        "cps_outliers": cps_outliers,
        "cps_samples": cps_samples,
        "cpl_outliers": cpl_outliers,
        "cpl_samples": cpl_samples,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Post-QA integrity, token, CPS/CPL, and style checker")
    ap.add_argument("--backup-dir", required=True)
    ap.add_argument("--out-vi", required=True)
    ap.add_argument("--out-en", default="", help="Required for bilingual mode; omit for vi-only")
    ap.add_argument("--mode", default="bilingual", choices=["bilingual", "vi-only"])
    ap.add_argument("--style", default="cotrang")
    ap.add_argument("--glossary", default="", help="Optional glossary.yaml to read mt_bugs from")
    ap.add_argument("--check-bugs", default="", help="Comma-separated extra MT bugs to ensure are gone")
    ap.add_argument("--max-cps", type=float, default=28.0, help="Soft warning threshold for Vietnamese CPS")
    ap.add_argument("--max-cpl", type=int, default=65, help="Soft warning threshold for Vietnamese line length")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero if MT bugs, style warnings or leftover kana exist")
    args = ap.parse_args()

    if args.mode == "bilingual" and not args.out_en.strip():
        ap.error("--out-en is required when --mode is 'bilingual' (or use --mode vi-only)")

    bugs = extract_mt_bugs_from_glossary(Path(args.glossary)) if args.glossary else []
    if args.check_bugs.strip():
        bugs.extend([x.strip() for x in args.check_bugs.split(",") if x.strip()])

    res = run_qa(
        Path(args.backup_dir),
        Path(args.out_vi),
        Path(args.out_en) if args.out_en.strip() else None,
        mode=args.mode,
        style=args.style,
        mt_bugs=bugs,
        max_cps=args.max_cps,
        max_cpl=args.max_cpl,
    )
    print(f"Verified {res['files']} files, {res['cues']} cues (mode={args.mode}, style={args.style}).")
    if res["hard_errors"]:
        print("HARD ERRORS:")
        for e in res["hard_errors"]:
            print(f"  - {e}")
    else:
        print("Integrity & Tokens: PASS (0 index/timestamp/<b>/placeholder/tag/empty mismatches)")

    if res["bug_hits"]:
        print("Leftover MT bug hits:", res["bug_hits"])
    else:
        print("MT bug check: PASS (0 leftovers)")

    if res["style_warning_counts"]:
        print("Soft style warnings (capped at 10 tracked per term):", res["style_warning_counts"])
        for term, samples in res["style_warning_samples"].items():
            for s in samples:
                print(f"  [{term}] {s}")
    else:
        print("Style lint: PASS (0 forbidden-term warnings)")

    if res["kana_left"]:
        print(f"Untranslated Japanese kana in VI: {len(res['kana_left'])} cue(s)")
        for s in res["kana_left"][:5]:
            print(f"  [KANA] {s}")

    print(f"Pacing check (VI): CPS>{args.max_cps:g} outliers={res['cps_outliers']}, CPL>{args.max_cpl} outliers={res['cpl_outliers']}")
    for s in res["cps_samples"][:3]:
        print(f"  [CPS] {s}")
    for s in res["cpl_samples"][:3]:
        print(f"  [CPL] {s}")

    if res["hard_errors"]:
        return 1
    if args.strict and (res["bug_hits"] or res["style_warning_counts"] or res["kana_left"]):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
