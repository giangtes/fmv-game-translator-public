#!/usr/bin/env python3
"""Story-ordered zh/ko/ja->vi subtitle translation for YooAsset FMV games (pilot pipeline).

Stages, all cached under --out-dir/<model-slug>/:
  1. order   follow StoryLine.csv so each scene knows the scene that leads into it
             (same branch) and the designer's descriptions of the steps in between.
  2. bible   one call per chapter: plot summary, cast, and pronoun matrix per pair.
  3. draft   one call per scene chunk: glossary + style + bible + previous scene tail.
  4. edit    one call per scene: constrained review that returns only real fixes.
  5. qa      deterministic checks (names, forbidden words, CJK residue, reading speed).

Usage:
  python3 scripts/story_translate.py --chapter 00 --model zai/glm-5.4 \
      --work-dir <game>/_yincang_i18n --out-dir <game>/_yincang_i18n/pilot
"""
from __future__ import annotations

import argparse
import collections
import csv
import difflib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from translate_fmv_srt import DictIndex, parse_srt, validate_cue_tokens, write_srt  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
IDIOM_DICT = Path.home() / ".cache/fmv-game-translator/dicts/idiom.csv"
# Per source language: its name in prompts, the script that must not survive in Vietnamese, and how the source
# itself reveals who is speaking to whom. main() switches these with --source-lang; the defaults are 隐藏真探's.
SOURCES = {
    "zh": {"lang": "tiếng Trung", "leak": "chữ Hán", "script": r"[一-鿿]",
           "speaker_hint": "đại từ và chi tiết trong câu (你哥哥 = 'anh trai của người nghe', 我失忆 = người mất trí nhớ là người nói)",
           "conflict_hint": "(vd. 你哥哥 = 'anh trai của người nghe', nên người nói không thể là em gái người đó)"},
    "ko": {"lang": "tiếng Hàn", "leak": "chữ Hàn hoặc chữ Hán", "script": r"[一-鿿가-힣ᄀ-ᇿ㄰-㆏]",
           "speaker_hint": "kính ngữ (-요, -습니다) hay nói trống không (반말), cách gọi 오빠/언니/형/누나/씨/님, "
                           "và chi tiết trong câu (너희 엄마 = 'mẹ của người nghe')",
           "conflict_hint": "(vd. người nói gọi 오빠 thì là nữ và nhỏ tuổi hơn người nghe; 형 thì là nam)"},
    "ja": {"lang": "tiếng Nhật", "leak": "chữ kana hoặc chữ Hán", "script": r"[一-鿿々ぁ-ゖァ-ヺｦ-ﾝ]",
           "speaker_hint": "đại từ ngôi một (俺/僕 thường là nam, あたし thường là nữ), đuôi câu (ぜ/ぞ, わよ/かしら), "
                           "kính ngữ hay nói suồng sã, hướng hành động khi câu lược chủ ngữ (~てくれる = người khác làm cho người nói, "
                           "~てあげる = người nói làm cho người khác), cách gọi さん/くん/ちゃん/先輩, "
                           "và chi tiết trong câu (お母さん có thể là mẹ người nghe, còn 母 là mẹ người nói)",
           "conflict_hint": "(vd. người nói gọi お兄ちゃん thì thường là em của người nghe; 弊社 là công ty của người nói)"},
}
SRC = SOURCES["zh"]
GAME = "game trinh thám gián điệp thời Dân quốc 'Once, in Times of Chaos' (隐藏真探)"
ADDRESS_NOTE = "Theo đúng mốc xưng hô Tống Tử Chiêu ↔ Lý Minh Nguyệt trong glossary."
CJK_RE = re.compile(SRC["script"])
FORBIDDEN = ["tại hạ", "các hạ", "bản tọa", "sư huynh", "sư muội", "ngươi", "bạn", "ok", "okay", "boss", "sếp"]
# Vietnamese runs longer than Chinese, so only flag cues that are both long and very fast.
MAX_CPS = 25.0
MIN_CPS_LEN = 16
CHUNK = 40
TAIL = 6
TM_MIN_HANZI = 3  # shorter lines ("好", "走吧") legitimately vary with the speaker


