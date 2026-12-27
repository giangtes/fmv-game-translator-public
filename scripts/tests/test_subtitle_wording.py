import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "yincang_subtitle_wording.py"
SRC = "1\n00:00:01,000 --> 00:00:02,000\n<b>你好</b>\n\n2\n00:00:03,000 --> 00:00:04,000\n<b>再见</b>\n\n"
VI = "1\n00:00:01,000 --> 00:00:02,000\n<b>Chào</b>\n\n2\n00:00:03,000 --> 00:00:04,000\n<b>Tạm biệt</b>\n\n"


class SubtitleWordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "work/extracted_srt/01").mkdir(parents=True)
        (self.tmp / "work/extracted_srt/01/Mov_01.srt").write_text(SRC, encoding="utf-8")
        (self.tmp / "vi").mkdir()
        (self.tmp / "vi/Mov_01.srt").write_text(VI, encoding="utf-8")
        self.wording = self.tmp / "wording.json"
        self.wording.write_text(json.dumps({"_comment": "x"}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    def run_script(self, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), "--work-dir", str(self.tmp / "work"),
                               "--wording", str(self.wording), "--cards", str(self.tmp / "none.json"), *extra],
                              capture_output=True, text=True)

    def test_set_reads_source_and_keeps_bold(self):
        r = self.run_script("--set", "Mov_01:2=Hẹn gặp lại")
        self.assertEqual(r.returncode, 0, r.stderr)
        spec = json.loads(self.wording.read_text(encoding="utf-8"))
        self.assertEqual(spec["Mov_01"]["2"], ["<b>再见</b>", "<b>Hẹn gặp lại</b>"])
        self.assertTrue(self.wording.read_text(encoding="utf-8").endswith("}\n"))

    def test_set_then_stage_applies_cue(self):
        self.run_script("--set", "Mov_01:2=Hẹn gặp lại")
        r = self.run_script("--srt-dir", str(self.tmp / "vi"), "--out", str(self.tmp / "stage"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("<b>Hẹn gặp lại</b>", (self.tmp / "stage/Mov_01.srt").read_text(encoding="utf-8"))

    def test_show_marks_reviewed_cues(self):
        self.run_script("--set", "Mov_01:2=Hẹn gặp lại")
        r = self.run_script("--srt-dir", str(self.tmp / "vi"), "--show", "Mov_01")
        self.assertEqual(r.stdout.splitlines(), ["   1   你好 | Chào", "   2 * 再见 | Hẹn gặp lại"])

    def test_set_rejects_missing_cue(self):
        r = self.run_script("--set", "Mov_01:9=x")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no cue 9", r.stderr)


if __name__ == "__main__":
    unittest.main()
