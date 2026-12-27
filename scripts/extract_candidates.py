#!/usr/bin/env python3
"""
Pass 1 scanner for FMV & game subtitles (.srt, .vtt, .ass/.ssa):
- Detects subtitle formats and source language (zh, ja or en)
- Guesses game genre style (cotrang / xianxia / modern / western)
- Extracts top recurring entity/character candidates and short speaker tags
- Optionally annotates Chinese candidates with Hán-Việt readings from hanviet.csv
  (highlighting polyphonic characters so translators verify the intended reading)
"""

import argparse
import collections
import csv
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import translate_fmv_srt as core

EN_STOP = {
    "The", "You", "I", "It", "This", "That", "What", "Why", "How", "Who", "Where", "When",
    "If", "But", "And", "Not", "Do", "Don", "Are", "Is", "We", "He", "She", "They", "My",
    "Your", "No", "Yes", "Come", "Go", "Let", "Just", "Please", "Thank", "Sorry", "Good",
    "Well", "Now", "Here", "There", "All", "So", "In", "On", "To", "For", "Of", "As", "Be",
    "Have", "Can", "Will", "Would", "Could", "Should", "Did", "Does", "Was", "Were", "Has",
    "Had", "Then", "Still", "Even", "Only", "Also", "Too", "Very", "Really", "Actually",
    "Maybe", "Look", "Listen", "Wait", "Stop", "Take", "Give", "Tell", "Ask", "Know",
    "Think", "Want", "Need", "See", "Make", "Get", "Oh", "Ah", "Hey", "Okay", "Yeah",
    "Right", "Sure", "Fine", "Great", "Nice", "True", "Wrong", "Because", "Although",
    "Since", "Before", "After", "While", "Until", "Unless", "Alright", "Today", "Tomorrow",
    "Yesterday", "Everyone", "Everything", "Nothing", "Something", "Someone", "Anyone",
}

ZH_STOP = {
    "什么", "怎么", "为什么", "不是", "没有", "可以", "我们", "你们", "他们", "她们",
    "这个", "那个", "现在", "知道", "觉得", "应该", "已经", "还是", "但是", "因为",
    "所以", "如果", "真的", "这么", "那么", "一下", "一点", "起来", "出来", "过来",
    "回去", "不要", "不能", "不会", "这里", "那里", "自己", "其实", "就是", "只是",
}

JA_STOP = {
    "自分", "今日", "明日", "昨日", "本当", "大丈夫", "一緒", "何か", "時間", "最近", "全部", "全然", "絶対", "多分",
    "今度", "先生", "先輩", "皆", "お前", "貴方", "彼女", "誰か", "意味", "気持", "仕事", "学校", "電話",
}
JA_NAME = re.compile(r"([一-鿿々]{1,4}|[ァ-ヺー]{2,}|[ぁ-ゖ]{2,4})(?:さん|くん|君|ちゃん|さま|様|先輩|先生)")
JA_TERM = re.compile(r"[ァ-ヺー]{2,}(?:・[ァ-ヺー]{2,})*|[一-鿿々]{2,5}")
# Japanese needs its own markers: 大人 is "adult" there, not a magistrate.
JA_PERIOD_MARKERS = ["拙者", "御意", "お主", "ござる", "侍", "江戸", "幕府", "殿下", "姫様"]

GENRE_MARKERS = {
    "xianxia": [
        "炼气", "筑基", "金丹", "元婴", "化神", "渡劫", "灵气", "灵石", "宗门", "道友", "师尊", "法宝", "丹药",
        "cultivation", "spiritual qi", "spirit stone", "golden core", "nascent soul", "tribulation", "fellow daoist",
    ],
    "cotrang": [
        "陛下", "皇上", "臣妾", "奴婢", "公子", "姑娘", "在下", "掌柜", "师兄", "师姐", "江湖", "轻功", "青楼", "王爷", "大人",
        "emperor", "your majesty", "senior sister", "master brother", "young master", "kingdom", "palace", "assassin", "qinggong",
    ],
    "modern": [
        "公司", "老板", "加班", "手机", "微信", "快递", "地铁", "闺蜜", "绿茶", "社死", "热搜", "网红", "直播", "大学", "室友",
        "company", "office", "wechat", "subway", "ceo", "overtime", "campus", "apartment", "livestream",
    ],
    "western": [
        "detective", "suspect", "precinct", "sergeant", "captain", "fbi", "cia", "backup", "radio", "warrant",
        "spaceship", "protocol", "bunker", "sheriff", "colonel", "agent",
    ],
}


def load_hanviet(path: Path) -> Dict[str, List[Tuple[str, str]]]:
    mapping: Dict[str, List[Tuple[str, str]]] = {}
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ch = (row.get("char") or "").strip()
            hv_raw = (row.get("hanviet") or "").strip()
            py = (row.get("pinyin") or "").strip()
            if not ch or not hv_raw:
                continue
            readings = re.findall(r"'([^']+)'", hv_raw)
            hv = "/".join(readings) if readings else hv_raw
            mapping.setdefault(ch, []).append((hv, py))
    return mapping


