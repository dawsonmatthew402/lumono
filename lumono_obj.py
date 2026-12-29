#!/usr/bin/env python3
"""Pure-Python COFF AMD64 object writer/parser (L1) and toy internal linker (L2).

Implements the §10.6.1 toy object ABI in stdlib Python (`struct`) with no external
linker dependency. This module is not wired into `lumoc` codegen; default compiler
behavior and executables are unaffected.
"""
import struct
from dataclasses import dataclass, field

COFF_MACHINE_AMD64 = 0x8664
SCN_CODE = 0x60000020
SCN_DATA = 0xC0000040
SCN_RDATA = 0x40000040

SYM_EXTERNAL = 2
SYM_STATIC = 3

REL_AMD64_ADDR64 = 1
REL_AMD64_REL32 = 4

_SECTION_ORDER = [".text", ".rdata", ".data$gcroots", ".data$gcstr", ".data", ".rdata$gcrtptr"]


@dataclass
class CoffReloc:
    virtual_address: int
    symbol_index: int
    reloc_type: int


@dataclass
class CoffSymbol:
    name: str
    value: int
    section_number: int
    storage_class: int
    symbol_type: int = 0


@dataclass
class CoffSection:
    name: str
    characteristics: int
    data: bytes
    relocations: list = field(default_factory=list)


def _align(v, a):
    return (v + a - 1) // a * a


def _reloc_min_size(reloc_type):
    if reloc_type == REL_AMD64_REL32:
        return 4
    if reloc_type == REL_AMD64_ADDR64:
        return 8
    return 1


def _validate_reloc_fields(sections, nsym):
    for sec in sections:
        raw_len = len(sec.data)
        if len(sec.relocations) > 0xFFFF:
            raise ValueError("too many relocations for one section in toy COFF format")
        for r in sec.relocations:
            if not isinstance(r.virtual_address, int) or not isinstance(r.symbol_index, int) or not isinstance(r.reloc_type, int):
                raise ValueError("relocation fields must be integers")
            if r.virtual_address < 0 or r.virtual_address + _reloc_min_size(r.reloc_type) > raw_len:
                raise ValueError(f"relocation offset out of range for section {sec.name}")
            if r.symbol_index < 0 or r.symbol_index >= nsym:
                raise ValueError("relocation symbol index out of range")
            if r.reloc_type < 0 or r.reloc_type > 0xFFFF:
                raise ValueError("relocation type out of uint16 range")


