#!/usr/bin/env python3
"""
Download open-source Chinese -> Vietnamese / Idiom dictionaries on demand into
~/.cache/fmv-game-translator/dicts/ so the skill directory stays compact.
"""

import argparse
import os
import sys
import urllib.request
from pathlib import Path
from typing import Dict, List

SOURCES: Dict[str, Dict[str, str]] = {
    "hanviet": {
        "filename": "hanviet.csv",
        "url": "https://raw.githubusercontent.com/ph0ngp/hanviet-pinyin-wordlist/main/hanviet.csv",
        "desc": "Pinyin-aware Hán-Việt dictionary (~195 KB, ph0ngp/hanviet-pinyin-wordlist)",
    },
    "idioms": {
        "filename": "idiom.csv",
        "url": "https://raw.githubusercontent.com/crazywhalecc/idiom-database/master/data/idiom.csv",
        "desc": "Chinese Chengyu idiom explanations (~8.7 MB, crazywhalecc/idiom-database)",
    },
    "vietphrase": {
        "filename": "VietPhrase.txt",
        "url": "https://raw.githubusercontent.com/truyencuatui/VietPhrase/master/VietPhrase.txt",
        "desc": "Classic VietPhrase Chinese->Vietnamese phrase dictionary (~29.6 MB, UTF-16LE)",
    },
}

PRESETS: Dict[str, List[str]] = {
    "hanviet": ["hanviet"],
    "idioms": ["idioms"],
    "vietphrase": ["vietphrase"],
    "core": ["hanviet", "idioms"],
    "all": ["hanviet", "idioms", "vietphrase"],
}


def download_file(url: str, dest: Path) -> int:
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    req = urllib.request.Request(url, headers={"User-Agent": "fmv-game-translator/2.0"})
    with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as out:
        total = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            out.write(chunk)
            total += len(chunk)
    os.replace(tmp, dest)
    return total


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch optional open-source Chinese/Vietnamese dictionaries")
    ap.add_argument(
        "--set",
        dest="preset",
        default="core",
        choices=sorted(PRESETS.keys()),
        help="Dictionary preset to fetch (default: core = hanviet + idioms)",
    )
    ap.add_argument(
        "--dest",
        default=str(Path.home() / ".cache" / "fmv-game-translator" / "dicts"),
        help="Destination directory",
    )
    ap.add_argument("--force", action="store_true", help="Re-download even if file already exists")
    args = ap.parse_args()

    dest_dir = Path(args.dest).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)

    for key in PRESETS[args.preset]:
        info = SOURCES[key]
        out_path = dest_dir / info["filename"]
        if out_path.exists() and not args.force:
            print(f"[SKIP] {out_path} already exists ({out_path.stat().st_size:,} bytes)")
            continue
        print(f"[GET]  {info['desc']} -> {out_path}")
        size = download_file(info["url"], out_path)
        print(f"[OK]   Downloaded {size:,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
