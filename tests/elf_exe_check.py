import struct
import sys

path = sys.argv[1]
expected_machine = int(sys.argv[2])
d = open(path, "rb").read()
if d[:4] != b"\x7fELF" or d[4] != 2 or d[5] != 1:
    raise SystemExit("not ELF64 little-endian")
etype = struct.unpack_from("<H", d, 16)[0]
machine = struct.unpack_from("<H", d, 18)[0]
entry = struct.unpack_from("<Q", d, 24)[0]
phoff = struct.unpack_from("<Q", d, 32)[0]
phentsize = struct.unpack_from("<H", d, 54)[0]
phnum = struct.unpack_from("<H", d, 56)[0]
assert machine == expected_machine, f"machine {machine} != {expected_machine}"
assert etype == 3, f"expected ET_DYN static PIE, got {etype}"
assert entry != 0, "entry point is zero"
has_exec_load = False
has_interp = False
for i in range(phnum):
    off = phoff + i * phentsize
    p_type, p_flags = struct.unpack_from("<II", d, off)
    if p_type == 1 and (p_flags & 1):
        has_exec_load = True
    if p_type == 3:
        has_interp = True
assert has_exec_load, "no executable PT_LOAD"
assert not has_interp, "static PIE should not have PT_INTERP"
print(f"ELF static PIE check: PASS machine={machine} entry={entry:#x} phnum={phnum}")
