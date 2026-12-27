#!/usr/bin/env python3
"""
Chunked, sliding-window FMV & game subtitle translator orchestrating `omp -p`.

Supports:
- Subtitle formats: .srt, .vtt, and .ass/.ssa (lossless timing, headers, styles, outer tags & ASS override blocks)
- Source languages: Chinese (`zh`), Japanese (`ja`) and English (`en`), with automatic detection (`--source-lang auto`)
- Output modes: `bilingual` (polished EN + VI) or `vi-only` (VI only — ~45% fewer output tokens)
- Genre style guides: `cotrang`, `modern`, `xianxia`, `western`, or any custom `.md` file
- Deterministic pre-normalization of known MT garbage (`pre_replace` / `characters[].mt_bugs` in `glossary.yaml`) before LLM calls
- Optional Pass 1.5 Scene Card (`--scene-card`) to summarize whole-scene cast, setting & speaker dynamics before chunk translation
- Dynamic per-chunk dictionary injection via fast Prefix-Trie (auto-loads matching ZH or EN genre dict + `--dict` TSV/UTF-16 VietPhrase/idiom.csv)
- Strict placeholder (`{0}`, `{name}`, `%s`, `{{var}}`) and inline tag (`<i>`, `<color=...>`) preservation with targeted self-correction retry + bisect fallback
- Chapter-ordered parallel queues, sliding-window context chaining, and atomic per-file JSON checkpoints
"""

import argparse
import collections
import concurrent.futures
import csv
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SRT_TS_RE = re.compile(
    r"^(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})(.*)$"
)
VTT_TS_RE = re.compile(
    r"^(?:(\d{2}):)?(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(?:(\d{2}):)?(\d{2}):(\d{2})\.(\d{3})(.*)$"
)
ASS_TS_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})\.(\d{2})$")
ASS_LEAD_TAGS_RE = re.compile(r"^((?:\{[^}]*\})+)")

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
HIRAGANA_RE = re.compile(r"[ぁ-ゖ]")
KANA_RE = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾝ]")  # letters only: "ー" and "・" also turn up outside Japanese

PLACEHOLDER_RE = re.compile(
    r"(\{\{[^{}]+\}\}|\{[A-Za-z0-9_.:-]+\}|%(?:\([A-Za-z0-9_]+\))?[-+#0 ]*\d*(?:\.\d+)?[sdifuxX])"
)
INLINE_TAG_RE = re.compile(r"(</?(?:i|b|u|color(?:=[^>]*)?|size(?:=[^>]*)?|v\s+[^>]*)>)", re.IGNORECASE)

SUPPORTED_EXTS = {".srt", ".vtt", ".ass", ".ssa"}

SCRIPT_DIR = Path(__file__).resolve().parent
REFS_DIR = SCRIPT_DIR.parent / "references"
STYLES_DIR = REFS_DIR / "styles"
DICTS_DIR = REFS_DIR / "dicts"

DEFAULT_STYLE_DICTS: Dict[Tuple[str, str], str] = {
    ("cotrang", "zh"): "cotrang_terms_zh_vi.tsv",
    ("cotrang", "en"): "cotrang_en_mt_vi.tsv",
    ("xianxia", "zh"): "xianxia_terms_zh_vi.tsv",
    ("xianxia", "en"): "xianxia_en_vi.tsv",
    ("modern", "zh"): "modern_slang_zh_vi.tsv",
    ("modern", "en"): "modern_en_slang_vi.tsv",
    ("western", "en"): "modern_en_slang_vi.tsv",
    ("western", "zh"): "modern_slang_zh_vi.tsv",
    ("japanese-modern", "ja"): "modern_slang_ja_vi.tsv",
    ("modern", "ja"): "modern_slang_ja_vi.tsv",
    ("western", "ja"): "modern_slang_ja_vi.tsv",
}
SOURCE_LANGS = ("zh", "ja", "en")
SOURCE_NAMES = {"zh": "original Chinese", "ja": "original Japanese", "en": "English"}
# What a Japanese line itself says about its speaker, and the mistakes models make when they read it as Chinese.
JA_SOURCE_NOTES = [
    "JAPANESE SOURCE NOTES:",
    "- Subjects are usually dropped. Work out who acts from the verb: ~てくれる / ~てもらう (done for the speaker), ~てあげる (done by the speaker), ~たい (the speaker wants), 尊敬語 (the other person acts), 謙譲語 (the speaker acts).",
    "- Speaker clues: 俺 / 僕 / ぜ / ぞ lean male, あたし / わよ / かしら lean female, 私 is neutral. They are clues only; the glossary's gender wins.",
    "- です・ます or keigo versus plain speech shows distance or rank. Change the Vietnamese address pair only where the relationship really changes, not at every switch of verb ending.",
    "- Names: use the glossary form, otherwise Hepburn romaji without macrons, family name first (佐藤 → Sato). Never give a Japanese name a Hán-Việt reading.",
    "- Kanji words are not Chinese words: 大丈夫 = ổn / không sao, 勉強 = học, 手紙 = lá thư, 娘 = con gái, 我慢 = chịu đựng.",
    "- The predicate and the negation come last, so read a sentence that runs over several cues to its end before translating its first cue.",
    "- Leave no kana or kanji in the Vietnamese.",
]

KNOWN_STYLES = ("cotrang", "modern", "xianxia", "western", "korean-modern", "japanese-modern")

PRINT_LOCK = threading.Lock()


def log(msg: str) -> None:
    with PRINT_LOCK:
        print(msg, flush=True)


def detect_text_encoding(path: Path) -> str:
    data = path.read_bytes()
    head = data[:4]
    if head.startswith(b"\xff\xfe") or head.startswith(b"\xfe\xff"):
        return "utf-16"
    if head.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        # Older Japanese games ship Shift_JIS. Hiragana tells it from GBK, which cp932 can also decode, as gibberish.
        try:
            text = data.decode("cp932")
        except UnicodeDecodeError:
            return "utf-8"
        wide = [ch for ch in text if not ch.isascii()]
        if wide and len(HIRAGANA_RE.findall(text)) / len(wide) >= 0.1:
            return "cp932"
    return "utf-8"


def is_ascii_word_char(ch: str) -> bool:
    return ch.isascii() and (ch.isalnum() or ch == "_")


def parse_hms_duration(h1: int, m1: int, s1: int, ms1: int, h2: int, m2: int, s2: int, ms2: int) -> float:
    t1 = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
    t2 = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
    return max(0.0, t2 - t1)


def parse_ass_time(ts: str) -> float:
    m = ASS_TS_RE.match(ts.strip())
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 100.0


