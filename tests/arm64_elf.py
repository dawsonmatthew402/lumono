"""Validate a Lumono-generated AArch64 ELF64 shared object and emulate its JNI exports.

This is an instruction-level subset emulator for the instructions emitted by the
Lumono arm64 backend (integer/bool/control-flow/functions). It is NOT an Android
runtime test: it verifies ELF structure, dynamic symbol tables, JNI stub calling
convention and the arithmetic/control-flow semantics of generated AArch64 code.
"""
import struct
import sys
from pathlib import Path

MASK64 = (1 << 64) - 1
SENTINEL = 0x30000000
STACK_BASE = 0x10000000
STACK_SIZE = 0x40000


def s64(v):
    v &= MASK64
    return v - (1 << 64) if v & (1 << 63) else v


def sx(v, bits):
    if v & (1 << (bits - 1)):
        return v - (1 << bits)
    return v


class Elf:
    def __init__(self, path, machine=183):
        self.data = Path(path).read_bytes()
        d = self.data
        if d[:4] != b"\x7fELF":
            raise ValueError("not ELF")
        if d[4] != 2 or d[5] != 1:
            raise ValueError("expected ELF64 little-endian")
        self.e_type = struct.unpack_from("<H", d, 16)[0]
        self.e_machine = struct.unpack_from("<H", d, 18)[0]
        e_phoff = struct.unpack_from("<Q", d, 32)[0]
        e_phentsize = struct.unpack_from("<H", d, 54)[0]
        e_phnum = struct.unpack_from("<H", d, 56)[0]
        if self.e_type != 3:
            raise ValueError("expected ET_DYN (shared object)")
        if self.e_machine != machine:
            raise ValueError(f"expected e_machine={machine}")
        self.phdrs = []
        for i in range(e_phnum):
            off = e_phoff + i * e_phentsize
            p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<IIQQQQQQ", d, off)
            self.phdrs.append(dict(type=p_type, flags=p_flags, offset=p_offset, vaddr=p_vaddr,
                                   paddr=p_paddr, filesz=p_filesz, memsz=p_memsz, align=p_align))
        self.loads = [p for p in self.phdrs if p["type"] == 1]
        self.dynamic = [p for p in self.phdrs if p["type"] == 2]
        if not self.loads or not self.dynamic:
            raise ValueError("missing PT_LOAD or PT_DYNAMIC")
        dynph = self.dynamic[0]
        self.dyn = {}
        for i in range(dynph["filesz"] // 16):
            tag, val = struct.unpack_from("<qQ", d, dynph["offset"] + i * 16)
            if tag == 0:
                break
            self.dyn.setdefault(tag, []).append(val)
        self.hash_addr = self.dyn.get(4, [None])[0]
        self.strtab = self.dyn.get(5, [None])[0]
        self.symtab = self.dyn.get(6, [None])[0]
        self.strsz = self.dyn.get(10, [None])[0]
        self.syment = self.dyn.get(11, [None])[0]
        if self.hash_addr is None or self.strtab is None or self.symtab is None:
            raise ValueError("missing DT_HASH/DT_STRTAB/DT_SYMTAB")
        if self.syment != 24:
            raise ValueError("DT_SYMENT must be 24")
        nbucket, nchain = struct.unpack_from("<II", d, self.v2o(self.hash_addr))
        self.nbucket, self.nchain = nbucket, nchain
        self.syms = []
        for i in range(nchain):
            off = self.v2o(self.symtab) + i * 24
            st_name, st_info, st_other, st_shndx, st_value, st_size = struct.unpack_from("<IBBHQQ", d, off)
            name = self.cstr(self.strtab + st_name) if st_name else ""
            self.syms.append(dict(name=name, info=st_info, bind=st_info >> 4, type=st_info & 0xf,
                                  shndx=st_shndx, value=st_value, size=st_size))
        self.exports = {s["name"]: s for s in self.syms[1:] if s["bind"] == 1}

    def v2o(self, addr):
        for p in self.loads:
            if p["vaddr"] <= addr < p["vaddr"] + p["filesz"]:
                return p["offset"] + (addr - p["vaddr"])
        raise ValueError(f"address {addr:#x} not in PT_LOAD")

    def cstr(self, addr):
        o = self.v2o(addr)
        e = self.data.index(b"\0", o)
        return self.data[o:e].decode("utf-8")

    def read_u32(self, addr):
        return struct.unpack_from("<I", self.data, self.v2o(addr))[0]


def cond_ok(code, n, z, v, c):
    if code == 0: return z
    if code == 1: return not z
    if code == 2: return c
    if code == 3: return not c
    if code == 4: return n
    if code == 5: return not n
    if code == 6: return v
    if code == 7: return not v
    if code == 8: return c and not z
    if code == 9: return (not c) or z
    if code == 10: return n == v
    if code == 11: return n != v
    if code == 12: return (not z) and (n == v)
    if code == 13: return z or (n != v)
    if code == 14: return True
    return False


class Emu:
    def __init__(self, elf):
        self.elf = elf
        self.x = [0] * 31
        self.sp = STACK_BASE + STACK_SIZE - 0x100
        self.stack = bytearray(STACK_SIZE)
        self.n = 0
        self.z = 0
        self.v = 0
        self.c = 0
        self.pc = 0

    def rd(self, r):
        return 0 if r == 31 else self.x[r]

    def wr(self, r, v):
        if r != 31:
            self.x[r] = v & MASK64

    def mem_rd64(self, addr):
        if STACK_BASE <= addr <= STACK_BASE + STACK_SIZE - 8:
            return struct.unpack_from("<Q", self.stack, addr - STACK_BASE)[0]
        raise ValueError(f"read outside stack: {addr:#x}")

    def mem_wr64(self, addr, val):
        if STACK_BASE <= addr <= STACK_BASE + STACK_SIZE - 8:
            struct.pack_into("<Q", self.stack, addr - STACK_BASE, val & MASK64)
        else:
            raise ValueError(f"write outside stack: {addr:#x}")

    def set_flags_sub(self, a, b):
        a &= MASK64
        b &= MASK64
        res = (a - b) & MASK64
        self.z = 1 if res == 0 else 0
        self.n = (res >> 63) & 1
        self.c = 1 if a >= b else 0
        self.v = 1 if (((a ^ b) & (a ^ res)) >> 63) & 1 else 0

    def fetch(self, addr):
        return self.elf.read_u32(addr)

    def step(self):
        pc = self.pc
        w = self.fetch(pc)
        nxt = pc + 4
        if w == 0xD65F03C0:
            self.pc = self.rd(30)
            return
        if (w & 0xFFC00000) == 0xA9800000:  # STP pre-index
            imm7 = sx((w >> 15) & 0x7F, 7) * 8
            rt2 = (w >> 10) & 31
            rn = (w >> 5) & 31
            rt = w & 31
            base = self.sp if rn == 31 else self.rd(rn)
            addr = (base + imm7) & MASK64
            self.mem_wr64(addr, self.rd(rt))
            self.mem_wr64(addr + 8, self.rd(rt2))
            if rn == 31:
                self.sp = addr
            else:
                self.wr(rn, addr)
            self.pc = nxt
            return
        if (w & 0xFFC00000) == 0xA8C00000:  # LDP post-index
            imm7 = sx((w >> 15) & 0x7F, 7) * 8
            rt2 = (w >> 10) & 31
            rn = (w >> 5) & 31
            rt = w & 31
            base = self.sp if rn == 31 else self.rd(rn)
            self.wr(rt, self.mem_rd64(base))
            self.wr(rt2, self.mem_rd64(base + 8))
            if rn == 31:
                self.sp = (base + imm7) & MASK64
            else:
                self.wr(rn, base + imm7)
            self.pc = nxt
            return
        if (w & 0xFF800000) == 0xD2800000:  # MOVZ
            rd = w & 31
            imm16 = (w >> 5) & 0xFFFF
            hw = (w >> 21) & 3
            self.wr(rd, imm16 << (hw * 16))
            self.pc = nxt
            return
        if (w & 0xFF800000) == 0xF2800000:  # MOVK
            rd = w & 31
            imm16 = (w >> 5) & 0xFFFF
            hw = (w >> 21) & 3
            shift = hw * 16
            old = self.rd(rd)
            self.wr(rd, (old & ~(0xFFFF << shift)) | (imm16 << shift))
            self.pc = nxt
            return
        if (w & 0xFF800000) == 0x91000000 or (w & 0xFF800000) == 0xD1000000:  # ADD/SUB imm
            is_sub = (w & 0xFF800000) == 0xD1000000
            imm = (w >> 10) & 0xFFF
            rn = (w >> 5) & 31
            rd = w & 31
            a = self.sp if rn == 31 else self.rd(rn)
            r = (a - imm) if is_sub else (a + imm)
            r &= MASK64
            if rd == 31:
                self.sp = r
            else:
                self.wr(rd, r)
            self.pc = nxt
            return
        top = w & 0xFF000000
        if top in (0x8B000000, 0xCB000000) and (w & 0x00C0FC00) == 0:
            # ADD/SUB shifted register, shift=0 imm6=0
            rm = (w >> 16) & 31
            rn = (w >> 5) & 31
            rd = w & 31
            a, b = self.rd(rn), self.rd(rm)
            self.wr(rd, (a - b) if top == 0xCB000000 else (a + b))
            self.pc = nxt
            return
        if (w & 0xFFE0FC00) == 0x9AC00C00:  # SDIV
            rm = (w >> 16) & 31
            rn = (w >> 5) & 31
            rd = w & 31
            a, b = s64(self.rd(rn)), s64(self.rd(rm))
            if b == 0:
                raise ZeroDivisionError("arm64 sdiv by zero")
            q = abs(a) // abs(b)
            if (a < 0) != (b < 0):
                q = -q
            self.wr(rd, q)
            self.pc = nxt
            return
        if (w & 0xFFE0FC00) in (0x9AC02000, 0x9AC02400, 0x9AC02800):  # LSLV/LSRV/ASRV
            base = w & 0xFFE0FC00
            rm = (w >> 16) & 31
            rn = (w >> 5) & 31
            rd = w & 31
            a = self.rd(rn)
            b = self.rd(rm) & 63
            if base == 0x9AC02000:
                r = (a << b) & MASK64
            elif base == 0x9AC02400:
                r = a >> b
            else:
                r = (s64(a) >> b) & MASK64
            self.wr(rd, r)
            self.pc = nxt
            return
        if (w & 0xFFE08000) in (0x9B000000, 0x9B008000):  # MADD/MSUB
            is_sub = (w & 0xFFE08000) == 0x9B008000
            rm = (w >> 16) & 31
            ra = (w >> 10) & 31
            rn = (w >> 5) & 31
            rd = w & 31
            prod = (self.rd(rn) * self.rd(rm)) & MASK64
            if is_sub:
                r = (self.rd(ra) - prod) & MASK64
            else:
                r = (self.rd(ra) + prod) & MASK64
            self.wr(rd, r)
            self.pc = nxt
            return
        if top == 0x8A000000 or top == 0xCA000000 or top == 0xAA000000:  # AND/EOR/ORR/ORN
            rm = (w >> 16) & 31
            rn = (w >> 5) & 31
            rd = w & 31
            a, b = self.rd(rn), self.rd(rm)
            if top == 0x8A000000:
                r = a & b
            elif top == 0xCA000000:
                r = a ^ b
            elif w & 0x00200000:
                r = a | ((~b) & MASK64)
            else:
                r = a | b
            self.wr(rd, r)
            self.pc = nxt
            return
        if top == 0xEB000000:  # SUBS shifted register (CMP)
            rm = (w >> 16) & 31
            rn = (w >> 5) & 31
            rd = w & 31
            self.set_flags_sub(self.rd(rn), self.rd(rm))
            if rd != 31:
                res = (self.rd(rn) - self.rd(rm)) & MASK64
                self.wr(rd, res)
            self.pc = nxt
            return
        if (w & 0xFF800000) == 0xF1000000:  # SUBS immediate
            imm = (w >> 10) & 0xFFF
            rn = (w >> 5) & 31
            rd = w & 31
            a = self.rd(rn)
            self.set_flags_sub(a, imm)
            if rd != 31:
                self.wr(rd, (a - imm) & MASK64)
            self.pc = nxt
            return
        if (w & 0xFFFF0FE0) == 0x9A9F07E0:  # CSET/CSINC xzr,xzr
            cond = (w >> 12) & 15
            rd = w & 31
            # CSINC: Rd = cond ? Rn : Rm+1, with Rn=Rm=XZR => 0 if cond else 1
            self.wr(rd, 0 if cond_ok(cond, self.n, self.z, self.v, self.c) else 1)
            self.pc = nxt
            return
        if (w & 0xFFFFFC00) == 0x93407C00:  # SXTW
            rn = (w >> 5) & 31
            rd = w & 31
            val = self.rd(rn) & 0xFFFFFFFF
            if val & 0x80000000:
                val |= ~0xFFFFFFFF & MASK64
            self.wr(rd, val)
            self.pc = nxt
            return
        if (w & 0xFFC00000) in (0xF9400000, 0xF9000000):  # LDR/STR unsigned offset
            is_load = (w & 0xFFC00000) == 0xF9400000
            imm = ((w >> 10) & 0xFFF) * 8
            rn = (w >> 5) & 31
            rt = w & 31
            base = self.sp if rn == 31 else self.rd(rn)
            addr = (base + imm) & MASK64
            if is_load:
                self.wr(rt, self.mem_rd64(addr))
            else:
                self.mem_wr64(addr, self.rd(rt))
            self.pc = nxt
            return
        if (w & 0xFC000000) == 0x14000000:  # B
            off = sx(w & 0x03FFFFFF, 26) * 4
            self.pc = (pc + off) & MASK64
            return
        if (w & 0xFC000000) == 0x94000000:  # BL
            off = sx(w & 0x03FFFFFF, 26) * 4
            self.x[30] = nxt
            self.pc = (pc + off) & MASK64
            return
        if (w & 0xFF000010) == 0x54000000:  # B.cond
            cond = w & 15
            off = sx((w >> 5) & 0x7FFFF, 19) * 4
            self.pc = (pc + off) & MASK64 if cond_ok(cond, self.n, self.z, self.v, self.c) else nxt
            return
        if top in (0xB4000000, 0xB5000000):  # CBZ/CBNZ
            rt = w & 31
            is_nz = top == 0xB5000000
            off = sx((w >> 5) & 0x7FFFF, 19) * 4
            zero = self.rd(rt) == 0
            take = (not zero) if is_nz else zero
            self.pc = (pc + off) & MASK64 if take else nxt
            return
        raise RuntimeError(f"unsupported instruction {w:#010x} at {pc:#x}")


def run_export(elf, sym, args, max_steps=2_000_000):
    e = Emu(elf)
    e.x[0] = 0x40000000
    e.x[1] = 0
    for i, a in enumerate(args):
        e.x[2 + i] = a & 0xFFFFFFFF
    e.x[30] = SENTINEL
    e.pc = elf.exports[sym]["value"]
    steps = 0
    while e.pc != SENTINEL:
        if steps >= max_steps:
            raise RuntimeError("emulation step limit")
        e.step()
        steps += 1
    v = e.x[0] & 0xFFFFFFFF
    if v & 0x80000000:
        v -= 1 << 32
    return v, steps


def run_plain_arm64(elf, sym, args, max_steps=2_000_000):
    e = Emu(elf)
    for i, a in enumerate(args):
        e.x[i] = a & MASK64
    e.x[30] = SENTINEL
    e.pc = elf.exports[sym]["value"]
    steps = 0
    while e.pc != SENTINEL:
        if steps >= max_steps:
            raise RuntimeError("emulation step limit")
        e.step()
        steps += 1
    v = e.x[0] & 0xFFFFFFFF
    if v & 0x80000000:
        v -= 1 << 32
    return v, steps


def ref_fib(n):
    return n if n < 2 else ref_fib(n - 1) + ref_fib(n - 2)


def ref_compute(n):
    s = 0
    for i in range(1, n + 1):
        if i % 2 == 0:
            s += ref_fib(i)
        else:
            s += i * (i + 1) // 2
    return s


def main():
    if len(sys.argv) < 2:
        print("usage: python tests/arm64_elf.py <lib.so> [export1,export2]")
        return 2
    path = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else "arm64"
    machine = 62 if mode.startswith("x64") else 183
    jni = not mode.endswith("plain")
    elf = Elf(path, machine)
    arch_name = "EM_X86_64" if machine == 62 else "EM_AARCH64"
    print(f"ELF64 ET_DYN e_machine={arch_name} phnum={len(elf.phdrs)} nchain={elf.nchain}")
    load = elf.loads[0]
    assert load["flags"] == 5, "PT_LOAD must be R|X"
    assert load["offset"] == 0 and load["vaddr"] == 0
    assert load["filesz"] == load["memsz"]
    assert load["align"] >= 16384, "PT_LOAD must be 16KB-page aligned"
    assert any(p["type"] == 0x6474E551 for p in elf.phdrs), "missing PT_GNU_STACK"
    print(f"PT_LOAD filesz={load['filesz']} align={load['align']} flags={load['flags']}")

    # SysV hash sanity
    nb, nc = elf.nbucket, elf.nchain
    h_off = elf.v2o(elf.hash_addr)
    buckets = struct.unpack_from(f"<{nb}I", elf.data, h_off + 8)
    chains = struct.unpack_from(f"<{nc}I", elf.data, h_off + 8 + 4 * nb)
    seen = set()
    if nc > 1:
        idx = buckets[0]
        while idx:
            seen.add(idx)
            idx = chains[idx]
    print(f"exports: {', '.join(sorted(elf.exports))}")
    for name, s in sorted(elf.exports.items()):
        assert s["type"] == 2, "export not FUNC"
        assert s["size"] > 0
        assert s["shndx"] == 0xFFF1
        print(f"  {name} value={s['value']} size={s['size']}")
    expected_sym = "Java_com_example_lumono_NativeLib_compute" if jni else "compute"
    assert expected_sym in elf.exports
    assert all(i in seen for i in range(1, nc)), "SysV hash chain missing symbols"

    failures = 0
    if machine == 183:
        for n in (1, 5, 10):
            if jni:
                got, steps = run_export(elf, expected_sym, [n])
            else:
                got, steps = run_plain_arm64(elf, expected_sym, [n])
            exp = ref_compute(n)
            ok = got == exp
            print(f"emulate compute({n}) = {got} (expected {exp}) steps={steps} {'OK' if ok else 'MISMATCH'}")
            if not ok:
                failures += 1
        print("ARM64 ELF validation:", "PASS" if failures == 0 else "FAIL")
    else:
        print("x86-64 ELF structure validation: PASS (runtime verified separately on Android 16 x86_64 emulator)")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
