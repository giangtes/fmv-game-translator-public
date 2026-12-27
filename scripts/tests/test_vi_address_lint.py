import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "vi_address_lint.py"
sys.path.insert(0, str(SCRIPT.parent))
import vi_address_lint as lint  # noqa: E402


def srt(*lines):
    return "".join(f"{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},900\n<b>{t}</b>\n\n" for i, t in enumerate(lines, 1))


class AddressLintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "out").mkdir()
        (self.tmp / "raw").mkdir()

    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)

    def test_terms_skip_compounds_and_titles(self):
        self.assertEqual(lint.terms("Chú ơi, cháu đến rồi."), {"chú", "cháu"})
        self.assertEqual(lint.terms("Cô dâu đến rồi, chú ý."), set())
        self.assertEqual(lint.terms("Cháu gái của cô Lãnh."), set())
        self.assertEqual(lint.terms("Sao cô biết?"), {"cô"})

    def test_flags_uncle_talking_to_niece_as_co(self):
        (self.tmp / "out/Mov_01.srt").write_text(srt("Sao cô biết chuyện đó?", "Cháu nghe chú nói."), encoding="utf-8")
        r = self.run_script(self.tmp / "out", "--strict")
        self.assertEqual(r.returncode, 1)
        self.assertIn("Mov_01:1-2", r.stdout)

    def test_accept_list_and_consistent_pairs_pass(self):
        (self.tmp / "out/Mov_01.srt").write_text(srt("Sao cô biết?", "Cháu nghe chú nói."), encoding="utf-8")
        (self.tmp / "out/Mov_02.srt").write_text(srt("Sao cháu biết?", "Cháu nghe chú nói."), encoding="utf-8")
        ok = self.tmp / "ok.json"
        ok.write_text(json.dumps(["Mov_01:1-2"]), encoding="utf-8")
        r = self.run_script(self.tmp / "out", "--strict", "--accept", ok)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_benchmark_counts_reviewed_address_fixes(self):
        (self.tmp / "raw/Mov_01.srt").write_text(srt("Sao cô biết?", "Cháu nghe chú nói."), encoding="utf-8")
        (self.tmp / "out/Mov_01.srt").write_text(srt("Sao cháu biết?", "Cháu nghe chú nói."), encoding="utf-8")
        wording = self.tmp / "w.json"
        wording.write_text(json.dumps({"_comment": "x", "Mov_01": {"1": ["<b>你</b>", "<b>Sao cháu biết?</b>"]}},
                                      ensure_ascii=False), encoding="utf-8")
        r = self.run_script(self.tmp / "out", "--benchmark", self.tmp / "raw", "--wording", wording)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1/1 known address errors", r.stderr)


if __name__ == "__main__":
    unittest.main()