def merge_json(path: Path, new: dict) -> dict:
    """Merge entries into a shared JSON map under an exclusive lock (first writer of a key wins).

    Several chapter/table workers run in parallel and share translation memory and term files."""
    import fcntl
    lock = open(str(path) + ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cur = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for k, v in new.items():
            cur.setdefault(k, v)
        tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return cur
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def norm(text: str) -> str:
    return re.sub(r"[\W_]+", " ", text.lower()).strip()


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def is_shifted(new_vi: str, idx: int, rows: list[dict]) -> bool:
    """True when an edit at rows[idx] reads like a neighbouring cue rather than its own source."""
    own = similarity(new_vi, rows[idx]["vi"])
    for j in (idx - 1, idx + 1):
        if 0 <= j < len(rows) and rows[j]["zh"].strip() != rows[idx]["zh"].strip():
            near = similarity(new_vi, rows[j]["vi"])
            if near >= 0.6 and near > own + 0.2:
                return True
    return False


def tm_key(zh: str) -> str | None:
    key = re.sub(r"\s+", " ", zh).strip()
    return key if len(CJK_RE.findall(key)) >= TM_MIN_HANZI else None


def tm_hints(cues: list[dict], tm: dict) -> list[str]:
    hints, seen = [], set()
    for c in cues:
        k = tm_key(c["src"])
        if k and k in tm and k not in seen:
            seen.add(k)
            e = tm[k]
            hints.append(f"- {k} => {e['vi']} (người nói: {e['speaker']}; cảnh {e['scene']})")
    return hints


def idiom_hints(cues: list[dict], idioms: DictIndex | None) -> list[str]:
    if idioms is None:
        return []
    text = "\n".join(c["src"] for c in cues)
    return [f"- {term}: {hint}" for term, hint in idioms.find_matches(text, max_hits=12) if len(term) >= 4]


# ---------------------------------------------------------------- story order
def load_storyline(csv_dir: Path) -> tuple[dict, dict]:
    rows = list(csv.DictReader(open(csv_dir / "StoryLine.csv", encoding="utf-8-sig")))
    nodes = {}
    for r in rows:
        nxt = [x for x in (r["LoadMov"] or "").split(";") if x.startswith("Mov_")]
        nodes[r["KEY"]] = {"next": list(dict.fromkeys(nxt)), "desc": r["VideoName"], "choose": r["Choose_ID"]}
    choices = {}
    for r in csv.DictReader(open(csv_dir / "ChooseText.csv", encoding="utf-8-sig")):
        choices[r["KEY"]] = f"{r['Qustion']} [{r['CN']}]"
    return nodes, choices


def order_chapter(chapter: str, srt_dir: Path, nodes: dict, choices: dict) -> list[dict]:
    files = sorted(p.stem for p in (srt_dir / chapter).glob("*.srt"))
    has_srt = set(files)
    prefix = f"Mov_{chapter.upper()}_"
    starts = sorted(k for k in nodes if k.startswith(prefix))
    order: list[dict] = []
    seen: set[str] = set()

    def step_desc(key: str) -> str:
        n = nodes[key]
        d = n["desc"]
        if n["choose"] not in ("", "null") and n["choose"] in choices:
            d += f" — lựa chọn: {choices[n['choose']]}"
        return d

    def bfs(start: str, entry_prev: str | None) -> None:
        # Breadth-first so every scene gets the shortest path leading into it, and its
        # nearest subtitled ancestor is always emitted before it.
        queue = [(start, entry_prev, [])]
        seen.add(start)
        while queue:
            key, prev_srt, bridge = queue.pop(0)
            if key in has_srt:
                order.append({"name": key, "prev": prev_srt, "bridge": bridge + [nodes[key]["desc"]]})
                prev_srt, bridge = key, []
            else:
                bridge = bridge + [step_desc(key)]
            for nxt in nodes[key]["next"]:
                # a chapter's graph may lead into scenes named with another prefix (Serena Villa's 92_* endings in
                # chapter 6); follow them when this chapter holds their subtitles
                if nxt in nodes and (nxt.startswith(prefix) or nxt in has_srt) and nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, prev_srt, bridge))

    if "intro" in has_srt:
        order.append({"name": "intro", "prev": None, "bridge": ["intro"]})
        seen.add("intro")
    for s in starts:
        if s not in seen:
            bfs(s, order[-1]["name"] if order else None)
    for f in files:  # scenes the chapter's start does not reach
        if f in seen:
            continue
        if f in nodes:  # a separate branch of the graph (e.g. an ending route): walk it from here
            bfs(f, order[-1]["name"] if order else None)
        else:
            order.append({"name": f, "prev": order[-1]["name"] if order else None, "bridge": ["(không có trong StoryLine)"]})
    return order


# ---------------------------------------------------------------- llm
def llm(model: str, prompt: str, timeout: int, log_dir: Path, tag: str) -> str:
    if len(prompt.encode()) > 120_000 and not model.startswith("claude-"):  # omp takes the prompt as an argument
        raise SystemExit(f"prompt too large for argv: {tag}")
    t0 = time.time()
    if model.startswith("claude-"):  # Claude through its own CLI: prompt on stdin, no tools, no project settings
        proc = subprocess.run(
            ["claude", "-p", "--model", model, "--tools", "", "--setting-sources", "", "--strict-mcp-config",
             "--disable-slash-commands", "--no-session-persistence"],
            input=prompt, capture_output=True, text=True, timeout=timeout, cwd="/tmp",
        )
    else:
        proc = subprocess.run(
            ["omp", "-p", "--no-session", "--no-tools", "--model", model, prompt],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout,
        )
    out = proc.stdout
    (log_dir / f"{tag}.txt").write_text(f"### PROMPT\n{prompt}\n\n### OUTPUT ({time.time()-t0:.0f}s rc={proc.returncode})\n{out}\n{proc.stderr}", encoding="utf-8")
    if proc.returncode != 0:
        raise RuntimeError(f"{model} rc={proc.returncode}: {(proc.stderr or out)[:300]}")
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out)


def parse_json_array(text: str) -> list:
    text = re.sub(r"```(?:json)?", "", text)
    i, j = text.find("["), text.rfind("]")
    if i < 0 or j < i:
        raise ValueError("no JSON array in output")
    return json.loads(text[i:j + 1])


