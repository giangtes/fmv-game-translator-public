#!/usr/bin/env python3
"""Translate selected columns of the game's data CSVs (zh -> vi) with an omp model.

Each table has a spec: which columns hold player-visible text, how multi-value cells are split,
and how to build per-row context. Every other byte of the CSV is preserved (the writer is checked
to round-trip the untouched file exactly before anything is written).

Usage:
  python3 scripts/csv_translate.py --table ChooseText --model zai/glm-5.4 \
      --work-dir <game>/_yincang_i18n --out-dir <game>/_yincang_i18n/csv_vi
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from story_translate import CJK_RE, HEADER, REPO, llm, merge_json, parse_json_array  # noqa: E402
from translate_fmv_srt import parse_srt, validate_cue_tokens  # noqa: E402

BATCH = 30
PLACEHOLDER = "占位"


def parse_csv(text: str) -> tuple[list[list[str]], set[tuple[int, int]]]:
    """RFC 4180 parse that also records which cells were quoted in the source."""
    rows, quoted, row, cell, i, n = [], set(), [], [], 0, len(text)
    in_q = was_q = False
    while i < n:
        ch = text[i]
        if in_q:
            if ch == '"':
                if i + 1 < n and text[i + 1] == '"':
                    cell.append('"'); i += 1
                else:
                    in_q = False
            else:
                cell.append(ch)
        elif ch == '"' and not cell:
            in_q = was_q = True
        elif ch == ",":
            if was_q: quoted.add((len(rows), len(row)))
            row.append("".join(cell)); cell, was_q = [], False
        elif ch in "\r\n":
            if ch == "\r" and i + 1 < n and text[i + 1] == "\n": i += 1
            if was_q: quoted.add((len(rows), len(row)))
            row.append("".join(cell)); rows.append(row); row, cell, was_q = [], [], False
        else:
            cell.append(ch)
        i += 1
    if cell or row or was_q:
        if was_q: quoted.add((len(rows), len(row)))
        row.append("".join(cell)); rows.append(row)
    return rows, quoted


_QUOTED: dict[int, set[tuple[int, int]]] = {}


def read_table(path: Path) -> tuple[str, list[list[str]]]:
    raw = path.read_bytes().decode("utf-8")
    bom = "\ufeff" if raw.startswith("\ufeff") else ""
    rows, quoted = parse_csv(raw[len(bom):])
    _QUOTED[id(rows)] = quoted
    return bom, rows


def write_table(bom: str, rows: list[list[str]], newline: str) -> str:
    """Quote a cell when the source quoted it or when its content needs quoting."""
    quoted = _QUOTED.get(id(rows), set())
    out = []
    for r, row in enumerate(rows):
        out.append(",".join(
            '"' + c.replace('"', '""') + '"' if (r, k) in quoted or any(x in c for x in ',"\r\n') else c
            for k, c in enumerate(row)))
    return bom + "".join(line + newline for line in out)


TAIL_ID = re.compile(r"Mov_\w+(?:;[\d.]+)?$")


def detect_newline(path: Path) -> str:
    return "\r\n" if b"\r\n" in path.read_bytes()[:4096] else "\n"


# ---------------------------------------------------------------- table specs
def choose_context(work_dir: Path) -> dict[str, str]:
    """Choice KEY -> the scene that shows it: designer description + its last subtitle lines."""
    ctx = {}
    for r in csv.DictReader(open(work_dir / "extracted_csv/StoryLine.csv", encoding="utf-8-sig")):
        key = r["Choose_ID"]
        if key in ("", "null") or key in ctx:
            continue
        scene = r["KEY"]
        chapter = scene.split("_")[1].lower() if scene.startswith("Mov_") else ""
        srt = work_dir / "extracted_srt" / chapter / f"{scene}.srt"
        tail = " / ".join(c["src"] for c in parse_srt(srt)[-4:]) if srt.exists() else ""
        ctx[key] = f"cảnh {scene}: {r['VideoName']}" + (f" | thoại cuối: {tail}" if tail else "")
    return ctx


def language_context(work_dir: Path) -> dict[str, str]:
    rows = csv.DictReader(open(work_dir / "extracted_csv/LanguageText.csv", encoding="utf-8-sig"))
    return {r["KEY"]: f"bản tiếng Anh của game: {r['EN']}" for r in rows}


CHAR_PX = 17  # measured: "Giả làm người Nhật" (18 chars) just fills a 300px button


def widen_choice_buttons(row: dict[str, str]) -> None:
    """Grow each button's width to fit the Vietnamese label, without overlapping its neighbours."""
    boxes = [[int(v) for v in b.split(",")] for b in row["CN_Transform"].split(";")]
    labels = row["CN"].split(";")
    if len(boxes) != len(labels):
        return
    for i, (box, label) in enumerate(zip(boxes, labels)):
        x, y, w = box[0], box[1], box[2]
        gaps = [abs(x - o[0]) for j, o in enumerate(boxes) if j != i and o[1] == y]
        edge = 2 * (960 - abs(x)) - 40  # stay inside a 1920-wide canvas centred on 0
        room = min([g - 24 for g in gaps] + [edge, 900])
        text = re.sub(r"<[^>]+>", "", label)
        box[2] = max(w, min(CHAR_PX * len(text) + 40, room))
    row["CN_Transform"] = ";".join(",".join(map(str, b)) for b in boxes)