def render_hanviet(word: str, hv_map: Dict[str, List[Tuple[str, str]]]) -> str:
    parts: List[str] = []
    for ch in word:
        entries = hv_map.get(ch)
        if not entries:
            parts.append(ch)
        elif len(entries) == 1:
            parts.append(entries[0][0])
        else:
            uniq = []
            for hv, py in entries:
                lbl = f"{hv}({py})" if py else hv
                if lbl not in uniq:
                    uniq.append(lbl)
            parts.append("[" + "|".join(uniq[:3]) + "]")
    return " ".join(parts)


def guess_genre(texts: List[str], src_lang: str) -> Tuple[str, Dict[str, int]]:
    joined = "\n".join(texts).lower()
    if src_lang == "ja":
        period = sum(joined.count(kw) for kw in JA_PERIOD_MARKERS)
        return ("cotrang" if period >= max(3, len(texts) // 50) else "japanese-modern"), {"period": period}
    scores: Dict[str, int] = {}
    for g, kws in GENRE_MARKERS.items():
        scores[g] = sum(joined.count(kw.lower()) for kw in kws)
    best = max(scores.items(), key=lambda x: x[1])
    if best[1] > 0:
        return best[0], scores
    return ("modern" if src_lang == "zh" else "western"), scores


def scan_directory(input_dir: Path, hanviet_path: Optional[Path] = None, top_n: int = 40) -> Dict[str, object]:
    files = core.list_subtitle_files(input_dir)
    formats = collections.Counter(p.suffix.lower() for p in files)
    all_cues = []
    for f in files:
        _, cs = core.parse_subtitle(f)
        all_cues.extend(cs)

    src_lang = core.detect_source_lang(all_cues)
    texts = [c["src"] for c in all_cues if c["src"].strip()]
    genre, genre_scores = guess_genre(texts, src_lang)

    hv_map = load_hanviet(hanviet_path) if (hanviet_path and hanviet_path.exists()) else {}

    short_cues = collections.Counter()
    entities = collections.Counter()

    for t in texts:
        t_clean = t.strip()
        if src_lang == "zh":
            if 2 <= len(t_clean) <= 5 and re.fullmatch(r"[\u4e00-\u9fff]+", t_clean) and t_clean not in ZH_STOP:
                short_cues[t_clean] += 1
            for seq in re.findall(r"[\u4e00-\u9fff]{2,}", t_clean):
                for n in (2, 3):
                    for i in range(0, len(seq) - n + 1):
                        sub = seq[i : i + n]
                        if sub not in ZH_STOP:
                            entities[sub] += 1
        elif src_lang == "ja":
            if 1 <= len(t_clean) <= 6:
                short_cues[t_clean] += 1
            # a word before さん/くん/... is almost surely a name, so it outranks plain words of the same count
            names = {m.group(1) for m in JA_NAME.finditer(t_clean)} - JA_STOP
            for name in names:
                entities[name] += 2
            for m in JA_TERM.finditer(t_clean):
                if m.group(0) not in JA_STOP and m.group(0) not in names:
                    entities[m.group(0)] += 1
        else:
            words = t_clean.split()
            if 1 <= len(words) <= 3 and len(t_clean) <= 28:
                short_cues[t_clean] += 1
            for m in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b", t_clean):
                phrase = m.group(1)
                if phrase.split()[0] not in EN_STOP:
                    entities[phrase] += 1

    top_entities = []
    for term, cnt in entities.most_common(top_n):
        item = {"term": term, "count": cnt}
        if src_lang == "zh" and hv_map:
            item["hanviet"] = render_hanviet(term, hv_map)
        top_entities.append(item)

    return {
        "files": len(files),
        "formats": dict(formats),
        "cues": len(all_cues),
        "source_lang": src_lang,
        "recommended_style": genre,
        "genre_scores": genre_scores,
        "top_short_cues": [{"text": k, "count": v} for k, v in short_cues.most_common(25)],
        "top_entities": top_entities,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Pass 1 entity/genre scanner for FMV/game subtitles (.srt/.vtt/.ass)")
    ap.add_argument("--input-dir", required=True)
    ap.add_argument(
        "--hanviet",
        default=str(Path.home() / ".cache" / "fmv-game-translator" / "dicts" / "hanviet.csv"),
        help="Optional path to hanviet.csv for Hán-Việt suggestions on Chinese entities",
    )
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument("--out-json", default="", help="Optional path to write full JSON report")
    args = ap.parse_args()

    hv_path = Path(args.hanviet).expanduser() if args.hanviet else None
    report = scan_directory(Path(args.input_dir), hv_path, top_n=args.top)

    if args.out_json:
        Path(args.out_json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Files: {report['files']} {report['formats']} | Cues: {report['cues']} | "
        f"Detected source_lang: {report['source_lang']} | Recommended style: {report['recommended_style']} "
        f"(scores={report['genre_scores']})"
    )
    print("\nTop recurring entities / proper noun candidates:")
    for item in report["top_entities"][:30]:
        extra = f"  -> HV: {item['hanviet']}" if "hanviet" in item else ""
        print(f"  {item['count']:4d}  {item['term']}{extra}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