def with_retries(fn, retries: int = 3):
    err = None
    for attempt in range(retries):
        try:
            return fn(err)
        except Exception as exc:  # retry with the error fed back
            err = str(exc)[:300]
            print(f"   retry {attempt+1}: {err}", flush=True)
            time.sleep(3)
    raise RuntimeError(err)


# ---------------------------------------------------------------- prompts
def header() -> str:
    return f"Bạn là dịch giả phụ đề game FMV chuyên nghiệp, dịch {SRC['lang']} sang tiếng Việt cho {GAME}."


HEADER = header()  # 隐藏真探's header, imported by csv_translate.py and xunity_glm_server.py


def scene_lines(cues: list[dict]) -> str:
    """Numbered source lines; with --ref-dir each line also carries the official reference translation."""
    return "\n".join(f"{i}. {c['src']}" + (f"  ‖ EN: {c['ref']}" if c.get("ref") else "") for i, c in enumerate(cues, 1))


CHAPTERS = ["00", "01", "02", "03", "04", "05", "06", "07", "12", "13", "14", "15", "16", "17", "18",
            "21", "22", "23", "24", "31", "sc"]
BIBLE_MAX_CHARS = 9000
EN_WORDS = re.compile(r"\b(the|and|that|should|is|are|but|which|maybe|let me|wait|check|I)\b", re.I)


def previous_summaries(out: Path, chapter: str, keep: int = 3) -> str:
    """Plot summaries (section 1) of the chapters before this one, for continuity."""
    if chapter in CHAPTERS:
        earlier = CHAPTERS[:CHAPTERS.index(chapter)]
    elif chapter.isdigit():  # other games number chapters 1, 2, 3...
        earlier = [str(i) for i in range(1, int(chapter))]
    else:
        return ""
    parts = []
    for prev in earlier[-keep:]:
        path = out / f"bible_{prev}.md"
        if path.exists():
            m = re.search(r"^## 1\b.*?(?=^## 2\b)", path.read_text(encoding="utf-8"), re.S | re.M)
            if m:
                parts.append(f"### Chương {prev}\n{m.group(0).split(chr(10), 1)[1].strip()}")
    return "\n\n".join(parts)


def validate_bible(text: str) -> str:
    """Reject the degenerate outputs GLM produces on long Vietnamese generations."""
    text = text.strip()
    problems = []
    if len(text) > BIBLE_MAX_CHARS:
        problems.append(f"quá dài ({len(text)} ký tự, tối đa {BIBLE_MAX_CHARS})")
    for h in ("## 1", "## 2", "## 3", "## 4"):
        if not re.search(rf"^{h}\b", text, re.M):
            problems.append(f"thiếu mục '{h}'")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    long = [l for l in lines if len(l) > 600]
    if long:
        problems.append(f"có dòng dài {len(long[0])} ký tự (tối đa 600)")
    counts = collections.Counter(l for l in lines if re.search(r"\w{2}", l) and not l.startswith("#"))
    dup = [l for l, n in counts.items() if n > 2]
    if dup:
        problems.append(f"dòng lặp lại: {dup[0][:80]!r}")
    en = [l for l in lines if len(EN_WORDS.findall(l)) >= 4]
    if en:
        problems.append(f"có câu tiếng Anh: {en[0][:80]!r}")
    cjk = len(CJK_RE.findall(text))
    if cjk > 350:
        problems.append(f"quá nhiều {SRC['leak']} ({cjk}); chỉ được trích câu gốc ở mục 4")
    if problems:
        raise ValueError("; ".join(problems))
    return text


def bible_prompt(chapter: str, scenes: list[dict], style: str, glossary: str, earlier: str, err: str | None) -> str:
    parts = [header(), "", "## STYLE GUIDE", style, "", "## GLOSSARY", glossary, ""]
    if earlier:
        parts += ["## TÓM TẮT CÁC CHƯƠNG TRƯỚC (để nối mạch, không chép lại)", earlier, ""]
    parts += [f"## TOÀN BỘ PHỤ ĐỀ CHƯƠNG {chapter} THEO THỨ TỰ CỐT TRUYỆN",
              "(Mỗi cảnh có mô tả của nhà làm game; các nhánh lựa chọn là các cảnh thay thế nhau.)", ""]
    for s in scenes:
        parts.append(f"### {s['name']} — {' → '.join(s['bridge'])}")
        parts.append(scene_lines(s["cues"]))
        parts.append("")
    parts += [
        "## NHIỆM VỤ",
        "Viết SỔ TAY CỐT TRUYỆN NGẮN GỌN bằng tiếng Việt cho dịch giả. Chỉ dựa trên văn bản trên, không bịa; "
        "chỗ nào văn bản không rõ (vd: ai bắn ai) thì ghi 'không rõ', không suy diễn.",
        "Đúng 4 mục, tiêu đề đúng như sau:",
        "## 1. Tóm tắt — tối đa 12 gạch đầu dòng, mỗi dòng dưới 60 từ; nêu các nhánh lựa chọn chính.",
        "## 2. Nhân vật — bảng | Tên Việt (theo glossary) | Giới tính | Vai trò trong chương |, tối đa 25 dòng.",
        "## 3. Xưng hô — mỗi cặp một dòng 'A → B: tự xưng … / gọi B là … (lý do)'. "
        f"{ADDRESS_NOTE} Tối đa 20 dòng.",
        "## 4. Thuật ngữ, câu khó — bảng | Gốc | Cách dịch | Ghi chú |, tối đa 15 dòng (ám hiệu, thơ, chơi chữ, thành ngữ).",
        f"Tổng cộng dưới {BIBLE_MAX_CHARS - 2000} ký tự. Không viết suy nghĩ, không viết tiếng Anh, "
        f"chỉ trích {SRC['leak']} trong cột 'Gốc' của mục 4. Không dùng từ 'bạn'. Chỉ xuất sổ tay, không lời dẫn.",
    ]
    if err:
        parts.append(f"LẦN TRƯỚC BỊ LOẠI VÌ: {err}. Viết lại ngắn hơn, đúng định dạng.")
    return "\n".join(parts)


