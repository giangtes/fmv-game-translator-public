import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extract_candidates  # noqa: E402
import qa_check_srt  # noqa: E402
import story_translate  # noqa: E402
import translate_fmv_srt as mod  # noqa: E402

LINES = ["佐藤さん、昨日はありがとうございました。", "俺がやったんじゃない。信じてくれよ。", "スマホ、忘れてるよ。"]


def srt(lines):
    return "\n\n".join(f"{i}\n00:00:{i:02},000 --> 00:00:{i + 1:02},900\n{t}" for i, t in enumerate(lines, 1)) + "\n"


def cues(*lines):
    return [{"src": t, "duration": 2.0} for t in lines]


class JapaneseSourceTest(unittest.TestCase):
    def test_detects_japanese_without_taking_chinese_or_english(self):
        self.assertEqual(mod.detect_source_lang(cues(*LINES)), "ja")
        self.assertEqual(mod.detect_source_lang(cues("你别装了，一看就是绿茶。", "鲜の每日，我们走吧。")), "zh")
        self.assertEqual(mod.detect_source_lang(cues("Give me a break.")), "en")
        self.assertEqual(mod.detect_source_lang(cues("……")), "en")

    def test_encoding_shift_jis_but_not_gbk(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.srt"
            p.write_bytes(srt(LINES).encode("cp932"))
            self.assertEqual([c["src"] for c in mod.parse_srt(p)], LINES)
            p.write_bytes(srt(["你别装了，一看就是绿茶。", "老板，这个方案我已经改了三版了。"]).encode("gbk"))
            self.assertEqual(mod.detect_text_encoding(p), "utf-8")
            p.write_text(srt(LINES), encoding="utf-8")
            self.assertEqual(mod.detect_text_encoding(p), "utf-8")

    def test_dictionary_never_falls_back_to_chinese(self):
        for style in ("japanese-modern", "modern"):
            self.assertEqual(mod.resolve_style(style, source_lang="ja")[2].name, "modern_slang_ja_vi.tsv")
        self.assertIsNone(mod.resolve_style("cotrang", source_lang="ja")[2])
        index = mod.DictIndex()
        index.load_file(mod.DICTS_DIR / "modern_slang_ja_vi.tsv")
        self.assertIn("大丈夫", dict(index.find_matches("もう大丈夫だよ")))

    def test_prompt_names_japanese_only_for_japanese(self):
        def prompt(lang, mode):
            return mod.build_prompt("G", "S", "g", lang, "1.srt", cues(LINES[0]), [], [], mode=mode)
        for mode in ("vi-only", "bilingual"):
            self.assertIn("original Japanese", prompt("ja", mode))
            self.assertIn("JAPANESE SOURCE NOTES", prompt("ja", mode))
            self.assertNotIn("JAPANESE SOURCE NOTES", prompt("zh", mode))

    def test_kana_leak_is_retried_then_accepted_on_last_attempt(self):
        def reply(vi):
            return mock.Mock(returncode=0, stdout=f'[{{"id": 1, "vi": "{vi}"}}]', stderr="")
        with mock.patch.object(mod.time, "sleep"):
            with mock.patch.object(mod.subprocess, "run", side_effect=[reply("Cảm ơn ね"), reply("Cảm ơn nhé")]) as run:
                self.assertEqual(mod.call_omp("m", "p", 1, ["ありがとうね"], "vi-only", 3, 5), [{"vi": "Cảm ơn nhé"}])
                self.assertIn("kana", run.call_args.args[0][-1])
            with mock.patch.object(mod.subprocess, "run", return_value=reply("Chữ の")):
                self.assertEqual(mod.call_omp("m", "p", 1, ["の"], "vi-only", 2, 5), [{"vi": "Chữ の"}])

    def test_main_treats_kanji_only_scene_as_japanese(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "in").mkdir()
            (root / "in/1-1.srt").write_text(srt(LINES), encoding="utf-8")
            (root / "in/1-2.srt").write_text(srt(["了解"]), encoding="utf-8")
            (root / "g.yaml").write_text("game_title: T\nstyle: japanese-modern\n", encoding="utf-8")
            prompts = []

            def fake(model, prompt, n, *rest):
                prompts.append(prompt)
                return [{"vi": "x"}] * n
            argv = ["x", "--input-dir", f"{root}/in", "--out-vi", f"{root}/vi", "--cache-dir", f"{root}/c",
                    "--glossary", f"{root}/g.yaml", "--mode", "vi-only"]
            with mock.patch.object(mod, "call_omp", fake), mock.patch.object(sys, "argv", argv), mock.patch.object(mod, "log"):
                self.assertEqual(mod.main(), 0)
            self.assertEqual(len(prompts), 2)
            self.assertTrue(all("original Japanese" in p for p in prompts))

    def test_scan_finds_names_and_style(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "1.srt").write_text(srt(LINES + ["佐藤さんは大人だね", "ユイちゃん、待って"]), encoding="utf-8")
            rep = extract_candidates.scan_directory(Path(td))
        self.assertEqual((rep["source_lang"], rep["recommended_style"]), ("ja", "japanese-modern"))
        terms = {e["term"]: e for e in rep["top_entities"]}
        self.assertEqual(rep["top_entities"][0]["term"], "佐藤")
        self.assertIn("ユイ", terms)

    def test_qa_reports_kana_and_honorifics(self):
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "a", Path(td) / "b"
            a.mkdir()
            b.mkdir()
            (a / "1.srt").write_text(srt(LINES), encoding="utf-8")
            (b / "1.srt").write_text(srt(["Cảm ơn Sato-san.", "Tin tôi よ.", "San sẻ chút đi."]), encoding="utf-8")
            res = qa_check_srt.run_qa(a, b, mode="vi-only", style="japanese-modern")
        self.assertEqual(res["hard_errors"], [])
        self.assertEqual(len(res["kana_left"]), 1)
        self.assertEqual(res["style_warning_counts"], {"-san": 1})

    def test_story_pipeline_has_japanese(self):
        script = story_translate.re.compile(story_translate.SOURCES["ja"]["script"])
        for ch in "日のカ々":
            self.assertTrue(script.search(ch))
        self.assertFalse(script.search("Không sao đâu, Sato"))


if __name__ == "__main__":
    unittest.main()
