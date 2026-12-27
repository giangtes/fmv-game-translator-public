#!/usr/bin/env python3
"""List and rewrite string literals (`ldstr`) in a .NET assembly without a .NET toolchain.

Used for HybridCLR hot-update DLLs (e.g. 隐藏真探's tpgame.dll, shipped as a TextAsset in a YooAsset bundle), whose
literals do not live in global-metadata.dat.

Rewriting works per ldstr site, so a literal that the code also compares or uses as a lookup key can be translated
where it is displayed and left alone where it is matched:
  * the whole metadata block is copied to the end of the last PE section and the #US (user string) heap inside it grows with the
    new strings; the CLI header points at the copy. Old string offsets stay valid, so untouched sites are unchanged.
  * each chosen `ldstr` site gets the token of its new string (same instruction length, no IL layout change).

  list:   uv run --no-project --with pefile python3 scripts/dotnet_ldstr_patch.py list tpgame.dll sites.json
"""
from __future__ import annotations

import json
import re
import struct
import sys

import pefile

CJK = re.compile(r"[㐀-鿿]")

# operand sizes of one-byte opcodes (ECMA-335 III); 0xfe-prefixed opcodes are handled separately
_OPERAND = dict.fromkeys(range(0x100), 0)
for _op in (0x0E, 0x0F, 0x10, 0x11, 0x12, 0x13, 0x1F, *range(0x2B, 0x38), 0xDE):
    _OPERAND[_op] = 1
for _op in (0x20, 0x22, 0x27, 0x28, 0x29, *range(0x38, 0x45), 0x6F, 0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x79,
            0x7B, 0x7C, 0x7D, 0x7E, 0x7F, 0x80, 0x81, 0x8C, 0x8D, 0x8F, 0xA3, 0xA4, 0xA5, 0xC2, 0xC6, 0xD0, 0xDD):
    _OPERAND[_op] = 4
_OPERAND[0x21] = _OPERAND[0x23] = 8
_OPERAND_FE = {0x06: 4, 0x07: 4, 0x09: 2, 0x0A: 2, 0x0B: 2, 0x0C: 2, 0x0D: 2, 0x0E: 2, 0x12: 1, 0x15: 4, 0x16: 4,
               0x19: 1, 0x1C: 4}
LDSTR, CALLS = 0x72, (0x28, 0x6F, 0x73)


def _blob_len(buf: bytes, off: int) -> tuple[int, int]:
    b = buf[off]
    if b & 0x80 == 0:
        return b, 1
    if b & 0xC0 == 0x80:
        return ((b & 0x3F) << 8) | buf[off + 1], 2
    return ((b & 0x1F) << 24) | (buf[off + 1] << 16) | (buf[off + 2] << 8) | buf[off + 3], 4


def _blob_prefix(n: int) -> bytes:
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return struct.pack(">H", 0x8000 | n)
    return struct.pack(">I", 0xC0000000 | n)


