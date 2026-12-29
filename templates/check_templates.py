import pathlib
import subprocess
import sys


ROOT = pathlib.Path(__file__).resolve().parent.parent
LUMOC = ROOT / "lumoc.exe"
RUNTIME = ROOT / "runtime.lum"
INTERP = ROOT / "lumono_self.exe"
BUILD = ROOT / "tests" / "_build_templates"


def run(cmd):
    return subprocess.run(
        cmd, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def norm(s):
    return s.replace("\r\n", "\n").replace("\r", "\n")


def check_program(name, src, expected_path):
    exe = BUILD / (name + ".exe")
    if exe.exists():
        exe.unlink()
    c = run([str(LUMOC), str(src), str(exe), str(RUNTIME)])
    if c.returncode != 0 or not exe.exists():
        print(f"FAIL {name}: compile failed")
        print((c.stdout + c.stderr).strip())
        return False
    rr = run([str(exe)])
    want = norm(expected_path.read_text(encoding="utf-8"))
    if rr.returncode != 0 or norm(rr.stdout) != want:
        print(f"FAIL {name}: compiled output mismatch")
        return False
    if INTERP.exists():
        ir = run([str(INTERP), str(src)])
        if ir.returncode != 0 or norm(ir.stdout) != want:
            print(f"FAIL {name}: interpreter output mismatch")
            return False
    print(f"PASS {name}")
    return True


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    failed = 0
    lib = ROOT / "templates" / "stdlib-module"
    if not check_program("stdlib_library", lib / "library.lum", lib / "library.expected.out"):
        failed += 1
    if not check_program("stdlib_usage", lib / "usage_example.lum", lib / "usage_example.expected.out"):
        failed += 1

    modpkg = ROOT / "templates" / "module-package"
    modexe = BUILD / "module_template.exe"
    if modexe.exists():
        modexe.unlink()
    mc = run([str(LUMOC), str(modpkg / "main.lum"), str(modexe), str(RUNTIME)])
    if mc.returncode != 0 or not modexe.exists():
        print("FAIL module_package: compile failed")
        print((mc.stdout + mc.stderr).strip())
        failed += 1
    else:
        mr = run([str(modexe)])
        mwant = norm((modpkg / "expected.out").read_text(encoding="utf-8"))
        if mr.returncode != 0 or norm(mr.stdout) != mwant:
            print("FAIL module_package: output mismatch")
            failed += 1
        else:
            print("PASS module_package")

    namedexe = BUILD / "module_template_named.exe"
    if namedexe.exists():
        namedexe.unlink()
    nc = run([str(LUMOC), str(modpkg / "named_main.lum"), str(namedexe), str(RUNTIME)])
    if nc.returncode != 0 or not namedexe.exists():
        print("FAIL module_package_named: compile failed")
        print((nc.stdout + nc.stderr).strip())
        failed += 1
    else:
        nr = run([str(namedexe)])
        nwant = norm((modpkg / "named.expected.out").read_text(encoding="utf-8"))
        if nr.returncode != 0 or norm(nr.stdout) != nwant:
            print("FAIL module_package_named: output mismatch")
            failed += 1
        else:
            print("PASS module_package_named")

    mt = run([sys.executable, str(ROOT / "templates" / "compiler-module" / "module_test_template.py")])
    print(norm(mt.stdout + mt.stderr).strip())
    if mt.returncode != 0:
        failed += 1

    pkg = run(
        [
            sys.executable,
            str(ROOT / "templates" / "language-feature" / "check_feature_package.py"),
            str(ROOT / "examples" / "features" / "basics"),
        ]
    )
    print(norm(pkg.stdout + pkg.stderr).strip())
    if pkg.returncode != 0:
        failed += 1

    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