def write_coff(sections, symbols, machine=COFF_MACHINE_AMD64):
    """Serialize sections and symbols into canonical deterministic COFF bytes."""
    if not (0 <= machine <= 0xFFFF):
        raise ValueError("machine must fit uint16")
    nsec = len(sections)
    nsym = len(symbols)
    if nsec > 0xFFFF or nsym > 0xFFFFFFFF:
        raise ValueError("section/symbol count out of range")

    _validate_reloc_fields(sections, nsym)

    for s in symbols:
        if s.section_number < -1 or s.section_number > nsec:
            raise ValueError(f"symbol section_number out of range for {s.name}")

    # Build string table: long section names first (in order), then long symbol names.
    str_entries = bytearray(b"\x00\x00\x00\x00")
    str_offsets = {}

    def str_off(text):
        if text in str_offsets:
            return str_offsets[text]
        off = len(str_entries)
        b = text.encode("utf-8")
        if b"\x00" in b:
            raise ValueError("NUL byte in name")
        str_entries.extend(b)
        str_entries.append(0)
        str_offsets[text] = off
        return off

    sec_name_fields = []
    for sec in sections:
        nb = sec.name.encode("utf-8")
        if len(nb) <= 8 and len(nb) > 0:
            sec_name_fields.append(nb.ljust(8, b"\x00"))
        else:
            off = str_off(sec.name)
            ref = ("/" + str(off)).encode("ascii")
            if len(ref) > 8:
                raise ValueError("section string-table offset reference exceeds 8 bytes")
            sec_name_fields.append(ref.ljust(8, b"\x00"))

    sym_name_fields = []
    for s in symbols:
        nb = s.name.encode("utf-8")
        if len(nb) <= 8 and len(nb) > 0:
            sym_name_fields.append(nb.ljust(8, b"\x00"))
        else:
            off = str_off(s.name)
            sym_name_fields.append(struct.pack("<II", 0, off))

    struct.pack_into("<I", str_entries, 0, len(str_entries))
    strtab = bytes(str_entries)

    sec_hdr_end = 20 + 40 * nsec
    raw_ptr = _align(sec_hdr_end, 16)
    raw_offsets = []
    pos = raw_ptr
    for sec in sections:
        raw_offsets.append(pos)
        pos = _align(pos + len(sec.data), 16)

    rel_ptrs = []
    rel_pos = _align(pos, 4)
    for sec in sections:
        if sec.relocations:
            rel_ptrs.append(rel_pos)
            rel_pos += 10 * len(sec.relocations)
        else:
            rel_ptrs.append(0)
    sym_ptr = _align(rel_pos, 4)
    str_ptr = sym_ptr + 18 * nsym

    out = bytearray()
    out.extend(struct.pack("<HHIIIHH", machine, nsec, 0, sym_ptr, nsym, 0, 0))
    for sec, name_f, rp, rr in zip(sections, sec_name_fields, raw_offsets, rel_ptrs):
        out.extend(struct.pack(
            "<8sIIIIIIHHI", name_f, 0, 0, len(sec.data), rp, rr, 0,
            len(sec.relocations), 0, sec.characteristics & 0xFFFFFFFF,
        ))
    if len(out) < raw_ptr:
        out.extend(b"\x00" * (raw_ptr - len(out)))
    for sec, rp in zip(sections, raw_offsets):
        if len(out) < rp:
            out.extend(b"\x00" * (rp - len(out)))
        out.extend(sec.data)
    for sec, rr in zip(sections, rel_ptrs):
        if sec.relocations:
            if len(out) < rr:
                out.extend(b"\x00" * (rr - len(out)))
            for r in sec.relocations:
                out.extend(struct.pack("<IIH", r.virtual_address, r.symbol_index, r.reloc_type))
    if len(out) < sym_ptr:
        out.extend(b"\x00" * (sym_ptr - len(out)))
    for s, nf in zip(symbols, sym_name_fields):
        if not (0 <= s.value <= 0xFFFFFFFF):
            raise ValueError("symbol value must be uint32")
        if s.symbol_type != 0:
            raise ValueError("toy writer expects symbol_type 0")
        out.extend(struct.pack("<8sIhhBB", nf, s.value, s.section_number, 0, s.storage_class & 0xFF, 0))
    out.extend(strtab)
    return bytes(out)