SPECS = {
    "LanguageText": {
        "key": "KEY",
        "columns": {"CN": None},
        "context": language_context,
        "notes": [
            "Chữ giao diện menu chính (nút bấm, tiêu đề chương). Dịch ngắn gọn, trang trọng, hợp không khí Dân quốc.",
            "Giữ nguyên ký hiệu trang trí '<', '>', '·' và khoảng trắng quanh chúng; giữ nguyên chuỗi '\\n' (xuống dòng) "
            "đúng số lượng. Tiêu đề chương dọc dạng '第\\n一\\n章' dịch thành 'Chương\\nMột' (đúng một '\\n').",
            "Dòng '简体中文' là tên ngôn ngữ hiển thị trong cài đặt: dịch thành 'Tiếng Việt'.",
        ],
    },
    "ChooseText": {
        "key": "KEY",
        "columns": {"Qustion": None, "CN": ";"},
        "context": choose_context,
        "postprocess": widen_choice_buttons,
        "notes": [
            "Mỗi dòng là một màn lựa chọn: 'Qustion' là câu hỏi hiện trên màn hình, 'CN' là các nút lựa chọn, ngăn bằng dấu ';'.",
            "Người chơi nhập vai Tống Tử Chiêu. Nút lựa chọn là hành động/lời của Tống: ngắn gọn (tối đa khoảng 28 ký tự), "
            "giữ đúng số lựa chọn và thứ tự.",
            "Câu hỏi dùng câu khuyết chủ ngữ, không dùng 'bạn': 你决定…… → 'Quyết định thế nào…', 你要询问他什么 → 'Hỏi ông ta điều gì?'.",
            "Giữ nguyên mọi thẻ <color=...>...</color>. Giữ dấu '……' cuối câu thành '…'.",
        ],
    },
}

GENERIC_NOTES = [
    "Giữ nguyên mọi thẻ <...>, mọi mã/tên file chữ Latin (vd item_1101, Goods/...), số và ký hiệu.",
    "Các ô có nhiều phần ngăn bằng '|', ';', '\\n' hoặc xuống dòng: giữ đúng các dấu ngăn đó, đúng thứ tự và số lượng; "
    "phần nào không có chữ Hán thì chép nguyên.",
    "Tên người, tên vật phẩm, tên nhiệm vụ đã có trong mục 'thuật_ngữ_đã_chốt' phải dịch y hệt.",
]


def table(columns: dict, notes: list[str]) -> dict:
    return {"key": None, "columns": columns, "context": None, "notes": notes + GENERIC_NOTES}


