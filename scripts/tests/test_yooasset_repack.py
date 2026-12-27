import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from yooasset_repack import to_game_text
except ModuleNotFoundError:  # UnityPy missing: run with `uv run --with UnityPy`
    to_game_text = None

# the regex the game (VideoSourceResolver.LoadSubtitles) runs over a subtitle TextAsset
GAME_SRT = re.compile(r"(?P<index>\d*\s*)\n(?P<start>\d*:\d*:\d*,\d*)\s*-->\s*(?P<end>\d*:\d*:\d*,\d*)\s*\n"
                      r"(?P<content>.*)\n(?P<content2>.*)\n")


@unittest.skipIf(to_game_text is None, "UnityPy not installed")
class ToGameTextTest(unittest.TestCase):
    def test_every_srt_cue_matches_the_game_regex(self):
        written = "﻿1\r\n00:00:01,000 --> 00:00:02,000\r\n<b>Một</b>\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n<b>Hai</b>\r\n"
        out = to_game_text(written, "srt").decode("utf-8")
        self.assertNotIn("\r", out)
        self.assertEqual([m["content"] for m in GAME_SRT.finditer(out)], ["<b>Một</b>", "<b>Hai</b>"])

    def test_csv_keeps_its_ending(self):
        self.assertEqual(to_game_text("﻿a,b\r\n1,2\r\n"), b"a,b\n1,2\n")


if __name__ == "__main__":
    unittest.main()