def reference_blocks(tm: list[str], idioms: list[str]) -> list[str]:
    parts = []
    if tm:
        parts += ["## CÂU GIỐNG HỆT ĐÃ DỊCH Ở CẢNH KHÁC (bộ nhớ dịch)",
                  "Nếu cùng người nói và cùng ý, dùng lại y nguyên để nhất quán giữa các nhánh; chỉ khác đi khi người nói hoặc ngữ cảnh khác.",
                  *tm, ""]
    if idioms:
        parts += ["## THÀNH NGỮ TRONG ĐOẠN (giải nghĩa tiếng Trung — dịch theo ý, không dịch từng chữ)", *idioms, ""]
    return parts


def draft_prompt(scene: dict, chunk: list[dict], start: int, prev_tail: list[dict], style: str,
                 glossary: str, bible: str, err: str | None, refs: list[str]) -> str:
    items = [{"id": start + i, "zh": c["src"], **({"en": c["ref"]} if c.get("ref") else {})} for i, c in enumerate(chunk)]
    parts = [header(), "", "## STYLE GUIDE", style, "", "## GLOSSARY", glossary, "", "## SỔ TAY CỐT TRUYỆN CHƯƠNG", bible, "",
             f"## CẢNH HIỆN TẠI: {scene['name']}", "Diễn biến dẫn tới cảnh (mô tả của nhà làm game): " + " → ".join(scene["bridge"]), ""]
    if prev_tail:
        parts.append("## CÂU CUỐI CỦA CẢNH LIỀN TRƯỚC (cùng nhánh, đã dịch — chỉ để tham khảo)")
        parts += [f"- {t['zh']} => [{t.get('speaker','?')}→{t.get('to','?')}] {t['vi']}" for t in prev_tail]
        parts.append("")
    if start > 1:
        parts.append(f"(Đây là phần tiếp theo của cảnh, bắt đầu từ câu {start}.)")
    parts.append("## TOÀN BỘ CẢNH (để hiểu mạch)")
    parts.append(scene_lines(scene["cues"]))
    parts.append("")
    parts += refs
    parts += [
        "## YÊU CẦU",
        "Khẩu ngữ và thành ngữ: dịch theo ý bằng cách nói tự nhiên của người Việt, tra mục 'colloquial' trong glossary trước.",
        "Dịch các câu dưới đây. Với mỗi câu, xác định người nói và người nghe dựa trên sổ tay và mạch thoại, rồi chọn xưng hô theo bảng xưng hô.",
        f"Xác định người nói từ CHÍNH câu gốc trước: {SRC['speaker_hint']} "
        "quyết định ai đang nói. Trong cảnh hai người, lời thoại thường xen kẽ; đừng gán cả chuỗi cho một người.",
        f"Chỉ viết tiếng Việt: không để sót {SRC['leak']} hay từ tiếng Anh trong bản dịch."
        + (" Trường 'en' là bản tiếng Anh chính thức, chỉ để đối chiếu nghĩa; dịch từ câu gốc." if any(c.get("ref") for c in chunk) else ""),
        "Giữ nguyên mọi thẻ <...>. Câu ngắn gọn, đọc kịp trong 1.5–3 giây. Không thêm chú thích.",
        'Xuất DUY NHẤT một mảng JSON, mỗi phần tử: {"id": số, "speaker": "người nói", "to": "người nghe", "vi": "bản dịch"}.',
        f"Phải đủ đúng {len(items)} phần tử, id từ {start} đến {start+len(items)-1}.",
        "", "## CÂU CẦN DỊCH", json.dumps(items, ensure_ascii=False),
    ]
    if err:
        parts.append(f"\nLẦN TRƯỚC LỖI: {err}. Sửa đúng lỗi này.")
    return "\n".join(parts)