class Assembly:
    def __init__(self, data: bytes):
        self.data = bytearray(data)
        self.pe = pefile.PE(data=bytes(data), fast_load=True)
        cli_rva = self.pe.OPTIONAL_HEADER.DATA_DIRECTORY[14].VirtualAddress
        self.cli_off = self.pe.get_offset_from_rva(cli_rva)
        self.md_rva, self.md_size = struct.unpack_from("<II", data, self.cli_off + 8)
        self.md_off = self.pe.get_offset_from_rva(self.md_rva)
        self._streams()

    def _streams(self) -> None:
        d, o = self.data, self.md_off
        vlen = struct.unpack_from("<I", d, o + 12)[0]
        p = o + 16 + vlen + 2
        n = struct.unpack_from("<H", d, p)[0]
        p += 2
        self.streams = {}
        for _ in range(n):
            off, size = struct.unpack_from("<II", d, p)
            end = d.index(b"\0", p + 8)
            name = d[p + 8:end].decode()
            self.streams[name] = (p, off, size)  # header position, offset from metadata start, size
            p = (end + 4) & ~3
        _, us_off, us_size = self.streams["#US"]
        self.us = bytes(d[self.md_off + us_off:self.md_off + us_off + us_size])

    def user_string(self, offset: int) -> str:
        n, h = _blob_len(self.us, offset)
        return self.us[offset + h:offset + h + n - 1].decode("utf-16-le")

    def ldstr_sites(self):
        """Yield (file offset of the ldstr opcode, #US offset, literal, method index, [following call tokens])."""
        import dnfile  # only for walking MethodDef rows and names

        dn = dnfile.dnPE(data=bytes(self.data))
        mds = dn.net.mdtables
        owner = {}
        for t in mds.TypeDef.rows:
            for m in t.MethodList or []:
                owner[m.row_index] = f"{t.TypeNamespace}.{t.TypeName}".lstrip(".")

        def target(tok: int) -> str:
            tbl, idx = tok >> 24, tok & 0xFFFFFF
            try:
                if tbl == 0x06:
                    return f"{owner.get(idx, '?')}::{mds.MethodDef.rows[idx - 1].Name}"
                if tbl == 0x0A:
                    r = mds.MemberRef.rows[idx - 1]
                    c = r.Class.row
                    return f"{getattr(c, 'TypeName', None) or getattr(c, 'Name', '?')}::{r.Name}"
            except Exception:
                pass
            return "?"

        d = self.data
        for mi, m in enumerate(mds.MethodDef.rows, 1):
            if not m.Rva:
                continue
            o = self.pe.get_offset_from_rva(m.Rva)
            if d[o] & 3 == 2:
                code, size = o + 1, d[o] >> 2
            else:
                code, size = o + (struct.unpack_from("<H", d, o)[0] >> 12) * 4, struct.unpack_from("<I", d, o + 4)[0]
            p, end, ins = code, code + size, []
            while p < end:
                op = d[p]
                p += 1
                if op == 0xFE:
                    p += 1 + _OPERAND_FE.get(d[p], 0)
                    ins.append((0xFE, 0, 0))
                    continue
                if op == 0x45:  # switch
                    p += 4 + 4 * struct.unpack_from("<I", d, p)[0]
                    ins.append((op, 0, 0))
                    continue
                n = _OPERAND[op]
                ins.append((op, struct.unpack_from("<I", d, p)[0] if n == 4 else 0, p - 1))
                p += n
            for k, (op, tok, site) in enumerate(ins):
                if op == LDSTR and tok >> 24 == 0x70:
                    nxt = [target(t) for o2, t, _ in ins[k + 1:k + 6] if o2 in CALLS][:3]
                    yield site, tok & 0xFFFFFF, self.user_string(tok & 0xFFFFFF), \
                        f"{owner.get(mi, '?')}::{m.Name}", nxt

    def number_body(self, type_name: str, method: str) -> tuple[int, bytes, int, int]:
        """Locate `static string <method>(int n)` for rewriting as `prefix + n.ToString()`.

        Returns (file offset, method header, Int32.ToString token, String.Concat(string, string) token)."""
        import dnfile

        dn = dnfile.dnPE(data=bytes(self.data))
        mds = dn.net.mdtables

        def blob(v) -> bytes:
            return bytes(v.value) if hasattr(v, "value") else bytes(v.__data__)
        rows = [r.row for t in mds.TypeDef.rows if t.TypeName == type_name for r in t.MethodList or []
                if r.row.Name == method]
        if len(rows) != 1 or blob(rows[0].Signature) != bytes.fromhex("00010e08"):
            raise ValueError(f"{type_name}.{method}(int) -> string not found exactly once")

        def ref(owner: str, name: str, sig: str) -> int:
            hits = [0x0A000000 | i for i, r in enumerate(mds.MemberRef.rows, 1) if r.Name == name
                    and getattr(r.Class.row, "TypeName", "") == owner and blob(r.Signature) == bytes.fromhex(sig)]
            if not hits:
                raise ValueError(f"no MemberRef {owner}.{name}")
            return hits[0]
        o = self.pe.get_offset_from_rva(rows[0].Rva)
        flags = struct.unpack_from("<H", self.data, o)[0]
        if flags & 3 != 3 or flags & 0x8:  # fat header without exception sections
            raise ValueError(f"{method}: unexpected method header {flags:#x}")
        header = bytes(self.data[o:o + (flags >> 12) * 4])
        if struct.unpack_from("<I", header, 4)[0] < 18:
            raise ValueError(f"{method}: body too small to rewrite in place")
        return o, header, ref("Int32", "ToString", "20000e"), ref("String", "Concat", "00020e0e0e")

    def member_ref(self, owner: str, name: str, sig: str | None = None) -> int:
        """Token of the one MemberRef `owner::name` (e.g. a property setter of an engine type); `sig` (hex) picks
        one overload."""
        import dnfile

        mds = dnfile.dnPE(data=bytes(self.data)).net.mdtables

        def blob(v) -> bytes:
            return bytes(v.value) if hasattr(v, "value") else bytes(v.__data__)
        hits = [0x0A000000 | i for i, r in enumerate(mds.MemberRef.rows, 1)
                if r.Name == name and getattr(r.Class.row, "TypeName", "") == owner
                and (sig is None or blob(r.Signature) == bytes.fromhex(sig))]
        if len(hits) != 1:
            raise ValueError(f"MemberRef {owner}::{name}: {len(hits)} matches")
        return hits[0]

    def method_token(self, type_name: str, method: str) -> int:
        """MethodDef token of the one method `type_name::method`."""
        import dnfile

        mds = dnfile.dnPE(data=bytes(self.data)).net.mdtables
        rows = [r.row_index for t in mds.TypeDef.rows if t.TypeName == type_name for r in t.MethodList or []
                if r.row.Name == method]
        if len(rows) != 1:
            raise ValueError(f"{type_name}::{method}: {len(rows)} methods")
        return 0x06000000 | rows[0]

    def method_code(self, type_name: str, method: str) -> tuple[int, int]:
        """(file offset, size) of the IL code of the one method `type_name::method`."""
        import dnfile

        mds = dnfile.dnPE(data=bytes(self.data)).net.mdtables
        rows = [r.row for t in mds.TypeDef.rows if t.TypeName == type_name for r in t.MethodList or []
                if r.row.Name == method]
        if len(rows) != 1 or not rows[0].Rva:
            raise ValueError(f"{type_name}::{method}: {len(rows)} methods with a body")
        o = self.pe.get_offset_from_rva(rows[0].Rva)
        if self.data[o] & 3 == 2:  # tiny header
            return o + 1, self.data[o] >> 2
        return o + (struct.unpack_from("<H", self.data, o)[0] >> 12) * 4, struct.unpack_from("<I", self.data, o + 4)[0]

    def il_edits(self, type_name: str, method: str, edits: list[tuple[bytes, bytes]]) -> dict[int, bytes]:
        """Same-length byte replacements inside one method's IL; each old sequence must occur exactly once there."""
        code, size = self.method_code(type_name, method)
        body = bytes(self.data[code:code + size])
        out = {}
        for old, new in edits:
            if len(old) != len(new) or body.count(old) != 1:
                raise ValueError(f"{type_name}::{method}: IL {old.hex()} found {body.count(old)} times")
            out[code + body.index(old)] = new
        return out

    def patch(self, sites: dict[int, str], numbers: dict[tuple[str, str], str] | None = None,
              edits: dict[int, bytes] | None = None, bodies: dict[tuple[str, str], bytes] | None = None) -> bytes:
        """Return the assembly with each ldstr site (file offset of its opcode) loading the given string.

        `numbers` maps (type, method) of a `static string M(int n)` to a prefix: its body becomes
        `return prefix + n.ToString();` in place (only the header's code size changes, no offset moves).
        `edits` holds same-length byte edits by file offset (from il_edits).
        `bodies` maps (type, method) to new IL code (no locals, no exception clauses, under 64 bytes, max stack 8):
        it is written with a tiny header next to the metadata copy and the method's RVA points at it."""
        import dnfile

        bodies = bodies or {}
        mds = dnfile.dnPE(data=bytes(self.data)).net.mdtables
        last = self.pe.sections[-1]
        base = last.VirtualAddress + last.SizeOfRawData  # where _add_section starts writing
        code_blob = bytearray()
        for (type_name, method), il in bodies.items():
            if len(il) >= 64:
                raise ValueError(f"{type_name}::{method}: {len(il)} bytes of IL do not fit a tiny header")
            row = self.method_token(type_name, method) & 0xFFFFFF
            struct.pack_into("<I", self.data, mds.MethodDef.file_offset + (row - 1) * mds.MethodDef.row_size,
                             base + len(code_blob))
            code_blob += bytes([len(il) << 2 | 2]) + il
        code_blob += b"\0" * (-len(code_blob) % 4)
        for site in sites:
            if self.data[site] != LDSTR or self.data[site + 4] != 0x70:
                raise ValueError(f"no ldstr at file offset {site:#x}")
        numbers = numbers or {}
        bodies = {key: self.number_body(*key) for key in numbers}
        heap = bytearray(self.us)
        new_off: dict[str, int] = {}
        for text in sorted(set(sites.values()) | {p for p in numbers.values() if p}):
            raw = text.encode("utf-16-le")
            flag = 1 if any(ord(c) > 0xFF or 0x01 <= ord(c) <= 0x08 or 0x0E <= ord(c) <= 0x1F
                            or ord(c) in (0x27, 0x2D, 0x7F) for c in text) else 0  # ECMA-335 II.24.2.4
            new_off[text] = len(heap)
            heap += _blob_prefix(len(raw) + 1) + raw + bytes([flag])
        if len(heap) >= 1 << 24:
            raise ValueError("#US heap would exceed 16 MiB")
        heap += b"\0" * (-len(heap) % 4)

        md = bytearray(self.data[self.md_off:self.md_off + self.md_size])
        md += b"\0" * (-len(md) % 4)
        us_hdr = self.streams["#US"][0] - self.md_off
        struct.pack_into("<II", md, us_hdr, len(md), len(heap))
        md += heap

        out = bytearray(self.data)
        for site, text in sites.items():
            struct.pack_into("<I", out, site + 1, 0x70000000 | new_off[text])
        for key, prefix in numbers.items():
            o, header, tostring, concat = bodies[key]
            il = bytes([0x0F, 0x00, 0x28]) + struct.pack("<I", tostring)  # ldarga.s 0; call Int32::ToString()
            if prefix:  # ldstr prefix; (swap via concat order) -> String.Concat(prefix, digits)
                il = bytes([0x72]) + struct.pack("<I", 0x70000000 | new_off[prefix]) + il \
                    + bytes([0x28]) + struct.pack("<I", concat)
            il += bytes([0x2A])  # ret
            head = bytearray(header)
            struct.pack_into("<I", head, 4, len(il))
            out[o:o + len(head) + len(il)] = head + il
        for off, data in (edits or {}).items():
            out[off:off + len(data)] = data
        return bytes(self._add_section(out, bytes(md), bytes(code_blob)))

    def _add_section(self, out: bytearray, md: bytes, code: bytes = b"") -> bytearray:
        """Append method bodies and the metadata copy to the end of the last section (grown in place) and point the
        CLI header at the metadata."""
        pe, opt = self.pe, self.pe.OPTIONAL_HEADER
        falign, salign = opt.FileAlignment, opt.SectionAlignment
        last = pe.sections[-1]
        if last.PointerToRawData + last.SizeOfRawData != len(out):
            raise ValueError("data after the last section; refusing to grow it")
        start = last.SizeOfRawData  # bodies, then metadata, go right after the section's current raw data
        raw_size = (start + len(code) + len(md) + falign - 1) // falign * falign
        out += code + md + b"\0" * (raw_size - start - len(code) - len(md))
        hdr = last.get_file_offset()
        virt = start + len(code) + len(md)
        struct.pack_into("<I", out, hdr + 8, virt)        # VirtualSize
        struct.pack_into("<I", out, hdr + 16, raw_size)   # SizeOfRawData
        chars = struct.unpack_from("<I", out, hdr + 36)[0]
        struct.pack_into("<I", out, hdr + 36, chars | 0x40000040)  # initialized data, readable
        struct.pack_into("<I", out, opt.get_file_offset() + 56,
                         (last.VirtualAddress + virt + salign - 1) // salign * salign)  # SizeOfImage
        struct.pack_into("<II", out, self.cli_off + 8, last.VirtualAddress + start + len(code), len(md))
        return out

def main() -> int:
    if len(sys.argv) != 4 or sys.argv[1] != "list":
        print(__doc__)
        return 2
    asm = Assembly(open(sys.argv[2], "rb").read())
    rows = [{"site": s, "us": u, "text": t, "method": m, "next": n} for s, u, t, m, n in asm.ldstr_sites()
            if CJK.search(t)]
    json.dump(rows, open(sys.argv[3], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(f"{len(rows)} ldstr sites with CJK, {len({r['text'] for r in rows})} distinct literals")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
