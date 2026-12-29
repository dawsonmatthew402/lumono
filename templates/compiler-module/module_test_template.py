import pathlib
import subprocess
import sys


def find_root(start):
    for parent in [start] + list(start.parents):
        if (parent / "lumoc.exe").exists():
            return parent
    return None


def run(cmd):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def norm(s):
    return s.replace("\r\n", "\n").replace("\r", "\n")


def main():
    here = pathlib.Path(__file__).resolve().parent
    root = find_root(here)
    if root is None:
        print("error: lumoc.exe not found")
        return 1
    lumoc = root / "lumoc.exe"
    runtime = root / "runtime.lum"
    sample = here / "sample_input.lum"
    expected = norm((here / "sample_expected.out").read_text(encoding="utf-8"))
    build = here / "_check_build"
    build.mkdir(exist_ok=True)
    failed = 0

    opt = run([str(lumoc), "--opt-report", str(sample)])
    opt_out = norm(opt.stdout + opt.stderr)
    if opt.returncode == 0 and "opt: folded" in opt_out and "folded 0 " not in opt_out:
        print("PASS optimizer report")
    else:
        print("FAIL optimizer report")
        print(opt_out.strip())
        failed += 1

    ir = run([str(lumoc), "--emit-ir", str(sample)])
    ir_out = norm(ir.stdout + ir.stderr)
    if ir.returncode == 0 and "fn main/0" in ir_out and "print 1" in ir_out and "ret" in ir_out:
        print("PASS CFG IR emission")
    else:
        print("FAIL CFG IR emission")
        print(ir_out.strip())
        failed += 1

    for target, label in (("windows-x64", "full backend"), ("windows-x86", "IR backend")):
        exe = build / (target + ".exe")
        if exe.exists():
            exe.unlink()
        if target == "windows-x64":
            c = run([str(lumoc), str(sample), str(exe), str(runtime)])
        else:
            c = run([str(lumoc), str(sample), "-o", str(exe), "--target", target])
        if c.returncode != 0 or not exe.exists():
            print(f"FAIL {label} compile")
            print((c.stdout + c.stderr).strip())
            failed += 1
            continue
        rr = run([str(exe)])
        if rr.returncode == 0 and norm(rr.stdout) == expected:
            print(f"PASS {label} execution")
        else:
            print(f"FAIL {label} execution: {norm(rr.stdout)!r}")
            failed += 1

    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
