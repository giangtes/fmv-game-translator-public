#!/usr/bin/env python3
"""Replace IL2CPP string literals in global-metadata.dat (texts the game code shows at runtime).

Each literal is a (length, dataIndex) pair into the string-literal blob. A translation that fits in the
original bytes is written in place; a longer one is appended to the end of the file and its dataIndex
pointed there (IL2CPP resolves literals as metadata + stringLiteralDataOffset + dataIndex, unbounded).
The patch is always rebuilt from the pristine backup, so reruns are idempotent.

Usage:
  python3 scripts/il2cpp_literals.py --metadata <game>/Yinmi_Data/il2cpp_data/Metadata/global-metadata.dat \
      --backup <work>/backup_meta/global-metadata.dat --csv-src CodeStrings.csv --csv-vi CodeStrings.vi.csv [--apply]
"""
from __future__ import annotations

import argparse
import csv
import shutil
import struct
import subprocess
from pathlib import Path

MAGIC = 0xFAB11BAF


def game_running() -> bool:
    out = subprocess.run(["tasklist.exe", "/FI", "IMAGENAME eq Yinmi.exe"], capture_output=True, text=True,
                         stdin=subprocess.DEVNULL).stdout
    return "yinmi.exe" in out.lower()


def literals(data: bytes) -> tuple[int, int, list[tuple[int, int]]]:
    magic, version = struct.unpack_from("<Ii", data, 0)
    if magic != MAGIC:
        raise SystemExit("not an IL2CPP metadata file (or it is encrypted)")
    lit_off, lit_size, data_off, _ = struct.unpack_from("<4i", data, 8)
    table = [struct.unpack_from("<Ii", data, lit_off + 8 * i) for i in range(lit_size // 8)]
    return lit_off, data_off, table


def patch(data: bytes, mapping: dict[str, str]) -> tuple[bytes, int, int]:
    lit_off, data_off, table = literals(data)
    out = bytearray(data)
    in_place = appended = 0
    seen = set()
    for i, (n, idx) in enumerate(table):
        s = data[data_off + idx:data_off + idx + n].decode("utf-8", "replace")
        if s not in mapping:
            continue
        seen.add(s)
        new = mapping[s].encode("utf-8")
        if len(new) <= n:
            out[data_off + idx:data_off + idx + len(new)] = new
            struct.pack_into("<Ii", out, lit_off + 8 * i, len(new), idx)
            in_place += 1
        else:
            pos = len(out)
            out += new
            struct.pack_into("<Ii", out, lit_off + 8 * i, len(new), pos - data_off)
            appended += 1
    missing = set(mapping) - seen
    if missing:
        raise SystemExit(f"literals not found in metadata: {sorted(missing)}")
    return bytes(out), in_place, appended


def verify(data: bytes, mapping: dict[str, str]) -> None:
    _, data_off, table = literals(data)
    got = {data[data_off + idx:data_off + idx + n].decode("utf-8") for n, idx in table}
    left = [s for s in mapping if s in got and s != mapping[s]]
    absent = [v for v in mapping.values() if v not in got]
    if left or absent:
        raise SystemExit(f"verify failed: {len(left)} originals left, {len(absent)} translations missing")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--metadata", type=Path, required=True)
    ap.add_argument("--backup", type=Path, required=True)
    ap.add_argument("--csv-src", type=Path, required=True, help="one-column CSV (header zh) of source literals")
    ap.add_argument("--csv-vi", type=Path, required=True, help="same CSV translated, rows in the same order")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if not args.backup.exists():
        args.backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.metadata, args.backup)
    src = [r[0] for r in csv.reader(args.csv_src.open(encoding="utf-8"))][1:]
    vi = [r[0] for r in csv.reader(args.csv_vi.open(encoding="utf-8"))][1:]
    if len(src) != len(vi):
        raise SystemExit("source and translated CSV differ in row count")
    mapping = dict(zip(src, vi))
    pristine = args.backup.read_bytes()
    patched, in_place, appended = patch(pristine, mapping)
    verify(patched, mapping)
    print(f"{len(mapping)} literals: {in_place} in place, {appended} appended; {len(pristine)} -> {len(patched)} bytes")
    if args.apply:
        if game_running():
            raise SystemExit("Yinmi.exe is running; close the game before applying")
        args.metadata.write_bytes(patched)
        print(f"applied {args.metadata}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
