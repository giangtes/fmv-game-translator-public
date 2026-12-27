import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extract_candidates as ext
import fetch_dicts as fd
import qa_check_srt as qa
import translate_fmv_srt as mod


class TranslateFmvSrtTests(unittest.TestCase):
    def test_parse_and_write_srt_preserves_bold_crlf_and_duration(self):
        sample = (
            "1\r\n"
            "00:00:01,000 --> 00:00:02,500\r\n"
            "<b>Hello world</b>\r\n"
            "\r\n"
            "2\r\n"
            "00:00:03,000 --> 00:00:04,500\r\n"
            "Plain line\r\n"
        )
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.srt"
            out = Path(td) / "out.srt"
            src.write_bytes(sample.encode("utf-8"))
            meta, cues = mod.parse_subtitle(src)
            self.assertEqual(meta["format"], "srt")
            self.assertEqual(len(cues), 2)
            self.assertAlmostEqual(cues[0]["duration"], 1.5, places=2)
            self.assertTrue(cues[0]["had_bold"])
            self.assertEqual(cues[0]["src"], "Hello world")
            self.assertFalse(cues[1]["had_bold"])

            mod.write_subtitle(out, meta, cues, ["Xin chào", "Dòng thường"])
            raw = out.read_bytes()
            self.assertIn(b"\r\n", raw)
            text = raw.decode("utf-8")
            self.assertIn("<b>Xin chào</b>", text)
            self.assertNotIn("<b>Dòng thường</b>", text)

    def test_parse_and_write_vtt_and_ass_lossless(self):
        vtt_sample = (
            "WEBVTT\n\n"
            "NOTE sample comment\n\n"
            "cue-1\n"
            "00:00:01.000 --> 00:00:03.500 align:start position:10%\n"
            "<i>Hello</i>, {player}!\n"
        )
        ass_sample = (
            "[Script Info]\r\n"
            "Title: Demo\r\n"
            "[Events]\r\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\r\n"
            "Dialogue: 0,0:00:01.00,0:00:03.50,Default,Hero,0,0,0,,{\\an8}Line one\\NLine two\r\n"
        )
        with tempfile.TemporaryDirectory() as td:
            vtt_in = Path(td) / "demo.vtt"
            vtt_out = Path(td) / "demo_out.vtt"
            vtt_in.write_text(vtt_sample, encoding="utf-8")
            vmeta, vcues = mod.parse_subtitle(vtt_in)
            self.assertEqual(vmeta["format"], "vtt")
            self.assertEqual(len(vcues), 1)
            self.assertAlmostEqual(vcues[0]["duration"], 2.5, places=2)
            mod.write_subtitle(vtt_out, vmeta, vcues, ["<i>Xin chào</i>, {player}!"])
            vtxt = vtt_out.read_text(encoding="utf-8")
            self.assertIn("WEBVTT", vtxt)
            self.assertIn("NOTE sample comment", vtxt)
            self.assertIn("align:start position:10%", vtxt)
            self.assertIn("<i>Xin chào</i>, {player}!", vtxt)

            ass_in = Path(td) / "demo.ass"
            ass_out = Path(td) / "demo_out.ass"
            ass_in.write_bytes(ass_sample.encode("utf-8"))
            ameta, acues = mod.parse_subtitle(ass_in)
            self.assertEqual(ameta["format"], "ass")
            self.assertEqual(len(acues), 1)
            self.assertEqual(acues[0]["lead_tags"], "{\\an8}")
            self.assertEqual(acues[0]["src"], "Line one\nLine two")
            mod.write_subtitle(ass_out, ameta, acues, ["Dòng một\nDòng hai"])
            atxt = ass_out.read_text(encoding="utf-8-sig")
            self.assertIn("[Script Info]", atxt)
            self.assertIn("Dialogue: 0,0:00:01.00,0:00:03.50,Default,Hero,0,0,0,,{\\an8}Dòng một\\NDòng hai", atxt)

    def test_extract_json_array_bilingual_and_vi_only(self):
        raw_bi = (
            "Working...\n"
            "```json\n"
            '[{"id": 1, "en": "Hi.", "vi": "Chào."}, {"id": 2, "en": "Bye.", "vi": "Cáo từ."}]\n'
            "```\n"
        )
        res_bi = mod.extract_json_array(raw_bi, 2, mode="bilingual")
        self.assertEqual(res_bi[0]["vi"], "Chào.")
        self.assertEqual(res_bi[1]["en"], "Bye.")

        raw_vi = 'Working...\n[{"id": 1, "vi": "Tha cho tôi đi."}]'
        res_vi = mod.extract_json_array(raw_vi, 1, mode="vi-only")
        self.assertEqual(res_vi, [{"vi": "Tha cho tôi đi."}])

    def test_styles_auto_load_zh_and_en_dicts_and_no_hardcoding(self):
        for preset in ("cotrang", "modern", "xianxia", "western"):
            for lang in ("zh", "en"):
                name, text, dpath = mod.resolve_style(preset, source_lang=lang)
                self.assertEqual(name, preset)
                self.assertTrue(len(text) > 100)
                self.assertIsNotNone(dpath)
                self.assertTrue(dpath.exists(), f"Missing default dict for ({preset}, {lang})")

        _, _, cotrang_en_dict = mod.resolve_style("cotrang", source_lang="en")
        self.assertEqual(cotrang_en_dict.name, "cotrang_en_mt_vi.tsv")
        _, _, xianxia_en_dict = mod.resolve_style("xianxia", source_lang="en")
        self.assertEqual(xianxia_en_dict.name, "xianxia_en_vi.tsv")
        _, western_text, western_en_dict = mod.resolve_style("western", source_lang="en")
        self.assertEqual(western_en_dict.name, "modern_en_slang_vi.tsv")

        prompt = mod.build_prompt(
            game_title="Noir Detective",
            style_text=western_text,
            glossary_text="game_title: Noir Detective\nstyle: western",
            source_lang="en",
            scene_name="1-1.vtt",
            chunk=[{"src": "Give me a break, {name}!", "duration": 1.2}],
            prev_context=[],
            dict_hits=[("give me a break", "VI: tha cho tôi đi")],
            mode="vi-only",
        )
        self.assertIn("Noir Detective", prompt)
        self.assertNotIn("Hua Manlou", prompt)
        self.assertIn('{"id": <int>, "vi": "<string>"}', prompt)
        self.assertIn('"sec": 1.2', prompt)

    def test_placeholder_and_inline_tag_protection(self):
        self.assertIsNone(mod.validate_cue_tokens("Hello <i>{name}</i>, %s!", "Chào <i>{name}</i>, %s!"))
        err_ph = mod.validate_cue_tokens("Welcome, {player_name}!", "Chào mừng!")
        self.assertIsNotNone(err_ph)
        self.assertIn("placeholder", err_ph)
        err_tag = mod.validate_cue_tokens("<i>(whispering)</i> Run!", "(thì thầm) Chạy đi!")
        self.assertIsNotNone(err_tag)
        self.assertIn("inline tag", err_tag)

    def test_dict_index_tsv_utf16_vietphrase_and_idiom_csv(self):
        idx = mod.DictIndex()
        with tempfile.TemporaryDirectory() as td:
            tsv = Path(td) / "slang.tsv"
            tsv.write_text(
                "term\tvi\ten\tnote\n"
                "绿茶\ttrà xanh\ttwo-faced\tslang\n"
                "Master Brother\tSư huynh\tSenior Brother\tmt\n"
                "PUA\tthao túng tâm lý\tgaslight\tslang\n",
                encoding="utf-8",
            )
            vp = Path(td) / "VietPhrase.txt"
            vp.write_bytes("欺霜赛雪=khi sương tái tuyết/trắng hơn tuyết\n中=trung\n".encode("utf-16"))
            idiom = Path(td) / "idiom.csv"
            idiom.write_text(
                '"word","explanation"\n"刻舟求剑","比喻拘泥成例，不知道跟着情势的变化而改变看法或办法。"\n',
                encoding="utf-8",
            )
            self.assertEqual(idx.load_file(tsv), 3)
            self.assertEqual(idx.load_file(vp), 1)
            self.assertEqual(idx.load_file(idiom), 1)

            hits = dict(idx.find_matches("Master brother, 她真是绿茶，还在PUA我，刻舟求剑，欺霜赛雪。", max_hits=10))
            self.assertIn("Master Brother", hits)
            self.assertIn("绿茶", hits)
            self.assertIn("PUA", hits)
            self.assertIn("刻舟求剑", hits)
            self.assertIn("欺霜赛雪", hits)
            self.assertEqual(idx.find_matches("COMPUTATION", max_hits=10), [])

    def test_extract_candidates_and_hanviet_lookup(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "1-1.srt").write_text(
                "1\n00:00:01,000 --> 00:00:02,000\n<b>柳欺霜</b>\n\n"
                "2\n00:00:02,000 --> 00:00:03,000\n<b>陛下，柳欺霜来了！</b>\n",
                encoding="utf-8",
            )
            hv = d / "hanviet.csv"
            hv.write_text(
                "char,hanviet,pinyin\n柳,['liễu'],liu3\n欺,['khi'],qi1\n霜,['sương'],shuang1\n"
                "乐,['nhạc'],yue4\n乐,['lạc'],le4\n",
                encoding="utf-8",
            )
            rep = ext.scan_directory(d, hv, top_n=10)
            self.assertEqual(rep["source_lang"], "zh")
            self.assertEqual(rep["recommended_style"], "cotrang")
            hv_map = ext.load_hanviet(hv)
            self.assertEqual(ext.render_hanviet("柳欺霜", hv_map), "liễu khi sương")
            self.assertIn("nhạc(yue4)|lạc(le4)", ext.render_hanviet("乐", hv_map))

    def test_qa_check_srt_vi_only_tokens_and_cps(self):
        self.assertIn("core", fd.PRESETS)
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            bak, vi = base / "bak", base / "vi"
            bak.mkdir(); vi.mkdir()
            (bak / "1-1.vtt").write_text(
                "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<i>Run</i>, {player}!\n",
                encoding="utf-8",
            )
            (vi / "1-1.vtt").write_text(
                "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<i>Chạy đi</i>, {player}!\n",
                encoding="utf-8",
            )
            res = qa.run_qa(bak, vi, mode="vi-only", style="western")
            self.assertEqual(res["hard_errors"], [])
            self.assertEqual(res["cps_outliers"], 0)

            # Drop placeholder and make line super long for 1s duration
            (vi / "1-1.vtt").write_text(
                "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n<i>Chạy thật nhanh ra khỏi căn phòng nguy hiểm này ngay lập tức đi nhé!</i>\n",
                encoding="utf-8",
            )
            res2 = qa.run_qa(bak, vi, mode="vi-only", style="western", max_cps=28.0, max_cpl=65)
            self.assertTrue(len(res2["hard_errors"]) > 0)
            self.assertEqual(res2["cps_outliers"], 1)
            self.assertEqual(res2["cpl_outliers"], 1)

    def test_chapter_group_letter_prefixes_and_qa_safe_compounds(self):
        self.assertEqual(mod.chapter_group(Path("1-2.srt")), "ch_01")
        self.assertEqual(mod.chapter_group(Path("A14.srt")), "grp_a")
        self.assertEqual(mod.chapter_group(Path("CH12A.srt")), "grp_ch_01")
        self.assertEqual(mod.chapter_group(Path("TS1_1_1.srt")), "grp_ts")

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            bak, vi = base / "bak", base / "vi"
            bak.mkdir(); vi.mkdir()
            (bak / "1-1.srt").write_text(
                "1\r\n00:00:01,000 --> 00:00:01,600\r\n<b>No, no, no!</b>\r\n\r\n"
                "2\r\n00:00:02,000 --> 00:00:05,000\r\n<b>Keep each other company and hide yourself.</b>\r\n",
                encoding="utf-8",
            )
            (vi / "1-1.srt").write_text(
                "1\r\n00:00:01,000 --> 00:00:01,600\r\n<b>Không, không, không!</b>\r\n\r\n"
                "2\r\n00:00:02,000 --> 00:00:05,000\r\n<b>Bầu bạn dài lâu, ẩn mình giữ thân mình.</b>\r\n",
                encoding="utf-8",
            )
            res = qa.run_qa(bak, vi, mode="vi-only", style="cotrang", max_cps=28.0)
            self.assertEqual(res["hard_errors"], [])
            self.assertEqual(res["style_warning_counts"], {})
            self.assertEqual(res["cps_outliers"], 0)

    def test_pre_normalize_rules_and_scene_card_prompt(self):
        glossary = (
            'game_title: "Hua Manlou"\n'
            'pre_replace:\n'
            '  - from: "Bullying Frost"\n'
            '    to: "Liu Qishuang"\n'
            '  - from: "Frosty"\n'
            '    to: "Qishuang"\n'
            'characters:\n'
            '  - cn: "柳欺霜"\n'
            '    en: "Liu Qishuang"\n'
            '    vi: "Liễu Khi Sương (gọi thân mật: Khi Sương)"\n'
            '    mt_bugs:\n'
            '      - "Bullying Frost"\n'
            '      - "Bully Frost"\n'
            '      - "girl who bullies frost"\n'
        )
        rules = mod.extract_pre_replace_rules(glossary)
        compiled = mod.compile_pre_replace_rules(rules)

        # Explicit + auto-derived mt_bugs without duplicates, longest-first
        self.assertEqual(
            mod.apply_pre_normalize("Wait, Bullying Frost! Is Bully Frost the girl who bullies frost?", compiled),
            "Wait, Liu Qishuang! Is Liu Qishuang the Liu Qishuang?",
        )
        # Word boundary protection: normal words stay untouched
        self.assertEqual(
            mod.apply_pre_normalize("Why are you bullying them in a defrosty room?", compiled),
            "Why are you bullying them in a defrosty room?",
        )
        self.assertEqual(
            mod.apply_pre_normalize("Hey Frosty, come here!", compiled),
            "Hey Qishuang, come here!",
        )

        # Scene card + src_for_llm appear in prompt
        _, style_txt, _ = mod.resolve_style("cotrang", source_lang="en")
        prompt = mod.build_prompt(
            game_title="Hua Manlou",
            style_text=style_txt,
            glossary_text=glossary,
            source_lang="en",
            scene_name="8-11.srt",
            chunk=[{"src": "Bullying Frost!", "src_for_llm": "Liu Qishuang!", "duration": 2.0}],
            prev_context=[],
            dict_hits=[],
            mode="vi-only",
            scene_card="- Setting: Courtyard at night\n- Speakers: Male protagonist talking to Liu Qishuang (female)",
        )
        self.assertIn("SCENE CARD (whole-scene cast, setting & speaker-turn summary):", prompt)
        self.assertIn("Courtyard at night", prompt)
        self.assertIn('"src": "Liu Qishuang!"', prompt)
        self.assertNotIn('"src": "Bullying Frost!"', prompt)


if __name__ == "__main__":
    unittest.main()