def edit_prompt(scene: dict, rows: list[dict], prev_tail: list[dict], style: str, glossary: str, bible: str,
                err: str | None, refs: list[str]) -> str:
    table = [{"id": i, "zh": r["zh"], **({"en": r["en"]} if r.get("en") else {}), "speaker": r["speaker"], "to": r["to"],
              "vi": r["vi"], "sec": r.get("sec")} for i, r in enumerate(rows, 1)]
    parts = [
        f"Bạn là biên tập viên phụ đề tiếng Việt, đối chiếu bản dịch với bản gốc {SRC['lang']} của {GAME}.",
        "", "## STYLE GUIDE", style, "", "## GLOSSARY", glossary, "", "## SỔ TAY CỐT TRUYỆN CHƯƠNG", bible, "",
        f"## CẢNH: {scene['name']}", "Diễn biến: " + " → ".join(scene["bridge"]), "",
    ]
    if prev_tail:
        parts.append("## CUỐI CẢNH TRƯỚC")
        parts += [f"- {t['zh']} => {t['vi']}" for t in prev_tail]
        parts.append("")
    parts += refs
    parts += [
        "## BẢN DỊCH CẦN BIÊN TẬP", json.dumps(table, ensure_ascii=False, indent=0), "",
        "## QUY TẮC",
        "Chỉ sửa câu có LỖI THẬT thuộc một trong các loại:",
        "- MEANING: sai hoặc thiếu nghĩa so với bản gốc, kể cả khẩu ngữ/thành ngữ bị dịch từng chữ thành câu vô nghĩa.",
        "- PRONOUN: xưng hô sai người nói/người nghe, sai giới tính, hoặc không nhất quán trong cảnh.",
        "- TERM: sai tên riêng, thuật ngữ hoặc mục 'colloquial' so với glossary; hoặc khác bộ nhớ dịch mà không có lý do.",
        "- UNNATURAL: câu tiếng Việt gượng, sai ngữ pháp, hoặc trái style guide (từ cấm, giọng quá hiện đại/quá cổ).",
        f"- LENGTH: 'sec' là số giây câu hiện trên màn hình; nếu câu dài hơn khoảng {int(MAX_CPS)} ký tự mỗi giây thì rút gọn mà giữ nghĩa.",
        f"Cột speaker/to chỉ là PHỎNG ĐOÁN của bản nháp và có thể sai. Bản gốc {SRC['lang']} mới là chuẩn: nếu câu gốc mâu thuẫn với speaker "
        f"{SRC['conflict_hint']}, hãy dịch đúng theo câu gốc và ghi người nói đúng vào 'speaker'. "
        "TUYỆT ĐỐI không đổi nghĩa câu gốc cho khớp với speaker.",
        "Mỗi id chỉ chứa bản dịch của CHÍNH câu gốc có id đó; không dồn hay chuyển nội dung sang câu bên cạnh.",
        "Thành ngữ: chỉ sửa khi bản nháp sai nghĩa; bản sửa phải là cách nói tự nhiên của người Việt, không dịch từng chữ.",
        "KHÔNG sửa câu đã đúng chỉ vì sở thích diễn đạt. Nếu cả cảnh đã ổn, trả về [].",
        'Xuất DUY NHẤT một mảng JSON các câu cần sửa: {"id": số, "type": "MEANING|PRONOUN|TERM|UNNATURAL|LENGTH", "vi": "bản sửa", "speaker": "người nói đúng", "reason": "lý do ngắn"}.',
        "Giữ nguyên mọi thẻ <...>.",
    ]
    if err:
        parts.append(f"\nLẦN TRƯỚC LỖI: {err}. Sửa đúng lỗi này.")
    return "\n".join(parts)


def repair_leaks(model: str, scene: dict, final: list[dict], timeout: int, logs: Path, name: str) -> None:
    """Retranslate cues whose Vietnamese still contains source-script characters (a known GLM failure mode)."""
    bad = [i for i, r in enumerate(final) if CJK_RE.search(r["vi"])]
    if not bad:
        return
    items = [{"id": i + 1, "zh": final[i]["zh"], "speaker": final[i]["speaker"], "vi_loi": final[i]["vi"]} for i in bad]
    context = "\n".join(f"{i}. {r['zh']} => {r['vi']}" for i, r in enumerate(final, 1))
    prompt = "\n".join([
        f"Các câu phụ đề tiếng Việt dưới đây còn sót {SRC['leak']}. Dịch lại từng câu hoàn toàn bằng tiếng Việt, giữ nguyên ý và giọng của cảnh.",
        f"## CẢNH {scene['name']} (gốc => bản dịch hiện tại)", context, "",
        "## CÂU CẦN DỊCH LẠI", json.dumps(items, ensure_ascii=False),
        'Xuất DUY NHẤT một mảng JSON: {"id": số, "vi": "bản dịch"}. Giữ nguyên mọi thẻ <...>.',
    ])

    def attempt(err):
        arr = parse_json_array(llm(model, prompt + (f"\nLẦN TRƯỚC LỖI: {err}" if err else ""), timeout, logs, f"leak_{name}"))
        out = {}
        for it in arr:
            i, vi = int(it["id"]) - 1, str(it.get("vi", "")).strip()
            if i in bad and vi and not CJK_RE.search(vi) and not validate_cue_tokens(final[i]["zh"], vi):
                out[i] = vi
        if len(out) != len(bad):
            raise ValueError(f"fixed {len(out)} of {len(bad)} leaked cues")
        return out

    try:
        for i, vi in with_retries(attempt).items():
            prev = final[i].get("edit") or {}
            final[i]["edit"] = {"from": prev.get("from", final[i]["vi"]), "type": "LEAK",
                                "reason": f"còn sót {SRC['leak']}, đã dịch lại", "speaker": ""}
            final[i]["vi"] = vi
        print(f"   repaired {len(bad)} leaked cue(s) in {name}", flush=True)
    except RuntimeError as exc:
        print(f"   could not repair leaks in {name}: {exc}", flush=True)