SPECS.update({
    "CharacterInfo": table({"人物名称": None, "人物简述": None, "人物评价": None, "人物履历": None, "身份信息": None, "人物解锁消息": None},
                           ["Hồ sơ nhân vật trong sổ tay thám tử. 人物评价 là các câu nhận xét (ngăn bằng ';') của nhân vật khác."]),
    "GoodsInfo": table({"物品名称": None, "描述": None, "详细描述(纯文本类型)": None, "解锁消息": None},
                       ["Vật phẩm/tài liệu thu thập được. Tên ngắn gọn; tên sách, báo để trong «» nếu là tác phẩm."]),
    "EvidenceInfo": table({"图文描述（图片名字或者路径,文字描述）": None, "详情描述": None, "证物标题": None, "线索描述": None},
                          ["Vật chứng trong màn điều tra. Cột 图文描述 có dạng 'tên_ảnh|mô tả': chỉ dịch phần mô tả."]),
    "TaskInfo": table({"任务标题": None, "任务详情": None},
                      ["Nhiệm vụ hiện ở góc màn hình: tên nhiệm vụ ngắn, có văn phong (vd 不速之客 → 'Vị khách không mời'); "
                       "mô tả là mệnh lệnh ngắn (vd 仔细甄别来者身份 → 'Xác định kỹ thân phận người đến')."]),
    "MessageInfo": table({"content": None},
                         ["Thông báo bật lên khi chơi, dạng 'loại thông báo|tên vật phẩm' (vd 获得关键物品|... → 'Nhận vật phẩm then chốt|...')."]),
    "AchievementInfo": table({"Name": None, "条件描述": None, "成就描述": None}, ["Thành tựu Steam/trong game."]),
    "ChapterInfo": table({"章名字": None, "章标题": None, "结尾标题": None, "结尾描述": None, "节标题": None},
                         ["Tên chương, tiêu đề phụ, tên các tiết. 通关 = 'Hoàn thành'."]),
    "DetectiveMomentCase": table({"Target": None, "Question": None, "Option": None, "ClueTitles": None, "ClueDescs": None},
                                 ["Màn suy luận của thám tử: câu hỏi, đáp án, tiêu đề và mô tả manh mối (ngăn bằng ';')."]),
    "DetectiveMomentWrongCue": table({"字幕": None}, ["Lời độc thoại của Tống Tử Chiêu khi suy luận sai (phụ đề)."]),
    "EndGameInfo": table({"结局名称": None, "上半部描述": None, "下半部描述": None},
                         ["Màn kết cục xấu (game over): tên kết cục (thường là thành ngữ, dịch theo ý) và lời bình. "
                          "'你' trong mô tả là người chơi/Tống Tử Chiêu: dùng 'anh'."]),
    "GameClearEndingInfo": table({"篇章": None, "结局卡标题": None, "通关页标题": None, "通关页描述": None},
                                 ["Màn kết thúc tuyến truyện. '你' là Tống Tử Chiêu: dùng 'anh'."]),
    "SnapshotInfo": table({"类别": None, "标题": None, "文案": None}, ["Album ảnh khoảnh khắc nhân vật: tiêu đề và lời chú thích."]),
    "StoryLineConditionText": table({"已满足提示文案": None, "未满足提示文案": None},
                                    ["Điều kiện mở nhánh truyện hiện trên sơ đồ cốt truyện; giữ ✓ và ×."]),
    "SubInference": table({"搜证目标描述": None, "问题": None, "推论": None}, ["Màn suy luận phụ: mục tiêu, câu hỏi, các giả thuyết."]),
    "TempValueInfo": table({"人物名字": None, "好感度人物名": None, "UI关系名称": None}, ["Tên hiển thị trên thanh thiện cảm. 好感度 = 'Thiện cảm'."]),
    "TutorialInfo": table({"图片描述": None}, ["Hướng dẫn cách chơi; giữ ①②③ và 【】."]),
    "DesignerInfo": table({"标题": None, "岗位": None},
                          ["Danh sách người làm game (credits): dịch chức danh ngắn gọn, giữ nguyên phần tiếng Anh, "
                           "ký hiệu 〇, dấu / và khoảng trắng."]),
    "QTEList": table({"Param": "|", "DetailDesc": None},
                     ["Nội dung tờ báo/tài liệu hiện khi xem chi tiết.",
                      "Param dạng 'mã|tiêu đề|nội dung': giữ nguyên mã (QTE_356, Goods/...) và mọi dấu |, chỉ dịch tiêu đề và nội dung."]),
    "DiaryInfo": table({"日期": None, "日记标题": None, "副标题": None, "日记内容": None},
                       ["Nhật ký của Tống Tử Chiêu, xưng 'tôi' như trong phụ đề (cả khi gốc viết '余'/'吾'). Giữ niên hiệu theo Hán-Việt "
                        "(光绪三十四年 → 'năm Quang Tự thứ ba mươi tư'). Giữ khoảng trắng toàn góc đầu đoạn."]),
    "StoryShootInfo": table({"解锁信息": None, "图册故事列标题": None},
                            ["Truyện ngắn ngoại truyện của biên kịch (văn xuôi). Thoại trong <b>Tên：</b> giữ thẻ, dịch tên theo glossary."]),
    "UiStrings": {**table({"zh": None}, [
        "Chữ GIAO DIỆN cứng của game, trích từ prefab (nút, nhãn menu, tên tiết trên sơ đồ cốt truyện, chú thích thao tác). "
        "Cột 'bundle' cho biết màn hình chứa nó. Nhãn menu dịch ngắn, đúng thuật ngữ game PC (设置 'Thiết lập', 返回主界面 "
        "'Về màn hình chính', 字幕开关 'Phụ đề', 打开/关闭 'Bật'/'Tắt'). Tên tiết dạng '第二节·棋手「...」' → 'Tiết 2 · Kỳ thủ «...»'. "
        "Chữ dọc dạng '图\\n片\\n馆' giữ đúng số dòng. Giữ khoảng trắng đầu/cuối."]),
        "context": lambda wd: {f"r{n}": f"màn hình: {r['bundle']}" for n, r in enumerate(
            csv.DictReader(open(wd / "ui_src/UiStrings.csv", encoding="utf-8")), 1)}},
    "CodeStrings": table({"zh": None}, [
        "Chuỗi do code game hiển thị: màn hình tải/cập nhật tài nguyên, nút 是/否, ô tìm kiếm, gợi ý trong mini-game giải đố chữ Hán "
        "(mật mã, câu đố chữ, la bàn). Dịch ngắn, tự nhiên. Giữ nguyên mọi placeholder dạng {0:F2}, {1:F1}, {2}. "
        "Câu đố về chữ Hán: 廿 là chữ 'hai mươi', 双七 là 'hai số bảy'; viết bằng tiếng Việt, không để lại chữ Hán."]),
    "DllStrings": {**table({"zh": None}, [
        "Chuỗi do code game (tpgame.dll) hiển thị: tiêu đề màn hình kho tư liệu (真探资料库 'Kho tư liệu Chân Thám', 人物志 "
        "'Hồ sơ nhân vật', 物品匣 'Hộp vật phẩm', 百科典 'Bách khoa', 日记簿 'Nhật ký', 关于我 'Về tôi', 成就簿 'Sổ thành tựu'), "
        "nhãn tiến độ (主线 'Tuyến chính', 第一节 'Tiết 1'), thiết lập, thông báo mạng/Steam/mua hàng, trình đọc bách khoa, "
        "bảng xếp hạng, gợi ý mini-game. Cột 'code' là tên hàm dùng chuỗi, chỉ để hiểu ngữ cảnh. Dịch ngắn gọn như giao diện game PC. "
        "Giữ nguyên placeholder {0} {1:F1}, thẻ <color>/<size>/<b>, ký tự \\n, dấu | và khoảng trắng đầu/cuối. "
        "Chuỗi kết thúc bằng '：' hoặc ' ' sẽ được nối thêm chữ phía sau: giữ dấu ':' và khoảng trắng tương ứng. "
        "Câu đố chữ Hán: gọi tên chữ bằng âm Hán Việt trong ngoặc kép (廿 'Nhập' = hai mươi, 双 'Song' = đôi, 七 'Thất' = bảy), "
        "không để lại chữ Hán."]),
        "context": lambda wd: {f"r{n}": f"code: {r['code']}" for n, r in enumerate(
            csv.DictReader(open(wd / "ui_src/DllStrings.csv", encoding="utf-8")), 1)}},
    "HintStrings": {**table({"zh": None}, [
        "Gợi ý của các mini-game giải đố (hiện khi người chơi bấm nút gợi ý hoặc làm sai nhiều lần): giọng nhân vật thám tử "
        "tự nhủ, ngắn gọn, tự nhiên. Giữ nguyên các biến {TARGET_CHAR}, {WORD_1}... (game điền chữ vào lúc chạy) và dấu ngoặc "
        "kép bao quanh chúng. Đố chữ Hán: gọi tên chữ bằng âm Hán Việt (甘 'Cam', 廿 'Nhập' = hai mươi, 双 'Song' = đôi, "
        "七 'Thất' = bảy, 皂 'Tạo', 壹 'Nhất', 贰 'Nhị'), không để lại chữ Hán. 胡杨 'Hồ Dương', 垂柳 'Thùy Liễu' (mật danh), "
        "绪方贺多 'Ogata Kata', 青龙 'Thanh Long', 艮卦 'quẻ Cấn', 北冥 'Bắc Minh', 玄水 'Huyền Thủy'. Cột 'ctx' chỉ để hiểu ngữ cảnh."]),
        "context": lambda wd: {f"r{n}": r["ctx"] for n, r in enumerate(
            csv.DictReader(open(wd / "ui_src/HintStrings.csv", encoding="utf-8")), 1)}},
    "WordItemInfo": table({"词条类别": None, "词条名称": None, "词条内容": None, "配图下方文案": None},
                          ["Bách khoa lịch sử Dân quốc. Dịch chính xác thuật ngữ lịch sử theo cách gọi quen thuộc trong sách sử tiếng Việt."]),
})
# terms collected from these columns are enforced in every later table
TERM_SOURCES = {"CharacterInfo": ["人物名称"], "GoodsInfo": ["物品名称"], "EvidenceInfo": ["证物标题"],
                "TaskInfo": ["任务标题"], "WordItemInfo": ["词条名称"]}
