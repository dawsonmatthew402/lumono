import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LUMOC = ROOT / "lumoc.exe"
RUNTIME = ROOT / "runtime.lum"
INTERP = ROOT / "lumono_self.exe"
EXAMPLES = ROOT / "examples" / "features"
BUILD = ROOT / "tests" / "_build_examples"


def norm(s):
    return s.replace("\r\n", "\n").replace("\r", "\n")


def run(cmd):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    passed = 0
    failed = 0
    for group_dir in sorted(EXAMPLES.iterdir()):
        if not group_dir.is_dir():
            continue
        group = group_dir.name
        for kind in ("basic", "practical", "complex"):
            src = group_dir / f"{kind}.lum"
            want_path = group_dir / f"{kind}.out"
            want = norm(want_path.read_text(encoding="utf-8"))
            exe = BUILD / f"{group}_{kind}.exe"
            if exe.exists():
                exe.unlink()
            c = run([str(LUMOC), str(src), str(exe), str(RUNTIME)])
            if c.returncode != 0 or not exe.exists():
                print(f"FAIL {group}/{kind}: compile failed rc={c.returncode}")
                print((c.stdout + c.stderr).strip())
                failed += 1
                continue
            got = run([str(exe)])
            if got.returncode != 0 or norm(got.stdout) != want:
                print(f"FAIL {group}/{kind}: compiled output mismatch rc={got.returncode}")
                print(f"want={want!r} got={norm(got.stdout)!r}")
                failed += 1
                continue
            interp_ok = True
            src_text = src.read_text(encoding="utf-8")
            is_module = any(line.strip().startswith("import ") for line in src_text.splitlines())
            if INTERP.exists() and not is_module:
                ir = run([str(INTERP), str(src)])
                if ir.returncode != 0 or norm(ir.stdout) != want:
                    print(f"FAIL {group}/{kind}: interpreter output mismatch rc={ir.returncode}")
                    print(f"want={want!r} got={norm(ir.stdout)!r}")
                    interp_ok = False
                    failed += 1
            if interp_ok:
                if is_module:
                    print(f"PASS {group}/{kind} (compiled; interpreter skipped: modules)")
                else:
                    print(f"PASS {group}/{kind} (compiled + interpreter)")
                passed += 1
        err_src = group_dir / "error.fail.lum"
        err_want = norm((group_dir / "error.err").read_text(encoding="utf-8")).strip()
        err_exe = BUILD / f"{group}_error.exe"
        if err_exe.exists():
            err_exe.unlink()
        c = run([str(LUMOC), str(err_src), str(err_exe), str(RUNTIME)])
        got = norm(c.stdout + c.stderr)
        if c.returncode != 0:
            if "compile error" in got and err_want in got:
                print(f"PASS {group}/error (expected compile error)")
                passed += 1
            else:
                print(f"FAIL {group}/error: rc={c.returncode} want={err_want!r}")
                print(got.strip())
                failed += 1
        elif err_exe.exists():
            rr = run([str(err_exe)])
            rgot = norm(rr.stdout + rr.stderr)
            if rr.returncode != 0 and err_want in rgot:
                print(f"PASS {group}/error (expected runtime error)")
                passed += 1
            else:
                print(f"FAIL {group}/error: runtime rc={rr.returncode} want={err_want!r}")
                print(rgot.strip())
                failed += 1
        else:
            print(f"FAIL {group}/error: compile unexpectedly succeeded without output")
            print(got.strip())
            failed += 1
        for extra_name, out_name in (
            ("result.lum", "result.out"),
            ("io.lum", "io.out"),
            ("io_write.lum", "io_write.out"),
            ("math.lum", "math.out"),
            ("collections.lum", "collections.out"),
            ("strings.lum", "strings.out"),
            ("maps.lum", "maps.out"),
            ("time.lum", "time.out"),
        ):
            extra = group_dir / extra_name
            if not extra.exists():
                continue
            exe = BUILD / f"{group}_{extra.stem}.exe"
            if exe.exists():
                exe.unlink()
            c = run([str(LUMOC), str(extra), str(exe), str(RUNTIME)])
            if c.returncode != 0 or not exe.exists():
                print(f"FAIL {group}/{extra.stem}: compile failed rc={c.returncode}")
                print((c.stdout + c.stderr).strip())
                failed += 1
            else:
                rr = run([str(exe)])
                want = norm((group_dir / out_name).read_text(encoding="utf-8"))
                if rr.returncode == 0 and norm(rr.stdout) == want:
                    print(f"PASS {group}/{extra.stem} (compiled; interpreter skipped: modules)")
                    passed += 1
                else:
                    print(f"FAIL {group}/{extra.stem}: output mismatch rc={rr.returncode}")
                    failed += 1
    print(f"\n{passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