def apply_review(model: str, scene: dict, final: list[dict], notes: list[dict], style: str, glossary: str,
                 bible: str, timeout: int, logs: Path, name: str) -> int:
    """Apply an independent reviewer's fixes.

    An entry with "vi" is a corrected subtitle written by the reviewer and is applied as is (after token checks);
    an entry with only "note" is sent to the model to retranslate following the note."""
    direct = 0
    for n in notes:
        i = int(n["id"])
        if "vi" not in n or not 1 <= i <= len(final):
            continue
        r, vi = final[i - 1], str(n["vi"]).strip()
        if r["vi"] == vi:
            continue
        bad = validate_cue_tokens(r["zh"], vi) if vi else "empty"
        if bad or CJK_RE.search(vi):
            print(f"   rejected reviewer fix {name}#{i}: {bad or 'còn chữ Hán'}", flush=True)
            continue
        prev = r.get("edit") or {}
        r["edit"] = {"from": prev.get("from", r["vi"]), "type": "REVIEW", "reason": str(n.get("note", "")),
                     "speaker": str(n.get("speaker") or "")}
        r["vi"], r["review_note"] = vi, str(n.get("note", ""))
        if n.get("speaker"):
            r["speaker"] = str(n["speaker"])
        direct += 1
    notes = [n for n in notes if "vi" not in n]
    todo = {int(n["id"]): str(n["note"]) for n in notes
            if 1 <= int(n["id"]) <= len(final) and final[int(n["id"]) - 1].get("review_note") != str(n["note"])}
    if not todo:
        return direct
    table = [{"id": i, "zh": r["zh"], "speaker": r["speaker"], "vi": r["vi"]} for i, r in enumerate(final, 1)]
    issues = [{"id": i, "zh": final[i - 1]["zh"], "vi_hien_tai": final[i - 1]["vi"], "loi": note} for i, note in sorted(todo.items())]
    prompt = "\n".join([
        f"Bạn là biên tập viên phụ đề tiếng Việt cho {GAME}.",
        f"Một người soát độc lập đã chỉ ra lỗi ở một số câu. Sửa đúng các câu đó theo ghi chú, đối chiếu bản gốc {SRC['lang']}.",
        "", "## STYLE GUIDE", style, "", "## GLOSSARY", glossary, "", "## SỔ TAY CỐT TRUYỆN CHƯƠNG", bible, "",
        f"## TOÀN CẢNH {scene['name']}", "Diễn biến: " + " → ".join(scene["bridge"]),
        json.dumps(table, ensure_ascii=False, indent=0), "",
        "## CÂU CẦN SỬA", json.dumps(issues, ensure_ascii=False, indent=0), "",
        f"Bản gốc {SRC['lang']} là chuẩn. Nếu ghi chú sai so với bản gốc, giữ nghĩa bản gốc. Mỗi id chỉ chứa bản dịch của chính câu đó.",
        'Xuất DUY NHẤT một mảng JSON: {"id": số, "vi": "bản sửa", "speaker": "người nói"} cho đúng các id cần sửa. Giữ nguyên mọi thẻ <...>.',
    ])

    def attempt(err):
        arr = parse_json_array(llm(model, prompt + (f"\nLẦN TRƯỚC LỖI: {err}" if err else ""), timeout, logs, f"review_{name}"))
        out = {}
        for it in arr:
            i, vi = int(it["id"]), str(it.get("vi", "")).strip()
            if i not in todo:
                continue
            bad = validate_cue_tokens(final[i - 1]["zh"], vi) if vi else "empty"
            if bad or CJK_RE.search(vi):
                raise ValueError(f"id={i} {bad or 'còn chữ Hán'}")
            if is_shifted(vi, i - 1, final):
                raise ValueError(f"id={i} chứa nội dung của câu bên cạnh")
            out[i] = (vi, str(it.get("speaker") or ""))
        if len(out) != len(todo):
            raise ValueError(f"sửa {len(out)}/{len(todo)} câu; thiếu {sorted(set(todo) - set(out))}")
        return out

    try:
        fixed = with_retries(attempt)
    except RuntimeError as exc:
        print(f"   review fixes failed in {name}: {exc}", flush=True)
        return direct
    for i, (vi, spk) in fixed.items():
        r = final[i - 1]
        prev = r.get("edit") or {}
        r["edit"] = {"from": prev.get("from", r["vi"]), "type": "REVIEW", "reason": todo[i], "speaker": spk}
        r["vi"], r["review_note"] = vi, todo[i]
        if spk:
            r["speaker"] = spk
    return direct + len(fixed)


# ---------------------------------------------------------------- qa
def glossary_names(glossary_text: str) -> list[tuple[str, str]]:
    pairs = []
    for m in re.finditer(r'-\s*cn:\s*"([^"]+)"\s*\n\s*gender:.*\n\s*vi:\s*"([^"]+)"', glossary_text):
        cn = m.group(1).split()[0]
        vi = re.split(r"\s*[(;/]", m.group(2))[0].strip()
        pairs.append((cn, vi))
    return pairs