SEP_RE = re.compile(r"(\||;|\\n|\n)")
ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9]*[_/][A-Za-z0-9_/.-]+")
CHAR_BUDGET = 5000


def batch_prompt(table: str, spec: dict, items: list[dict], style: str, glossary: str, err: str | None) -> str:
    parts = [HEADER, "", "## STYLE GUIDE", style, "", "## GLOSSARY", glossary, "",
             f"## BẢNG {table}", *spec["notes"], "",
             "## CÁC DÒNG CẦN DỊCH", json.dumps(items, ensure_ascii=False, indent=0), "",
             "(Trường 'ngữ_cảnh' và 'thuật_ngữ_đã_chốt' chỉ để tham khảo, không xuất lại.)",
             "Xuất DUY NHẤT một mảng JSON, mỗi phần tử {\"key\": ..., <tên cột>: \"bản dịch\"} cho đúng các cột đã cho. "
             "Không bỏ dòng nào, không thêm chú thích."]
    if err:
        parts.append(f"LẦN TRƯỚC LỖI: {err}")
    return "\n".join(parts)


# English words GLM sometimes leaks into Vietnamese; excludes spellings that are also Vietnamese words (to, in, an, can...).
EN_LEAK = re.compile(r"\b(the|and|also|of|with|for|from|this|that|is|are|was|were|oil|but|or|not|very|will|have|has|his|her|"
                     r"him|she|he|you|your|my|we|they|it|its|at|by|be|been|which|would|should|could|just|like|into)\b", re.I)