def parse_coff(data):
    """Strictly parse COFF bytes written by this toy format; raises ValueError on malformed input."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("COFF data must be bytes")
    b = bytes(data)
    if len(b) < 20:
        raise ValueError("truncated COFF file header")
    machine, nsec, _tstamp, ptr_sym, nsym, sz_opt, _chars = struct.unpack_from("<HHIIIHH", b, 0)
    if sz_opt != 0:
        raise ValueError("optional header not supported in toy COFF objects")
    if len(b) < 20 + 40 * nsec:
        raise ValueError("truncated COFF section headers")

    raw_sections = []
    for i in range(nsec):
        off = 20 + 40 * i
        fields = struct.unpack_from("<8sIIIIIIHHI", b, off)
        name_f, _vsize, _vaddr, size_raw, ptr_raw, ptr_rel, ptr_lno, nrel, nlno, chars = fields
        if nlno != 0 or ptr_lno != 0:
            raise ValueError("line number tables not supported in toy COFF")
        if size_raw > 0:
            if ptr_raw == 0 or ptr_raw + size_raw > len(b):
                raise ValueError("section raw data out of file bounds")
            raw_bytes = b[ptr_raw:ptr_raw + size_raw]
        else:
            raw_bytes = b""
        if nrel > 0:
            if ptr_rel == 0 or ptr_rel + 10 * nrel > len(b):
                raise ValueError("section relocations out of file bounds")
        raw_sections.append((name_f, chars, size_raw, raw_bytes, ptr_rel, nrel))

    if ptr_sym == 0 and nsym == 0:
        max_end = 20 + 40 * nsec
        for i in range(nsec):
            _n, _c, sr, _rb, pr, nr = raw_sections[i]
            praw = struct.unpack_from("<I", b, 20 + 40 * i + 20)[0]
            if sr:
                max_end = max(max_end, praw + sr)
            if nr:
                max_end = max(max_end, pr + 10 * nr)
        st_off = _align(max_end, 4)
    else:
        st_off = ptr_sym + 18 * nsym

    if ptr_sym + 18 * nsym > len(b) or (nsym > 0 and ptr_sym == 0):
        raise ValueError("symbol table out of file bounds")
    if st_off + 4 > len(b):
        raise ValueError("missing string table length")
    st_len = struct.unpack_from("<I", b, st_off)[0]
    if st_len < 4 or st_off + st_len > len(b):
        raise ValueError("invalid string table length")
    str_bytes = b[st_off:st_off + st_len]

    def read_long_str(offset):
        if offset < 4 or offset >= st_len:
            raise ValueError("string table offset out of range")
        try:
            end = str_bytes.index(b"\x00", offset)
        except ValueError as exc:
            raise ValueError("unterminated string table entry") from exc
        try:
            return str_bytes[offset:end].decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("invalid UTF-8 in string table") from exc

    sections = []
    for name_f, chars, size_raw, raw_bytes, ptr_rel, nrel in raw_sections:
        if name_f.startswith(b"/"):
            suffix = name_f[1:].split(b"\x00", 1)[0]
            if not suffix.isdigit():
                raise ValueError("invalid /offset section name reference")
            sname = read_long_str(int(suffix.decode("ascii")))
        else:
            sname = name_f.split(b"\x00", 1)[0].decode("utf-8")
            if not sname:
                raise ValueError("empty section name")
        rels = []
        for j in range(nrel):
            va, sym_idx, rtype = struct.unpack_from("<IIH", b, ptr_rel + 10 * j)
            rels.append(CoffReloc(va, sym_idx, rtype))
        sections.append(CoffSection(sname, chars, raw_bytes, rels))

    symbols = []
    for i in range(nsym):
        nf, val, sec_num, stype, sclass, naux = struct.unpack_from("<8sIhhBB", b, ptr_sym + 18 * i)
        if naux != 0:
            raise ValueError("auxiliary symbol records are not supported in toy format")
        if nf[:4] == b"\x00\x00\x00\x00":
            str_off = struct.unpack("<I", nf[4:])[0]
            sname = read_long_str(str_off)
        else:
            sname = nf.split(b"\x00", 1)[0].decode("utf-8")
        if sec_num < -1 or sec_num > nsec:
            raise ValueError("symbol section number out of range")
        if stype != 0:
            raise ValueError("toy symbol Type must be 0")
        symbols.append(CoffSymbol(sname, val, sec_num, sclass, stype))

    _validate_reloc_fields(sections, nsym)
    return sections, symbols


def compute_rel32(s_rva, p_rva, addend=0):
    """Compute int32 PC-relative displacement for field at P whose 4 bytes follow P..P+3."""
    rel = (s_rva + addend) - (p_rva + 4)
    if rel < -2147483648 or rel > 2147483647:
        raise ValueError(f"rel32 overflow: S={s_rva} P={p_rva} A={addend} rel={rel}")
    return rel


def _section_sort_key(item):
    _oi, _si, sec = item
    if sec.name in _SECTION_ORDER:
        return (0, _SECTION_ORDER.index(sec.name), _oi, _si)
    return (1, sec.name, _oi, _si)


def link_coff(objects, image_base_rva=0x1000, addr64_base=0):
    """Link toy COFF object byte strings into one flat image with relocated sections.

    `image_base_rva` is the RVA of the start of the returned `image` byte string.
    Symbol RVAs and ADDR64 values in the returned image are RVAs in the same address
    space (add the load base address to turn them into runtime pointers).
    """
    if not objects:
        raise ValueError("link_coff needs at least one object")
    if image_base_rva < 0:
        raise ValueError("image_base_rva must be non-negative")
    parsed = [parse_coff(obj) for obj in objects]

    ext_defs = {}
    for oi, (_secs, syms) in enumerate(parsed):
        for s in syms:
            if s.storage_class == SYM_EXTERNAL and s.section_number > 0:
                if s.name in ext_defs:
                    raise ValueError(f"duplicate symbol: {s.name}")
                ext_defs[s.name] = (oi, s.section_number - 1, s.value)

    items = []
    for oi, (secs, _syms) in enumerate(parsed):
        for si, sec in enumerate(secs):
            items.append((oi, si, sec))
    items.sort(key=_section_sort_key)

    sec_rva = {}
    layout = []
    cur = image_base_rva
    for oi, si, sec in items:
        align = 16 if sec.name == ".text" else 8
        cur = _align(cur, align)
        sec_rva[(oi, si)] = cur
        layout.append({"object": oi, "section_index": si, "name": sec.name, "rva": cur})
        cur += len(sec.data)
    total_size = cur - image_base_rva
    image = bytearray(total_size)
    sym_rvas = {}

    for oi, (secs, syms) in enumerate(parsed):
        for s in syms:
            if s.section_number > 0:
                if s.value > len(secs[s.section_number - 1].data):
                    raise ValueError(f"symbol value outside section: {s.name}")
                if s.storage_class == SYM_EXTERNAL and s.name not in sym_rvas:
                    sym_rvas[s.name] = sec_rva[(oi, s.section_number - 1)] + s.value

    def symbol_rva(oi, sym_idx):
        s = parsed[oi][1][sym_idx]
        if s.section_number > 0:
            return sec_rva[(oi, s.section_number - 1)] + s.value
        if s.section_number == 0:
            if s.name not in ext_defs:
                raise ValueError(f"undefined symbol: {s.name}")
            doi, dsi, dval = ext_defs[s.name]
            return sec_rva[(doi, dsi)] + dval
        raise ValueError(f"unsupported absolute/debug symbol in linker: {s.name}")

    for item in items:
        oi, si, sec = item
        base = sec_rva[(oi, si)]
        buf = bytearray(sec.data)
        for r in sec.relocations:
            s = symbol_rva(oi, r.symbol_index)
            if r.reloc_type == REL_AMD64_REL32:
                addend = struct.unpack_from("<i", buf, r.virtual_address)[0]
                rel = compute_rel32(s, base + r.virtual_address, addend)
                struct.pack_into("<i", buf, r.virtual_address, rel)
            elif r.reloc_type == REL_AMD64_ADDR64:
                addend = struct.unpack_from("<q", buf, r.virtual_address)[0]
                val = s + addend + addr64_base
                if val < 0 or val > 0xFFFFFFFFFFFFFFFF:
                    raise ValueError("addr64 target out of range")
                struct.pack_into("<q", buf, r.virtual_address, val)
            else:
                raise ValueError(f"unsupported linker relocation type: {r.reloc_type}")
        off = base - image_base_rva
        image[off:off + len(buf)] = buf

    return {
        "rva_base": image_base_rva,
        "size": len(image),
        "image": bytes(image),
        "symbols": sym_rvas,
        "sections": layout,
    }


_PE_OPT_FMT = "<HBBIIIIIQ" + "II" + "HHHHHH" + "IIII" + "HH" + "QQQQ" + "II" + "I" * 32
assert struct.calcsize(_PE_OPT_FMT) == 240


def build_pe64_executable(objects, entry_symbol="entry", image_base=0x140000000):
    """Link toy COFF objects into a standalone non-ASLR Windows x64 PE32+ executable.

    The entry point calls `entry_symbol` and passes its int32 return value to
    `kernel32.dll!ExitProcess` via an import table. No external linker required.
    `ADDR64` relocations are resolved against the fixed preferred `image_base`
    (base relocations are intentionally disabled; `DllCharacteristics` has no
    DYNAMIC_BASE flag). Raises `ValueError` on invalid inputs or missing/duplicate
    entry symbols.
    """
    if not objects:
        raise ValueError("build_pe64_executable needs at least one object")
    if not isinstance(image_base, int) or image_base <= 0 or image_base % 0x10000 != 0:
        raise ValueError("image_base must be a positive multiple of 64 KiB")

    text_code_rva = 0x1000
    data_rva = 0x2000
    linked = link_coff(objects, image_base_rva=text_code_rva, addr64_base=image_base)
    if entry_symbol not in linked["symbols"]:
        raise ValueError(f"entry symbol not found in linked objects: {entry_symbol}")
    entry_rva = linked["symbols"][entry_symbol]
    text_payload = linked["image"]

    idata = bytearray(b"\x00" * 40)
    while len(idata) % 8 != 0:
        idata.append(0)
    off_ilt = len(idata)
    idata.extend(b"\x00" * 16)
    off_iat = len(idata)
    idata.extend(b"\x00" * 16)
    while len(idata) % 2 != 0:
        idata.append(0)
    off_hn = len(idata)
    idata.extend(struct.pack("<H", 0) + b"ExitProcess\x00")
    off_dll = len(idata)
    idata.extend(b"kernel32.dll\x00")

    struct.pack_into("<Q", idata, off_ilt, data_rva + off_hn)
    struct.pack_into("<Q", idata, off_iat, data_rva + off_hn)
    struct.pack_into("<IIIII", idata, 0, data_rva + off_ilt, 0, 0, data_rva + off_dll, data_rva + off_iat)

    wrapper_off = _align(len(text_payload), 16)
    wrapper_rva = text_code_rva + wrapper_off
    iat_rva = data_rva + off_iat
    rel_call = compute_rel32(entry_rva, wrapper_rva + 5)
    disp_iat = compute_rel32(iat_rva, wrapper_rva + 13)
    wrapper = (
        bytes.fromhex("48 83 EC 38")
        + b"\xe8" + struct.pack("<i", rel_call)
        + b"\x89\xc1"
        + b"\xff\x15" + struct.pack("<i", disp_iat)
        + bytes.fromhex("48 83 C4 38 C3")
    )

    text_bytes = bytearray(text_payload)
    if len(text_bytes) < wrapper_off:
        text_bytes.extend(b"\x90" * (wrapper_off - len(text_bytes)))
    text_bytes.extend(wrapper)

    e_lfanew = 0x80
    file_align = 0x200
    sec_align = 0x1000
    hdr_end = e_lfanew + 4 + 20 + 240 + 2 * 40
    size_headers = _align(hdr_end, file_align)

    raw_text_size = _align(len(text_bytes), file_align)
    raw_idata_size = _align(len(idata), file_align)
    ptr_text_raw = size_headers
    ptr_idata_raw = ptr_text_raw + raw_text_size
    size_image = _align(data_rva + len(idata), sec_align)

    file_header = struct.pack("<HHIIIHH", 0x8664, 2, 0, 0, 0, 240, 0x0022)
    dd = [0] * 32
    dd[2] = data_rva
    dd[3] = 40

    opt_header = struct.pack(
        _PE_OPT_FMT,
        0x20B, 14, 0,
        raw_text_size, raw_idata_size, 0,
        wrapper_rva, text_code_rva,
        image_base,
        sec_align, file_align,
        6, 0, 0, 0, 6, 0,
        0, size_image, size_headers, 0,
        3, 0,
        0x100000, 0x1000, 0x100000, 0x1000,
        0, 16,
        *dd,
    )

    def sec_hdr(name, vsize, va, rawsize, rawptr, chars):
        nb = name.encode("ascii").ljust(8, b"\x00")
        return struct.pack("<8sIIIIIIHHI", nb, vsize, va, rawsize, rawptr, 0, 0, 0, 0, chars)

    sec1 = sec_hdr(".text", len(text_bytes), text_code_rva, raw_text_size, ptr_text_raw, 0x60000020)
    sec2 = sec_hdr(".idata", len(idata), data_rva, raw_idata_size, ptr_idata_raw, 0xC0000040)

    out = bytearray(size_headers)
    out[0:2] = b"MZ"
    struct.pack_into("<I", out, 0x3C, e_lfanew)
    out[e_lfanew:e_lfanew + 4] = b"PE\x00\x00"
    out[e_lfanew + 4:e_lfanew + 24] = file_header
    out[e_lfanew + 24:e_lfanew + 24 + 240] = opt_header
    out[e_lfanew + 24 + 240:e_lfanew + 24 + 240 + 40] = sec1
    out[e_lfanew + 24 + 240 + 40:e_lfanew + 24 + 240 + 80] = sec2

    while len(out) < ptr_text_raw:
        out.append(0)
    out.extend(text_bytes)
    while len(out) < ptr_idata_raw:
        out.append(0)
    out.extend(idata)
    while len(out) % file_align != 0:
        out.append(0)
    return bytes(out)