def extract_protected_tokens(text: str) -> Tuple[collections.Counter, collections.Counter]:
    placeholders = collections.Counter(PLACEHOLDER_RE.findall(text))
    tags = collections.Counter(t.lower() for t in INLINE_TAG_RE.findall(text))
    return placeholders, tags


def validate_cue_tokens(src: str, translated: str) -> Optional[str]:
    src_ph, src_tags = extract_protected_tokens(src)
    dst_ph, dst_tags = extract_protected_tokens(translated)
    if src_ph != dst_ph:
        return f"placeholder mismatch: expected {dict(src_ph)}, got {dict(dst_ph)}"
    if src_tags != dst_tags:
        return f"inline tag mismatch: expected {dict(src_tags)}, got {dict(dst_tags)}"
    return None


class DictIndex:
    """Fast Prefix-Trie index for dynamic per-chunk dictionary lookup (CJK & ASCII)."""

    def __init__(self) -> None:
        self._root: Dict[str, Any] = {}
        self.entry_count = 0

    def add(self, term: str, hint: str, priority: int = 0) -> None:
        key = term.strip()
        if not key or not hint.strip():
            return
        is_ascii = key.isascii()
        lookup_key = key.lower() if is_ascii else key
        node = self._root
        for ch in lookup_key:
            node = node.setdefault(ch, {})
        existing = node.get("\0")
        if existing is None or priority < existing[2]:
            if existing is None:
                self.entry_count += 1
            node["\0"] = (key, hint.strip(), priority, is_ascii)

    def load_file(self, path: Path) -> int:
        if not path.exists():
            raise FileNotFoundError(f"Dictionary file not found: {path}")
        enc = detect_text_encoding(path)
        name_low = path.name.lower()
        before = self.entry_count

        if name_low.endswith(".tsv"):
            with path.open("r", encoding=enc, errors="replace", newline="") as f:
                reader = csv.reader(f, delimiter="\t")
                for i, row in enumerate(reader):
                    if not row or row[0].startswith("#"):
                        continue
                    if i == 0 and row[0].strip().lower() in ("term", "src", "word", "key"):
                        continue
                    term = row[0].strip()
                    vi = row[1].strip() if len(row) > 1 else ""
                    en = row[2].strip() if len(row) > 2 else ""
                    note = row[3].strip() if len(row) > 3 else ""
                    parts = []
                    if vi:
                        parts.append(f"VI: {vi}")
                    if en:
                        parts.append(f"EN: {en}")
                    if note:
                        parts.append(f"({note})")
                    if term and parts:
                        self.add(term, " | ".join(parts), priority=0)
        elif name_low.endswith(".csv"):
            with path.open("r", encoding=enc, errors="replace", newline="") as f:
                reader = csv.DictReader(f)
                fields = {k.lower(): k for k in (reader.fieldnames or [])}
                if "word" in fields and "explanation" in fields:
                    w_col = fields["word"]
                    e_col = fields["explanation"]
                    for row in reader:
                        word = (row.get(w_col) or "").strip()
                        expl = (row.get(e_col) or "").strip().replace("\n", " ")
                        if len(word) >= 2 and expl:
                            if len(expl) > 120:
                                expl = expl[:117].rstrip() + "..."
                            self.add(word, f"Idiom: {expl}", priority=1)
                elif "term" in fields:
                    t_col = fields["term"]
                    v_col = fields.get("vi")
                    e_col = fields.get("en")
                    for row in reader:
                        term = (row.get(t_col) or "").strip()
                        vi = (row.get(v_col) or "").strip() if v_col else ""
                        en = (row.get(e_col) or "").strip() if e_col else ""
                        hint = " | ".join(
                            p for p in [f"VI: {vi}" if vi else "", f"EN: {en}" if en else ""] if p
                        )
                        if term and hint:
                            self.add(term, hint, priority=0)
        else:
            with path.open("r", encoding=enc, errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    v = v.strip()
                    if len(k) < 2 or not v:
                        continue
                    meanings = [m.strip() for m in v.split("/") if m.strip()][:3]
                    if meanings:
                        self.add(k, f"VI-ref: {' / '.join(meanings)}", priority=2)

        return self.entry_count - before

    def find_matches(self, text: str, max_hits: int = 25) -> List[Tuple[str, str]]:
        if not self._root or not text or max_hits <= 0:
            return []
        text_low = text.lower()
        n = len(text)
        found: Dict[str, Tuple[int, int, str, str]] = {}
        i = 0
        while i < n:
            ch_exact = text[i]
            ch_low = text_low[i]
            if ch_exact not in self._root and ch_low not in self._root:
                i += 1
                continue

            node = self._root
            j = i
            best = None
            best_end = i
            while j < n:
                c = text[j]
                if c in node:
                    node = node[c]
                elif text_low[j] in node:
                    node = node[text_low[j]]
                else:
                    break
                j += 1
                entry = node.get("\0")
                if entry is not None:
                    orig_term, hint, prio, is_ascii = entry
                    if is_ascii:
                        left_ok = i == 0 or not is_ascii_word_char(text[i - 1])
                        right_ok = j == n or not is_ascii_word_char(text[j])
                        if not (left_ok and right_ok):
                            continue
                    best = (orig_term, hint, prio)
                    best_end = j

            if best is not None:
                orig_term, hint, prio = best
                k = orig_term.lower() if orig_term.isascii() else orig_term
                score = (prio, -len(orig_term), orig_term, hint)
                if k not in found or score < found[k]:
                    found[k] = score
                i = best_end
            else:
                i += 1

        ranked = sorted(found.values(), key=lambda x: (x[0], x[1], x[2]))
        return [(orig, hint) for _, _, orig, hint in ranked[:max_hits]]


def _strip_outer_bold(body: str) -> Tuple[str, bool]:
    if body.startswith("<b>") and body.endswith("</b>") and body.count("<b>") == 1 and body.count("</b>") == 1:
        return body[3:-4], True
    return body, False


def parse_srt(path: Path) -> List[Dict[str, Any]]:
    raw = path.read_text(encoding=detect_text_encoding(path), errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", raw.strip())
    cues: List[Dict[str, Any]] = []
    for blk in blocks:
        lines = blk.split("\n")
        if len(lines) < 2:
            continue
        ts_idx = None
        ts_match = None
        for i, ln in enumerate(lines):
            m = SRT_TS_RE.match(ln.strip())
            if m:
                ts_idx = i
                ts_match = m
                break
        if ts_idx is None or ts_match is None:
            continue
        idx_line = lines[ts_idx - 1].strip().lstrip("\ufeff") if ts_idx > 0 else str(len(cues) + 1)
        ts_line = lines[ts_idx].strip()
        dur = parse_hms_duration(*[int(ts_match.group(k)) for k in range(1, 9)])
        body = "\n".join(lines[ts_idx + 1 :])
        clean_src, had_bold = _strip_outer_bold(body)
        cues.append(
            {
                "index": idx_line,
                "timestamp": ts_line,
                "duration": dur,
                "raw_body": body,
                "src": clean_src,
                "had_bold": had_bold,
                "lead_tags": "",
            }
        )
    return cues


def write_srt(path: Path, cues: List[Dict[str, Any]], texts: List[str]) -> None:
    out_blocks: List[str] = []
    for cue, txt in zip(cues, texts):
        body = f"<b>{txt}</b>" if cue["had_bold"] else txt
        out_blocks.append(f"{cue['index']}\n{cue['timestamp']}\n{body}")
    content = ("\n\n".join(out_blocks) + "\n").replace("\n", "\r\n")
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(content.encode("utf-8"))
    os.replace(tmp, path)


def parse_vtt(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    raw = path.read_text(encoding=detect_text_encoding(path), errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", raw.strip())
    items: List[Dict[str, Any]] = []  # sequence of {'kind': 'raw', 'text': ...} or {'kind': 'cue', 'cue_idx': i}
    cues: List[Dict[str, Any]] = []
    for blk in blocks:
        lines = blk.split("\n")
        ts_idx = None
        ts_match = None
        for i, ln in enumerate(lines):
            m = VTT_TS_RE.match(ln.strip())
            if m:
                ts_idx = i
                ts_match = m
                break
        if ts_idx is None or ts_match is None:
            items.append({"kind": "raw", "text": blk})
            continue
        cue_id = "\n".join(lines[:ts_idx]) if ts_idx > 0 else ""
        ts_line = lines[ts_idx].strip()
        h1 = int(ts_match.group(1) or 0)
        h2 = int(ts_match.group(5) or 0)
        dur = parse_hms_duration(
            h1, int(ts_match.group(2)), int(ts_match.group(3)), int(ts_match.group(4)),
            h2, int(ts_match.group(6)), int(ts_match.group(7)), int(ts_match.group(8)),
        )
        body = "\n".join(lines[ts_idx + 1 :])
        clean_src, had_bold = _strip_outer_bold(body)
        cue_num = len(cues)
        cues.append(
            {
                "index": cue_id.strip() or str(cue_num + 1),
                "cue_id_raw": cue_id,
                "timestamp": ts_line,
                "duration": dur,
                "raw_body": body,
                "src": clean_src,
                "had_bold": had_bold,
                "lead_tags": "",
            }
        )
        items.append({"kind": "cue", "cue_idx": cue_num})
    return {"format": "vtt", "items": items}, cues


def write_vtt(path: Path, meta: Dict[str, Any], cues: List[Dict[str, Any]], texts: List[str]) -> None:
    out_blocks: List[str] = []
    for item in meta["items"]:
        if item["kind"] == "raw":
            out_blocks.append(item["text"])
        else:
            idx = item["cue_idx"]
            cue = cues[idx]
            txt = texts[idx]
            body = f"<b>{txt}</b>" if cue["had_bold"] else txt
            prefix = f"{cue['cue_id_raw']}\n" if cue.get("cue_id_raw") else ""
            out_blocks.append(f"{prefix}{cue['timestamp']}\n{body}")
    content = "\n\n".join(out_blocks) + "\n"
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(content.encode("utf-8"))
    os.replace(tmp, path)


def parse_ass(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    raw = path.read_text(encoding=detect_text_encoding(path), errors="replace")
    has_crlf = "\r\n" in raw
    lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    records: List[Dict[str, Any]] = []
    cues: List[Dict[str, Any]] = []
    for ln in lines:
        if ln.startswith("Dialogue:"):
            rest = ln[len("Dialogue:") :]
            fields = rest.split(",", 9)
            if len(fields) == 10:
                prefix = "Dialogue:" + ",".join(fields[:9]) + ","
                text_field = fields[9]
                m_tag = ASS_LEAD_TAGS_RE.match(text_field)
                lead_tags = m_tag.group(1) if m_tag else ""
                inner = text_field[len(lead_tags) :].replace("\\N", "\n")
                dur = max(0.0, parse_ass_time(fields[2]) - parse_ass_time(fields[1]))
                cue_idx = len(cues)
                cues.append(
                    {
                        "index": str(cue_idx + 1),
                        "timestamp": f"{fields[1].strip()} --> {fields[2].strip()}",
                        "duration": dur,
                        "raw_body": text_field,
                        "src": inner,
                        "had_bold": False,
                        "lead_tags": lead_tags,
                        "ass_prefix": prefix,
                    }
                )
                records.append({"kind": "cue", "cue_idx": cue_idx})
                continue
        records.append({"kind": "raw", "line": ln})
    return {"format": "ass", "records": records, "has_crlf": has_crlf}, cues


def write_ass(path: Path, meta: Dict[str, Any], cues: List[Dict[str, Any]], texts: List[str]) -> None:
    out_lines: List[str] = []
    for rec in meta["records"]:
        if rec["kind"] == "raw":
            out_lines.append(rec["line"])
        else:
            idx = rec["cue_idx"]
            cue = cues[idx]
            txt = texts[idx].replace("\n", "\\N")
            out_lines.append(f"{cue['ass_prefix']}{cue['lead_tags']}{txt}")
    eol = "\r\n" if meta.get("has_crlf", True) else "\n"
    content = eol.join(out_lines)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(content.encode("utf-8-sig"))
    os.replace(tmp, path)


def parse_subtitle(path: Path) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    ext = path.suffix.lower()
    if ext == ".vtt":
        return parse_vtt(path)
    if ext in (".ass", ".ssa"):
        return parse_ass(path)
    return {"format": "srt"}, parse_srt(path)


def write_subtitle(path: Path, meta: Dict[str, Any], cues: List[Dict[str, Any]], texts: List[str]) -> None:
    fmt = meta.get("format", "srt")
    if fmt == "vtt":
        write_vtt(path, meta, cues, texts)
    elif fmt == "ass":
        write_ass(path, meta, cues, texts)
    else:
        write_srt(path, cues, texts)


def natural_stem_key(path: Path) -> Tuple[Any, ...]:
    parts = re.split(r"(\d+)", path.stem)
    key: List[Any] = []
    for p in parts:
        if p.isdigit():
            key.append((0, int(p)))
        elif p:
            key.append((1, p.lower()))
    return tuple(key)


def chapter_group(path: Path) -> str:
    stem = path.stem
    head = stem.split("-")[0]
    if head.isdigit():
        return f"ch_{int(head):02d}"
    m = re.match(r"^([A-Za-z]+)(\d+)", stem)
    if m:
        prefix = m.group(1).lower()
        num = int(m.group(2))
        if prefix in ("ch", "ep", "sc", "stage", "chapter"):
            # Bucket large sequential prefixes (e.g., CH1..CH70) into ~10-scene ordered blocks
            return f"grp_{prefix}_{num // 10:02d}"
        return f"grp_{prefix}"
    m_alpha = re.match(r"^([A-Za-z]+)", stem)
    if m_alpha:
        return f"grp_{m_alpha.group(1).lower()}"
    return "ch_special"


def detect_source_lang(cues: List[Dict[str, Any]]) -> str:
    sample = "".join(c["src"] for c in cues[:80])
    if not sample.strip():
        return "en"
    cjk = len(CJK_RE.findall(sample))
    kana = len(KANA_RE.findall(sample))
    non_ws = len(re.sub(r"\s+", "", sample))
    # Chinese subtitles can carry a stray の or a Japanese name, so kana must be a real share of the text
    if (cjk + kana) / non_ws >= 0.2 and kana / (cjk + kana) >= 0.15:
        return "ja"
    return "zh" if (non_ws > 0 and cjk / non_ws >= 0.2) else "en"


def _strip_yaml_quotes(val: str) -> str:
    val = val.strip()
    if "#" in val and not (val.startswith('"') or val.startswith("'")):
        val = val.split("#", 1)[0].strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1]
    return val.strip()


def extract_yaml_scalar(yaml_text: str, key: str) -> str:
    m = re.search(rf"(?m)^{re.escape(key)}\s*:\s*(.+?)\s*$", yaml_text)
    if not m:
        return ""
    return _strip_yaml_quotes(m.group(1))


def extract_pre_replace_rules(glossary_text: str) -> List[Tuple[str, str]]:
    """
    Parse deterministic pre-normalization rules from glossary.yaml without external YAML libs.

    Sources (in priority order):
      1. Explicit top-level `pre_replace:` list of `{from: ..., to: ...}` entries.
      2. Auto-derived fallback from `characters:` items containing `mt_bugs:` mapped to the
         character's `en` name (or base `vi` name before '(' / '/').
    Returned longest-source-first for safe greedy substitution.
    """
    lines = glossary_text.replace("\r\n", "\n").split("\n")
    explicit: List[Tuple[str, str]] = []
    auto_rules: List[Tuple[str, str]] = []

    section = ""
    cur_from: Optional[str] = None
    # character parser state
    cur_char_en = ""
    cur_char_vi = ""
    cur_char_bugs: List[str] = []
    in_mt_bugs = False

    def flush_char() -> None:
        nonlocal cur_char_en, cur_char_vi, cur_char_bugs
        if cur_char_bugs:
            target = cur_char_en
            if not target and cur_char_vi:
                target = re.split(r"\s*[(\[/]", cur_char_vi, maxsplit=1)[0].strip()
            if target:
                for bug in cur_char_bugs:
                    if bug and bug.lower() != target.lower():
                        auto_rules.append((bug, target))
        cur_char_en = ""
        cur_char_vi = ""
        cur_char_bugs = []

    for raw_ln in lines:
        stripped = raw_ln.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_ln) - len(raw_ln.lstrip(" "))

        if indent == 0 and ":" in stripped and not stripped.startswith("-"):
            if section == "characters":
                flush_char()
            section = stripped.split(":", 1)[0].strip()
            cur_from = None
            in_mt_bugs = False
            continue

        if section == "pre_replace":
            m_from = re.match(r"^-?\s*from\s*:\s*(.+)$", stripped)
            m_to = re.match(r"^-?\s*to\s*:\s*(.+)$", stripped)
            if m_from:
                cur_from = _strip_yaml_quotes(m_from.group(1))
            elif m_to and cur_from:
                to_val = _strip_yaml_quotes(m_to.group(1))
                if cur_from and to_val:
                    explicit.append((cur_from, to_val))
                cur_from = None
        elif section == "characters":
            if indent <= 2 and stripped.startswith("-"):
                flush_char()
                in_mt_bugs = False
                after_dash = stripped[1:].strip()
                if after_dash.startswith("en:"):
                    cur_char_en = _strip_yaml_quotes(after_dash[3:])
                elif after_dash.startswith("vi:"):
                    cur_char_vi = _strip_yaml_quotes(after_dash[3:])
                continue

            if in_mt_bugs and stripped.startswith("-"):
                bug_val = _strip_yaml_quotes(stripped[1:])
                if bug_val:
                    cur_char_bugs.append(bug_val)
                continue

            if stripped.startswith("mt_bugs:"):
                in_mt_bugs = True
                rest = stripped[len("mt_bugs:") :].strip()
                if rest.startswith("[") and rest.endswith("]"):
                    for part in rest[1:-1].split(","):
                        b = _strip_yaml_quotes(part)
                        if b:
                            cur_char_bugs.append(b)
                    in_mt_bugs = False
                continue

            in_mt_bugs = False
            if stripped.startswith("en:"):
                cur_char_en = _strip_yaml_quotes(stripped[3:])
            elif stripped.startswith("vi:"):
                cur_char_vi = _strip_yaml_quotes(stripped[3:])

    if section == "characters":
        flush_char()

    seen: set = set()
    merged: List[Tuple[str, str]] = []
    for src, dst in explicit + auto_rules:
        key = src.lower() if src.isascii() else src
        if key not in seen:
            seen.add(key)
            merged.append((src, dst))

    merged.sort(key=lambda kv: (-len(kv[0]), kv[0].lower()))
    return merged


def compile_pre_replace_rules(rules: List[Tuple[str, str]]) -> List[Tuple[re.Pattern, str]]:
    compiled: List[Tuple[re.Pattern, str]] = []
    for src, dst in rules:
        if src.isascii():
            pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(src)}(?![A-Za-z0-9_])", re.IGNORECASE)
        else:
            pat = re.compile(re.escape(src))
        compiled.append((pat, dst))
    return compiled


def apply_pre_normalize(text: str, compiled_rules: List[Tuple[re.Pattern, str]]) -> str:
    if not text or not compiled_rules:
        return text
    out = text
    for pat, dst in compiled_rules:
        out = pat.sub(lambda _m, repl=dst: repl, out)
    return out


def resolve_style(style_arg: str, source_lang: str = "zh") -> Tuple[str, str, Optional[Path]]:
    """Return (style_name, style_guide_text, default_dict_path_for_source_lang)."""
    p = Path(style_arg)
    if p.exists() and p.is_file():
        return p.stem, p.read_text(encoding="utf-8"), None

    key = style_arg.strip().lower()
    preset = STYLES_DIR / f"{key}.md"
    if preset.exists():
        dict_name = DEFAULT_STYLE_DICTS.get((key, source_lang))
        if dict_name is None and source_lang != "ja":  # Chinese terms mislead on Japanese kanji
            dict_name = DEFAULT_STYLE_DICTS.get((key, "zh"))
        default_dict = (DICTS_DIR / dict_name) if dict_name else None
        if default_dict is not None and not default_dict.exists():
            default_dict = None
        return key, preset.read_text(encoding="utf-8"), default_dict

    raise FileNotFoundError(
        f"Style '{style_arg}' not found. Expected preset ({', '.join(KNOWN_STYLES)}) or valid .md path."
    )


def extract_json_array(raw_output: str, expected_len: int, mode: str = "bilingual") -> List[Dict[str, str]]:
    cleaned = ANSI_RE.sub("", raw_output).strip()
    cleaned = re.sub(r"^Working\.\.\.\s*", "", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.replace("```", "").strip()

    decoder = json.JSONDecoder()
    candidates: List[List[Any]] = []
    pos = 0
    while True:
        idx = cleaned.find("[", pos)
        if idx == -1:
            break
        try:
            obj, end = decoder.raw_decode(cleaned, idx)
            if isinstance(obj, list):
                candidates.append(obj)
            pos = end
        except json.JSONDecodeError:
            pos = idx + 1

    if not candidates:
        raise ValueError(f"No JSON array found in output: {cleaned[:240]!r}")

    chosen = None
    for cand in candidates:
        if len(cand) == expected_len:
            chosen = cand
            break
    if chosen is None:
        chosen = max(candidates, key=len)

    if len(chosen) != expected_len:
        raise ValueError(f"Expected {expected_len} items, got {len(chosen)}")

    by_id: Dict[int, Dict[str, str]] = {}
    for item in chosen:
        if not isinstance(item, dict) or "id" not in item:
            raise ValueError(f"Invalid item format: {item!r}")
        cid = int(item["id"])
        vi_val = item.get("vi")
        if not isinstance(vi_val, str):
            raise ValueError(f"Missing string 'vi' for id={cid}")
        if mode == "bilingual":
            en_val = item.get("en")
            if not isinstance(en_val, str):
                raise ValueError(f"Missing string 'en' for id={cid}")
            by_id[cid] = {"en": en_val.strip(), "vi": vi_val.strip()}
        else:
            by_id[cid] = {"vi": vi_val.strip()}

    result: List[Dict[str, str]] = []
    for cid in range(1, expected_len + 1):
        if cid not in by_id:
            raise ValueError(f"Missing id={cid} in JSON response")
        result.append(by_id[cid])
    return result


def build_prompt(
    game_title: str,
    style_text: str,
    glossary_text: str,
    source_lang: str,
    scene_name: str,
    chunk: List[Dict[str, Any]],
    prev_context: List[Dict[str, str]],
    dict_hits: List[Tuple[str, str]],
    mode: str = "bilingual",
    error_hint: str = "",
    scene_card: str = "",
) -> str:
    payload = []
    for i, c in enumerate(chunk):
        entry: Dict[str, Any] = {"id": i + 1, "src": c.get("src_for_llm", c["src"])}
        dur = c.get("duration", 0.0)
        if 0.0 < dur < 1.8:
            entry["sec"] = round(dur, 1)
        payload.append(entry)
    ctx_json = json.dumps(prev_context, ensure_ascii=False) if prev_context else "[]"
    lines_json = json.dumps(payload, ensure_ascii=False)

    if mode == "vi-only":
        src_desc = SOURCE_NAMES.get(source_lang, "English")
        task_line = (
            f"Translate the {src_desc} subtitle lines into natural Vietnamese (\"vi\") "
            "strictly matching the style guide, relationship pronouns, and FMV subtitle reading speed."
        )
        schema_line = '- Each object must have exact keys: {"id": <int>, "vi": "<string>"}.'
    else:
        if source_lang in ("zh", "ja"):
            task_line = (
                f"Translate the {SOURCE_NAMES[source_lang]} subtitle lines into TWO languages simultaneously:\n"
                '1. "en": Natural, idiomatic English matching the style guide and game genre.\n'
                '2. "vi": Natural Vietnamese strictly matching the style guide, relationship pronouns, and FMV reading speed.'
            )
        else:
            task_line = (
                "Polish/translate the English subtitle lines into TWO languages simultaneously:\n"
                '1. "en": Natural, grammatical English matching the style guide (fix MT errors, names, and punctuation).\n'
                '2. "vi": Natural Vietnamese strictly matching the style guide, relationship pronouns, and FMV reading speed.'
            )
        schema_line = '- Each object must have exact keys: {"id": <int>, "en": "<string>", "vi": "<string>"}.'

    parts = [
        f"You are an expert literary game translator localizing the FMV/video game '{game_title}'.",
        task_line,
        "",
        "STYLE GUIDE:",
        style_text.strip(),
        "",
        "GAME GLOSSARY & RELATIONSHIPS:",
        glossary_text.strip(),
        "",
    ]

    if source_lang == "ja":
        parts.extend([*JA_SOURCE_NOTES, ""])

    if dict_hits:
        parts.append("MATCHED DICTIONARY HINTS (for terms appearing in this chunk only):")
        for term, hint in dict_hits:
            parts.append(f"- {term} => {hint}")
        parts.append("")

    if scene_card.strip():
        parts.append("SCENE CARD (whole-scene cast, setting & speaker-turn summary):")
        parts.append(scene_card.strip())
        parts.append("")

    parts.extend(
        [
            f"CURRENT SCENE FILE: {scene_name}",
            "PREVIOUS CONTEXT (READ-ONLY for tone, speaker & pronoun continuity — DO NOT include these in output):",
            ctx_json,
            "",
            "STRICT OUTPUT & SUBTITLE REQUIREMENTS:",
            f"- Return ONLY a valid JSON array of EXACTLY {len(chunk)} objects, one for each input id 1..{len(chunk)}.",
            schema_line,
            "- SUBTITLE PACING: Keep cues concise (target <= 20 CPS and <= 42 chars/line, max 2 lines); trim filler on short cues (marked with 'sec').",
            "- SPEAKER & GENDER CONTINUITY: Infer turn-taking from adjacent cues and PREVIOUS CONTEXT using the glossary's gender/relationship matrix. When speaker identity is genuinely ambiguous on an unlabelled line, prefer gender-neutral phrasing or omit the subject rather than guessing a gendered pronoun.",
            "- PRESERVE ALL VARIABLES & INLINE TAGS: Keep placeholders ({0}, {name}, %s, {{var}}) and inline tags (<i>, </i>, <color=...>) 100% intact.",
            "- Preserve line breaks (\\n) inside multi-line cues if present; do NOT merge or split cues.",
            "- Do NOT wrap output in markdown code fences or add commentary.",
        ]
    )
    if error_hint:
        parts.append(f"- FIX PREVIOUS ERROR: {error_hint}")
    parts.append("")
    parts.append("LINES TO TRANSLATE:")
    parts.append(lines_json)
    return "\n".join(parts)


def call_omp(
    model: str,
    prompt: str,
    expected_len: int,
    sources: List[str],
    mode: str,
    retries: int,
    timeout: int,
) -> List[Dict[str, str]]:
    last_err = ""
    for attempt in range(1, retries + 1):
        p_text = (
            prompt
            if not last_err
            else prompt
            + f"\n\nRETRY NOTE: Previous attempt failed ({last_err}). Fix this exact issue and output ONLY raw JSON array of {expected_len} items."
        )
        try:
            proc = subprocess.run(
                ["omp", "-p", "--no-session", "--no-tools", "--model", model, p_text],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            if proc.returncode != 0:
                err_msg = (proc.stderr or proc.stdout or "").strip()[:300]
                raise RuntimeError(f"omp exited {proc.returncode}: {err_msg}")
            parsed = extract_json_array(proc.stdout, expected_len, mode=mode)
            for idx, (src, item) in enumerate(zip(sources, parsed), 1):
                if src.strip():
                    if not item["vi"]:
                        raise ValueError(f"Empty 'vi' translation at id={idx}")
                    tok_err_vi = validate_cue_tokens(src, item["vi"])
                    if tok_err_vi:
                        raise ValueError(f"vi id={idx} {tok_err_vi}")
                    # the last attempt passes, so one stubborn line cannot fail a file; qa_check_srt.py reports it
                    if attempt < retries and KANA_RE.search(item["vi"]):
                        raise ValueError(f"vi id={idx} still contains Japanese kana")
                    if mode == "bilingual":
                        if not item["en"]:
                            raise ValueError(f"Empty 'en' translation at id={idx}")
                        tok_err_en = validate_cue_tokens(src, item["en"])
                        if tok_err_en:
                            raise ValueError(f"en id={idx} {tok_err_en}")
            return parsed
        except Exception as exc:
            last_err = str(exc)
            if attempt < retries:
                backoff = [2, 5, 10][min(attempt - 1, 2)]
                time.sleep(backoff)
    raise RuntimeError(last_err)


def generate_scene_card(
    model: str,
    game_title: str,
    glossary_text: str,
    scene_name: str,
    cues: List[Dict[str, Any]],
    cache_path: Path,
    timeout: int = 90,
) -> str:
    """Pass 1.5: generate & cache a compact whole-scene summary for cast/speaker continuity."""
    if cache_path.exists():
        cached_txt = cache_path.read_text(encoding="utf-8", errors="replace").strip()
        if cached_txt:
            return cached_txt

    transcript_lines: List[str] = []
    total_chars = 0
    for idx, c in enumerate(cues[:120], 1):
        line = f"{idx}. {c.get('src_for_llm', c['src']).replace(chr(10), ' ')}"
        if total_chars + len(line) > 6000:
            transcript_lines.append("... (truncated)")
            break
        transcript_lines.append(line)
        total_chars += len(line) + 1

    prompt = (
        f"You are analyzing a full subtitle scene from the FMV game '{game_title}' BEFORE line-by-line translation.\n"
        "Using the GAME GLOSSARY and the scene transcript below, write a compact Scene Card in plain bullet points "
        "(<= 120 words, NO markdown code fences) covering:\n"
        "- Setting & situation\n"
        "- Active characters present (name + gender from glossary)\n"
        "- Who is talking to whom & pronoun guidance (flag any uncertain/unlabelled turns as neutral)\n"
        "- Emotional tone\n\n"
        "GAME GLOSSARY:\n"
        f"{glossary_text.strip()}\n\n"
        f"SCENE FILE: {scene_name} ({len(cues)} cues)\n"
        "TRANSCRIPT:\n"
        + "\n".join(transcript_lines)
    )
    try:
        proc = subprocess.run(
            ["omp", "-p", "--no-session", "--no-tools", "--model", model, prompt],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode != 0:
            return ""
        cleaned = ANSI_RE.sub("", proc.stdout).strip()
        cleaned = re.sub(r"^Working\.\.\.\s*", "", cleaned, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"```[a-zA-Z]*\s*", "", cleaned).replace("```", "").strip()
        if len(cleaned) > 900:
            cleaned = cleaned[:900].rstrip() + "..."
        if cleaned:
            tmp = cache_path.with_suffix(".txt.tmp")
            tmp.write_text(cleaned, encoding="utf-8")
            os.replace(tmp, cache_path)
        return cleaned
    except Exception:
        return ""


def _make_ctx_entries(
    chunk: List[Dict[str, Any]], results: List[Dict[str, str]], mode: str, overlap: int
) -> List[Dict[str, str]]:
    if overlap <= 0:
        return []
    out: List[Dict[str, str]] = []
    for c, r in zip(chunk[-overlap:], results[-overlap:]):
        src_val = c.get("src_for_llm", c["src"])
        if mode == "bilingual":
            out.append({"src": src_val, "en": r["en"], "vi": r["vi"]})
        else:
            out.append({"src": src_val, "vi": r["vi"]})
    return out


def translate_chunk_with_bisect(
    model: str,
    game_title: str,
    style_text: str,
    glossary_text: str,
    source_lang: str,
    mode: str,
    dict_index: DictIndex,
    max_dict_hits: int,
    scene_name: str,
    chunk: List[Dict[str, Any]],
    prev_context: List[Dict[str, str]],
    retries: int,
    timeout: int,
    scene_card: str = "",
) -> List[Dict[str, str]]:
    chunk_text = "\n".join(c.get("src_for_llm", c["src"]) for c in chunk)
    dict_hits = dict_index.find_matches(chunk_text, max_hits=max_dict_hits)
    prompt = build_prompt(
        game_title,
        style_text,
        glossary_text,
        source_lang,
        scene_name,
        chunk,
        prev_context,
        dict_hits,
        mode=mode,
        scene_card=scene_card,
    )
    sources = [c["src"] for c in chunk]
    try:
        return call_omp(model, prompt, len(chunk), sources, mode, retries, timeout)
    except Exception as exc:
        if len(chunk) <= 5:
            raise RuntimeError(f"Chunk failed (size={len(chunk)}): {exc}") from exc
        mid = len(chunk) // 2
        left = chunk[:mid]
        right = chunk[mid:]
        left_res = translate_chunk_with_bisect(
            model,
            game_title,
            style_text,
            glossary_text,
            source_lang,
            mode,
            dict_index,
            max_dict_hits,
            scene_name,
            left,
            prev_context,
            retries,
            timeout,
            scene_card=scene_card,
        )
        mid_ctx = _make_ctx_entries(left, left_res, mode, 6)
        right_res = translate_chunk_with_bisect(
            model,
            game_title,
            style_text,
            glossary_text,
            source_lang,
            mode,
            dict_index,
            max_dict_hits,
            scene_name,
            right,
            mid_ctx,
            retries,
            timeout,
            scene_card=scene_card,
        )
        return left_res + right_res


def is_valid_cache(
    cache_path: Path, cues: List[Dict[str, Any]], mode: str
) -> Optional[List[Dict[str, str]]]:
    if not cache_path.exists():
        return None
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        items = data.get("cues")
        if not isinstance(items, list) or len(items) != len(cues):
            return None
        out: List[Dict[str, str]] = []
        for c, it in zip(cues, items):
            vi = it.get("vi", "")
            if c["src"].strip() and not vi:
                return None
            if mode == "bilingual":
                en = it.get("en", "")
                if c["src"].strip() and not en:
                    return None
                out.append({"en": en, "vi": vi})
            else:
                out.append({"vi": vi})
        return out
    except Exception:
        return None


def translate_file(
    sub_path: Path,
    out_vi_dir: Path,
    out_en_dir: Optional[Path],
    cache_dir: Path,
    game_title: str,
    style_text: str,
    glossary_text: str,
    source_lang_opt: str,
    mode: str,
    dict_index: DictIndex,
    max_dict_hits: int,
    model: str,
    chunk_size: int,
    overlap: int,
    retries: int,
    timeout: int,
    seed_context: List[Dict[str, str]],
    pre_replace_compiled: Optional[List[Tuple[re.Pattern, str]]] = None,
    use_scene_card: bool = False,
    scene_card_min_cues: int = 15,
) -> Tuple[List[Dict[str, str]], bool, int]:
    meta, cues = parse_subtitle(sub_path)
    cache_path = cache_dir / f"{sub_path.stem}.json"
    out_vi_path = out_vi_dir / sub_path.name
    out_en_path = (out_en_dir / sub_path.name) if (mode == "bilingual" and out_en_dir is not None) else None

    cached = is_valid_cache(cache_path, cues, mode)
    if cached is not None:
        if not out_vi_path.exists():
            write_subtitle(out_vi_path, meta, cues, [x["vi"] for x in cached])
        if out_en_path is not None and not out_en_path.exists():
            write_subtitle(out_en_path, meta, cues, [x["en"] for x in cached])
        return _make_ctx_entries(cues, cached, mode, overlap), True, len(cues)

    if not cues:
        write_subtitle(out_vi_path, meta, [], [])
        if out_en_path is not None:
            write_subtitle(out_en_path, meta, [], [])
        return [], False, 0

    if pre_replace_compiled:
        for c in cues:
            c["src_for_llm"] = apply_pre_normalize(c["src"], pre_replace_compiled)

    scene_card = ""
    if use_scene_card and len(cues) >= scene_card_min_cues:
        card_cache = cache_dir / f"{sub_path.stem}.scene_card.txt"
        scene_card = generate_scene_card(
            model, game_title, glossary_text, sub_path.name, cues, card_cache, timeout=min(timeout, 90)
        )

    src_lang = detect_source_lang(cues) if source_lang_opt == "auto" else source_lang_opt
    all_results: List[Dict[str, str]] = []
    prev_ctx = list(seed_context[-overlap:]) if overlap > 0 else []

    for start in range(0, len(cues), chunk_size):
        chunk = cues[start : start + chunk_size]
        res = translate_chunk_with_bisect(
            model,
            game_title,
            style_text,
            glossary_text,
            src_lang,
            mode,
            dict_index,
            max_dict_hits,
            sub_path.name,
            chunk,
            prev_ctx,
            retries,
            timeout,
            scene_card=scene_card,
        )
        all_results.extend(res)
        prev_ctx = _make_ctx_entries(chunk, res, mode, overlap)

    cache_cues = []
    for c, r in zip(cues, all_results):
        row = {
            "index": c["index"],
            "timestamp": c["timestamp"],
            "src": c["src"],
            "vi": r["vi"],
        }
        if mode == "bilingual":
            row["en"] = r["en"]
        cache_cues.append(row)

    cache_payload = {
        "file": sub_path.name,
        "format": meta.get("format", "srt"),
        "mode": mode,
        "model": model,
        "source_lang": src_lang,
        "cues": cache_cues,
    }
    tmp_cache = cache_path.with_suffix(".json.tmp")
    tmp_cache.write_text(json.dumps(cache_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_cache, cache_path)

    write_subtitle(out_vi_path, meta, cues, [x["vi"] for x in all_results])
    if out_en_path is not None:
        write_subtitle(out_en_path, meta, cues, [x["en"] for x in all_results])

    return _make_ctx_entries(cues, all_results, mode, overlap), False, len(cues)


def list_subtitle_files(in_dir: Path) -> List[Path]:
    return sorted(
        [p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS],
        key=natural_stem_key,
    )


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Chunked sliding-window FMV/game subtitle translator (.srt/.vtt/.ass) via omp -p"
    )
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--out-vi", required=True)
    ap.add_argument("--out-en", default="", help="Required when --mode bilingual; omitted for --mode vi-only")
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--mode", default="bilingual", choices=["bilingual", "vi-only"])
    ap.add_argument("--style", default="", help="Style preset (cotrang|modern|xianxia|western|korean-modern|japanese-modern) or path to .md")
    ap.add_argument("--game-title", default="", help="Game title (defaults to game_title in glossary.yaml)")
    ap.add_argument("--source-lang", default="", choices=["", "auto", *SOURCE_LANGS])
    ap.add_argument(
        "--dict",
        action="append",
        default=[],
        help="Extra dictionary file (.tsv, idiom.csv, or VietPhrase key=value .txt). Repeatable.",
    )
    ap.add_argument("--no-default-dict", action="store_true", help="Do not auto-load built-in genre dictionary")
    ap.add_argument("--max-dict-hits", type=int, default=25)
    ap.add_argument(
        "--no-pre-normalize",
        action="store_true",
        help="Disable deterministic pre-normalization of glossary pre_replace / mt_bugs before LLM calls",
    )
    ap.add_argument(
        "--scene-card",
        action="store_true",
        help="Run Pass 1.5 whole-scene summary (cast, setting & speaker turns) before translating chunks",
    )
    ap.add_argument("--scene-card-min-cues", type=int, default=15, help="Minimum cues in a file to trigger --scene-card")
    ap.add_argument("--model", default="ollama-cloud/deepseek-v4.1-flash:1017")
    ap.add_argument("--chunk-size", type=int, default=25)
    ap.add_argument("--overlap", type=int, default=6)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--only", default="", help="Comma-separated filenames to translate")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()

    if args.mode == "bilingual" and not args.out_en.strip():
        ap.error("--out-en is required when --mode is 'bilingual' (or use --mode vi-only)")

    in_dir = Path(args.input_dir)
    out_vi_dir = Path(args.out_vi)
    out_en_dir = Path(args.out_en) if (args.mode == "bilingual" and args.out_en.strip()) else None
    cache_dir = Path(args.cache_dir)
    glossary_text = Path(args.glossary).read_text(encoding="utf-8")

    all_subs = list_subtitle_files(in_dir)
    if args.only.strip():
        wanted = {x.strip() for x in args.only.split(",") if x.strip()}
        all_subs = [p for p in all_subs if p.name in wanted]

    if not all_subs:
        log("No matching subtitle files (.srt/.vtt/.ass/.ssa) found.")
        return 1

    style_arg = args.style.strip() or extract_yaml_scalar(glossary_text, "style") or "cotrang"
    game_title = args.game_title.strip() or extract_yaml_scalar(glossary_text, "game_title") or in_dir.parent.name
    source_lang_opt = args.source_lang.strip() or extract_yaml_scalar(glossary_text, "source_lang") or "auto"
    if source_lang_opt not in ("auto", *SOURCE_LANGS):
        source_lang_opt = "auto"

    # Detect corpus source language once for auto-selecting the right built-in dictionary (ZH, JA or EN)
    detected_corpus_lang = source_lang_opt
    if detected_corpus_lang == "auto":
        sample_cues: List[Dict[str, Any]] = []
        for p in all_subs[:5]:
            _, cs = parse_subtitle(p)
            sample_cues.extend(cs)
            if len(sample_cues) >= 60:
                break
        detected_corpus_lang = detect_source_lang(sample_cues)
        if detected_corpus_lang == "ja":  # a short scene may hold only kanji (了解) and would be taken for Chinese
            source_lang_opt = "ja"

    style_name, style_text, default_dict_path = resolve_style(style_arg, source_lang=detected_corpus_lang)

    dict_index = DictIndex()
    loaded_dicts: List[str] = []
    if not args.no_default_dict and default_dict_path is not None:
        cnt = dict_index.load_file(default_dict_path)
        loaded_dicts.append(f"{default_dict_path.name}({cnt})")
    for dpath_str in args.dict:
        dpath = Path(dpath_str).expanduser()
        cnt = dict_index.load_file(dpath)
        loaded_dicts.append(f"{dpath.name}({cnt})")

    pre_replace_rules = [] if args.no_pre_normalize else extract_pre_replace_rules(glossary_text)
    pre_replace_compiled = compile_pre_replace_rules(pre_replace_rules)

    out_vi_dir.mkdir(parents=True, exist_ok=True)
    if out_en_dir is not None:
        out_en_dir.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)

    groups: Dict[str, List[Path]] = {}
    for p in all_subs:
        groups.setdefault(chapter_group(p), []).append(p)

    total_files = len(all_subs)
    counter = {"done": 0, "skipped": 0, "failed": 0}
    failed_files: List[Tuple[str, str]] = []
    lock = threading.Lock()
    t0 = time.time()

    def process_chapter(ch_name: str, paths: List[Path]) -> None:
        scene_ctx: List[Dict[str, str]] = []
        for p in paths:
            st = time.time()
            try:
                tail_ctx, from_cache, cue_cnt = translate_file(
                    p,
                    out_vi_dir,
                    out_en_dir,
                    cache_dir,
                    game_title,
                    style_text,
                    glossary_text,
                    source_lang_opt,
                    args.mode,
                    dict_index,
                    args.max_dict_hits,
                    args.model,
                    args.chunk_size,
                    args.overlap,
                    args.retries,
                    args.timeout,
                    scene_ctx,
                    pre_replace_compiled=pre_replace_compiled,
                    use_scene_card=args.scene_card,
                    scene_card_min_cues=args.scene_card_min_cues,
                )
                scene_ctx = tail_ctx
                dt = time.time() - st
                with lock:
                    counter["done"] += 1
                    if from_cache:
                        counter["skipped"] += 1
                    d = counter["done"]
                tag = "CACHE" if from_cache else f"{dt:.1f}s"
                log(f"[{d}/{total_files}] {p.name} ({cue_cnt} cues, {tag})")
            except Exception as exc:
                scene_ctx = []
                with lock:
                    counter["done"] += 1
                    counter["failed"] += 1
                    failed_files.append((p.name, str(exc)))
                    d = counter["done"]
                log(f"[{d}/{total_files}] FAILED {p.name}: {exc}")

    dict_summary = ", ".join(loaded_dicts) if loaded_dicts else "none"
    log(
        f"Starting translation: game='{game_title}', mode={args.mode}, style={style_name}, "
        f"source={detected_corpus_lang}({source_lang_opt}), dicts=[{dict_summary}], "
        f"pre_replace={len(pre_replace_rules)}, scene_card={args.scene_card}, "
        f"files={total_files}, chapters={len(groups)}, workers={args.workers}, model={args.model}"
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(process_chapter, ch, paths) for ch, paths in sorted(groups.items())]
        for fut in concurrent.futures.as_completed(futs):
            fut.result()

    elapsed = time.time() - t0
    log(
        f"Finished in {elapsed:.1f}s | total={total_files}, cached={counter['skipped']}, "
        f"translated={total_files - counter['skipped'] - counter['failed']}, failed={counter['failed']}"
    )
    if failed_files:
        log("Failed files:")
        for fn, err in failed_files:
            log(f"  - {fn}: {err}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
