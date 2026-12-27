import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import novel_translate as nov  # noqa: E402

PAGE = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="ja" lang="ja"><head><title>x</title><style>p{writing-mode: vertical-rl}</style></head>
<body><!-- keep --><h1 class="t">第一章　手紙</h1><div>地の文だ。<p id="a"><span>佐藤は<em>とても</em>驚いた &amp; 笑った。</span></p></div>
<p><ruby>結衣<rp>(</rp><rt>ゆい</rt><rp>)</rp></ruby>が言った。<br/>「行こう」</p><p><img src="i.png" alt=""/></p><p>＊＊＊</p></body></html>"""
OPF = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>本</dc:title><dc:language>ja</dc:language></metadata><manifest><item id="n" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>
<item id="c" href="text/c%201.xhtml" media-type="application/xhtml+xml"/><item id="s" href="s.css" media-type="text/css"/></manifest>
<spine page-progression-direction="rtl"><itemref idref="c"/></spine></package>"""
NAV = '<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><ol><li><a href="text/c%201.xhtml">第一章 手紙</a></li><li><a href="x">奥付</a></li></ol></nav></body></html>'
BOX = '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/c.opf"/></rootfiles></container>'


def make_epub(path, extra=None):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        for n, d in {"META-INF/container.xml": BOX, "OPS/c.opf": OPF, "OPS/nav.xhtml": NAV, "OPS/text/c 1.xhtml": PAGE,
                     "OPS/s.css": "body{-epub-writing-mode:vertical-rl}", "OPS/text/i.png": b"\x89PNG", **(extra or {})}.items():
            z.writestr(n, d)


class FakeModel:
    """Answers like a model: a Vietnamese sentence per paragraph, with the inline marks kept."""

    def __init__(self, spoil=None):
        self.prompts, self.spoil = [], spoil

    def __call__(self, model, prompt, timeout, logs, tag):
        self.prompts.append((tag, prompt))
        if tag.startswith("memory"):
            no = int(tag.split("_")[1])
            return json.dumps({"brief": f"tóm tắt ngắn {no}", "summary": f"tóm tắt dài {no}", "address": [],
                               "terms": [{"src": "林风", "vi": f"Lâm Phong {no}", "note": "MALE"}]}, ensure_ascii=False)
        if tag.startswith("polish"):
            return '[{"id": 1, "find": "Đoạn", "replace": "Khúc", "reason": "r"}]'
        todo = prompt.split("CẦN DỊCH", 1)[1].split("LẦN TRƯỚC LỖI")[0]
        out = [f"[[{n}]] Đoạn dịch số {n} đủ dài để không bị coi là lược bớt, " * 3 + "".join(nov.MARK.findall(s)) + f"Lâm Phong {tag.split('_')[1].lstrip('0')} hết."
               for n, s in re.findall(r"^\[\[(\d+)\]\] (.*)$", todo, re.M)]
        out = [re.sub(r"(?<!^)\[\[\d+\]\] ", "", o) for o in out]
        return self.spoil(tag, out) if self.spoil else "\n\n".join(out)


def run(model, *argv):
    with mock.patch.object(nov, "llm", model), mock.patch.object(sys, "argv", ["x", *map(str, argv)]), \
            mock.patch("time.sleep"), contextlib.redirect_stdout(io.StringIO()):
        return nov.main()


class NovelTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)

    def write_zh(self, chapters=5):
        path = self.dir / "b.txt"
        path.write_bytes("\n".join(f"第{c}章 夜访\n　　林风推开门，看见雪地里站着一个人。\n　　“你是谁？”他问。" for c in "一二三四五"[:chapters]).encode("gb18030"))
        return path

    def test_reads_text_encodings_and_headings(self):
        chapters, _ = nov.load_book(self.write_zh(), "")
        self.assertEqual(len(chapters), 5)
        self.assertEqual(chapters[0]["paras"][1], "林风推开门，看见雪地里站着一个人。")
        self.assertEqual(nov.decode("彼女は笑った。".encode("cp932")), "彼女は笑った。")
        for ok in ("第12章 夜访", "第十二話", "제 3 장", "Chapter IV", "プロローグ", "番外"):
            self.assertTrue(nov.is_heading(ok), ok)
        for no in ("第一次见到他", "Part of me knew.", "他走进第二章的世界"):
            self.assertFalse(nov.is_heading(no), no)
        self.assertEqual(nov.detect_lang("그는 문을 열었다."), "ko")

    def test_joins_hard_wrapped_english_only(self):
        self.assertEqual(nov.paragraphs("It was a dark\nand stormy night.\n\nHe left\nat once."), ["It was a dark and stormy night.", "He left at once."])
        self.assertEqual(len(nov.paragraphs("他走了。\n她笑了。\n\n天黑了。\n下雪了。")), 4)

    def test_epub_round_trip_keeps_markup(self):
        src, out = self.dir / "a.epub", self.dir / "o.epub"
        make_epub(src)
        book = nov.Epub(src)
        paras = book.chapters()[0]["paras"]
        self.assertEqual(paras, ["第一章 手紙", "地の文だ。", "佐藤は⟦1⟧とても⟦2⟧驚いた & 笑った。", "結衣（ゆい）が言った。", "「行こう」"])
        missing = book.write(out, {"OPS/text/c 1.xhtml": ["Chương 1: Lá thư", "Lời kể.", "Sato ⟦1⟧rất⟦2⟧ ngạc nhiên & <cười>.", "Yui nói.", "“Đi thôi”"]})
        self.assertEqual(missing, ["奥付"])
        with zipfile.ZipFile(out) as z:
            self.assertEqual((z.infolist()[0].filename, z.infolist()[0].compress_type), ("mimetype", zipfile.ZIP_STORED))
            page = z.read("OPS/text/c 1.xhtml").decode()
            ET.fromstring(re.sub(r"<!DOCTYPE[^>]*>", "", page))
            self.assertIn('<p id="a"><span>Sato <em>rất</em> ngạc nhiên &amp; &lt;cười&gt;.</span></p>', page)
            self.assertIn("<!-- keep -->", page)
            self.assertIn("＊＊＊", page)
            self.assertIn('xml:lang="vi" lang="vi"', page)
            self.assertNotIn("vertical", page + z.read("OPS/s.css").decode())
            self.assertIn("Chương 1: Lá thư</a>", z.read("OPS/nav.xhtml").decode())
            opf = z.read("OPS/c.opf").decode()
            self.assertIn("<dc:language>vi<", opf)
            self.assertNotIn("rtl", opf)
            self.assertEqual(z.read("OPS/text/i.png"), b"\x89PNG")

    def test_refuses_drm(self):
        make_epub(self.dir / "d.epub", {"META-INF/rights.xml": "<r/>"})
        with self.assertRaises(SystemExit):
            nov.Epub(self.dir / "d.epub")

    def test_memory_flows_forward_and_run_resumes(self):
        src, work, out = self.write_zh(), self.dir / "w", self.dir / "o.txt"
        m = FakeModel()
        self.assertEqual(run(m, "translate", "--input", src, "--work", work, "--out", out), 0)
        last = dict(m.prompts)["draft_0005_1"]
        self.assertIn("tóm tắt dài 4", last)
        self.assertIn("Chương 1: tóm tắt ngắn 1", last)
        self.assertNotIn("tóm tắt dài 1", last)
        self.assertIn("林风 => Lâm Phong 1 ", last)  # the first rendering wins
        self.assertEqual(out.read_text(encoding="utf-8").count("Đoạn dịch số 1"), 15)
        self.assertIn("'林风' dịch là 'Lâm Phong 2'", (work / "qa.md").read_text(encoding="utf-8"))
        again = FakeModel()
        run(again, "translate", "--input", src, "--work", work, "--out", out)
        self.assertEqual(again.prompts, [])
        run(again, "translate", "--input", src, "--work", work, "--redo", "2")
        self.assertEqual([t for t, _ in again.prompts], ["draft_0002_1", "memory_0002"])
        run(again, "translate", "--input", src, "--work", work, "--polish", "--chapters", "3")
        self.assertEqual([t for t, _ in again.prompts[2:]], ["polish_0003_1", "memory_0003"])

    def test_dead_model_stops_but_keeps_finished_chapters(self):
        def die(tag, out):
            if tag.startswith("draft_0002"):
                raise RuntimeError("quota")
            return "\n".join(out)
        m = FakeModel(die)
        with self.assertRaises(RuntimeError):
            run(m, "translate", "--input", self.write_zh(), "--work", self.dir / "w")
        self.assertEqual(sum(t.startswith("draft_0002") for t, _ in m.prompts), 3)  # no splitting into ever more calls
        self.assertEqual([p.name for p in (self.dir / "w/chapters").iterdir()], ["0001.json"])

    def test_missing_paragraph_is_split_and_recovered(self):
        def drop(tag, out):
            return "\n".join(out[:-1] if len(out) > 1 else out)
        src = self.write_zh(1)
        run(FakeModel(drop), "translate", "--input", src, "--work", self.dir / "w")
        state = json.loads((self.dir / "w/chapters/0001.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["vi"]), 3)
        self.assertTrue(all(state["vi"]))

    def test_memory_keeps_only_real_names(self):
        raw = json.dumps({"brief": "b", "summary": "s", "terms": [
            {"src": "苏婉", "vi": "Tô Uyển"}, {"src": "公子", "vi": "chưởng quầy"}, {"src": "天剑阁", "vi": "Thiên Kiếm các"}]}, ensure_ascii=False)
        mem = nov.valid_memory(raw, ["苏婉道：“公子。”"], ["Tô Uyển nói: “Chưởng quầy.”"])
        self.assertEqual([t["src"] for t in mem["terms"]], ["苏婉"])
        mem = nov.valid_memory('{"brief": "b", "summary": "s", "terms": [{"src": "結衣（ゆい）", "vi": "Yui"}]}', ["結衣（ゆい）が"], ["Yui"])
        self.assertEqual(mem["terms"][0]["src"], "結衣")
        with self.assertRaises(ValueError):
            nov.valid_memory('{"brief": "b"}', [], [])

    def test_problems(self):
        self.assertIsNone(nov.problems("他走了。", "Hắn đi rồi.", "zh"))
        self.assertIn("chữ Hán", nov.problems("他走了。", "Hắn 走 rồi.", "zh"))
        self.assertIn("lược bớt", nov.problems("雪" * 40, "Tuyết rơi.", "zh"))
        self.assertIn("⟦", nov.problems("a⟦1⟧b⟦2⟧", "x⟦2⟧y⟦1⟧", "en"))
        self.assertEqual(nov.force_marks("a⟦1⟧b⟦2⟧", "x⟦2⟧y"), "xy⟦1⟧⟦2⟧")

    def test_edits_are_guarded(self):
        paras, vis = ["他走了。", "她笑了。"], ["Hắn đi rồi, đi rồi.", "Nàng cười, một nụ cười rất nhẹ và rất buồn."]
        edits = [{"id": 1, "find": "đi rồi", "replace": "bỏ đi"},          # ambiguous
                 {"id": 1, "find": "Hắn", "replace": "他"},                 # leaks source
                 {"id": 2, "find": ", một nụ cười rất nhẹ và rất buồn", "replace": ""},  # deletes
                 {"id": 9, "find": "a", "replace": "b"}, {"id": "x"},
                 {"id": 2, "find": "Nàng", "replace": "Cô"}]
        out, ok = nov.apply_edits(paras, vis, edits, "zh", 1, 2)
        self.assertEqual(out, [vis[0], "Cô cười, một nụ cười rất nhẹ và rất buồn."])
        self.assertEqual(len(ok), 1)

    def test_glossary_names_in_report(self):
        g = 'characters:\n  - cn: "林风"\n    gender: MALE\n    role: "x"\n    vi: "Lâm Phong (hắn)"\n'
        self.assertEqual(nov.glossary_pairs(g), [("林风", "Lâm Phong")])
        text = nov.report([{"no": 1, "src": ["林风走了。"], "vi": ["Người kia đi rồi."]}], g, "zh", [])
        self.assertIn("thiếu tên 'Lâm Phong'", text)


if __name__ == "__main__":
    unittest.main()
