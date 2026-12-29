"""User-mode instruction-level runner for Lumono static PIE ELF64 (--exe) binaries.

linux-arm64: extends tests/arm64_elf.py Emu with flat ELF/heap memory, ADR,
LDRB/STRB, UBFM (LSR/LSL imm) and Linux SVC syscalls (write/exit/mmap/clock_gettime).
linux-x64: executes instructions decoded with capstone over ELF PT_LOAD mappings
with Linux syscall emulation (write/exit/mmap/clock_gettime). Used by run_tests.py to verify
phase-1 list bounds traps (stdout text and exit status 1) and in-bounds programs
without requiring qemu or a Linux host.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import arm64_elf  # noqa: E402

MASK64 = (1 << 64) - 1
STACK_BASE = 0x10000000
STACK_SIZE = 0x40000
HEAP_BASE = 0x20000000
HEAP_SIZE = 0x10000000


def load_segments(path):
    data = Path(path).read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 2 or data[5] != 1:
        raise ValueError("expected ELF64 little-endian")
    e_type, machine = struct.unpack_from("<HH", data, 16)
    entry = struct.unpack_from("<Q", data, 24)[0]
    phoff = struct.unpack_from("<Q", data, 32)[0]
    phentsize = struct.unpack_from("<H", data, 54)[0]
    phnum = struct.unpack_from("<H", data, 56)[0]
    phdrs = []
    for i in range(phnum):
        vals = struct.unpack_from("<IIQQQQQQ", data, phoff + i * phentsize)
        phdrs.append(dict(type=vals[0], flags=vals[1], offset=vals[2], vaddr=vals[3], filesz=vals[5], memsz=vals[6]))
    return data, e_type, machine, entry, phdrs


class ArmExit(Exception):
    def __init__(self, code):
        self.code = code


class ArmFlatEmu(arm64_elf.Emu):
    def __init__(self, data, phdrs, entry):
        self.x = [0] * 31
        self.sp = STACK_BASE + STACK_SIZE - 0x100
        self.stack = bytearray(STACK_SIZE)
        self.n = self.z = self.v = self.c = 0
        self.pc = entry
        self.mem = bytearray(0x20000)
        for p in phdrs:
            if p["type"] == 1 and p["vaddr"] + p["filesz"] <= len(self.mem):
                self.mem[p["vaddr"]:p["vaddr"] + p["filesz"]] = data[p["offset"]:p["offset"] + p["filesz"]]
        self.heap = bytearray(HEAP_SIZE)
        self.heap_pos = 0
        self.out = bytearray()
        self.mono_ns = 1000 * 1_000_000_000 + 123_456_789
        self.realtime_ns = 1700000000 * 1_000_000_000 + 987_654_321

    def mem_rd8(self, addr):
        if 0 <= addr < len(self.mem):
            return self.mem[addr]
        if STACK_BASE <= addr < STACK_BASE + STACK_SIZE:
            return self.stack[addr - STACK_BASE]
        if HEAP_BASE <= addr < HEAP_BASE + HEAP_SIZE:
            return self.heap[addr - HEAP_BASE]
        raise ValueError(f"arm64 read8 outside memory: {addr:#x}")

    def mem_wr8(self, addr, val):
        if 0 <= addr < len(self.mem):
            self.mem[addr] = val & 0xFF
        elif STACK_BASE <= addr < STACK_BASE + STACK_SIZE:
            self.stack[addr - STACK_BASE] = val & 0xFF
        elif HEAP_BASE <= addr < HEAP_BASE + HEAP_SIZE:
            self.heap[addr - HEAP_BASE] = val & 0xFF
        else:
            raise ValueError(f"arm64 write8 outside memory: {addr:#x}")

    def mem_rd64(self, addr):
        return sum(self.mem_rd8(addr + i) << (8 * i) for i in range(8))

    def mem_wr64(self, addr, val):
        for i in range(8):
            self.mem_wr8(addr + i, (val >> (8 * i)) & 0xFF)

    def fetch(self, addr):
        return sum(self.mem_rd8(addr + i) << (8 * i) for i in range(4))

    def svc(self):
        nr = self.x[8]
        if nr == 64:
            fd, buf, n = self.x[0], self.x[1], self.x[2]
            if fd == 1:
                self.out.extend(self.mem_rd8(buf + i) for i in range(n))
            self.x[0] = n
        elif nr == 93:
            raise ArmExit(self.x[0] & 0xFF)
        elif nr == 222:
            size = self.x[1]
            base = (HEAP_BASE + self.heap_pos + 4095) & ~4095
            self.heap_pos = (base - HEAP_BASE) + ((size + 4095) & ~4095)
            self.x[0] = base
        elif nr == 113:
            if self.x[0] == 1:
                ns = self.mono_ns
                self.mem_wr64(self.x[1], ns // 1_000_000_000)
                self.mem_wr64(self.x[1] + 8, ns % 1_000_000_000)
                self.mono_ns += 250_000_000
                self.x[0] = 0
            elif self.x[0] == 0:
                ns = self.realtime_ns
                self.mem_wr64(self.x[1], ns // 1_000_000_000)
                self.mem_wr64(self.x[1] + 8, ns % 1_000_000_000)
                self.realtime_ns += 15_000_000
                self.x[0] = 0
            else:
                self.x[0] = (-22) & MASK64
        else:
            raise RuntimeError(f"arm64 unhandled syscall {nr} at {self.pc:#x}")

    def step(self):
        w = self.fetch(self.pc)
        pc = self.pc
        nxt = pc + 4
        if w == 0xD4000001:
            self.svc()
            self.pc = nxt
            return
        if w == 0xD4200000:
            raise RuntimeError(f"arm64 unexpected brk at {pc:#x}")
        if (w & 0x9F000000) == 0x10000000:
            imm = ((w >> 5) & 0x7FFFF) << 2 | ((w >> 29) & 3)
            if imm & (1 << 20):
                imm -= (1 << 21)
            self.wr(w & 31, (pc + imm) & MASK64)
            self.pc = nxt
            return
        if (w & 0xFFC00000) == 0x38400000:
            imm9 = (w >> 12) & 0x1FF
            if imm9 & 0x100:
                imm9 -= 512
            rt, rn = w & 31, (w >> 5) & 31
            base = self.sp if rn == 31 else self.rd(rn)
            self.wr(rt, self.mem_rd8(base))
            if rn == 31:
                self.sp = (base + imm9) & MASK64
            else:
                self.wr(rn, (base + imm9) & MASK64)
            self.pc = nxt
            return
        if (w & 0xFFC00000) == 0x39000000:
            imm12 = (w >> 10) & 0xFFF
            rt, rn = w & 31, (w >> 5) & 31
            base = self.sp if rn == 31 else self.rd(rn)
            self.mem_wr8(base + imm12, self.rd(rt) & 0xFF)
            self.pc = nxt
            return
        if (w & 0xFFC00000) == 0xD3400000:
            immr = (w >> 16) & 0x3F
            imms = (w >> 10) & 0x3F
            rn, rd = (w >> 5) & 31, w & 31
            val = self.rd(rn)
            if (imms + 1) & 63 == immr:
                res = (val << ((64 - immr) & 63)) & MASK64
            elif imms >= immr:
                res = (val >> immr) & ((1 << (imms - immr + 1)) - 1)
            else:
                raise RuntimeError(f"arm64 unhandled UBFM {w:#x} at {pc:#x}")
            self.wr(rd, res)
            self.pc = nxt
            return
        return super().step()


def run_linux_arm64_exe(path, max_steps=5_000_000):
    data, e_type, machine, entry, phdrs = load_segments(path)
    if e_type != 3 or machine != 183:
        raise ValueError(f"expected ET_DYN EM_AARCH64, got type={e_type} machine={machine}")
    e = ArmFlatEmu(data, phdrs, entry)
    steps = 0
    try:
        while steps < max_steps:
            e.step()
            steps += 1
    except ArmExit as ex:
        return ex.code, e.out.decode("utf-8", "replace")
    raise RuntimeError(f"arm64 step limit {max_steps} exceeded at pc={e.pc:#x}")


JCC = {
    "je": lambda s: s[0], "jz": lambda s: s[0], "jne": lambda s: not s[0], "jnz": lambda s: not s[0],
    "js": lambda s: s[1], "jns": lambda s: not s[1],
    "jb": lambda s: s[3], "jc": lambda s: s[3], "jae": lambda s: not s[3], "jnc": lambda s: not s[3],
    "jnb": lambda s: not s[3], "jbe": lambda s: s[0] or s[3], "ja": lambda s: not s[0] and not s[3],
    "jl": lambda s: s[1] != s[2], "jge": lambda s: s[1] == s[2], "jnl": lambda s: s[1] == s[2],
    "jle": lambda s: s[0] or s[1] != s[2], "jg": lambda s: not s[0] and s[1] == s[2],
}


class X64Emu:
    def __init__(self, data, phdrs, entry):
        from capstone import Cs, CS_ARCH_X86, CS_MODE_64
        from capstone.x86 import X86_OP_IMM, X86_OP_MEM, X86_OP_REG, X86_REG_RIP

        self._op_reg, self._op_imm, self._op_mem, self._reg_rip = (
            X86_OP_REG, X86_OP_IMM, X86_OP_MEM, X86_REG_RIP,
        )

        self.mem = bytearray(0x20000)
        for p in phdrs:
            if p["type"] == 1:
                end = p["vaddr"] + p["filesz"]
                if end > len(self.mem):
                    self.mem.extend(b"\0" * (end - len(self.mem)))
                self.mem[p["vaddr"]:end] = data[p["offset"]:p["offset"] + p["filesz"]]
        self.stack = bytearray(STACK_SIZE)
        self.heap = bytearray(HEAP_SIZE)
        self.heap_pos = 0
        self.r = {name: 0 for name in ("rax", "rbx", "rcx", "rdx", "rsi", "rdi", "rbp", "rsp",
                                      "r8", "r9", "r10", "r11", "r12", "r13", "r14", "r15")}
        self.r["rsp"] = STACK_BASE + STACK_SIZE - 0x108
        self.mono_ns = 1000 * 1_000_000_000 + 123_456_789
        self.realtime_ns = 1700000000 * 1_000_000_000 + 987_654_321
        self.zf = self.sf = self.of = self.cf = 0
        self.pc = entry
        self.out = bytearray()
        self.md = Cs(CS_ARCH_X86, CS_MODE_64)
        self.md.detail = True
        self._cache = {}
        self.steps = 0

    def flags(self):
        return (self.zf, self.sf, self.of, self.cf)

    def set_add_flags(self, a, b, res, bits):
        mask = (1 << bits) - 1
        sign = 1 << (bits - 1)
        r = res & mask
        self.zf = 1 if r == 0 else 0
        self.sf = 1 if r & sign else 0
        self.cf = 1 if (res >> bits) != 0 else 0
        self.of = 1 if (~(a ^ b) & (a ^ r)) & sign else 0

    def set_sub_flags(self, a, b, res, bits):
        mask = (1 << bits) - 1
        sign = 1 << (bits - 1)
        r = res & mask
        self.zf = 1 if r == 0 else 0
        self.sf = 1 if r & sign else 0
        self.cf = 1 if (a & mask) < (b & mask) else 0
        self.of = 1 if ((a ^ b) & (a ^ r)) & sign else 0

    def reg_read(self, rid):
        name = self.md.reg_name(rid)
        m = {"eax": "rax", "ebx": "rbx", "ecx": "rcx", "edx": "rdx", "esi": "rsi", "edi": "rdi", "ebp": "rbp", "esp": "rsp",
             "ax": "rax", "bx": "rbx", "cx": "rcx", "dx": "rdx", "si": "rsi", "di": "rdi", "bp": "rbp", "sp": "rsp",
             "al": "rax", "bl": "rbx", "cl": "rcx", "dl": "rdx"}
        if name in m:
            v = self.r[m[name]]
            if name[0] == "e":
                return v & 0xFFFFFFFF
            if len(name) == 2 and name[1] in "xihl":
                return v & 0xFFFF
            return v & 0xFF
        for suf, mask in (("d", 0xFFFFFFFF), ("w", 0xFFFF), ("b", 0xFF)):
            if name[-1] == suf and name[0] == "r" and name[1:-1].isdigit():
                return self.r[name[:-1]] & mask
        return self.r[name] & MASK64

    def reg_write(self, rid, val):
        name = self.md.reg_name(rid)
        m32 = {"eax": "rax", "ebx": "rbx", "ecx": "rcx", "edx": "rdx", "esi": "rsi", "edi": "rdi", "ebp": "rbp", "esp": "rsp"}
        if name in m32:
            self.r[m32[name]] = val & 0xFFFFFFFF
            return
        m16 = {"ax": "rax", "bx": "rbx", "cx": "rcx", "dx": "rdx", "si": "rsi", "di": "rdi", "bp": "rbp", "sp": "rsp"}
        if name in m16:
            b = m16[name]
            self.r[b] = (self.r[b] & ~0xFFFF) | (val & 0xFFFF)
            return
        mb = {"al": "rax", "bl": "rbx", "cl": "rcx", "dl": "rdx"}
        if name in mb:
            b = mb[name]
            self.r[b] = (self.r[b] & ~0xFF) | (val & 0xFF)
            return
        for suf, mask, bits in (("d", 0xFFFFFFFF, 32), ("w", 0xFFFF, 16), ("b", 0xFF, 8)):
            if name[-1] == suf and name[0] == "r" and name[1:-1].isdigit():
                b = name[:-1]
                self.r[b] = (val & mask) if bits == 32 else ((self.r[b] & ~mask) | (val & mask))
                return
        self.r[name] = val & MASK64

    def rd_mem(self, addr, size):
        out = bytearray()
        for i in range(size):
            a = (addr + i) & MASK64
            if a < len(self.mem):
                out.append(self.mem[a])
            elif STACK_BASE <= a < STACK_BASE + STACK_SIZE:
                out.append(self.stack[a - STACK_BASE])
            elif HEAP_BASE <= a < HEAP_BASE + HEAP_SIZE:
                out.append(self.heap[a - HEAP_BASE])
            else:
                raise ValueError(f"x64 read mem {a:#x} pc={self.pc:#x}")
        return int.from_bytes(out, "little")

    def wr_mem(self, addr, val, size):
        bs = (val & ((1 << (size * 8)) - 1)).to_bytes(size, "little")
        for i in range(size):
            a = (addr + i) & MASK64
            if a < len(self.mem):
                self.mem[a] = bs[i]
            elif STACK_BASE <= a < STACK_BASE + STACK_SIZE:
                self.stack[a - STACK_BASE] = bs[i]
            elif HEAP_BASE <= a < HEAP_BASE + HEAP_SIZE:
                self.heap[a - HEAP_BASE] = bs[i]
            else:
                raise ValueError(f"x64 write mem {a:#x} pc={self.pc:#x}")

    def mem_addr(self, m):
        addr = m.disp
        if m.base:
            addr += self.reg_read(m.base)
        if m.index:
            addr += self.reg_read(m.index) * m.scale
        return addr & MASK64

    def push(self, v):
        self.r["rsp"] = (self.r["rsp"] - 8) & MASK64
        self.wr_mem(self.r["rsp"], v, 8)

    def pop(self):
        v = self.rd_mem(self.r["rsp"], 8)
        self.r["rsp"] = (self.r["rsp"] + 8) & MASK64
        return v

    def syscall(self):
        nr = self.r["rax"] & 0xFFFFFFFF
        if nr == 1:
            fd, buf, n = self.r["rdi"], self.r["rsi"], self.r["rdx"]
            if fd == 1:
                self.out.extend(self.rd_mem(buf + i, 1) for i in range(n))
            self.r["rax"] = n
        elif nr in (60, 231):
            raise ArmExit(self.r["rdi"] & 0xFF)
        elif nr == 9:
            size = self.r["rsi"]
            base = (HEAP_BASE + self.heap_pos + 4095) & ~4095
            self.heap_pos = (base - HEAP_BASE) + ((size + 4095) & ~4095)
            self.r["rax"] = base
        elif nr == 228:
            if self.r["rdi"] == 1:
                ns = self.mono_ns
                self.wr_mem(self.r["rsi"], ns // 1_000_000_000, 8)
                self.wr_mem(self.r["rsi"] + 8, ns % 1_000_000_000, 8)
                self.mono_ns += 250_000_000
                self.r["rax"] = 0
            elif self.r["rdi"] == 0:
                ns = self.realtime_ns
                self.wr_mem(self.r["rsi"], ns // 1_000_000_000, 8)
                self.wr_mem(self.r["rsi"] + 8, ns % 1_000_000_000, 8)
                self.realtime_ns += 15_000_000
                self.r["rax"] = 0
            else:
                self.r["rax"] = (-22) & MASK64
        else:
            raise RuntimeError(f"x64 unhandled syscall {nr} at {self.pc:#x}")

    def step(self):
        if self.pc not in self._cache:
            bts = bytes(self.rd_mem(self.pc + i, 1) for i in range(15))
            self._cache[self.pc] = next(self.md.disasm(bts, self.pc, count=1))
        ins = self._cache[self.pc]
        m = ins.mnemonic
        ops = ins.operands
        nxt = (self.pc + ins.size) & MASK64
        pc = self.pc
        self.pc = nxt
        self.steps += 1

        def rd(op):
            if op.type == self._op_mem:
                addr = (pc + ins.size + op.mem.disp) & MASK64 if op.mem.base == self._reg_rip else self.mem_addr(op.mem)
                return self.rd_mem(addr, op.size or 8)
            if op.type == self._op_imm:
                return op.imm & MASK64
            return self.reg_read(op.reg)

        def wr(op, val):
            if op.type == self._op_mem:
                addr = (pc + ins.size + op.mem.disp) & MASK64 if op.mem.base == self._reg_rip else self.mem_addr(op.mem)
                self.wr_mem(addr, val, op.size or 8)
            elif op.type == self._op_reg:
                self.reg_write(op.reg, val)
            else:
                raise RuntimeError(f"bad write operand at {pc:#x}")

        if m in ("mov", "movabs"):
            wr(ops[0], rd(ops[1]))
        elif m == "lea":
            addr = (pc + ins.size + ops[1].mem.disp) & MASK64 if ops[1].mem.base == self._reg_rip else self.mem_addr(ops[1].mem)
            wr(ops[0], addr)
        elif m == "push":
            self.push(rd(ops[0]))
        elif m == "pop":
            wr(ops[0], self.pop())
        elif m == "call":
            tgt = ops[0].imm if ops[0].type == self._op_imm else rd(ops[0])
            self.push(nxt)
            self.pc = tgt & MASK64
        elif m == "ret":
            self.pc = self.pop()
        elif m == "leave":
            self.r["rsp"] = self.r["rbp"]
            self.r["rbp"] = self.pop()
        elif m == "jmp":
            self.pc = (ops[0].imm if ops[0].type == self._op_imm else rd(ops[0])) & MASK64
        elif m in JCC:
            if JCC[m](self.flags()):
                self.pc = ops[0].imm & MASK64
        elif m.startswith("set"):
            cc_map = {
                "sete": "je", "setz": "jz", "setne": "jne", "setnz": "jnz",
                "sets": "js", "setns": "jns", "setb": "jb", "setc": "jc",
                "setae": "jae", "setnc": "jnc", "setbe": "jbe", "seta": "ja",
                "setl": "jl", "setnge": "jl", "setge": "jge", "setnl": "jge",
                "setle": "jle", "setg": "jg",
            }
            if m not in cc_map:
                raise RuntimeError(f"x64 unhandled {m} at {pc:#x}")
            wr(ops[0], 1 if JCC[cc_map[m]](self.flags()) else 0)
        elif m in ("nop", "endbr64", "cld"):
            pass
        elif m == "syscall":
            self.syscall()
        elif m == "movzx":
            wr(ops[0], rd(ops[1]))
        elif m in ("movsx", "movsxd"):
            v = rd(ops[1])
            bits = (ops[1].size or 4) * 8
            if v & (1 << (bits - 1)):
                v -= (1 << bits)
            wr(ops[0], v)
        elif m in ("add", "sub", "cmp", "and", "or", "xor", "test"):
            a, b = rd(ops[0]), rd(ops[1])
            bits = (ops[0].size or 8) * 8
            mask = (1 << bits) - 1
            if m == "add":
                res = a + b
                self.set_add_flags(a & mask, b & mask, res, bits)
                wr(ops[0], res)
            elif m in ("sub", "cmp"):
                res = (a - b) & MASK64
                self.set_sub_flags(a & mask, b & mask, res, bits)
                if m == "sub":
                    wr(ops[0], res)
            elif m in ("and", "test"):
                r = (a & b) & mask
                self.zf = 1 if r == 0 else 0
                self.sf = 1 if (r >> (bits - 1)) & 1 else 0
                self.cf = self.of = 0
                if m == "and":
                    wr(ops[0], r)
            elif m == "or":
                r = (a | b) & mask
                self.zf = 1 if r == 0 else 0
                self.sf = 1 if (r >> (bits - 1)) & 1 else 0
                self.cf = self.of = 0
                wr(ops[0], r)
            elif m == "xor":
                r = (a ^ b) & mask
                self.zf = 1 if r == 0 else 0
                self.sf = 1 if (r >> (bits - 1)) & 1 else 0
                self.cf = self.of = 0
                wr(ops[0], r)
        elif m in ("shl", "sal", "shr", "sar"):
            val = rd(ops[0])
            cnt = rd(ops[1]) & 63
            bits = (ops[0].size or 8) * 8
            if m in ("shl", "sal"):
                wr(ops[0], val << cnt)
            elif m == "shr":
                wr(ops[0], (val & ((1 << bits) - 1)) >> cnt)
            else:
                sv = val if not (val & (1 << (bits - 1))) else val - (1 << bits)
                wr(ops[0], sv >> cnt)
        elif m == "imul":
            if len(ops) == 2:
                wr(ops[0], rd(ops[0]) * rd(ops[1]))
            elif len(ops) == 3:
                wr(ops[0], rd(ops[1]) * rd(ops[2]))
        elif m == "cqo":
            self.r["rdx"] = MASK64 if (self.r["rax"] >> 63) else 0
        elif m == "cdq":
            self.r["rdx"] = (self.r["rdx"] & ~0xFFFFFFFF) | (0xFFFFFFFF if (self.r["rax"] & 0x80000000) else 0)
        elif m == "div":
            d = rd(ops[0])
            num = (self.r["rdx"] << 64) | self.r["rax"]
            self.r["rax"] = (num // d) & MASK64
            self.r["rdx"] = (num % d) & MASK64
        elif m == "idiv":
            d = rd(ops[0])
            bits = (ops[0].size or 8) * 8
            num = ((self.r["rdx"] << 64) | self.r["rax"]) if bits == 64 else self.r["rax"]
            if num & (1 << (2 * bits - 1)):
                num -= (1 << (2 * bits))
            sd = d if not (d & (1 << (bits - 1))) else d - (1 << bits)
            q = abs(num) // abs(sd)
            if (num < 0) != (sd < 0):
                q = -q
            self.r["rax"] = q & MASK64
            self.r["rdx"] = (num - q * sd) & MASK64
        elif m == "rep movsb":
            cnt = self.r["rcx"]
            src, dst = self.r["rsi"], self.r["rdi"]
            for i in range(cnt):
                self.wr_mem(dst + i, self.rd_mem(src + i, 1), 1)
            self.r["rsi"] = (src + cnt) & MASK64
            self.r["rdi"] = (dst + cnt) & MASK64
            self.r["rcx"] = 0
        elif m == "inc":
            a = rd(ops[0])
            bits = (ops[0].size or 8) * 8
            cf = self.cf
            wr(ops[0], a + 1)
            self.set_add_flags(a & ((1 << bits) - 1), 1, a + 1, bits)
            self.cf = cf
        elif m == "dec":
            a = rd(ops[0])
            bits = (ops[0].size or 8) * 8
            cf = self.cf
            wr(ops[0], a - 1)
            self.set_sub_flags(a & ((1 << bits) - 1), 1, (a - 1) & MASK64, bits)
            self.cf = cf
        elif m == "neg":
            wr(ops[0], (-rd(ops[0])) & MASK64)
        elif m == "xchg":
            a, b = rd(ops[0]), rd(ops[1])
            wr(ops[0], b)
            wr(ops[1], a)
        else:
            raise RuntimeError(f"x64 unhandled instruction {m} at {pc:#x}")


def run_linux_x64_exe(path, max_steps=20_000_000):
    data, e_type, machine, entry, phdrs = load_segments(path)
    if e_type != 3 or machine != 62:
        raise ValueError(f"expected ET_DYN EM_X86_64, got type={e_type} machine={machine}")
    e = X64Emu(data, phdrs, entry)
    try:
        while e.steps < max_steps:
            e.step()
    except ArmExit as ex:
        return ex.code, e.out.decode("utf-8", "replace")
    raise RuntimeError(f"x64 step limit {max_steps} exceeded at pc={e.pc:#x}")


def run_linux_elf_exe(target, path):
    if target == "linux-x64":
        return run_linux_x64_exe(path)
    if target == "linux-arm64":
        return run_linux_arm64_exe(path)
    raise ValueError(f"unsupported ELF target {target}")
