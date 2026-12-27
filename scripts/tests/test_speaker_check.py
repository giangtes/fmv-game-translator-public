import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "speaker_check.py"
sys.path.insert(0, str(SCRIPT.parent))
try:
    import yaml  # noqa: F401
    import speaker_check as sc
except ImportError:  # PyYAML is optional for the rest of the toolkit
    sc = None

GLOSSARY = """
characters:
  - cn: "曹"
    vi: "Tào Tông Lâm (tự Hoài Nghĩa)"
  - cn: "顾"
    vi: "Cố Khả Khanh"
  - cn: "宋"
    vi: "Tống Tử Chiêu"
relationships:
  - from: "Tào Tông Lâm"
    to: "Cố Khả Khanh (cháu)"
    vi_self: "chú / ta"
    vi_other: "cháu"
  - from: "Tống Tử Chiêu ↔ Cố Khả Khanh — chương 14"
    to: "nhau"
    vi_self: "Tống 'anh', Cố 'em'"
    vi_other: "gọi nhau 'anh' / 'em'"
"""


def row(spk, to, vi):
    return {"zh": "你", "speaker": spk, "to": to, "vi": vi}


@unittest.skipIf(sc is None, "PyYAML not installed")
class SpeakerCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "final").mkdir()
        self.glossary = self.tmp / "g.yaml"
        self.glossary.write_text(GLOSSARY, encoding="utf-8")

    def write(self, rows):
        (self.tmp / "final/Mov_01.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    def run_script(self, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), "--final", str(self.tmp / "final"),
                               "--glossary", str(self.glossary), *map(str, extra)], capture_output=True, text=True)

    def test_pronouns_skip_third_person_and_kinship_nouns(self):
        self.assertEqual(sc.pronouns("Sao cô biết?"), {"cô"})
        self.assertEqual(sc.pronouns("Cô ta là cháu gái của cậu tôi."), {"tôi"})
        self.assertEqual(sc.pronouns("Cô Lãnh đến rồi, chú ý."), set())

    def test_relationship_rows_both_ways_for_pairs(self):
        rel = sc.load_relationships(sc.yaml.safe_load(GLOSSARY))
        self.assertEqual(rel[("Tào Tông Lâm", "Cố Khả Khanh")], {"chú", "cháu"})
        self.assertEqual(rel[("Cố Khả Khanh", "Tống Tử Chiêu")], {"anh", "em"})

    def test_flags_address_missing_pair_and_misspelt_label(self):
        self.write([row("Tào Tông Lâm", "Cố Khả Khanh", "Sao cô biết?"),
                    row("Tào Tông Lâm", "Cố Khả Khanh", "Cháu đừng hỏi."),
                    row("Tổng Tử Chiêu", "Cố Khả Khanh", "Em đi đâu?"),
                    row("Tống Tử Chiêu", "Tống Tử Chiêu", "Tôi phải nhanh lên."),
                    *[row("Tào Tông Lâm", "Tống Tử Chiêu", "Cậu đi đi.")] * 3])
        review = self.tmp / "review.json"
        r = self.run_script("--review-out", review)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Mov_01:1", r.stdout)
        self.assertNotIn("Mov_01:2 ", r.stdout)
        self.assertIn("Tào Tông Lâm → Tống Tử Chiêu", r.stdout)
        self.assertIn("'Tổng Tử Chiêu'", r.stdout)
        self.assertEqual([x["id"] for x in json.loads(review.read_text(encoding="utf-8"))["Mov_01"]], [1])

    def test_reviewed_srt_overrides_json_text(self):
        self.write([row("Tào Tông Lâm", "Cố Khả Khanh", "Sao cô biết?")])
        (self.tmp / "srt").mkdir()
        (self.tmp / "srt/Mov_01.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n<b>Sao cháu biết?</b>\n\n",
                                                 encoding="utf-8")
        r = self.run_script("--srt-dir", self.tmp / "srt")
        self.assertIn("0 address flags", r.stderr)


if __name__ == "__main__":
    unittest.main()