def qa_flags(zh: str, vi: str, duration: float, names: list[tuple[str, str]], tm: dict, scene: str) -> list[str]:
    flags = []
    k = tm_key(zh)
    if k and k in tm and tm[k]["scene"] != scene and tm[k]["vi"] != vi:
        flags.append(f"câu trùng dịch khác cảnh {tm[k]['scene']}: «{tm[k]['vi']}»")
    low = vi.lower()
    for cn, v in names:
        if cn in zh and v.lower() not in low:
            flags.append(f"thiếu tên '{v}'")
    for w in FORBIDDEN:
        # "bạn" is only banned as a pronoun; "người bạn", "bạn bè", "bầu bạn" are fine.
        lead = r"(?<!người )(?<!bầu )" if w == "bạn" else ""
        tail = r"(?! bè)" if w == "bạn" else ""
        if re.search(rf"{lead}(?<![\wÀ-ỹ]){re.escape(w)}(?![\wÀ-ỹ]){tail}", low):
            flags.append(f"từ cấm '{w}'")
    if CJK_RE.search(vi):
        flags.append(f"còn {SRC['leak']}")
    plain = re.sub(r"<[^>]+>", "", vi)
    if duration > 0 and len(plain) >= MIN_CPS_LEN and len(plain) / duration > MAX_CPS:
        flags.append(f"đọc nhanh {len(plain)/duration:.0f} ký tự/giây")
    return flags


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--chapter", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--glossary", type=Path, default=REPO / "examples/yincangzhentan_glossary.yaml")
    ap.add_argument("--style", type=Path, default=REPO / "references/styles/danguo.md")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--no-edit", action="store_true")
    ap.add_argument("--review", type=Path, help="JSON {scene: [{id, note}]} from an independent reviewer; retranslates those cues")
    ap.add_argument("--bible-only", action="store_true", help="write the chapter bible and stop, for human review")
    ap.add_argument("--source-lang", choices=sorted(SOURCES), default="zh")
    ap.add_argument("--game", help="how prompts name the game, e.g. \"game FMV tình cảm Hàn Quốc 'The Serena Villa Files'\"")
    ap.add_argument("--address-note", help="bible instruction on address milestones (default names 隐藏真探's couple)")
    ap.add_argument("--ref-dir", type=Path, help="reference-language srt tree with the same cue numbers as extracted_srt")
    args = ap.parse_args()
    global SRC, GAME, ADDRESS_NOTE, CJK_RE
    SRC = SOURCES[args.source_lang]
    CJK_RE = re.compile(SRC["script"])
    GAME = args.game or GAME
    ADDRESS_NOTE = args.address_note or ADDRESS_NOTE

    slug = args.model.replace("/", "_")
    out = args.out_dir / slug
    logs = out / "logs"
    for d in (out, logs, out / "draft", out / "final", out / "srt"):
        d.mkdir(parents=True, exist_ok=True)
    style = args.style.read_text(encoding="utf-8")
    glossary = args.glossary.read_text(encoding="utf-8")
    names = glossary_names(glossary)
    idioms = None
    if IDIOM_DICT.exists() and args.source_lang == "zh":  # the idiom dictionary is Chinese
        idioms = DictIndex()
        idioms.load_file(IDIOM_DICT)
    # Translation memory is shared across chapters of the same model run.
    tm_path = out / "tm.json"
    tm: dict = json.loads(tm_path.read_text(encoding="utf-8")) if tm_path.exists() else {}

    nodes, choices = load_storyline(args.work_dir / "extracted_csv")
    srt_dir = args.work_dir / "extracted_srt"
    scenes = order_chapter(args.chapter, srt_dir, nodes, choices)
    for s in scenes:
        s["cues"] = parse_srt(srt_dir / args.chapter / f"{s['name']}.srt")
        if args.ref_dir:
            ref = parse_srt(args.ref_dir / args.chapter / f"{s['name']}.srt")
            if len(ref) != len(s["cues"]):
                raise SystemExit(f"{s['name']}: {len(ref)} reference cues for {len(s['cues'])} source cues")
            for c, r in zip(s["cues"], ref):
                c["ref"] = r["src"]
    (out / f"order_{args.chapter}.json").write_text(
        json.dumps([{k: s[k] for k in ("name", "prev", "bridge")} for s in scenes], ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{args.model}] chapter {args.chapter}: {len(scenes)} scenes, {sum(len(s['cues']) for s in scenes)} cues", flush=True)

    # stage 2: bible
    bible_path = out / f"bible_{args.chapter}.md"
    if not bible_path.exists():
        t0 = time.time()
        earlier = previous_summaries(out, args.chapter)
        text = with_retries(lambda err: validate_bible(llm(
            args.model, bible_prompt(args.chapter, scenes, style, glossary, earlier, err), args.timeout, logs, f"bible_{args.chapter}")))
        bible_path.write_text(text.strip() + "\n", encoding="utf-8")
        print(f" bible done {time.time()-t0:.0f}s", flush=True)
    if args.bible_only:
        print(f" bible ready for review: {bible_path}")
        return 0
    bible = bible_path.read_text(encoding="utf-8")

    review = json.loads(args.review.read_text(encoding="utf-8")) if args.review else {}
    results: dict[str, list[dict]] = {}
    stats = {"draft_s": 0.0, "edit_s": 0.0, "edits": 0, "calls": 1}
    for s in scenes:
        name, cues = s["name"], s["cues"]
        prev_tail = results.get(s["prev"], [])[-TAIL:] if s["prev"] else []
        refs = reference_blocks(tm_hints(cues, tm), idiom_hints(cues, idioms))
        draft_path = out / "draft" / f"{name}.json"
        if draft_path.exists():
            rows = json.loads(draft_path.read_text(encoding="utf-8"))
        else:
            rows = []
            t0 = time.time()
            for start in range(0, len(cues), CHUNK):
                chunk = cues[start:start + CHUNK]

                def attempt(err, chunk=chunk, start=start):
                    raw = llm(args.model, draft_prompt(s, chunk, start + 1, prev_tail, style, glossary, bible, err, refs),
                              args.timeout, logs, f"draft_{name}_{start+1}")
                    arr = parse_json_array(raw)
                    if len(arr) != len(chunk):
                        raise ValueError(f"expected {len(chunk)} items, got {len(arr)}")
                    got = []
                    for i, (c, it) in enumerate(zip(chunk, arr)):
                        vi = str(it.get("vi", "")).strip()
                        if c["src"].strip() and not vi:
                            raise ValueError(f"empty vi at id={start+i+1}")
                        bad = validate_cue_tokens(c["src"], vi)
                        if bad:
                            raise ValueError(f"id={start+i+1} {bad}")
                        got.append({"zh": c["src"], **({"en": c["ref"]} if c.get("ref") else {}),
                                    "speaker": str(it.get("speaker", "?")), "to": str(it.get("to", "?")),
                                    "vi": vi, "sec": round(c["duration"], 1)})
                    return got

                rows += with_retries(attempt)
                stats["calls"] += 1
            stats["draft_s"] += time.time() - t0
            draft_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

        final_path = out / "final" / f"{name}.json"
        if final_path.exists():
            final = json.loads(final_path.read_text(encoding="utf-8"))
        elif args.no_edit or not cues:
            final = [dict(r, edit=None) for r in rows]
        else:
            t0 = time.time()

            def attempt_edit(err):
                raw = llm(args.model, edit_prompt(s, rows, prev_tail, style, glossary, bible, err, refs), args.timeout, logs, f"edit_{name}")
                arr = parse_json_array(raw)
                fixes = {}
                for it in arr:
                    i = int(it["id"])
                    if not 1 <= i <= len(rows):
                        raise ValueError(f"edit id {i} out of range")
                    vi = str(it.get("vi", "")).strip()
                    bad = validate_cue_tokens(rows[i - 1]["zh"], vi)
                    if not vi or bad:
                        raise ValueError(f"bad edit id={i}: {bad or 'empty'}")
                    if vi == rows[i - 1]["vi"]:
                        continue  # claimed a fix but changed nothing
                    if is_shifted(vi, i - 1, rows):
                        print(f"   dropped shifted edit {name}#{i}: {vi}", flush=True)
                        continue  # editor moved a neighbour's text into this id
                    fixes[i] = {"vi": vi, "type": it.get("type", "?"), "reason": it.get("reason", ""),
                                "speaker": str(it.get("speaker") or "")}
                return fixes

            fixes = with_retries(attempt_edit)
            stats["calls"] += 1
            stats["edit_s"] += time.time() - t0
            final = []
            for i, r in enumerate(rows, 1):
                f = fixes.get(i)
                row = dict(r, vi=f["vi"] if f else r["vi"], edit=f and {"from": r["vi"], **f})
                if f and f["speaker"]:
                    row["speaker"] = f["speaker"]
                final.append(row)
            stats["edits"] += len(fixes)
            repair_leaks(args.model, s, final, args.timeout, logs, name)
            final_path.write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding="utf-8")

        if review.get(name):
            n = apply_review(args.model, s, final, review[name], style, glossary, bible, args.timeout, logs, name)
            if n:
                final_path.write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding="utf-8")
                print(f"   applied {n} review fix(es) in {name}", flush=True)
        for c, r in zip(cues, final):
            r["qa"] = qa_flags(c["src"], r["vi"], c["duration"], names, tm, name)
        new = {}
        for r in final:  # first translation of a line wins, later scenes are checked against it
            k = tm_key(r["zh"])
            if k and k not in tm:
                new.setdefault(k, {"vi": r["vi"], "speaker": r["speaker"], "scene": name})
        tm.clear()
        tm.update(merge_json(tm_path, new))
        results[name] = final
        write_srt(out / "srt" / f"{name}.srt", cues, [r["vi"] for r in final])
        n_edit = sum(1 for r in final if r.get("edit"))
        print(f" {name}: {len(cues)} cues, {n_edit} edits, {sum(1 for r in final if r['qa'])} qa flags", flush=True)

    (out / f"result_{args.chapter}.json").write_text(json.dumps(
        {"model": args.model, "chapter": args.chapter, "stats": stats,
         "scenes": [{"name": s["name"], "bridge": s["bridge"], "rows": results[s["name"]]} for s in scenes]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{args.model}] done: {json.dumps(stats)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
