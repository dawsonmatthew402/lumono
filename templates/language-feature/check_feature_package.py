import pathlib
import subprocess
import sys


def find_root(start):
    for parent in [start] + list(start.parents):
        if (parent / "lumoc.exe").exists():
            return parent
    return None


def norm(s):
    return s.replace("\r\n", "\n").replace("\r", "\n")


def run(cmd):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def main():
    if len(sys.argv) > 1:
        pkg = pathlib.Path(sys.argv[1]).resolve()
    else:
        pkg = pathlib.Path(__file__).resolve().parent
    root = find_root(pkg)
    if root is None:
        print("error: lumoc.exe not found in this directory or its parents")
        return 1
    lumoc = root / "lumoc.exe"
    runtime = root / "runtime.lum"
    interp = root / "lumono_self.exe"
    build = pkg / "_check_build"
    build.mkdir(exist_ok=True)
    failed = 0
    for kind in ("basic", "practical", "complex"):
        src = pkg / f"{kind}.lum"
        want = pkg / f"{kind}.out"
        if not src.exists() or not want.exists():
            print(f"FAIL {kind}: missing {src.name} or {want.name}")
            failed += 1
            continue
        exe = build / f"{kind}.exe"
        if exe.exists():
            exe.unlink()
        c = run([str(lumoc), str(src), str(exe), str(runtime)])
        if c.returncode != 0 or not exe.exists():
            print(f"FAIL {kind}: compile failed")
            print((c.stdout + c.stderr).strip())
            failed += 1
            continue
        rr = run([str(exe)])
        expected = norm(want.read_text(encoding="utf-8"))
        if rr.returncode != 0 or norm(rr.stdout) != expected:
            print(f"FAIL {kind}: compiled output mismatch")
            failed += 1
            continue
        if interp.exists():
            ir = run([str(interp), str(src)])
            if ir.returncode != 0 or norm(ir.stdout) != expected:
                print(f"FAIL {kind}: interpreter output mismatch")
                failed += 1
                continue
        print(f"PASS {kind}")
    src = pkg / "error.fail.lum"
    want = pkg / "error.err"
    if src.exists() and want.exists():
        exe = build / "error.exe"
        if exe.exists():
            exe.unlink()
        c = run([str(lumoc), str(src), str(exe), str(runtime)])
        got = norm(c.stdout + c.stderr)
        expected = norm(want.read_text(encoding="utf-8")).strip()
        if c.returncode != 0:
            if "compile error" in got and expected in got:
                print("PASS error (compile-time)")
            else:
                print("FAIL error: compile error text mismatch")
                failed += 1
        elif exe.exists():
            rr = run([str(exe)])
            rgot = norm(rr.stdout + rr.stderr)
            if rr.returncode != 0 and expected in rgot:
                print("PASS error (runtime)")
            else:
                print("FAIL error: runtime error text mismatch")
                failed += 1
        else:
            print("FAIL error: expected failure but compilation succeeded")
            failed += 1
    else:
        print("FAIL error: missing error.fail.lum or error.err")
        failed += 1
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