def merge_cells(path: Path, cache: dict) -> dict:
    """Write this worker's cells into the shared cache file under a lock and return the merged cache."""
    import fcntl
    import os
    with open(str(path) + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cur = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        for key, cells in cache.items():
            cur.setdefault(key, {}).update(cells)
        tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    return cur


def literal_breaks(src: str, vi: str) -> str:
    """The source writes line breaks as a literal backslash-n; models sometimes emit real newlines instead."""
    if "\\n" in src and "\n" not in src:
        return vi.replace("\r\n", "\n").replace("\n", "\\n")
    return vi


def check_cell(src: str, vi: str, sep: str | None) -> str | None:
    if CJK_RE.search(vi):
        return "còn chữ Hán"
    leaked = [w for w in EN_LEAK.findall(re.sub(r"<[^>]*>", " ", vi)) if w.lower() not in src.lower()]
    if leaked:
        return f"lẫn từ tiếng Anh {leaked[:3]}"
    want, got = SEP_RE.findall(src), SEP_RE.findall(vi)
    if ";" not in src:  # prose: a Vietnamese semicolon is punctuation, not a field separator
        got = [x for x in got if x != ";"]
    if want != got:
        return f"dấu ngăn {got[:6]} khác gốc {want[:6]}"
    if sorted(ID_RE.findall(src)) != sorted(ID_RE.findall(vi)):
        return f"mã/tên file bị đổi: cần {ID_RE.findall(src)[:3]}"
    problem = validate_cue_tokens(src, vi)
    return str(problem) if problem else None


LEAK_MAX = 12  # a cell with at most this many leaked Chinese characters is repaired instead of retranslated


LONG_CELL = 1200  # cells longer than this are translated in parts split after line breaks / separators
PART_RE = re.compile(r"(?<=\\n)|(?<=\n)|(?<=\|)|(?<=。)")


def split_long(text: str, limit: int = 900) -> list[str]:
    """Split text into consecutive parts of at most ~limit chars at line breaks, '|' or full stops; ''.join() restores it."""
    pieces = [p for p in PART_RE.split(text) if p]
    parts, cur = [], ""
    for p in pieces:
        if cur and len(cur) + len(p) > limit:
            parts.append(cur)
            cur = ""
        cur += p
    if cur:
        parts.append(cur)
    return [p for p in parts if p]


def repair_leaks(model: str, cells: dict, pending: dict, spec: dict, timeout: int, logs: Path, name: str) -> dict:
    """Ask the model only for Vietnamese replacements of the Chinese fragments left in otherwise good cells."""
    frags = []
    for n, ((key, c), vi) in enumerate(cells.items()):
        for m in re.finditer(r"[\u3400-\u9fff\uf900-\ufaff]+", vi):
            frags.append({"id": f"{n}.{len(frags)}", "cell": n, "span": (m.start(), m.end()), "fragment": m.group(),
                          "ngữ_cảnh_việt": vi[max(0, m.start() - 50):m.end() + 50],
                          "câu_gốc": pending[key][c][:400]})
    if not frags:
        return {}
    prompt = (f"{HEADER}\nCác đoạn dịch sau đã đúng nhưng còn sót vài chữ Hán. Với mỗi mục, dịch riêng `fragment` sang "
              "tiếng Việt (Hán-Việt nếu là tên/thuật ngữ) cho khớp `ngữ_cảnh_việt`; không thêm chữ khác.\n"
              'Trả về JSON array [{"id": ..., "vi": ...}] không kèm giải thích.\n'
              + json.dumps([{k: f[k] for k in ("id", "fragment", "ngữ_cảnh_việt", "câu_gốc")} for f in frags],
                           ensure_ascii=False))
    try:
        got = {str(x.get("id")): str(x.get("vi", "")).strip() for x in parse_json_array(llm(model, prompt, timeout, logs, f"leak_{name}"))}
    except Exception as exc:
        print(f"   leak repair failed: {str(exc)[:200]}", flush=True)
        return {}
    keys, fixed = list(cells), {}
    for n, (key, c) in enumerate(keys):
        mine = sorted((f for f in frags if f["cell"] == n), key=lambda f: -f["span"][0])
        if not mine or any(not got.get(f["id"]) for f in mine):
            continue
        vi = cells[(key, c)]
        for f in mine:
            a, b = f["span"]
            vi = vi[:a] + got[f["id"]] + vi[b:]
        if not check_cell(pending[key][c], vi, spec["columns"][c]):
            fixed[(key, c)] = vi
    print(f"   repaired {len(fixed)}/{len(cells)} cell(s) with leaked Chinese", flush=True)
    return fixed


def remap_cache(cache: dict, old_rows: list[list[str]], old_keys: list[str], rows: list[list[str]], keys: list[str],
                cols: dict[str, int], old_cols: dict[str, int]) -> tuple[dict, int, int]:
    """Re-key cached translations to the rows of an updated table by their Chinese source text.

    The cache is keyed by row (an id column or the row number), so after a game update an edited cell would keep
    the translation of its old text, and inserted rows would shift every later row-number key. A cell keeps its
    translation only where the same source text had one; long cells are matched part by part.
    Returns (new cache, cells kept, cells left to translate)."""
    by_src: dict[tuple[str, str], str] = {}
    for key, r in zip(old_keys, old_rows):
        for c, i in old_cols.items():
            if i >= len(r):
                continue
            if c in cache.get(key, {}):
                by_src.setdefault((c, r[i]), cache[key][c])
            if len(r[i]) > LONG_CELL:
                for n, part in enumerate(split_long(r[i])):
                    if c in cache.get(f"{key}#{n}", {}):
                        by_src.setdefault((c, part), cache[f"{key}#{n}"][c])
    new: dict = {}
    kept = left = 0
    for key, r in zip(keys, rows):
        for c, i in cols.items():
            if i >= len(r) or not CJK_RE.search(r[i]):
                continue
            if (c, r[i]) in by_src:
                new.setdefault(key, {})[c] = by_src[(c, r[i])]
                kept += 1
                continue
            left += 1
            if len(r[i]) > LONG_CELL:
                for n, part in enumerate(split_long(r[i])):
                    if (c, part) in by_src:
                        new.setdefault(f"{key}#{n}", {})[c] = by_src[(c, part)]
    return new, kept, left


def enforce_terms(src: str, vi: str, terms: dict[str, str]) -> str:
    """Segments that are exactly a locked term get the locked translation (separators already match)."""
    a, b = SEP_RE.split(src), SEP_RE.split(vi)
    if len(a) != len(b):
        return vi
    return "".join(terms.get(x.strip(), y) if x.strip() in terms and i % 2 == 0 else y for i, (x, y) in enumerate(zip(a, b)))


POLISH_TASK = """## NHIỆM VỤ: BIÊN TẬP BẢN DỊCH
Mỗi dòng có bản gốc tiếng Trung ('zh') và bản dịch tiếng Việt hiện tại ('vi'). Bản hiện tại nhìn chung đúng nghĩa nhưng nhiều
chỗ dịch bám từng chữ Hán nên đọc sượng, khó hiểu. Hãy biên tập lại thành tiếng Việt tự nhiên, như người Việt tự viết ra:
- Đối chiếu bản gốc: giữ đủ và đúng mọi thông tin; không thêm, không bớt, không giải thích thêm. Bản hiện tại sai nghĩa thì sửa theo bản gốc.
- Bỏ lối dịch bám chữ: sắp lại trật tự câu cho thuận tiếng Việt; tránh các cụm dịch máy như 'thân phận thật là', 'lâu ngày',
  'tiến hành', 'một cách', 'sự' thừa, bị động 'được/bị' thừa, 'của' chồng chất; tách câu quá dài, nối câu vụn.
- Không lặp một từ/cụm từ nhiều lần trong một đoạn: dùng đại từ hoặc lược đi khi nghĩa vẫn rõ.
- Giọng theo loại văn bản: hồ sơ, công văn, báo cáo mật → ngắn, khô, giọng hành chính, nhắc đối tượng là 'y';
  báo chí → văn báo thời Dân quốc, trang trọng; thư từ → theo quan hệ người viết và người nhận; nhật ký → giọng riêng của
  người viết (Tống Tử Chiêu xưng 'tôi'); bách khoa, lịch sử → văn sách sử tiếng Việt, mạch lạc, chính xác;
  lời bình, mô tả, nhãn trong game → gọn, có nhịp, không dài hơn đáng kể bản hiện tại.
- Niên hiệu Dân Quốc trong văn xuôi: lần đầu xuất hiện trong mỗi ô thì ghi thêm năm dương lịch trong ngoặc, viết số:
  民国五年 → 'năm Dân Quốc thứ 5 (1916)' (năm Dân Quốc thứ N = năm 1911 + N). Không thêm vào ô chỉ ghi ngày tháng.
- Trong một ô, gọi một người thống nhất một cách (không lẫn 'y' với 'hắn').
- Nếu bản hiện tại đã tự nhiên và chính xác thì chép lại y nguyên.
Ví dụ (hồ sơ mật):
  zh: 经查革命党谍报员胡杨，本名宋梓钊，其真实身份系北方政府谍报员，代号南风。民国五年加入参谋本部第三局，次年打入革命党内部，获代号胡杨，此后长期向北方政府提供情报。
  vi cũ: Qua điều tra, tình báo viên đảng Cách mạng Hồ Dương, tên thật là Tống Tử Chiêu, thân phận thật là tình báo viên của chính
  phủ phương Bắc, mật danh Nam Phong. Năm Dân quốc thứ năm gia nhập Cục Ba Bộ Tham mưu, năm sau cài vào nội bộ đảng Cách mạng,
  được đặt mật danh Hồ Dương, từ đó lâu ngày cung cấp tình báo cho chính phủ phương Bắc.
  vi mới: Qua điều tra, xác định: Hồ Dương, gián điệp của đảng Cách mạng, tên thật là Tống Tử Chiêu, thực chất là người của chính
  phủ phương Bắc, mật danh Nam Phong. Năm Dân Quốc thứ 5 (1916), y gia nhập Cục Ba Bộ Tham mưu; năm sau trà trộn vào đảng Cách
  mạng, nhận mật danh Hồ Dương, từ đó liên tục chuyển tình báo về phương Bắc.
Ví dụ (lời bình):
  zh: 你如丧家之犬四处躲避追杀，不幸被陈之洲发现命丧枪口……
  vi cũ: Anh như chó nhà mất chủ, chạy trốn khắp nơi để tránh bị truy sát, rồi bất hạnh bị Trần Chi Châu phát hiện, chết dưới họng súng……
  vi mới: Anh chạy trốn khắp nơi như chó mất chủ, cuối cùng vẫn bị Trần Chi Châu phát hiện và bỏ mạng dưới họng súng……
- Giữ nguyên: mọi thẻ <...>, các dấu ngăn | ; \\n và xuống dòng (đúng số lượng và thứ tự), khoảng trắng toàn góc đầu đoạn,
  số, mã chữ Latin, tên riêng và thuật ngữ đã chốt (theo GLOSSARY và 'thuật_ngữ_đã_chốt')."""


def polish_prompt(table: str, spec: dict, items: list[dict], style: str, glossary: str, err: str | None) -> str:
    parts = [HEADER, "", "## STYLE GUIDE", style, "", "## GLOSSARY", glossary, "",
             f"## BẢNG {table}", *spec["notes"], "", POLISH_TASK, "",
             "## CÁC DÒNG CẦN BIÊN TẬP", json.dumps(items, ensure_ascii=False, indent=0), "",
             "(Trường 'ngữ_cảnh' và 'thuật_ngữ_đã_chốt' chỉ để tham khảo, không xuất lại.)",
             "Xuất DUY NHẤT một mảng JSON, mỗi phần tử {\"key\": ..., <tên cột>: \"bản đã biên tập\"} cho đúng các cột "
             "có trong 'vi' của dòng đó. Không bỏ dòng nào, không thêm chú thích."]
    if err:
        parts.append(f"LẦN TRƯỚC LỖI: {err}")
    return "\n".join(parts)


def polish(args, spec: dict, rows: list, keys: list, cols: dict, cache: dict, ctx: dict, terms: dict,
           shard: int, shards: int, logs: Path) -> None:
    """Propose edited translations (zh + current vi -> vi) into args.polish; the cache is left untouched."""
    import fcntl
    import os
    out_path = args.polish
    done = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
    units = []  # (unit key, column, zh, current vi)
    for key, r in zip(keys, rows[1:]):
        for c, i in cols.items():
            if i >= len(r) or not CJK_RE.search(r[i]):
                continue
            if len(r[i]) > LONG_CELL:  # long cells were translated in parts; edit the same parts
                parts = split_long(r[i])
                units += [(f"{key}#{n}", c, p, cache.get(f"{key}#{n}", {}).get(c)) for n, p in enumerate(parts)]
            else:
                units.append((key, c, r[i], cache.get(key, {}).get(c)))
    items: dict[str, dict] = {}
    for uk, c, zh, vi in units:
        if not vi or not CJK_RE.search(zh) or c in done.get(uk, {}):
            continue
        it = items.setdefault(uk, {"key": uk, "zh": {}, "vi": {}})
        it["zh"][c], it["vi"][c] = zh, vi
        row = uk.split("#")[0]
        if ctx.get(row):
            it["ngữ_cảnh"] = ctx[row]
        hits = {z: v for z, v in terms.items() if z in zh}
        if hits:
            it.setdefault("thuật_ngữ_đã_chốt", {}).update(dict(list(hits.items())[:15]))
    style = args.style.read_text(encoding="utf-8")
    glossary = args.glossary.read_text(encoding="utf-8")
    batches, cur = [], []
    for it in items.values():
        size = len(json.dumps(it, ensure_ascii=False))
        if cur and (len(cur) >= BATCH or sum(len(json.dumps(x, ensure_ascii=False)) for x in cur) + size > CHAR_BUDGET * 2):
            batches.append(cur)
            cur = []
        cur.append(it)
    if cur:
        batches.append(cur)
    print(f"{args.table}: {len(items)} units to edit in {len(batches)} batches, {len(done)} done", flush=True)
    for b, batch in enumerate(batches):
        if b % shards != shard:
            continue
        pending, err, got, t0 = {it["key"]: it for it in batch}, None, {}, time.time()
        for attempt in range(4):
            try:
                arr = parse_json_array(llm(args.model, polish_prompt(args.table, spec, list(pending.values()), style,
                                                                     glossary, err), args.timeout, logs, f"polish_{args.table}_{b}"))
            except Exception as exc:
                err = str(exc)[:300]
                print(f"   retry {attempt + 1}: {err}", flush=True)
                continue
            problems = []
            for el in arr:
                uk = str(el.get("key", ""))
                if uk not in pending:
                    continue
                for c in list(pending[uk]["vi"]):
                    vi = literal_breaks(pending[uk]["zh"][c], str(el.get(c) or "").strip("\r "))
                    bad = check_cell(pending[uk]["zh"][c], vi, spec["columns"][c]) if vi else "trống"
                    if bad:
                        problems.append(f"{uk}/{c}: {bad}")
                        continue
                    got.setdefault(uk, {})[c] = enforce_terms(pending[uk]["zh"][c], vi, terms)
                    del pending[uk]["vi"][c], pending[uk]["zh"][c]
                if not pending[uk]["vi"]:
                    del pending[uk]
            if not pending:
                break
            err = "; ".join(problems[:5]) or f"thiếu {sorted(pending)[:5]}"
            print(f"   retry {attempt + 1}: {len(pending)} left ({err})", flush=True)
        with open(str(out_path) + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            cur_done = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
            for uk, cells in got.items():
                cur_done.setdefault(uk, {}).update(cells)
            tmp = out_path.with_suffix(out_path.suffix + f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps(cur_done, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, out_path)
        left = f", unedited {sorted(pending)}" if pending else ""
        print(f" batch {b + 1}/{len(batches)}: {len(got)}/{len(batch)} units in {time.time() - t0:.0f}s{left}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--table", required=True, choices=sorted(SPECS))
    ap.add_argument("--model", required=True)
    ap.add_argument("--work-dir", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--glossary", type=Path, default=REPO / "examples/yincangzhentan_glossary.yaml")
    ap.add_argument("--style", type=Path, default=REPO / "references/styles/danguo.md")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--src", type=Path, help="source CSV when it is not one of the extracted game tables")
    ap.add_argument("--shard", default="0/1", help="I/N: run only batches with index %% N == I (parallel workers share the cache)")
    ap.add_argument("--fix", type=Path, help="JSON {key: {column: corrected vi}} written by a reviewer; applied as is after checks")
    ap.add_argument("--remap-from", type=Path, help="the table's CSV before a game update: re-key the cache to the "
                    "current rows by source text first, so edited or shifted rows are retranslated")
    ap.add_argument("--redo", type=Path, help="JSON {key: reviewer note}: retranslate these rows with the note as guidance")
    ap.add_argument("--polish", type=Path, help="write edited translations of every cached cell to this JSON "
                    "{key: {column: vi}} for review (apply with --fix); the cache is not changed")
    args = ap.parse_args()
    shard, shards = map(int, args.shard.split("/"))

    spec = SPECS[args.table]
    src_path = args.src or args.work_dir / "extracted_csv" / f"{args.table}.csv"
    newline = detect_newline(src_path)
    bom, rows = read_table(src_path)
    if write_table(bom, rows, newline).encode("utf-8") != src_path.read_bytes():
        raise SystemExit(f"{src_path.name}: csv writer does not round-trip the original bytes; refusing")

    out = args.out_dir / args.model.replace("/", "_")
    logs = out / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    cache_path = out / f"{args.table}.json"
    cache: dict = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}

    header = rows[0]
    kcol = header.index(spec["key"]) if spec["key"] else None
    cols = {c: header.index(c) for c in spec["columns"]}
    keys = [r[kcol] if kcol is not None else f"r{n}" for n, r in enumerate(rows[1:], 1)]
    ctx = spec["context"](args.work_dir) if spec["context"] else {}
    terms_path = out / "terms.json"
    terms: dict = json.loads(terms_path.read_text(encoding="utf-8")) if terms_path.exists() else {}
    if args.fix:
        src_rows = dict(zip(keys, rows[1:]))
        applied = 0
        for key, cells in json.loads(args.fix.read_text(encoding="utf-8")).items():
            row, _, part = key.partition("#")
            if part and row in src_rows:  # one part of a long cell: replace the part and rebuild the cell from parts
                for c, vi in cells.items():
                    parts = split_long(src_rows[row][cols[c]]) if c in cols else []
                    bad = (check_cell(parts[int(part)], vi, spec["columns"][c]) if int(part) < len(parts)
                           else "unknown part") if c in cols else "unknown column"
                    if bad:
                        print(f"   fix rejected {key}/{c}: {bad}")
                        continue
                    cache.setdefault(key, {})[c] = vi
                    cache.get(row, {}).pop(c, None)
                    applied += 1
                continue
            key = key if key in src_rows else {k.replace("\r", ""): k for k in src_rows}.get(key.replace("\r", ""), key)
            if key not in src_rows:
                print(f"   fix skipped, unknown key {key}")
                continue
            for c, vi in cells.items():
                bad = check_cell(src_rows[key][cols[c]], vi, spec["columns"][c]) if c in cols else "unknown column"
                if bad:
                    print(f"   fix rejected {key}/{c}: {bad}")
                    continue
                cache.setdefault(key, {})[c] = vi
                applied += 1
        print(f"   applied {applied} reviewer fix(es)")
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.remap_from:
        _, old_rows = read_table(args.remap_from)
        oh = old_rows[0]
        okcol = oh.index(spec["key"]) if spec["key"] else None
        old_keys = [r[okcol] if okcol is not None else f"r{n}" for n, r in enumerate(old_rows[1:], 1)]
        if cache_path.exists():
            cache_path.with_suffix(".before_remap.json").write_text(cache_path.read_text(encoding="utf-8"), encoding="utf-8")
        cache, kept, left = remap_cache(cache, old_rows[1:], old_keys, rows[1:], keys, cols,
                                        {c: oh.index(c) for c in spec["columns"] if c in oh})
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"   remapped from {args.remap_from.name}: {kept} cells kept, {left} to translate")
    if args.polish:
        polish(args, spec, rows, keys, cols, cache, ctx, terms, shard, shards, logs)
        return 0
    notes = json.loads(args.redo.read_text(encoding="utf-8")) if args.redo else {}
    for key, note in notes.items():
        prev = cache.pop(key, None)
        ctx[key] = ctx.get(key, "") + f" | BIÊN TẬP YÊU CẦU SỬA: {note}" + (f" | bản cũ (bị loại): {prev}" if prev else "")
    todo = []
    for key, r in zip(keys, rows[1:]):
        fields = {c: r[i] for c, i in cols.items() if i < len(r) and CJK_RE.search(r[i]) and r[i].strip(f"{PLACEHOLDER};")
                  and c not in cache.get(key, {})}
        for c in [c for c, v in fields.items() if len(v) > LONG_CELL]:  # long articles go in parts
            parts = split_long(fields.pop(c))
            for n, part in enumerate(parts):
                pk = f"{key}#{n}"
                if CJK_RE.search(part) and c not in cache.get(pk, {}):
                    todo.append({"key": pk, c: part, "phần": f"{n + 1}/{len(parts)} của một bài dài", **(
                        {"ngữ_cảnh": ctx[key]} if ctx.get(key) else {})})
                elif not CJK_RE.search(part):
                    cache.setdefault(pk, {})[c] = part
        if fields:
            item = {"key": key, **fields}
            if ctx.get(key):
                item["ngữ_cảnh"] = ctx[key]
            text = "".join(fields.values())
            hits = {z: v for z, v in terms.items() if z in text}
            if hits:
                item["thuật_ngữ_đã_chốt"] = dict(list(hits.items())[:15])
            todo.append(item)

    style = args.style.read_text(encoding="utf-8")
    glossary = args.glossary.read_text(encoding="utf-8")
    print(f"{args.table}: {len(todo)} rows to translate, {len(cache)} cached", flush=True)
    batches, cur = [], []
    for it in todo:
        big = len(json.dumps(it, ensure_ascii=False)) > CHAR_BUDGET // 3
        if cur and (big or len(cur) >= BATCH or sum(len(json.dumps(x, ensure_ascii=False)) for x in cur + [it]) > CHAR_BUDGET):
            batches.append(cur)
            cur = []
        cur.append(it)
        if big:  # long documents (newspaper articles, letters) get a batch of their own
            batches.append(cur)
            cur = []
    if cur:
        batches.append(cur)
    for b, items in enumerate(batches):
        if b % shards != shard:
            continue
        by_key = {it["key"]: it for it in items}

        pending, err, leaky = dict(by_key), None, {}
        t0 = time.time()
        for attempt in range(4):  # keep the good rows of each answer, retry only the bad ones
            try:
                arr = parse_json_array(llm(args.model, batch_prompt(args.table, spec, list(pending.values()), style,
                                                                    glossary, err), args.timeout, logs, f"{args.table}_{b}"))
            except Exception as exc:
                err = str(exc)[:300]
                print(f"   retry {attempt + 1}: {err}", flush=True)
                continue
            problems = []
            for it in arr:
                key = str(it.get("key", ""))
                key = key if key in pending else {k.replace("\r", ""): k for k in pending}.get(key.replace("\r", ""), key)
                if key not in pending:
                    continue
                row_bad = []
                for c in list(spec["columns"]):
                    if c not in pending[key]:
                        continue
                    got = it.get(c) if c in it else (it.get("vi") if len(spec["columns"]) == 1 else None)
                    vi = literal_breaks(pending[key][c], str(got or "").strip("\r "))
                    bad = check_cell(pending[key][c], vi, spec["columns"][c]) if vi else "trống"
                    if bad == "còn chữ Hán" and len(CJK_RE.findall(vi)) <= LEAK_MAX:
                        leaky[(key, c)] = vi  # nearly done: only a few Chinese characters slipped through
                    if bad:
                        row_bad.append(f"{c} {bad}")
                    else:  # keep every good cell; only the bad ones go back to the model
                        cache.setdefault(key, {})[c] = enforce_terms(pending[key][c], vi, terms)
                        del pending[key][c]
                if row_bad:
                    problems.append(f"{key}: {'; '.join(row_bad)}")
                if not any(c in pending[key] for c in spec["columns"]):
                    del pending[key]
            if not pending:
                break
            err = "; ".join(problems[:5]) or f"thiếu {sorted(pending)[:5]}"
            print(f"   retry {attempt + 1}: {len(pending)} rows left ({err})", flush=True)
        fixable = {kc: vi for kc, vi in leaky.items() if kc[0] in pending and kc[1] in pending[kc[0]]}
        for (key, c), vi in repair_leaks(args.model, fixable, pending, spec, args.timeout, logs,
                                         f"{args.table}_{b}").items():
            cache.setdefault(key, {})[c] = enforce_terms(pending[key][c], vi, terms)
            del pending[key][c]
            if not any(x in pending[key] for x in spec["columns"]):
                del pending[key]
        if pending:
            print(f"   UNTRANSLATED after retries: {sorted(pending)}", flush=True)
        print(f" batch {b + 1}/{len(batches)}: {len(items) - len(pending)}/{len(items)} rows in {time.time() - t0:.0f}s", flush=True)
        cache = merge_cells(cache_path, cache)

    cache = merge_cells(cache_path, cache)
    # reassemble long cells once every part is translated
    for key, r in zip(keys, rows[1:]):
        for c, i in cols.items():
            if i < len(r) and len(r[i]) > LONG_CELL and c not in cache.get(key, {}):
                parts = split_long(r[i])
                got = [cache.get(f"{key}#{n}", {}).get(c) for n in range(len(parts))]
                if all(g is not None for g in got):  # the model drops edge spaces; restore each part's own
                    cache.setdefault(key, {})[c] = "".join(
                        p[:len(p) - len(p.lstrip("\r "))] + g.strip("\r ") + p[len(p.rstrip("\r ")):]
                        for p, g in zip(parts, got))
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")

    orig = [list(r) for r in rows[1:]]
    for key, r, o in zip(keys, rows[1:], orig):
        for c, vi in cache.get(key, {}).items():
            r[cols[c]] = vi
            # A malformed source row can repeat a translated cell in an unnamed column, followed by a
            # different trailing id (e.g. TutorialInfo r3); reuse the translation with that cell's own tail.
            m = TAIL_ID.search(o[cols[c]])
            if m and vi.endswith(m.group()):
                body = o[cols[c]][:m.start()]
                for j, cell in enumerate(o):
                    if j not in cols.values() and cell.startswith(body) and TAIL_ID.fullmatch(cell[len(body):]):
                        r[j] = vi[:-len(m.group())] + cell[len(body):]
            if c in TERM_SOURCES.get(args.table, []) and len(vi) <= 40:
                src = next(x for x, k in zip(read_table(src_path)[1][1:], keys) if k == key)[cols[c]]
                terms.setdefault(src.strip(), vi.strip())
        if spec.get("postprocess") and key in cache:
            named = dict(zip(header, r))
            spec["postprocess"](named)
            r[:] = [named[h] for h in header]
    merge_json(terms_path, terms)
    (out / f"{args.table}.csv").write_bytes(write_table(bom, rows, newline).encode("utf-8"))
    print(f"wrote {out / f'{args.table}.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
