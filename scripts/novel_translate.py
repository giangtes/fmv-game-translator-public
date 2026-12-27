#!/usr/bin/env python3
"""Translate a novel (.txt, .epub, or a folder of .txt/.md chapters) into Vietnamese, chapter by chapter.

Prose differs from subtitles: there is no timing, a paragraph has narration and dialogue, and names, pronouns and
plot have to hold over hundreds of chapters. So chapters run in story order and every chapter leaves a memory
(summary, new names, address pairs) that the next ones read.

  prepare    read the first chapters and write <work>/glossary_draft.yaml for a person to correct
  translate  1. draft    paragraphs in chunks, with glossary, story memory and the paragraphs just before
             2. polish   (--polish) small located edits, each checked before it is applied
             3. memory   summary + names + address pairs of the chapter
             4. export   the book in the input's format, plus <work>/qa.md
  export     rebuild the book and qa.md from finished chapters without calling a model

Each chunk is saved as it finishes, so running the same command again continues where it stopped.

  python3 scripts/novel_translate.py prepare   --input book.epub --work work/ --model <model>
  python3 scripts/novel_translate.py translate --input book.epub --work work/ --model <model> \
      --glossary work/glossary.yaml --style xianxia --out book.vi.epub [--polish] [--chapters 1-5]
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import posixpath
import re
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import translate_fmv_srt as core  # noqa: E402
from story_translate import SOURCES, llm, parse_json_array, with_retries  # noqa: E402

# Per source language: characters per chunk, and the shortest believable Vietnamese/source length ratio. A paragraph
# under it almost always lost sentences.
LANGS = {
    "zh": {"name": "tiếng Trung", "chunk": 1800, "min_ratio": 1.3},
    "ja": {"name": "tiếng Nhật", "chunk": 2200, "min_ratio": 0.8},
    "ko": {"name": "tiếng Hàn", "chunk": 2200, "min_ratio": 0.8},
    "en": {"name": "tiếng Anh", "chunk": 5000, "min_ratio": 0.5},
}
RATIO_MIN_CHARS = 30
TAIL = 4               # paragraphs of the previous chunk shown for continuity
RECENT = 3             # chapters whose full summary is shown; older ones give one line each
OLD_SUMMARY_CHARS = 3000
SPLIT_CHARS = 8000     # chapter size for a .txt without chapter headings
HANGUL = re.compile(r"[가-힣]")
MARK = re.compile(r"⟦\d+⟧")
UNIT = re.compile(r"^\s*\[\[(\d+)\]\][ \t]*", re.M)
NUM = r"[0-9０-９一二三四五六七八九十百千零〇两兩]+"
HEADING = re.compile(
    rf"^(?:第\s*{NUM}\s*[章回话話节節卷幕部]|제\s*\d+\s*[장화]|\d+\s*화(?:\s|$)|(?:chapter|part|book)\s+(?:\d+|[ivxlc]+)\b|chương\s+\d+|"
    r"(?:序章|序幕|楔子|引子|尾声|终章|終章|番外|後書き|あとがき|プロローグ|エピローグ|prologue|epilogue)(?![ぁ-ん]))", re.I)


# ---------------------------------------------------------------- reading
def decode(data: bytes, encoding: str = "") -> str:
    if encoding:
        return data.decode(encoding)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:  # Shift_JIS shows real hiragana; GBK read as cp932 does not
        text = data.decode("cp932")
        wide = [c for c in text if not c.isascii()]
        if wide and len(core.HIRAGANA_RE.findall(text)) / len(wide) >= 0.1:
            return text
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("gb18030")
    except UnicodeDecodeError:
        raise SystemExit("unknown text encoding: pass --encoding (e.g. big5, cp949, cp1252)")


def detect_lang(text: str) -> str:
    sample = re.sub(r"\s+", "", text[:20000])
    if sample and len(HANGUL.findall(sample)) / len(sample) >= 0.2:
        return "ko"
    return core.detect_source_lang([{"src": sample}])


def paragraphs(text: str) -> list[str]:
    lines = [ln.strip(" \t\u3000") for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    blocks = [b.split("\n") for b in re.split(r"\n{2,}", "\n".join(lines).strip()) if b.strip()]
    full = [ln for ln in lines if ln]
    # English plain-text books wrap a paragraph over many short lines; Chinese and Japanese ones use a line each
    if full and len(blocks) > 1 and len(full) / len(blocks) >= 1.5 and max(map(len, full)) <= 90 and detect_lang(text) == "en":
        return [" ".join(b) for b in blocks]
    return full


def is_heading(par: str) -> bool:
    return len(par) <= 60 and bool(HEADING.match(par))


def split_chapters(pars: list[str]) -> list[list[str]]:
    if sum(map(is_heading, pars)) >= 2:
        out: list[list[str]] = []
        for p in pars:
            if is_heading(p) or not out:
                out.append([])
            out[-1].append(p)
        return out
    out, size = [[]], 0
    for p in pars:
        if size + len(p) > SPLIT_CHARS and out[-1]:
            out.append([])
            size = 0
        out[-1].append(p)
        size += len(p)
    return [c for c in out if c]


# ---- epub: the markup is never re-serialised. A document is cut into tags and text; a unit is the run of text and
# inline tags between two block tags, and only that run is replaced, so everything else stays byte for byte.
TOKEN = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<(script|style|svg|math)\b[^>]*(?<!/)>.*?</\1\s*>|<[^>]+>|[^<]+", re.S | re.I)
INLINE = {"a", "abbr", "acronym", "b", "bdi", "bdo", "big", "cite", "code", "del", "dfn", "em", "font", "i", "img", "ins",
          "kbd", "mark", "q", "rb", "rp", "rt", "ruby", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "tt",
          "u", "var", "wbr"}
TAG_NAME = re.compile(r"</?\s*(?:[\w-]+:)?([\w-]+)")
RUBY = re.compile(r"<ruby\b[^>]*>(.*?)</ruby\s*>", re.S | re.I)
ANY_TAG = re.compile(r"<[^>]+>")


def flatten_ruby(doc: str) -> str:
    """<ruby>結衣<rt>ゆい</rt></ruby> -> 結衣（ゆい）: the reading tells the model how a name is said."""
    def one(m: re.Match) -> str:
        inner = re.sub(r"<rp\b[^>]*>.*?</rp\s*>", "", m.group(1), flags=re.S | re.I)
        reading = "".join(ANY_TAG.sub("", r) for r in re.findall(r"<rt\b[^>]*>(.*?)</rt\s*>", inner, re.S | re.I)).strip()
        base = ANY_TAG.sub("", re.sub(r"<rt\b[^>]*>.*?</rt\s*>", "", inner, flags=re.S | re.I)).strip()
        return f"{base}（{reading}）" if reading else base
    return RUBY.sub(one, doc)


def epub_units(doc: str) -> tuple[list[str], list[dict]]:
    """Return (tokens, units); a unit is {first, last, src, tags}: token range, text with ⟦n⟧ for inner tags, the tags."""
    tokens = [m.group(0) for m in TOKEN.finditer(doc)]
    units: list[dict] = []
    run: list[int] = []

    def close() -> None:
        text_at = [i for i in run if not tokens[i].startswith("<") and html.unescape(tokens[i]).strip()]
        if text_at:
            first, last = text_at[0], text_at[-1]
            src, tags = "", []
            for i in range(first, last + 1):
                if not tokens[i].startswith("<"):
                    src += re.sub(r"\s+", " ", html.unescape(tokens[i]))
                elif i > first and tokens[i - 1].startswith("<"):
                    tags[-1] += tokens[i]
                else:
                    tags.append(tokens[i])
                    src += f"⟦{len(tags)}⟧"
            if re.search(r"\w", MARK.sub("", src)):
                units.append({"first": first, "last": last, "src": src.strip(), "tags": tags})
        run.clear()

    in_body = False
    for i, tok in enumerate(tokens):
        name = TAG_NAME.match(tok)
        name = name.group(1).lower() if name else ""
        if name == "body":
            close()
            in_body = not tok.startswith("</")
        elif not in_body:
            continue
        elif tok.startswith("<") and name not in INLINE:
            close()
        else:
            run.append(i)
    close()
    return tokens, units


def epub_fill(tokens: list[str], units: list[dict], texts: list[str]) -> str:
    out = list(tokens)
    for u, vi in zip(units, texts):
        body = html.escape(vi, quote=False)
        for n, tag in enumerate(u["tags"], 1):
            body = body.replace(f"⟦{n}⟧", tag)
        out[u["first"]] = body
        for i in range(u["first"] + 1, u["last"] + 1):
            out[i] = ""
    return "".join(out)


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class Epub:
    def __init__(self, path: Path) -> None:
        self.zip = zipfile.ZipFile(path)
        names = set(self.zip.namelist())
        enc = self.zip.read("META-INF/encryption.xml").decode("utf-8", "replace") if "META-INF/encryption.xml" in names else ""
        if "META-INF/rights.xml" in names or re.search(r'URI="[^"]+\.x?html?"', enc, re.I):
            raise SystemExit("this epub is DRM-protected; use a DRM-free copy")
        box = ET.fromstring(self.zip.read("META-INF/container.xml"))
        self.opf = next(e.get("full-path") for e in box.iter() if local(e.tag) == "rootfile")
        root = ET.fromstring(self.zip.read(self.opf))
        items = {e.get("id"): e for e in root.iter() if local(e.tag) == "item"}

        def member(item) -> str:
            return posixpath.normpath(posixpath.join(posixpath.dirname(self.opf), urllib.parse.unquote(item.get("href"))))
        self.toc = [member(e) for e in items.values()
                    if "nav" in (e.get("properties") or "").split() or e.get("media-type") == "application/x-dtbncx+xml"]
        self.docs: dict[str, tuple[list[str], list[dict]]] = {}
        for ref in (e for e in root.iter() if local(e.tag) == "itemref"):
            item = items.get(ref.get("idref"))
            if item is None or member(item) in self.toc or member(item) not in names:
                continue
            tokens, units = epub_units(flatten_ruby(self.zip.read(member(item)).decode("utf-8-sig")))
            if units:
                self.docs[member(item)] = (tokens, units)

    def chapters(self) -> list[dict]:
        return [{"name": n, "paras": [u["src"] for u in units]} for n, (_, units) in self.docs.items()]

    def write(self, out: Path, done: dict[str, list[str]]) -> list[str]:
        """Write the translated book; return table-of-contents labels that no translated heading matched."""
        labels = {}
        for name, texts in done.items():
            for u, vi in zip(self.docs[name][1], texts):
                labels.setdefault(re.sub(r"\s+", "", MARK.sub("", u["src"])), MARK.sub("", vi))
        missing: list[str] = []

        def label(m: re.Match) -> str:
            src = html.unescape(m.group(2)).strip()
            vi = labels.get(re.sub(r"\s+", "", src))
            if vi is None:
                if re.search(r"\w", src):
                    missing.append(src)
                return m.group(0)
            return m.group(1) + html.escape(vi, quote=False) + m.group(3)

        tmp = out.with_name(out.name + ".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")  # must be first and uncompressed
            for info in self.zip.infolist():
                name = info.filename
                if name == "mimetype" or info.is_dir():
                    continue
                data = self.zip.read(name)
                if name in done:
                    data = to_vietnamese_page(epub_fill(*self.docs[name], done[name])).encode("utf-8")
                elif name in self.toc:
                    text = flatten_ruby(data.decode("utf-8-sig"))
                    text = re.sub(r"(<(?:\w+:)?(?:a|text)\b[^>]*>)([^<]+)(</)", label, text)
                    data = to_vietnamese_page(text).encode("utf-8")
                elif name == self.opf:
                    text = data.decode("utf-8-sig")
                    text = re.sub(r"(<dc:language\b[^>]*>)[^<]*(<)", r"\1vi\2", text, count=1)
                    data = re.sub(r'\s+page-progression-direction="rtl"', "", text).encode("utf-8")
                elif name.lower().endswith(".css"):
                    data = horizontal(data.decode("utf-8", "surrogateescape")).encode("utf-8", "surrogateescape")
                z.writestr(info, data, zipfile.ZIP_DEFLATED)
        os.replace(tmp, out)
        return missing


def horizontal(css: str) -> str:
    """Japanese books are often set in vertical lines, which Vietnamese cannot be read in."""
    return re.sub(r"((?:-\w+-)?writing-mode\s*:\s*)(?:vertical-\w+|tb-rl)", r"\1horizontal-tb", css)


def to_vietnamese_page(doc: str) -> str:
    head, sep, rest = doc.partition("<body")
    head = re.sub(r'(<html\b[^>]*?\slang=")[^"]*', r"\1vi", re.sub(r'(<html\b[^>]*?\sxml:lang=")[^"]*', r"\1vi", head))
    return horizontal(head) + sep + rest


def load_book(path: Path, encoding: str) -> tuple[list[dict], Epub | None]:
    if path.is_dir():
        files = sorted((p for p in path.iterdir() if p.suffix.lower() in (".txt", ".md")), key=core.natural_stem_key)
        chapters = [{"name": p.name, "paras": paragraphs(decode(p.read_bytes(), encoding))} for p in files]
        return [c for c in chapters if c["paras"]], None
    if path.suffix.lower() == ".epub":
        book = Epub(path)
        return book.chapters(), book
    pars = paragraphs(decode(path.read_bytes(), encoding))
    return [{"name": f"{i:04d}", "paras": c} for i, c in enumerate(split_chapters(pars), 1)], None


# ---------------------------------------------------------------- memory
def digest(paras: list[str]) -> str:
    return hashlib.sha256("\n".join(paras).encode()).hexdigest()[:16]


def save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def recall(before: list[dict], glossary: str) -> dict:
    """Story memory from the finished chapters before the current one. Rebuilt every time, so redoing a chapter
    cannot leave stale facts behind. The first rendering of a name wins; the newest address pair wins."""
    terms: dict[str, dict] = {}
    address: dict[tuple[str, str], dict] = {}
    summaries = []
    for ch in before:
        mem = ch.get("memory") or {}
        for t in mem.get("terms", []):
            if t["src"] not in glossary:  # the reviewed glossary already decides it
                terms.setdefault(t["src"], t)
        for a in mem.get("address", []):
            address[(a["from"], a["to"])] = dict(a, chapter=ch["no"])
        if mem:
            summaries.append((ch["no"], mem["brief"], mem["summary"]))
    old = "\n".join(f"- Chương {n}: {brief}" for n, brief, _ in summaries[:-RECENT])
    if len(old) > OLD_SUMMARY_CHARS:  # keep the start of the book and the newest part
        old = old[:OLD_SUMMARY_CHARS // 3] + "\n- (…)\n" + old[-OLD_SUMMARY_CHARS * 2 // 3:].split("\n", 1)[-1]
    recent = "\n".join(f"- Chương {n}: {s}" for n, _, s in summaries[-RECENT:])
    return {"terms": terms, "address": list(address.values()), "story": "\n".join(x for x in (old, recent) if x)}


def memory_blocks(mem: dict, text: str) -> list[str]:
    parts = []
    if mem["story"]:
        parts += ["## TRUYỆN ĐẾN TRƯỚC CHƯƠNG NÀY (để hiểu mạch, không chép lại)", mem["story"], ""]
    if mem["address"]:
        parts += ["## XƯNG HÔ GẦN NHẤT ĐÃ DÙNG (bảng trong glossary thắng nếu khác)",
                  *(f"- {a['from']} → {a['to']}: xưng {a['self']}, gọi {a['other']} (chương {a['chapter']})" for a in mem["address"][-40:]), ""]
    hits = [t for s, t in mem["terms"].items() if s in text]
    if hits:
        parts += ["## TÊN VÀ THUẬT NGỮ ĐÃ DỊCH Ở CHƯƠNG TRƯỚC (dùng lại y nguyên)",
                  *(f"- {t['src']} => {t['vi']}" + (f" ({t['note']})" if t.get("note") else "") for t in hits), ""]
    return parts


def valid_memory(raw: str, paras: list[str], vis: list[str]) -> dict:
    text = re.sub(r"```(?:json)?", "", raw)
    data = json.loads(text[text.index("{"):text.rindex("}") + 1])

    def rows(key: str, need: tuple) -> list[dict]:
        return [{k: str(v).strip() for k, v in r.items() if v is not None} for r in data.get(key) or []
                if isinstance(r, dict) and all(str(r.get(k) or "").strip() for k in need)]
    summary, brief = str(data.get("summary") or "").strip(), str(data.get("brief") or "").strip()
    if not summary or not brief:
        raise ValueError("thiếu 'summary' hoặc 'brief'")
    # Only proper names are carried forward. Models also list ordinary words and forms of address (公子 => chưởng quầy),
    # which are right in one scene and wrong in the next; a name is capitalised and really stands in both texts.
    src, vi = "\n".join(paras), "\n".join(vis)
    terms = [t for t in rows("terms", ("src", "vi")) if t["vi"][0].isupper() and t["src"] in src and t["vi"] in vi]
    for t in terms:  # 結衣（ゆい） carries its reading once; later chapters only have 結衣
        t["src"] = re.sub(r"（[ぁ-ゖァ-ヺー]+）$", "", t["src"])
    return {"summary": summary[:1200], "brief": brief[:250], "terms": terms,
            "address": rows("address", ("from", "to", "self", "other"))}


# ---------------------------------------------------------------- translating
def chunks(paras: list[str], limit: int) -> list[tuple[int, int]]:
    out, start, size = [], 0, 0
    for i, p in enumerate(paras):
        if i > start and size + len(p) > limit:
            out.append((start, i))
            start, size = i, 0
        size += len(p)
    return out + [(start, len(paras))]


def problems(src: str, vi: str, lang: str) -> str | None:
    """What makes a translated paragraph unacceptable, or None."""
    if not vi:
        return "bị bỏ trống"
    if MARK.findall(src) != MARK.findall(vi):
        return f"dấu ⟦n⟧ phải đủ và đúng thứ tự {MARK.findall(src)}, nhận được {MARK.findall(vi)}"
    script = SOURCES[lang]["script"] if lang in SOURCES else None
    if script and re.search(script, vi):
        return f"còn sót {SOURCES[lang]['leak']}: {''.join(re.findall(script, vi))[:12]}"
    if len(src) >= RATIO_MIN_CHARS and len(vi) < len(src) * LANGS[lang]["min_ratio"]:
        return "ngắn bất thường so với bản gốc, có thể đã lược bớt"
    return None


def force_marks(src: str, vi: str) -> str:
    """Last resort: keep every inline tag of the source, in order, so the epub page stays well-formed."""
    return MARK.sub("", vi).rstrip() + "".join(MARK.findall(src))


def parse_units(raw: str, ids: list[int]) -> dict[int, str]:
    """Read "[[12]] text" blocks. Prose is full of quotes and line breaks, which models often fail to escape in JSON."""
    parts = UNIT.split(raw)
    got = {int(parts[i]): re.sub(r"\s*\n\s*", " ", parts[i + 1]).strip() for i in range(1, len(parts) - 1, 2)}
    if sorted(got) != ids:
        raise ValueError(f"thiếu đoạn {sorted(set(ids) - set(got))[:8]}, thừa đoạn {sorted(set(got) - set(ids))[:8]}")
    return got


class Translator:
    def __init__(self, args, lang: str, work: Path) -> None:
        self.args, self.lang, self.logs = args, lang, work / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.glossary = args.glossary.read_text(encoding="utf-8") if args.glossary else ""
        style_name = args.style or core.extract_yaml_scalar(self.glossary, "style") or ("japanese-modern" if lang == "ja" else "modern")
        _, style, dict_path = core.resolve_style(style_name, source_lang=lang)
        self.style = style + "\n\n" + (core.STYLES_DIR / "novel.md").read_text(encoding="utf-8")
        self.dict = core.DictIndex()
        for p in ([dict_path] if dict_path and lang != "ko" else []) + args.dict:
            self.dict.load_file(p)

    def ask(self, prompt: str, tag: str, model: str = "") -> str:
        return llm(model or self.args.model, prompt, self.args.timeout, self.logs, tag)

    def head(self, role: str) -> list[str]:
        return [f"{role} Bản gốc: {LANGS[self.lang]['name']}. Bản dịch: tiếng Việt.", "", "## STYLE GUIDE", self.style, "",
                "## GLOSSARY", self.glossary.strip() or "(chưa có)", ""]

    def draft(self, no: int, paras: list[str], start: int, end: int, before: list[tuple[str, str]], mem: dict) -> list[str]:
        text = "\n".join(paras[start:end])
        ids = list(range(start + 1, end + 1))
        parts = self.head("Bạn là dịch giả văn học, dịch tiểu thuyết.") + memory_blocks(mem, text)
        if self.lang == "ja":
            parts += [*core.JA_SOURCE_NOTES, ""]
        hits = self.dict.find_matches(text, max_hits=25)
        if hits:
            parts += ["## TỪ ĐIỂN (chỉ là gợi ý, chọn nghĩa theo ngữ cảnh)", *(f"- {t} => {h}" for t, h in hits), ""]
        if before:
            parts += ["## NGAY TRƯỚC ĐOẠN NÀY (đã dịch, chỉ để nối giọng và xưng hô)", *(f"{s}\n→ {v}" for s, v in before), ""]
        parts += [
            "## YÊU CẦU",
            "Dịch trọn vẹn từng đoạn dưới đây thành văn tiếng Việt tự nhiên. Không tóm tắt, không bỏ câu, không thêm lời bình.",
            "Mỗi đoạn bản gốc cho đúng một đoạn bản dịch, giữ nguyên số [[n]] ở đầu đoạn. Không gộp, không tách, không đổi chỗ.",
            "Xác định ai đang nói và nói với ai trước khi chọn xưng hô.",
            *(["Dấu ⟦n⟧ là định dạng: giữ đủ, đúng thứ tự, đặt vào chỗ tương ứng trong câu."] if MARK.search(text) else []),
            "Chỉ xuất các đoạn đã dịch, dạng:", "[[số]] bản dịch", "",
            f"## CHƯƠNG {no}, CẦN DỊCH", *(f"[[{i}]] {paras[i - 1]}" for i in ids)]
        prompt = "\n".join(parts)
        best: dict[int, str] = {}
        err = ""
        for attempt in range(1, self.args.retries + 1):
            note = f"\n\nLẦN TRƯỚC LỖI: {err}. Sửa đúng lỗi này và xuất lại toàn bộ các đoạn." if err else ""
            try:
                got = parse_units(self.ask(prompt + note, f"draft_{no:04d}_{start + 1}"), ids)
            except (ValueError, subprocess.TimeoutExpired) as exc:
                err = str(exc)[-300:]
                continue
            except RuntimeError:  # the model call itself failed (quota, login, network): a smaller chunk would not help
                if attempt == self.args.retries:
                    raise
                time.sleep(5 * attempt)
                continue
            best = got
            bad = {i: p for i in ids if (p := problems(paras[i - 1], got[i], self.lang))}
            if not bad:
                return [got[i] for i in ids]
            err = "; ".join(f"đoạn {i} {p}" for i, p in list(bad.items())[:5])
        if end - start > 1:  # a smaller piece is easier to get right
            mid = (start + end) // 2
            left = self.draft(no, paras, start, mid, before, mem)
            tail = list(zip(paras[start:mid], left))[-TAIL:]
            return left + self.draft(no, paras, mid, end, tail, mem)
        if not best.get(ids[0]):
            raise RuntimeError(f"chương {no} đoạn {ids[0]}: {err}")
        src, vi = paras[start], best[ids[0]]  # keep it and let qa.md report what is wrong
        return [vi if MARK.findall(src) == MARK.findall(vi) else force_marks(src, vi)]

    def polish(self, no: int, paras: list[str], vis: list[str], start: int, end: int, mem: dict) -> list[dict]:
        prompt = "\n".join(self.head("Bạn là biên tập viên văn học, soát bản dịch tiểu thuyết.") + memory_blocks(mem, "\n".join(paras[start:end])) + [
            "## BẢN DỊCH CẦN SOÁT", *(f"[[{i + 1}]] {paras[i]}\n→ {vis[i]}" for i in range(start, end)), "",
            "## QUY TẮC",
            "Chỉ sửa LỖI THẬT: sai hoặc thiếu nghĩa, xưng hô sai hoặc không nhất quán, sai tên trong glossary, câu gượng hay sai ngữ pháp. "
            "Không sửa vì sở thích. Không viết lại cả đoạn.",
            'Xuất DUY NHẤT một mảng JSON: {"id": số đoạn, "find": "cụm từ chép nguyên văn từ bản dịch", "replace": "cụm từ thay thế", "reason": "lý do ngắn"}. '
            "'find' phải ngắn và chỉ xuất hiện một lần trong đoạn. Không có gì cần sửa thì trả về []."])
        edits = with_retries(lambda err: parse_json_array(self.ask(
            prompt + (f"\nLẦN TRƯỚC LỖI: {err}" if err else ""), f"polish_{no:04d}_{start + 1}", self.args.polish_model)), self.args.retries)
        return [e for e in edits if isinstance(e, dict)]

    def remember(self, no: int, paras: list[str], vis: list[str]) -> dict:
        prompt = "\n".join([
            f"Bạn ghi sổ tay cho dịch giả một bộ tiểu thuyết ({LANGS[self.lang]['name']} → tiếng Việt). Đọc chương vừa dịch và ghi những gì các chương sau cần. "
            "Chỉ ghi điều có trong văn bản, không suy đoán.", "", "## GLOSSARY ĐÃ CÓ", self.glossary.strip() or "(chưa có)", "",
            f"## CHƯƠNG {no} (gốc → dịch)", *(f"{s}\n→ {v}" for s, v in zip(paras, vis)), "",
            "## XUẤT DUY NHẤT MỘT ĐỐI TƯỢNG JSON",
            '{"brief": "một câu dưới 25 từ", "summary": "tối đa 120 từ: sự kiện, ai biết điều gì, quan hệ thay đổi ra sao, cảnh cuối đang ở đâu",',
            ' "terms": [{"src": "tên riêng chép y nguyên bản gốc", "vi": "tên chép y nguyên từ bản dịch, viết hoa", "note": "giới tính, vai trò"}],',
            ' "address": [{"from": "người nói (tên Việt)", "to": "người nghe", "self": "tự xưng", "other": "gọi người kia"}]}',
            "'terms' chỉ gồm tên người, địa danh, tổ chức, chiêu thức mà glossary chưa có, tối đa 25; không ghi từ thường hay từ xưng hô. 'address' chỉ gồm cặp có nói chuyện trong chương, tối đa 15. "
            "Escape dấu ngoặc kép bên trong chuỗi."])
        return with_retries(lambda err: valid_memory(self.ask(prompt + (f"\nLẦN TRƯỚC LỖI: {err}" if err else ""), f"memory_{no:04d}",
                                                              self.args.memory_model), paras, vis), self.args.retries)


def apply_edits(paras: list[str], vis: list[str], edits: list[dict], lang: str, first: int, last: int) -> tuple[list[str], list[dict]]:
    """Apply located edits to paragraphs first..last (1-based), dropping any that is ambiguous or does damage."""
    out, applied = list(vis), []
    for e in edits:
        find, new = str(e.get("find") or ""), str(e.get("replace") or "")
        try:
            i = int(e["id"]) - 1
        except (KeyError, TypeError, ValueError):
            continue
        if not first - 1 <= i <= last - 1 or not find.strip() or find == new or out[i].count(find) != 1:
            continue
        if len(find) - len(new) > max(20, len(find) // 2):  # an edit that mostly deletes is an omission
            continue
        vi = out[i].replace(find, new)
        if problems(paras[i], vi, lang) and not problems(paras[i], out[i], lang):
            continue
        out[i] = vi
        applied.append({"id": i + 1, "find": find, "replace": new, "reason": str(e.get("reason") or "")})
    return out, applied


# ---------------------------------------------------------------- report and output
def glossary_pairs(glossary: str) -> list[tuple[str, str]]:
    pairs = re.findall(r'-\s*cn:\s*"([^"<]+)".*\n(?:\s+(?!vi:)[\w]+:.*\n)*\s+vi:\s*"([^"<]+)"', glossary)
    return [(cn.strip(), re.split(r"\s*[(;/]", vi)[0].strip()) for cn, vi in pairs]


def report(done: list[dict], glossary: str, lang: str, missing_toc: list[str]) -> str:
    names = glossary_pairs(glossary)
    lines, first_vi = [], {}
    for ch in done:
        for i, (s, v) in enumerate(zip(ch["src"], ch["vi"]), 1):
            flags = [p] if (p := problems(s, v, lang)) else []
            low = v.lower()
            flags += [f"thiếu tên '{vi}' ({cn})" for cn, vi in names if cn in s and not any(w in low for w in vi.lower().split())]
            if v and i > 1 and len(v) > 40 and v == ch["vi"][i - 2] and s != ch["src"][i - 2]:
                flags.append("trùng nguyên văn với đoạn trước")
            lines += [f"- chương {ch['no']} đoạn {i}: {f} — {v[:90]}" for f in flags]
        for t in (ch.get("memory") or {}).get("terms", []):
            seen = first_vi.setdefault(t["src"], (t["vi"], ch["no"]))
            if seen[0].lower() != t["vi"].lower():
                lines.append(f"- chương {ch['no']}: '{t['src']}' dịch là '{t['vi']}', chương {seen[1]} dịch là '{seen[0]}'")
    lines += [f"- mục lục chưa dịch được: {x}" for x in missing_toc]
    learned = [f"- {s} => {v} (chương {n})" for s, (v, n) in first_vi.items() if s not in glossary]
    return "\n".join([f"# QA: {len(done)} chương, {len(lines)} chỗ cần xem", "", *lines, "",
                      "## Tên máy tự đặt, nên soát rồi đưa vào glossary", "", *learned, ""])


def export(args, chapters: list[dict], book: Epub | None, done: list[dict], lang: str, glossary: str) -> None:
    missing: list[str] = []
    if args.out and done:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if book:
            missing = book.write(args.out, {c["name"]: c["vi"] for c in done})
        elif args.input.is_dir():
            args.out.mkdir(exist_ok=True)
            for c in done:
                (args.out / c["name"]).write_text("\n\n".join(c["vi"]) + "\n", encoding="utf-8")
        else:
            args.out.write_text("\n\n\n".join("\n\n".join(c["vi"]) for c in done) + "\n", encoding="utf-8")
        print(f"wrote {args.out} ({len(done)}/{len(chapters)} chapters translated)")
    (args.work / "qa.md").write_text(report(done, glossary, lang, missing), encoding="utf-8")
    print(f"wrote {args.work / 'qa.md'}")


def load_done(work: Path, no: int, paras: list[str]) -> dict | None:
    """The saved state of a chapter, unless its source text has changed since."""
    path = work / "chapters" / f"{no:04d}.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    return data if data and data["hash"] == digest(paras) else None


def prepare(args, chapters: list[dict], lang: str) -> None:
    rows: dict[str, dict] = {}
    logs = args.work / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    name_rule = {"zh": "âm Hán-Việt", "ja": "romaji Hepburn, họ trước", "ko": "chữ La-tinh, họ trước", "en": "giữ nguyên tên gốc"}[lang]
    for no, ch in enumerate(chapters[:args.prepare_chapters], 1):
        for start, end in chunks(ch["paras"], 12000):
            known = "; ".join(f"{r['src']} = {r['vi']}" for r in rows.values())
            prompt = "\n".join([
                f"Lập bảng tên cho dịch giả tiểu thuyết {LANGS[lang]['name']} → tiếng Việt. Liệt kê nhân vật, địa danh, tổ chức, chiêu thức và thuật ngữ riêng của truyện "
                f"trong đoạn dưới. Tên người: {name_rule}. Không chắc giới tính thì ghi UNKNOWN.",
                f"Đã có, chỉ liệt kê lại nếu cần sửa giới tính: {known or '(chưa có)'}", "",
                "\n".join(ch["paras"][start:end]), "",
                'Xuất DUY NHẤT mảng JSON: {"src": "chép y nguyên bản gốc", "vi": "cách dịch", "kind": "character|term", "gender": "MALE|FEMALE|UNKNOWN", "note": "vai trò hoặc nghĩa, dưới 12 từ"}.'])
            for r in with_retries(lambda err: parse_json_array(llm(args.model, prompt + (f"\nLẦN TRƯỚC LỖI: {err}" if err else ""),
                                                                   args.timeout, logs, f"prepare_{no}_{start}")), args.retries):
                if isinstance(r, dict) and r.get("src") and r.get("vi"):
                    old = rows.setdefault(str(r["src"]), {k: str(r.get(k) or "") for k in ("src", "vi", "kind", "gender", "note")})
                    if old["gender"] in ("", "UNKNOWN") and r.get("gender"):
                        old["gender"] = str(r["gender"])
        print(f"chapter {no}: {len(rows)} names so far", flush=True)

    def q(s: str) -> str:
        return json.dumps(s.replace('"', "'"), ensure_ascii=False)
    people = [r for r in rows.values() if r["kind"] == "character"]
    out = [f'game_title: {q(args.title or args.input.stem)}', 'style: ""   # cotrang | xianxia | modern | western | korean-modern | japanese-modern',
           f"source_lang: {lang}", "", "# Bản nháp do máy lập: soát lại tên, giới tính rồi lưu thành glossary.yaml", "characters:"]
    for r in people:
        out += [f"  - cn: {q(r['src'])}", f"    gender: {r['gender'] or 'UNKNOWN'}", f"    vi: {q(r['vi'])}", f"    role: {q(r['note'])}"]
    out += ["", "# Xưng hô theo cặp và theo giai đoạn; càng đủ thì truyện càng nhất quán",
            "relationships: []   # - {from: A, to: B, vi_self: ta, vi_other: nàng, note: \"từ chương 12: anh / em\"}",
            "", "# Đại từ lời kể dùng cho từng nhân vật", 'narration: ""   # vd. "ngôi ba; Lâm Phong = hắn, Tô Uyển = nàng"', "", "terms:"]
    out += [f"  - {{src: {q(r['src'])}, vi: {q(r['vi'])}, note: {q(r['note'])}}}" for r in rows.values() if r["kind"] != "character"]
    path = args.work / "glossary_draft.yaml"
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"wrote {path}: correct it, then pass it to translate with --glossary")


def chapter_set(spec: str, total: int) -> set[int]:
    if not spec:
        return set(range(1, total + 1))
    out: set[int] = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out |= set(range(int(a), int(b or a) + 1))
    return out


def translate(args, chapters: list[dict], lang: str) -> None:
    tr = Translator(args, lang, args.work)
    folder = args.work / "chapters"
    folder.mkdir(exist_ok=True)
    wanted, redo = chapter_set(args.chapters, len(chapters)), chapter_set(args.redo, len(chapters)) if args.redo else set()
    before: list[dict] = []
    for no, ch in enumerate(chapters, 1):
        paras = ch["paras"]
        state = load_done(args.work, no, paras)
        if no in redo:
            state = None
        if no in wanted | redo and not (state and state.get("memory") and (state["polished"] or not args.polish)):
            mem = recall(before, tr.glossary)
            state = state or {"no": no, "name": ch["name"], "hash": digest(paras), "src": paras, "vi": [], "polished": False, "edits": [], "memory": None}
            path = folder / f"{no:04d}.json"
            limit = args.chunk_chars or LANGS[lang]["chunk"]
            start = len(state["vi"])
            for a, b in chunks(paras[start:], limit) if start < len(paras) else []:
                a, b = a + start, b + start
                prev = list(zip(paras[:a], state["vi"]))[-TAIL:]
                state["vi"] += tr.draft(no, paras, a, b, prev, mem)
                save(path, state)
            if args.polish and not state["polished"]:
                for a, b in chunks(paras, limit * 2):
                    state["vi"], ok = apply_edits(paras, state["vi"], tr.polish(no, paras, state["vi"], a, b, mem), lang, a + 1, b)
                    state["edits"] += ok
                state["polished"], state["memory"] = True, None
                save(path, state)
            if not state["memory"]:
                state["memory"] = tr.remember(no, paras, state["vi"])
            save(path, state)
            print(f"[{no}/{len(chapters)}] {ch['name']}: {len(paras)} paragraphs, {len(state['edits'])} edits", flush=True)
        if state and state.get("memory"):
            before.append(state)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["prepare", "translate", "export"])
    ap.add_argument("--input", type=Path, required=True, help=".txt, .epub, or a folder with one .txt/.md per chapter")
    ap.add_argument("--work", type=Path, required=True, help="working folder: saved chapters, logs, qa.md")
    ap.add_argument("--out", type=Path, help="translated book (a folder when --input is one)")
    ap.add_argument("--model", default="ollama-cloud/deepseek-v4.1-flash:1017", help="omp model, or claude-* for the Claude CLI")
    ap.add_argument("--polish-model", default="", help="model for --polish (default: --model)")
    ap.add_argument("--memory-model", default="", help="model for chapter memory (default: --model)")
    ap.add_argument("--glossary", type=Path)
    ap.add_argument("--style", default="", help="genre style preset or .md path (default: glossary's style)")
    ap.add_argument("--dict", type=Path, action="append", default=[], help="extra dictionary (.tsv, .csv, VietPhrase .txt)")
    ap.add_argument("--source-lang", default="auto", choices=["auto", *LANGS])
    ap.add_argument("--encoding", default="", help="text encoding when it cannot be detected, e.g. big5")
    ap.add_argument("--title", default="")
    ap.add_argument("--polish", action="store_true", help="second pass: small located edits, checked before applying")
    ap.add_argument("--chapters", default="", help="only these chapters, e.g. 1-5,8")
    ap.add_argument("--redo", default="", help="translate these chapters again from scratch")
    ap.add_argument("--prepare-chapters", type=int, default=10)
    ap.add_argument("--chunk-chars", type=int, default=0)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()

    chapters, book = load_book(args.input, args.encoding)
    if not chapters:
        raise SystemExit("no text found")
    if args.out and args.out.resolve() == args.input.resolve():
        raise SystemExit("--out must differ from --input")
    args.work.mkdir(parents=True, exist_ok=True)
    glossary = args.glossary.read_text(encoding="utf-8") if args.glossary else ""
    lang = args.source_lang if args.source_lang != "auto" else detect_lang("\n".join(p for c in chapters[:5] for p in c["paras"]))
    print(f"{args.input.name}: {len(chapters)} chapters, {sum(len(p) for c in chapters for p in c['paras'])} characters, source {lang}", flush=True)
    if args.command == "prepare":
        prepare(args, chapters, lang)
        return 0
    if args.command == "translate":
        translate(args, chapters, lang)
    done = [d for no, c in enumerate(chapters, 1) if (d := load_done(args.work, no, c["paras"])) and len(d["vi"]) == len(c["paras"])]
    export(args, chapters, book, done, lang, glossary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
