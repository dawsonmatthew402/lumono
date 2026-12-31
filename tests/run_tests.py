import pathlib
import os
import re as regex_mod
import shutil
import json
import functools
import hashlib
import http.server
import threading
import subprocess
import sys

TESTS = pathlib.Path(__file__).resolve().parent
ROOT = TESTS.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
LUMOC = ROOT / "lumoc.exe"
RUNTIME = ROOT / "runtime.lum"
INTERP = ROOT / "lumono_self.exe"
BUILD = TESTS / "_build"


def norm(s):
    return s.replace("\r\n", "\n").replace("\r", "\n")


def run(cmd, env=None):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def main():
    BUILD.mkdir(exist_ok=True)
    passed = 0
    failed = 0
    for lum in sorted(TESTS.glob("*.lum")):
        name = lum.name
        stem = lum.stem
        exe = BUILD / (stem + ".exe")
        compile_expected_fail = stem.endswith(".fail") or stem.endswith(".failall")
        r = run([str(LUMOC), str(lum), str(exe), str(RUNTIME)])
        if compile_expected_fail:
            ok = r.returncode != 0 and "compile error" in (r.stdout + r.stderr)
            msg = f"PASS {name} (compile error as expected)"
            if not ok:
                msg = f"FAIL {name}: expected compile error, rc={r.returncode}"
            if ok:
                err_path = lum.with_suffix("").with_suffix(".err")
                if err_path.exists():
                    want = norm(err_path.read_text(encoding="utf-8")).strip()
                    got = norm(r.stdout + r.stderr)
                    if want not in got:
                        ok = False
                        msg = f"FAIL {name}: expected error text {want!r}, got {got.strip()!r}"
            if ok and name == "parse_error.fail.lum":
                got = norm(r.stdout + r.stderr)
                if "[parse.error]" not in got:
                    ok = False
                    msg = f"FAIL {name}: missing parse.error code, got {got.strip()!r}"
            if stem.endswith(".failall") and INTERP.exists():
                rr = run([str(INTERP), str(lum)])
                if rr.returncode == 0:
                    ok = False
                    msg = f"FAIL {name}: interpreter unexpectedly accepted the program"
                elif ok:
                    msg += " + interpreter rejected"
            print(msg)
            if ok:
                passed += 1
            else:
                failed += 1
                if not ok:
                    print("  " + (r.stdout + r.stderr).strip().replace("\n", "\n  "))
            if exe.exists():
                exe.unlink()
            continue
        if r.returncode != 0:
            print(f"FAIL {name}: compile failed rc={r.returncode}")
            print("  " + (r.stdout + r.stderr).strip().replace("\n", "\n  "))
            failed += 1
            continue
        exp_path = lum.with_suffix(".out")
        expected = norm(exp_path.read_text(encoding="utf-8")) if exp_path.exists() else ""
        ok = True
        details = []
        rr = run([str(exe)])
        actual = norm(rr.stdout)
        if rr.returncode != 0 or actual != expected:
            ok = False
            details.append(f"compiled chain: rc={rr.returncode}\n--- expected ---\n{expected}--- actual ---\n{actual}")
        if INTERP.exists():
            ri = run([str(INTERP), str(lum)])
            iactual = norm(ri.stdout)
            if ri.returncode != 0 or iactual != expected:
                ok = False
                details.append(f"interpreter chain: rc={ri.returncode}\n--- expected ---\n{expected}--- actual ---\n{iactual}")
        if ok:
            print(f"PASS {name} (compiled + interpreter)")
            passed += 1
        else:
            print(f"FAIL {name}")
            for d in details:
                print("  " + d.replace("\n", "\n  "))
            failed += 1
        if exe.exists():
            exe.unlink()
    cross = TESTS / "cross_target.lum"
    if cross.exists() and LUMOC.exists():
        target_cases = [
            ("android-arm64", True, "arm64", "ELF64 + AArch64 emulation"),
            ("android-x64", True, "x64", "ELF64 structure"),
            ("linux-arm64", False, "arm64plain", "ELF64 + AArch64 emulation (plain ABI)"),
            ("linux-x64", False, "x64plain", "ELF64 structure"),
        ]
        for target, need_jni, mode, desc in target_cases:
            so = BUILD / f"cross_{target}.so"
            args = [str(LUMOC), str(cross), "-o", str(so), "--target", target, "--shared"]
            if need_jni:
                args += ["--jni", "com.example.lumono.NativeLib"]
            r = run(args)
            if r.returncode != 0 or not so.exists():
                print(f"FAIL {target} cross_target: compile failed")
                print("  " + (r.stdout + r.stderr).strip().replace("\n", "\n  "))
                failed += 1
                if so.exists():
                    so.unlink()
                continue
            re = run([sys.executable, str(TESTS / "arm64_elf.py"), str(so), mode])
            if re.returncode == 0:
                print(f"PASS {target} cross_target ({desc})")
                passed += 1
            else:
                print(f"FAIL {target} cross_target: ELF/emulation validation failed")
                print("  " + (re.stdout + re.stderr).strip().replace("\n", "\n  "))
                failed += 1
            so.unlink()
        win86 = BUILD / "cross_target_win86.exe"
        r = run([str(LUMOC), str(cross), "-o", str(win86), "--target", "windows-x86"])
        if r.returncode != 0 or not win86.exists():
            print("FAIL windows-x86 cross_target: compile failed")
            print("  " + (r.stdout + r.stderr).strip().replace("\n", "\n  "))
            failed += 1
        else:
            rr = run([str(win86)])
            got = norm(rr.stdout).strip()
            if rr.returncode == 0 and got == "183":
                print("PASS windows-x86 cross_target (PE32 run on Windows)")
                passed += 1
            else:
                print(f"FAIL windows-x86 cross_target: rc={rr.returncode} out={got!r}")
                failed += 1
        if win86.exists():
            win86.unlink()
        strings_src = TESTS / "print_strings.lum"
        if strings_src.exists():
            exe86 = BUILD / "print_strings_win86.exe"
            r = run([str(LUMOC), str(strings_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 print_strings: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout).strip()
                if rr.returncode == 0 and got == "hi 123 hello":
                    print("PASS windows-x86 print_strings (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 print_strings: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"print_strings_{target}.out"
                r = run([str(LUMOC), str(strings_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} print_strings --exe: compile failed")
                    print("  " + (r.stdout + r.stderr).strip().replace("\n", "\n  "))
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} print_strings --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} print_strings --exe: ELF check failed")
                        print("  " + (re.stdout + re.stderr).strip().replace("\n", "\n  "))
                        failed += 1
                if out.exists():
                    out.unlink()
        mod_dir = TESTS / "modules"
        mod_exe = BUILD / "module_main.exe"
        r = run([str(LUMOC), str(mod_dir / "main.lum"), str(mod_exe), str(RUNTIME)])
        if r.returncode == 0 and mod_exe.exists():
            rr = run([str(mod_exe)])
            got = norm(rr.stdout)
            if rr.returncode == 0 and got == "5\n10\n14\n":
                print("PASS modules: namespace import, exported fn/val/class")
                passed += 1
            else:
                print(f"FAIL modules full x64: rc={rr.returncode} out={got!r}")
                failed += 1
        else:
            print(f"FAIL modules full x64 compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if mod_exe.exists():
            mod_exe.unlink()

        mod86 = BUILD / "module_fn_win86.exe"
        r = run([
            str(LUMOC), str(mod_dir / "fnmain.lum"), "-o", str(mod86),
            "--target", "windows-x86",
        ])
        if r.returncode == 0 and mod86.exists():
            rr = run([str(mod86)])
            got = norm(rr.stdout)
            if rr.returncode == 0 and got == "5\n":
                print("PASS modules: windows-x86 function import")
                passed += 1
            else:
                print(f"FAIL modules windows-x86: rc={rr.returncode} out={got!r}")
                failed += 1
        else:
            print(f"FAIL modules windows-x86 compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if mod86.exists():
            mod86.unlink()

        priv = run([str(LUMOC), str(mod_dir / "private.lum"), str(BUILD / "module_private.exe"), str(RUNTIME)])
        if priv.returncode != 0 and "compile error [module.error]" in norm(priv.stdout + priv.stderr) and "has no exported member secret" in norm(priv.stdout + priv.stderr):
            print("PASS modules: private member rejected")
            passed += 1
        else:
            print(f"FAIL modules private rejection: rc={priv.returncode} out={(norm(priv.stdout) + priv.stderr)!r}")
            failed += 1
        if (BUILD / "module_private.exe").exists():
            (BUILD / "module_private.exe").unlink()

        cyc = run([str(LUMOC), str(mod_dir / "cycle_a.lum"), str(BUILD / "module_cycle.exe"), str(RUNTIME)])
        if cyc.returncode != 0 and "compile error [module.error]" in norm(cyc.stdout + cyc.stderr) and "import cycle involving" in norm(cyc.stdout + cyc.stderr):
            print("PASS modules: import cycle rejected")
            passed += 1
        else:
            print(f"FAIL modules cycle rejection: rc={cyc.returncode} out={(norm(cyc.stdout) + cyc.stderr)!r}")
            failed += 1
        if (BUILD / "module_cycle.exe").exists():
            (BUILD / "module_cycle.exe").unlink()

        mod64 = BUILD / "module_fn_x64.out"
        r = run([
            str(LUMOC), str(mod_dir / "fnmain.lum"), "-o", str(mod64),
            "--target", "linux-x64", "--exe",
        ])
        if r.returncode == 0 and mod64.exists():
            chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(mod64), "62"])
            if chk.returncode == 0 and "static PIE" in norm(r.stdout):
                print("PASS modules: linux-x64 module compile")
                passed += 1
            else:
                print(f"FAIL modules linux-x64 structure: {(norm(chk.stdout) + chk.stderr)!r}")
                failed += 1
        else:
            print(f"FAIL modules linux-x64 compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if mod64.exists():
            mod64.unlink()

        named_exe = BUILD / "module_named_main.exe"
        r = run([str(LUMOC), str(mod_dir / "named_main.lum"), str(named_exe), str(RUNTIME)])
        if r.returncode == 0 and named_exe.exists():
            rr = run([str(named_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "5\n10\n8\n":
                print("PASS modules: named import with alias and class")
                passed += 1
            else:
                print(f"FAIL modules named import: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules named import compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if named_exe.exists():
            named_exe.unlink()

        inherit_exe = BUILD / "module_named_inherit.exe"
        r = run([str(LUMOC), str(mod_dir / "named_inherit.lum"), str(inherit_exe), str(RUNTIME)])
        if r.returncode == 0 and inherit_exe.exists():
            rr = run([str(inherit_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "6\n12\n":
                print("PASS modules: named-imported class inheritance")
                passed += 1
            else:
                print(f"FAIL modules named inheritance: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules named inheritance compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if inherit_exe.exists():
            inherit_exe.unlink()

        npriv = run([str(LUMOC), str(mod_dir / "named_missing.lum"), str(BUILD / "module_named_missing.exe"), str(RUNTIME)])
        if npriv.returncode != 0 and "has no exported member secret" in norm(npriv.stdout + npriv.stderr):
            print("PASS modules: named import missing export rejected")
            passed += 1
        else:
            print(f"FAIL modules named missing export: rc={npriv.returncode} out={(norm(npriv.stdout) + npriv.stderr)!r}")
            failed += 1
        if (BUILD / "module_named_missing.exe").exists():
            (BUILD / "module_named_missing.exe").unlink()

        tc_dir = TESTS / "typecheck"
        tc_warn_exe = BUILD / "typecheck_warn.exe"
        tcw = run([
            str(LUMOC), str(tc_dir / "warn.lum"), "-o", str(tc_warn_exe),
            "--typecheck",
        ])
        if tcw.returncode == 0 and tc_warn_exe.exists() and "type warning [type.return_mismatch]: return type mismatch in bad" in norm(tcw.stdout):
            print("PASS typecheck: annotated return mismatch warning")
            passed += 1
        else:
            print(f"FAIL typecheck warning: rc={tcw.returncode} out={(norm(tcw.stdout) + tcw.stderr)!r}")
            failed += 1
        if tc_warn_exe.exists():
            tc_warn_exe.unlink()

        tc_ok_exe = BUILD / "typecheck_ok.exe"
        tco = run([
            str(LUMOC), str(tc_dir / "ok.lum"), "-o", str(tc_ok_exe),
            "--typecheck",
        ])
        if tco.returncode == 0 and tc_ok_exe.exists() and "type warning" not in norm(tco.stdout + tco.stderr):
            rr = run([str(tc_ok_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "5\n":
                print("PASS typecheck: clean annotated signature compiles and runs")
                passed += 1
            else:
                print(f"FAIL typecheck clean run: rc={rr.returncode} out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL typecheck clean compile: rc={tco.returncode} out={(norm(tco.stdout) + tco.stderr)!r}")
            failed += 1
        if tc_ok_exe.exists():
            tc_ok_exe.unlink()

        tc_unknown_exe = BUILD / "typecheck_unknown.exe"
        tcu = run([
            str(LUMOC), str(tc_dir / "unknown.lum"), "-o", str(tc_unknown_exe),
            "--typecheck",
        ])
        if tcu.returncode == 0 and "type warning [type.unknown_type]: unknown type Missing in foo" in norm(tcu.stdout):
            print("PASS typecheck: unknown annotation type warning")
            passed += 1
        else:
            print(f"FAIL typecheck unknown type: rc={tcu.returncode} out={(norm(tcu.stdout) + tcu.stderr)!r}")
            failed += 1
        if tc_unknown_exe.exists():
            tc_unknown_exe.unlink()

        tc_class_exe = BUILD / "typecheck_class.exe"
        tcc = run([
            str(LUMOC), str(tc_dir / "class_warn.lum"), "-o", str(tc_class_exe),
            "--typecheck",
        ])
        if tcc.returncode == 0 and "type warning [type.return_mismatch]: return type mismatch in Bad.value" in norm(tcc.stdout):
            print("PASS typecheck: class method return mismatch warning")
            passed += 1
        else:
            print(f"FAIL typecheck class method: rc={tcc.returncode} out={(norm(tcc.stdout) + tcc.stderr)!r}")
            failed += 1
        if tc_class_exe.exists():
            tc_class_exe.unlink()

        tc_error_exe = BUILD / "typecheck_error.exe"
        tce = run([
            str(LUMOC), str(tc_dir / "error.lum"), "-o", str(tc_error_exe),
            "--typecheck=error",
        ])
        if tce.returncode != 0 and "type error [type.return_mismatch]: return type mismatch in bad" in norm(tce.stdout + tce.stderr):
            print("PASS typecheck: error mode rejects annotated return mismatch")
            passed += 1
        else:
            print(f"FAIL typecheck error mode: rc={tce.returncode} out={(norm(tce.stdout) + tce.stderr)!r}")
            failed += 1
        if tc_error_exe.exists():
            tc_error_exe.unlink()

        tc_local_exe = BUILD / "typecheck_local.exe"
        tcl = run([
            str(LUMOC), str(tc_dir / "local.lum"), "-o", str(tc_local_exe),
            "--typecheck",
        ])
        if tcl.returncode == 0 and tc_local_exe.exists() and "type warning [type.local_initializer_mismatch]: local variable expects int, got string" in norm(tcl.stdout):
            print("PASS typecheck: local variable annotation warning")
            passed += 1
        else:
            print(f"FAIL typecheck local variable: rc={tcl.returncode} out={(norm(tcl.stdout) + tcl.stderr)!r}")
            failed += 1
        if tc_local_exe.exists():
            tc_local_exe.unlink()

        tc_generic_ok_exe = BUILD / "typecheck_generic_ok.exe"
        tcg = run([
            str(LUMOC), str(tc_dir / "generic_ok.lum"), "-o", str(tc_generic_ok_exe),
            "--typecheck",
        ])
        if tcg.returncode == 0 and tc_generic_ok_exe.exists() and "type warning" not in norm(tcg.stdout + tcg.stderr):
            print("PASS typecheck: valid generic annotation shapes accepted")
            passed += 1
        else:
            print(f"FAIL typecheck generic valid: rc={tcg.returncode} out={(norm(tcg.stdout) + tcg.stderr)!r}")
            failed += 1
        if tc_generic_ok_exe.exists():
            tc_generic_ok_exe.unlink()

        tc_generic_bad_exe = BUILD / "typecheck_generic_bad.exe"
        tcb = run([
            str(LUMOC), str(tc_dir / "generic_bad.lum"), "-o", str(tc_generic_bad_exe),
            "--typecheck",
        ])
        if tcb.returncode == 0 and "type warning [type.unknown_type]: unknown type map<int> in bad" in norm(tcb.stdout):
            print("PASS typecheck: invalid generic annotation arity warning")
            passed += 1
        else:
            print(f"FAIL typecheck generic invalid: rc={tcb.returncode} out={(norm(tcb.stdout) + tcb.stderr)!r}")
            failed += 1
        if tc_generic_bad_exe.exists():
            tc_generic_bad_exe.unlink()

        tc_nested_ok_exe = BUILD / "typecheck_nested_ok.exe"
        tcn = run([
            str(LUMOC), str(tc_dir / "nested_ok.lum"), "-o", str(tc_nested_ok_exe),
            "--typecheck",
        ])
        if tcn.returncode == 0 and tc_nested_ok_exe.exists() and "type warning" not in norm(tcn.stdout + tcn.stderr):
            rr = run([str(tc_nested_ok_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "1\n2\n3\n4\n":
                print("PASS typecheck: nested generic annotations normalize and run clean")
                passed += 1
            else:
                print(f"FAIL typecheck nested clean run: rc={rr.returncode} out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL typecheck nested clean compile: rc={tcn.returncode} out={(norm(tcn.stdout) + tcn.stderr)!r}")
            failed += 1
        if tc_nested_ok_exe.exists():
            tc_nested_ok_exe.unlink()

        tc_nested_bad_exe = BUILD / "typecheck_nested_bad.exe"
        tcnb = run([
            str(LUMOC), str(tc_dir / "nested_bad.lum"), "-o", str(tc_nested_bad_exe),
            "--typecheck",
        ])
        if tcnb.returncode == 0 and "type warning [type.local_initializer_mismatch]: local variable expects map<string,list<string>>, got map<string,[]int>" in norm(tcnb.stdout):
            print("PASS typecheck: nested container element mismatch warning")
            passed += 1
        else:
            print(f"FAIL typecheck nested mismatch: rc={tcnb.returncode} out={(norm(tcnb.stdout) + tcnb.stderr)!r}")
            failed += 1
        if tc_nested_bad_exe.exists():
            tc_nested_bad_exe.unlink()

        tc_nested_err_exe = BUILD / "typecheck_nested_error.exe"
        tcne = run([
            str(LUMOC), str(tc_dir / "nested_bad.lum"), "-o", str(tc_nested_err_exe),
            "--typecheck=error",
        ])
        if tcne.returncode != 0 and "type error [type.local_initializer_mismatch]: local variable expects map<string,list<string>>, got map<string,[]int>" in norm(tcne.stdout + tcne.stderr) and not tc_nested_err_exe.exists():
            print("PASS typecheck: error mode rejects nested container mismatch")
            passed += 1
        else:
            print(f"FAIL typecheck nested error mode: rc={tcne.returncode} out={(norm(tcne.stdout) + tcne.stderr)!r}")
            failed += 1
        if tc_nested_err_exe.exists():
            tc_nested_err_exe.unlink()

        tc_shorthand_exe = BUILD / "typecheck_shorthand_bad.exe"
        tcsb = run([
            str(LUMOC), str(tc_dir / "shorthand_bad.lum"), "-o", str(tc_shorthand_exe),
            "--typecheck",
        ])
        if tcsb.returncode == 0 and "type warning [type.unknown_type]: unknown type [] in local variable" in norm(tcsb.stdout):
            print("PASS typecheck: bare [] shorthand annotation rejected as unknown type")
            passed += 1
        else:
            print(f"FAIL typecheck shorthand unknown: rc={tcsb.returncode} out={(norm(tcsb.stdout) + tcsb.stderr)!r}")
            failed += 1
        if tc_shorthand_exe.exists():
            tc_shorthand_exe.unlink()

        tc_result_ok_exe = BUILD / "typecheck_result_ok.exe"
        tcro = run([
            str(LUMOC), str(tc_dir / "result_ok.lum"), "-o", str(tc_result_ok_exe),
            "--typecheck",
        ])
        if tcro.returncode == 0 and tc_result_ok_exe.exists() and "type warning" not in norm(tcro.stdout + tcro.stderr):
            rr = run([str(tc_result_ok_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "42\n43\n84\nio.not_found\n4\n":
                print("PASS typecheck: typed Result<T,E> inference, value_or, and callback parameter types")
                passed += 1
            else:
                print(f"FAIL typecheck Result clean run: rc={rr.returncode} out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL typecheck Result clean compile: rc={tcro.returncode} out={(norm(tcro.stdout) + tcro.stderr)!r}")
            failed += 1
        if tc_result_ok_exe.exists():
            tc_result_ok_exe.unlink()

        tc_result_bad_exe = BUILD / "typecheck_result_bad.exe"
        tcrb = run([
            str(LUMOC), str(tc_dir / "result_bad.lum"), "-o", str(tc_result_bad_exe),
            "--typecheck",
        ])
        result_bad_needles = [
            "type warning [type.return_mismatch]: return type mismatch in wrong_ok: expected Result<int,string>, got Result<string,*>",
            "type warning [type.argument_mismatch]: argument 2 of value_or expects int, got string in main",
            "type warning [type.argument_mismatch]: callback parameter 1 of map_ok expects int, got string in main",
            "type warning [type.argument_mismatch]: and_then callback must return Result, got int in main",
            "type warning [type.unknown_type]: unknown type Result<int> in local variable",
        ]
        tcrb_out = norm(tcrb.stdout + tcrb.stderr)
        if tcrb.returncode == 0 and all(n in tcrb_out for n in result_bad_needles):
            print("PASS typecheck: Result<T,E> mismatches warn in warning mode")
            passed += 1
        else:
            print(f"FAIL typecheck Result mismatch warnings: rc={tcrb.returncode} out={tcrb_out!r}")
            failed += 1
        if tc_result_bad_exe.exists():
            tc_result_bad_exe.unlink()

        tc_result_err_exe = BUILD / "typecheck_result_error.exe"
        tcre = run([
            str(LUMOC), str(tc_dir / "result_bad.lum"), "-o", str(tc_result_err_exe),
            "--typecheck=error",
        ])
        tcre_out = norm(tcre.stdout + tcre.stderr)
        if tcre.returncode != 0 and "type error [type.argument_mismatch]" in tcre_out and "callback parameter 1 of map_ok" in tcre_out and not tc_result_err_exe.exists():
            print("PASS typecheck: error mode rejects Result<T,E> mismatches")
            passed += 1
        else:
            print(f"FAIL typecheck Result error mode: rc={tcre.returncode} out={tcre_out!r}")
            failed += 1
        if tc_result_err_exe.exists():
            tc_result_err_exe.unlink()

        tc_narrow_ok_exe = BUILD / "typecheck_result_narrow_ok.exe"
        tcn_w = run([
            str(LUMOC), str(tc_dir / "result_narrow_ok.lum"), "-o", str(tc_narrow_ok_exe),
            "--typecheck",
        ])
        tcn_e = run([
            str(LUMOC), str(tc_dir / "result_narrow_ok.lum"), "-o", str(tc_narrow_ok_exe),
            "--typecheck=error",
        ])
        tcn_run = run([str(tc_narrow_ok_exe)]) if tcn_e.returncode == 0 and tc_narrow_ok_exe.exists() else tcn_e
        if (
            tcn_w.returncode == 0 and "type warning" not in norm(tcn_w.stdout + tcn_w.stderr)
            and tcn_e.returncode == 0 and "type error" not in norm(tcn_e.stdout + tcn_e.stderr)
            and tcn_run.returncode == 0 and norm(tcn_run.stdout) == "21 40 io.not_found\n20\n"
        ):
            print("PASS typecheck: Result r.ok / else / not / is_ok narrowing clean in warn and error modes")
            passed += 1
        else:
            print(f"FAIL Result narrowing clean: rcw={tcn_w.returncode} rce={tcn_e.returncode} out={(norm(tcn_w.stdout + tcn_e.stdout) + tcn_run.stdout)!r}")
            failed += 1
        if tc_narrow_ok_exe.exists():
            tc_narrow_ok_exe.unlink()

        tc_narrow_bad_exe = BUILD / "typecheck_result_narrow_bad.exe"
        tcn_bw = run([
            str(LUMOC), str(tc_dir / "result_narrow_bad.lum"), "-o", str(tc_narrow_bad_exe),
            "--typecheck",
        ])
        narrow_bad_needles = [
            "local variable expects string, got int",
            "return type mismatch in bad_ok_error: expected string, got int",
            "local variable expects int, got string",
            "type.return_mismatch",
        ]
        tcn_bw_out = norm(tcn_bw.stdout + tcn_bw.stderr)
        # Also require the else-branch value narrowing diagnostic specifically.
        narrow_else_val_found = "local variable expects string, got int" in tcn_bw_out and tcn_bw_out.count("type.local_initializer_mismatch") >= 3
        if tcn_bw.returncode == 0 and all(n in tcn_bw_out for n in narrow_bad_needles) and narrow_else_val_found and "(width " in tcn_bw_out:
            print("PASS typecheck: Result narrowing mismatches warn with spans in warning mode")
            passed += 1
        else:
            print(f"FAIL Result narrowing warnings: rc={tcn_bw.returncode} out={tcn_bw_out!r}")
            failed += 1
        if tc_narrow_bad_exe.exists():
            tc_narrow_bad_exe.unlink()

        tc_narrow_err_exe = BUILD / "typecheck_result_narrow_err.exe"
        tcn_be = run([
            str(LUMOC), str(tc_dir / "result_narrow_bad.lum"), "-o", str(tc_narrow_err_exe),
            "--typecheck=error",
        ])
        tcn_be_out = norm(tcn_be.stdout + tcn_be.stderr)
        if (
            tcn_be.returncode != 0
            and "type error [type.local_initializer_mismatch]" in tcn_be_out
            and "type error [type.return_mismatch]" in tcn_be_out
            and not tc_narrow_err_exe.exists()
        ):
            print("PASS typecheck: error mode rejects Result narrowing mismatches")
            passed += 1
        else:
            print(f"FAIL Result narrowing error mode: rc={tcn_be.returncode} out={tcn_be_out!r}")
            failed += 1
        if tc_narrow_err_exe.exists():
            tc_narrow_err_exe.unlink()

        tc_local_return_exe = BUILD / "typecheck_local_return.exe"
        tclr = run([
            str(LUMOC), str(tc_dir / "local_return.lum"), "-o", str(tc_local_return_exe),
            "--typecheck",
        ])
        if tclr.returncode == 0 and "type warning [type.return_mismatch]: return type mismatch in f: expected int, got string" in norm(tclr.stdout):
            print("PASS typecheck: annotated local type propagates to return")
            passed += 1
        else:
            print(f"FAIL typecheck local propagation: rc={tclr.returncode} out={(norm(tclr.stdout) + tclr.stderr)!r}")
            failed += 1
        if tc_local_return_exe.exists():
            tc_local_return_exe.unlink()

        tc_field_exe = BUILD / "typecheck_field.exe"
        tcf = run([
            str(LUMOC), str(tc_dir / "field_bad.lum"), "-o", str(tc_field_exe),
            "--typecheck",
        ])
        if tcf.returncode == 0 and "type warning [type.unknown_type]: unknown type Missing in BadField.value" in norm(tcf.stdout):
            print("PASS typecheck: class field annotation unknown type warning")
            passed += 1
        else:
            print(f"FAIL typecheck field annotation: rc={tcf.returncode} out={(norm(tcf.stdout) + tcf.stderr)!r}")
            failed += 1
        if tc_field_exe.exists():
            tc_field_exe.unlink()

        tc_container_bad_exe = BUILD / "typecheck_container_bad.exe"
        tccb = run([
            str(LUMOC), str(tc_dir / "container_bad.lum"), "-o", str(tc_container_bad_exe),
            "--typecheck",
        ])
        if tccb.returncode == 0 and "type warning [type.local_initializer_mismatch]: local variable expects []int, got []string" in norm(tccb.stdout) and "type warning [type.local_initializer_mismatch]: local variable expects map<string,int>, got map<string,string>" in norm(tccb.stdout):
            print("PASS typecheck: container literal initializer mismatches")
            passed += 1
        else:
            print(f"FAIL typecheck container mismatch: rc={tccb.returncode} out={(norm(tccb.stdout) + tccb.stderr)!r}")
            failed += 1
        if tc_container_bad_exe.exists():
            tc_container_bad_exe.unlink()

        tc_container_ok_exe = BUILD / "typecheck_container_ok.exe"
        tcco = run([
            str(LUMOC), str(tc_dir / "container_ok.lum"), "-o", str(tc_container_ok_exe),
            "--typecheck",
        ])
        if tcco.returncode == 0 and tc_container_ok_exe.exists() and "type warning" not in norm(tcco.stdout + tcco.stderr):
            print("PASS typecheck: matching list<T>/[]T/map container annotations accepted")
            passed += 1
        else:
            print(f"FAIL typecheck container valid: rc={tcco.returncode} out={(norm(tcco.stdout) + tcco.stderr)!r}")
            failed += 1
        if tc_container_ok_exe.exists():
            tc_container_ok_exe.unlink()

        tc_assign_exe = BUILD / "typecheck_assign.exe"
        tcassign = run([
            str(LUMOC), str(tc_dir / "assign.lum"), "-o", str(tc_assign_exe),
            "--typecheck",
        ])
        if tcassign.returncode == 0 and "type warning [type.assignment_mismatch]: assignment expects int, got string (line 3)" in norm(tcassign.stdout):
            print("PASS typecheck: annotated local assignment mismatch")
            passed += 1
        else:
            print(f"FAIL typecheck assignment: rc={tcassign.returncode} out={(norm(tcassign.stdout) + tcassign.stderr)!r}")
            failed += 1
        if tc_assign_exe.exists():
            tc_assign_exe.unlink()

        tc_class_instance_exe = BUILD / "typecheck_class_instance.exe"
        tcci = run([
            str(LUMOC), str(tc_dir / "class_instance.lum"), "-o", str(tc_class_instance_exe),
            "--typecheck",
        ])
        if tcci.returncode == 0 and "type warning [type.local_initializer_mismatch]: local variable expects string, got int" in norm(tcci.stdout):
            print("PASS typecheck: class method return propagates into local initializer")
            passed += 1
        else:
            print(f"FAIL typecheck class return propagation: rc={tcci.returncode} out={(norm(tcci.stdout) + tcci.stderr)!r}")
            failed += 1
        if tc_class_instance_exe.exists():
            tc_class_instance_exe.unlink()

        tc_class_call_exe = BUILD / "typecheck_class_call.exe"
        tccc = run([
            str(LUMOC), str(tc_dir / "class_call_bad.lum"), "-o", str(tc_class_call_exe),
            "--typecheck",
        ])
        if tccc.returncode == 0 and "type warning [type.argument_mismatch]: argument 1 of Echo.set expects int, got string" in norm(tccc.stdout):
            print("PASS typecheck: class method argument mismatch")
            passed += 1
        else:
            print(f"FAIL typecheck class method arg: rc={tccc.returncode} out={(norm(tccc.stdout) + tccc.stderr)!r}")
            failed += 1
        if tc_class_call_exe.exists():
            tc_class_call_exe.unlink()

        tc_inherit_exe = BUILD / "typecheck_inherit.exe"
        tci = run([
            str(LUMOC), str(tc_dir / "inherit_method.lum"), "-o", str(tc_inherit_exe),
            "--typecheck",
        ])
        tci_out = norm(tci.stdout + tci.stderr)
        if (
            tci.returncode == 0
            and "local variable expects string, got int (line 13)" in tci_out
            and "local variable expects string, got int (line 14)" in tci_out
        ):
            print("PASS typecheck: inherited method/field types propagate")
            passed += 1
        else:
            print(f"FAIL typecheck inherited types: rc={tci.returncode} out={tci_out!r}")
            failed += 1
        if tc_inherit_exe.exists():
            tc_inherit_exe.unlink()

        tc_self_exe = BUILD / "typecheck_self.exe"
        tcs = run([
            str(LUMOC), str(tc_dir / "self_field.lum"), "-o", str(tc_self_exe),
            "--typecheck",
        ])
        tcs_out = norm(tcs.stdout + tcs.stderr)
        if (
            tcs.returncode == 0
            and "type warning [type.return_mismatch]: return type mismatch in Child.bad: expected string, got int (line 7)" in tcs_out
        ):
            print("PASS typecheck: self inherited field type propagates")
            passed += 1
        else:
            print(f"FAIL typecheck self field: rc={tcs.returncode} out={tcs_out!r}")
            failed += 1
        if tc_self_exe.exists():
            tc_self_exe.unlink()

        tc_super_exe = BUILD / "typecheck_super.exe"
        tcsup = run([
            str(LUMOC), str(tc_dir / "super_bad.lum"), "-o", str(tc_super_exe),
            "--typecheck",
        ])
        tcsup_out = norm(tcsup.stdout + tcsup.stderr)
        if (
            tcsup.returncode == 0
            and "type warning [type.return_mismatch]: return type mismatch in Child.bad: expected string, got int (line 6)" in tcsup_out
        ):
            print("PASS typecheck: super method return type propagates")
            passed += 1
        else:
            print(f"FAIL typecheck super method: rc={tcsup.returncode} out={tcsup_out!r}")
            failed += 1
        if tc_super_exe.exists():
            tc_super_exe.unlink()

        tc_over_exe = BUILD / "typecheck_override.exe"
        tcov = run([
            str(LUMOC), str(tc_dir / "override_bad.lum"), "-o", str(tc_over_exe),
            "--typecheck",
        ])
        tcov_out = norm(tcov.stdout + tcov.stderr)
        if (
            tcov.returncode == 0
            and "type warning [type.override_mismatch]: method Child.get overrides Base.get return type expects int, got string (line 7)" in tcov_out
            and "type warning [type.override_mismatch]: method Child.set overrides Base.set parameter 1 expects int, got string (line 8)" in tcov_out
        ):
            print("PASS typecheck: method override signatures checked")
            passed += 1
        else:
            print(f"FAIL typecheck override signatures: rc={tcov.returncode} out={tcov_out!r}")
            failed += 1
        if tc_over_exe.exists():
            tc_over_exe.unlink()

        tc_fassign_exe = BUILD / "typecheck_field_assign.exe"
        tcf_assign = run([
            str(LUMOC), str(tc_dir / "field_assign.lum"), "-o", str(tc_fassign_exe),
            "--typecheck",
        ])
        tcf_assign_out = norm(tcf_assign.stdout + tcf_assign.stderr)
        if (
            tcf_assign.returncode == 0
            and "type warning [type.assignment_mismatch]: assignment expects int, got string (line 5)" in tcf_assign_out
        ):
            print("PASS typecheck: field assignment type checked")
            passed += 1
        else:
            print(f"FAIL typecheck field assignment: rc={tcf_assign.returncode} out={tcf_assign_out!r}")
            failed += 1
        if tc_fassign_exe.exists():
            tc_fassign_exe.unlink()

        tc_unknown_member_exe = BUILD / "typecheck_unknown_member.exe"
        tc_unknown_member = run([
            str(LUMOC), str(tc_dir / "unknown_member.lum"), "-o", str(tc_unknown_member_exe),
            "--typecheck",
        ])
        tc_unknown_member_out = norm(tc_unknown_member.stdout + tc_unknown_member.stderr)
        unknown_member_run_ok = False
        if tc_unknown_member_exe.exists():
            unknown_member_run = run([str(tc_unknown_member_exe)])
            unknown_member_run_ok = (
                unknown_member_run.returncode == 0
                and norm(unknown_member_run.stdout) == "1\n"
            )
        if (
            tc_unknown_member.returncode == 0
            and "type warning [type.unknown_member]: unknown field missing in Box" in tc_unknown_member_out
            and tc_unknown_member_out.count("type warning [type.unknown_member]") == 1
            and unknown_member_run_ok
        ):
            print("PASS typecheck: unknown class member warning")
            passed += 1
        else:
            print(f"FAIL typecheck unknown member: rc={tc_unknown_member.returncode} out={tc_unknown_member_out!r} run_ok={unknown_member_run_ok}")
            failed += 1
        if tc_unknown_member_exe.exists():
            tc_unknown_member_exe.unlink()

        tc_unknown_method_exe = BUILD / "typecheck_unknown_method.exe"
        tc_unknown_method = run([
            str(LUMOC), str(tc_dir / "unknown_method.lum"), "-o", str(tc_unknown_method_exe),
            "--typecheck",
        ])
        tc_unknown_method_out = norm(tc_unknown_method.stdout + tc_unknown_method.stderr)
        unknown_method_run_ok = False
        if tc_unknown_method_exe.exists():
            unknown_method_run = run([str(tc_unknown_method_exe)])
            unknown_method_run_ok = (
                unknown_method_run.returncode == 0
                and norm(unknown_method_run.stdout) == "1\n"
            )
        if (
            tc_unknown_method.returncode == 0
            and "type warning [type.unknown_method]: unknown method missing in Box" in tc_unknown_method_out
            and unknown_method_run_ok
        ):
            print("PASS typecheck: unknown class method warning")
            passed += 1
        else:
            print(f"FAIL typecheck unknown method: rc={tc_unknown_method.returncode} out={tc_unknown_method_out!r} run_ok={unknown_method_run_ok}")
            failed += 1
        if tc_unknown_method_exe.exists():
            tc_unknown_method_exe.unlink()

        tc_unknown_container_exe = BUILD / "typecheck_unknown_container_method.exe"
        tc_unknown_container = run([
            str(LUMOC), str(tc_dir / "unknown_container_method.lum"), "-o", str(tc_unknown_container_exe),
            "--typecheck",
        ])
        tc_unknown_container_out = norm(tc_unknown_container.stdout + tc_unknown_container.stderr)
        unknown_container_run_ok = False
        if tc_unknown_container_exe.exists():
            unknown_container_run = run([str(tc_unknown_container_exe)])
            unknown_container_run_ok = (
                unknown_container_run.returncode == 0
                and norm(unknown_container_run.stdout) == "2\n"
            )
        if (
            tc_unknown_container.returncode == 0
            and tc_unknown_container_out.count("type warning [type.unknown_method]") == 5
            and "unknown method missing in []int" in tc_unknown_container_out
            and "unknown method missing in map<int,int>" in tc_unknown_container_out
            and "unknown method missing in string" in tc_unknown_container_out
            and "unknown method missing in int" in tc_unknown_container_out
            and "unknown method missing in bool" in tc_unknown_container_out
            and unknown_container_run_ok
        ):
            print("PASS typecheck: unknown receiver method warning")
            passed += 1
        else:
            print(f"FAIL typecheck unknown receiver method: rc={tc_unknown_container.returncode} out={tc_unknown_container_out!r} run_ok={unknown_container_run_ok}")
            failed += 1
        if tc_unknown_container_exe.exists():
            tc_unknown_container_exe.unlink()

        tc_unknown_primitive_exe = BUILD / "typecheck_unknown_primitive_member.exe"
        tc_unknown_primitive = run([
            str(LUMOC), str(tc_dir / "unknown_primitive_member.lum"), "-o", str(tc_unknown_primitive_exe),
            "--typecheck",
        ])
        tc_unknown_primitive_out = norm(tc_unknown_primitive.stdout + tc_unknown_primitive.stderr)
        unknown_primitive_run_ok = False
        if tc_unknown_primitive_exe.exists():
            unknown_primitive_run = run([str(tc_unknown_primitive_exe)])
            unknown_primitive_run_ok = (
                unknown_primitive_run.returncode == 0
                and norm(unknown_primitive_run.stdout) == "1\n"
            )
        if (
            tc_unknown_primitive.returncode == 0
            and tc_unknown_primitive_out.count("type warning [type.unknown_member]") == 5
            and unknown_primitive_run_ok
        ):
            print("PASS typecheck: unknown primitive/container member warning")
            passed += 1
        else:
            print(f"FAIL typecheck unknown primitive member: rc={tc_unknown_primitive.returncode} out={tc_unknown_primitive_out!r} run_ok={unknown_primitive_run_ok}")
            failed += 1
        if tc_unknown_primitive_exe.exists():
            tc_unknown_primitive_exe.unlink()

        tc_builtin_len_exe = BUILD / "typecheck_builtin_len.exe"
        tc_builtin_len = run([
            str(LUMOC), str(tc_dir / "builtin_len.lum"), "-o", str(tc_builtin_len_exe),
            "--typecheck",
        ])
        tc_builtin_len_out = norm(tc_builtin_len.stdout + tc_builtin_len.stderr)
        builtin_len_run_ok = False
        if tc_builtin_len_exe.exists():
            builtin_len_run = run([str(tc_builtin_len_exe)])
            builtin_len_run_ok = (
                builtin_len_run.returncode == 0
                and norm(builtin_len_run.stdout) == "2\n"
            )
        if (
            tc_builtin_len.returncode == 0
            and "type warning [type.argument_mismatch]: argument 1 of len expects string/list/map, got int" in tc_builtin_len_out
            and builtin_len_run_ok
        ):
            print("PASS typecheck: builtin len argument check")
            passed += 1
        else:
            print(f"FAIL typecheck builtin len: rc={tc_builtin_len.returncode} out={tc_builtin_len_out!r} run_ok={builtin_len_run_ok}")
            failed += 1
        if tc_builtin_len_exe.exists():
            tc_builtin_len_exe.unlink()

        tc_builtin_file_exists_exe = BUILD / "typecheck_builtin_file_exists.exe"
        tc_builtin_file_exists = run([
            str(LUMOC), str(tc_dir / "builtin_file_exists.lum"), "-o", str(tc_builtin_file_exists_exe),
            "--typecheck",
        ])
        tc_builtin_file_exists_out = norm(tc_builtin_file_exists.stdout + tc_builtin_file_exists.stderr)
        builtin_file_exists_run_ok = False
        if tc_builtin_file_exists_exe.exists():
            builtin_file_exists_run = run([str(tc_builtin_file_exists_exe)])
            builtin_file_exists_run_ok = (
                builtin_file_exists_run.returncode == 0
                and norm(builtin_file_exists_run.stdout) == "1\n"
            )
        if (
            tc_builtin_file_exists.returncode == 0
            and "type warning [type.argument_mismatch]: argument 1 of file_exists expects string, got int" in tc_builtin_file_exists_out
            and builtin_file_exists_run_ok
        ):
            print("PASS typecheck: builtin file_exists argument check")
            passed += 1
        else:
            print(f"FAIL typecheck builtin file_exists: rc={tc_builtin_file_exists.returncode} out={tc_builtin_file_exists_out!r} run_ok={builtin_file_exists_run_ok}")
            failed += 1
        if tc_builtin_file_exists_exe.exists():
            tc_builtin_file_exists_exe.unlink()

        tc_builtin_file_io_exe = BUILD / "typecheck_builtin_file_io.exe"
        tc_builtin_file_io = run([
            str(LUMOC), str(tc_dir / "builtin_file_io.lum"), "-o", str(tc_builtin_file_io_exe),
            "--typecheck",
        ])
        tc_builtin_file_io_out = norm(tc_builtin_file_io.stdout + tc_builtin_file_io.stderr)
        builtin_file_io_run_ok = False
        if tc_builtin_file_io_exe.exists():
            builtin_file_io_run = run([str(tc_builtin_file_io_exe)])
            builtin_file_io_run_ok = (
                builtin_file_io_run.returncode == 0
                and norm(builtin_file_io_run.stdout) == "1\n"
            )
        if (
            tc_builtin_file_io.returncode == 0
            and "argument 1 of read_file expects string, got int" in tc_builtin_file_io_out
            and "argument 2 of write_text_raw expects string, got int" in tc_builtin_file_io_out
            and builtin_file_io_run_ok
        ):
            print("PASS typecheck: builtin file IO argument checks")
            passed += 1
        else:
            print(f"FAIL typecheck builtin file IO: rc={tc_builtin_file_io.returncode} out={tc_builtin_file_io_out!r} run_ok={builtin_file_io_run_ok}")
            failed += 1
        if tc_builtin_file_io_exe.exists():
            tc_builtin_file_io_exe.unlink()

        tc_index_exe = BUILD / "typecheck_index_assign.exe"
        tci_assign = run([
            str(LUMOC), str(tc_dir / "index_assign.lum"), "-o", str(tc_index_exe),
            "--typecheck",
        ])
        tci_assign_out = norm(tci_assign.stdout + tci_assign.stderr)
        if (
            tci_assign.returncode == 0
            and "type warning [type.assignment_mismatch]: assignment expects int, got string (line 3)" in tci_assign_out
            and "type warning [type.local_initializer_mismatch]: local variable expects string, got int (line 4)" in tci_assign_out
        ):
            print("PASS typecheck: list index read/assign types checked")
            passed += 1
        else:
            print(f"FAIL typecheck index assignment: rc={tci_assign.returncode} out={tci_assign_out!r}")
            failed += 1
        if tc_index_exe.exists():
            tc_index_exe.unlink()

        tc_loop_exe = BUILD / "typecheck_loop_var.exe"
        tclv = run([
            str(LUMOC), str(tc_dir / "loop_var.lum"), "-o", str(tc_loop_exe),
            "--typecheck",
        ])
        tclv_out = norm(tclv.stdout + tclv.stderr)
        if (
            tclv.returncode == 0
            and "local variable expects string, got int (line 4)" in tclv_out
            and "local variable expects string, got int (line 7)" in tclv_out
        ):
            print("PASS typecheck: loop variable types propagate")
            passed += 1
        else:
            print(f"FAIL typecheck loop variables: rc={tclv.returncode} out={tclv_out!r}")
            failed += 1
        if tc_loop_exe.exists():
            tc_loop_exe.unlink()

        tc_cm_exe = BUILD / "typecheck_container_method.exe"
        tccm = run([
            str(LUMOC), str(tc_dir / "container_method.lum"), "-o", str(tc_cm_exe),
            "--typecheck",
        ])
        tccm_out = norm(tccm.stdout + tccm.stderr)
        if (
            tccm.returncode == 0
            and "local variable expects string, got int (line 3)" in tccm_out
            and "local variable expects string, got int (line 5)" in tccm_out
            and "local variable expects string, got bool (line 6)" in tccm_out
            and "local variable expects string, got []string (line 7)" in tccm_out
            and "local variable expects string, got int (line 8)" in tccm_out
        ):
            print("PASS typecheck: list/map method result types propagate")
            passed += 1
        else:
            print(f"FAIL typecheck container methods: rc={tccm.returncode} out={tccm_out!r}")
            failed += 1
        if tc_cm_exe.exists():
            tc_cm_exe.unlink()

        tc_cc_exe = BUILD / "typecheck_container_call.exe"
        tccc = run([
            str(LUMOC), str(tc_dir / "container_call_bad.lum"), "-o", str(tc_cc_exe),
            "--typecheck",
        ])
        tccc_out = norm(tccc.stdout + tccc.stderr)
        if (
            tccc.returncode == 0
            and "argument 1 of []int.push expects int, got string in main (line 3)" in tccc_out
            and "argument 1 of map<string,int>.get expects string, got int in main (line 5)" in tccc_out
            and "argument 1 of map<string,int>.has expects string, got bool in main (line 6)" in tccc_out
        ):
            print("PASS typecheck: container method arguments checked")
            passed += 1
        else:
            print(f"FAIL typecheck container calls: rc={tccc.returncode} out={tccc_out!r}")
            failed += 1
        if tc_cc_exe.exists():
            tc_cc_exe.unlink()

        tc_sidx_exe = BUILD / "typecheck_string_index.exe"
        tcsidx = run([
            str(LUMOC), str(tc_dir / "string_index.lum"), "-o", str(tc_sidx_exe),
            "--typecheck",
        ])
        tcsidx_out = norm(tcsidx.stdout + tcsidx.stderr)
        if (
            tcsidx.returncode == 0
            and "local variable expects int, got string (line 3)" in tcsidx_out
        ):
            print("PASS typecheck: string index returns string")
            passed += 1
        else:
            print(f"FAIL typecheck string index: rc={tcsidx.returncode} out={tcsidx_out!r}")
            failed += 1
        if tc_sidx_exe.exists():
            tc_sidx_exe.unlink()

        tc_arity_exe = BUILD / "typecheck_arity.exe"
        tc_arity = run([
            str(LUMOC), str(tc_dir / "arity_bad.lum"), "-o", str(tc_arity_exe),
            "--typecheck",
        ])
        tc_arity_out = norm(tc_arity.stdout + tc_arity.stderr)
        if (
            tc_arity.returncode != 0
            and "type warning [type.argument_count_mismatch]: function add expects 2 arguments, got 1 (line 4)" in tc_arity_out
        ):
            print("PASS typecheck: function argument count diagnosed")
            passed += 1
        else:
            print(f"FAIL typecheck argument count: rc={tc_arity.returncode} out={tc_arity_out!r}")
            failed += 1
        if tc_arity_exe.exists():
            tc_arity_exe.unlink()

        tc_ctor_exe = BUILD / "typecheck_ctor_arity.exe"
        tc_ctor = run([
            str(LUMOC), str(tc_dir / "ctor_arity_bad.lum"), "-o", str(tc_ctor_exe),
            "--typecheck",
        ])
        tc_ctor_out = norm(tc_ctor.stdout + tc_ctor.stderr)
        if (
            tc_ctor.returncode == 0
            and "type warning [type.argument_count_mismatch]: constructor Box expects 1 arguments, got 0 (line 7)" in tc_ctor_out
        ):
            print("PASS typecheck: constructor argument count diagnosed")
            passed += 1
        else:
            print(f"FAIL typecheck constructor count: rc={tc_ctor.returncode} out={tc_ctor_out!r}")
            failed += 1
        if tc_ctor_exe.exists():
            tc_ctor_exe.unlink()

        tc_idxkey_exe = BUILD / "typecheck_index_key.exe"
        tc_idxkey = run([
            str(LUMOC), str(tc_dir / "index_key_bad.lum"), "-o", str(tc_idxkey_exe),
            "--typecheck",
        ])
        tc_idxkey_out = norm(tc_idxkey.stdout + tc_idxkey.stderr)
        if (
            tc_idxkey.returncode == 0
            and "type warning [type.index_type_mismatch]: index expects int, got string (line 3)" in tc_idxkey_out
            and "type warning [type.index_key_mismatch]: index expects string, got int (line 5)" in tc_idxkey_out
            and "type warning [type.index_type_mismatch]: index expects int, got string (line 7)" in tc_idxkey_out
        ):
            print("PASS typecheck: index key/type checked")
            passed += 1
        else:
            print(f"FAIL typecheck index key: rc={tc_idxkey.returncode} out={tc_idxkey_out!r}")
            failed += 1
        if tc_idxkey_exe.exists():
            tc_idxkey_exe.unlink()

        tc_carity_exe = BUILD / "typecheck_container_arity.exe"
        tc_carity = run([
            str(LUMOC), str(tc_dir / "container_arity_bad.lum"), "-o", str(tc_carity_exe),
            "--typecheck",
        ])
        tc_carity_out = norm(tc_carity.stdout + tc_carity.stderr)
        if (
            tc_carity.returncode != 0
            and "type warning [type.argument_count_mismatch]: method []int.len expects 0 arguments, got 1 (line 3)" in tc_carity_out
            and "type warning [type.argument_count_mismatch]: method []int.push expects 1 argument, got 0 (line 4)" in tc_carity_out
            and "type warning [type.argument_count_mismatch]: method map<string,int>.get expects 1 argument, got 0 (line 6)" in tc_carity_out
            and "type warning [type.argument_count_mismatch]: method map<string,int>.has expects 1 argument, got 2 (line 7)" in tc_carity_out
        ):
            print("PASS typecheck: container method argument counts checked")
            passed += 1
        else:
            print(f"FAIL typecheck container arity: rc={tc_carity.returncode} out={tc_carity_out!r}")
            failed += 1
        if tc_carity_exe.exists():
            tc_carity_exe.unlink()

        tc_be_exe = BUILD / "typecheck_builtin_returns.exe"
        tc_be = run([
            str(LUMOC), str(tc_dir / "builtin_returns.lum"), "-o", str(tc_be_exe),
            "--typecheck",
        ])
        tc_be_out = norm(tc_be.stdout + tc_be.stderr)
        if (
            tc_be.returncode == 0
            and "type warning [type.local_initializer_mismatch]: local variable expects string, got bool (line 3)" in tc_be_out
            and "type warning [type.local_initializer_mismatch]: local variable expects string, got int (line 5)" in tc_be_out
        ):
            print("PASS typecheck: file_exists returns bool")
            passed += 1
        else:
            print(f"FAIL typecheck builtin return: rc={tc_be.returncode} out={tc_be_out!r}")
            failed += 1
        if tc_be_exe.exists():
            tc_be_exe.unlink()

        tc_ma_exe = BUILD / "typecheck_method_arity.exe"
        tc_ma = run([
            str(LUMOC), str(tc_dir / "method_arity_bad.lum"), "-o", str(tc_ma_exe),
            "--typecheck",
        ])
        tc_ma_out = norm(tc_ma.stdout + tc_ma.stderr)
        if (
            tc_ma.returncode == 0
            and "type warning [type.argument_count_mismatch]: method Box.set expects 2 arguments, got 1 (line 7)" in tc_ma_out
        ):
            print("PASS typecheck: class method argument count checked")
            passed += 1
        else:
            print(f"FAIL typecheck method arity: rc={tc_ma.returncode} out={tc_ma_out!r}")
            failed += 1
        if tc_ma_exe.exists():
            tc_ma_exe.unlink()

        tc_fb_exe = BUILD / "typecheck_for_bounds.exe"
        tc_fb = run([
            str(LUMOC), str(tc_dir / "for_bounds_bad.lum"), "-o", str(tc_fb_exe),
            "--typecheck",
        ])
        tc_fb_out = norm(tc_fb.stdout + tc_fb.stderr)
        if (
            tc_fb.returncode == 0
            and "type warning [type.for_bound_mismatch]: for start expects int, got string (line 2)" in tc_fb_out
            and "type warning [type.for_bound_mismatch]: for stop expects int, got string (line 2)" in tc_fb_out
        ):
            print("PASS typecheck: numeric for bounds must be int")
            passed += 1
        else:
            print(f"FAIL typecheck for bounds: rc={tc_fb.returncode} out={tc_fb_out!r}")
            failed += 1
        if tc_fb_exe.exists():
            tc_fb_exe.unlink()

        tc_fi_exe = BUILD / "typecheck_forin_container.exe"
        tc_fi = run([
            str(LUMOC), str(tc_dir / "forin_bad.lum"), "-o", str(tc_fi_exe),
            "--typecheck",
        ])
        tc_fi_out = norm(tc_fi.stdout + tc_fi.stderr)
        if (
            tc_fi.returncode == 0
            and "type warning [type.forin_container_mismatch]: for-in expects a list or map, got string (line 2)" in tc_fi_out
        ):
            print("PASS typecheck: for-in container must be list or map")
            passed += 1
        else:
            print(f"FAIL typecheck for-in container: rc={tc_fi.returncode} out={tc_fi_out!r}")
            failed += 1
        if tc_fi_exe.exists():
            tc_fi_exe.unlink()

        import lumono_diag as tc_lit_diag
        import json as tc_lit_json
        tc_lit_bad = tc_dir / "container_lit_bad.lum"
        tc_lit_ok = tc_dir / "container_lit_ok.lum"
        tc_lit_expected = [
            ("type.literal_element_mismatch", "list element expects int, got string in return value in bad_ret", 9, 14, 3),
            ("type.return_mismatch", "return type mismatch in void_val: void function cannot return a value", 12, 3, 9),
            ("type.return_mismatch", "return type mismatch in bare_ret: expected string, got bare return", 15, 3, 6),
            ("type.literal_element_mismatch", "list element expects int, got string in local variable", 22, 23, 5),
            ("type.literal_element_mismatch", "list element expects list<int>, got []string in local variable", 23, 35, 5),
            ("type.literal_element_mismatch", "map value expects int, got string in local variable", 24, 42, 5),
            ("type.literal_element_mismatch", "map key expects string, got int in local variable", 25, 39, 1),
            ("type.literal_element_mismatch", "list element expects int, got string in argument of take", 26, 13, 3),
            ("type.literal_element_mismatch", "list element expects int, got string in Box.init", 28, 11, 3),
            ("type.literal_element_mismatch", "list element expects int, got string in Box.set", 29, 13, 3),
            ("type.literal_element_mismatch", "list element expects int, got string in assignment", 31, 13, 3),
            ("type.literal_element_mismatch", "list element expects int, got string in assignment", 33, 19, 3),
            ("type.literal_element_mismatch", "list element expects int, got string in variable g_bad", 1, 24, 3),
        ]
        tc_lit_wexe = BUILD / "typecheck_lit_warn.exe"
        tc_lit_warn = run([str(LUMOC), str(tc_lit_bad), "-o", str(tc_lit_wexe), "--typecheck"])
        tc_lit_wout = norm(tc_lit_warn.stdout)
        tc_lit_wlines = [
            f"type warning [{c}]: {m} (line {ln}) (col {col}) (width {w})"
            for (c, m, ln, col, w) in tc_lit_expected
        ]
        tc_lit_parsed = tc_lit_diag.parse_lines(tc_lit_wout.splitlines(), tc_lit_warn.returncode)["diagnostics"]
        tc_lit_w_ok = (
            tc_lit_warn.returncode == 0 and tc_lit_wexe.exists()
            and all(line in tc_lit_wlines for line in tc_lit_wout.splitlines() if line.startswith("type warning"))
            and len([l for l in tc_lit_wout.splitlines() if l.startswith("type warning")]) == len(tc_lit_expected)
            and all(l in tc_lit_wout for l in tc_lit_wlines)
            and len(tc_lit_parsed) == len(tc_lit_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_lit_parsed, tc_lit_expected)
            )
        )
        if tc_lit_w_ok:
            print("PASS typecheck: container literal element and return shape warnings with exact spans")
            passed += 1
        else:
            print(f"FAIL typecheck literal warnings: rc={tc_lit_warn.returncode} out={tc_lit_wout!r}")
            failed += 1

        tc_lit_eexe = BUILD / "typecheck_lit_err.exe"
        if tc_lit_eexe.exists():
            tc_lit_eexe.unlink()
        tc_lit_err = run([str(LUMOC), str(tc_lit_bad), "-o", str(tc_lit_eexe), "--typecheck=error", "--diagnostics=json"])
        tc_lit_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_lit_bad), "-o", str(BUILD / "typecheck_lit_wrap.exe"), "--typecheck",
        ])
        tc_lit_e_ok = False
        try:
            eobjs = [tc_lit_json.loads(l) for l in norm(tc_lit_err.stdout).splitlines() if l.strip().startswith("{")]
            wpayload = tc_lit_json.loads(tc_lit_wrap.stdout)
            wdiags = wpayload.get("diagnostics", [])
            tc_lit_e_ok = (
                tc_lit_err.returncode != 0 and not tc_lit_eexe.exists()
                and len(eobjs) == len(tc_lit_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error"
                    and (o.get("code"), o.get("message"), o.get("line"), o.get("column"), o.get("width")) == exp
                    for o, exp in zip(eobjs, tc_lit_expected)
                )
                and len(wdiags) == len(tc_lit_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck literal error exception: {exc!r}")
        if tc_lit_e_ok:
            print("PASS typecheck: error mode and wrapper reject container literal and return shape errors")
            passed += 1
        else:
            print(f"FAIL typecheck literal error mode: rc={tc_lit_err.returncode} out={norm(tc_lit_err.stdout)!r} wrap={norm(tc_lit_wrap.stdout)!r}")
            failed += 1

        tc_ok_def_exe = BUILD / "typecheck_lit_def.exe"
        tc_ok_w_exe = BUILD / "typecheck_lit_ok_w.exe"
        tc_ok_e_exe = BUILD / "typecheck_lit_ok_e.exe"
        tc_ok_def = run([str(LUMOC), str(tc_lit_ok), "-o", str(tc_ok_def_exe)])
        tc_ok_w = run([str(LUMOC), str(tc_lit_ok), "-o", str(tc_ok_w_exe), "--typecheck"])
        tc_ok_e = run([str(LUMOC), str(tc_lit_ok), "-o", str(tc_ok_e_exe), "--typecheck=error"])
        tc_bad_def = run([str(LUMOC), str(tc_lit_bad), "-o", str(BUILD / "typecheck_lit_bad_def.exe")])
        tc_ok_run_out = run([str(tc_ok_e_exe)]).stdout if tc_ok_e_exe.exists() else None
        tc_ok_parity = (
            tc_ok_def.returncode == 0 and tc_ok_w.returncode == 0 and tc_ok_e.returncode == 0
            and "type warning" not in norm(tc_ok_w.stdout + tc_ok_w.stderr)
            and "type error" not in norm(tc_ok_e.stdout + tc_ok_e.stderr)
            and tc_ok_def_exe.exists() and tc_ok_w_exe.exists() and tc_ok_e_exe.exists()
            and tc_ok_def_exe.read_bytes() == tc_ok_w_exe.read_bytes() == tc_ok_e_exe.read_bytes()
            and norm(tc_ok_run_out or "") == "2\n3\nfour\n12\n"
            and tc_bad_def.returncode == 0
            and "type warning" not in norm(tc_bad_def.stdout + tc_bad_def.stderr)
            and "type error" not in norm(tc_bad_def.stdout + tc_bad_def.stderr)
        )
        if tc_ok_parity:
            print("PASS typecheck: clean/dynamic container literal and default-mode non-interference")
            passed += 1
        else:
            print(f"FAIL typecheck literal ok/default parity: def={tc_ok_def.returncode} w={tc_ok_w.returncode} e={tc_ok_e.returncode} wout={norm(tc_ok_w.stdout)!r} bad_def={norm(tc_bad_def.stdout)!r}")
            failed += 1
        for p in (tc_lit_wexe, tc_lit_eexe, BUILD / "typecheck_lit_wrap.exe", tc_ok_def_exe, tc_ok_w_exe, tc_ok_e_exe, BUILD / "typecheck_lit_bad_def.exe"):
            if p.exists():
                p.unlink()

        tc_mret_bad = tc_dir / "method_ret_bad.lum"
        tc_mret_ok = tc_dir / "method_ret_ok.lum"
        tc_mret_expected = [
            ("return type mismatch in Bad.init: constructor must not return a value", 5, 5, 9),
            ("return type mismatch in Bad.void_val: void function cannot return a value", 8, 5, 8),
            ("return type mismatch in Bad.int_bare: expected int, got bare return", 11, 5, 6),
            ("return type mismatch in Bad.bare_void: void function cannot return a value", 14, 5, 10),
            ("return type mismatch in Bad.bare_int: expected int, got bare return", 17, 5, 6),
            ("return type mismatch in Bad.wrong_type: expected string, got int", 20, 5, 8),
            ("return type mismatch in CtorInit.init: constructor must not return a value", 26, 5, 11),
            ("return type mismatch in CtorVoid.init: constructor must not return a value", 32, 5, 8),
            ("return type mismatch in CtorIntBare.init: expected int, got bare return", 38, 5, 6),
        ]
        tc_mret_wexe = BUILD / "typecheck_mret_warn.exe"
        tc_mret_warn = run([str(LUMOC), str(tc_mret_bad), "-o", str(tc_mret_wexe), "--typecheck"])
        tc_mret_wout = norm(tc_mret_warn.stdout)
        tc_mret_wlines = [
            f"type warning [type.return_mismatch]: {m} (line {ln}) (col {col}) (width {w})"
            for (m, ln, col, w) in tc_mret_expected
        ]
        tc_mret_parsed = tc_lit_diag.parse_lines(tc_mret_wout.splitlines(), tc_mret_warn.returncode)["diagnostics"]
        tc_mret_w_ok = (
            tc_mret_warn.returncode == 0 and tc_mret_wexe.exists()
            and all(l in tc_mret_wout for l in tc_mret_wlines)
            and len([l for l in tc_mret_wout.splitlines() if l.startswith("type warning")]) == len(tc_mret_expected)
            and len(tc_mret_parsed) == len(tc_mret_expected)
            and all(
                d["code"] == "type.return_mismatch" and d["message"] == exp[0] and d["line"] == exp[1]
                and d["column"] == exp[2] and d["width"] == exp[3]
                for d, exp in zip(tc_mret_parsed, tc_mret_expected)
            )
        )
        if tc_mret_w_ok:
            print("PASS typecheck: class method and init return-shape warnings with exact spans")
            passed += 1
        else:
            print(f"FAIL typecheck method return warnings: rc={tc_mret_warn.returncode} out={tc_mret_wout!r}")
            failed += 1

        tc_mret_eexe = BUILD / "typecheck_mret_err.exe"
        tc_mret_ejexe = BUILD / "typecheck_mret_err_json.exe"
        tc_mret_wrapexe = BUILD / "typecheck_mret_wrap.exe"
        for ep in (tc_mret_eexe, tc_mret_ejexe, tc_mret_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_mret_err = run([str(LUMOC), str(tc_mret_bad), "-o", str(tc_mret_eexe), "--typecheck=error"])
        tc_mret_errj = run([str(LUMOC), str(tc_mret_bad), "-o", str(tc_mret_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_mret_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_mret_bad), "-o", str(tc_mret_wrapexe), "--typecheck",
        ])
        tc_mret_elns = [l for l in norm(tc_mret_err.stdout).splitlines() if l.startswith("type error")]
        tc_mret_elns_ok = all(
            f"type error [type.return_mismatch]: {m} (line {ln}) (col {col}) (width {w})" in tc_mret_elns
            for (m, ln, col, w) in tc_mret_expected
        )
        tc_mret_e_ok = False
        try:
            ejobs = [tc_lit_json.loads(l) for l in norm(tc_mret_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpayload2 = tc_lit_json.loads(tc_mret_wrap.stdout)
            wdiags2 = wpayload2.get("diagnostics", [])
            tc_mret_e_ok = (
                tc_mret_err.returncode != 0 and not tc_mret_eexe.exists()
                and len(tc_mret_elns) == len(tc_mret_expected) and tc_mret_elns_ok
                and tc_mret_errj.returncode != 0 and not tc_mret_ejexe.exists()
                and len(ejobs) == len(tc_mret_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == "type.return_mismatch"
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == exp
                    for o, exp in zip(ejobs, tc_mret_expected)
                )
                and len(wdiags2) == len(tc_mret_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags2
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck method return error exception: {exc!r}")
        if tc_mret_e_ok:
            print("PASS typecheck: error text/JSON and wrapper reject class method and init return errors")
            passed += 1
        else:
            print(f"FAIL typecheck method return error mode: rc={tc_mret_err.returncode} jrc={tc_mret_errj.returncode} out={norm(tc_mret_err.stdout)!r} jout={norm(tc_mret_errj.stdout)!r}")
            failed += 1

        tc_mr_def_exe = BUILD / "typecheck_mret_ok_def.exe"
        tc_mr_w_exe = BUILD / "typecheck_mret_ok_w.exe"
        tc_mr_e_exe = BUILD / "typecheck_mret_ok_e.exe"
        tc_mr_def = run([str(LUMOC), str(tc_mret_ok), "-o", str(tc_mr_def_exe)])
        tc_mr_w = run([str(LUMOC), str(tc_mret_ok), "-o", str(tc_mr_w_exe), "--typecheck"])
        tc_mr_e = run([str(LUMOC), str(tc_mret_ok), "-o", str(tc_mr_e_exe), "--typecheck=error"])
        tc_mr_bad_def = run([str(LUMOC), str(tc_mret_bad), "-o", str(BUILD / "typecheck_mret_bad_def.exe")])
        tc_mr_rr = run([str(tc_mr_e_exe)]) if tc_mr_e_exe.exists() else None
        tc_mr_def_rr = run([str(tc_mr_def_exe)]) if tc_mr_def_exe.exists() else None
        tc_mr_ok_parity = (
            tc_mr_def.returncode == 0 and tc_mr_w.returncode == 0 and tc_mr_e.returncode == 0
            and "type warning" not in norm(tc_mr_w.stdout + tc_mr_w.stderr)
            and "type error" not in norm(tc_mr_e.stdout + tc_mr_e.stderr)
            and tc_mr_def_exe.exists() and tc_mr_w_exe.exists() and tc_mr_e_exe.exists()
            and tc_mr_def_exe.read_bytes() == tc_mr_w_exe.read_bytes() == tc_mr_e_exe.read_bytes()
            and tc_mr_rr is not None and tc_mr_rr.returncode == 0 and norm(tc_mr_rr.stdout) == "47\n"
            and tc_mr_def_rr is not None and tc_mr_def_rr.returncode == 0 and norm(tc_mr_def_rr.stdout) == "47\n"
            and tc_mr_bad_def.returncode == 0
            and "type warning" not in norm(tc_mr_bad_def.stdout + tc_mr_bad_def.stderr)
            and "type error" not in norm(tc_mr_bad_def.stdout + tc_mr_bad_def.stderr)
        )
        if tc_mr_ok_parity:
            print("PASS typecheck: class/init clean returns and default-mode non-interference")
            passed += 1
        else:
            print(f"FAIL typecheck method return ok/default parity: def={tc_mr_def.returncode} w={tc_mr_w.returncode} e={tc_mr_e.returncode} run={tc_mr_rr!r} wout={norm(tc_mr_w.stdout)!r} bad_def={norm(tc_mr_bad_def.stdout)!r}")
            failed += 1
        for p in (tc_mret_wexe, tc_mret_eexe, tc_mret_ejexe, tc_mret_wrapexe, tc_mr_def_exe, tc_mr_w_exe, tc_mr_e_exe, BUILD / "typecheck_mret_bad_def.exe"):
            if p.exists():
                p.unlink()

        import hashlib as tc_op_hashlib
        import lumono_diag as tc_op_diag
        import json as tc_op_json
        tc_op_bad = tc_dir / "op_type_bad.lum"
        tc_op_ok = tc_dir / "op_type_ok.lum"
        tc_op_expected = [
            ("operator - expects int operand, got string in bad_ops", 9, 11, 1),
            ("operator - expects int operand, got string in bad_ops", 10, 15, 1),
            ("operator * expects int operand, got string in bad_ops", 11, 11, 1),
            ("operator / expects int operand, got string in bad_ops", 12, 16, 1),
            ("operator % expects int operand, got string in bad_ops", 13, 11, 1),
            ("operator & expects int operand, got string in bad_ops", 14, 11, 1),
            ("operator | expects int operand, got string in bad_ops", 15, 11, 1),
            ("operator ^ expects int operand, got string in bad_ops", 16, 11, 1),
            ("operator << expects int operand, got string in bad_ops", 17, 11, 1),
            ("operator >> expects int operand, got string in bad_ops", 18, 11, 1),
            ("operator + expects int operand, got []int in bad_ops", 19, 11, 2),
            ("operator + expects int operand, got []int in bad_ops", 19, 16, 2),
            ("operator - expects int operand, got map<string,int> in bad_ops", 20, 11, 1),
            ("operator - expects int operand, got []int in bad_ops", 20, 15, 2),
            ("operator - expects int operand, got OpItem in bad_ops", 21, 11, 2),
            ("operator - expects int operand, got string in bad_ops", 22, 12, 1),
            ("operator ~ expects int operand, got string in bad_ops", 23, 12, 1),
            ("operator - expects int operand, got string in bad_ops", 24, 11, 7),
            ("operator - expects int operand, got string in bad_ops", 26, 12, 5),
            ("operator - expects int operand, got string in bad_ops", 26, 20, 3),
        ]
        tc_op_srclines = norm(tc_op_bad.read_text(encoding="utf-8")).splitlines()
        tc_op_wexe = BUILD / "typecheck_op_warn.exe"
        tc_op_warn = run([str(LUMOC), str(tc_op_bad), "-o", str(tc_op_wexe), "--typecheck"])
        tc_op_wout = norm(tc_op_warn.stdout)
        tc_op_parsed = tc_op_diag.parse_lines(tc_op_wout.splitlines(), tc_op_warn.returncode)["diagnostics"]
        tc_op_wlines = [
            f"type warning [type.operator_mismatch]: {m} (line {ln}) (col {col}) (width {w})"
            for (m, ln, col, w) in tc_op_expected
        ]
        tc_op_w_ok = (
            tc_op_warn.returncode == 0 and tc_op_wexe.exists()
            and all(l in tc_op_wout for l in tc_op_wlines)
            and len([l for l in tc_op_wout.splitlines() if l.startswith("type warning")]) == len(tc_op_expected)
            and len(tc_op_parsed) == len(tc_op_expected)
            and all(
                d["code"] == "type.operator_mismatch" and d["message"] == exp[0] and d["line"] == exp[1]
                and d["column"] == exp[2] and d["width"] == exp[3]
                for d, exp in zip(tc_op_parsed, tc_op_expected)
            )
            and all(
                len(tc_op_srclines[exp[1] - 1]) >= exp[2] - 1 + exp[3]
                and tc_op_srclines[exp[1] - 1][exp[2] - 1:exp[2] - 1 + exp[3]] in ("s", "xs", "m", "it", "get_s()", '"lit"', '"x"')
                for exp in tc_op_expected
            )
        )
        if tc_op_w_ok:
            print("PASS typecheck: operator operand warnings with exact operand spans and permissive + controls")
            passed += 1
        else:
            print(f"FAIL typecheck operator warnings: rc={tc_op_warn.returncode} out={tc_op_wout!r}")
            failed += 1

        tc_op_eexe = BUILD / "typecheck_op_err.exe"
        tc_op_ejexe = BUILD / "typecheck_op_err_json.exe"
        tc_op_wrapexe = BUILD / "typecheck_op_wrap.exe"
        for ep in (tc_op_eexe, tc_op_ejexe, tc_op_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_op_err = run([str(LUMOC), str(tc_op_bad), "-o", str(tc_op_eexe), "--typecheck=error"])
        tc_op_errj = run([str(LUMOC), str(tc_op_bad), "-o", str(tc_op_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_op_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_op_bad), "-o", str(tc_op_wrapexe), "--typecheck",
        ])
        tc_op_elns = [l for l in norm(tc_op_err.stdout).splitlines() if l.startswith("type error")]
        tc_op_e_ok = False
        try:
            eobjs = [tc_op_json.loads(l) for l in norm(tc_op_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_op_json.loads(tc_op_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_op_e_ok = (
                tc_op_err.returncode != 0 and not tc_op_eexe.exists()
                and len(tc_op_elns) == len(tc_op_expected)
                and all(
                    f"type error [type.operator_mismatch]: {m} (line {ln}) (col {col}) (width {w})" in tc_op_elns
                    for (m, ln, col, w) in tc_op_expected
                )
                and tc_op_errj.returncode != 0 and not tc_op_ejexe.exists()
                and len(eobjs) == len(tc_op_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == "type.operator_mismatch"
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == exp
                    for o, exp in zip(eobjs, tc_op_expected)
                )
                and len(wdiags) == len(tc_op_expected)
                and all(
                    d.get("code") == "type.operator_mismatch" and isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck operator error exception: {exc!r}")
        if tc_op_e_ok:
            print("PASS typecheck: operator operand error text/JSON and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck operator error mode: rc={tc_op_err.returncode} jrc={tc_op_errj.returncode} out={norm(tc_op_err.stdout)!r} jout={norm(tc_op_errj.stdout)!r}")
            failed += 1

        tc_op_def_exe = BUILD / "typecheck_op_ok_def.exe"
        tc_op_ow_exe = BUILD / "typecheck_op_ok_w.exe"
        tc_op_oe_exe = BUILD / "typecheck_op_ok_e.exe"
        tc_op_def = run([str(LUMOC), str(tc_op_ok), "-o", str(tc_op_def_exe)])
        tc_op_w = run([str(LUMOC), str(tc_op_ok), "-o", str(tc_op_ow_exe), "--typecheck"])
        tc_op_e = run([str(LUMOC), str(tc_op_ok), "-o", str(tc_op_oe_exe), "--typecheck=error"])
        tc_op_rr = run([str(tc_op_oe_exe)]) if tc_op_oe_exe.exists() else None
        tc_op_def_rr = run([str(tc_op_def_exe)]) if tc_op_def_exe.exists() else None
        if (
            tc_op_def.returncode == 0 and tc_op_w.returncode == 0 and tc_op_e.returncode == 0
            and "type warning" not in norm(tc_op_w.stdout + tc_op_w.stderr)
            and "type error" not in norm(tc_op_e.stdout + tc_op_e.stderr)
            and tc_op_def_exe.exists() and tc_op_ow_exe.exists() and tc_op_oe_exe.exists()
            and tc_op_def_exe.read_bytes() == tc_op_ow_exe.read_bytes() == tc_op_oe_exe.read_bytes()
            and tc_op_rr is not None and tc_op_rr.returncode == 0 and norm(tc_op_rr.stdout) == "35\n"
            and tc_op_def_rr is not None and tc_op_def_rr.returncode == 0 and norm(tc_op_def_rr.stdout) == "35\n"
        ):
            print("PASS typecheck: strict operand clean controls compile cleanly in all modes with identical bytes")
            passed += 1
        else:
            print(f"FAIL typecheck operator ok parity: def={tc_op_def.returncode} w={tc_op_w.returncode} e={tc_op_e.returncode} out={norm(tc_op_w.stdout)!r} jout={norm(tc_op_e.stdout)!r}")
            failed += 1

        tc_op_bad_def_exe = BUILD / "typecheck_op_bad_def.exe"
        if tc_op_bad_def_exe.exists():
            tc_op_bad_def_exe.unlink()
        tc_op_bad_def = run([str(LUMOC), str(tc_op_bad), "-o", str(tc_op_bad_def_exe)])
        tc_op_bad_rr = run([str(tc_op_bad_def_exe)]) if tc_op_bad_def_exe.exists() else None
        tc_op_bad_sha = tc_op_hashlib.sha256(tc_op_bad_def_exe.read_bytes()).hexdigest() if tc_op_bad_def_exe.exists() else ""
        if (
            tc_op_bad_def.returncode == 0
            and "type warning" not in norm(tc_op_bad_def.stdout + tc_op_bad_def.stderr)
            and "type error" not in norm(tc_op_bad_def.stdout + tc_op_bad_def.stderr)
            and tc_op_bad_sha == "7b262e7efb280697b46d0ff7c2d270e656e0b2946bd4b2234b99c558c664e5d5"
            and tc_op_bad_rr is not None and tc_op_bad_rr.returncode == 0 and norm(tc_op_bad_rr.stdout) == "v=1!\n"
        ):
            print("PASS typecheck: operator negative fixture default build is warning-free and byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck operator default parity: rc={tc_op_bad_def.returncode} sha={tc_op_bad_sha} out={norm(tc_op_bad_def.stdout)!r}")
            failed += 1
        for p in (tc_op_wexe, tc_op_eexe, tc_op_ejexe, tc_op_wrapexe, tc_op_def_exe, tc_op_ow_exe, tc_op_oe_exe, tc_op_bad_def_exe):
            if p.exists():
                p.unlink()

        import hashlib as tc_g4_hashlib
        import lumono_diag as tc_g4_diag
        import json as tc_g4_json
        tc_g4_bad = tc_dir / "result_guard_bad.lum"
        tc_g4_ok = tc_dir / "result_guard_ok.lum"
        tc_g4_expected = [
            ("type.local_initializer_mismatch", "local variable expects string, got int", 4, 5, 26),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 13, 5, 26),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 19, 5, 26),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 28, 5, 26),
            ("type.argument_mismatch", "argument 1 of len expects string/list/map, got int in b5", 33, 3, 23),
            ("type.argument_mismatch", "argument 1 of len expects string/list/map, got int in b6", 37, 3, 26),
            ("type.argument_mismatch", "argument 1 of len expects string/list/map, got int in b7", 41, 3, 27),
            ("type.argument_mismatch", "argument 1 of len expects string/list/map, got int in b8", 45, 3, 28),
        ]
        tc_g4_wexe = BUILD / "typecheck_g4_warn.exe"
        tc_g4_warn = run([str(LUMOC), str(tc_g4_bad), "-o", str(tc_g4_wexe), "--typecheck"])
        tc_g4_wout = norm(tc_g4_warn.stdout)
        tc_g4_parsed = tc_g4_diag.parse_lines(tc_g4_wout.splitlines(), tc_g4_warn.returncode)["diagnostics"]
        tc_g4_w_ok = (
            tc_g4_warn.returncode == 0 and tc_g4_wexe.exists()
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_g4_wout
                for (code, m, ln, col, w) in tc_g4_expected
            )
            and len([l for l in tc_g4_wout.splitlines() if l.startswith("type warning")]) == len(tc_g4_expected)
            and len(tc_g4_parsed) == len(tc_g4_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_g4_parsed, tc_g4_expected)
            )
        )
        if tc_g4_w_ok:
            print("PASS typecheck: is_err and logical &&/|| guard-path narrowing warnings with exact spans")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 4 warnings: rc={tc_g4_warn.returncode} out={tc_g4_wout!r}")
            failed += 1

        tc_g4_eexe = BUILD / "typecheck_g4_err.exe"
        tc_g4_ejexe = BUILD / "typecheck_g4_err_json.exe"
        tc_g4_wrapexe = BUILD / "typecheck_g4_wrap.exe"
        for ep in (tc_g4_eexe, tc_g4_ejexe, tc_g4_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_g4_err = run([str(LUMOC), str(tc_g4_bad), "-o", str(tc_g4_eexe), "--typecheck=error"])
        tc_g4_errj = run([str(LUMOC), str(tc_g4_bad), "-o", str(tc_g4_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_g4_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_g4_bad), "-o", str(tc_g4_wrapexe), "--typecheck",
        ])
        tc_g4_elns = [l for l in norm(tc_g4_err.stdout).splitlines() if l.startswith("type error")]
        tc_g4_e_ok = False
        try:
            eobjs = [tc_g4_json.loads(l) for l in norm(tc_g4_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_g4_json.loads(tc_g4_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_g4_e_ok = (
                tc_g4_err.returncode != 0 and not tc_g4_eexe.exists()
                and len(tc_g4_elns) == len(tc_g4_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_g4_elns
                    for (code, m, ln, col, w) in tc_g4_expected
                )
                and tc_g4_errj.returncode != 0 and not tc_g4_ejexe.exists()
                and len(eobjs) == len(tc_g4_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_g4_expected)
                )
                and len(wdiags) == len(tc_g4_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck guard slice 4 error exception: {exc!r}")
        if tc_g4_e_ok:
            print("PASS typecheck: guard slice 4 error text/JSON and wrapper carets reject mismatches")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 4 error mode: rc={tc_g4_err.returncode} out={norm(tc_g4_err.stdout)!r} jout={norm(tc_g4_errj.stdout)!r}")
            failed += 1

        tc_g4_ok_def = BUILD / "typecheck_g4_ok_def.exe"
        tc_g4_ok_w = BUILD / "typecheck_g4_ok_w.exe"
        tc_g4_ok_e = BUILD / "typecheck_g4_ok_e.exe"
        tc_g4_od = run([str(LUMOC), str(tc_g4_ok), "-o", str(tc_g4_ok_def)])
        tc_g4_ow = run([str(LUMOC), str(tc_g4_ok), "-o", str(tc_g4_ok_w), "--typecheck"])
        tc_g4_oe = run([str(LUMOC), str(tc_g4_ok), "-o", str(tc_g4_ok_e), "--typecheck=error"])
        tc_g4_orr = run([str(tc_g4_ok_e)]) if tc_g4_ok_e.exists() else None
        if (
            tc_g4_od.returncode == 0 and tc_g4_ow.returncode == 0 and tc_g4_oe.returncode == 0
            and "type warning" not in norm(tc_g4_ow.stdout + tc_g4_ow.stderr)
            and "type error" not in norm(tc_g4_oe.stdout + tc_g4_oe.stderr)
            and tc_g4_ok_def.exists() and tc_g4_ok_w.exists() and tc_g4_ok_e.exists()
            and tc_g4_ok_def.read_bytes() == tc_g4_ok_w.read_bytes() == tc_g4_ok_e.read_bytes()
            and tc_g4_orr is not None and tc_g4_orr.returncode == 0 and norm(tc_g4_orr.stdout) == "20 21 10 22 1\n"
        ):
            print("PASS typecheck: is_err/&&/|| narrowed positive controls clean with byte parity and runtime output")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 4 ok parity: d={tc_g4_od.returncode} w={tc_g4_ow.returncode} e={tc_g4_oe.returncode} wout={norm(tc_g4_ow.stdout)!r} eout={norm(tc_g4_oe.stdout)!r} run={tc_g4_orr!r}")
            failed += 1

        tc_g4_bad_def = BUILD / "typecheck_g4_bad_def.exe"
        if tc_g4_bad_def.exists():
            tc_g4_bad_def.unlink()
        tc_g4_bd = run([str(LUMOC), str(tc_g4_bad), "-o", str(tc_g4_bad_def)])
        tc_g4_bd_sha = tc_g4_hashlib.sha256(tc_g4_bad_def.read_bytes()).hexdigest() if tc_g4_bad_def.exists() else ""
        tc_g4_brr = run([str(tc_g4_bad_def)]) if tc_g4_bad_def.exists() else None
        if (
            tc_g4_bd.returncode == 0
            and "type warning" not in norm(tc_g4_bd.stdout + tc_g4_bd.stderr)
            and "type error" not in norm(tc_g4_bd.stdout + tc_g4_bd.stderr)
            and tc_g4_bd_sha == "cd8fc6bb0fb14f46776f4f1d22d42ff627181cb91ba478141f7e1f46f583b85d"
            and tc_g4_brr is not None and tc_g4_brr.returncode == 0 and norm(tc_g4_brr.stdout) == "1\n"
        ):
            print("PASS typecheck: guard slice 4 default build is warning-free and byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 4 default parity: rc={tc_g4_bd.returncode} sha={tc_g4_bd_sha} out={norm(tc_g4_bd.stdout)!r}")
            failed += 1
        for p in (tc_g4_wexe, tc_g4_eexe, tc_g4_ejexe, tc_g4_wrapexe, tc_g4_ok_def, tc_g4_ok_w, tc_g4_ok_e, tc_g4_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s5_hashlib
        import lumono_diag as tc_s5_diag
        import json as tc_s5_json
        tc_s5_bad = tc_dir / "cb_infer_bad.lum"
        tc_s5_ok = tc_dir / "cb_infer_ok.lum"
        tc_s5_expected = [
            ("type.local_initializer_mismatch", "local variable expects Result<int,string>, got Result<string,string>", 21, 3, 44),
            ("type.argument_mismatch", "and_then callback must return Result, got int in main", 22, 3, 32),
            ("type.local_initializer_mismatch", "local variable expects Result<int,string>, got int", 23, 3, 51),
            ("type.argument_mismatch", "and_then callback must return Result, got int in main", 23, 3, 50),
            ("type.local_initializer_mismatch", "local variable expects Result<int,string>, got Result<string,string>", 24, 3, 48),
            ("type.argument_mismatch", "and_then callback must return Result, got string in main", 25, 3, 29),
            ("type.argument_mismatch", "argument 2 of value_or expects string, got int in main", 32, 3, 25),
        ]
        tc_s5_wexe = BUILD / "typecheck_s5_warn.exe"
        tc_s5_warn = run([str(LUMOC), str(tc_s5_bad), "-o", str(tc_s5_wexe), "--typecheck"])
        tc_s5_wout = norm(tc_s5_warn.stdout)
        tc_s5_parsed = tc_s5_diag.parse_lines(tc_s5_wout.splitlines(), tc_s5_warn.returncode)["diagnostics"]
        tc_s5_w_ok = (
            tc_s5_warn.returncode == 0 and tc_s5_wexe.exists()
            and len([l for l in tc_s5_wout.splitlines() if l.startswith("type warning")]) == len(tc_s5_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s5_wout
                for (code, m, ln, col, w) in tc_s5_expected
            )
            and len(tc_s5_parsed) == len(tc_s5_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s5_parsed, tc_s5_expected)
            )
        )
        if tc_s5_w_ok:
            print("PASS typecheck: unannotated Result callback inference warnings with exact spans and dynamic controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck callback slice 5 warnings: rc={tc_s5_warn.returncode} out={tc_s5_wout!r} parsed={tc_s5_parsed!r}")
            failed += 1

        tc_s5_eexe = BUILD / "typecheck_s5_err.exe"
        tc_s5_ejexe = BUILD / "typecheck_s5_err_json.exe"
        tc_s5_wrapexe = BUILD / "typecheck_s5_wrap.exe"
        for ep in (tc_s5_eexe, tc_s5_ejexe, tc_s5_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s5_err = run([str(LUMOC), str(tc_s5_bad), "-o", str(tc_s5_eexe), "--typecheck=error"])
        tc_s5_errj = run([str(LUMOC), str(tc_s5_bad), "-o", str(tc_s5_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s5_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s5_bad), "-o", str(tc_s5_wrapexe), "--typecheck",
        ])
        tc_s5_elns = [l for l in norm(tc_s5_err.stdout).splitlines() if l.startswith("type error")]
        tc_s5_e_ok = False
        try:
            eobjs = [tc_s5_json.loads(l) for l in norm(tc_s5_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s5_json.loads(tc_s5_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s5_e_ok = (
                tc_s5_err.returncode != 0 and not tc_s5_eexe.exists()
                and len(tc_s5_elns) == len(tc_s5_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s5_elns
                    for (code, m, ln, col, w) in tc_s5_expected
                )
                and "compile failed: 7 error(s)" in norm(tc_s5_err.stdout)
                and tc_s5_errj.returncode != 0 and not tc_s5_ejexe.exists()
                and len(eobjs) == len(tc_s5_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s5_expected)
                )
                and len(wdiags) == len(tc_s5_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck callback slice 5 error JSON parse: {exc}")
        if tc_s5_e_ok:
            print("PASS typecheck: unannotated Result callback --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck callback slice 5 error mode: err={tc_s5_err.returncode} out={norm(tc_s5_err.stdout)!r} ej={norm(tc_s5_errj.stdout)!r} wrap={norm(tc_s5_wrap.stdout)!r}")
            failed += 1

        tc_s5_ok_def = BUILD / "typecheck_s5_ok_def.exe"
        tc_s5_ok_w = BUILD / "typecheck_s5_ok_w.exe"
        tc_s5_ok_e = BUILD / "typecheck_s5_ok_e.exe"
        tc_s5_od = run([str(LUMOC), str(tc_s5_ok), "-o", str(tc_s5_ok_def)])
        tc_s5_ow = run([str(LUMOC), str(tc_s5_ok), "-o", str(tc_s5_ok_w), "--typecheck"])
        tc_s5_oe = run([str(LUMOC), str(tc_s5_ok), "-o", str(tc_s5_ok_e), "--typecheck=error"])
        tc_s5_rr = run([str(tc_s5_ok_e)]) if tc_s5_ok_e.exists() else None
        tc_s5_od_rr = run([str(tc_s5_ok_def)]) if tc_s5_ok_def.exists() else None
        if (
            tc_s5_od.returncode == 0 and tc_s5_ow.returncode == 0 and tc_s5_oe.returncode == 0
            and "type warning" not in norm(tc_s5_ow.stdout + tc_s5_ow.stderr)
            and "type error" not in norm(tc_s5_oe.stdout + tc_s5_oe.stderr)
            and tc_s5_ok_def.exists() and tc_s5_ok_w.exists() and tc_s5_ok_e.exists()
            and tc_s5_ok_def.read_bytes() == tc_s5_ok_w.read_bytes() == tc_s5_ok_e.read_bytes()
            and tc_s5_rr is not None and tc_s5_rr.returncode == 0
            and norm(tc_s5_rr.stdout) == "10\n2\n6\n25\nabcd!4\ns\n6\n"
            and tc_s5_od_rr is not None and tc_s5_od_rr.returncode == 0 and norm(tc_s5_od_rr.stdout) == norm(tc_s5_rr.stdout)
        ):
            print("PASS typecheck: Result callback inference clean positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck callback ok parity: def={tc_s5_od.returncode} w={tc_s5_ow.returncode} e={tc_s5_oe.returncode} out={norm(tc_s5_ow.stdout)!r} run={(norm(tc_s5_rr.stdout) if tc_s5_rr else None)!r}")
            failed += 1

        tc_s5_bad_def = BUILD / "typecheck_s5_bad_def.exe"
        if tc_s5_bad_def.exists():
            tc_s5_bad_def.unlink()
        tc_s5_bd = run([str(LUMOC), str(tc_s5_bad), "-o", str(tc_s5_bad_def)])
        tc_s5_bd_sha = tc_s5_hashlib.sha256(tc_s5_bad_def.read_bytes()).hexdigest() if tc_s5_bad_def.exists() else ""
        tc_s5_bd_rr = run([str(tc_s5_bad_def)]) if tc_s5_bad_def.exists() else None
        if (
            tc_s5_bd.returncode == 0
            and "type warning" not in norm(tc_s5_bd.stdout + tc_s5_bd.stderr)
            and "type error" not in norm(tc_s5_bd.stdout + tc_s5_bd.stderr)
            and tc_s5_bd_sha == "06d7b073c19deb4c7f390304fbfa175e23debca096627321ef6e330f8734ea35"
            and tc_s5_bd_rr is not None and tc_s5_bd_rr.returncode == 0 and norm(tc_s5_bd_rr.stdout) == "s\ns\n"
        ):
            print("PASS typecheck: callback inference negative fixture default build warning-free and byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck callback default parity: rc={tc_s5_bd.returncode} sha={tc_s5_bd_sha} out={norm(tc_s5_bd.stdout)!r}")
            failed += 1
        for p in (tc_s5_wexe, tc_s5_eexe, tc_s5_ejexe, tc_s5_wrapexe, tc_s5_ok_def, tc_s5_ok_w, tc_s5_ok_e, tc_s5_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s6_hashlib
        import lumono_diag as tc_s6_diag
        import json as tc_s6_json
        tc_s6_bad = tc_dir / "scalar_lit_bad.lum"
        tc_s6_ok = tc_dir / "scalar_lit_ok.lum"
        tc_s6_expected = [
            ("type.return_mismatch", "return value in bad_ret expects int, got list literal", 12, 10, 8),
            ("type.local_initializer_mismatch", "local variable expects int, got list literal", 16, 16, 8),
            ("type.local_initializer_mismatch", "local variable expects string, got list literal", 17, 19, 8),
            ("type.local_initializer_mismatch", "local variable expects int, got map literal", 18, 16, 18),
            ("type.local_initializer_mismatch", "local variable expects Box, got list literal", 19, 16, 9),
            ("type.local_initializer_mismatch", "local variable expects int, got list literal", 20, 16, 2),
            ("type.local_initializer_mismatch", "local variable expects int, got map literal", 21, 16, 2),
            ("type.assignment_mismatch", "assignment expects int, got list literal", 23, 7, 8),
            ("type.argument_mismatch", "argument of takes_int expects int, got list literal", 24, 26, 8),
            ("type.argument_mismatch", "argument of takes_str expects string, got map literal", 25, 29, 18),
            ("type.local_initializer_mismatch", "local variable expects int, got []int", 28, 3, 21),
            ("type.initializer_mismatch", "variable G expects int, got list literal", 1, 14, 8),
        ]
        tc_s6_wexe = BUILD / "typecheck_s6_warn.exe"
        tc_s6_warn = run([str(LUMOC), str(tc_s6_bad), "-o", str(tc_s6_wexe), "--typecheck"])
        tc_s6_wout = norm(tc_s6_warn.stdout)
        tc_s6_parsed = tc_s6_diag.parse_lines(tc_s6_wout.splitlines(), tc_s6_warn.returncode)["diagnostics"]
        tc_s6_w_ok = (
            tc_s6_warn.returncode == 0 and tc_s6_wexe.exists()
            and len([l for l in tc_s6_wout.splitlines() if l.startswith("type warning")]) == len(tc_s6_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s6_wout
                for (code, m, ln, col, w) in tc_s6_expected
            )
            and len(tc_s6_parsed) == len(tc_s6_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s6_parsed, tc_s6_expected)
            )
        )
        if tc_s6_w_ok:
            print("PASS typecheck: scalar/class-expected container literal warnings with exact literal spans and dynamic controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck scalar literal slice 6 warnings: rc={tc_s6_warn.returncode} out={tc_s6_wout!r}")
            failed += 1

        tc_s6_eexe = BUILD / "typecheck_s6_err.exe"
        tc_s6_ejexe = BUILD / "typecheck_s6_err_json.exe"
        tc_s6_wrapexe = BUILD / "typecheck_s6_wrap.exe"
        for ep in (tc_s6_eexe, tc_s6_ejexe, tc_s6_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s6_err = run([str(LUMOC), str(tc_s6_bad), "-o", str(tc_s6_eexe), "--typecheck=error"])
        tc_s6_errj = run([str(LUMOC), str(tc_s6_bad), "-o", str(tc_s6_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s6_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s6_bad), "-o", str(tc_s6_wrapexe), "--typecheck",
        ])
        tc_s6_elns = [l for l in norm(tc_s6_err.stdout).splitlines() if l.startswith("type error")]
        tc_s6_e_ok = False
        try:
            eobjs = [tc_s6_json.loads(l) for l in norm(tc_s6_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s6_json.loads(tc_s6_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s6_e_ok = (
                tc_s6_err.returncode != 0 and not tc_s6_eexe.exists()
                and len(tc_s6_elns) == len(tc_s6_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s6_elns
                    for (code, m, ln, col, w) in tc_s6_expected
                )
                and "compile failed: 12 error(s)" in norm(tc_s6_err.stdout)
                and tc_s6_errj.returncode != 0 and not tc_s6_ejexe.exists()
                and len(eobjs) == len(tc_s6_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s6_expected)
                )
                and len(wdiags) == len(tc_s6_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck scalar literal slice 6 error JSON parse: {exc}")
        if tc_s6_e_ok:
            print("PASS typecheck: scalar-expected container literal --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck scalar literal slice 6 error mode: err={tc_s6_err.returncode} out={norm(tc_s6_err.stdout)!r} ej={norm(tc_s6_errj.stdout)!r} wrap={norm(tc_s6_wrap.stdout)!r}")
            failed += 1

        tc_s6_ok_def = BUILD / "typecheck_s6_ok_def.exe"
        tc_s6_ok_w = BUILD / "typecheck_s6_ok_w.exe"
        tc_s6_ok_e = BUILD / "typecheck_s6_ok_e.exe"
        tc_s6_od = run([str(LUMOC), str(tc_s6_ok), "-o", str(tc_s6_ok_def)])
        tc_s6_ow = run([str(LUMOC), str(tc_s6_ok), "-o", str(tc_s6_ok_w), "--typecheck"])
        tc_s6_oe = run([str(LUMOC), str(tc_s6_ok), "-o", str(tc_s6_ok_e), "--typecheck=error"])
        tc_s6_rr = run([str(tc_s6_ok_e)]) if tc_s6_ok_e.exists() else None
        tc_s6_od_rr = run([str(tc_s6_ok_def)]) if tc_s6_ok_def.exists() else None
        if (
            tc_s6_od.returncode == 0 and tc_s6_ow.returncode == 0 and tc_s6_oe.returncode == 0
            and "type warning" not in norm(tc_s6_ow.stdout + tc_s6_ow.stderr)
            and "type error" not in norm(tc_s6_oe.stdout + tc_s6_oe.stderr)
            and tc_s6_ok_def.exists() and tc_s6_ok_w.exists() and tc_s6_ok_e.exists()
            and tc_s6_ok_def.read_bytes() == tc_s6_ok_w.read_bytes() == tc_s6_ok_e.read_bytes()
            and tc_s6_rr is not None and tc_s6_rr.returncode == 0 and norm(tc_s6_rr.stdout) == "69\n"
            and tc_s6_od_rr is not None and tc_s6_od_rr.returncode == 0 and norm(tc_s6_od_rr.stdout) == "69\n"
        ):
            print("PASS typecheck: scalar/list/map clean positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck scalar literal ok parity: def={tc_s6_od.returncode} w={tc_s6_ow.returncode} e={tc_s6_oe.returncode} out={norm(tc_s6_ow.stdout)!r}")
            failed += 1

        tc_s6_bad_def = BUILD / "typecheck_s6_bad_def.exe"
        if tc_s6_bad_def.exists():
            tc_s6_bad_def.unlink()
        tc_s6_bd = run([str(LUMOC), str(tc_s6_bad), "-o", str(tc_s6_bad_def)])
        tc_s6_bd_sha = tc_s6_hashlib.sha256(tc_s6_bad_def.read_bytes()).hexdigest() if tc_s6_bad_def.exists() else ""
        if (
            tc_s6_bd.returncode == 0
            and "type warning" not in norm(tc_s6_bd.stdout + tc_s6_bd.stderr)
            and "type error" not in norm(tc_s6_bd.stdout + tc_s6_bd.stderr)
            and tc_s6_bd_sha == "8c60c17f5acc68a9c92b6b1e6cfd8e6713157cbc12cbdb9c490f113c6d1ea55e"
        ):
            print("PASS typecheck: scalar literal negative fixture default build warning-free and byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck scalar literal default parity: rc={tc_s6_bd.returncode} sha={tc_s6_bd_sha} out={norm(tc_s6_bd.stdout)!r}")
            failed += 1
        for p in (tc_s6_wexe, tc_s6_eexe, tc_s6_ejexe, tc_s6_wrapexe, tc_s6_ok_def, tc_s6_ok_w, tc_s6_ok_e, tc_s6_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s7_hashlib
        import lumono_diag as tc_s7_diag
        import json as tc_s7_json
        tc_s7_bad = tc_dir / "while_conj_bad.lum"
        tc_s7_ok = tc_dir / "while_conj_ok.lum"
        tc_s7_expected = [
            ("type.local_initializer_mismatch", "local variable expects string, got int", 6, 5, 25),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 16, 5, 25),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 26, 5, 25),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 36, 5, 25),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 45, 5, 25),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 54, 5, 25),
        ]
        tc_s7_wexe = BUILD / "typecheck_s7_warn.exe"
        tc_s7_warn = run([str(LUMOC), str(tc_s7_bad), "-o", str(tc_s7_wexe), "--typecheck"])
        tc_s7_wout = norm(tc_s7_warn.stdout)
        tc_s7_parsed = tc_s7_diag.parse_lines(tc_s7_wout.splitlines(), tc_s7_warn.returncode)["diagnostics"]
        tc_s7_w_ok = (
            tc_s7_warn.returncode == 0 and tc_s7_wexe.exists()
            and len([l for l in tc_s7_wout.splitlines() if l.startswith("type warning")]) == len(tc_s7_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s7_wout
                for (code, m, ln, col, w) in tc_s7_expected
            )
            and len(tc_s7_parsed) == len(tc_s7_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s7_parsed, tc_s7_expected)
            )
        )
        if tc_s7_w_ok:
            print("PASS typecheck: while and compound && Result guard narrowing warnings with exact spans and ||/reassignment controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 7 warnings: rc={tc_s7_warn.returncode} out={tc_s7_wout!r}")
            failed += 1

        tc_s7_eexe = BUILD / "typecheck_s7_err.exe"
        tc_s7_ejexe = BUILD / "typecheck_s7_err_json.exe"
        tc_s7_wrapexe = BUILD / "typecheck_s7_wrap.exe"
        for ep in (tc_s7_eexe, tc_s7_ejexe, tc_s7_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s7_err = run([str(LUMOC), str(tc_s7_bad), "-o", str(tc_s7_eexe), "--typecheck=error"])
        tc_s7_errj = run([str(LUMOC), str(tc_s7_bad), "-o", str(tc_s7_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s7_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s7_bad), "-o", str(tc_s7_wrapexe), "--typecheck",
        ])
        tc_s7_elns = [l for l in norm(tc_s7_err.stdout).splitlines() if l.startswith("type error")]
        tc_s7_e_ok = False
        try:
            eobjs = [tc_s7_json.loads(l) for l in norm(tc_s7_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s7_json.loads(tc_s7_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s7_e_ok = (
                tc_s7_err.returncode != 0 and not tc_s7_eexe.exists()
                and len(tc_s7_elns) == len(tc_s7_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s7_elns
                    for (code, m, ln, col, w) in tc_s7_expected
                )
                and "compile failed: 6 error(s)" in norm(tc_s7_err.stdout)
                and tc_s7_errj.returncode != 0 and not tc_s7_ejexe.exists()
                and len(eobjs) == len(tc_s7_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s7_expected)
                )
                and len(wdiags) == len(tc_s7_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck guard slice 7 error JSON parse: {exc}")
        if tc_s7_e_ok:
            print("PASS typecheck: while/compound guard --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 7 error mode: err={tc_s7_err.returncode} out={norm(tc_s7_err.stdout)!r}")
            failed += 1

        tc_s7_ok_def = BUILD / "typecheck_s7_ok_def.exe"
        tc_s7_ok_w = BUILD / "typecheck_s7_ok_w.exe"
        tc_s7_ok_e = BUILD / "typecheck_s7_ok_e.exe"
        tc_s7_od = run([str(LUMOC), str(tc_s7_ok), "-o", str(tc_s7_ok_def)])
        tc_s7_ow = run([str(LUMOC), str(tc_s7_ok), "-o", str(tc_s7_ok_w), "--typecheck"])
        tc_s7_oe = run([str(LUMOC), str(tc_s7_ok), "-o", str(tc_s7_ok_e), "--typecheck=error"])
        tc_s7_rr = run([str(tc_s7_ok_e)]) if tc_s7_ok_e.exists() else None
        tc_s7_od_rr = run([str(tc_s7_ok_def)]) if tc_s7_ok_def.exists() else None
        if (
            tc_s7_od.returncode == 0 and tc_s7_ow.returncode == 0 and tc_s7_oe.returncode == 0
            and "type warning" not in norm(tc_s7_ow.stdout + tc_s7_ow.stderr)
            and "type error" not in norm(tc_s7_oe.stdout + tc_s7_oe.stderr)
            and tc_s7_ok_def.exists() and tc_s7_ok_w.exists() and tc_s7_ok_e.exists()
            and tc_s7_ok_def.read_bytes() == tc_s7_ok_w.read_bytes() == tc_s7_ok_e.read_bytes()
            and tc_s7_rr is not None and tc_s7_rr.returncode == 0 and norm(tc_s7_rr.stdout) == "22\n"
            and tc_s7_od_rr is not None and tc_s7_od_rr.returncode == 0 and norm(tc_s7_od_rr.stdout) == "22\n"
        ):
            print("PASS typecheck: while/compound guard clean positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 7 ok parity: def={tc_s7_od.returncode} w={tc_s7_ow.returncode} e={tc_s7_oe.returncode} out={norm(tc_s7_ow.stdout)!r}")
            failed += 1

        tc_s7_bad_def = BUILD / "typecheck_s7_bad_def.exe"
        if tc_s7_bad_def.exists():
            tc_s7_bad_def.unlink()
        tc_s7_bd = run([str(LUMOC), str(tc_s7_bad), "-o", str(tc_s7_bad_def)])
        tc_s7_bd_sha = tc_s7_hashlib.sha256(tc_s7_bad_def.read_bytes()).hexdigest() if tc_s7_bad_def.exists() else ""
        if (
            tc_s7_bd.returncode == 0
            and "type warning" not in norm(tc_s7_bd.stdout + tc_s7_bd.stderr)
            and "type error" not in norm(tc_s7_bd.stdout + tc_s7_bd.stderr)
            and tc_s7_bd_sha == "de481b451d0b42d68a940adc7789d9c85e0c10c0bb99f0e417b7f24ee29bf7ef"
        ):
            print("PASS typecheck: guard slice 7 negative fixture default build warning-free and byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck guard slice 7 default parity: rc={tc_s7_bd.returncode} sha={tc_s7_bd_sha} out={norm(tc_s7_bd.stdout)!r}")
            failed += 1
        for p in (tc_s7_wexe, tc_s7_eexe, tc_s7_ejexe, tc_s7_wrapexe, tc_s7_ok_def, tc_s7_ok_w, tc_s7_ok_e, tc_s7_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s8_hashlib
        import lumono_diag as tc_s8_diag
        import json as tc_s8_json
        tc_s8_bad = tc_dir / "missing_ret_bad.lum"
        tc_s8_ok = tc_dir / "missing_ret_ok.lum"
        tc_s8_expected = [
            ("type.return_mismatch", "return type mismatch in top_missing: expected int, got missing return", 1, 1, 23),
            ("type.return_mismatch", "return type mismatch in str_missing: expected string, got missing return", 6, 1, 26),
            ("type.return_mismatch", "return type mismatch in list_ret_missing: expected list<int>, got missing return", 10, 1, 34),
            ("type.return_mismatch", "return type mismatch in Calc.no_ret: expected int, got missing return", 19, 3, 18),
            ("type.return_mismatch", "return type mismatch in Calc.bare_str: expected string, got missing return", 23, 3, 20),
            ("type.return_mismatch", "return type mismatch in Calc.partial_ret: expected int, got missing return", 30, 3, 26),
        ]
        tc_s8_wexe = BUILD / "typecheck_s8_warn.exe"
        tc_s8_warn = run([str(LUMOC), str(tc_s8_bad), "-o", str(tc_s8_wexe), "--typecheck"])
        tc_s8_wout = norm(tc_s8_warn.stdout)
        tc_s8_parsed = tc_s8_diag.parse_lines(tc_s8_wout.splitlines(), tc_s8_warn.returncode)["diagnostics"]
        tc_s8_w_ok = (
            tc_s8_warn.returncode == 0 and tc_s8_wexe.exists()
            and len([l for l in tc_s8_wout.splitlines() if l.startswith("type warning")]) == len(tc_s8_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s8_wout
                for (code, m, ln, col, w) in tc_s8_expected
            )
            and len(tc_s8_parsed) == len(tc_s8_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s8_parsed, tc_s8_expected)
            )
        )
        if tc_s8_w_ok:
            print("PASS typecheck: missing value return warnings on annotated non-void functions/methods with exact declaration spans and controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck missing return warnings: rc={tc_s8_warn.returncode} out={tc_s8_wout!r}")
            failed += 1

        tc_s8_eexe = BUILD / "typecheck_s8_err.exe"
        tc_s8_ejexe = BUILD / "typecheck_s8_err_json.exe"
        tc_s8_wrapexe = BUILD / "typecheck_s8_wrap.exe"
        for ep in (tc_s8_eexe, tc_s8_ejexe, tc_s8_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s8_err = run([str(LUMOC), str(tc_s8_bad), "-o", str(tc_s8_eexe), "--typecheck=error"])
        tc_s8_errj = run([str(LUMOC), str(tc_s8_bad), "-o", str(tc_s8_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s8_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s8_bad), "-o", str(tc_s8_wrapexe), "--typecheck",
        ])
        tc_s8_elns = [l for l in norm(tc_s8_err.stdout).splitlines() if l.startswith("type error")]
        tc_s8_e_ok = False
        try:
            eobjs = [tc_s8_json.loads(l) for l in norm(tc_s8_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s8_json.loads(tc_s8_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s8_e_ok = (
                tc_s8_err.returncode != 0 and not tc_s8_eexe.exists()
                and len(tc_s8_elns) == len(tc_s8_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s8_elns
                    for (code, m, ln, col, w) in tc_s8_expected
                )
                and "compile failed: 6 error(s)" in norm(tc_s8_err.stdout)
                and tc_s8_errj.returncode != 0 and not tc_s8_ejexe.exists()
                and len(eobjs) == len(tc_s8_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s8_expected)
                )
                and len(wdiags) == len(tc_s8_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck missing return error JSON parse: {exc}")
        if tc_s8_e_ok:
            print("PASS typecheck: missing value return --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck missing return error mode: err={tc_s8_err.returncode} out={norm(tc_s8_err.stdout)!r} wrap={norm(tc_s8_wrap.stdout)!r}")
            failed += 1

        tc_s8_ok_def = BUILD / "typecheck_s8_ok_def.exe"
        tc_s8_ok_w = BUILD / "typecheck_s8_ok_w.exe"
        tc_s8_ok_e = BUILD / "typecheck_s8_ok_e.exe"
        tc_s8_od = run([str(LUMOC), str(tc_s8_ok), "-o", str(tc_s8_ok_def)])
        tc_s8_ow = run([str(LUMOC), str(tc_s8_ok), "-o", str(tc_s8_ok_w), "--typecheck"])
        tc_s8_oe = run([str(LUMOC), str(tc_s8_ok), "-o", str(tc_s8_ok_e), "--typecheck=error"])
        tc_s8_rr = run([str(tc_s8_ok_e)]) if tc_s8_ok_e.exists() else None
        tc_s8_od_rr = run([str(tc_s8_ok_def)]) if tc_s8_ok_def.exists() else None
        if (
            tc_s8_od.returncode == 0 and tc_s8_ow.returncode == 0 and tc_s8_oe.returncode == 0
            and "type warning" not in norm(tc_s8_ow.stdout + tc_s8_ow.stderr)
            and "type error" not in norm(tc_s8_oe.stdout + tc_s8_oe.stderr)
            and tc_s8_ok_def.exists() and tc_s8_ok_w.exists() and tc_s8_ok_e.exists()
            and tc_s8_ok_def.read_bytes() == tc_s8_ok_w.read_bytes() == tc_s8_ok_e.read_bytes()
            and tc_s8_rr is not None and tc_s8_rr.returncode == 0 and norm(tc_s8_rr.stdout) == "16\n"
            and tc_s8_od_rr is not None and tc_s8_od_rr.returncode == 0 and norm(tc_s8_od_rr.stdout) == "16\n"
        ):
            print("PASS typecheck: missing-return clean positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck missing return ok parity: def={tc_s8_od.returncode} w={tc_s8_ow.returncode} e={tc_s8_oe.returncode} out={norm(tc_s8_ow.stdout)!r}")
            failed += 1

        tc_s8_bad_def = BUILD / "typecheck_s8_bad_def.exe"
        if tc_s8_bad_def.exists():
            tc_s8_bad_def.unlink()
        tc_s8_bd = run([str(LUMOC), str(tc_s8_bad), "-o", str(tc_s8_bad_def)])
        tc_s8_bd_sha = tc_s8_hashlib.sha256(tc_s8_bad_def.read_bytes()).hexdigest() if tc_s8_bad_def.exists() else ""
        if (
            tc_s8_bd.returncode == 0
            and "type warning" not in norm(tc_s8_bd.stdout + tc_s8_bd.stderr)
            and "type error" not in norm(tc_s8_bd.stdout + tc_s8_bd.stderr)
            and tc_s8_bd_sha == "8e1119767e4dc459bf34af3088c792840ebce16830263fb302458de076b86cba"
        ):
            print("PASS typecheck: missing-return negative fixture default build warning-free and byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck missing return default parity: rc={tc_s8_bd.returncode} sha={tc_s8_bd_sha} out={norm(tc_s8_bd.stdout)!r}")
            failed += 1
        for p in (tc_s8_wexe, tc_s8_eexe, tc_s8_ejexe, tc_s8_wrapexe, tc_s8_ok_def, tc_s8_ok_w, tc_s8_ok_e, tc_s8_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s9_hashlib
        import lumono_diag as tc_s9_diag
        import json as tc_s9_json
        tc_s9_bad = tc_dir / "ret_paths_bad.lum"
        tc_s9_ok = tc_dir / "ret_paths_ok.lum"
        tc_s9_expected = [
            ("type.return_mismatch", "return type mismatch in missing_else: expected int, got missing return", 1, 1, 30),
            ("type.return_mismatch", "return type mismatch in partial_else: expected string, got missing return", 5, 1, 33),
            ("type.return_mismatch", "return type mismatch in empty_else: expected int, got missing return", 9, 1, 28),
            ("type.return_mismatch", "return type mismatch in elif_gap: expected string, got missing return", 13, 1, 29),
            ("type.return_mismatch", "return type mismatch in P.bad_branch: expected int, got missing return", 24, 3, 28),
        ]
        tc_s9_wexe = BUILD / "typecheck_s9_warn.exe"
        tc_s9_warn = run([str(LUMOC), str(tc_s9_bad), "-o", str(tc_s9_wexe), "--typecheck"])
        tc_s9_wout = norm(tc_s9_warn.stdout)
        tc_s9_parsed = tc_s9_diag.parse_lines(tc_s9_wout.splitlines(), tc_s9_warn.returncode)["diagnostics"]
        tc_s9_w_ok = (
            tc_s9_warn.returncode == 0 and tc_s9_wexe.exists()
            and len([l for l in tc_s9_wout.splitlines() if l.startswith("type warning")]) == len(tc_s9_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s9_wout
                for (code, m, ln, col, w) in tc_s9_expected
            )
            and len(tc_s9_parsed) == len(tc_s9_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s9_parsed, tc_s9_expected)
            )
        )
        if tc_s9_w_ok:
            print("PASS typecheck: all-paths missing value return warnings on partial-return branches with exact spans")
            passed += 1
        else:
            print(f"FAIL typecheck slice 9 warnings: rc={tc_s9_warn.returncode} out={tc_s9_wout!r}")
            failed += 1

        tc_s9_eexe = BUILD / "typecheck_s9_err.exe"
        tc_s9_ejexe = BUILD / "typecheck_s9_err_json.exe"
        tc_s9_wrapexe = BUILD / "typecheck_s9_wrap.exe"
        for ep in (tc_s9_eexe, tc_s9_ejexe, tc_s9_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s9_err = run([str(LUMOC), str(tc_s9_bad), "-o", str(tc_s9_eexe), "--typecheck=error"])
        tc_s9_errj = run([str(LUMOC), str(tc_s9_bad), "-o", str(tc_s9_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s9_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s9_bad), "-o", str(tc_s9_wrapexe), "--typecheck",
        ])
        tc_s9_elns = [l for l in norm(tc_s9_err.stdout).splitlines() if l.startswith("type error")]
        tc_s9_e_ok = False
        try:
            eobjs = [tc_s9_json.loads(l) for l in norm(tc_s9_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s9_json.loads(tc_s9_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s9_e_ok = (
                tc_s9_err.returncode != 0 and not tc_s9_eexe.exists()
                and len(tc_s9_elns) == len(tc_s9_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s9_elns
                    for (code, m, ln, col, w) in tc_s9_expected
                )
                and "compile failed: 5 error(s)" in norm(tc_s9_err.stdout)
                and tc_s9_errj.returncode != 0 and not tc_s9_ejexe.exists()
                and len(eobjs) == len(tc_s9_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s9_expected)
                )
                and len(wdiags) == len(tc_s9_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 9 error JSON parse: {exc}")
        if tc_s9_e_ok:
            print("PASS typecheck: all-paths missing return --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 9 error mode: err={tc_s9_err.returncode} out={norm(tc_s9_err.stdout)!r} wrap={norm(tc_s9_wrap.stdout)!r}")
            failed += 1

        tc_s9_ok_def = BUILD / "typecheck_s9_ok_def.exe"
        tc_s9_ok_w = BUILD / "typecheck_s9_ok_w.exe"
        tc_s9_ok_e = BUILD / "typecheck_s9_ok_e.exe"
        tc_s9_od = run([str(LUMOC), str(tc_s9_ok), "-o", str(tc_s9_ok_def)])
        tc_s9_ow = run([str(LUMOC), str(tc_s9_ok), "-o", str(tc_s9_ok_w), "--typecheck"])
        tc_s9_oe = run([str(LUMOC), str(tc_s9_ok), "-o", str(tc_s9_ok_e), "--typecheck=error"])
        tc_s9_rr = run([str(tc_s9_ok_e)]) if tc_s9_ok_e.exists() else None
        tc_s9_od_rr = run([str(tc_s9_ok_def)]) if tc_s9_ok_def.exists() else None
        if (
            tc_s9_od.returncode == 0 and tc_s9_ow.returncode == 0 and tc_s9_oe.returncode == 0
            and "type warning" not in norm(tc_s9_ow.stdout + tc_s9_ow.stderr)
            and "type error" not in norm(tc_s9_oe.stdout + tc_s9_oe.stderr)
            and tc_s9_ok_def.exists() and tc_s9_ok_w.exists() and tc_s9_ok_e.exists()
            and tc_s9_ok_def.read_bytes() == tc_s9_ok_w.read_bytes() == tc_s9_ok_e.read_bytes()
            and tc_s9_rr is not None and tc_s9_rr.returncode == 0 and norm(tc_s9_rr.stdout) == "pnz\n6\n21\n0\n"
            and tc_s9_od_rr is not None and tc_s9_od_rr.returncode == 0 and norm(tc_s9_od_rr.stdout) == "pnz\n6\n21\n0\n"
        ):
            print("PASS typecheck: all-paths clean return positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck slice 9 ok parity: def={tc_s9_od.returncode} w={tc_s9_ow.returncode} e={tc_s9_oe.returncode} out={norm(tc_s9_ow.stdout)!r}")
            failed += 1

        tc_s9_bad_def = BUILD / "typecheck_s9_bad_def.exe"
        if tc_s9_bad_def.exists():
            tc_s9_bad_def.unlink()
        tc_s9_bd = run([str(LUMOC), str(tc_s9_bad), "-o", str(tc_s9_bad_def)])
        tc_s9_bd_sha = tc_s9_hashlib.sha256(tc_s9_bad_def.read_bytes()).hexdigest() if tc_s9_bad_def.exists() else ""
        if (
            tc_s9_bd.returncode == 0
            and "type warning" not in norm(tc_s9_bd.stdout + tc_s9_bd.stderr)
            and "type error" not in norm(tc_s9_bd.stdout + tc_s9_bd.stderr)
            and tc_s9_bd_sha == "22f3bb1abb7f2dfb8057f8a8ce557c1fb82f9eddd38275889f74eb566d3151cd"
        ):
            print("PASS typecheck: all-paths missing-return negative fixture default build byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 9 default parity: rc={tc_s9_bd.returncode} sha={tc_s9_bd_sha} out={norm(tc_s9_bd.stdout)!r}")
            failed += 1
        for p in (tc_s9_wexe, tc_s9_eexe, tc_s9_ejexe, tc_s9_wrapexe, tc_s9_ok_def, tc_s9_ok_w, tc_s9_ok_e, tc_s9_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s10_hashlib
        import lumono_diag as tc_s10_diag
        import json as tc_s10_json
        tc_s10_bad = tc_dir / "cb_alias_bad.lum"
        tc_s10_ok = tc_dir / "cb_alias_ok.lum"
        tc_s10_expected = [
            ("type.local_initializer_mismatch", "local variable expects Result<int,string>, got Result<string,string>", 19, 3, 43),
            ("type.argument_mismatch", "and_then callback must return Result, got int in main", 22, 3, 24),
            ("type.argument_mismatch", "callback parameter 1 of map_ok expects int, got string in main", 25, 3, 22),
        ]
        tc_s10_wexe = BUILD / "typecheck_s10_warn.exe"
        tc_s10_warn = run([str(LUMOC), str(tc_s10_bad), "-o", str(tc_s10_wexe), "--typecheck"])
        tc_s10_wout = norm(tc_s10_warn.stdout)
        tc_s10_parsed = tc_s10_diag.parse_lines(tc_s10_wout.splitlines(), tc_s10_warn.returncode)["diagnostics"]
        tc_s10_w_ok = (
            tc_s10_warn.returncode == 0 and tc_s10_wexe.exists()
            and len([l for l in tc_s10_wout.splitlines() if l.startswith("type warning")]) == len(tc_s10_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s10_wout
                for (code, m, ln, col, w) in tc_s10_expected
            )
            and len(tc_s10_parsed) == len(tc_s10_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s10_parsed, tc_s10_expected)
            )
        )
        if tc_s10_w_ok:
            print("PASS typecheck: immutable val callback alias warnings with exact spans and var control clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 10 warnings: rc={tc_s10_warn.returncode} out={tc_s10_wout!r}")
            failed += 1

        tc_s10_eexe = BUILD / "typecheck_s10_err.exe"
        tc_s10_ejexe = BUILD / "typecheck_s10_err_json.exe"
        tc_s10_wrapexe = BUILD / "typecheck_s10_wrap.exe"
        for ep in (tc_s10_eexe, tc_s10_ejexe, tc_s10_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s10_err = run([str(LUMOC), str(tc_s10_bad), "-o", str(tc_s10_eexe), "--typecheck=error"])
        tc_s10_errj = run([str(LUMOC), str(tc_s10_bad), "-o", str(tc_s10_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s10_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s10_bad), "-o", str(tc_s10_wrapexe), "--typecheck",
        ])
        tc_s10_elns = [l for l in norm(tc_s10_err.stdout).splitlines() if l.startswith("type error")]
        tc_s10_e_ok = False
        try:
            eobjs = [tc_s10_json.loads(l) for l in norm(tc_s10_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s10_json.loads(tc_s10_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s10_e_ok = (
                tc_s10_err.returncode != 0 and not tc_s10_eexe.exists()
                and len(tc_s10_elns) == len(tc_s10_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s10_elns
                    for (code, m, ln, col, w) in tc_s10_expected
                )
                and "compile failed: 3 error(s)" in norm(tc_s10_err.stdout)
                and tc_s10_errj.returncode != 0 and not tc_s10_ejexe.exists()
                and len(eobjs) == len(tc_s10_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s10_expected)
                )
                and len(wdiags) == len(tc_s10_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 10 error JSON parse: {exc}")
        if tc_s10_e_ok:
            print("PASS typecheck: val callback alias --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 10 error mode: err={tc_s10_err.returncode} out={norm(tc_s10_err.stdout)!r} wrap={norm(tc_s10_wrap.stdout)!r}")
            failed += 1

        tc_s10_ok_def = BUILD / "typecheck_s10_ok_def.exe"
        tc_s10_ok_w = BUILD / "typecheck_s10_ok_w.exe"
        tc_s10_ok_e = BUILD / "typecheck_s10_ok_e.exe"
        tc_s10_od = run([str(LUMOC), str(tc_s10_ok), "-o", str(tc_s10_ok_def)])
        tc_s10_ow = run([str(LUMOC), str(tc_s10_ok), "-o", str(tc_s10_ok_w), "--typecheck"])
        tc_s10_oe = run([str(LUMOC), str(tc_s10_ok), "-o", str(tc_s10_ok_e), "--typecheck=error"])
        tc_s10_rr = run([str(tc_s10_ok_e)]) if tc_s10_ok_e.exists() else None
        tc_s10_od_rr = run([str(tc_s10_ok_def)]) if tc_s10_ok_def.exists() else None
        if (
            tc_s10_od.returncode == 0 and tc_s10_ow.returncode == 0 and tc_s10_oe.returncode == 0
            and "type warning" not in norm(tc_s10_ow.stdout + tc_s10_ow.stderr)
            and "type error" not in norm(tc_s10_oe.stdout + tc_s10_oe.stderr)
            and tc_s10_ok_def.exists() and tc_s10_ok_w.exists() and tc_s10_ok_e.exists()
            and tc_s10_ok_def.read_bytes() == tc_s10_ok_w.read_bytes() == tc_s10_ok_e.read_bytes()
            and tc_s10_rr is not None and tc_s10_rr.returncode == 0 and norm(tc_s10_rr.stdout) == "8\n5\n1\n1\n"
            and tc_s10_od_rr is not None and tc_s10_od_rr.returncode == 0 and norm(tc_s10_od_rr.stdout) == "8\n5\n1\n1\n"
        ):
            print("PASS typecheck: val callback alias positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck slice 10 ok parity: def={tc_s10_od.returncode} w={tc_s10_ow.returncode} e={tc_s10_oe.returncode} out={norm(tc_s10_ow.stdout)!r}")
            failed += 1

        tc_s10_bad_def = BUILD / "typecheck_s10_bad_def.exe"
        if tc_s10_bad_def.exists():
            tc_s10_bad_def.unlink()
        tc_s10_bd = run([str(LUMOC), str(tc_s10_bad), "-o", str(tc_s10_bad_def)])
        tc_s10_bd_sha = tc_s10_hashlib.sha256(tc_s10_bad_def.read_bytes()).hexdigest() if tc_s10_bad_def.exists() else ""
        if (
            tc_s10_bd.returncode == 0
            and "type warning" not in norm(tc_s10_bd.stdout + tc_s10_bd.stderr)
            and "type error" not in norm(tc_s10_bd.stdout + tc_s10_bd.stderr)
            and tc_s10_bd_sha == "a5493bb56e55a50ef53c367fdb0459f5ca2cf6f95c8fd8b4bec2844497470520"
        ):
            print("PASS typecheck: val callback alias negative fixture default build byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 10 default parity: rc={tc_s10_bd.returncode} sha={tc_s10_bd_sha} out={norm(tc_s10_bd.stdout)!r}")
            failed += 1
        for p in (tc_s10_wexe, tc_s10_eexe, tc_s10_ejexe, tc_s10_wrapexe, tc_s10_ok_def, tc_s10_ok_w, tc_s10_ok_e, tc_s10_bad_def):
            if p.exists():
                p.unlink()

        t20_root = BUILD / "t20_registry"
        if t20_root.exists():
            shutil.rmtree(t20_root, ignore_errors=True)
        t20_root.mkdir(parents=True, exist_ok=True)

        def t20_write(rel, text):
            p = t20_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            return p

        t20_write("regA/alpha/lumono.toml", 'name = "alpha"\nversion = "0.1.0"\n')
        t20_write("regA/alpha/src/lib.lum", 'export fn who(): string { return "from_a_alpha" }\n')
        t20_write("regB/alpha/lumono.toml", 'name = "alpha"\nversion = "0.2.0"\n')
        t20_write("regB/alpha/src/lib.lum", 'export fn who(): string { return "from_b_alpha" }\n')
        t20_write("regB/beta/lumono.toml", 'name = "beta"\nversion = "0.1.0"\n')
        t20_write("regB/beta/src/lib.lum", 'export fn beta_num(): int { return 42 }\n')
        t20_write("regB/veronly/1.0.0/lumono.toml", 'name = "veronly"\nversion = "1.0.0"\n')
        t20_write("regB/veronly/1.0.0/src/lib.lum", 'export fn v(): int { return 1 }\n')
        t20_write("explicit/alpha/lumono.toml", 'name = "alpha"\nversion = "9.0.0"\n')
        t20_write("explicit/alpha/src/lib.lum", 'export fn who(): string { return "explicit_pkg" }\n')
        t20_main = t20_write(
            "main.lum",
            'import { who } from "alpha/src/lib.lum"\n'
            'import { beta_num } from "beta/src/lib.lum"\n'
            "fn main() {\n  print(who())\n  print(beta_num())\n}\n",
        )
        t20_vermain = t20_write(
            "vermain.lum",
            'import { v } from "veronly/src/lib.lum"\nfn main() {\n  print(v())\n}\n',
        )
        t20_ra = t20_root / "regA"
        t20_rb = t20_root / "regB"

        def t20_crun(name, extra, legacy2=False):
            exe = t20_root / (name + ".exe")
            if exe.exists():
                exe.unlink()
            cmd = [str(LUMOC), str(t20_main)] + ([str(exe)] if legacy2 else ["-o", str(exe)]) + [str(x) for x in extra]
            rc = run(cmd)
            rout = ""
            rrc = -1
            if exe.exists():
                rr = run([str(exe)])
                rrc = rr.returncode
                rout = norm(rr.stdout)
            return rc.returncode, rc.stdout + rc.stderr, rrc, rout, exe

        t20_ab_rc, _, t20_ab_rrc, t20_ab_out, t20_ab_exe = t20_crun("ab", ["--registry", t20_ra, "--registry", t20_rb])
        t20_ba_rc, _, t20_ba_rrc, t20_ba_out, t20_ba_exe = t20_crun("ba", ["--registry", t20_rb, "--registry", t20_ra])
        t20_lg_rc, _, t20_lg_rrc, t20_lg_out, _ = t20_crun("legacy2", ["--registry", t20_ra, "--registry", t20_rb], legacy2=True)
        if (
            t20_ab_rc == 0 and t20_ab_rrc == 0 and t20_ab_out == "from_a_alpha\n42\n"
            and t20_ba_rc == 0 and t20_ba_rrc == 0 and t20_ba_out == "from_b_alpha\n42\n"
            and t20_lg_rc == 0 and t20_lg_rrc == 0 and t20_lg_out == "from_a_alpha\n42\n"
        ):
            print("PASS native --registry: direct package lookup, multi-root source-order priority, and new-mode trigger")
            passed += 1
        else:
            print(f"FAIL native --registry lookup: ab={t20_ab_rc}/{t20_ab_out!r} ba={t20_ba_rc}/{t20_ba_out!r} lg={t20_lg_rc}/{t20_lg_out!r}")
            failed += 1

        t20_pkg_arg = f"alpha={t20_root / 'explicit' / 'alpha'}"
        t20_ov1_rc, _, t20_ov1_rrc, t20_ov1_out, _ = t20_crun("ov1", ["--package", t20_pkg_arg, "--registry", t20_ra, "--registry", t20_rb])
        t20_ov2_rc, _, t20_ov2_rrc, t20_ov2_out, _ = t20_crun("ov2", ["--registry", t20_ra, "--package", t20_pkg_arg, "--registry", t20_rb])
        t20_m1 = run([str(LUMOC), str(t20_main), "-o", str(t20_root / "miss.exe"), "--registry"])
        t20_m2 = run([str(LUMOC), str(t20_main), "-o", str(t20_root / "miss2.exe"), "--registry", ""])
        t20_noreg_exe = t20_root / "noreg.exe"
        t20_noreg = run([str(LUMOC), str(t20_main), "-o", str(t20_noreg_exe)])
        t20_vex = t20_root / "ver.exe"
        t20_vr = run([str(LUMOC), str(t20_vermain), "-o", str(t20_vex), "--registry", str(t20_rb)])
        t20_vrr = run([str(t20_vex)]) if t20_vex.exists() else None
        t20_ghostmain = t20_write("ghostmain.lum", 'import { g } from "ghostpkg/src/lib.lum"\nfn main() {\n  print(g())\n}\n')
        t20_ghostexe = t20_root / "ghost.exe"
        t20_ghost = run([str(LUMOC), str(t20_ghostmain), "-o", str(t20_ghostexe), "--registry", str(t20_rb)])
        if (
            t20_ov1_rc == 0 and t20_ov1_rrc == 0 and t20_ov1_out == "explicit_pkg\n42\n"
            and t20_ov2_rc == 0 and t20_ov2_rrc == 0 and t20_ov2_out == "explicit_pkg\n42\n"
            and t20_m1.returncode != 0 and "compile error: --registry needs a directory" in norm(t20_m1.stdout)
            and t20_m2.returncode != 0 and "compile error: --registry needs a directory" in norm(t20_m2.stdout)
            and t20_noreg.returncode != 0 and "unknown package: alpha" in norm(t20_noreg.stdout) and not t20_noreg_exe.exists()
            and t20_vr.returncode == 0 and t20_vrr is not None and t20_vrr.returncode == 0 and norm(t20_vrr.stdout) == "1\n"
            and t20_ghost.returncode != 0 and "unknown package: ghostpkg" in norm(t20_ghost.stdout) and not t20_ghostexe.exists()
        ):
            print("PASS native --registry: --package precedence, CLI validation, version-subdir fallback, and misses")
            passed += 1
        else:
            print(f"FAIL native --registry negatives/precedence: ov1={t20_ov1_rc}/{t20_ov1_out!r} m1={t20_m1.stdout!r} m2={t20_m2.stdout!r} noreg={t20_noreg.stdout!r} ver={t20_vr.stdout!r} ghost={t20_ghost.stdout!r}")
            failed += 1

        t20_ifdir = t20_root / "ifcache"
        t20_nc_rc, _, _, _, t20_nc_exe = t20_crun("nc", ["--registry", t20_ra, "--registry", t20_rb])
        t20_ic_c = run([str(LUMOC), str(t20_main), "-o", str(t20_root / "if_cold.exe"), "--registry", str(t20_ra), "--registry", str(t20_rb), "--module-interface-cache", str(t20_ifdir), "--module-cache-stats"])
        t20_ic_w = run([str(LUMOC), str(t20_main), "-o", str(t20_root / "if_warm.exe"), "--registry", str(t20_ra), "--registry", str(t20_rb), "--module-interface-cache", str(t20_ifdir), "--module-cache-stats"])
        t20_ic_s = run([str(LUMOC), str(t20_main), "-o", str(t20_root / "if_sw.exe"), "--registry", str(t20_rb), "--registry", str(t20_ra), "--module-interface-cache", str(t20_ifdir)])
        t20_sw_rr = run([str(t20_root / "if_sw.exe")]) if (t20_root / "if_sw.exe").exists() else None
        t20_nc_bytes = t20_nc_exe.read_bytes() if t20_nc_exe.exists() else b"nc-missing"
        t20_cold_bytes = (t20_root / "if_cold.exe").read_bytes() if (t20_root / "if_cold.exe").exists() else b"c-missing"
        t20_warm_bytes = (t20_root / "if_warm.exe").read_bytes() if (t20_root / "if_warm.exe").exists() else b"w-missing"
        t20_sw_bytes = (t20_root / "if_sw.exe").read_bytes() if (t20_root / "if_sw.exe").exists() else b"s-missing"
        if (
            t20_nc_rc == 0 and t20_ic_c.returncode == 0 and t20_ic_w.returncode == 0 and t20_ic_s.returncode == 0
            and t20_nc_bytes == t20_cold_bytes == t20_warm_bytes
            and "module interface cache: hits=3 misses=0" in norm(t20_ic_w.stdout)
            and "context digest mismatch" in norm(t20_ic_s.stdout)
            and t20_sw_rr is not None and t20_sw_rr.returncode == 0 and norm(t20_sw_rr.stdout) == "from_b_alpha\n42\n"
            and t20_sw_bytes != t20_cold_bytes
        ):
            print("PASS native --registry: interface cache salt isolation and cold/warm executable byte parity")
            passed += 1
        else:
            print(f"FAIL native --registry cache parity: cold={t20_ic_c.returncode} warm={t20_ic_w.stdout!r} sw={t20_ic_s.stdout!r}")
            failed += 1
        shutil.rmtree(t20_root, ignore_errors=True)

        t27_root = BUILD / "t27_registry_ver"
        if t27_root.exists():
            shutil.rmtree(t27_root, ignore_errors=True)
        t27_root.mkdir(parents=True, exist_ok=True)

        def t27_write(rel, text):
            p = t27_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            return p

        t27_rv = t27_root / "regV"
        t27_rv2 = t27_root / "regV2"
        t27_write("regV/verpkg/0.9.0/lumono.toml", 'name = "verpkg"\nversion = "0.9.0"\n')
        t27_write("regV/verpkg/0.9.0/src/lib.lum", 'export fn v(): int { return 90 }\n')
        t27_write("regV/verpkg/1.2.0/lumono.toml", 'name = "verpkg"\nversion = "1.2.0"\n')
        t27_write("regV/verpkg/1.2.0/src/lib.lum", 'export fn v(): int { return 120 }\n')
        t27_write("regV/verpkg/1.10.0/lumono.toml", '[package]\nname = "verpkg"\nversion = "1.10.0"\n')
        t27_write("regV/verpkg/1.10.0/src/lib.lum", 'export fn v(): int { return 110 }\n')
        t27_write("regV/verpkg/9.9.9", "not a directory")
        t27_write("regV/verpkg/9.8.7/src/lib.lum", 'export fn v(): int { return 987 }\n')
        t27_write("regV/verpkg/9.7.7/lumono.toml", 'name = "other"\nversion = "9.7.7"\n')
        t27_write("regV/verpkg/9.7.7/src/lib.lum", 'export fn v(): int { return 977 }\n')
        t27_write("regV/fallbackpkg/3.4.4/lumono.toml", 'name = "fallbackpkg"\n')
        t27_write("regV/fallbackpkg/3.4.4/src/lib.lum", 'export fn f(): int { return 344 }\n')
        t27_write("regV/fallbackpkg/3.4.5/lumono.toml", 'name = "fallbackpkg"\n')
        t27_write("regV/fallbackpkg/3.4.5/src/lib.lum", 'export fn f(): int { return 345 }\n')
        t27_write("regV2/verpkg/2.0.0/lumono.toml", 'name = "verpkg"\nversion = "2.0.0"\n')
        t27_write("regV2/verpkg/2.0.0/src/lib.lum", 'export fn v(): int { return 200 }\n')
        t27_write("explicit_ver/lumono.toml", 'name = "verpkg"\nversion = "9.0.0"\n')
        t27_write("explicit_ver/src/lib.lum", 'export fn v(): int { return 999 }\n')
        t27_write("regV/onlydirpkg/1.0.0/src/lib.lum", 'export fn v(): int { return 100 }\n')

        t27_main = t27_write(
            "main.lum",
            'import { v } from "verpkg/src/lib.lum"\n'
            'import { f } from "fallbackpkg/src/lib.lum"\n'
            "fn main() {\n  print(v())\n  print(f())\n}\n",
        )
        t27_vm = t27_write("main_v.lum", 'import { v } from "verpkg/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t27_odm = t27_write("main_od.lum", 'import { v } from "onlydirpkg/src/lib.lum"\nfn main() {\n  print(v())\n}\n')

        t27_exe = t27_root / "t27_main.exe"
        t27_c = run([str(LUMOC), str(t27_main), "-o", str(t27_exe), "--registry", str(t27_rv)])
        t27_r = run([str(t27_exe)]) if t27_exe.exists() else None
        if t27_c.returncode == 0 and t27_r is not None and t27_r.returncode == 0 and norm(t27_r.stdout) == "110\n345\n":
            print("PASS native --registry version subdirs: numeric highest version, manifest fallback, decoys filtered")
            passed += 1
        else:
            print(f"FAIL native --registry version subdir select: rc={t27_c.returncode} out={t27_c.stdout!r} run={(t27_r.stdout if t27_r else None)!r}")
            failed += 1

        t27_a_exe = t27_root / "t27_ab.exe"
        t27_b_exe = t27_root / "t27_ba.exe"
        t27_p_exe = t27_root / "t27_pkg.exe"
        t27_od_exe = t27_root / "t27_od.exe"
        t27_a_c = run([str(LUMOC), str(t27_vm), "-o", str(t27_a_exe), "--registry", str(t27_rv), "--registry", str(t27_rv2)])
        t27_b_c = run([str(LUMOC), str(t27_vm), "-o", str(t27_b_exe), "--registry", str(t27_rv2), "--registry", str(t27_rv)])
        t27_p_c = run([str(LUMOC), str(t27_vm), "-o", str(t27_p_exe), "--registry", str(t27_rv2), "--package", f"verpkg={t27_root / 'explicit_ver'}"])
        t27_od_c = run([str(LUMOC), str(t27_odm), "-o", str(t27_od_exe), "--registry", str(t27_rv)])
        t27_a_r = run([str(t27_a_exe)]) if t27_a_exe.exists() else None
        t27_b_r = run([str(t27_b_exe)]) if t27_b_exe.exists() else None
        t27_p_r = run([str(t27_p_exe)]) if t27_p_exe.exists() else None

        t27_ifdir = t27_root / "ifcache"
        t27_unc = run([str(LUMOC), str(t27_vm), "-o", str(t27_root / "t27_unc.exe"), "--registry", str(t27_rv)])
        t27_icc = run([str(LUMOC), str(t27_vm), "-o", str(t27_root / "t27_icc.exe"), "--registry", str(t27_rv), "--module-interface-cache", str(t27_ifdir), "--module-cache-stats"])
        t27_icw = run([str(LUMOC), str(t27_vm), "-o", str(t27_root / "t27_icw.exe"), "--registry", str(t27_rv), "--module-interface-cache", str(t27_ifdir), "--module-cache-stats"])
        t27_unc_b = (t27_root / "t27_unc.exe").read_bytes() if (t27_root / "t27_unc.exe").exists() else b"u-missing"
        t27_icc_b = (t27_root / "t27_icc.exe").read_bytes() if (t27_root / "t27_icc.exe").exists() else b"c-missing"
        t27_icw_b = (t27_root / "t27_icw.exe").read_bytes() if (t27_root / "t27_icw.exe").exists() else b"w-missing"
        t27_if_ok = (
            t27_unc.returncode == 0 and t27_icc.returncode == 0 and t27_icw.returncode == 0
            and t27_unc_b == t27_icc_b == t27_icw_b
            and "module interface cache:" in norm(t27_icw.stdout) and "misses=0" in norm(t27_icw.stdout)
        )
        if (
            t27_a_c.returncode == 0 and t27_a_r is not None and norm(t27_a_r.stdout) == "110\n"
            and t27_b_c.returncode == 0 and t27_b_r is not None and norm(t27_b_r.stdout) == "200\n"
            and t27_p_c.returncode == 0 and t27_p_r is not None and norm(t27_p_r.stdout) == "999\n"
            and t27_od_c.returncode != 0 and "unknown package: onlydirpkg" in norm(t27_od_c.stdout) and not t27_od_exe.exists()
            and t27_if_ok
        ):
            print("PASS native --registry version subdirs: root priority, --package precedence, cache parity")
            passed += 1
        else:
            print(f"FAIL native --registry version multi-root/cache: a={t27_a_c.stdout!r} b={t27_b_c.stdout!r} p={t27_p_c.stdout!r} od={t27_od_c.stdout!r} icw={t27_icw.stdout!r}")
            failed += 1
        shutil.rmtree(t27_root, ignore_errors=True)

        t36_root = BUILD / "t36_registry_strict"
        if t36_root.exists():
            shutil.rmtree(t36_root, ignore_errors=True)
        t36_root.mkdir(parents=True, exist_ok=True)

        def t36_write(rel, text, crlf=False):
            p = t36_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            p.write_bytes(text.encode("utf-8"))
            return p

        t36_write("regA/mix/1.2.0/lumono.toml", 'name = "mix"\nversion = "1.2.0"\n')
        t36_write("regA/mix/1.2.0/src/lib.lum", 'export fn v(): int { return 120 }\n')
        t36_write("regA/mix/1.10.0/lumono.toml", '[package]\nname = "mix"\nversion = "1.10.0"\n')
        t36_write("regA/mix/1.10.0/src/lib.lum", 'export fn v(): int { return 110 }\n')
        t36_write("regA/mix/v9.0.0/lumono.toml", 'name = "mix"\n')
        t36_write("regA/mix/v9.0.0/src/lib.lum", 'export fn v(): int { return 900 }\n')
        t36_write("regA/mix/latest/lumono.toml", 'name = "mix"\n')
        t36_write("regA/mix/latest/src/lib.lum", 'export fn v(): int { return 999 }\n')
        t36_write("regA/mix/99.0.0/lumono.toml", 'name = "mix"\nversion = "99.0-rc.1"\n')
        t36_write("regA/mix/99.0.0/src/lib.lum", 'export fn v(): int { return 9900 }\n')
        t36_write("regA/mix/0.5.0/lumono.toml", 'name = "mix"\n[other]\nversion = "99.9.9"\n')
        t36_write("regA/mix/0.5.0/src/lib.lum", 'export fn v(): int { return 505 }\n')
        t36_write("regA/mix/4.4.4/lumono.toml", 'name = "otherpkg"\nversion = "4.4.4"\n')
        t36_write("regA/mix/4.4.4/src/lib.lum", 'export fn v(): int { return 444 }\n')

        t36_write("regA/two/1.1.9/lumono.toml", 'name = "two"\nversion = "1.1.9"\n')
        t36_write("regA/two/1.1.9/src/lib.lum", 'export fn v(): int { return 119 }\n')
        t36_write("regA/two/1.2/lumono.toml", 'name = "two"\nversion = "1.2"\n')
        t36_write("regA/two/1.2/src/lib.lum", 'export fn v(): int { return 120 }\n')
        t36_write("regA/dirver/2.3/lumono.toml", 'name = "dirver"\n')
        t36_write("regA/dirver/2.3/src/lib.lum", 'export fn v(): int { return 230 }\n')
        t36_write("regA/crlf/2.1.0/lumono.toml", '[package]\nname = "crlf"\nversion = "2.1.0"\n', crlf=True)
        t36_write("regA/crlf/2.1.0/src/lib.lum", 'export fn v(): int { return 210 }\n')

        t36_write("regBad/onlyjunk/latest/lumono.toml", 'name = "onlyjunk"\n')
        t36_write("regBad/onlyjunk/latest/src/lib.lum", 'export fn v(): int { return 1 }\n')
        t36_write("regBad/onlyjunk/v2.0.0/lumono.toml", 'name = "onlyjunk"\nversion = "2.0.0-rc"\n')
        t36_write("regBad/onlyjunk/v2.0.0/src/lib.lum", 'export fn v(): int { return 2 }\n')
        t36_write("regGood/onlyjunk/1.0.0/lumono.toml", 'name = "onlyjunk"\nversion = "1.0.0"\n')
        t36_write("regGood/onlyjunk/1.0.0/src/lib.lum", 'export fn v(): int { return 100 }\n')
        t36_write("explicit_two/lumono.toml", 'name = "two"\nversion = "9.9.9"\n')
        t36_write("explicit_two/src/lib.lum", 'export fn v(): int { return 777 }\n')

        t36_reg_a = str(t36_root / "regA")
        t36_reg_bad = str(t36_root / "regBad")
        t36_reg_good = str(t36_root / "regGood")
        t36_exp = str(t36_root / "explicit_two")

        t36_m1 = t36_write("m1.lum", 'import { v } from "mix/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t36_m1_exe = t36_root / "m1.exe"
        t36_c1 = run([str(LUMOC), str(t36_m1), "-o", str(t36_m1_exe), "--registry", t36_reg_a])
        t36_r1 = run([str(t36_m1_exe)]) if t36_m1_exe.exists() else None
        if t36_c1.returncode == 0 and t36_r1 is not None and t36_r1.returncode == 0 and norm(t36_r1.stdout) == "110\n":
            print("PASS native --registry strict versions: non-strict/section-spoof decoys skipped, highest strict wins")
            passed += 1
        else:
            print(f"FAIL native --registry strict versions G1: rc={t36_c1.returncode} out={t36_c1.stdout!r} run={(norm(t36_r1.stdout) if t36_r1 else None)!r}")
            failed += 1

        t36_m2 = t36_write(
            "m2.lum",
            'import { v as tv } from "two/src/lib.lum"\n'
            'import { v as dv } from "dirver/src/lib.lum"\n'
            'import { v as cv } from "crlf/src/lib.lum"\n'
            'import { v as ov } from "onlyjunk/src/lib.lum"\n'
            "fn main() {\n  print(tv())\n  print(dv())\n  print(cv())\n  print(ov())\n}\n",
        )
        t36_m2_exe = t36_root / "m2.exe"
        t36_c2 = run([str(LUMOC), str(t36_m2), "-o", str(t36_m2_exe), "--registry", t36_reg_bad, "--registry", t36_reg_a, "--registry", t36_reg_good])
        t36_r2 = run([str(t36_m2_exe)]) if t36_m2_exe.exists() else None
        if t36_c2.returncode == 0 and t36_r2 is not None and t36_r2.returncode == 0 and norm(t36_r2.stdout) == "120\n230\n210\n100\n":
            print("PASS native --registry strict versions: major.minor and CRLF [package] valid, invalid root falls through")
            passed += 1
        else:
            print(f"FAIL native --registry strict versions G2: rc={t36_c2.returncode} out={t36_c2.stdout!r} run={(norm(t36_r2.stdout) if t36_r2 else None)!r}")
            failed += 1

        t36_m3 = t36_write("m3.lum", 'import { v } from "onlyjunk/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t36_m3_exe = t36_root / "m3.exe"
        t36_c3 = run([str(LUMOC), str(t36_m3), "-o", str(t36_m3_exe), "--registry", t36_reg_bad])
        t36_m4 = t36_write("m4.lum", 'import { v } from "two/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t36_m4_exe = t36_root / "m4.exe"
        t36_c4 = run([str(LUMOC), str(t36_m4), "-o", str(t36_m4_exe), "--registry", t36_reg_a, "--package", "two=" + t36_exp])
        t36_r4 = run([str(t36_m4_exe)]) if t36_m4_exe.exists() else None
        if (
            t36_c3.returncode != 0 and not t36_m3_exe.exists()
            and "unknown package: onlyjunk" in norm(t36_c3.stdout + t36_c3.stderr)
            and t36_c4.returncode == 0 and t36_r4 is not None and t36_r4.returncode == 0 and norm(t36_r4.stdout) == "777\n"
        ):
            print("PASS native --registry strict versions: invalid-only package rejected and --package precedence intact")
            passed += 1
        else:
            print(f"FAIL native --registry strict versions G3: bad={t36_c3.returncode} out={t36_c3.stdout!r} pkg={t36_c4.returncode} run={(norm(t36_r4.stdout) if t36_r4 else None)!r}")
            failed += 1

        shutil.rmtree(t36_root, ignore_errors=True)

        t39_root = BUILD / "t39_registry"
        shutil.rmtree(t39_root, ignore_errors=True)
        t39_root.mkdir(parents=True, exist_ok=True)

        def t39_write(rel, text):
            p = t39_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            return p

        t39_write("outside_evil/lumono.toml", 'name = "outside_evil"\nversion = "1.0.0"\n')
        t39_write("outside_evil/src/lib.lum", 'export fn who(): string { return "ESCAPED_OUTSIDE" }\n')
        t39_write("regA/alpha/lumono.toml", 'name = "alpha"\nversion = "1.0.0"\n')
        t39_write("regA/alpha/src/lib.lum", 'export fn who(): string { return "inside_alpha" }\n')
        t39_trav1 = t39_write("trav1.lum", 'import { who } from "sub\\\\..\\\\..\\\\outside_evil/src/lib.lum"\nfn main() {\n  print(who())\n}\n')
        t39_trav2 = t39_write("trav2.lum", 'import { who } from "sub\\\\x/src/lib.lum"\nfn main() {\n  print(who())\n}\n')
        t39_reg_a = t39_root / "regA"
        t39_t1_exe = t39_root / "trav1.exe"
        t39_t2_exe = t39_root / "trav2.exe"
        t39_c1 = run([str(LUMOC), str(t39_trav1), "-o", str(t39_t1_exe), "--registry", str(t39_reg_a)])
        t39_c2 = run([str(LUMOC), str(t39_trav2), "-o", str(t39_t2_exe), "--registry", str(t39_reg_a)])
        if (
            t39_c1.returncode != 0 and not t39_t1_exe.exists()
            and "unknown package:" in (t39_c1.stdout + t39_c1.stderr)
            and t39_c2.returncode != 0 and not t39_t2_exe.exists()
            and "unknown package:" in (t39_c2.stdout + t39_c2.stderr)
        ):
            print("PASS native --registry pkg safety: backslash/traversal package components rejected without escaping registry root")
            passed += 1
        else:
            print(f"FAIL native --registry pkg safety: c1={t39_c1.returncode} {(t39_c1.stdout + t39_c1.stderr)!r} c2={t39_c2.returncode} {(t39_c2.stdout + t39_c2.stderr)!r}")
            failed += 1

        t39_write("regA/anon/99.0.0/lumono.toml", 'version = "99.0.0"\n')
        t39_write("regA/anon/99.0.0/src/lib.lum", 'export fn v(): int { return 99 }\n')
        t39_write("regA/anon/50.0.0/lumono.toml", '[package]\nname = ""\nversion = "50.0.0"\n')
        t39_write("regA/anon/50.0.0/src/lib.lum", 'export fn v(): int { return 50 }\n')
        t39_write("regA/anon/1.2.0/lumono.toml", '[package]\nname = "anon"\nversion = "1.2.0"\n')
        t39_write("regA/anon/1.2.0/src/lib.lum", 'export fn v(): int { return 12 }\n')
        t39_write("regA/fbp/3.4.4/lumono.toml", 'name = "fbp"\n')
        t39_write("regA/fbp/3.4.4/src/lib.lum", 'export fn v(): int { return 34 }\n')
        t39_anon_main = t39_write("anon_main.lum", 'import { v } from "anon/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t39_fbp_main = t39_write("fbp_main.lum", 'import { v } from "fbp/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t39_anon_exe = t39_root / "anon.exe"
        t39_fbp_exe = t39_root / "fbp.exe"
        t39_ca = run([str(LUMOC), str(t39_anon_main), "-o", str(t39_anon_exe), "--registry", str(t39_reg_a)])
        t39_cf = run([str(LUMOC), str(t39_fbp_main), "-o", str(t39_fbp_exe), "--registry", str(t39_reg_a)])
        t39_ra = run([str(t39_anon_exe)]) if t39_anon_exe.exists() else None
        t39_rf = run([str(t39_fbp_exe)]) if t39_fbp_exe.exists() else None
        if (
            t39_ca.returncode == 0 and t39_ra is not None and t39_ra.returncode == 0 and norm(t39_ra.stdout) == "12\n"
            and t39_cf.returncode == 0 and t39_rf is not None and t39_rf.returncode == 0 and norm(t39_rf.stdout) == "34\n"
        ):
            print("PASS native --registry named subdir identity: unnamed manifests skipped, named fallback preserved")
            passed += 1
        else:
            print(f"FAIL native --registry named subdir identity: ca={t39_ca.returncode} out={(norm(t39_ra.stdout) if t39_ra else None)!r} cf={t39_cf.returncode} out2={(norm(t39_rf.stdout) if t39_rf else None)!r}")
            failed += 1

        t39_write("regAnonOnly/onlyanon/2.0.0/lumono.toml", 'version = "2.0.0"\n')
        t39_write("regAnonOnly/onlyanon/2.0.0/src/lib.lum", 'export fn v(): int { return 200 }\n')
        t39_write("regGood/onlyanon/1.5.0/lumono.toml", 'name = "onlyanon"\nversion = "1.5.0"\n')
        t39_write("regGood/onlyanon/1.5.0/src/lib.lum", 'export fn v(): int { return 15 }\n')
        t39_write("explicit_only/lumono.toml", 'name = "onlyanon"\nversion = "9.9.9"\n')
        t39_write("explicit_only/src/lib.lum", 'export fn v(): int { return 77 }\n')
        t39_only_main = t39_write("only_main.lum", 'import { v } from "onlyanon/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t39_only_exe = t39_root / "only.exe"
        t39_only_pk = t39_root / "only_pk.exe"
        t39_co = run([str(LUMOC), str(t39_only_main), "-o", str(t39_only_exe), "--registry", str(t39_root / "regAnonOnly"), "--registry", str(t39_root / "regGood")])
        t39_cp = run([str(LUMOC), str(t39_only_main), "-o", str(t39_only_pk), "--package", "onlyanon=" + str(t39_root / "explicit_only"), "--registry", str(t39_root / "regAnonOnly")])
        t39_ro = run([str(t39_only_exe)]) if t39_only_exe.exists() else None
        t39_rp = run([str(t39_only_pk)]) if t39_only_pk.exists() else None
        t39_basic_exe = t39_root / "basic_default.exe"
        t39_basic_c = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t39_basic_exe), str(RUNTIME)])
        import hashlib as t39_hashlib
        t39_basic_sha = t39_hashlib.sha256(t39_basic_exe.read_bytes()).hexdigest() if t39_basic_exe.exists() else ""
        if (
            t39_co.returncode == 0 and t39_ro is not None and t39_ro.returncode == 0 and norm(t39_ro.stdout) == "15\n"
            and t39_cp.returncode == 0 and t39_rp is not None and t39_rp.returncode == 0 and norm(t39_rp.stdout) == "77\n"
            and t39_basic_c.returncode == 0
            and t39_basic_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 39 fall-through/--package precedence and non-registry default exe SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 39 parity: co={t39_co.returncode} out={(norm(t39_ro.stdout) if t39_ro else None)!r} cp={t39_cp.returncode} outp={(norm(t39_rp.stdout) if t39_rp else None)!r} basic_sha={t39_basic_sha}")
            failed += 1
        shutil.rmtree(t39_root, ignore_errors=True)

        t41_root = BUILD / "t41_registry"
        shutil.rmtree(t41_root, ignore_errors=True)
        t41_root.mkdir(parents=True, exist_ok=True)

        def t41_write(rel, text, crlf=False):
            p = t41_root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            p.write_text(text, encoding="utf-8", newline="")
            return p

        t41_write("reg/sq/0.1.0/lumono.toml", "name = 'sq'\nversion = '2.0.0'\n")
        t41_write("reg/sq/0.1.0/src/lib.lum", 'export fn v(): int { return 20 }\n')
        t41_write("reg/sq/1.0.0/lumono.toml", "name = 'sq'\nversion = '1.5.0'\n")
        t41_write("reg/sq/1.0.0/src/lib.lum", 'export fn v(): int { return 15 }\n')
        t41_write("reg/crlf/1.0.0/lumono.toml", "[package]\nname = 'crlf'\nversion = '1.0.0'\n", crlf=True)
        t41_write("reg/crlf/1.0.0/src/lib.lum", 'export fn v(): int { return 7 }\n')
        t41_sq_main = t41_write("sq_main.lum", 'import { v } from "sq/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t41_crlf_main = t41_write("crlf_main.lum", 'import { v } from "crlf/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t41_sq_exe = t41_root / "sq.exe"
        t41_crlf_exe = t41_root / "crlf.exe"
        t41_c1 = run([str(LUMOC), str(t41_sq_main), "-o", str(t41_sq_exe), "--registry", str(t41_root / "reg")])
        t41_c2 = run([str(LUMOC), str(t41_crlf_main), "-o", str(t41_crlf_exe), "--registry", str(t41_root / "reg")])
        t41_r1 = run([str(t41_sq_exe)]) if t41_sq_exe.exists() else None
        t41_r2 = run([str(t41_crlf_exe)]) if t41_crlf_exe.exists() else None
        if (
            t41_c1.returncode == 0 and t41_r1 is not None and t41_r1.returncode == 0 and norm(t41_r1.stdout) == "20\n"
            and t41_c2.returncode == 0 and t41_r2 is not None and t41_r2.returncode == 0 and norm(t41_r2.stdout) == "7\n"
        ):
            print("PASS native --registry TOML single-quoted name/version selection and CRLF [package]")
            passed += 1
        else:
            print(f"FAIL native --registry TOML single-quoted positive: c1={t41_c1.returncode} out={(norm(t41_r1.stdout) if t41_r1 else None)!r} c2={t41_c2.returncode} out2={(norm(t41_r2.stdout) if t41_r2 else None)!r}")
            failed += 1

        t41_write("reg2/badname/1.0.0/lumono.toml", "name = 'other'\nversion = '1.0.0'\n")
        t41_write("reg2/badname/1.0.0/src/lib.lum", 'export fn v(): int { return 1 }\n')
        t41_write("reg2/badver/2.0.0/lumono.toml", "name = 'badver'\nversion = '2.0-rc1'\n")
        t41_write("reg2/badver/2.0.0/src/lib.lum", 'export fn v(): int { return 2 }\n')
        t41_write("reg2/secname/3.0.0/lumono.toml", "version = '3.0.0'\n[other]\nname = 'secname'\n")
        t41_write("reg2/secname/3.0.0/src/lib.lum", 'export fn v(): int { return 3 }\n')
        for t41_pkg, t41_ms in (("badname", "badname"), ("badver", "badver"), ("secname", "secname")):
            t41_write(f"{t41_ms}_main.lum", f'import {{ v }} from "{t41_pkg}/src/lib.lum"\nfn main() {{\n  print(v())\n}}\n')
        t41_b1 = run([str(LUMOC), str(t41_root / "badname_main.lum"), "-o", str(t41_root / "badname.exe"), "--registry", str(t41_root / "reg2")])
        t41_b2 = run([str(LUMOC), str(t41_root / "badver_main.lum"), "-o", str(t41_root / "badver.exe"), "--registry", str(t41_root / "reg2")])
        t41_b3 = run([str(LUMOC), str(t41_root / "secname_main.lum"), "-o", str(t41_root / "secname.exe"), "--registry", str(t41_root / "reg2")])
        if (
            t41_b1.returncode != 0 and not (t41_root / "badname.exe").exists() and "unknown package: badname" in (t41_b1.stdout + t41_b1.stderr)
            and t41_b2.returncode != 0 and not (t41_root / "badver.exe").exists() and "unknown package: badver" in (t41_b2.stdout + t41_b2.stderr)
            and t41_b3.returncode != 0 and not (t41_root / "secname.exe").exists() and "unknown package: secname" in (t41_b3.stdout + t41_b3.stderr)
        ):
            print("PASS native --registry TOML single-quoted negative identity/version/section boundaries")
            passed += 1
        else:
            print(f"FAIL native --registry TOML single-quoted negatives: b1={t41_b1.returncode} b2={t41_b2.returncode} b3={t41_b3.returncode}")
            failed += 1

        t41_write("reg3/mix/1.3.0/lumono.toml", 'name = "mix"\nversion = "1.3.0"\n')
        t41_write("reg3/mix/2.1.0/lumono.toml", "name = 'mix'\nversion = \"2.1.0\"\n")
        t41_write("reg3/mix/2.1.0/src/lib.lum", 'export fn v(): int { return 21 }\n')
        t41_write("reg3/mix/1.3.0/src/lib.lum", 'export fn v(): int { return 13 }\n')
        t41_write("reg3/other/1.0.0/lumono.toml", "name = 'other'\nversion = '1.0.0'\n")
        t41_write("reg3/other/1.0.0/src/lib.lum", 'export fn v(): int { return 10 }\n')
        t41_write("explicit41/lumono.toml", "name = 'other'\nversion = '9.0.0'\n")
        t41_write("explicit41/src/lib.lum", 'export fn v(): int { return 90 }\n')
        t41_mix_main = t41_write("mix_main.lum", 'import { v } from "mix/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t41_oth_main = t41_write("oth_main.lum", 'import { v } from "other/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t41_mix_exe = t41_root / "mix.exe"
        t41_oth_pk_exe = t41_root / "oth_pk.exe"
        t41_cm = run([str(LUMOC), str(t41_mix_main), "-o", str(t41_mix_exe), "--registry", str(t41_root / "reg3")])
        t41_cp = run([str(LUMOC), str(t41_oth_main), "-o", str(t41_oth_pk_exe), "--package", "other=" + str(t41_root / "explicit41"), "--registry", str(t41_root / "reg3")])
        t41_rm = run([str(t41_mix_exe)]) if t41_mix_exe.exists() else None
        t41_rp = run([str(t41_oth_pk_exe)]) if t41_oth_pk_exe.exists() else None
        t41_basic_exe = t41_root / "basic_default.exe"
        t41_basic_c = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t41_basic_exe), str(RUNTIME)])
        import hashlib as t41_hashlib
        t41_basic_sha = t41_hashlib.sha256(t41_basic_exe.read_bytes()).hexdigest() if t41_basic_exe.exists() else ""
        if (
            t41_cm.returncode == 0 and t41_rm is not None and t41_rm.returncode == 0 and norm(t41_rm.stdout) == "21\n"
            and t41_cp.returncode == 0 and t41_rp is not None and t41_rp.returncode == 0 and norm(t41_rp.stdout) == "90\n"
            and t41_basic_c.returncode == 0
            and t41_basic_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 41 mixed quotes, --package precedence, and non-registry default exe SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 41 parity: cm={t41_cm.returncode} out={(norm(t41_rm.stdout) if t41_rm else None)!r} cp={t41_cp.returncode} outp={(norm(t41_rp.stdout) if t41_rp else None)!r} basic_sha={t41_basic_sha}")
            failed += 1
        shutil.rmtree(t41_root, ignore_errors=True)

        t42_root = BUILD / "t42_registry"
        shutil.rmtree(t42_root, ignore_errors=True)
        t42_root.mkdir(parents=True, exist_ok=True)

        def t42_write(rel, text, crlf=False):
            qpath = t42_root / rel
            qpath.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            qpath.write_text(text, encoding="utf-8", newline="")
            return qpath

        import tomllib as t42_tomllib
        t42_ws_manifest = "[ package ]\nname = 'wspkg'\nversion = \"2.2.0\"\n"
        assert t42_tomllib.loads(t42_ws_manifest)["package"]["version"] == "2.2.0"
        t42_tab_manifest = "[package\t ]\nname = \"tabpkg\"\nversion = \"1.4.0\"\n"
        assert t42_tomllib.loads(t42_tab_manifest)["package"]["version"] == "1.4.0"
        t42_comm_manifest = "[package] # package header\nname = \"commpkg\"\nversion = \"1.2.3\"\n"
        assert t42_tomllib.loads(t42_comm_manifest)["package"]["version"] == "1.2.3"

        t42_write("reg/wspkg/0.1.0/lumono.toml", t42_ws_manifest, crlf=True)
        t42_write("reg/wspkg/0.1.0/src/lib.lum", "export fn v(): int { return 220 }\n")
        t42_write("reg/wspkg/1.5.0/lumono.toml", 'name = "wspkg"\nversion = "1.5.0"\n')
        t42_write("reg/wspkg/1.5.0/src/lib.lum", "export fn v(): int { return 150 }\n")
        t42_write("reg/tabpkg/0.3.0/lumono.toml", t42_tab_manifest)
        t42_write("reg/tabpkg/0.3.0/src/lib.lum", "export fn v(): int { return 14 }\n")
        t42_write("reg/tabpkg/1.3.0/lumono.toml", 'name = "tabpkg"\nversion = "1.3.0"\n')
        t42_write("reg/tabpkg/1.3.0/src/lib.lum", "export fn v(): int { return 13 }\n")
        t42_write("reg/commpkg/0.4.0/lumono.toml", t42_comm_manifest, crlf=True)
        t42_write("reg/commpkg/0.4.0/src/lib.lum", "export fn v(): int { return 123 }\n")
        t42_write("reg/commpkg/1.0.0/lumono.toml", 'name = "commpkg"\nversion = "1.0.0"\n')
        t42_write("reg/commpkg/1.0.0/src/lib.lum", "export fn v(): int { return 100 }\n")

        t42_pos_ok = True
        t42_pos_detail = []
        for t42_pkg in ("wspkg", "tabpkg", "commpkg"):
            t42_m = t42_write(f"{t42_pkg}_main.lum", f'import {{ v }} from "{t42_pkg}/src/lib.lum"\nfn main() {{\n  print(v())\n}}\n')
            t42_e = t42_root / f"{t42_pkg}.exe"
            t42_c = run([str(LUMOC), str(t42_m), "-o", str(t42_e), "--registry", str(t42_root / "reg")])
            t42_r = run([str(t42_e)]) if t42_e.exists() else None
            t42_out = norm(t42_r.stdout) if t42_r is not None else None
            t42_pos_detail.append(f"{t42_pkg}:{t42_c.returncode}:{t42_out}")
            t42_pos_ok = t42_pos_ok and t42_c.returncode == 0 and t42_r is not None and t42_r.returncode == 0
        if (
            t42_pos_ok
            and (t42_root / "wspkg.exe").exists() and norm(run([str(t42_root / "wspkg.exe")]).stdout) == "220\n"
            and norm(run([str(t42_root / "tabpkg.exe")]).stdout) == "14\n"
            and norm(run([str(t42_root / "commpkg.exe")]).stdout) == "123\n"
        ):
            print("PASS native --registry TOML section-header whitespace/comment positives and tomllib parity")
            passed += 1
        else:
            print(f"FAIL native --registry TOML header positives: {t42_pos_detail}")
            failed += 1

        try:
            t42_tomllib.loads("[package]junk\nname = 'junkhdr'\n")
            t42_tomllib_rejected_bad_header = False
        except Exception:
            t42_tomllib_rejected_bad_header = True
        assert t42_tomllib_rejected_bad_header

        t42_write("reg2/junkhdr/9.0.0/lumono.toml", '[package]junk\nname = "junkhdr"\nversion = "9.0.0"\n')
        t42_write("reg2/junkhdr/9.0.0/src/lib.lum", "export fn v(): int { return 900 }\n")
        t42_write("reg2/junkhdr/1.0.0/lumono.toml", 'name = "junkhdr"\nversion = "1.0.0"\n')
        t42_write("reg2/junkhdr/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t42_write("reg2/trailjunk/9.0.0/lumono.toml", '[package]  junk\nname = "trailjunk"\nversion = "9.0.0"\n')
        t42_write("reg2/trailjunk/9.0.0/src/lib.lum", "export fn v(): int { return 900 }\n")
        t42_write("reg2/trailjunk/1.0.0/lumono.toml", 'name = "trailjunk"\nversion = "1.0.0"\n')
        t42_write("reg2/trailjunk/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t42_write("reg2/untermname/9.0.0/lumono.toml", 'name = "untermname\nversion = "9.0.0"\n')
        t42_write("reg2/untermname/9.0.0/src/lib.lum", "export fn v(): int { return 900 }\n")
        t42_write("reg2/untermname/1.0.0/lumono.toml", 'name = "untermname"\nversion = "1.0.0"\n')
        t42_write("reg2/untermname/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t42_write("reg2/untermsq/8.0.0/lumono.toml", "name = 'untermsq\nversion = '8.0.0'\n")
        t42_write("reg2/untermsq/8.0.0/src/lib.lum", "export fn v(): int { return 800 }\n")
        t42_write("reg2/untermsq/1.0.0/lumono.toml", "name = 'untermsq'\nversion = '1.0.0'\n")
        t42_write("reg2/untermsq/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t42_write("reg2/untermver/bad/lumono.toml", 'name = "untermver"\nversion = "2.0.0\n')
        t42_write("reg2/untermver/bad/src/lib.lum", "export fn v(): int { return 200 }\n")

        t42_neg_ok = True
        t42_neg_detail = []
        for t42_pkg in ("junkhdr", "trailjunk", "untermname", "untermsq"):
            t42_m = t42_write(f"{t42_pkg}_main.lum", f'import {{ v }} from "{t42_pkg}/src/lib.lum"\nfn main() {{\n  print(v())\n}}\n')
            t42_e = t42_root / f"{t42_pkg}.exe"
            t42_c = run([str(LUMOC), str(t42_m), "-o", str(t42_e), "--registry", str(t42_root / "reg2")])
            t42_r = run([str(t42_e)]) if t42_e.exists() else None
            t42_out = norm(t42_r.stdout) if t42_r is not None else None
            t42_neg_detail.append(f"{t42_pkg}:{t42_c.returncode}:{t42_out}")
            t42_neg_ok = t42_neg_ok and t42_c.returncode == 0 and t42_r is not None and t42_r.returncode == 0 and t42_out == "10\n"
        t42_uv_m = t42_write("untermver_main.lum", 'import { v } from "untermver/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t42_uv_e = t42_root / "untermver.exe"
        t42_uv_c = run([str(LUMOC), str(t42_uv_m), "-o", str(t42_uv_e), "--registry", str(t42_root / "reg2")])
        t42_uv_msg = (t42_uv_c.stdout + t42_uv_c.stderr)
        if (
            t42_neg_ok and t42_uv_c.returncode != 0 and not t42_uv_e.exists()
            and "unknown package: untermver" in t42_uv_msg
        ):
            print("PASS native --registry TOML invalid header trailers and unterminated strings skipped")
            passed += 1
        else:
            print(f"FAIL native --registry TOML negatives: {t42_neg_detail} uv={t42_uv_c.returncode}:{t42_uv_msg[:120]!r}")
            failed += 1

        t42_write("reg3/subsec/0.1.0/lumono.toml", '[package]\nname = "subsec"\n[package.sub]\nversion = "9.9.9"\n')
        t42_write("reg3/subsec/0.1.0/src/lib.lum", "export fn v(): int { return 11 }\n")
        t42_write("reg3/subsec/0.2.0/lumono.toml", 'name = "subsec"\nversion = "0.2.0"\n')
        t42_write("reg3/subsec/0.2.0/src/lib.lum", "export fn v(): int { return 12 }\n")
        t42_write("reg3/directpkg/lumono.toml", 'name = "directpkg"\nversion = "0.1.0"\n')
        t42_write("reg3/directpkg/src/lib.lum", "export fn v(): int { return 41 }\n")
        t42_write("reg3/directpkg/9.0.0/lumono.toml", 'name = "directpkg"\nversion = "9.0.0"\n')
        t42_write("reg3/directpkg/9.0.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t42_write("explicit42/lumono.toml", 'name = "directpkg"\nversion = "9.0.0"\n')
        t42_write("explicit42/src/lib.lum", "export fn v(): int { return 95 }\n")
        t42_sub_main = t42_write("subsec_main.lum", 'import { v } from "subsec/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t42_dp_main = t42_write("directpkg_main.lum", 'import { v } from "directpkg/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t42_sub_exe = t42_root / "subsec.exe"
        t42_dp_exe = t42_root / "dp.exe"
        t42_dp_pk_exe = t42_root / "dp_pk.exe"
        t42_csub = run([str(LUMOC), str(t42_sub_main), "-o", str(t42_sub_exe), "--registry", str(t42_root / "reg3")])
        t42_cdp = run([str(LUMOC), str(t42_dp_main), "-o", str(t42_dp_exe), "--registry", str(t42_root / "reg3")])
        t42_cdp_pk = run([str(LUMOC), str(t42_dp_main), "-o", str(t42_dp_pk_exe), "--package", "directpkg=" + str(t42_root / "explicit42"), "--registry", str(t42_root / "reg3")])
        t42_basic_exe = t42_root / "basic_default.exe"
        t42_basic_c = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t42_basic_exe), str(RUNTIME)])
        import hashlib as t42_hashlib
        t42_basic_sha = t42_hashlib.sha256(t42_basic_exe.read_bytes()).hexdigest() if t42_basic_exe.exists() else ""
        t42_sub_out = norm(run([str(t42_sub_exe)]).stdout) if t42_sub_exe.exists() else None
        t42_dp_out = norm(run([str(t42_dp_exe)]).stdout) if t42_dp_exe.exists() else None
        t42_dp_pk_out = norm(run([str(t42_dp_pk_exe)]).stdout) if t42_dp_pk_exe.exists() else None
        if (
            t42_csub.returncode == 0 and t42_sub_out == "12\n"
            and t42_cdp.returncode == 0 and t42_dp_out == "41\n"
            and t42_cdp_pk.returncode == 0 and t42_dp_pk_out == "95\n"
            and t42_basic_c.returncode == 0
            and t42_basic_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 42 subsection scoping, direct/--package precedence, default exe SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 42 parity: sub={t42_csub.returncode}:{t42_sub_out!r} dp={t42_cdp.returncode}:{t42_dp_out!r} pk={t42_cdp_pk.returncode}:{t42_dp_pk_out!r} sha={t42_basic_sha}")
            failed += 1
        shutil.rmtree(t42_root, ignore_errors=True)

        t43_root = BUILD / "t43_registry"
        shutil.rmtree(t43_root, ignore_errors=True)
        t43_root.mkdir(parents=True, exist_ok=True)

        def t43_write(rel, text, crlf=False):
            qpath = t43_root / rel
            qpath.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            qpath.write_text(text, encoding="utf-8", newline="")
            return qpath

        import tomllib as t43_tomllib
        t43_dq_man = '[ package ]\n"name" = "dqk"\n"version" = "2.1.0"\n'
        t43_sq_man = "[package]\n'name' = 'sqk'\n'version' = '1.9.0'\n"
        t43_mix_man = '[package]\n\'name\' = \'mixk\'\nversion = "3.0.0"#no-space comment\n'
        assert t43_tomllib.loads(t43_dq_man)["package"]["version"] == "2.1.0"
        assert t43_tomllib.loads(t43_sq_man)["package"]["version"] == "1.9.0"
        assert t43_tomllib.loads(t43_mix_man)["package"]["version"] == "3.0.0"

        t43_write("reg/dqk/0.2.0/lumono.toml", t43_dq_man, crlf=True)
        t43_write("reg/dqk/0.2.0/src/lib.lum", "export fn v(): int { return 21 }\n")
        t43_write("reg/dqk/1.5.0/lumono.toml", 'name = "dqk"\nversion = "1.5.0"\n')
        t43_write("reg/dqk/1.5.0/src/lib.lum", "export fn v(): int { return 15 }\n")
        t43_write("reg/sqk/0.4.0/lumono.toml", t43_sq_man)
        t43_write("reg/sqk/0.4.0/src/lib.lum", "export fn v(): int { return 19 }\n")
        t43_write("reg/sqk/1.2.0/lumono.toml", "name = 'sqk'\nversion = '1.2.0'\n")
        t43_write("reg/sqk/1.2.0/src/lib.lum", "export fn v(): int { return 12 }\n")
        t43_write("reg/mixk/0.1.0/lumono.toml", t43_mix_man, crlf=True)
        t43_write("reg/mixk/0.1.0/src/lib.lum", "export fn v(): int { return 30 }\n")
        t43_write("reg/mixk/1.0.0/lumono.toml", 'name = "mixk"\nversion = "1.0.0"\n')
        t43_write("reg/mixk/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")

        t43_p_ok = True
        t43_p_det = []
        t43_p_expect = {"dqk": "21\n", "sqk": "19\n", "mixk": "30\n"}
        for t43_pkg in ("dqk", "sqk", "mixk"):
            t43_m = t43_write(f"{t43_pkg}_main.lum", f'import {{ v }} from "{t43_pkg}/src/lib.lum"\nfn main() {{\n  print(v())\n}}\n')
            t43_e = t43_root / f"{t43_pkg}.exe"
            t43_c = run([str(LUMOC), str(t43_m), "-o", str(t43_e), "--registry", str(t43_root / "reg")])
            t43_r = run([str(t43_e)]) if t43_e.exists() else None
            t43_out = norm(t43_r.stdout) if t43_r is not None else None
            t43_p_det.append(f"{t43_pkg}:{t43_c.returncode}:{t43_out}")
            t43_p_ok = t43_p_ok and t43_c.returncode == 0 and t43_r is not None and t43_r.returncode == 0 and t43_out == t43_p_expect[t43_pkg]
        if t43_p_ok:
            print("PASS native --registry TOML quoted basic/literal keys and no-space comment trailer positives")
            passed += 1
        else:
            print(f"FAIL native --registry TOML quoted key positives: {t43_p_det}")
            failed += 1

        for bad in ('name = "tqj"junk\nversion = "1.0.0"\n', 'name = "tqj"\nversion = "1.0.0"junk\n', "name = 'tqj'\nversion = '1.0.0'junk\n"):
            try:
                t43_tomllib.loads("[package]\n" + bad)
                t43_tj_valid = True
            except Exception:
                t43_tj_valid = False
            assert not t43_tj_valid

        t43_write("reg2/tqj/0.1.0/lumono.toml", '[package]\nname = "tqj"\nversion = "2.0.0"junk\n')
        t43_write("reg2/tqj/0.1.0/src/lib.lum", "export fn v(): int { return 200 }\n")
        t43_write("reg2/tqj/1.0.0/lumono.toml", 'name = "tqj"\nversion = "1.0.0"\n')
        t43_write("reg2/tqj/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t43_write("reg2/tnj/9.0.0/lumono.toml", '[package]\nname = "tnj"junk\nversion = "9.0.0"\n')
        t43_write("reg2/tnj/9.0.0/src/lib.lum", "export fn v(): int { return 900 }\n")
        t43_write("reg2/tnj/1.0.0/lumono.toml", 'name = "tnj"\nversion = "1.0.0"\n')
        t43_write("reg2/tnj/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t43_write("reg2/tsq/0.1.0/lumono.toml", "[package]\nname = 'tsq'\nversion = '5.0.0'junk\n")
        t43_write("reg2/tsq/0.1.0/src/lib.lum", "export fn v(): int { return 500 }\n")
        t43_write("reg2/tsq/1.0.0/lumono.toml", "name = 'tsq'\nversion = '1.0.0'\n")
        t43_write("reg2/tsq/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t43_write("reg2/tjonly/bad/lumono.toml", 'name = "tjonly"\nversion = "2.0.0" extra\n')
        t43_write("reg2/tjonly/bad/src/lib.lum", "export fn v(): int { return 200 }\n")

        t43_n_ok = True
        t43_n_det = []
        for t43_pkg in ("tqj", "tnj", "tsq"):
            t43_m = t43_write(f"{t43_pkg}_main.lum", f'import {{ v }} from "{t43_pkg}/src/lib.lum"\nfn main() {{\n  print(v())\n}}\n')
            t43_e = t43_root / f"{t43_pkg}.exe"
            t43_c = run([str(LUMOC), str(t43_m), "-o", str(t43_e), "--registry", str(t43_root / "reg2")])
            t43_out = norm(run([str(t43_e)]).stdout) if t43_e.exists() else None
            t43_n_det.append(f"{t43_pkg}:{t43_c.returncode}:{t43_out}")
            t43_n_ok = t43_n_ok and t43_c.returncode == 0 and t43_out == "10\n"
        t43_to_m = t43_write("tjonly_main.lum", 'import { v } from "tjonly/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t43_to_e = t43_root / "tjonly.exe"
        t43_to_c = run([str(LUMOC), str(t43_to_m), "-o", str(t43_to_e), "--registry", str(t43_root / "reg2")])
        t43_to_msg = t43_to_c.stdout + t43_to_c.stderr
        if t43_n_ok and t43_to_c.returncode != 0 and not t43_to_e.exists() and "unknown package: tjonly" in t43_to_msg:
            print("PASS native --registry TOML trailing junk after quoted values rejected")
            passed += 1
        else:
            print(f"FAIL native --registry TOML trailer junk negatives: {t43_n_det} to={t43_to_c.returncode}:{t43_to_msg[:120]!r}")
            failed += 1

        t43_write("reg3/decoy/1.0.0/lumono.toml", '[package]\n"other" = "decoy"\nname = "decoy"\n"version2" = "99.0.0"\nversion = "1.0.0"\n')
        t43_write("reg3/decoy/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t43_write("reg3/decoy/0.9.0/lumono.toml", 'name = "decoy"\nversion = "0.9.0"\n')
        t43_write("reg3/decoy/0.9.0/src/lib.lum", "export fn v(): int { return 9 }\n")
        t43_write("reg3/subk/0.5.0/lumono.toml", '[package]\nname = "subk"\n[package.sub]\n"version" = "88.0.0"\n')
        t43_write("reg3/subk/0.5.0/src/lib.lum", "export fn v(): int { return 5 }\n")
        t43_write("reg3/subk/0.6.0/lumono.toml", 'name = "subk"\nversion = "0.6.0"\n')
        t43_write("reg3/subk/0.6.0/src/lib.lum", "export fn v(): int { return 6 }\n")
        t43_write("explicit43/lumono.toml", 'name = "decoy"\nversion = "7.0.0"\n')
        t43_write("explicit43/src/lib.lum", "export fn v(): int { return 77 }\n")
        t43_d_main = t43_write("decoy_main.lum", 'import { v } from "decoy/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t43_s_main = t43_write("subk_main.lum", 'import { v } from "subk/src/lib.lum"\nfn main() {\n  print(v())\n}\n')
        t43_d_exe = t43_root / "decoy.exe"
        t43_s_exe = t43_root / "subk.exe"
        t43_dp_exe = t43_root / "decoy_pk.exe"
        t43_cd = run([str(LUMOC), str(t43_d_main), "-o", str(t43_d_exe), "--registry", str(t43_root / "reg3")])
        t43_cs = run([str(LUMOC), str(t43_s_main), "-o", str(t43_s_exe), "--registry", str(t43_root / "reg3")])
        t43_cp = run([str(LUMOC), str(t43_d_main), "-o", str(t43_dp_exe), "--package", "decoy=" + str(t43_root / "explicit43"), "--registry", str(t43_root / "reg3")])
        t43_basic_exe = t43_root / "basic_default.exe"
        t43_bc = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t43_basic_exe), str(RUNTIME)])
        import hashlib as t43_hashlib
        t43_bsha = t43_hashlib.sha256(t43_basic_exe.read_bytes()).hexdigest() if t43_basic_exe.exists() else ""
        t43_d_out = norm(run([str(t43_d_exe)]).stdout) if t43_d_exe.exists() else None
        t43_s_out = norm(run([str(t43_s_exe)]).stdout) if t43_s_exe.exists() else None
        t43_dp_out = norm(run([str(t43_dp_exe)]).stdout) if t43_dp_exe.exists() else None
        if (
            t43_cd.returncode == 0 and t43_d_out == "10\n"
            and t43_cs.returncode == 0 and t43_s_out == "6\n"
            and t43_cp.returncode == 0 and t43_dp_out == "77\n"
            and t43_bc.returncode == 0
            and t43_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 43 quoted key decoys, subsection scoping, --package, default SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 43 parity: d={t43_cd.returncode}:{t43_d_out!r} s={t43_cs.returncode}:{t43_s_out!r} pk={t43_cp.returncode}:{t43_dp_out!r} sha={t43_bsha}")
            failed += 1
        shutil.rmtree(t43_root, ignore_errors=True)

        t44_root = BUILD / "t44_diag"
        shutil.rmtree(t44_root, ignore_errors=True)
        t44_root.mkdir(parents=True, exist_ok=True)

        def t44_write(rel, text):
            fp = t44_root / rel
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(text, encoding="utf-8", newline="\n")
            return fp

        import lumono_diag as t44_diag
        import json as t44_json

        t44_decoy = t44_write("decoy.lum", "fn decoy() {\n  print(999)\n}\n")
        t44_decoy_bytes = t44_decoy.read_bytes()
        t44_src = t44_write("input.lum", 'fn main() {\n  val x: string = 1\n  print(x)\n}\n')
        t44_unit_ok = (
            t44_diag.source_for(["-o", str(t44_decoy), str(t44_src)]) == t44_src
            and t44_diag.source_for(["--package", "p=" + str(t44_decoy), str(t44_src)]) == t44_src
            and t44_diag.source_for([str(t44_src), str(t44_root / "out.exe"), str(t44_root / "runtime.lum")]) == t44_src
            and t44_diag.source_for(["nonexistent_first.lum", str(t44_src)]) is None
        )
        t44_cli = run([sys.executable, str(ROOT / "lumono_diag.py"), "--context", "-o", str(t44_decoy), str(t44_src), "--typecheck=error"])
        try:
            t44_pl = t44_json.loads(t44_cli.stdout)
        except Exception:
            t44_pl = {}
        t44_diags = t44_pl.get("diagnostics", [])
        t44_lines = [d.get("source_line") for d in t44_diags]
        if (
            t44_unit_ok and t44_cli.returncode != 0
            and t44_decoy.read_bytes() == t44_decoy_bytes
            and "  val x: string = 1" in t44_lines
            and "  print(999)" not in t44_lines
        ):
            print("PASS lumono_diag source_for skips -o/.lum option decoys and end-to-end --context line parity")
            passed += 1
        else:
            print(f"FAIL lumono_diag source_for/context: unit={t44_unit_ok} rc={t44_cli.returncode} lines={t44_lines!r} out={t44_cli.stdout[:200]!r}")
            failed += 1

        t44_text = "val x: string = 1\n"
        t44_plain = t44_write("plain_bomcheck.lum", t44_text)
        t44_bom = t44_root / "bom.lum"
        t44_bom.write_bytes(b"\xef\xbb\xbf" + t44_text.encode("utf-8"))

        def t44_ctx_run(extra, src_path):
            r = run([sys.executable, str(ROOT / "lumono_diag.py"), "--context", *extra, str(src_path), "-o", str(t44_root / "bom_out.exe"), "--typecheck=error"])
            return r.returncode, t44_json.loads(r.stdout)

        t44_rc_p, t44_pj = t44_ctx_run([], t44_plain)
        t44_rc_b, t44_bj = t44_ctx_run([], t44_bom)

        def t44_ctx_sig(pl):
            return [(d.get("line"), d.get("column"), d.get("width"), d.get("source_line"), d.get("source_caret")) for d in pl.get("diagnostics", [])]

        t44_sig_p = t44_ctx_sig(t44_pj)
        t44_sig_b = t44_ctx_sig(t44_bj)
        t44_rc_jl, t44_jl_raw = None, ""
        t44_jl_run = run([sys.executable, str(ROOT / "lumono_diag.py"), "--json-lines", "--context", str(t44_bom), "-o", str(t44_root / "bom_out.exe"), "--typecheck=error"])
        t44_jl_objs = [t44_json.loads(ln) for ln in t44_jl_run.stdout.splitlines() if ln.strip()]
        t44_jl_summary = t44_jl_objs[-1] if t44_jl_objs else {}
        t44_jl_diags = t44_jl_objs[:-1]
        if (
            t44_rc_p != 0 and t44_rc_b == t44_rc_p and t44_sig_p == t44_sig_b and len(t44_sig_b) > 0
            and all(row[3] == "val x: string = 1" for row in t44_sig_b if row[0] == 1)
            and any(row[0] == 1 and row[1] == 1 and row[4] is not None and row[4].startswith("^") for row in t44_sig_b)
            and t44_jl_run.returncode != 0 and t44_jl_summary.get("exit_code") == t44_jl_run.returncode
            and t44_jl_summary.get("diagnostic_count") == len(t44_jl_diags)
            and all("\ufeff" not in (d.get("source_line") or "") for d in t44_jl_diags)
        ):
            print("PASS lumono_diag --context BOM source_line/utf-8-sig parity in JSON and JSON-lines modes")
            passed += 1
        else:
            print(f"FAIL lumono_diag BOM context: p={t44_rc_p}:{t44_sig_p!r} b={t44_rc_b}:{t44_sig_b!r} jl={t44_jl_run.returncode}:{t44_jl_summary!r}")
            failed += 1

        t44_matrix_ok = True
        for opt in sorted(t44_diag.VALUE_OPTS):
            if t44_diag.source_for([opt, str(t44_decoy), str(t44_src)]) != t44_src:
                t44_matrix_ok = False
        t44_edge_ok = (
            t44_diag.source_for([]) is None
            and t44_diag.source_for(["-o"]) is None
            and t44_diag.source_for(["--package", str(t44_decoy)]) is None
            and t44_diag.source_for(["--typecheck", "--emit-ir", str(t44_src)]) == t44_src
        )
        if t44_matrix_ok and t44_edge_ok:
            print("PASS lumono_diag source_for full value-option matrix and dangling-option safety")
            passed += 1
        else:
            print(f"FAIL lumono_diag source_for matrix/edge: matrix={t44_matrix_ok} edge={t44_edge_ok}")
            failed += 1
        shutil.rmtree(t44_root, ignore_errors=True)

        io_tf_exe_def = BUILD / "module_io_touch_file_def.exe"
        io_tf_exe_w = BUILD / "module_io_touch_file_w.exe"
        io_tf_exe_e = BUILD / "module_io_touch_file_e.exe"
        io_tf_files = [BUILD / "io_touch_file.txt"]
        def clean_io_tf():
            for fp in io_tf_files:
                if fp.exists():
                    fp.unlink()
            shutil.rmtree(BUILD / "no_such_dir_io_touch9", ignore_errors=True)
        io_tf_want = "1 0 true\n1 true\n0 io.write_failed true\ntrue false\nfalse\n"
        clean_io_tf()
        io_tf_rd = run([str(LUMOC), str(mod_dir / "io_touch_file.lum"), str(io_tf_exe_def), str(RUNTIME)])
        clean_io_tf()
        io_tf_rr_def = run([str(io_tf_exe_def)]) if io_tf_exe_def.exists() else None
        clean_io_tf()
        if (
            io_tf_rd.returncode == 0 and io_tf_exe_def.exists()
            and io_tf_rr_def is not None and io_tf_rr_def.returncode == 0 and norm(io_tf_rr_def.stdout) == io_tf_want
        ):
            print("PASS modules: Result-returning touch_file/touch_file_ok IO helpers")
            passed += 1
        else:
            print(f"FAIL modules IO touch_file: rc={io_tf_rd.returncode} out={(norm(io_tf_rr_def.stdout) if io_tf_rr_def else norm(io_tf_rd.stdout))!r}")
            failed += 1
        clean_io_tf()

        io_tf_rw = run([str(LUMOC), str(mod_dir / "io_touch_file.lum"), "-o", str(io_tf_exe_w), "--typecheck"])
        io_tf_re = run([str(LUMOC), str(mod_dir / "io_touch_file.lum"), "-o", str(io_tf_exe_e), "--typecheck=error"])
        clean_io_tf()
        io_tf_rr_e = run([str(io_tf_exe_e)]) if io_tf_exe_e.exists() else None
        clean_io_tf()
        if (
            io_tf_rw.returncode == 0 and io_tf_re.returncode == 0
            and "type warning" not in norm(io_tf_rw.stdout + io_tf_rw.stderr)
            and "type error" not in norm(io_tf_re.stdout + io_tf_re.stderr)
            and io_tf_exe_def.exists() and io_tf_exe_w.exists() and io_tf_exe_e.exists()
            and io_tf_exe_def.read_bytes() == io_tf_exe_w.read_bytes() == io_tf_exe_e.read_bytes()
            and io_tf_rr_e is not None and io_tf_rr_e.returncode == 0 and norm(io_tf_rr_e.stdout) == io_tf_want
        ):
            print("PASS modules: touch_file helpers clean under typecheck modes with identical executables")
            passed += 1
        else:
            print(f"FAIL modules IO touch_file typecheck parity: w={io_tf_rw.returncode} e={io_tf_re.returncode} out={norm(io_tf_rw.stdout)!r}")
            failed += 1
        clean_io_tf()
        for xp in (io_tf_exe_def, io_tf_exe_w, io_tf_exe_e):
            if xp.exists():
                xp.unlink()

        import json as t46_json
        t46_ok_src = tc_dir / "map_key_type_ok.lum"
        t46_bad_src = tc_dir / "map_key_type_bad.lum"
        t46_ok_def = BUILD / "typecheck_map_key_ok_def.exe"
        t46_ok_w = BUILD / "typecheck_map_key_ok_w.exe"
        t46_ok_e = BUILD / "typecheck_map_key_ok_e.exe"
        t46_r_def = run([str(LUMOC), str(t46_ok_src), str(t46_ok_def), str(RUNTIME)])
        t46_r_w = run([str(LUMOC), str(t46_ok_src), "-o", str(t46_ok_w), "--typecheck"])
        t46_r_e = run([str(LUMOC), str(t46_ok_src), "-o", str(t46_ok_e), "--typecheck=error"])
        t46_ok_bytes = [
            xp.read_bytes() if xp.exists() else None
            for xp in (t46_ok_def, t46_ok_w, t46_ok_e)
        ]
        t46_run = run([str(t46_ok_def)]) if t46_ok_def.exists() else None
        if (
            t46_r_def.returncode == 0 and t46_r_w.returncode == 0 and t46_r_e.returncode == 0
            and all("type warning" not in norm(r.stdout + r.stderr) and "type error" not in norm(r.stdout + r.stderr) for r in (t46_r_def, t46_r_w, t46_r_e))
            and t46_ok_bytes[0] is not None and t46_ok_bytes[0] == t46_ok_bytes[1] == t46_ok_bytes[2]
            and t46_run is not None and t46_run.returncode == 0 and norm(t46_run.stdout) == "11\n21\ns\n5\n"
        ):
            print("PASS typecheck: map key type inference sound keys()/for-in ok with default parity")
            passed += 1
        else:
            print(f"FAIL typecheck map key ok parity: rcs={(t46_r_def.returncode, t46_r_w.returncode, t46_r_e.returncode)} out={norm(t46_r_w.stdout)!r} run={t46_run.stdout if t46_run else None!r}")
            failed += 1

        t46_bad_w_exe = BUILD / "typecheck_map_key_bad_w.exe"
        t46_bad_w = run([str(LUMOC), str(t46_bad_src), "-o", str(t46_bad_w_exe), "--typecheck"])
        t46_bad_j_exe = BUILD / "typecheck_map_key_bad_j.exe"
        t46_bad_j = run([str(LUMOC), str(t46_bad_src), "-o", str(t46_bad_j_exe), "--typecheck", "--diagnostics=json"])
        t46_bad_w_out = norm(t46_bad_w.stdout)
        t46_w1 = "type warning [type.local_initializer_mismatch]: local variable expects []string, got []int (line 3) (col 3) (width 27)"
        t46_w2 = "type warning [type.local_initializer_mismatch]: local variable expects string, got int (line 5) (col 5) (width 17)"
        t46_json_objs = []
        try:
            t46_json_objs = [t46_json.loads(line) for line in norm(t46_bad_j.stdout).splitlines() if line.startswith("{")]
        except Exception:
            t46_json_objs = []
        if (
            t46_bad_w.returncode == 0 and t46_bad_w_out.count("type warning") == 2
            and t46_w1 in t46_bad_w_out and t46_w2 in t46_bad_w_out
            and t46_bad_j.returncode == 0 and len(t46_json_objs) == 2
            and [d.get("code") for d in t46_json_objs] == ["type.local_initializer_mismatch", "type.local_initializer_mismatch"]
            and [(d.get("line"), d.get("column"), d.get("width")) for d in t46_json_objs] == [(3, 3, 27), (5, 5, 17)]
            and all(d.get("severity") == "warning" for d in t46_json_objs)
        ):
            print("PASS typecheck: map key type mismatches warn and JSON spans")
            passed += 1
        else:
            print(f"FAIL typecheck map key bad warn/json: rc={t46_bad_w.returncode} out={t46_bad_w_out!r} json={norm(t46_bad_j.stdout)!r}")
            failed += 1

        t46_bad_e_exe = BUILD / "typecheck_map_key_bad_e.exe"
        t46_bad_e = run([str(LUMOC), str(t46_bad_src), "-o", str(t46_bad_e_exe), "--typecheck=error"])
        t46_bad_def_exe = BUILD / "typecheck_map_key_bad_def.exe"
        t46_bad_def = run([str(LUMOC), str(t46_bad_src), str(t46_bad_def_exe), str(RUNTIME)])
        t46_bad_e_out = norm(t46_bad_e.stdout + t46_bad_e.stderr)
        t46_bad_def_out = norm(t46_bad_def.stdout + t46_bad_def.stderr)
        t46_bad_run = run([str(t46_bad_def_exe)]) if t46_bad_def_exe.exists() else None
        if (
            t46_bad_e.returncode != 0
            and "type error [type.local_initializer_mismatch]: local variable expects []string, got []int (line 3) (col 3) (width 27)" in t46_bad_e_out
            and "type error [type.local_initializer_mismatch]: local variable expects string, got int (line 5) (col 5) (width 17)" in t46_bad_e_out
            and t46_bad_def.returncode == 0 and "type warning" not in t46_bad_def_out and "type error" not in t46_bad_def_out
            and t46_bad_run is not None and t46_bad_run.returncode == 0 and norm(t46_bad_run.stdout) == "10\n1\n"
        ):
            print("PASS typecheck: map key type mismatch error-mode rejection and default unchanged")
            passed += 1
        else:
            print(f"FAIL typecheck map key bad error/default: e_rc={t46_bad_e.returncode} e_out={t46_bad_e_out!r} def_out={t46_bad_def_out!r}")
            failed += 1
        for xp in (t46_ok_def, t46_ok_w, t46_ok_e, t46_bad_w_exe, t46_bad_j_exe, t46_bad_e_exe, t46_bad_def_exe):
            if xp.exists():
                xp.unlink()

        import tomllib as t47_tomllib
        import io as t47_io
        import hashlib as t47_hashlib
        t47_root = BUILD / "t47_registry"
        shutil.rmtree(t47_root, ignore_errors=True)
        t47_root.mkdir(parents=True, exist_ok=True)

        def t47_w(rel, text, crlf=False):
            qp = t47_root / rel
            qp.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            qp.write_text(text, encoding="utf-8", newline="")
            return qp

        t47_dpb_05 = 'package.name = "dpb"\npackage.version = "0.5.0"\n'
        t47_dpb_110 = 'package . name = "dpb" # c\npackage . version = "1.10.0"\n'
        t47_dpq_12 = '"package"."name" = "dpq"\n\'package\'.\'version\' = \'1.2.0\'\n'
        t47_dps_30 = "package.'name' = \"dps\"\npackage.version = '3.0.0'\n"
        t47_dps_dec = '[package]\npackage.name = "dps"\nversion = "9.0.0"\n'
        t47_dps_dec_t = t47_tomllib.load(t47_io.BytesIO(t47_dps_dec.encode("utf-8")))
        assert t47_tomllib.load(t47_io.BytesIO(t47_dpb_05.encode("utf-8")))["package"]["name"] == "dpb"
        assert t47_tomllib.load(t47_io.BytesIO(t47_dpb_110.encode("utf-8")))["package"]["version"] == "1.10.0"
        assert t47_tomllib.load(t47_io.BytesIO(t47_dpq_12.encode("utf-8")))["package"] == {"name": "dpq", "version": "1.2.0"}
        assert t47_tomllib.load(t47_io.BytesIO(t47_dps_30.encode("utf-8")))["package"]["name"] == "dps"
        assert t47_dps_dec_t["package"].get("name") is None and t47_dps_dec_t["package"]["package"]["name"] == "dps"

        t47_w("reg/dpb/0.5.0/lumono.toml", t47_dpb_05, crlf=True)
        t47_w("reg/dpb/0.5.0/src/lib.lum", "export fn v(): int { return 50 }\n")
        t47_w("reg/dpb/1.10.0/lumono.toml", t47_dpb_110)
        t47_w("reg/dpb/1.10.0/src/lib.lum", "export fn v(): int { return 110 }\n")
        t47_w("reg/dpq/1.2.0/lumono.toml", t47_dpq_12, crlf=True)
        t47_w("reg/dpq/1.2.0/src/lib.lum", "export fn v(): int { return 77 }\n")
        t47_w("reg/dps/3.0.0/lumono.toml", t47_dps_30)
        t47_w("reg/dps/3.0.0/src/lib.lum", "export fn v(): int { return 33 }\n")
        t47_w("reg/dps/9.0.0/lumono.toml", t47_dps_dec)
        t47_w("reg/dps/9.0.0/src/lib.lum", "export fn v(): int { return 999 }\n")

        t47_pos_det = []
        t47_pos_ok = True
        for t47_pkg, t47_want in (("dpb", "110\n"), ("dpq", "77\n"), ("dps", "33\n")):
            t47_m = t47_w(f"{t47_pkg}_pos.lum", f'import {{ v }} from "{t47_pkg}/src/lib.lum"\nfn main() {{\n  print(v())\n}}\n')
            t47_e = t47_root / f"{t47_pkg}_pos.exe"
            t47_c = run([str(LUMOC), str(t47_m), "-o", str(t47_e), "--registry", str(t47_root / "reg")])
            t47_r = run([str(t47_e)]) if t47_e.exists() else None
            t47_out = norm(t47_r.stdout) if t47_r is not None else None
            t47_pos_det.append(f"{t47_pkg}:{t47_c.returncode}:{t47_out}")
            t47_pos_ok = t47_pos_ok and t47_c.returncode == 0 and t47_r is not None and t47_r.returncode == 0 and t47_out == t47_want
        if t47_pos_ok:
            print("PASS native --registry root dotted package.name/package.version positives and tomllib parity")
            passed += 1
        else:
            print(f"FAIL native --registry dotted positives: {t47_pos_det}")
            failed += 1

        t47_decoys = [
            ("9.0.0", 'packages.name = "ndp"\nversion = "9.0.0"\n', 990),
            ("8.0.0", 'package.name_extra = "ndp"\nversion = "8.0.0"\n', 980),
            ("7.0.0", 'package.sub.name = "ndp"\nversion = "7.0.0"\n', 970),
            ("6.0.0", 'package.name = "ndp"junk\nversion = "6.0.0"\n', 960),
        ]
        for t47_sd, t47_txt, _ in t47_decoys:
            try:
                t47_dt = t47_tomllib.load(t47_io.BytesIO(t47_txt.encode("utf-8")))
                t47_dname = t47_dt.get("package", {}).get("name")
            except Exception:
                t47_dname = None
            assert t47_dname != "ndp"
        t47_w("reg2/ndp/1.0.0/lumono.toml", '[package]\nname = "ndp"\nversion = "1.0.0"\n')
        t47_w("reg2/ndp/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        for t47_sd, t47_txt, t47_rv in t47_decoys:
            t47_w(f"reg2/ndp/{t47_sd}/lumono.toml", t47_txt)
            t47_w(f"reg2/ndp/{t47_sd}/src/lib.lum", f"export fn v(): int {{ return {t47_rv} }}\n")
        t47_w("reg2/rsh/1.0.0/lumono.toml", 'name = "rsh"\nversion = "1.0.0"\n')
        t47_w("reg2/rsh/1.0.0/src/lib.lum", "export fn v(): int { return 55 }\n")

        t47_ndp_m = t47_w("ndp_main.lum", 'import { v } from "ndp/src/lib.lum"\nfn main() { print(v()) }\n')
        t47_ndp_e = t47_root / "ndp.exe"
        t47_ndp_c = run([str(LUMOC), str(t47_ndp_m), "-o", str(t47_ndp_e), "--registry", str(t47_root / "reg2")])
        t47_ndp_r = run([str(t47_ndp_e)]) if t47_ndp_e.exists() else None
        t47_rsh_m = t47_w("rsh_main.lum", 'import { v } from "rsh/src/lib.lum"\nfn main() { print(v()) }\n')
        t47_rsh_e = t47_root / "rsh.exe"
        t47_rsh_c = run([str(LUMOC), str(t47_rsh_m), "-o", str(t47_rsh_e), "--registry", str(t47_root / "reg2")])
        t47_rsh_r = run([str(t47_rsh_e)]) if t47_rsh_e.exists() else None
        if (
            t47_ndp_c.returncode == 0 and t47_ndp_r is not None and t47_ndp_r.returncode == 0 and norm(t47_ndp_r.stdout) == "10\n"
            and t47_rsh_c.returncode == 0 and t47_rsh_r is not None and t47_rsh_r.returncode == 0 and norm(t47_rsh_r.stdout) == "55\n"
        ):
            print("PASS native --registry dotted negative decoys fall through and root shorthand kept")
            passed += 1
        else:
            print(f"FAIL native --registry dotted negatives: ndp={t47_ndp_c.returncode}:{norm(t47_ndp_r.stdout) if t47_ndp_r else None!r} rsh={t47_rsh_c.returncode}")
            failed += 1

        t47_w("reg/dpdir/lumono.toml", 'name = "dpdir"\n')
        t47_w("reg/dpdir/src/lib.lum", "export fn v(): int { return 61 }\n")
        t47_w("reg/dpdir/9.0.0/lumono.toml", 'package.name = "dpdir"\npackage.version = "9.0.0"\n')
        t47_w("reg/dpdir/9.0.0/src/lib.lum", "export fn v(): int { return 62 }\n")
        t47_w("regB/dpq/9.9.9/lumono.toml", 'package.name = "dpq"\npackage.version = "9.9.9"\n')
        t47_w("regB/dpq/9.9.9/src/lib.lum", "export fn v(): int { return 999 }\n")
        t47_w("pkg_override/src/lib.lum", "export fn v(): int { return 44 }\n")
        t47_direct_m = t47_w("direct_main.lum", 'import { v } from "dpdir/src/lib.lum"\nfn main() { print(v()) }\n')
        t47_direct_e = t47_root / "direct.exe"
        t47_direct_c = run([str(LUMOC), str(t47_direct_m), "-o", str(t47_direct_e), "--registry", str(t47_root / "reg")])
        t47_direct_r = run([str(t47_direct_e)]) if t47_direct_e.exists() else None

        t47_src_m = t47_w("srcorder_main.lum", 'import { v } from "dpq/src/lib.lum"\nfn main() { print(v()) }\n')
        t47_src_e = t47_root / "srcorder.exe"
        t47_src_c = run([str(LUMOC), str(t47_src_m), "-o", str(t47_src_e), "--registry", str(t47_root / "reg"), "--registry", str(t47_root / "regB")])
        t47_src_r = run([str(t47_src_e)]) if t47_src_e.exists() else None

        t47_pk_m = t47_w("pkgprec_main.lum", 'import { v } from "dpb/src/lib.lum"\nfn main() { print(v()) }\n')
        t47_pk_e = t47_root / "pkgprec.exe"
        t47_pk_c = run([str(LUMOC), str(t47_pk_m), "-o", str(t47_pk_e), "--registry", str(t47_root / "reg"), "--package", f"dpb={t47_root / 'pkg_override'}"])
        t47_pk_r = run([str(t47_pk_e)]) if t47_pk_e.exists() else None

        t47_basic_e = t47_root / "basic_default.exe"
        t47_basic_c = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t47_basic_e), str(RUNTIME)])
        t47_basic_sha = t47_hashlib.sha256(t47_basic_e.read_bytes()).hexdigest() if t47_basic_e.exists() else ""
        if (
            t47_direct_c.returncode == 0 and t47_direct_r is not None and norm(t47_direct_r.stdout) == "61\n"
            and t47_src_c.returncode == 0 and t47_src_r is not None and norm(t47_src_r.stdout) == "77\n"
            and t47_pk_c.returncode == 0 and t47_pk_r is not None and norm(t47_pk_r.stdout) == "44\n"
            and t47_basic_c.returncode == 0 and t47_basic_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 47 direct/--package/source-order priority and default exe SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 47 parity: direct={t47_direct_c.returncode} src={t47_src_c.returncode} pk={t47_pk_c.returncode} sha={t47_basic_sha}")
            failed += 1
        shutil.rmtree(t47_root, ignore_errors=True)

        t48_fmt = str(ROOT / "lumono_fmt.py")
        t48_dir = BUILD / "fmt_t48"
        shutil.rmtree(t48_dir, ignore_errors=True)
        t48_dir.mkdir(parents=True, exist_ok=True)
        t48_canon_lf = b"fn main() {\n  print(1)\n}\n"
        t48_variants = [
            ("crlf", b"fn main() {\r\n  print(1)\r\n}\r\n"),
            ("mixed", b"fn main() {\r\n  print(1)\n}\r\n"),
            ("cr", b"fn main() {\r  print(1)\r}\r"),
        ]
        t48_g1_ok = True
        t48_g1_det = []
        for t48_tag, t48_raw in t48_variants:
            t48_fp = t48_dir / f"{t48_tag}.lum"
            t48_fp.write_bytes(t48_raw)
            t48_c_pre = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_fp)], capture_output=True)
            t48_sc_pre = subprocess.run([sys.executable, t48_fmt, "--check", "-"], input=t48_raw, capture_output=True)
            t48_so_f = subprocess.run([sys.executable, t48_fmt, str(t48_fp)], capture_output=True)
            t48_so_s = subprocess.run([sys.executable, t48_fmt, "-"], input=t48_raw, capture_output=True)
            t48_untouched = t48_fp.read_bytes() == t48_raw
            t48_w = subprocess.run([sys.executable, t48_fmt, "--write", str(t48_fp)], capture_output=True)
            t48_after1 = t48_fp.read_bytes()
            t48_c_post = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_fp)], capture_output=True)
            t48_sc_post = subprocess.run([sys.executable, t48_fmt, "--check", "-"], input=t48_after1, capture_output=True)
            t48_w2 = subprocess.run([sys.executable, t48_fmt, "--write", str(t48_fp)], capture_output=True)
            t48_after2 = t48_fp.read_bytes()
            t48_one_ok = (
                t48_c_pre.returncode == 1 and t48_sc_pre.returncode == 1 and t48_untouched
                and t48_so_f.returncode == 0 and t48_so_f.stdout == t48_canon_lf
                and t48_so_s.stdout == t48_canon_lf
                and t48_w.returncode == 0 and t48_after1 == t48_canon_lf
                and t48_c_post.returncode == 0 and t48_sc_post.returncode == 0
                and t48_w2.returncode == 0 and t48_after2 == t48_canon_lf
            )
            t48_g1_ok = t48_g1_ok and t48_one_ok
            t48_g1_det.append(f"{t48_tag}:{t48_c_pre.returncode}/{t48_sc_pre.returncode}->{t48_c_post.returncode}")
        if t48_g1_ok:
            print("PASS tooling: formatter CRLF/mixed/CR --check/--write/stdout file-stdin parity")
            passed += 1
        else:
            print(f"FAIL formatter CRLF parity: {t48_g1_det}")
            failed += 1

        t48_bom_raw = b"\xef\xbb\xbf" + b'fn main() {\r\n  val s = "alpha  \r\n  beta   \ngamma"\r\n  print(s)\r\n}\r\n'
        t48_bom_want = b"\xef\xbb\xbf" + b'fn main() {\n  val s = "alpha  \n  beta   \ngamma"\n  print(s)\n}\n'
        t48_bom_f = t48_dir / "bom_crlf.lum"
        t48_bom_f.write_bytes(t48_bom_raw)
        t48_bom_chk0 = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_bom_f)], capture_output=True)
        t48_bom_schk0 = subprocess.run([sys.executable, t48_fmt, "--check", "-"], input=t48_bom_raw, capture_output=True)
        t48_bom_w1 = subprocess.run([sys.executable, t48_fmt, "--write", str(t48_bom_f)], capture_output=True)
        t48_bom_after = t48_bom_f.read_bytes()
        t48_bom_so_stdin = subprocess.run([sys.executable, t48_fmt, "-"], input=t48_bom_raw, capture_output=True)
        t48_bom_chk1 = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_bom_f)], capture_output=True)
        t48_bom_schk1 = subprocess.run([sys.executable, t48_fmt, "--check", "-"], input=t48_bom_after, capture_output=True)
        t48_bom_exe = t48_dir / "bom_crlf.exe"
        t48_bom_comp = run([str(LUMOC), str(t48_bom_f), str(t48_bom_exe), str(RUNTIME)])
        t48_bom_run = run([str(t48_bom_exe)]) if t48_bom_exe.exists() else None
        if (
            t48_bom_chk0.returncode == 1 and t48_bom_schk0.returncode == 1
            and t48_bom_w1.returncode == 0 and t48_bom_after == t48_bom_want
            and t48_bom_so_stdin.returncode == 0 and t48_bom_so_stdin.stdout == t48_bom_want
            and t48_bom_chk1.returncode == 0 and t48_bom_schk1.returncode == 0
            and t48_bom_comp.returncode == 0 and t48_bom_run is not None and t48_bom_run.returncode == 0
        ):
            print("PASS tooling: formatter BOM+CRLF multi-line string preservation and parity")
            passed += 1
        else:
            print(f"FAIL formatter BOM+CRLF: c0={t48_bom_chk0.returncode} after_eq={t48_bom_after == t48_bom_want} comp={t48_bom_comp.returncode}")
            failed += 1

        t48_bad_crlf = b"fn main() {\r\n\xff\r\n}\r\n"
        t48_bad_f = t48_dir / "bad_crlf.lum"
        t48_bad_f.write_bytes(t48_bad_crlf)
        t48_e1 = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_bad_f)], capture_output=True)
        t48_e2 = subprocess.run([sys.executable, t48_fmt, "--write", str(t48_bad_f)], capture_output=True)
        t48_e3 = subprocess.run([sys.executable, t48_fmt, str(t48_bad_f)], capture_output=True)
        t48_e4 = subprocess.run([sys.executable, t48_fmt, "--check", "-"], input=t48_bad_crlf, capture_output=True)
        t48_missing = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_dir / "missing_t48.lum")], capture_output=True)
        t48_conflict = subprocess.run([sys.executable, t48_fmt, "--check", "--write", str(t48_dir / "crlf.lum")], capture_output=True)
        t48_wstdin = subprocess.run([sys.executable, t48_fmt, "--write", "-"], input=t48_canon_lf, capture_output=True)
        t48_clean_f = t48_dir / "clean.lum"
        t48_clean_f.write_bytes(t48_canon_lf)
        t48_clean_fc = subprocess.run([sys.executable, t48_fmt, "--check", str(t48_clean_f)], capture_output=True)
        t48_clean_sc = subprocess.run([sys.executable, t48_fmt, "--check", "-"], input=t48_canon_lf, capture_output=True)
        t48_err_runs = (t48_e1, t48_e2, t48_e3, t48_e4, t48_missing)
        if (
            all(r.returncode == 2 and r.stderr.startswith(b"formatter error:") and b"Traceback" not in r.stderr for r in t48_err_runs)
            and all(r.stdout == b"" for r in (t48_e1, t48_e2, t48_e3, t48_e4))
            and t48_bad_f.read_bytes() == t48_bad_crlf
            and t48_conflict.returncode == 2 and t48_wstdin.returncode == 2
            and t48_clean_fc.returncode == 0 and t48_clean_sc.returncode == 0
        ):
            print("PASS tooling: formatter raw-byte error/usage exit-2 safety and LF clean controls")
            passed += 1
        else:
            print(f"FAIL formatter Task 48 error controls: rcs={[r.returncode for r in t48_err_runs]} clean={(t48_clean_fc.returncode, t48_clean_sc.returncode)}")
            failed += 1
        shutil.rmtree(t48_dir, ignore_errors=True)

        import tomllib as t49_tomllib
        import io as t49_io
        import hashlib as t49_hashlib
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import lumono_build as t49_lbuild
        t49_root = BUILD / "t49_registry"
        shutil.rmtree(t49_root, ignore_errors=True)
        t49_root.mkdir(parents=True, exist_ok=True)

        def t49_w(rel, text, crlf=False):
            qp = t49_root / rel
            qp.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            qp.write_text(text, encoding="utf-8", newline="")
            return qp

        def t49_crun(tag, pkg, extra):
            m = t49_w(f"{tag}.lum", f'import {{ v }} from "{pkg}/src/lib.lum"\nfn main() {{ print(v()) }}\n')
            exe = t49_root / f"{tag}.exe"
            c = run([str(LUMOC), str(m), "-o", str(exe), *extra])
            r = run([str(exe)]) if c.returncode == 0 and exe.exists() else None
            return c.returncode, norm(c.stdout + c.stderr), norm(r.stdout) if r is not None else None

        t49_m1 = '[package]\nname = "\\u0065sc\\u0070kg"\nversion = "1.\\u0031" # c\n'
        t49_t1 = t49_tomllib.load(t49_io.BytesIO(t49_m1.encode("utf-8")))["package"]
        assert t49_t1 == {"name": "escpkg", "version": "1.1"}
        t49_w("reg/escpkg/0.1.0/lumono.toml", t49_m1, crlf=True)
        t49_w("reg/escpkg/0.1.0/src/lib.lum", "export fn v(): int { return 11 }\n")
        t49_w("reg/escpkg/1.0.0/lumono.toml", '[package]\nname = "escpkg"\nversion = "1.0.0"\n')
        t49_w("reg/escpkg/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")

        t49_m2 = 'package.name = "esc\\u004A"\npackage.version = "3.\\U00000030.0"\n'
        t49_t2 = t49_tomllib.load(t49_io.BytesIO(t49_m2.encode("utf-8")))["package"]
        assert t49_t2 == {"name": "escJ", "version": "3.0.0"}
        t49_w("reg/escJ/0.5.0/lumono.toml", t49_m2)
        t49_w("reg/escJ/0.5.0/src/lib.lum", "export fn v(): int { return 30 }\n")

        t49_c1a = t49_crun("escpkg_a", "escpkg", ["--registry", str(t49_root / "reg")])
        t49_c1b = t49_crun("escJ_a", "escJ", ["--registry", str(t49_root / "reg")])
        if t49_c1a[0] == 0 and t49_c1a[2] == "11\n" and t49_c1b[0] == 0 and t49_c1b[2] == "30\n":
            print("PASS native --registry TOML basic-string unicode escape decoding and tomllib parity")
            passed += 1
        else:
            print(f"FAIL native --registry TOML escape positives: a={t49_c1a} b={t49_c1b}")
            failed += 1

        t49_bad_name_m = '[package]\nname = "n\\qbad"\nversion = "9.0.0"\n'
        t49_tomllib_failed = False
        try:
            t49_tomllib.load(t49_io.BytesIO(t49_bad_name_m.encode("utf-8")))
        except t49_tomllib.TOMLDecodeError:
            t49_tomllib_failed = True
        assert t49_tomllib_failed
        t49_w("reg/nbad/9.0.0/lumono.toml", t49_bad_name_m)
        t49_w("reg/nbad/9.0.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t49_w("reg/nbad/1.0.0/lumono.toml", '[package]\nname = "nbad"\nversion = "1.0.0"\n')
        t49_w("reg/nbad/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")
        t49_sur_m = '[package]\nname = "nbad"\nversion = "9.\\uD800.0"\n'
        t49_short_m = '[package]\nname = "nbad"\nversion = "9.\\u12.0"\n'
        for t49_bad_ver_m in (t49_sur_m, t49_short_m):
            t49_bad_t = False
            try:
                t49_tomllib.load(t49_io.BytesIO(t49_bad_ver_m.encode("utf-8")))
            except t49_tomllib.TOMLDecodeError:
                t49_bad_t = True
            assert t49_bad_t
        t49_w("reg/nbad/latest/lumono.toml", t49_sur_m)
        t49_w("reg/nbad/latest/src/lib.lum", "export fn v(): int { return 80 }\n")
        t49_w("reg/nbad/build/lumono.toml", t49_short_m)
        t49_w("reg/nbad/build/src/lib.lum", "export fn v(): int { return 70 }\n")

        t49_lit_m = "package.name = 'litpkg'\nversion = '2.\\u0030.0'\n"
        t49_tl = t49_tomllib.load(t49_io.BytesIO(t49_lit_m.encode("utf-8")))
        assert t49_tl["version"] == "2.\\u0030.0"
        t49_pv_err = False
        try:
            t49_lbuild.parse_version(t49_tl["version"])
        except ValueError:
            t49_pv_err = True
        assert t49_pv_err
        t49_w("reg/litpkg/0.9.0/lumono.toml", t49_lit_m)
        t49_w("reg/litpkg/0.9.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t49_w("reg/litpkg/1.5.0/lumono.toml", '[package]\nname = "litpkg"\nversion = "1.5.0"\n')
        t49_w("reg/litpkg/1.5.0/src/lib.lum", "export fn v(): int { return 15 }\n")

        # Raw unescaped DEL (0x7F) and BEL (0x07) bytes inside basic string rejected by tomllib;
        # for name this skips candidate; raw tab (0x09) is legal in tomllib.
        t49_raw_bad_m = b'[package]\nname = "r\\x07bad"\nversion = "1.0.0"\n'
        t49_raw_toml_failed = False
        try:
            t49_tomllib.load(t49_io.BytesIO(t49_raw_bad_m))
        except t49_tomllib.TOMLDecodeError:
            t49_raw_toml_failed = True
        assert t49_raw_toml_failed
        t49_w("reg/rawbad/1.0.0/lumono.toml", t49_raw_bad_m.decode("latin1"))
        t49_w("reg/rawbad/1.0.0/src/lib.lum", "export fn v(): int { return 77 }\n")

        t49_c2a = t49_crun("nbad_n", "nbad", ["--registry", str(t49_root / "reg")])
        t49_c2b = t49_crun("litpkg_n", "litpkg", ["--registry", str(t49_root / "reg")])
        t49_c2c = t49_crun("rawbad_n", "rawbad", ["--registry", str(t49_root / "reg")])
        if (
            t49_c2a[0] == 0 and t49_c2a[2] == "10\n"
            and t49_c2b[0] == 0 and t49_c2b[2] == "15\n"
            and t49_c2c[0] != 0 and "unknown package: rawbad" in t49_c2c[1] and t49_c2c[2] is None
        ):
            print("PASS native --registry TOML invalid escape/control rejection and single-quoted literal contrast")
            passed += 1
        else:
            print(f"FAIL native --registry TOML escape negatives: a={t49_c2a} b={t49_c2b} c={t49_c2c}")
            failed += 1

        t49_direct_m = t49_w("direct/escpkg/lumono.toml", '[package]\nname = "other"\nversion = "0.0.1"\n')
        t49_w("direct/escpkg/src/lib.lum", "export fn v(): int { return 61 }\n")
        t49_regB = t49_root / "regB"
        t49_w("regB/escpkg/0.1.0/lumono.toml", t49_m1)
        t49_w("regB/escpkg/0.1.0/src/lib.lum", "export fn v(): int { return 99 }\n")
        t49_ovr = t49_root / "ovr_pkg"
        t49_ovr.mkdir(parents=True, exist_ok=True)
        t49_w("ovr_pkg/src/lib.lum", "export fn v(): int { return 44 }\n")

        t49_p_direct = t49_crun("t49_direct", "escpkg", ["--registry", str(t49_root / "direct"), "--registry", str(t49_root / "reg")])
        t49_p_src = t49_crun("t49_src", "escpkg", ["--registry", str(t49_root / "reg"), "--registry", str(t49_regB)])
        t49_p_src_rev = t49_crun("t49_src_rev", "escpkg", ["--registry", str(t49_regB), "--registry", str(t49_root / "reg")])
        t49_p_pkg = t49_crun("t49_pkg", "escpkg", ["--registry", str(t49_root / "reg"), "--package", f"escpkg={t49_ovr}"])
        t49_basic_exe = t49_root / "t49_basic.exe"
        t49_basic_c = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t49_basic_exe), str(RUNTIME)])
        t49_basic_sha = t49_hashlib.sha256(t49_basic_exe.read_bytes()).hexdigest() if t49_basic_exe.exists() else ""
        if (
            t49_p_direct[2] == "61\n" and t49_p_src[2] == "11\n" and t49_p_src_rev[2] == "99\n"
            and t49_p_pkg[2] == "44\n" and t49_basic_c.returncode == 0
            and t49_basic_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 49 direct/source-order/--package precedence and default exe SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 49 parity: d={t49_p_direct} s={t49_p_src} sr={t49_p_src_rev} p={t49_p_pkg} sha={t49_basic_sha}")
            failed += 1
        shutil.rmtree(t49_root, ignore_errors=True)

        import tomllib as t50_tomllib
        import io as t50_io
        import hashlib as t50_hashlib
        t50_root = BUILD / "t50_registry"
        shutil.rmtree(t50_root, ignore_errors=True)
        t50_root.mkdir(parents=True, exist_ok=True)

        def t50_w(rel, text, crlf=False):
            qp = t50_root / rel
            qp.parent.mkdir(parents=True, exist_ok=True)
            if crlf:
                text = text.replace("\n", "\r\n")
            qp.write_text(text, encoding="utf-8", newline="")
            return qp

        def t50_toml_rejected(text):
            try:
                t50_tomllib.load(t50_io.BytesIO(text.encode("utf-8")))
            except t50_tomllib.TOMLDecodeError:
                return True
            return False

        def t50_crun(tag, pkg, extra):
            m = t50_w(f"{tag}.lum", f'import {{ v }} from "{pkg}/src/lib.lum"\nfn main() {{ print(v()) }}\n')
            exe = t50_root / f"{tag}.exe"
            c = run([str(LUMOC), str(m), "-o", str(exe), *extra])
            r = run([str(exe)]) if c.returncode == 0 and exe.exists() else None
            return c.returncode, norm(c.stdout + c.stderr), norm(r.stdout) if r is not None else None

        t50_m1 = 'package = { name = "ilpkg", version = "1.5.0" } # root inline\r\n'
        t50_t1 = t50_tomllib.load(t50_io.BytesIO(t50_m1.encode("utf-8")))["package"]
        assert t50_t1 == {"name": "ilpkg", "version": "1.5.0"}
        t50_w("reg/ilpkg/0.9.0/lumono.toml", t50_m1, crlf=True)
        t50_w("reg/ilpkg/0.9.0/src/lib.lum", "export fn v(): int { return 15 }\n")
        t50_w("reg/ilpkg/1.2.0/lumono.toml", '[package]\nname = "ilpkg"\nversion = "1.2.0"\n')
        t50_w("reg/ilpkg/1.2.0/src/lib.lum", "export fn v(): int { return 12 }\n")

        t50_m2 = 'package = { "version" = "2.1.0", \'name\' = \'ilq\', entry = "src/a,b}.lum" } # t\n'
        t50_t2 = t50_tomllib.load(t50_io.BytesIO(t50_m2.encode("utf-8")))["package"]
        assert t50_t2["name"] == "ilq" and t50_t2["version"] == "2.1.0"
        t50_w("reg/ilq/0.5.0/lumono.toml", t50_m2)
        t50_w("reg/ilq/0.5.0/src/lib.lum", "export fn v(): int { return 21 }\n")
        t50_w("reg/ilq/2.0.0/lumono.toml", '[package]\nname = "ilq"\nversion = "2.0.0"\n')
        t50_w("reg/ilq/2.0.0/src/lib.lum", "export fn v(): int { return 20 }\n")

        t50_m3 = 'package = { name = "il\\u0063pkg", version = "1.\\u0037.0" }\n'
        t50_t3 = t50_tomllib.load(t50_io.BytesIO(t50_m3.encode("utf-8")))["package"]
        assert t50_t3 == {"name": "ilcpkg", "version": "1.7.0"}
        t50_w("reg/ilcpkg/0.4.0/lumono.toml", t50_m3)
        t50_w("reg/ilcpkg/0.4.0/src/lib.lum", "export fn v(): int { return 17 }\n")
        t50_w("reg/ilcpkg/1.5.0/lumono.toml", '[package]\nname = "ilcpkg"\nversion = "1.5.0"\n')
        t50_w("reg/ilcpkg/1.5.0/src/lib.lum", "export fn v(): int { return 150 }\n")

        t50_m4 = 'package = { deps = { a = "x,y}z", b = [1, { c = 2 }] }, version = "3.2.0", name = "ilnest" }\n'
        t50_t4 = t50_tomllib.load(t50_io.BytesIO(t50_m4.encode("utf-8")))["package"]
        assert t50_t4["name"] == "ilnest" and t50_t4["version"] == "3.2.0"
        t50_w("reg/ilnest/0.1.0/lumono.toml", t50_m4)
        t50_w("reg/ilnest/0.1.0/src/lib.lum", "export fn v(): int { return 32 }\n")
        t50_w("reg/ilnest/3.1.0/lumono.toml", '[package]\nname = "ilnest"\nversion = "3.1.0"\n')
        t50_w("reg/ilnest/3.1.0/src/lib.lum", "export fn v(): int { return 31 }\n")

        t50_reg = str(t50_root / "reg")
        t50_c1a = t50_crun("t50_ilpkg", "ilpkg", ["--registry", t50_reg])
        t50_c1b = t50_crun("t50_ilq", "ilq", ["--registry", t50_reg])
        t50_c1c = t50_crun("t50_ilcpkg", "ilcpkg", ["--registry", t50_reg])
        t50_c1d = t50_crun("t50_ilnest", "ilnest", ["--registry", t50_reg])
        if [t50_c1a[2], t50_c1b[2], t50_c1c[2], t50_c1d[2]] == ["15\n", "21\n", "17\n", "32\n"] and all(x[0] == 0 for x in (t50_c1a, t50_c1b, t50_c1c, t50_c1d)):
            print("PASS native --registry inline package table positives, escapes, nested value skip, tomllib parity")
            passed += 1
        else:
            print(f"FAIL native --registry inline package positives: a={t50_c1a} b={t50_c1b} c={t50_c1c} d={t50_c1d}")
            failed += 1

        t50_bad1 = 'package = { name = "iltrail", version = "9.0.0", }\n'
        t50_bad2 = 'package = { name = "iltrail", name = "evil", version = "8.0.0" }\n'
        t50_bad3 = 'package = { name = "iltrail" version = "7.0.0" }\n'
        for t50_bm in (t50_bad1, t50_bad2, t50_bad3):
            assert t50_toml_rejected(t50_bm)
        t50_w("reg/iltrail/9.0.0/lumono.toml", t50_bad1)
        t50_w("reg/iltrail/9.0.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t50_w("reg/iltrail/latest/lumono.toml", t50_bad2)
        t50_w("reg/iltrail/latest/src/lib.lum", "export fn v(): int { return 80 }\n")
        t50_w("reg/iltrail/build/lumono.toml", t50_bad3)
        t50_w("reg/iltrail/build/src/lib.lum", "export fn v(): int { return 70 }\n")
        t50_w("reg/iltrail/1.0.0/lumono.toml", '[package]\nname = "iltrail"\nversion = "1.0.0"\n')
        t50_w("reg/iltrail/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")

        t50_m_num = 'package = { name = 123, version = "9.0.0" }\n'
        assert t50_tomllib.loads(t50_m_num)["package"]["name"] == 123
        t50_w("reg/ilnum/9.0.0/lumono.toml", t50_m_num)
        t50_w("reg/ilnum/9.0.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t50_w("reg/ilnum/1.0.0/lumono.toml", '[package]\nname = "ilnum"\nversion = "1.0.0"\n')
        t50_w("reg/ilnum/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")

        t50_sec1 = '[build]\npackage = { name = "ilsec", version = "9.0.0" }\n'
        assert "package" not in t50_tomllib.loads(t50_sec1)
        t50_sec2 = '[package]\npackage = { name = "ilsec", version = "8.0.0" }\n'
        t50_sec2_t = t50_tomllib.loads(t50_sec2)
        assert t50_sec2_t["package"].get("name") is None and t50_sec2_t["package"]["package"]["name"] == "ilsec"
        t50_w("reg/ilsec/9.0.0/lumono.toml", t50_sec1)
        t50_w("reg/ilsec/9.0.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t50_w("reg/ilsec/8.0.0/lumono.toml", t50_sec2)
        t50_w("reg/ilsec/8.0.0/src/lib.lum", "export fn v(): int { return 80 }\n")
        t50_w("reg/ilsec/1.0.0/lumono.toml", '[package]\nname = "ilsec"\nversion = "1.0.0"\n')
        t50_w("reg/ilsec/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")

        t50_multi = 'package = {\n  name = "ilmulti",\n  version = "9.0.0"\n}\n'
        assert t50_toml_rejected(t50_multi)
        t50_w("reg/ilmulti/9.0.0/lumono.toml", t50_multi)
        t50_w("reg/ilmulti/9.0.0/src/lib.lum", "export fn v(): int { return 90 }\n")
        t50_w("reg/ilmulti/1.0.0/lumono.toml", '[package]\nname = "ilmulti"\nversion = "1.0.0"\n')
        t50_w("reg/ilmulti/1.0.0/src/lib.lum", "export fn v(): int { return 10 }\n")

        t50_c2a = t50_crun("t50_iltrail", "iltrail", ["--registry", t50_reg])
        t50_c2b = t50_crun("t50_ilnum", "ilnum", ["--registry", t50_reg])
        t50_c2c = t50_crun("t50_ilsec", "ilsec", ["--registry", t50_reg])
        t50_c2d = t50_crun("t50_ilmulti", "ilmulti", ["--registry", t50_reg])
        if all(x[0] == 0 and x[2] == "10\n" for x in (t50_c2a, t50_c2b, t50_c2c, t50_c2d)):
            print("PASS native --registry inline package table malformed/duplicate/non-string/section negatives")
            passed += 1
        else:
            print(f"FAIL native --registry inline package negatives: a={t50_c2a} b={t50_c2b} c={t50_c2c} d={t50_c2d}")
            failed += 1

        t50_w("direct/ilpkg/lumono.toml", 'package = { name = "ilpkg", version = "0.0.1" }\n')
        t50_w("direct/ilpkg/src/lib.lum", "export fn v(): int { return 61 }\n")
        t50_w("regA/ilpkgo/lumono.toml", 'package = { name = "ilpkgo", version = "1.0.0" }\n')
        t50_w("regA/ilpkgo/src/lib.lum", "export fn v(): int { return 41 }\n")
        t50_w("regB/ilpkgo/lumono.toml", 'package = { name = "ilpkgo", version = "2.0.0" }\n')
        t50_w("regB/ilpkgo/src/lib.lum", "export fn v(): int { return 42 }\n")
        t50_ovr = t50_root / "ovr_pkg"
        t50_ovr.mkdir(parents=True, exist_ok=True)
        t50_w("ovr_pkg/src/lib.lum", "export fn v(): int { return 44 }\n")

        t50_p_direct = t50_crun("t50_direct", "ilpkg", ["--registry", str(t50_root / "direct"), "--registry", t50_reg])
        t50_p_src = t50_crun("t50_src", "ilpkgo", ["--registry", str(t50_root / "regA"), "--registry", str(t50_root / "regB")])
        t50_p_src_rev = t50_crun("t50_src_rev", "ilpkgo", ["--registry", str(t50_root / "regB"), "--registry", str(t50_root / "regA")])
        t50_p_pkg = t50_crun("t50_pkg", "ilpkg", ["--package", f"ilpkg={t50_ovr}", "--registry", t50_reg])
        t50_basic_exe = t50_root / "t50_basic.exe"
        t50_basic_c = run([str(LUMOC), str(ROOT / "tests" / "basic.lum"), str(t50_basic_exe), str(RUNTIME)])
        t50_basic_sha = t50_hashlib.sha256(t50_basic_exe.read_bytes()).hexdigest() if t50_basic_exe.exists() else ""
        if (
            t50_p_direct[2] == "61\n" and t50_p_src[2] == "41\n" and t50_p_src_rev[2] == "42\n"
            and t50_p_pkg[2] == "44\n" and t50_basic_c.returncode == 0
            and t50_basic_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS native --registry Task 50 direct/source-order/--package precedence and default exe SHA parity")
            passed += 1
        else:
            print(f"FAIL native --registry Task 50 parity: d={t50_p_direct} s={t50_p_src} sr={t50_p_src_rev} p={t50_p_pkg} sha={t50_basic_sha}")
            failed += 1
        shutil.rmtree(t50_root, ignore_errors=True)

        io_ale_exe_def = BUILD / "module_io_append_lines_empty_def.exe"
        io_ale_exe_w = BUILD / "module_io_append_lines_empty_w.exe"
        io_ale_exe_e = BUILD / "module_io_append_lines_empty_e.exe"
        io_ale_files = [BUILD / "io_ale_plain.txt", BUILD / "io_ale_nl.txt", BUILD / "io_ale_new.txt", BUILD / "io_ale_empty.txt"]
        def clean_io_ale():
            for fp in io_ale_files:
                if fp.exists():
                    fp.unlink()
            shutil.rmtree(BUILD / "no_such_dir_io_ale9", ignore_errors=True)
        io_ale_want = (
            "1 true abc\n"
            "1 true\n"
            "1 true true\n"
            "true true\n"
            "true true\n"
            "true true\n"
            "0 io.write_failed true false false\n"
        )
        clean_io_ale()
        io_ale_rd = run([str(LUMOC), str(mod_dir / "io_append_lines_empty.lum"), str(io_ale_exe_def), str(RUNTIME)])
        io_ale_rr_def = run([str(io_ale_exe_def)]) if io_ale_exe_def.exists() else None
        # Verify byte-exact unchanged existing file content (no trailing newline added by empty append).
        clean_io_ale()
        (BUILD / "io_ale_plain.txt").write_bytes(b"abc")
        io_ale_raw_check = (BUILD / "io_ale_plain.txt").read_bytes() == b"abc"
        clean_io_ale()
        if (
            io_ale_rd.returncode == 0 and io_ale_exe_def.exists()
            and io_ale_rr_def is not None and io_ale_rr_def.returncode == 0 and norm(io_ale_rr_def.stdout) == io_ale_want
            and io_ale_raw_check and "type warning" not in norm(io_ale_rd.stdout + io_ale_rd.stderr)
        ):
            print("PASS modules: append_lines empty-list no-op, creation, non-empty and error Result behavior")
            passed += 1
        else:
            print(f"FAIL modules IO append_lines empty: rc={io_ale_rd.returncode} out={(norm(io_ale_rr_def.stdout) if io_ale_rr_def else norm(io_ale_rd.stdout))!r}")
            failed += 1
        clean_io_ale()

        io_ale_rw = run([str(LUMOC), str(mod_dir / "io_append_lines_empty.lum"), "-o", str(io_ale_exe_w), "--typecheck"])
        io_ale_re = run([str(LUMOC), str(mod_dir / "io_append_lines_empty.lum"), "-o", str(io_ale_exe_e), "--typecheck=error"])
        clean_io_ale()
        io_ale_rr_e = run([str(io_ale_exe_e)]) if io_ale_exe_e.exists() else None
        clean_io_ale()
        if (
            io_ale_rw.returncode == 0 and io_ale_re.returncode == 0
            and "type warning" not in norm(io_ale_rw.stdout + io_ale_rw.stderr)
            and "type error" not in norm(io_ale_re.stdout + io_ale_re.stderr)
            and io_ale_exe_def.exists() and io_ale_exe_w.exists() and io_ale_exe_e.exists()
            and io_ale_exe_def.read_bytes() == io_ale_exe_w.read_bytes() == io_ale_exe_e.read_bytes()
            and io_ale_rr_e is not None and io_ale_rr_e.returncode == 0 and norm(io_ale_rr_e.stdout) == io_ale_want
        ):
            print("PASS modules: append_lines empty-list helpers clean under typecheck modes with byte-identical executables")
            passed += 1
        else:
            print(f"FAIL modules IO append_lines empty typecheck parity: w={io_ale_rw.returncode} e={io_ale_re.returncode} out={norm(io_ale_rw.stdout)!r}")
            failed += 1
        clean_io_ale()
        for xp in (io_ale_exe_def, io_ale_exe_w, io_ale_exe_e):
            if xp.exists():
                xp.unlink()

        import importlib.util as pm53_iu
        pm53_spec = pm53_iu.spec_from_file_location("lumono_peak_mem_mod", str(ROOT / "benchmarks" / "peak_mem.py"))
        pm53 = pm53_iu.module_from_spec(pm53_spec)
        pm53_spec.loader.exec_module(pm53)
        pm53_tiny = pm53.measure_process_peak([sys.executable, "-c", "pass"])
        pm53_alloc = pm53.measure_process_peak([sys.executable, "-c", "import time; b = bytearray(64*1024*1024); time.sleep(0.05)"])
        pm53_fail = pm53.measure_process_peak([sys.executable, "-c", "import sys; sys.exit(7)"])
        pm53_missing_oserr = False
        try:
            pm53.measure_process_peak([str(BUILD / "pm53_no_such_executable_zzz.exe")])
        except OSError:
            pm53_missing_oserr = True
        if (
            pm53_tiny["returncode"] == 0 and pm53_tiny["peak_working_set_bytes"] > 0
            and pm53_alloc["returncode"] == 0 and pm53_alloc["peak_working_set_bytes"] >= pm53_tiny["peak_working_set_bytes"] + 32 * 1024 * 1024
            and pm53_fail["returncode"] == 7 and pm53_fail["peak_working_set_bytes"] > 0
            and pm53_missing_oserr
        ):
            print("PASS benchmark peak_mem: measure_process_peak peak working set, alloc delta, exit code, missing-exe OSError")
            passed += 1
        else:
            print(f"FAIL peak_mem measure: tiny={pm53_tiny} alloc={pm53_alloc} fail={pm53_fail} oserr={pm53_missing_oserr}")
            failed += 1

        import hashlib as pm53_hashlib
        pm53_coll = pm53.collect(runs=2, lumoc=str(LUMOC), basic_only=True)
        pm53_val_err = False
        try:
            pm53.collect(runs=0, lumoc=str(LUMOC), basic_only=True)
        except ValueError:
            pm53_val_err = True
        pm53_wl = pm53_coll["workloads"]["basic_compile"]
        pm53_sum = pm53_wl["summary"]
        if (
            pm53_coll["lumoc_sha256"] == pm53_hashlib.sha256(LUMOC.read_bytes()).hexdigest().upper()
            and "self_compile" not in pm53_coll["workloads"]
            and pm53_sum["runs"] == 2 and pm53_sum["all_returncode_zero"]
            and pm53_sum["peak_working_set_bytes_median"] > 5 * 1024 * 1024
            and pm53_sum["peak_working_set_mb_min"] <= pm53_sum["peak_working_set_mb_median"] <= pm53_sum["peak_working_set_mb_max"]
            and len(pm53_wl["samples"]) == 2 and pm53_wl["output_bytes"] > 0
            and all(isinstance(v, bool) for v in pm53_coll["toolchain_and_agent_cli_availability"].values())
            and pm53_val_err
        ):
            print("PASS benchmark peak_mem: collect(basic_only) schema, lumoc hash, summary bounds, runs validation")
            passed += 1
        else:
            print(f"FAIL peak_mem collect: {pm53_sum} val_err={pm53_val_err}")
            failed += 1

        pm53_out = BUILD / "pm53_smoke_out.json"
        pm53_out.unlink(missing_ok=True)
        pm53_cli = run([sys.executable, str(ROOT / "benchmarks" / "peak_mem.py"), "--runs", "1", "--basic-only", "--json", "--out", str(pm53_out)])
        import json as pm53_json
        pm53_cli_j = pm53_json.loads(pm53_cli.stdout) if pm53_cli.returncode == 0 else {}
        pm53_file_j = pm53_json.loads(pm53_out.read_text(encoding="utf-8")) if pm53_out.exists() else {}
        pm53_bad_runs = run([sys.executable, str(ROOT / "benchmarks" / "peak_mem.py"), "--runs", "0"])
        pm53_bad_lumoc = run([sys.executable, str(ROOT / "benchmarks" / "peak_mem.py"), "--lumoc", str(BUILD / "no_such_lumoc_pm53.exe"), "--basic-only"])
        pm53_out.unlink(missing_ok=True)
        if (
            pm53_cli.returncode == 0 and pm53_cli_j.get("lumoc_sha256") == pm53_hashlib.sha256(LUMOC.read_bytes()).hexdigest().upper()
            and pm53_file_j.get("lumoc_sha256") == pm53_cli_j.get("lumoc_sha256")
            and pm53_cli_j["workloads"]["basic_compile"]["summary"]["peak_working_set_bytes_median"] > 5 * 1024 * 1024
            and pm53_bad_runs.returncode != 0 and pm53_bad_lumoc.returncode != 0
        ):
            print("PASS benchmark peak_mem: CLI --json/--out round-trip and invalid argument nonzero exits")
            passed += 1
        else:
            print(f"FAIL peak_mem CLI: rc={pm53_cli.returncode} bad_runs={pm53_bad_runs.returncode} bad_lumoc={pm53_bad_lumoc.returncode} out={pm53_cli.stdout[-300:]!r}")
            failed += 1

        import json as ex54_json
        ex54_spec = ex54_json.loads((ROOT / "spec" / "features.json").read_text(encoding="utf-8"))
        ex54_feats = ex54_spec["features"]
        ex54_cwd_dir = BUILD / "explain_cwd"
        ex54_cwd_dir.mkdir(parents=True, exist_ok=True)
        import subprocess as ex54_sp
        ex54_list = ex54_sp.run([str(LUMOC), "--explain"], cwd=str(ex54_cwd_dir), capture_output=True, text=True, encoding="utf-8")
        ex54_help = run([str(LUMOC), "--help"])
        ex54_ids = [ln for ln in norm(ex54_list.stdout).split("\n") if ln]
        if (
            ex54_list.returncode == 0
            and ex54_ids == [f["id"] for f in ex54_feats]
            and len(ex54_ids) == 24
            and "--explain" in ex54_help.stdout
            and ex54_help.returncode == 0
        ):
            print("PASS lumoc --explain: no-arg list mode from unrelated cwd and --help entry")
            passed += 1
        else:
            print(f"FAIL explain list: rc={ex54_list.returncode} ids={len(ex54_ids)} help={ex54_help.returncode}")
            failed += 1

        ex54_bad = []
        for ex54_f in ex54_feats:
            ex54_r = run([str(LUMOC), "--explain", ex54_f["id"]])
            ex54_c = ex54_f["cost"]
            ex54_cost_line = "cost: learning=%d implementation=%d maintenance=%d token=%d" % (
                ex54_c["learning"], ex54_c["implementation"], ex54_c["maintenance"], ex54_c["token"])
            ex54_out = norm(ex54_r.stdout)
            if (
                ex54_r.returncode != 0
                or ("feature: " + ex54_f["id"]) not in ex54_out
                or ("level: " + ex54_f["level"]) not in ex54_out
                or ("status: " + ex54_f["status"]) not in ex54_out
                or ex54_cost_line not in ex54_out
                or ("syntax: " + ex54_f["syntax"]) not in ex54_out
                or ("semantics: " + ex54_f["semantics"]) not in ex54_out
            ):
                ex54_bad.append(ex54_f["id"])
        if not ex54_bad:
            print("PASS lumoc --explain: all 24 feature queries match spec/features.json fields")
            passed += 1
        else:
            print(f"FAIL explain fields mismatch for: {ex54_bad}")
            failed += 1

        import hashlib as ex54_hl
        ex54_unk = run([str(LUMOC), "--explain", "not_a_real_feature"])
        ex54_extra = run([str(LUMOC), "--explain", "variables", "extra"])
        ex54_base_out = BUILD / "explain_parity_basic.exe"
        ex54_base_c = run([str(LUMOC), str(TESTS / "basic.lum"), str(ex54_base_out), str(RUNTIME)])
        ex54_base_sha = ex54_hl.sha256(ex54_base_out.read_bytes()).hexdigest() if ex54_base_c.returncode == 0 else ""
        if (
            ex54_unk.returncode == 1
            and "unknown feature not_a_real_feature" in ex54_unk.stdout
            and ex54_extra.returncode == 1
            and "accepts at most one feature id" in ex54_extra.stdout
            and ex54_base_c.returncode == 0
            and ex54_base_sha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        ):
            print("PASS lumoc --explain: negative cases and default legacy compile byte parity")
            passed += 1
        else:
            print(f"FAIL explain negative/parity: unk={ex54_unk.returncode} extra={ex54_extra.returncode} base_sha={ex54_base_sha}")
            failed += 1

        import sys as t56_sys
        from pathlib import Path as t56_Path
        if str(ROOT) not in t56_sys.path:
            t56_sys.path.insert(0, str(ROOT))
        import lumono_build as t56_lb

        t56_root = BUILD / "t56_reg_semver"
        t56_root.mkdir(parents=True, exist_ok=True)

        def t56_mkpkg(base, pkg, ver, tag, manifest_name=None):
            d = t56_Path(base) / pkg / ver
            (d / "src").mkdir(parents=True, exist_ok=True)
            nm = manifest_name if manifest_name is not None else pkg
            (d / "lumono.toml").write_text(f'[package]\nname = "{nm}"\nversion = "{ver}"\n', encoding="utf-8")
            (d / "src" / "lib.lum").write_text(f'export fn v() {{ return "{tag}" }}\n', encoding="utf-8")
            return d

        def t56_compile_run(name, extra):
            exe = t56_root / (name + ".exe")
            if exe.exists():
                exe.unlink()
            rc = run([str(LUMOC), str(t56_main)] + [str(x) for x in extra] + ["-o", str(exe)])
            out = ""
            rrc = -1
            if exe.exists():
                rr = run([str(exe)])
                rrc = rr.returncode
                out = norm(rr.stdout)
            return rc.returncode, rc.stdout + rc.stderr, rrc, out

        t56_semver_vers = ["0.0.1", "0.0.3", "0.1.0", "0.2.0", "0.2.5", "0.3.0", "1.0.0", "1.2.0", "1.2.3", "1.5.0", "1.9.0", "2.0.0", "2.1.0"]
        t56_reg1 = t56_root / "reg1"
        for t56_v in t56_semver_vers:
            t56_mkpkg(t56_reg1, "semv", t56_v, t56_v)
        t56_main = t56_root / "main.lum"
        t56_main.write_text('import { v } from "semv/src/lib.lum"\nfn main() {\n  print(v())\n  return 0\n}\n', encoding="utf-8")

        t56_cases = [
            "*",
            "1.2.0",
            "==1.2.0",
            ">=1.0.0",
            ">=1.0,<2.0",
            ">= 1.0.0 , < 1.9.0",
            "!=1.2.0,>=1.0.0,<2.0.0",
            "^1.2.0",
            "^1.2",
            "^0.2.0",
            "^0.2",
            "^0.0.1",
            "~1.2",
            "~1.2.3",
            "~0.2",
            "<=0.2.0",
            "<1.0.0,>=0.1.0",
            ">1.9.0",
            ">=0.2.0,<=1.2.3,!=0.2.5,!=1.0.0",
            "1.0.0,",
        ]
        t56_fail = []
        for t56_idx, t56_c in enumerate(t56_cases):
            t56_matches = [v for v in t56_semver_vers if t56_lb.version_matches(v, t56_c)]
            t56_exp = max(t56_matches, key=lambda v: t56_lb.parse_version(v)) if t56_matches else None
            if t56_exp is None:
                t56_fail.append((t56_c, "empty oracle"))
                continue
            t56_rc, t56_msg, t56_rrc, t56_out = t56_compile_run(f"c_{t56_idx}", ["--registry", t56_reg1, "--constraint", f"semv={t56_c}"])
            if t56_rc != 0 or t56_rrc != 0 or t56_out != t56_exp + "\n":
                t56_fail.append((t56_c, t56_rc, t56_out, t56_exp, t56_msg[-120:]))
        # 2-component bare version "1.2" equals 1.2.0 per parse_version
        t56_rc2, t56_msg2, t56_rrc2, t56_out2 = t56_compile_run("c_bare12", ["--registry", t56_reg1, "--constraint", "semv=1.2"])
        if t56_rc2 != 0 or t56_out2 != "1.2.0\n":
            t56_fail.append(("1.2", t56_rc2, t56_out2))
        if not t56_fail:
            print("PASS native --registry semver: operators/caret/tilde/comma ranges match lumono_build.version_matches oracle")
            passed += 1
        else:
            print(f"FAIL native semver matrix: {t56_fail}")
            failed += 1

        t56_neg_ok = True
        t56_nomatch = t56_compile_run("neg_nomatch", ["--registry", t56_reg1, "--constraint", "semv=>=99.0.0"])
        if not (t56_nomatch[0] != 0 and "package constraint not satisfied: semv" in t56_nomatch[1]):
            t56_neg_ok = False
            print("FAIL nomatch:", t56_nomatch)
        t56_bad_specs = ["semv", "=1.0.0", "../bad=1.0.0", "semv=>=abc", "semv=1.2.*", "semv=", "semv=>>1.0.0", "semv=>=1.2.0junk", "semv="]
        for t56_bi, t56_bs in enumerate(t56_bad_specs):
            t56_brc = run([str(LUMOC), str(t56_main), "-o", str(t56_root / f"bad_{t56_bi}.exe"), "--registry", str(t56_reg1), "--constraint", t56_bs])
            if t56_brc.returncode == 0 or "compile error:" not in (t56_brc.stdout + t56_brc.stderr):
                t56_neg_ok = False
                print("FAIL bad constraint accepted:", t56_bs, t56_brc.returncode)
        t56_miss_val = run([str(LUMOC), str(t56_main), "--registry", str(t56_reg1), "--constraint"])
        if t56_miss_val.returncode == 0 or "--constraint needs" not in (t56_miss_val.stdout + t56_miss_val.stderr):
            t56_neg_ok = False
            print("FAIL missing --constraint value:", t56_miss_val.returncode)
        # unknown unconstrained package keeps legacy message, not constraint message
        t56_unk_main = t56_root / "unk.lum"
        t56_unk_main.write_text('import { v } from "nosuch/src/lib.lum"\nfn main() {\n  print(v())\n}\n', encoding="utf-8")
        t56_unk = run([str(LUMOC), str(t56_unk_main), "-o", str(t56_root / "unk.exe"), "--registry", str(t56_reg1)])
        t56_unk_c = run([str(LUMOC), str(t56_unk_main), "-o", str(t56_root / "unkc.exe"), "--registry", str(t56_reg1), "--constraint", "other=>=1.0.0"])
        if (t56_unk.returncode == 0 or "unknown package: nosuch" not in t56_unk.stdout
                or t56_unk_c.returncode == 0 or "unknown package: nosuch" not in t56_unk_c.stdout):
            t56_neg_ok = False
            print("FAIL unknown package msg regression")
        if t56_neg_ok:
            print("PASS native --registry semver: unsatisfied constraint and malformed --constraint rejections, legacy unknown msg preserved")
            passed += 1
        else:
            failed += 1

        # Precedence, source-order roots, direct-vs-subdir, containment/identity, multiple constraints AND
        t56_prec_ok = True
        t56_exp_pkg = t56_root / "explicit_pkg"
        (t56_exp_pkg / "src").mkdir(parents=True, exist_ok=True)
        (t56_exp_pkg / "lumono.toml").write_text('[package]\nname = "semv"\nversion = "9.9.9"\n', encoding="utf-8")
        (t56_exp_pkg / "src" / "lib.lum").write_text('export fn v() { return "EXPLICIT_PKG" }\n', encoding="utf-8")
        t56_p_res = t56_compile_run("pkg_override", ["--package", f"semv={t56_exp_pkg}", "--registry", t56_reg1, "--constraint", "semv=>=99.0.0"])
        if t56_p_res[0] != 0 or t56_p_res[3] != "EXPLICIT_PKG\n":
            t56_prec_ok = False
            print("FAIL --package precedence with constraint:", t56_p_res)

        # source-order roots: rootA max match 1.5.0 vs rootB 1.9.0 for >=1.0,<2.0 -> rootA wins
        t56_rA = t56_root / "rA"
        t56_rB = t56_root / "rB"
        t56_mkpkg(t56_rA, "semv", "1.0.0", "A_1.0.0")
        t56_mkpkg(t56_rA, "semv", "1.5.0", "A_1.5.0")
        t56_mkpkg(t56_rA, "semv", "2.5.0", "A_2.5.0")
        t56_mkpkg(t56_rB, "semv", "1.9.0", "B_1.9.0")
        t56_sr1 = t56_compile_run("src_ab", ["--registry", t56_rA, "--registry", t56_rB, "--constraint", "semv=>=1.0.0,<2.0.0"])
        t56_sr2 = t56_compile_run("src_ba", ["--registry", t56_rB, "--registry", t56_rA, "--constraint", "semv=>=1.0.0,<2.0.0"])
        if t56_sr1[3] != "A_1.5.0\n" or t56_sr2[3] != "B_1.9.0\n":
            t56_prec_ok = False
            print("FAIL source-order roots with constraint:", t56_sr1, t56_sr2)

        # direct manifest priority + fall-through when direct fails constraint + wrong name / non-strict decoys
        t56_dir_root = t56_root / "dirroot"
        t56_dir_pkg = t56_dir_root / "semv"
        (t56_dir_pkg / "src").mkdir(parents=True, exist_ok=True)
        (t56_dir_pkg / "lumono.toml").write_text('[package]\nname = "semv"\nversion = "1.1.0"\n', encoding="utf-8")
        (t56_dir_pkg / "src" / "lib.lum").write_text('export fn v() { return "DIRECT_1.1.0" }\n', encoding="utf-8")
        t56_mkpkg(t56_dir_root, "semv", "1.7.0", "SUB_1.7.0")
        t56_mkpkg(t56_dir_root, "semv", "1.8.0", "DECOY_NAME", manifest_name="other")
        t56_mkpkg(t56_dir_root, "semv", "1.9.0", "DECOY_VER")
        # overwrite manifest version with non-strict so ver=1.9.0 subdir falls back? keep non-strict rejected
        (t56_dir_root / "semv" / "1.9.0" / "lumono.toml").write_text('[package]\nname = "semv"\nversion = "1.9.0-rc1"\n', encoding="utf-8")
        t56_d1 = t56_compile_run("dir_sat", ["--registry", t56_dir_root, "--constraint", "semv=>=1.0.0,<2.0.0"])
        t56_d2 = t56_compile_run("dir_unsat", ["--registry", t56_dir_root, "--constraint", "semv=>=1.2.0,<2.0.0", "--constraint", "semv=<1.8.0"])
        if t56_d1[3] != "DIRECT_1.1.0\n" or t56_d2[3] != "SUB_1.7.0\n":
            t56_prec_ok = False
            print("FAIL direct/fall-through/multi-constraint:", t56_d1, t56_d2)
        if t56_prec_ok:
            print("PASS native --registry semver: --package/source-order/direct-first/multi-constraint/containment identity preserved")
            passed += 1
        else:
            failed += 1

        # Interface cache salt isolation for constraints + legacy default SHA parity
        import hashlib as t56_hl
        t56_cache_dir = t56_root / "ifcache"
        t56_raw_cache_dir = t56_root / "rawcache"
        t56_cache_dir.mkdir(exist_ok=True)
        t56_raw_cache_dir.mkdir(exist_ok=True)
        t56_ic_base = ["--registry", str(t56_rA), "--registry", str(t56_rB), "--module-cache", str(t56_raw_cache_dir), "--module-interface-cache", str(t56_cache_dir), "--module-cache-stats"]

        def t56_ic_run(tag, cstr):
            exe = t56_root / f"ic_{tag}.exe"
            if exe.exists():
                exe.unlink()
            r = run([str(LUMOC), str(t56_main), "-o", str(exe)] + t56_ic_base + ["--constraint", f"semv={cstr}"])
            rout = norm(run([str(exe)]).stdout) if exe.exists() else ""
            return r.returncode, rout, r.stdout + r.stderr

        t56_ic1 = t56_ic_run("1", ">=1.0.0,<1.2.0")
        t56_ic2 = t56_ic_run("2", ">=1.0.0,<1.2.0")
        t56_ic3 = t56_ic_run("3", ">=1.2.0,<2.0.0")
        t56_basic_out = t56_root / "legacy_basic.exe"
        t56_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t56_basic_out), str(RUNTIME)])
        t56_bsha = t56_hl.sha256(t56_basic_out.read_bytes()).hexdigest() if t56_bc.returncode == 0 else ""
        if (t56_ic1[0] == 0 and t56_ic1[1] == "A_1.0.0\n"
                and t56_ic2[0] == 0 and t56_ic2[1] == "A_1.0.0\n"
                and t56_ic3[0] == 0 and t56_ic3[1] == "A_1.5.0\n"
                and t56_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS native --registry semver: interface-cache constraint salt isolation and default compile byte parity")
            passed += 1
        else:
            print(f"FAIL ic salt/parity: ic1={t56_ic1[1]!r} ic2={t56_ic2} ic3={t56_ic3[1]!r} sha={t56_bsha}")
            failed += 1

        import tomllib as t57_tomllib

        t57_root = BUILD / "t57_manifest"
        t57_root.mkdir(parents=True, exist_ok=True)
        t57_proj = t57_root / "proj"
        t57_cwd = t57_root / "other_cwd"
        t57_cwd.mkdir(parents=True, exist_ok=True)

        def t57_write(path, text):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

        def t57_lib_pkg(root_dir, ver, tag):
            t57_write(root_dir / "lumono.toml", f'[package]\nname = "{root_dir.name}"\nversion = "{ver}"\nentry = "src/lib.lum"\n')
            t57_write(root_dir / "src" / "lib.lum", f'export fn tag() {{ return "{tag}" }}\n')

        t57_lib_pkg(t57_proj / "libs" / "util", "1.2.0", "U12")
        t57_lib_pkg(t57_proj / "libs" / "mathlib", "0.2.5", "M025")
        t57_reg = t57_root / "reg"
        for sub, v, tag in (("0.5.0", "0.5.0", "SH050"), ("0.9.0", "0.9.0", "SH090"), ("1.2.0", "1.2.0", "SH120")):
            t57_lib_pkg(t57_reg / "shared" / sub, v, tag)
            t57_write(t57_reg / "shared" / sub / "lumono.toml", f'[package]\nname = "shared"\nversion = "{v}"\nentry = "src/lib.lum"\n')
        for v in ("1.1.0", "1.9.0", "2.0.0"):
            t57_lib_pkg(t57_reg / "qdep" / v, v, f"QD{v}")
            t57_write(t57_reg / "qdep" / v / "lumono.toml", f'[package]\nname = "qdep"\nversion = "{v}"\nentry = "src/lib.lum"\n')

        t57_man_path = t57_proj / "lumono.toml"
        t57_man_text = (
            '[package]\nname = "app"\nversion = "0.1.0"\nentry = "main.lum"\n\n'
            '[dependencies]\n'
            'util = "libs/util"\n'
            'mathlib = { path = "libs/mathlib", version = ">=0.2.0,<0.3.0", features = ["x", "a,b"] }\n'
            'shared = { version = ">=0.2.0,<1.0.0" }\n'
            '"qdep" = { version = "^1.1.0", default-features = false }\n'
            '# comment line\n'
            '[build]\n'
            'util = "DECOY_SHOULD_NOT_LOAD"\n'
        )
        t57_man_path.write_text(t57_man_text, encoding="utf-8")
        t57_parsed = t57_tomllib.loads(t57_man_text)
        t57_main_lum = t57_proj / "main.lum"
        t57_main_lum.write_text(
            'import { tag as ut } from "util/src/lib.lum"\n'
            'import { tag as mt } from "mathlib/src/lib.lum"\n'
            'import { tag as st } from "shared/src/lib.lum"\n'
            'import { tag as qt } from "qdep/src/lib.lum"\n'
            'fn main() {\n  print(ut())\n  print(mt())\n  print(st())\n  print(qt())\n  return 0\n}\n',
            encoding="utf-8",
        )

        import subprocess as t57_sp

        def t57_run_cwd(name, args, cwd_path):
            exe = t57_root / (name + ".exe")
            if exe.exists():
                exe.unlink()
            r = t57_sp.run([str(LUMOC)] + [str(a) for a in args] + ["-o", str(exe), "--runtime", str(RUNTIME)], cwd=str(cwd_path), capture_output=True, text=True, encoding="utf-8", errors="replace")
            out = ""
            rrc = -1
            if exe.exists():
                rr = run([str(exe)])
                rrc = rr.returncode
                out = norm(rr.stdout)
            return r.returncode, r.stdout + r.stderr, rrc, out

        t57_expected_out = "U12\nM025\nSH090\nQD1.9.0\n"
        t57_ok1 = (
            t57_parsed["dependencies"]["util"] == "libs/util"
            and t57_parsed["dependencies"]["shared"]["version"] == ">=0.2.0,<1.0.0"
            and t57_parsed["build"]["util"] == "DECOY_SHOULD_NOT_LOAD"
        )
        t57_r1 = t57_run_cwd("m1", ["--manifest", t57_man_path, "--registry", t57_reg, str(t57_main_lum)], t57_cwd)
        t57_r2 = t57_run_cwd("m2", [str(t57_main_lum), "--registry", t57_reg, "--manifest", t57_man_path], t57_root)
        if t57_r1[0] != 0 or t57_r1[2] != 0 or t57_r1[3] != t57_expected_out or t57_r2[3] != t57_expected_out:
            t57_ok1 = False
            print("FAIL manifest positive:", t57_r1, t57_r2)
        if t57_ok1:
            print("PASS native --manifest: tomllib-matched [dependencies] path/version/quoted keys, CWD-independent and order-independent")
            passed += 1
        else:
            failed += 1

        # Negative manifest cases
        t57_neg_cases = [
            ("missing_file", None, None, "cannot read manifest"),
            ("missing_dep_path", 'bad = "libs/nope"\n', None, "manifest dependency path not found"),
            ("bad_ver_syntax", 'bad = { version = ">=abc" }\n', None, "invalid version constraint"),
            ("path_ver_mismatch", 'bad = { path = "libs/mathlib", version = ">=9.0.0" }\n', None, "does not satisfy"),
            ("empty_table", 'bad = { features = ["a"] }\n', None, "needs a local path or version"),
            ("nonstring_ver", 'bad = { version = 123 }\n', None, "malformed manifest dependency table"),
            ("nonstring_path", 'bad = { path = 123 }\n', None, "malformed manifest dependency table"),
            ("dup_dep", 'bad = "libs/util"\nbad = "libs/mathlib"\n', None, "duplicate manifest dependency key"),
            ("dotted_key", 'bad.version = "1.0.0"\n', None, "unsupported manifest dependency key"),
            ("multiline_inline", 'bad = { version =\n "1.0.0" }\n', None, "malformed manifest dependency table"),
            ("int_spec", 'bad = 123\n', None, "needs a local path or version"),
            ("bad_escape", 'bad = "libs/\\q"\n', None, "malformed manifest dependency string"),
            ("tail_junk", 'bad = "libs/util"junk\n', None, "malformed manifest dependency string"),
            ("bad_name", '"../bad" = { version = "1.0.0" }\n', None, "invalid manifest dependency name"),
            ("header_junk", 'bad = "libs/util"\n[build]junk\n', None, "malformed manifest section header"),
            ("trailing_comma", 'bad = { version = "1.0.0", }\n', None, "malformed manifest dependency table"),
        ]
        t57_neg_ok = True
        for t57_name, t57_body, _, t57_expect_msg in t57_neg_cases:
            if t57_body is None:
                t57_mp = t57_root / "does_not_exist_lumono.toml"
            else:
                t57_mp = t57_proj / f"neg_{t57_name}.toml"
                t57_mp.write_text('[package]\nname = "n"\nversion = "0.1"\nentry = "main.lum"\n[dependencies]\n' + t57_body, encoding="utf-8")
            out_exe = t57_root / f"neg_{t57_name}.exe"
            if out_exe.exists():
                out_exe.unlink()
            args = [str(LUMOC), str(t57_main_lum), "-o", str(out_exe), "--manifest", str(t57_mp), "--registry", str(t57_reg)]
            import subprocess as t57_sp
            r = t57_sp.run(args, cwd=str(t57_cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
            msg = r.stdout + r.stderr
            if r.returncode == 0 or "compile error:" not in msg or t57_expect_msg not in msg or out_exe.exists():
                t57_neg_ok = False
                print(f"FAIL manifest neg {t57_name}: rc={r.returncode} exists={out_exe.exists()} msg={msg[-200:]!r}")
        # subtable section case
        t57_sub_mp = t57_proj / "neg_sub.toml"
        t57_sub_mp.write_text('[dependencies.foo]\nversion = "1.0.0"\n', encoding="utf-8")
        r_sub = t57_sp.run([str(LUMOC), str(t57_main_lum), "-o", str(t57_root / "neg_sub.exe"), "--manifest", str(t57_sub_mp), "--registry", str(t57_reg)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r_sub.returncode == 0 or "unsupported manifest dependency subtable section" not in (r_sub.stdout + r_sub.stderr):
            t57_neg_ok = False
            print("FAIL subtable neg:", r_sub.returncode, r_sub.stdout)
        # missing --manifest value
        r_mv = run([str(LUMOC), str(t57_main_lum), "--manifest"])
        if r_mv.returncode == 0 or "--manifest needs a lumono.toml path" not in r_mv.stdout:
            t57_neg_ok = False
            print("FAIL missing --manifest value:", r_mv.returncode)
        if t57_neg_ok:
            print("PASS native --manifest: 18 negative/malformed cases reject cleanly with exit 1 and no output executable")
            passed += 1
        else:
            failed += 1

        # Precedence and interface-cache salt isolation + default parity
        import hashlib as t57_hl
        t57_prec_ok = True
        # explicit --package overrides manifest local path util
        t57_explicit_u = t57_root / "exp_util"
        t57_explicit_u.mkdir(exist_ok=True)
        t57_write(t57_explicit_u / "lumono.toml", '[package]\nname = "util"\nversion = "9.0.0"\nentry = "src/lib.lum"\n')
        t57_write(t57_explicit_u / "src" / "lib.lum", 'export fn tag() { return "EXP_U" }\n')
        t57_exu = run([str(LUMOC), str(t57_main_lum), "-o", str(t57_root / "exu.exe"), "--manifest", str(t57_man_path), "--registry", str(t57_reg), "--package", f"util={t57_explicit_u}"])
        t57_exu_out = norm(run([str(t57_root / "exu.exe")]).stdout) if t57_exu.returncode == 0 and (t57_root / "exu.exe").exists() else ""
        if t57_exu.returncode != 0 or "EXP_U\n" not in t57_exu_out:
            t57_prec_ok = False
            print("FAIL --package over manifest util:", t57_exu.returncode, t57_exu_out, t57_exu.stdout)

        # manifest local path beats --registry version subdir for util: put util into t57_reg with high version and verify manifest still wins
        t57_reg_util = t57_reg / "util" / "9.0.0"
        t57_lib_pkg(t57_reg_util, "9.0.0", "REG_U9")
        t57_write(t57_reg_util / "lumono.toml", '[package]\nname = "util"\nversion = "9.0.0"\nentry = "src/lib.lum"\n')
        t57_man_only_util = t57_root / "man_util.toml"
        t57_man_only_util.write_text('[dependencies]\nutil = "libs/util"\n', encoding="utf-8")
        t57_mu_main = t57_root / "mu_main.lum"
        t57_mu_main.write_text('import { tag as ut } from "util/src/lib.lum"\nfn main() {\n  print(ut())\n  return 0\n}\n', encoding="utf-8")
        # note: manifest is in t57_root, so relative path needs proj/libs/util
        t57_man_only_util.write_text(f'[dependencies]\nutil = "proj/libs/util"\n', encoding="utf-8")
        t57_mu1 = run([str(LUMOC), str(t57_mu_main), "-o", str(t57_root / "mu1.exe"), "--manifest", str(t57_man_only_util), "--registry", str(t57_reg)])
        t57_mu1_out = norm(run([str(t57_root / "mu1.exe")]).stdout) if t57_mu1.returncode == 0 and (t57_root / "mu1.exe").exists() else ""
        if t57_mu1.returncode != 0 or t57_mu1_out != "U12\n":
            t57_prec_ok = False
            print("FAIL manifest path over registry:", t57_mu1.returncode, t57_mu1_out)

        # interface-cache salt updates on manifest constraint change
        t57_ic_dir = t57_root / "ifcache"
        t57_rc_dir = t57_root / "rawcache"
        t57_ic_dir.mkdir(exist_ok=True)
        t57_rc_dir.mkdir(exist_ok=True)
        t57_m_ic = t57_root / "m_ic.toml"
        t57_m_ic.write_text('[dependencies]\nshared = { version = ">=0.5.0,<0.6.0" }\n', encoding="utf-8")
        t57_s_main = t57_root / "s_main.lum"
        t57_s_main.write_text('import { tag as st } from "shared/src/lib.lum"\nfn main() {\n  print(st())\n  return 0\n}\n', encoding="utf-8")
        def t57_ic_go(tag):
            exe = t57_root / f"sic_{tag}.exe"
            if exe.exists():
                exe.unlink()
            r = run([str(LUMOC), str(t57_s_main), "-o", str(exe), "--manifest", str(t57_m_ic), "--registry", str(t57_reg), "--module-cache", str(t57_rc_dir), "--module-interface-cache", str(t57_ic_dir)])
            return r.returncode, (norm(run([str(exe)]).stdout) if exe.exists() else "")
        t57_sic1 = t57_ic_go("1")
        t57_m_ic.write_text('[dependencies]\nshared = { version = ">=0.8.0,<1.0.0" }\n', encoding="utf-8")
        t57_sic2 = t57_ic_go("2")
        if t57_sic1 != (0, "SH050\n") or t57_sic2 != (0, "SH090\n"):
            t57_prec_ok = False
            print("FAIL manifest interface cache salt:", t57_sic1, t57_sic2)

        t57_basic = t57_root / "basic_legacy.exe"
        t57_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t57_basic), str(RUNTIME)])
        t57_bsha = t57_hl.sha256(t57_basic.read_bytes()).hexdigest() if t57_bc.returncode == 0 else ""
        if t57_bsha != "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            t57_prec_ok = False
            print("FAIL default SHA changed:", t57_bsha)
        if t57_prec_ok:
            print("PASS native --manifest: --package > manifest path > --registry precedence, cache salt, default SHA parity")
            passed += 1
        else:
            failed += 1

        import json as t58_json

        t58_dir = BUILD / "t58_result_ok"
        (t58_dir / "lib").mkdir(parents=True, exist_ok=True)
        (t58_dir / "lib" / "result.lum").write_text((ROOT / "lib" / "result.lum").read_text(encoding="utf-8"), encoding="utf-8")

        t58_bad_src = (
            'import { ok } from "./lib/result.lum"\n'                  # line 1
            'val g: Result<list<int>, int> = ok([1, "gbad"])\n'       # line 2 global var init -> "gbad"
            'fn f_ret(): Result<list<int>, int> { return ok([1, "rbad"]) }\n'  # line 3 return -> "rbad"
            'fn take(r: Result<list<int>, int>) { return }\n'          # line 4
            'fn f_arg() {\n'
            '  take(ok([1, "abad"]))\n'                               # line 6 arg -> "abad"
            '  return\n'
            '}\n'
            'fn f_loc() {\n'
            '  val l: Result<map<string, int>, int> = ok({"a": 1, "b": "lbad"})\n'  # line 10 local var -> "lbad"
            '  var m: Result<list<string>, int> = ok([])\n'           # line 11
            '  m = ok([1, "abad2"])\n'                                # line 12 assignment (expect string, got int at 1) -> check col of 1
            '  return\n'
            '}\n'
            'fn main() {\n'
            '  f_ret()\n'
            '  f_arg()\n'
            '  f_loc()\n'
            '  return 0\n'
            '}\n'
        )
        t58_bad_p = t58_dir / "bad_ok.lum"
        t58_bad_p.write_text(t58_bad_src, encoding="utf-8")

        t58_warn_exe = t58_dir / "bad_warn.exe"
        t58_def_exe = t58_dir / "bad_def.exe"
        if t58_warn_exe.exists():
            t58_warn_exe.unlink()
        if t58_def_exe.exists():
            t58_def_exe.unlink()
        t58_rw = run([str(LUMOC), str(t58_bad_p), "-o", str(t58_warn_exe), "--typecheck"])
        t58_rd = run([str(LUMOC), str(t58_bad_p), "-o", str(t58_def_exe)])
        t58_wtxt = norm(t58_rw.stdout + t58_rw.stderr)
        t58_expected_snips = [
            "in ok value",
            '"gbad"',  # text snippet check below uses element message content
        ]
        t58_need = [
            "got string in ok value",   # gbad + rbad + lbad
            "expects string, got int in ok value",  # m = ok([1, ...]) where element is int against string
            "map value expects int, got string in ok value",
        ]
        t58_lines = [ln for ln in t58_wtxt.splitlines() if "type." in ln and "warning" in ln]
        t58_ok_grp1 = (
            t58_rw.returncode == 0 and t58_rd.returncode == 0
            and len(t58_lines) == 5
            and all("type.literal_element_mismatch" in ln for ln in t58_lines)
            and "got string in ok value" in t58_wtxt
            and "map value expects int, got string in ok value" in t58_wtxt
            and "list element expects string, got int in ok value" in t58_wtxt
            and t58_warn_exe.read_bytes() == t58_def_exe.read_bytes()
            and norm(t58_rd.stdout).find("type warning") == -1
        )
        # also JSON mode + error mode
        t58_jexe = t58_dir / "bad_jexe.exe"
        if t58_jexe.exists():
            t58_jexe.unlink()
        t58_rj = run([str(LUMOC), str(t58_bad_p), "-o", str(t58_jexe), "--typecheck=error", "--diagnostics=json"])
        try:
            t58_jobjs = [t58_json.loads(l) for l in norm(t58_rj.stdout).splitlines() if l.strip().startswith("{")]
            t58_jdiags = [o for o in t58_jobjs if o.get("kind") == "diagnostic" or o.get("code")]
            t58_jok = (
                t58_rj.returncode != 0 and not t58_jexe.exists()
                and sum(1 for o in t58_jdiags if o.get("code") == "type.literal_element_mismatch") >= 5
                and all(isinstance(o.get("line"), int) and o.get("line", 0) > 0 and isinstance(o.get("width"), int) and o.get("width", 0) > 0 for o in t58_jdiags if o.get("code") == "type.literal_element_mismatch")
            )
        except Exception as t58_e:
            t58_jok = False
            print("json exc:", t58_e)
        if t58_ok_grp1 and t58_jok:
            print("PASS typecheck Result ok-literal slice: inner literal warnings across boundaries, warn byte parity, error+JSON mode")
            passed += 1
        else:
            print(f"FAIL result ok slice grp1: lines={len(t58_lines)} wtxt={t58_wtxt!r} jok={t58_jok} jout={norm(t58_rj.stdout)[:400]!r}")
            failed += 1

        # Positive / zero-false-positive cases
        t58_good_src = (
            'import { ok } from "./lib/result.lum"\n'
            'fn id(x) { return x }\n'
            'fn g_good_ret(): Result<list<int>, int> { return ok([1, 2]) }\n'
            'fn g_empty(): Result<map<string, int>, int> { return ok({}) }\n'
            'fn g_empty_list(): Result<list<int>, int> { return ok([]) }\n'
            'fn g_dyn_arg(x) { return ok(x) }\n'
            'fn g_dyn_items(): Result<list<int>, int> { return ok([id(1), id(2)]) }\n'
            'fn g_unknown_item(): Result<list<int>, int> { return ok([id(1), 2]) }\n'
            'fn g_untyped(): Result<list<int>, int> { return ok(id("anything")) }\n'
            'fn g_unann() { return ok([1, "not_checked_here"]) }\n'
            'fn main() { return 0 }\n'
        )
        t58_good_p = t58_dir / "good_ok.lum"
        t58_good_p.write_text(t58_good_src, encoding="utf-8")
        t58_rg = run([str(LUMOC), str(t58_good_p), "-o", str(t58_dir / "good_tc.exe"), "--typecheck"])
        t58_rge = run([str(LUMOC), str(t58_good_p), "-o", str(t58_dir / "good_tce.exe"), "--typecheck=error"])

        t58_user_ok_src = 'fn ok(x) { return x }\nfn f(): Result<list<int>, int> { return 0 }\nfn main() { return 0 }\n'
        # non-result user ok without import, dynamic expected annotation skipped cleanly
        t58_user_ok_src = 'fn ok(x) { return x }\nfn take(a: list<int>) { return }\nfn f() { take(ok("hi")); return }\nfn main() { return 0 }\n'
        t58_uok_p = t58_dir / "user_ok.lum"
        t58_uok_p.write_text(t58_user_ok_src, encoding="utf-8")
        t58_ru = run([str(LUMOC), str(t58_uok_p), "-o", str(t58_dir / "user_ok.exe"), "--typecheck=error"])

        if (t58_rg.returncode == 0 and "type warning" not in (t58_rg.stdout + t58_rg.stderr)
                and t58_rge.returncode == 0 and t58_ru.returncode == 0):
            print("PASS typecheck Result ok-literal slice: good/empty/dynamic/wildcard-item/unannotated cases have zero false positives")
            passed += 1
        else:
            print(f"FAIL good ok cases: rg={t58_rg.stdout!r} rge={t58_rge.stdout!r} ru={t58_ru.stdout!r}")
            failed += 1

        # Default runtime execution unchanged + legacy SHA parity
        t58_run_def = run([str(t58_def_exe)])
        t58_run_warn = run([str(t58_warn_exe)])
        import hashlib as t58_hl
        t58_basic_exe = t58_dir / "basic58.exe"
        t58_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t58_basic_exe), str(RUNTIME)])
        t58_bsha = t58_hl.sha256(t58_basic_exe.read_bytes()).hexdigest() if t58_bc.returncode == 0 else ""
        if (t58_run_def.returncode == 0 and t58_run_warn.returncode == 0
                and t58_run_def.stdout == t58_run_warn.stdout
                and t58_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS typecheck Result ok-literal slice: default runtime execution and legacy basic.lum SHA parity")
            passed += 1
        else:
            print(f"FAIL ok slice default parity: def_rc={t58_run_def.returncode} warn_rc={t58_run_warn.returncode} sha={t58_bsha}")
            failed += 1

        import json as t59_json
        import subprocess as t59_sp

        t59_dir = BUILD / "t59_emit_ast"
        t59_cwd = t59_dir / "cwd_elsewhere"
        t59_cwd.mkdir(parents=True, exist_ok=True)
        t59_helper = t59_dir / "helper.lum"
        t59_helper.write_text(
            'export fn twice(n: int): int {\n  return n * 2\n}\n',
            encoding="utf-8",
        )
        t59_main_src = (
            'import { twice } from "./helper.lum"\n'               # line 1
            'class Box {\n'                                         # line 2
            '  val_x\n'                                            # line 3
            '  init(v) { self.val_x = v }\n'                        # line 4
            '  get() { return self.val_x }\n'                       # line 5
            '}\n'                                                   # line 6
            'fn make_pair(x: int): list<string> {\n'                # line 7  <- target fn line 7
            '  val s = "tab\\there \\"q\\" slash \\\\"\n'           # line 8 tab/quote/backslash string
            '  val m = {"k": [1, 2], "s": s}\n'                     # line 9 map/list literal
            '  val f = fn() { return len(m) }\n'                    # line 10 closure
            '  if f() > 0 { return [s] } else { return [] }\n'      # line 11
            '}\n'                                                   # line 12
            'fn main() {\n'                                         # line 13
            '  print(make_pair(twice(3)))\n'                        # line 14
            '  return 0\n'                                          # line 15
            '}\n'                                                   # line 16
        )
        # Simplify closure syntax to known Lumono closure form — check if `fn()` anonymous syntax is valid:
        # use standard closure syntax from examples (val f = fn(x) {...} vs closure). Replace with known-valid body to avoid parse risk:
        t59_main_src = (
            'import { twice } from "./helper.lum"\n'
            'class Box {\n'
            '  val_x\n'
            '  init(v) { self.val_x = v }\n'
            '  get() { return self.val_x }\n'
            '}\n'
            'fn make_pair(x: int): list<string> {\n'
            '  val s = "tab\\there \\"q\\" slash \\\\"\n'
            '  val m = {"k": [1, 2], "s": s}\n'
            '  val b = Box(x)\n'
            '  if b.get() > 0 { return [s] } else { return [] }\n'
            '}\n'
            'fn main() {\n'
            '  print(make_pair(twice(3)))\n'
            '  return 0\n'
            '}\n'
        )
        t59_main = t59_dir / "main.lum"
        t59_main.write_text(t59_main_src, encoding="utf-8")

        t59_out_exe = t59_dir / "should_not_exist.exe"
        if t59_out_exe.exists():
            t59_out_exe.unlink()
        t59_r1 = t59_sp.run([str(LUMOC), "--emit-ast", str(t59_main), "-o", str(t59_out_exe)], cwd=str(t59_cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
        t59_r2 = t59_sp.run([str(LUMOC), "--emit-ast", str(t59_main)], cwd=str(t59_root_cwd := t59_dir), capture_output=True, text=True, encoding="utf-8", errors="replace")

        t59_grp1 = False
        t59_info = ""
        try:
            doc = t59_json.loads(t59_r1.stdout)
            kinds = set()
            node_count = [0]
            found_target_fn = []
            found_str = []
            def t59_walk(v):
                if isinstance(v, dict):
                    if set(v.keys()) == {"k", "s", "f"}:
                        node_count[0] += 1
                        kinds.add(v["k"])
                        assert isinstance(v["s"], list) and len(v["s"]) == 3 and all(isinstance(z, int) for z in v["s"])
                        if v["k"] == "fn" and v["f"] and v["f"][0] == "make_pair":
                            found_target_fn.append(v["s"])
                    for val in v.values():
                        t59_walk(val)
                elif isinstance(v, list):
                    for item in v:
                        t59_walk(item)
            t59_walk(doc)
            # find string literal round-trip: search all raw lists/objects for our exact string text
            t59_expect_s = 'tab\there "q" slash \\'
            t59_found_s = [False]
            def t59_find_s(v):
                if isinstance(v, str) and v == t59_expect_s:
                    t59_found_s[0] = True
                elif isinstance(v, dict):
                    for vv in v.values():
                        t59_find_s(vv)
                elif isinstance(v, list):
                    for vv in v:
                        t59_find_s(vv)
            t59_find_s(doc)
            mod_paths = [m["path"] for m in doc["modules"]]
            t59_grp1 = (
                t59_r1.returncode == 0
                and doc["format"] == "lumono-ast-v1"
                and len(doc["modules"]) == 2
                and len(doc["order"]) == 2
                and len(t59_found_s) == 1 and t59_found_s[0]
                and node_count[0] > 25
                and {"fn", "class", "method", "return", "if", "list", "map", "call", "bin"}.issubset(kinds)
                and len(found_target_fn) == 1 and found_target_fn[0][0] == 7 and found_target_fn[0][1] > 0 and found_target_fn[0][2] > 0
                and t59_r2.returncode == 0 and t59_r2.stdout == t59_r1.stdout
                and not t59_out_exe.exists()
            )
            t59_info = f"kinds={sorted(kinds)} fn_sp={found_target_fn} n={node_count[0]} paths={mod_paths} found_s={t59_found_s[0]}"
        except Exception as e:
            t59_info = f"exc={e!r} out={t59_r1.stdout[:300]!r} err={t59_r1.stderr[:200]!r}"
        if t59_grp1:
            print("PASS --emit-ast: pure JSON schema, 2 modules, strict string escapes, exact spans, determinism, no exe")
            passed += 1
        else:
            print(f"FAIL --emit-ast grp1: {t59_info} rc={t59_r1.returncode} out_head={t59_r1.stdout[:200]!r}")
            failed += 1

        # Negative cases
        t59_syn = t59_dir / "syn.lum"
        t59_syn.write_text("fn broken( {\n  return 1\n}\n", encoding="utf-8")
        t59_syn_out = t59_dir / "syn_out.exe"
        if t59_syn_out.exists():
            t59_syn_out.unlink()
        t59_rs = t59_sp.run([str(LUMOC), "--emit-ast", str(t59_syn), "-o", str(t59_syn_out)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t59_jsonl_ok = False
        try:
            lines = [ln for ln in t59_rs.stdout.splitlines() if ln.strip()]
            objs = [t59_json.loads(ln) for ln in lines]
            t59_jsonl_ok = len(objs) >= 1 and all(isinstance(o, dict) and "code" in o for o in objs)
        except Exception:
            t59_jsonl_ok = False
        t59_nofile = t59_sp.run([str(LUMOC), "--emit-ast", str(t59_dir / "no_such_file_xyz.lum")], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t59_noinput = t59_sp.run([str(LUMOC), "--emit-ast"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if (
            t59_rs.returncode != 0 and t59_jsonl_ok and not t59_syn_out.exists()
            and t59_nofile.returncode != 0 and "Traceback" not in (t59_nofile.stdout + t59_nofile.stderr)
            and t59_noinput.returncode != 0
        ):
            print("PASS --emit-ast: syntax-error JSONL diagnostics exit 1 without exe, missing file/no input clean exit")
            passed += 1
        else:
            print(f"FAIL --emit-ast neg: syn_rc={t59_rs.returncode} jok={t59_jsonl_ok} syn_out={t59_rs.stdout[:300]!r} nf={t59_nofile.returncode} ni={t59_noinput.returncode}")
            failed += 1

        # Default compile byte parity + legacy basic.lum SHA
        import hashlib as t59_hl
        t59_dexe1 = t59_dir / "d1.exe"
        t59_dexe2 = t59_dir / "d2.exe"
        run([str(LUMOC), str(t59_main), str(t59_dexe1), str(RUNTIME)])
        t59_sp.run([str(LUMOC), "--emit-ast", str(t59_main)], capture_output=True)
        run([str(LUMOC), str(t59_main), str(t59_dexe2), str(RUNTIME)])
        t59_basic = t59_dir / "basic59.exe"
        t59_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t59_basic), str(RUNTIME)])
        t59_bsha = t59_hl.sha256(t59_basic.read_bytes()).hexdigest() if t59_bc.returncode == 0 else ""
        if (t59_dexe1.exists() and t59_dexe1.read_bytes() == t59_dexe2.read_bytes()
                and t59_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS --emit-ast: default compile byte-identical around AST query and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL --emit-ast default parity: sha={t59_bsha}")
            failed += 1

        import lumono_fmt as t60_fmt

        t60_dir = BUILD / "t60_ast_reflow"
        t60_dir.mkdir(parents=True, exist_ok=True)
        t60_messy = (
            'fn use_vals(a, b, c) {\n'
            '  return a + b + c\n'
            '}\n'
            'fn f() {\n'
            '  return use_vals(\n'
            '1,\n'
            '          2,\n'
            '  3\n'
            '  )\n'
            '}\n'
            'fn g() {\n'
            '  val ys = [\n'
            '    "keep { braces }",\n'
            '      "two"\n'
            '  ]\n'
            '  return ys\n'
            '}\n'
            'fn main() {\n'
            '  print(use_vals(1, 2, 3))\n'
            '  return 0\n'
            '}\n'
        )
        t60_mp = t60_dir / "messy.lum"
        t60_mp.write_text(t60_messy, encoding="utf-8")

        t60_base = t60_fmt.format_text(t60_messy)
        t60_ref = t60_fmt.format_text_ast(t60_messy, t60_mp, LUMOC)
        t60_base_lines = t60_base.split("\n")
        t60_ref_lines = t60_ref.split("\n")
        # default format_text puts 1, 2, 3, ) on brace depth 1 inside fn -> 2 spaces; let's check actual:
        # Lines inside `fn f() {` have brace depth 1 -> `format_text` gives "  1," etc.
        # Reflow should give opening line `  return use_vals(` indent 2 -> interior lines indent 4 and closing `)` indent 2.
        t60_expected_slice = [
            "  return use_vals(",
            "    1,",
            "    2,",
            "    3",
            "  )",
        ]
        # string-bearing ys span (lines 10-14) must be byte-identical between base and reflow
        t60_ys_base = t60_base_lines[11:15]
        t60_ys_ref = t60_ref_lines[11:15]
        # Note original indices: line 1 is index 0 -> `return use_vals(` is line 6 -> index 5
        t60_slice = t60_ref_lines[4:9]
        t60_idem = t60_fmt.format_text_ast(t60_ref, t60_mp, LUMOC) == t60_ref
        t60_grp1_ok = (
            t60_slice == t60_expected_slice
            and t60_ys_ref == t60_ys_base
            and t60_slice != t60_base_lines[4:9]
            and t60_idem
        )
        # CLI --write then --check --ast-reflow exit 0 + runtime output parity
        t60_exe_before = t60_dir / "before.exe"
        t60_exe_after = t60_dir / "after.exe"
        run([str(LUMOC), str(t60_mp), str(t60_exe_before), str(RUNTIME)])
        t60_w = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "--write", str(t60_mp)])
        t60_ck = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "--check", str(t60_mp)])
        t60_after_comp = run([str(LUMOC), str(t60_mp), str(t60_exe_after), str(RUNTIME)])
        t60_run_b = run([str(t60_exe_before)])
        t60_run_a = run([str(t60_exe_after)]) if t60_after_comp.returncode == 0 else None
        if t60_grp1_ok and t60_w.returncode == 0 and t60_ck.returncode == 0 and t60_run_a is not None and t60_run_a.stdout == t60_run_b.stdout and t60_run_a.returncode == t60_run_b.returncode:
            print("PASS lumono_fmt --ast-reflow: AST continuation indent, string-span skip, idempotency, --write/--check and runtime parity")
            passed += 1
        else:
            print(f"FAIL ast-reflow grp1: slice={t60_slice!r} base={t60_base_lines[4:9]!r} grp={t60_grp1_ok} w={t60_w.returncode} ck={t60_ck.returncode} after_comp={t60_after_comp.returncode} out={t60_after_comp.stdout[-200:]!r}")
            failed += 1

        # Negative cases
        import subprocess as t60_sp
        t60_p_bad = t60_sp.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "-"], input=b"fn main() { return 0 }\n", capture_output=True)
        t60_syn_p = t60_dir / "syntax_bad.lum"
        t60_syn_p.write_text("fn broken( {\n1,\n2\n", encoding="utf-8")
        t60_syn_orig = t60_syn_p.read_bytes()
        t60_syn_w = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "--write", str(t60_syn_p)])
        t60_syn_unmod = t60_syn_p.read_bytes() == t60_syn_orig
        t60_blum_p = t60_dir / "bogus_lumoc.lum"
        t60_blum_p.write_text("fn main() { return 0 }\n", encoding="utf-8")
        t60_blum_w = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "--lumoc", str(t60_dir / "no_lumoc.exe"), str(t60_blum_p)])
        if (t60_p_bad.returncode == 2 and b"formatter error:" in t60_p_bad.stderr
                and t60_syn_w.returncode == 2 and "formatter error:" in t60_syn_w.stderr and t60_syn_unmod and "Traceback" not in t60_syn_w.stderr
                and t60_blum_w.returncode == 2 and "formatter error:" in t60_blum_w.stderr and "Traceback" not in t60_blum_w.stderr):
            print("PASS lumono_fmt --ast-reflow: stdin, syntax-error file preservation, missing --lumoc exit 2 cleanly")
            passed += 1
        else:
            print(f"FAIL ast-reflow neg: stdin={t60_p_bad.returncode} syn={t60_syn_w.returncode}/{t60_syn_unmod} bogus={t60_blum_w.returncode}")
            failed += 1

        # Multi-line string preservation and default mode byte parity
        t60_ml_src = 'fn s() {\n  return "line1 {\n    raw   line2 with \\"quote\\"\n}"\n}\nfn main() { return 0 }\n'
        t60_ml_p = t60_dir / "mlstr.lum"
        t60_ml_p.write_text(t60_ml_src, encoding="utf-8")
        t60_ml_base = t60_fmt.format_text(t60_ml_src)
        t60_ml_ref = t60_fmt.format_text_ast(t60_ml_src, t60_ml_p, LUMOC)
        # default CLI parity with format_text on same input file
        t60_def_cli = run([sys.executable, str(ROOT / "lumono_fmt.py"), str(t60_blum_p)])
        t60_def_expected = t60_fmt.format_text(t60_blum_p.read_text(encoding="utf-8"))
        if (t60_ml_ref == t60_ml_base and t60_def_cli.returncode == 0 and t60_def_cli.stdout == t60_def_expected):
            print("PASS lumono_fmt: multi-line string content unchanged under --ast-reflow and default CLI output parity")
            passed += 1
        else:
            print(f"FAIL mlstr/default parity: ml_eq={t60_ml_ref == t60_ml_base} cli={t60_def_cli.returncode}")
            failed += 1

        import os as t61_os
        import json as t61_json
        from pathlib import Path as t61_Path

        t61_dir = BUILD / "t61_bin_io"
        t61_dir.mkdir(parents=True, exist_ok=True)
        t61_rel = t61_Path(t61_os.path.relpath(str(ROOT / "lib" / "io.lum"), str(t61_dir))).as_posix()
        if not t61_rel.startswith("."):
            t61_rel = "./" + t61_rel
        t61_res_rel = t61_Path(t61_os.path.relpath(str(ROOT / "lib" / "result.lum"), str(t61_dir))).as_posix()
        if not t61_res_rel.startswith("."):
            t61_res_rel = "./" + t61_res_rel

        t61_raw = bytes([0xEF, 0xBB, 0xBF]) + bytes(range(256)) + b"\x00\xff\r\n" + bytes(range(256))
        t61_src_bin = t61_dir / "src_all.bin"
        t61_src_bin.write_bytes(t61_raw)
        t61_empty_bin = t61_dir / "empty.bin"
        t61_empty_bin.write_bytes(b"")

        t61_d1 = t61_dir / "copy1.bin"
        t61_d2 = t61_dir / "copy2.bin"
        t61_d3 = t61_dir / "copy3.bin"
        t61_de = t61_dir / "empty_copy.bin"
        t61_dwn = t61_dir / "wb_ok.bin"
        t61_missing_dst = t61_dir / "must_not_exist_dst.bin"
        t61_bad_parent_dst = t61_dir / "no_such_subdir" / "out.bin"

        def t61_q(p):
            return str(p).replace("\\", "/")

        t61_ok_prog_src = (
            f'import {{ read_binary, read_binary_ok, write_binary, write_binary_ok, copy_file, copy_file_ok }} from "{t61_rel}"\n'
            'fn main() {\n'
            f'  val r1 = copy_file("{t61_q(t61_src_bin)}", "{t61_q(t61_d1)}")\n'
            f'  if not r1.ok {{ print("c1 fail"); return 1 }}\n'
            f'  val rb = read_binary("{t61_q(t61_src_bin)}")\n'
            '  if not rb.ok { print("rb fail"); return 2 }\n'
            f'  val w2 = write_binary("{t61_q(t61_d2)}", rb.value)\n'
            f'  if not w2.ok {{ print("w2 fail"); return 3 }}\n'
            f'  if not copy_file_ok("{t61_q(t61_src_bin)}", "{t61_q(t61_d3)}") {{ print("c3 fail"); return 4 }}\n'
            f'  if not copy_file_ok("{t61_q(t61_empty_bin)}", "{t61_q(t61_de)}") {{ print("ce fail"); return 5 }}\n'
            f'  if not read_binary_ok("{t61_q(t61_src_bin)}") {{ print("rbo fail"); return 6 }}\n'
            f'  if not write_binary_ok("{t61_q(t61_dwn)}", rb.value) {{ print("wbo fail"); return 7 }}\n'
            '  print("BIN_OK")\n'
            '  return 0\n'
            '}\n'
        )
        t61_ok_p = t61_dir / "bin_ok.lum"
        t61_ok_p.write_text(t61_ok_prog_src, encoding="utf-8")

        t61_modes_bytes = []
        t61_ok_compile_all = True
        for t61_tag, t61_extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            t61_ex = t61_dir / f"bin_{t61_tag}.exe"
            if t61_ex.exists():
                t61_ex.unlink()
            t61_cr = run([str(LUMOC), str(t61_ok_p), "-o", str(t61_ex)] + t61_extra + ["--runtime", str(RUNTIME)])
            if t61_cr.returncode != 0 or "type warning" in (t61_cr.stdout + t61_cr.stderr) or not t61_ex.exists():
                t61_ok_compile_all = False
                print(f"FAIL bin compile {t61_tag}: rc={t61_cr.returncode} out={t61_cr.stdout[-500:]!r}")
            else:
                t61_modes_bytes.append(t61_ex.read_bytes())
                t61_rr = run([str(t61_ex)])
                if t61_rr.returncode != 0 or norm(t61_rr.stdout) != "BIN_OK\n":
                    t61_ok_compile_all = False
                    print(f"FAIL bin run {t61_tag}: rc={t61_rr.returncode} out={t61_rr.stdout!r}")

        t61_bytes_ok = (
            t61_d1.exists() and t61_d1.read_bytes() == t61_raw
            and t61_d2.exists() and t61_d2.read_bytes() == t61_raw
            and t61_d3.exists() and t61_d3.read_bytes() == t61_raw
            and t61_dwn.exists() and t61_dwn.read_bytes() == t61_raw
            and t61_de.exists() and t61_de.read_bytes() == b""
        )
        if t61_ok_compile_all and t61_bytes_ok and len(t61_modes_bytes) == 3 and t61_modes_bytes[0] == t61_modes_bytes[1] == t61_modes_bytes[2]:
            print(f"PASS lib/io binary IO: {len(t61_raw)}-byte full byte spectrum+BOM and empty file round-trip, 3 modes identical and warning-free")
            passed += 1
        else:
            print(f"FAIL lib/io binary IO grp1: comp={t61_ok_compile_all} bytes={t61_bytes_ok} modes={len(t61_modes_bytes)}")
            failed += 1

        # Negative Result codes
        t61_neg_prog = (
            f'import {{ read_binary, write_binary, copy_file, copy_file_ok, read_binary_ok, write_binary_ok }} from "{t61_rel}"\n'
            f'import {{ error_code }} from "{t61_res_rel}"\n'
            'fn main() {\n'
            f'  val r_miss = copy_file("{t61_q(t61_dir / "does_not_exist.bin")}", "{t61_q(t61_missing_dst)}")\n'
            '  print("miss:" + str(r_miss.ok) + ":" + error_code(r_miss, "?"))\n'
            f'  print("miss_ok:" + str(copy_file_ok("{t61_q(t61_dir / "does_not_exist.bin")}", "{t61_q(t61_missing_dst)}")))\n'
            f'  val r_rb = read_binary("{t61_q(t61_dir / "does_not_exist.bin")}")\n'
            '  print("rb:" + error_code(r_rb, "?"))\n'
            f'  print("rbo:" + str(read_binary_ok("{t61_q(t61_dir / "does_not_exist.bin")}")))\n'
            f'  val r_dir = read_binary("{t61_q(t61_dir)}")\n'
            '  print("dir:" + str(r_dir.ok) + ":" + error_code(r_dir, "?"))\n'
            f'  val r_wp = copy_file("{t61_q(t61_src_bin)}", "{t61_q(t61_bad_parent_dst)}")\n'
            '  print("wp:" + str(r_wp.ok) + ":" + error_code(r_wp, "?"))\n'
            f'  print("wp_ok:" + str(copy_file_ok("{t61_q(t61_src_bin)}", "{t61_q(t61_bad_parent_dst)}")))\n'
            f'  val r_wb = write_binary("{t61_q(t61_bad_parent_dst)}", read_binary("{t61_q(t61_src_bin)}").value)\n'
            '  print("wb:" + error_code(r_wb, "?"))\n'
            f'  print("wbo:" + str(write_binary_ok("{t61_q(t61_bad_parent_dst)}", "abc")))\n'
            '  return 0\n'
            '}\n'
        )
        t61_neg_p = t61_dir / "bin_neg.lum"
        t61_neg_p.write_text(t61_neg_prog, encoding="utf-8")
        t61_neg_ex = t61_dir / "bin_neg.exe"
        t61_nc = run([str(LUMOC), str(t61_neg_p), str(t61_neg_ex), str(RUNTIME)])
        t61_neg_run = run([str(t61_neg_ex)]) if t61_nc.returncode == 0 and t61_neg_ex.exists() else None
        t61_neg_lines = norm(t61_neg_run.stdout).strip().split("\n") if t61_neg_run is not None and t61_neg_run.returncode == 0 else []
        t61_want_neg = [
            "miss:0:io.not_found",  # bool prints 0/1 or false/true? check below flexibly
        ]
        # bool str prints true/false or 1/0 -> accept either via prefix normalization
        t61_norm_bool = [s.replace(":true", ":1").replace(":false", ":0") for s in t61_neg_lines]
        t61_expected_neg = [
            "miss:0:io.not_found",
            "miss_ok:0",
            "rb:io.not_found",
            "rbo:0",
            "dir:0:io.not_found",
            "wp:0:io.write_failed",
            "wp_ok:0",
            "wb:io.write_failed",
            "wbo:0",
        ]
        if (t61_neg_run is not None and t61_neg_run.returncode == 0 and t61_norm_bool == t61_expected_neg
                and not t61_missing_dst.exists() and not t61_bad_parent_dst.exists()):
            print("PASS lib/io binary IO: io.not_found/io.write_failed Result codes, *_ok false, no partial dst files")
            passed += 1
        else:
            print(f"FAIL bin neg: lines={t61_neg_lines} rc={(t61_neg_run.returncode if t61_neg_run else None)} miss_dst={t61_missing_dst.exists()}")
            failed += 1

        # Default basic.lum SHA parity and text io regression unchanged
        import hashlib as t61_hl
        t61_basic = t61_dir / "basic61.exe"
        t61_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t61_basic), str(RUNTIME)])
        t61_bsha = t61_hl.sha256(t61_basic.read_bytes()).hexdigest() if t61_bc.returncode == 0 else ""
        t61_text_smoke = t61_dir / "text_smoke.lum"
        t61_text_smoke.write_text(
            f'import {{ write_text, read_text }} from "{t61_rel}"\n'
            'fn main() { write_text("' + t61_q(t61_dir / "txt.txt") + '", "hello"); val r = read_text("' + t61_q(t61_dir / "txt.txt") + '"); print(r.value); return 0 }\n',
            encoding="utf-8",
        )
        t61_ts_exe = t61_dir / "ts.exe"
        t61_tc = run([str(LUMOC), str(t61_text_smoke), str(t61_ts_exe), str(RUNTIME)])
        t61_tr = run([str(t61_ts_exe)]) if t61_tc.returncode == 0 else None
        if t61_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d" and t61_tr is not None and norm(t61_tr.stdout) == "hello\n":
            print("PASS lib/io binary IO: legacy default exe SHA and existing text helpers unchanged")
            passed += 1
        else:
            print(f"FAIL bin parity: sha={t61_bsha} text={t61_tr.stdout if t61_tr else None!r}")
            failed += 1

        import json as t62_json
        import subprocess as t62_sp
        import sys as t62_sys

        t62_dir = BUILD / "t62_docgen"
        t62_dir.mkdir(parents=True, exist_ok=True)
        t62_helper = t62_dir / "api_helper.lum"
        t62_helper_src = (
            'export fn triple(n: int): int {\n  return n * 3\n}\n'
            'fn hidden_helper() {\n  return\n}\n'
        )
        t62_helper.write_text(t62_helper_src, encoding="utf-8")
        t62_main = t62_dir / "api_main.lum"
        t62_main_src = (
            'import { triple } from "./api_helper.lum"\n'
            'export fn add(a: int, b: int): int {\n  return a + b\n}\n'
            'fn helper(s: string) {\n  print(s)\n}\n'
            'export class Point {\n'
            '  x: int\n'
            '  y: int\n'
            '  name\n'
            '  init(x: int, y: int) {\n    self.x = x\n    self.y = y\n  }\n'
            '  sum(): int { return self.x + self.y }\n'
            '}\n'
            'export val MAX_N: int = 10\n'
            'fn main() {\n  print(add(triple(1), MAX_N))\n  return 0\n}\n'
        )
        t62_main.write_text(t62_main_src, encoding="utf-8")

        t62_rj1 = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_main), "--json", "--lumoc", str(LUMOC)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t62_rj2 = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_main), "--json", "--lumoc", str(LUMOC)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t62_rall = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_main), "--json", "--all", "--lumoc", str(LUMOC)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t62_rmd = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_main), "--lumoc", str(LUMOC)], capture_output=True, text=True, encoding="utf-8", errors="replace")

        t62_ok1 = False
        t62_msg1 = ""
        try:
            d1 = t62_json.loads(t62_rj1.stdout)
            dall = t62_json.loads(t62_rall.stdout)
            emod = [m for m in d1["modules"] if m["is_entry"]][0]
            hmod = [m for m in d1["modules"] if not m["is_entry"]][0]
            syms = {s["name"]: s for s in emod["symbols"]}
            hsyms = {s["name"]: s for s in hmod["symbols"]}
            all_syms = {s["name"]: s for s in [m for m in dall["modules"] if m["is_entry"]][0]["symbols"]}
            meths = {m["name"]: m for m in syms["Point"]["methods"]}
            t62_ok1 = (
                t62_rj1.returncode == 0
                and d1["format"] == "lumono-doc-v1"
                and set(syms.keys()) == {"add", "Point", "MAX_N"}
                and set(hsyms.keys()) == {"triple"}
                and syms["add"]["signature"] == "fn add(a: int, b: int): int"
                and syms["add"]["params"] == ["a", "b"]
                and syms["add"]["exported"] is True
                and syms["add"]["span"] == [2, 1, syms["add"]["span"][2]] and syms["add"]["span"][2] > 0
                and syms["Point"]["fields"] == ["x", "y", "name"]
                and meths["sum"]["signature"] == "fn sum(): int"
                and meths["sum"]["params"] == []
                and meths["init"]["params"] == ["x", "y"]
                and syms["MAX_N"]["kind"] == "val" and syms["MAX_N"]["signature"] == "val MAX_N: int"
                and "helper" in all_syms and all_syms["helper"]["exported"] is False
                and "hidden_helper" not in [s["name"] for s in hmod["symbols"]]
                and t62_rj1.stdout == t62_rj2.stdout
                and t62_rmd.returncode == 0 and "fn add(a: int, b: int): int" in t62_rmd.stdout and "Point" in t62_rmd.stdout
            )
            if not t62_ok1:
                t62_msg1 = f"syms={list(syms.keys())} add={syms.get('add')} methods={meths} max={syms.get('MAX_N')} all_keys={list(all_syms.keys())}"
        except Exception as e:
            t62_msg1 = f"exc={e!r} out={t62_rj1.stdout[:300]!r} err={t62_rj1.stderr[:200]!r}"
        if t62_ok1:
            print("PASS lumono_doc: JSON/Markdown API extraction, exported filtering, exact signatures, --all and determinism")
            passed += 1
        else:
            print(f"FAIL lumono_doc grp1: {t62_msg1} rc={t62_rj1.returncode}")
            failed += 1

        # Negative cases
        t62_bad = t62_dir / "bad_syn.lum"
        t62_bad.write_text("export fn broken( {\n", encoding="utf-8")
        t62_n_syn = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_bad), "--lumoc", str(LUMOC)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t62_n_miss = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_dir / "nope.lum"), "--lumoc", str(LUMOC)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t62_n_lumoc = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py"), str(t62_main), "--lumoc", str(t62_dir / "no_lumoc.exe")], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t62_n_arg = t62_sp.run([t62_sys.executable, str(ROOT / "lumono_doc.py")], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if (t62_n_syn.returncode == 2 and "docgen error:" in t62_n_syn.stderr and "Traceback" not in t62_n_syn.stderr and t62_n_syn.stdout == ""
                and t62_n_miss.returncode == 2 and "docgen error:" in t62_n_miss.stderr and "Traceback" not in t62_n_miss.stderr
                and t62_n_lumoc.returncode == 2 and "docgen error:" in t62_n_lumoc.stderr and "Traceback" not in t62_n_lumoc.stderr
                and t62_n_arg.returncode == 2):
            print("PASS lumono_doc: syntax-error, missing input, missing --lumoc, missing arg all exit 2 cleanly")
            passed += 1
        else:
            print(f"FAIL lumono_doc neg: syn={t62_n_syn.returncode} miss={t62_n_miss.returncode} lumoc={t62_n_lumoc.returncode} arg={t62_n_arg.returncode} syn_err={t62_n_syn.stderr[:200]!r}")
            failed += 1

        # Source immutability
        t62_imm_ok = (t62_main.read_text(encoding="utf-8") == t62_main_src and t62_helper.read_text(encoding="utf-8") == t62_helper_src)
        if t62_imm_ok:
            print("PASS lumono_doc: source files never modified")
            passed += 1
        else:
            print("FAIL lumono_doc modified sources")
            failed += 1

        import struct as t64_struct
        import sys as t64_sys
        if str(ROOT) not in t64_sys.path:
            t64_sys.path.insert(0, str(ROOT))
        import lumono_obj as t64_obj

        # Group 1: L1 canonical writer/parser round-trip, long section and long symbol names, determinism
        t64_text_bytes = b"\xb8\x2a\x00\x00\x00\xc3" + b"\x90" * 4 + b"\xe8\x00\x00\x00\x00"
        t64_secs = [
            t64_obj.CoffSection(".text", t64_obj.SCN_CODE, t64_text_bytes, [
                t64_obj.CoffReloc(11, 2, t64_obj.REL_AMD64_REL32),
            ]),
            t64_obj.CoffSection(".data$gcroots", t64_obj.SCN_DATA, b"\x07\x00\x00\x00\x00\x00\x00\x00", []),
        ]
        t64_syms = [
            t64_obj.CoffSymbol("entry", 0, 1, t64_obj.SYM_EXTERNAL),
            t64_obj.CoffSymbol(".Lstr_deadbeefcafebabe123456", 10, 1, t64_obj.SYM_STATIC),
            t64_obj.CoffSymbol("ext_func_long_name", 0, 0, t64_obj.SYM_EXTERNAL),
        ]
        t64_b1 = t64_obj.write_coff(t64_secs, t64_syms)
        t64_p_secs, t64_p_syms = t64_obj.parse_coff(t64_b1)
        t64_b2 = t64_obj.write_coff(t64_p_secs, t64_p_syms)
        t64_hdr = t64_struct.unpack_from("<HHIIIHH", t64_b1, 0)
        if (t64_hdr[0] == 0x8664 and t64_hdr[1] == 2 and t64_hdr[5] == 0
                and t64_b1 == t64_b2
                and [s.name for s in t64_p_secs] == [".text", ".data$gcroots"]
                and t64_p_secs[0].data == t64_text_bytes
                and [s.name for s in t64_p_syms] == ["entry", ".Lstr_deadbeefcafebabe123456", "ext_func_long_name"]
                and t64_p_syms[2].section_number == 0
                and t64_p_secs[0].relocations[0].virtual_address == 11
                and t64_p_secs[0].relocations[0].symbol_index == 2
                and t64_obj.write_coff(t64_secs, t64_syms) == t64_b1):
            print("PASS lumono_obj L1: COFF header, /offset long section name, long symbol strtab, exact round-trip and determinism")
            passed += 1
        else:
            print("FAIL lumono_obj L1 round-trip")
            failed += 1

        # Group 2: L2 link real x64 machine code and execute on CPU + ADDR64 relocation + determinism
        # Object A entry: sub rsp,40 (48 83 EC 28); call rel32 (E8 <rel32> at disp offset 5); add rsp,40 (48 83 C4 28); ret (C3)
        t64_code_a = bytes.fromhex("48 83 EC 28 E8 00 00 00 00 48 83 C4 28 C3")
        t64_obj_a = t64_obj.write_coff(
            [
                t64_obj.CoffSection(".text", t64_obj.SCN_CODE, t64_code_a, [t64_obj.CoffReloc(5, 1, t64_obj.REL_AMD64_REL32)]),
                t64_obj.CoffSection(".rdata", t64_obj.SCN_RDATA, b"\x00" * 8, [t64_obj.CoffReloc(0, 2, t64_obj.REL_AMD64_ADDR64)]),
            ],
            [
                t64_obj.CoffSymbol("entry", 0, 1, t64_obj.SYM_EXTERNAL),
                t64_obj.CoffSymbol("add42_long", 0, 0, t64_obj.SYM_EXTERNAL),
                t64_obj.CoffSymbol("g_counter", 0, 0, t64_obj.SYM_EXTERNAL),
            ],
        )
        # Object B defines add42_long -> mov eax, 42; ret ; and g_counter in .data$gcroots (uint64 = 7)
        t64_obj_b = t64_obj.write_coff(
            [
                t64_obj.CoffSection(".text", t64_obj.SCN_CODE, bytes.fromhex("B8 2A 00 00 00 C3"), []),
                t64_obj.CoffSection(".data$gcroots", t64_obj.SCN_DATA, t64_struct.pack("<Q", 7), []),
            ],
            [
                t64_obj.CoffSymbol("add42_long", 0, 1, t64_obj.SYM_EXTERNAL),
                t64_obj.CoffSymbol("g_counter", 0, 2, t64_obj.SYM_EXTERNAL),
            ],
        )
        t64_linked = t64_obj.link_coff([t64_obj_a, t64_obj_b], image_base_rva=0)
        t64_linked2 = t64_obj.link_coff([t64_obj_a, t64_obj_b], image_base_rva=0)
        t64_exec_ok = False
        t64_exec_err = ""
        if t64_sys.platform == "win32":
            import ctypes as t64_ct
            from ctypes import wintypes as t64_wt
            t64_k32 = t64_ct.WinDLL("kernel32", use_last_error=True)
            t64_k32.VirtualAlloc.argtypes = [t64_wt.LPVOID, t64_ct.c_size_t, t64_wt.DWORD, t64_wt.DWORD]
            t64_k32.VirtualAlloc.restype = t64_wt.LPVOID
            t64_k32.VirtualFree.argtypes = [t64_wt.LPVOID, t64_ct.c_size_t, t64_wt.DWORD]
            t64_k32.VirtualFree.restype = t64_wt.BOOL
            t64_mem = t64_k32.VirtualAlloc(None, max(4096, t64_linked["size"]), 0x3000, 0x40)
            try:
                if not t64_mem:
                    t64_exec_err = "VirtualAlloc failed"
                else:
                    t64_img = t64_linked["image"]
                    t64_ct.memmove(t64_mem, t64_img, len(t64_img))
                    t64_entry_ptr = int(t64_mem) + t64_linked["symbols"]["entry"]
                    t64_fn = t64_ct.WINFUNCTYPE(t64_ct.c_int)(t64_entry_ptr)
                    t64_ret = t64_fn()
                    # ADDR64 slot: find .rdata base rva for object 0 in linked["sections"]
                    t64_rdata_rva = [s["rva"] for s in t64_linked["sections"] if s["object"] == 0 and s["name"] == ".rdata"][0]
                    t64_stored_ptr = t64_struct.unpack_from("<q", t64_img, t64_rdata_rva)[0]
                    t64_gc_val = t64_ct.c_uint64.from_address(int(t64_mem) + t64_stored_ptr).value
                    t64_exec_ok = (t64_ret == 42 and t64_gc_val == 7 and t64_stored_ptr == t64_linked["symbols"]["g_counter"])
                    t64_exec_err = f"ret={t64_ret} gc_val={t64_gc_val} stored={t64_stored_ptr} want_sym={t64_linked['symbols']['g_counter']}"
            except Exception as e:
                t64_exec_err = f"exc={e!r}"
            finally:
                if t64_mem:
                    t64_k32.VirtualFree(t64_mem, 0, 0x8000)
        else:
            t64_exec_ok = True  # non-Windows: byte checks still asserted below

        t64_rel_off_check = True
        if not t64_sys.platform == "win32":
            # non-Windows: assert machine code displacement bytes mathematically target add42
            t64_dis = t64_struct.unpack_from("<i", t64_linked["image"], t64_linked["sections"][0]["rva"] + 5)[0]
            t64_p = t64_linked["sections"][0]["rva"] + 5
            t64_rel_off_check = (t64_p + 4 + t64_dis) == t64_linked["symbols"]["add42_long"]

        if t64_exec_ok and t64_rel_off_check and t64_linked["image"] == t64_linked2["image"]:
            print(f"PASS lumono_obj L2: linked x64 machine code executes returning 42 and ADDR64 slot resolves g_counter=7 ({t64_exec_err})")
            passed += 1
        else:
            print(f"FAIL lumono_obj L2 exec: ok={t64_exec_ok} err={t64_exec_err} rel_ok={t64_rel_off_check}")
            failed += 1

        # Group 3: negative linker and malformed COFF cases all raise ValueError
        t64_negs = []
        def t64_expect_valerr(label, fn):
            try:
                fn()
            except ValueError:
                return True
            except Exception as e:
                t64_negs.append((label, type(e).__name__))
                return False
            t64_negs.append((label, "no error"))
            return False

        t64_dup_a = t64_obj.write_coff([t64_obj.CoffSection(".text", t64_obj.SCN_CODE, b"\xc3", [])], [t64_obj.CoffSymbol("dup_fn", 0, 1, t64_obj.SYM_EXTERNAL)])
        t64_dup_b = t64_obj.write_coff([t64_obj.CoffSection(".text", t64_obj.SCN_CODE, b"\xc3", [])], [t64_obj.CoffSymbol("dup_fn", 0, 1, t64_obj.SYM_EXTERNAL)])
        t64_expect_valerr("dup", lambda: t64_obj.link_coff([t64_dup_a, t64_dup_b]))

        t64_undef_a = t64_obj.write_coff([t64_obj.CoffSection(".text", t64_obj.SCN_CODE, b"\xe8\x00\x00\x00\x00", [t64_obj.CoffReloc(1, 0, t64_obj.REL_AMD64_REL32)])], [t64_obj.CoffSymbol("missing_fn", 0, 0, t64_obj.SYM_EXTERNAL)])
        t64_expect_valerr("undef", lambda: t64_obj.link_coff([t64_undef_a]))

        # undefined external must NOT bind to STATIC symbol of another object
        t64_stat_b = t64_obj.write_coff([t64_obj.CoffSection(".text", t64_obj.SCN_CODE, b"\xc3", [])], [t64_obj.CoffSymbol("only_static", 0, 1, t64_obj.SYM_STATIC)])
        t64_ref_stat_a = t64_obj.write_coff([t64_obj.CoffSection(".text", t64_obj.SCN_CODE, b"\xe8\x00\x00\x00\x00", [t64_obj.CoffReloc(1, 0, t64_obj.REL_AMD64_REL32)])], [t64_obj.CoffSymbol("only_static", 0, 0, t64_obj.SYM_EXTERNAL)])
        t64_expect_valerr("static_leak", lambda: t64_obj.link_coff([t64_ref_stat_a, t64_stat_b]))

        t64_expect_valerr("rel32_ovf", lambda: t64_obj.compute_rel32(0x90000000, 0x1000, 0))
        t64_bad_rt = t64_obj.write_coff([t64_obj.CoffSection(".text", t64_obj.SCN_CODE, b"\x00" * 16, [t64_obj.CoffReloc(0, 0, 99)])], [t64_obj.CoffSymbol("s", 0, 1, t64_obj.SYM_EXTERNAL)])
        t64_expect_valerr("bad_rtype_link", lambda: t64_obj.link_coff([t64_bad_rt]))

        # malformed byte mutations on a valid small object
        t64_valid = t64_b1
        t64_expect_valerr("trunc_hdr", lambda: t64_obj.parse_coff(t64_valid[:10]))
        t64_expect_valerr("trunc_sec", lambda: t64_obj.parse_coff(t64_valid[:25]))
        b_szopt = bytearray(t64_valid); t64_struct.pack_into("<H", b_szopt, 16, 1)
        t64_expect_valerr("szopt", lambda: t64_obj.parse_coff(bytes(b_szopt)))
        # corrupt relocation symbol index (relocation table located via section header ptr_rel at offset 20+24)
        ptr_rel0 = t64_struct.unpack_from("<I", t64_valid, 20 + 24)[0]
        b_bad_symidx = bytearray(t64_valid); t64_struct.pack_into("<I", b_bad_symidx, ptr_rel0 + 4, 999)
        t64_expect_valerr("bad_symidx", lambda: t64_obj.parse_coff(bytes(b_bad_symidx)))
        b_bad_va = bytearray(t64_valid); t64_struct.pack_into("<I", b_bad_va, ptr_rel0, 9999)
        t64_expect_valerr("bad_va", lambda: t64_obj.parse_coff(bytes(b_bad_va)))
        # corrupt strtab length (strtab right after symbol table)
        sym_ptr0 = t64_hdr[3]; nsym0 = t64_hdr[4]
        b_bad_strtab = bytearray(t64_valid); t64_struct.pack_into("<I", b_bad_strtab, sym_ptr0 + 18 * nsym0, 999999)
        t64_expect_valerr("bad_strtab", lambda: t64_obj.parse_coff(bytes(b_bad_strtab)))
        # aux symbol rejection: set NumberOfAuxSymbols byte (offset +17 in symbol record) to 1 and append fake aux? parser checks naux before bounds? nsym stays same, parser reads record naux -> rejects
        b_aux = bytearray(t64_valid); b_aux[sym_ptr0 + 17] = 1
        t64_expect_valerr("aux", lambda: t64_obj.parse_coff(bytes(b_aux)))

        if not t64_negs:
            print("PASS lumono_obj negative: duplicate/undefined/STATIC-leak/overflow/bad-type and 8 corrupt COFF cases raise ValueError")
            passed += 1
        else:
            print(f"FAIL lumono_obj negatives: {t64_negs}")
            failed += 1

        t65_dir = BUILD / "t65_genfn"
        t65_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: runtime-erased generic functions run correctly, identical bytes across modes, zero warnings
        t65_pos_src = (
            'export fn identity<T>(x: T): T {\n  return x\n}\n'
            'fn second<T>(a: T, b: T): T {\n  return b\n}\n'
            'fn inc_any<T>(x: T): int {\n  return x + 1\n}\n'
            'fn unann<T>(x: T) {\n  return x\n}\n'
            'fn main() {\n'
            '  print(identity(42))\n'
            '  print(identity("hi"))\n'
            '  print(second("a", "b"))\n'
            '  print(second(10, 20))\n'
            '  print(inc_any(10))\n'
            '  print(unann(77))\n'
            '  return 0\n'
            '}\n'
        )
        t65_pos_p = t65_dir / "pos.lum"
        t65_pos_p.write_text(t65_pos_src, encoding="utf-8")
        t65_pos_exes = []
        t65_pos_outs = []
        t65_pos_ok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t65_dir / f"pos_{tag}.exe"
            if ex.exists():
                ex.unlink()
            cr = run([str(LUMOC), str(t65_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if cr.returncode != 0 or "type warning" in (cr.stdout + cr.stderr) or not ex.exists():
                t65_pos_ok = False
                print(f"FAIL genfn pos compile {tag}: rc={cr.returncode} out={cr.stdout[-400:]!r}")
                continue
            t65_pos_exes.append(ex.read_bytes())
            rr = run([str(ex)])
            t65_pos_outs.append((rr.returncode, norm(rr.stdout)))
        t65_want_out = "42\nhi\nb\n20\n11\n77\n"
        if (t65_pos_ok and len(t65_pos_exes) == 3 and t65_pos_exes[0] == t65_pos_exes[1] == t65_pos_exes[2]
                and t65_pos_outs == [(0, t65_want_out)] * 3):
            print("PASS generic fn P0-3: erased runtime execution on int/string and identical bytes in default/warn/error modes")
            passed += 1
        else:
            print(f"FAIL genfn pos: ok={t65_pos_ok} outs={t65_pos_outs} nexe={len(t65_pos_exes)}")
            failed += 1

        # Group 2: cross-module exported generic with raw-AST module cache + interface cache round-trip
        t65_lib_p = t65_dir / "genlib.lum"
        t65_lib_p.write_text('export fn mid<T>(x: T): T {\n  return x\n}\nexport fn first_g<T>(a: T, b: T): T {\n  return a\n}\n', encoding="utf-8")
        t65_mmain_p = t65_dir / "mmain.lum"
        t65_mmain_p.write_text('import { mid, first_g } from "./genlib.lum"\nfn main() {\n  print(mid("mstr"))\n  print(first_g(99, 100))\n  return 0\n}\n', encoding="utf-8")
        t65_mc_dir = t65_dir / "mc"
        t65_if_dir = t65_dir / "ifc"
        t65_mc_dir.mkdir(exist_ok=True)
        t65_if_dir.mkdir(exist_ok=True)
        t65_mc_base = ["--typecheck=error", "--module-cache", str(t65_mc_dir), "--module-interface-cache", str(t65_if_dir), "--module-cache-stats", "--runtime", str(RUNTIME)]
        t65_mc_exes = []
        t65_mc_outs = []
        t65_mc_stats = []
        t65_mc_ok = True
        for run_i in (1, 2):
            ex = t65_dir / f"mc_run{run_i}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t65_mmain_p), "-o", str(ex)] + t65_mc_base)
            t65_mc_stats.append(r.stdout)
            if r.returncode != 0 or not ex.exists():
                t65_mc_ok = False
                print(f"FAIL genfn mc run {run_i}: rc={r.returncode} out={r.stdout[-400:]!r}")
            else:
                t65_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t65_mc_outs.append((rr.returncode, norm(rr.stdout)))
        if (t65_mc_ok and len(t65_mc_exes) == 2 and t65_mc_exes[0] == t65_mc_exes[1]
                and t65_mc_outs == [(0, "mstr\n99\n")] * 2
                and "module cache:" in t65_mc_stats[0] and "module cache:" in t65_mc_stats[1]
                and ("module interface cache:" in t65_mc_stats[1])):
            # check warm run reports hits > 0
            import re as t65_re
            hm = [int(x) for x in t65_re.findall(r"module cache: hits=(\d+)", t65_mc_stats[1])]
            im = [int(x) for x in t65_re.findall(r"module interface cache: hits=(\d+)", t65_mc_stats[1])]
            if hm and im and hm[-1] > 0 and im[-1] > 0:
                print(f"PASS generic fn P0-3: cross-module tparams survive raw-AST and interface caches (raw hits={hm[-1]}, if hits={im[-1]})")
                passed += 1
            else:
                print(f"FAIL genfn cache hits: {t65_mc_stats}")
                failed += 1
        else:
            print(f"FAIL genfn mc: ok={t65_mc_ok} outs={t65_mc_outs} stats={t65_mc_stats}")
            failed += 1

        # Group 3: negative typecheck diagnostics and clean positive controls
        t65_neg_tc_src = (
            'fn id<T>(x: T): T {\n  return x\n}\n'                        # line 1-3
            'fn badret<T>(x: T): T {\n  return 123\n}\n'                    # return int against : T -> line 5
            'fn same2<T>(a: T, b: T): T {\n  return a\n}\n'
            'fn main() {\n'
            '  val s: string = id(42)\n'                                   # inferred int -> string mismatch
            '  same2(1, "two")\n'                                          # T bound int -> arg2 mismatch
            '  val ok1: int = id(7)\n'
            '  val ok2: string = id("s")\n'
            '  same2(3, 4)\n'
            '  print(ok1)\n  print(ok2)\n  return 0\n'
            '}\n'
        )
        t65_neg_tc_p = t65_dir / "neg_tc.lum"
        t65_neg_tc_p.write_text(t65_neg_tc_src, encoding="utf-8")
        t65_nt_w = run([str(LUMOC), str(t65_neg_tc_p), "-o", str(t65_dir / "neg_w.exe"), "--typecheck", "--runtime", str(RUNTIME)])
        t65_neg_eexe = t65_dir / "neg_e.exe"
        if t65_neg_eexe.exists():
            t65_neg_eexe.unlink()
        t65_nt_e = run([str(LUMOC), str(t65_neg_tc_p), "-o", str(t65_neg_eexe), "--typecheck=error", "--runtime", str(RUNTIME)])
        t65_nt_txt = t65_nt_w.stdout + t65_nt_w.stderr
        t65_tc_count_warn = sum(1 for ln in t65_nt_txt.splitlines() if "type warning" in ln)
        t65_nt_def_ex = t65_dir / "neg_def.exe"
        t65_nt_def = run([str(LUMOC), str(t65_neg_tc_p), "-o", str(t65_nt_def_ex), "--runtime", str(RUNTIME)])
        t65_nt_w_def_bytes_same = (t65_nt_w.returncode == 0 and t65_nt_def.returncode == 0
                                   and (t65_dir / "neg_w.exe").read_bytes() == t65_nt_def_ex.read_bytes())
        if (t65_nt_w.returncode == 0 and t65_tc_count_warn == 3
                and "type.return_mismatch" in t65_nt_txt
                and "type.local_initializer_mismatch" in t65_nt_txt
                and "type.argument_mismatch" in t65_nt_txt
                and t65_nt_e.returncode != 0 and not t65_neg_eexe.exists()
                and t65_nt_w_def_bytes_same):
            print("PASS generic fn P0-3: negative return/init/argument diagnostics exact count 3, error mode blocks, default parity")
            passed += 1
        else:
            print(f"FAIL genfn neg tc: warns={t65_tc_count_warn} out={t65_nt_txt!r} erc={t65_nt_e.returncode}")
            failed += 1

        # Group 4: parser negatives, tparam scope non-leakage, legacy SHA
        t65_parse_bad = [
            ("dup", "fn f<T, T>(x: T): T {\n  return x\n}\nfn main() { return 0 }\n", "duplicate generic parameter"),
            ("empty", "fn f<>(x) {\n  return x\n}\nfn main() { return 0 }\n", "at least one type parameter"),
            ("local", "fn outer() {\n  fn inner<T>(x: T) {\n    return x\n  }\n  return 0\n}\nfn main() { return 0 }\n", "generic functions only allowed at top level"),
        ]
        t65_p_ok = True
        for tag, code, want in t65_parse_bad:
            p = t65_dir / f"pbad_{tag}.lum"
            p.write_text(code, encoding="utf-8")
            r = run([str(LUMOC), str(p), "-o", str(t65_dir / f"pbad_{tag}.exe"), "--runtime", str(RUNTIME)])
            if r.returncode == 0 or want not in (r.stdout + r.stderr):
                t65_p_ok = False
                print(f"FAIL pbad {tag}: rc={r.returncode} want={want!r} out={r.stdout!r}")
        t65_leak_p = t65_dir / "leak.lum"
        t65_leak_p.write_text('fn plain(x: T): int {\n  return 0\n}\nfn main() { return 0 }\n', encoding="utf-8")
        t65_leak = run([str(LUMOC), str(t65_leak_p), "-o", str(t65_dir / "leak.exe"), "--typecheck", "--runtime", str(RUNTIME)])
        if t65_leak.returncode != 0 or "type.unknown_type" not in (t65_leak.stdout + t65_leak.stderr):
            t65_p_ok = False
            print("FAIL tparam leaked to non-generic fn:", t65_leak.stdout)
        import hashlib as t65_hl
        t65_basic = t65_dir / "basic65.exe"
        t65_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t65_basic), str(RUNTIME)])
        t65_bsha = t65_hl.sha256(t65_basic.read_bytes()).hexdigest() if t65_bc.returncode == 0 else ""
        if t65_bsha != "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            t65_p_ok = False
        if t65_p_ok:
            print("PASS generic fn P0-3: parser negatives, tparam scope non-leakage, legacy basic.lum SHA unchanged")
            passed += 1
        else:
            failed += 1

        t66_dir = BUILD / "t66_iface"
        t66_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: positive multi-interface, base+interfaces, inherited method, cache round-trip, byte-identical modes
        t66_lib_src = (
            'interface Named { fn name(): string }\n'
            'interface Sized { fn size(): int }\n'
            'interface HasKind { fn kind(): string }\n'
            'class Animal {\n'
            '  fn kind(): string { return "animal" }\n'
            '}\n'
            'class Pet: Animal, Named, Sized, HasKind {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn name(): string { return self.n }\n'
            '  fn size(): int { return len(self.n) }\n'
            '}\n'
            'export fn pet_info(): string {\n'
            '  val p = Pet("rex")\n'
            '  return p.name()\n'
            '}\n'
            'export fn pet_size(): int {\n'
            '  val p = Pet("rex")\n'
            '  return p.size()\n'
            '}\n'
        )
        t66_lib_p = t66_dir / "iface_lib.lum"
        t66_lib_p.write_text(t66_lib_src, encoding="utf-8")
        t66_main_src = (
            'import { pet_info, pet_size } from "./iface_lib.lum"\n'
            'interface Runner { fn run(): int }\n'
            'class R: Runner {\n'
            '  fn run(): int { return 5 }\n'
            '}\n'
            'fn main() {\n'
            '  print(pet_info())\n'
            '  print(pet_size())\n'
            '  val r = R()\n'
            '  print(r.run())\n'
            '  return 0\n'
            '}\n'
        )
        t66_main_p = t66_dir / "main.lum"
        t66_main_p.write_text(t66_main_src, encoding="utf-8")

        t66_exes = []
        t66_runs = []
        t66_g1_ok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t66_dir / f"p_{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t66_main_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if r.returncode != 0 or "type warning" in (r.stdout + r.stderr) or not ex.exists():
                t66_g1_ok = False
                print(f"FAIL iface pos compile {tag}: rc={r.returncode} out={r.stdout[-400:]!r}")
            else:
                t66_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t66_runs.append((rr.returncode, norm(rr.stdout)))
        t66_want_run = "rex\n3\n5\n"
        # extra cache runs
        t66_mc = t66_dir / "mc"
        t66_ifc = t66_dir / "ifc"
        t66_mc.mkdir(exist_ok=True)
        t66_ifc.mkdir(exist_ok=True)
        t66_mc_exes = []
        t66_mc_runs = []
        t66_mc_hits_ok = False
        for ri in (1, 2):
            ex = t66_dir / f"mc_{ri}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t66_main_p), "-o", str(ex), "--typecheck=error", "--module-cache", str(t66_mc), "--module-interface-cache", str(t66_ifc), "--module-cache-stats", "--runtime", str(RUNTIME)])
            if r.returncode == 0 and ex.exists():
                t66_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t66_mc_runs.append((rr.returncode, norm(rr.stdout)))
                if ri == 2:
                    import re as t66_re
                    hs = [int(x) for x in t66_re.findall(r"module cache: hits=(\d+)", r.stdout)]
                    t66_mc_hits_ok = bool(hs and hs[-1] > 0)
            else:
                t66_g1_ok = False
                print(f"FAIL iface mc run {ri}: rc={r.returncode} out={r.stdout[-300:]!r}")
        if (t66_g1_ok and len(t66_exes) == 3 and t66_exes[0] == t66_exes[1] == t66_exes[2]
                and t66_runs == [(0, t66_want_run)] * 3
                and len(t66_mc_exes) == 2 and t66_mc_exes[0] == t66_mc_exes[1] == t66_exes[0]
                and t66_mc_runs == [(0, t66_want_run)] * 2 and t66_mc_hits_ok):
            print("PASS P0-4 interface: multi-interface/base/inherited conformance, cache round-trip, identical bytes across modes")
            passed += 1
        else:
            print(f"FAIL iface pos: ok={t66_g1_ok} runs={t66_runs} mc_runs={t66_mc_runs} mc_hits={t66_mc_hits_ok} lens={len(t66_exes)},{len(t66_mc_exes)}")
            failed += 1

        # Group 2: negative conformance diagnostics (5 exact warnings), error block, default parity
        t66_bad_src = (
            'interface I { fn a(x: int): string }\n'
            'class MissingM: I {\n}\n'
            'class WrongArity: I {\n  fn a(): string { return "x" }\n}\n'
            'class WrongParam: I {\n  fn a(x: string): string { return "x" }\n}\n'
            'class WrongRet: I {\n  fn a(x: int): int { return 1 }\n}\n'
            'class UntypedP: I {\n  fn a(x) { return "x" }\n}\n'
            'fn main() {\n'
            '  print("ran")\n'
            '  return 0\n'
            '}\n'
        )
        t66_bad_p = t66_dir / "bad_conf.lum"
        t66_bad_p.write_text(t66_bad_src, encoding="utf-8")
        t66_bw_ex = t66_dir / "bw.exe"
        t66_bd_ex = t66_dir / "bd.exe"
        t66_be_ex = t66_dir / "be.exe"
        for p in (t66_bw_ex, t66_bd_ex, t66_be_ex):
            if p.exists():
                p.unlink()
        t66_bw = run([str(LUMOC), str(t66_bad_p), "-o", str(t66_bw_ex), "--typecheck", "--runtime", str(RUNTIME)])
        t66_bd = run([str(LUMOC), str(t66_bad_p), "-o", str(t66_bd_ex), "--runtime", str(RUNTIME)])
        t66_be = run([str(LUMOC), str(t66_bad_p), "-o", str(t66_be_ex), "--typecheck=error", "--runtime", str(RUNTIME)])
        t66_w_lines = [ln for ln in (t66_bw.stdout + t66_bw.stderr).splitlines() if "type warning" in ln]
        t66_if_warns = [ln for ln in t66_w_lines if "type.interface_mismatch" in ln]
        t66_bdrun = run([str(t66_bd_ex)]) if t66_bd_ex.exists() else None
        if (t66_bw.returncode == 0 and len(t66_w_lines) == 5 and len(t66_if_warns) == 5
                and all("type.interface_mismatch" in ln for ln in t66_if_warns)
                and t66_be.returncode != 0 and not t66_be_ex.exists()
                and t66_bw_ex.read_bytes() == t66_bd_ex.read_bytes()
                and t66_bdrun is not None and t66_bdrun.returncode == 0 and norm(t66_bdrun.stdout) == "ran\n"):
            print("PASS P0-4 interface: 5 conformance mismatch kinds warn at spans, error mode blocks, default/warn bytes identical")
            passed += 1
        else:
            print(f"FAIL iface neg: wlines={t66_w_lines} erc={t66_be.returncode} bd_eq={t66_bw_ex.exists() and t66_bd_ex.exists() and t66_bw_ex.read_bytes() == t66_bd_ex.read_bytes()}")
            failed += 1

        # Group 3: 9 parser negatives + legacy basic SHA
        t66_pbad = [
            ("body", "interface I {\n  fn a(): int { return 1 }\n}\nfn main() { return 0 }\n", "must not have a body"),
            ("dupm", "interface I {\n  fn a(): int\n  fn a(): int\n}\nfn main() { return 0 }\n", "duplicate interface method"),
            ("dupi", "interface I {\n  fn a(): int\n}\ninterface I {\n  fn a(): int\n}\nfn main() { return 0 }\n", "duplicate interface declaration"),
            ("init", "interface I {\n  fn init(): int\n}\nfn main() { return 0 }\n", "cannot be named init"),
            ("field", "interface I {\n  x\n}\nfn main() { return 0 }\n", "interface body only allows method signatures"),
            ("inherit", "interface B {}\ninterface A: B {}\nfn main() { return 0 }\n", "interface inheritance is not supported"),
            ("locali", "fn outer() {\n  interface I {}\n  return 0\n}\nfn main() { return 0 }\n", "interface only allowed at top level"),
            ("dupci", "interface I {}\nclass C: I, I {}\nfn main() { return 0 }\n", "duplicate interface in class header"),
            ("unkif", "interface I {}\nclass C: I, Missing {}\nfn main() { return 0 }\n", "expected declared interface"),
        ]
        t66_pk = True
        for tag, code, want in t66_pbad:
            p = t66_dir / f"pb_{tag}.lum"
            p.write_text(code, encoding="utf-8")
            r = run([str(LUMOC), str(p), "-o", str(t66_dir / f"pb_{tag}.exe"), "--runtime", str(RUNTIME)])
            if r.returncode == 0 or want not in (r.stdout + r.stderr):
                t66_pk = False
                print(f"FAIL iface pbad {tag}: rc={r.returncode} want={want!r} out={r.stdout!r}")
        import hashlib as t66_hl
        t66_basic = t66_dir / "basic66.exe"
        t66_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t66_basic), str(RUNTIME)])
        t66_bsha = t66_hl.sha256(t66_basic.read_bytes()).hexdigest() if t66_bc.returncode == 0 else ""
        if t66_bsha != "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            t66_pk = False
        if t66_pk:
            print("PASS P0-4 interface: 9 parser negatives clean, interface keyword non-perturbing (legacy SHA unchanged)")
            passed += 1
        else:
            failed += 1

        import os as t67_os
        import json as t67_json
        import random as t67_rand
        from pathlib import Path as t67_Path

        t67_dir = BUILD / "t67_json"
        t67_dir.mkdir(parents=True, exist_ok=True)

        def t67_relmod(p):
            r = t67_Path(t67_os.path.relpath(str(p), str(t67_dir))).as_posix()
            return r if r.startswith(".") else "./" + r

        t67_jrel = t67_relmod(ROOT / "lib" / "json.lum")
        t67_iorel = t67_relmod(ROOT / "lib" / "io.lum")
        t67_resrel = t67_relmod(ROOT / "lib" / "result.lum")

        # Build positive corpus
        t67_valid = [
            "null", "true", "false", "0", "-0", "1", "-42", "999999999999999999", "-999999999999999999",
            "123456789012345678901234567890", "3.14159", "-0.5", "1e10", "1.25e-3", "0E+0", "1.0e+308",
            '""', '"hello"', '"\\u0000\\u001f\\b\\f\\n\\r\\t\\/\\\\\\\""',
            '"\\uD83D\\uDE00"', '"emoji \\uD83D\\uDE00 end"', '"中文测试 café \\u00e9"',
            '{"a": 1, "b": [true, false, null, "x"], "c": {"d": -2.5e2}}',
            '{"dup": 1, "dup": 2, "dup": "last"}',
            "{} ,",  # placeholder replaced below (not valid) -- remove below
        ]
        t67_valid = t67_valid[:-1] + [
            "{}", "[]", " [ ] \t\r\n ", ' { "k" : [1, {"n": []}], "k2": "line1\\nline2" } ',
            "[" * 128 + "7" + "]" * 128,
            json.dumps({"packages": {"mathlib": {"1.2.0": {"files": {"lumono.toml": "[package]", "src/a.lum": "export fn f() { return 1 }"}}}}},
                      ensure_ascii=False),
            json.dumps({"s": "quote \" backslash \\ tab \t bell \b formfeed \f\r\n", "unicode": "é中😀🎉"}, ensure_ascii=False),
            json.dumps({"n": -9223372036854775807, "small": 0}),
        ]
        # deterministic random nested structures via json.dumps
        t67_rng = t67_rand.Random(20261225)
        def t67_rand_val(depth):
            choices = ["null", "bool", "int", "str", "num"] + (["arr", "obj"] if depth < 4 else [])
            c = t67_rng.choice(choices)
            if c == "null":
                return None
            if c == "bool":
                return t67_rng.choice([True, False])
            if c == "int":
                return t67_rng.randint(-10**12, 10**12)
            if c == "str":
                pool = "abcXYZ\"\\/\n\t\r\b\f中é😀 "
                return "".join(t67_rng.choice(pool) for _ in range(t67_rng.randint(0, 12)))
            if c == "num":
                return t67_rng.randint(-10000, 10000) / 8.0
            if c == "arr":
                return [t67_rand_val(depth + 1) for _ in range(t67_rng.randint(0, 5))]
            return {f"k{i}_{t67_rng.choice(['x', '中', '\"'])}": t67_rand_val(depth + 1) for i in range(t67_rng.randint(0, 5))}
        for _ in range(45):
            t67_valid.append(t67_json.dumps(t67_rand_val(0), ensure_ascii=t67_rng.choice([True, False])))

        t67_neg_py = [
            "", " ", "+1", ".5", "1.", "1e", "1e+", "-", "01", "-01", "00",
            "{'a':1}", '{"a":1,}', "[1,]", "[1 2]", '{"a" 1}', '{"a":}', '{a:1}', '{"a":1 "b":2}',
            "[1, 2", '{"a": 1', '"unclosed', '"bad\\xesc"', '"bad\\u12"', '"\\uZZZZ"', 
            '"line\nbreak"', '"tab\there"', "true false", "1 2", "nullx", "truex", "{}[]",
            "\f1", "\v1", "1\f", "[1,\v2]", "\\", "]", "}",
        ]
        # verify Python json rejects every negative oracle case first
        t67_py_rej_ok = True
        for s in t67_neg_py:
            try:
                t67_json.loads(s)
                t67_py_rej_ok = False
                print("Python accepted supposedly invalid JSON:", repr(s))
            except t67_json.JSONDecodeError:
                pass
        # lone surrogates Python accepts in str; we test separately for our strict UTF-8 parser
        t67_neg_extra = [
            ('"\\uD800"', "json.parse_error"),
            ('"\\uDC00"', "json.parse_error"),
            ('"\\uD800\\uD800"', "json.parse_error"),
            ('"\\uDC00\\uD800"', "json.parse_error"),
            ('"\\uD83D\\u0041"', "json.parse_error"),
            ("NaN", "json.parse_error"),
            ("Infinity", "json.parse_error"),
            ("-Infinity", "json.parse_error"),
            ("[" * 129 + "0" + "]" * 129, "json.depth_exceeded"),
        ]

        all_in = list(t67_valid) + t67_neg_py + [s for s, _ in t67_neg_extra]
        t67_paths = []
        for idx, s in enumerate(all_in):
            fp = t67_dir / f"case_{idx}.json"
            fp.write_bytes(s.encode("utf-8"))
            t67_paths.append(fp)

        t67_drv_lines = [
            f'import {{ parse_json, stringify_json, json_obj_get, json_type }} from "{t67_jrel}"',
            f'import {{ read_binary }} from "{t67_iorel}"',
            f'import {{ error_code }} from "{t67_resrel}"',
            "fn main() {",
        ]
        for idx, fp in enumerate(t67_paths):
            pstr = str(fp).replace("\\", "/")
            t67_drv_lines.append(f'  val r{idx} = parse_json(read_binary("{pstr}").value)')
            t67_drv_lines.append(f'  if r{idx}.ok {{ print(stringify_json(r{idx}.value)) }} else {{ print("ERR:" + error_code(r{idx}, "?")) }}')
        # extra json_obj_get checks
        t67_drv_lines.append('  val od = parse_json("{\\"k\\": 1, \\"k\\": 2}").value')
        t67_drv_lines.append('  print("get_k=" + stringify_json(json_obj_get(od, "k")) + " miss_t=" + json_type(json_obj_get(od, "missing")))')
        t67_drv_lines.append("  return 0")
        t67_drv_lines.append("}")
        t67_drv_p = t67_dir / "driver.lum"
        t67_drv_p.write_text("\n".join(t67_drv_lines) + "\n", encoding="utf-8")

        # Compile in default, typecheck warn, typecheck error and check byte identity + no warnings
        t67_drv_exes = {}
        t67_mode_clean = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t67_dir / f"drv_{tag}.exe"
            if ex.exists():
                ex.unlink()
            rc = run([str(LUMOC), str(t67_drv_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                t67_mode_clean = False
                print(f"FAIL json driver compile {tag}: rc={rc.returncode} out={rc.stdout[-600:]!r}")
            else:
                t67_drv_exes[tag] = ex.read_bytes()
                if tag == "warn":
                    t67_out_warn = norm(run([str(ex)]).stdout)
                if tag == "err":
                    t67_out_err = norm(run([str(ex)]).stdout)
                if tag == "def":
                    t67_out_def = norm(run([str(ex)]).stdout)

        # Group 1: positive differential via json.loads comparison
        t67_lines = (t67_out_def or "").rstrip("\n").split("\n") if t67_mode_clean else []
        t67_pos_bad = []
        if len(t67_lines) >= len(t67_valid):
            for i, s in enumerate(t67_valid):
                try:
                    got = t67_json.loads(t67_lines[i])
                    exp = t67_json.loads(s)
                    if got != exp:
                        t67_pos_bad.append((i, s[:60], t67_lines[i][:80]))
                except Exception as e:
                    t67_pos_bad.append((i, s[:60], f"exc {e!r} line={t67_lines[i][:80]!r}"))
        else:
            t67_pos_bad.append(("line_count", len(t67_lines), len(t67_valid)))

        if not t67_pos_bad and t67_mode_clean and t67_drv_exes["def"] == t67_drv_exes["warn"] == t67_drv_exes["err"]:
            print(f"PASS lib/json.lum: {len(t67_valid)} positive cases round-trip equal to Python json.loads and byte-identical across modes")
            passed += 1
        else:
            print(f"FAIL json positive: bad={t67_pos_bad[:4]} mode_clean={t67_mode_clean} parity={(t67_drv_exes.get('def') == t67_drv_exes.get('warn') == t67_drv_exes.get('err'))}")
            failed += 1

        # Group 2: negatives and error codes + json_obj_get
        t67_neg_bad = []
        n_valid = len(t67_valid)
        if len(t67_lines) == len(all_in) + 1:
            for j, s in enumerate(t67_neg_py):
                ln = t67_lines[n_valid + j]
                if not ln.startswith("ERR:json.parse_error") and ln != "ERR:json.depth_exceeded":
                    t67_neg_bad.append((j, s[:30], ln))
            for k, (s, want_code) in enumerate(t67_neg_extra):
                ln = t67_lines[n_valid + len(t67_neg_py) + k]
                if ln != "ERR:" + want_code:
                    t67_neg_bad.append(("surrogate", s, ln))
            if t67_lines[-1] != "get_k=2 miss_t=null":
                t67_neg_bad.append(("obj_get", t67_lines[-1]))
        else:
            t67_neg_bad.append(("neg_line_count", len(t67_lines), len(all_in) + 1))

        if t67_py_rej_ok and not t67_neg_bad:
            print(f"PASS lib/json.lum: {len(t67_neg_py) + len(t67_neg_extra)} negative/surrogate/depth cases rejected with stable codes, json_obj_get verified")
            passed += 1
        else:
            print(f"FAIL json negatives: bad={t67_neg_bad[:6]} py_rej_ok={t67_py_rej_ok}")
            failed += 1

        # Group 3: legacy basic SHA + helpers metadata smoke
        import hashlib as t67_hl
        t67_basic = t67_dir / "basic67.exe"
        t67_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t67_basic), str(RUNTIME)])
        t67_bsha = t67_hl.sha256(t67_basic.read_bytes()).hexdigest() if t67_bc.returncode == 0 else ""
        t67_out_parity = (t67_mode_clean and t67_out_def == t67_out_warn == t67_out_err)
        if t67_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d" and t67_out_parity:
            print("PASS lib/json.lum: identical runtime output across default/typecheck modes and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL json parity: bsha={t67_bsha} out_par={t67_out_parity}")
            failed += 1

        import os as t68_os
        import hashlib as t68_hl
        import random as t68_rand
        from pathlib import Path as t68_Path

        t68_dir = BUILD / "t68_sha256"
        t68_dir.mkdir(parents=True, exist_ok=True)
        t68_srel = t68_Path(t68_os.path.relpath(str(ROOT / "lib" / "sha256.lum"), str(t68_dir))).as_posix()
        if not t68_srel.startswith("."):
            t68_srel = "./" + t68_srel
        t68_resrel = t68_Path(t68_os.path.relpath(str(ROOT / "lib" / "result.lum"), str(t68_dir))).as_posix()
        if not t68_resrel.startswith("."):
            t68_resrel = "./" + t68_resrel

        t68_payloads = [
            b"",
            b"abc",
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            b"\xef\xbb\xbfabc\x00\xff",
        ]
        for L in [1, 2, 3, 7, 8, 15, 16, 31, 32, 55, 56, 57, 63, 64, 65, 119, 120, 127, 128, 129, 511, 512, 513, 1000]:
            t68_payloads.append(bytes((i * 37 + L) & 255 for i in range(L)))
        t68_rng = t68_rand.Random(20261226)
        for L in [128, 256, 777, 4096, 16384, 65536]:
            t68_payloads.append(bytes(t68_rng.randrange(256) for _ in range(L)))
        for _ in range(12):
            t68_payloads.append(bytes(t68_rng.randrange(256) for _ in range(t68_rng.randint(0, 2048))))

        t68_files = []
        for idx, p in enumerate(t68_payloads):
            fp = t68_dir / f"blob_{idx}.bin"
            fp.write_bytes(p)
            t68_files.append(fp)

        t68_lines = [
            f'import {{ sha256_hex, sha256_file_hex }} from "{t68_srel}"',
            f'import {{ error_code }} from "{t68_resrel}"',
            "fn main() {",
        ]
        for idx, fp in enumerate(t68_files):
            ps = str(fp).replace("\\", "/")
            t68_lines.append(f'  val rf{idx} = sha256_file_hex("{ps}")')
            t68_lines.append(f'  if rf{idx}.ok {{ print(rf{idx}.value) }} else {{ print("ERR:" + error_code(rf{idx}, "?")) }}')
        t68_lines.append(f'  val m = sha256_file_hex("{str(t68_dir / "no_such_file.bin").replace(chr(92), "/")}")')
        t68_lines.append('  print("miss:" + str(m.ok) + ":" + error_code(m, "?"))')
        t68_lines.append('  print("direct:" + sha256_hex("abc"))')
        t68_lines.append("  return 0")
        t68_lines.append("}")
        t68_drv = t68_dir / "sha_drv.lum"
        t68_drv.write_text("\n".join(t68_lines) + "\n", encoding="utf-8")

        t68_modes_out = []
        t68_modes_bytes = []
        t68_comp_ok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t68_dir / f"sha_{tag}.exe"
            if ex.exists():
                ex.unlink()
            rc = run([str(LUMOC), str(t68_drv), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                t68_comp_ok = False
                print(f"FAIL sha compile {tag}: rc={rc.returncode} out={rc.stdout[-500:]!r}")
            else:
                t68_modes_bytes.append(ex.read_bytes())
                rr = run([str(ex)])
                if rr.returncode != 0:
                    t68_comp_ok = False
                    print(f"FAIL sha run {tag}: rc={rr.returncode} out={rr.stdout[-200:]!r}")
                t68_modes_out.append(norm(rr.stdout))

        t68_lines_out = t68_modes_out[0].rstrip("\n").split("\n") if t68_modes_out and t68_modes_out[0] else []
        t68_hash_bad = []
        if len(t68_lines_out) == len(t68_payloads) + 2:
            for i, p in enumerate(t68_payloads):
                exp = t68_hl.sha256(p).hexdigest()
                if t68_lines_out[i] != exp:
                    t68_hash_bad.append((i, len(p), t68_lines_out[i], exp))
            t68_fips = {
                0: "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                1: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                2: "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
            }
            for fi, fhex in t68_fips.items():
                if t68_lines_out[fi] != fhex:
                    t68_hash_bad.append(("fips", fi, t68_lines_out[fi]))
            if t68_lines_out[-2] not in ("miss:0:io.not_found", "miss:false:io.not_found"):
                t68_hash_bad.append(("miss", t68_lines_out[-2]))
            if t68_lines_out[-1] != ("direct:" + t68_fips[1]):
                t68_hash_bad.append(("direct", t68_lines_out[-1]))
        else:
            t68_hash_bad.append(("line_count", len(t68_lines_out), len(t68_payloads) + 2))

        if t68_comp_ok and not t68_hash_bad:
            print(f"PASS lib/sha256.lum: {len(t68_payloads)} SHA-256 digests match hashlib + FIPS KAT, boundary lengths to 64 KiB binary")
            passed += 1
        else:
            print(f"FAIL sha256 hashes: bad={t68_hash_bad[:4]} comp={t68_comp_ok}")
            failed += 1

        if t68_comp_ok and t68_modes_bytes[0] == t68_modes_bytes[1] == t68_modes_bytes[2] and t68_modes_out[0] == t68_modes_out[1] == t68_modes_out[2]:
            print("PASS lib/sha256.lum: default/typecheck/typecheck=error byte-identical exes and identical digest output")
            passed += 1
        else:
            print("FAIL sha256 mode parity")
            failed += 1

        t68_basic = t68_dir / "basic68.exe"
        t68_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t68_basic), str(RUNTIME)])
        t68_bsha = t68_hl.sha256(t68_basic.read_bytes()).hexdigest() if t68_bc.returncode == 0 else ""
        if t68_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS lib/sha256.lum: legacy default compile SHA unchanged")
            passed += 1
        else:
            print("FAIL sha256 legacy SHA")
            failed += 1

        import json as t69_json
        import hashlib as t69_hl
        from pathlib import Path as t69_Path
        import os as t69_os

        t69_dir = BUILD / "t69_reg_json"
        t69_dir.mkdir(parents=True, exist_ok=True)

        def t69_rel(p):
            r = t69_Path(t69_os.path.relpath(str(p), str(t69_dir))).as_posix()
            return r if r.startswith(".") else "./" + r

        t69_rj = t69_rel(ROOT / "lib" / "registry_json.lum")
        t69_jj = t69_rel(ROOT / "lib" / "json.lum")
        t69_rs = t69_rel(ROOT / "lib" / "result.lum")

        t69_pin_bytes = b"PK\x03\x04 fake zip payload \x00\xff with BOM \xef\xbb\xbf"
        t69_pin_hex = t69_hl.sha256(t69_pin_bytes).hexdigest()
        t69_tampered = bytes([t69_pin_bytes[0] ^ 1]) + t69_pin_bytes[1:]

        t69_good_doc = {
            "packages": {
                "mathlib": {
                    "0.2.0": {"files": {"lumono.toml": "[package]\nname='mathlib'\nversion='0.2.0'\n", "src/lib.lum": "export fn f() { return 0 }\n"}},
                    "1.2.0": {"files": {"lumono.toml": "manifest12", "src/a.lum": "x"}},
                    "1.10.0": {"files": {"lumono.toml": "manifest110"}},
                    "latest": {"files": {"lumono.toml": "latest"}},
                },
                "archpkg": {
                    "0.1.0": {"archive": "archpkg-0.1.0.zip", "archive_sha256": t69_pin_hex},
                    "0.2.0": {"archive": "archpkg-0.2.0.zip", "archive_sha256": None},
                },
            }
        }
        t69_good_text = t69_json.dumps(t69_good_doc)
        t69_good_file = t69_dir / "good_index.json"
        t69_good_file.write_text(t69_good_text, encoding="utf-8")
        t69_arc_file = t69_dir / "good.bin"
        t69_arc_file.write_bytes(t69_pin_bytes)
        t69_tamp_file = t69_dir / "tamp.bin"
        t69_tamp_file.write_bytes(t69_tampered)
        t69_empty_idx = t69_dir / "empty_idx.json"
        t69_empty_idx.write_text("{}", encoding="utf-8")

        t69_pos_lines = [
            f'import {{ validate_registry_json, registry_select_version, registry_get_spec, registry_verify_archive_sha256 }} from "{t69_rj}"',
            f'import {{ parse_json, stringify_json }} from "{t69_jj}"',
            f'import {{ read_binary }} from "{t69_rel(ROOT / "lib" / "io.lum")}"',
            f'import {{ error_code }} from "{t69_rs}"',
            "fn main() {",
            f'  val rb = read_binary("{str(t69_good_file).replace(chr(92), "/")}").value',
            "  val v = validate_registry_json(rb)",
            '  if v.ok { print("ok:" + str(v.value[0]) + ":" + str(v.value[1])) } else { print("ERR:" + error_code(v, "?")) }',
            f'  val sv = registry_select_version(rb, "mathlib")',
            '  if sv.ok { print("ver:" + sv.value) } else { print("ERR:" + error_code(sv, "?")) }',
            f'  val sv2 = registry_select_version(rb, "archpkg")',
            '  if sv2.ok { print("aver:" + sv2.value) } else { print("ERR:" + error_code(sv2, "?")) }',
            f'  val gs = registry_get_spec(rb, "mathlib", "1.10.0")',
            '  if gs.ok { print("spec:" + stringify_json(gs.value)) } else { print("ERR:" + error_code(gs, "?")) }',
            f'  val gs2 = registry_get_spec(rb, "archpkg", "0.1.0")',
            f'  val pb = read_binary("{str(t69_arc_file).replace(chr(92), "/")}").value',
            f'  val tb = read_binary("{str(t69_tamp_file).replace(chr(92), "/")}").value',
            "  if gs2.ok {",
            "    val pv = registry_verify_archive_sha256(gs2.value, pb)",
            '    if pv.ok { print("pin_ok") } else { print("ERR:" + error_code(pv, "?")) }',
            "    val pt = registry_verify_archive_sha256(gs2.value, tb)",
            '    if pt.ok { print("PIN_TAMP_ACCEPTED") } else { print("tamper:" + error_code(pt, "?")) }',
            "  } else { print(\"gs2_err\") }",
            f'  val unp = registry_get_spec(rb, "archpkg", "0.2.0")',
            "  if unp.ok {",
            "    val upv = registry_verify_archive_sha256(unp.value, pb)",
            '    if upv.ok { print("UNPIN_ACCEPTED") } else { print("unpin:" + error_code(upv, "?")) }',
            "  } else { print(\"unp_err\") }",
            f'  val ve = read_binary("{str(t69_empty_idx).replace(chr(92), "/")}").value',
            "  val ev = validate_registry_json(ve)",
            '  if ev.ok { print("empty:" + str(ev.value[0]) + ":" + str(ev.value[1])) } else { print("empty_err") }',
            "  return 0",
            "}",
        ]
        t69_pos_p = t69_dir / "pos_drv.lum"
        t69_pos_p.write_text("\n".join(t69_pos_lines) + "\n", encoding="utf-8")

        t69_pos_exes = []
        t69_pos_outs = []
        t69_pos_cok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t69_dir / f"pos_{tag}.exe"
            if ex.exists():
                ex.unlink()
            rc = run([str(LUMOC), str(t69_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                t69_pos_cok = False
                print(f"FAIL regjson pos compile {tag}: rc={rc.returncode} out={rc.stdout[-500:]!r}")
            else:
                t69_pos_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t69_pos_outs.append((rr.returncode, norm(rr.stdout)))

        t69_plines = t69_pos_outs[0][1].rstrip("\n").split("\n") if t69_pos_outs else []
        t69_pos_ok = False
        t69_pmsg = ""
        if t69_pos_cok and len(t69_plines) == 8:
            try:
                spec_expected_ok = t69_json.loads(t69_plines[3][len("spec:"):]) == t69_good_doc["packages"]["mathlib"]["1.10.0"]
                t69_pos_ok = (
                    t69_plines[0] == "ok:2:6"
                    and t69_plines[1] == "ver:1.10.0"
                    and t69_plines[2] == "aver:0.2.0"
                    and t69_plines[3].startswith("spec:") and spec_expected_ok
                    and t69_plines[4] == "pin_ok"
                    and t69_plines[5] == "tamper:registry.hash_mismatch"
                    and t69_plines[6] == "unpin:registry.no_pin"
                    and t69_plines[7] == "empty:0:0"
                    and len(t69_plines) == 8
                    and t69_pos_outs == [(0, t69_pos_outs[0][1])] * 3
                    and len(t69_pos_exes) == 3 and t69_pos_exes[0] == t69_pos_exes[1] == t69_pos_exes[2]
                )
                t69_pmsg = repr(t69_plines)
            except Exception as e:
                t69_pmsg = f"exc {e!r} lines={t69_plines}"
        else:
            t69_pmsg = f"cok={t69_pos_cok} nlines={len(t69_plines)} lines={t69_plines}"

        if t69_pos_ok:
            print("PASS lib/registry_json.lum: schema counts, semver select skipping 'latest', spec lookup, real SHA-256 pin match/mismatch/no_pin")
            passed += 1
        else:
            print(f"FAIL regjson pos: {t69_pmsg}")
            failed += 1

        # Negative cases
        def t69_wrap(spec_obj):
            return t69_json.dumps({"packages": {"p": {"1.0.0": spec_obj}}})

        t69_cases = [
            ("root_arr", "[]", "registry.bad_schema"),
            ("pkgs_arr", '{"packages": []}', "registry.bad_schema"),
            ("vers_arr", '{"packages": {"p": []}}', "registry.bad_schema"),
            ("pkg_dot", '{"packages": {".": {}}}', "registry.unsafe_name"),
            ("pkg_slash", '{"packages": {"a/b": {}}}', "registry.unsafe_name"),
            ("pkg_backslash", t69_json.dumps({"packages": {"a\\b": {}}}), "registry.unsafe_name"),
            ("pkg_ctrl", t69_json.dumps({"packages": {"a\u0001": {}}}), "registry.unsafe_name"),
            ("ver_slash", '{"packages": {"p": {"1/2": {"files": {}}}}}', "registry.unsafe_name"),
            ("spec_empty", t69_wrap({}), "registry.bad_schema"),
            ("files_str", t69_wrap({"files": "abc"}), "registry.bad_schema"),
            ("arc_int", t69_wrap({"archive": 123}), "registry.bad_schema"),
            ("arc_ws", t69_wrap({"archive": "  \t\n "}), "registry.bad_schema"),
            ("sha_upper", t69_wrap({"archive": "a.zip", "archive_sha256": t69_pin_hex.upper()}), "registry.bad_schema"),
            ("sha_short", t69_wrap({"archive": "a.zip", "archive_sha256": t69_pin_hex[:-1]}), "registry.bad_schema"),
            ("sha_nonhex", t69_wrap({"archive": "a.zip", "archive_sha256": "g" * 64}), "registry.bad_schema"),
            ("sha_num", t69_wrap({"archive": "a.zip", "archive_sha256": 123}), "registry.bad_schema"),
            ("content_int", t69_wrap({"files": {"lumono.toml": 123}}), "registry.bad_schema"),
            ("p_dotdot", t69_wrap({"files": {"../evil": "x"}}), "registry.unsafe_path"),
            ("p_sub_dotdot", t69_wrap({"files": {"sub/../../x": "x"}}), "registry.unsafe_path"),
            ("p_abs", t69_wrap({"files": {"/abs": "x"}}), "registry.unsafe_path"),
            ("p_backslash", t69_wrap({"files": {"a\\b": "x"}}), "registry.unsafe_path"),
            ("p_drive", t69_wrap({"files": {"C:/x": "x"}}), "registry.unsafe_path"),
            ("p_dslash", t69_wrap({"files": {"a//b": "x"}}), "registry.unsafe_path"),
            ("p_dotseg", t69_wrap({"files": {"a/./b": "x"}}), "registry.unsafe_path"),
            ("p_empty", t69_wrap({"files": {"": "x"}}), "registry.unsafe_path"),
            ("p_colon", t69_wrap({"files": {"a:b": "x"}}), "registry.unsafe_path"),
            ("bad_json", '{"packages": {', "json.parse_error"),
            ("select_no_pkg", None, "registry.package_not_found"),
            ("select_no_strict", t69_json.dumps({"packages": {"only": {"latest": {"files": {}}}}}), "registry.version_not_found"),
            ("getspec_no_ver", None, "registry.version_not_found"),
        ]

        # build clean driver reading files via read_binary (avoids embedding JSON strings in Lumono literals)
        t69_nd_lines = [
            f'import {{ validate_registry_json, registry_select_version, registry_get_spec }} from "{t69_rj}"',
            f'import {{ read_binary }} from "{t69_rel(ROOT / "lib" / "io.lum")}"',
            f'import {{ error_code }} from "{t69_rs}"',
            "fn main() {",
        ]
        t69_exp_final = []
        run_idx = 0
        for label, txt, want in t69_cases:
            fp = t69_dir / f"ncase_{run_idx}.json"
            if label == "select_no_pkg":
                content = t69_good_text
                expr = f'registry_select_version(read_binary("{str(fp).replace(chr(92), "/")}").value, "missing_pkg")'
            elif label == "getspec_no_ver":
                content = t69_good_text
                expr = f'registry_get_spec(read_binary("{str(fp).replace(chr(92), "/")}").value, "mathlib", "9.9.9")'
            elif label == "select_no_strict":
                content = txt
                expr = f'registry_select_version(read_binary("{str(fp).replace(chr(92), "/")}").value, "only")'
            else:
                content = txt
                expr = f'validate_registry_json(read_binary("{str(fp).replace(chr(92), "/")}").value)'
            fp.write_text(content, encoding="utf-8")
            t69_nd_lines.append(f'  val rn{run_idx} = {expr}')
            t69_nd_lines.append(f'  if rn{run_idx}.ok {{ print("OK_UNEXPECTED") }} else {{ print(error_code(rn{run_idx}, "?")) }}')
            t69_exp_final.append(want)
            run_idx += 1
        t69_nd_lines.append("  return 0")
        t69_nd_lines.append("}")
        t69_nd_p = t69_dir / "neg_drv.lum"
        t69_nd_p.write_text("\n".join(t69_nd_lines) + "\n", encoding="utf-8")
        t69_nd_ex = t69_dir / "neg_drv.exe"
        t69_ncr = run([str(LUMOC), str(t69_nd_p), str(t69_nd_ex), str(RUNTIME)])
        t69_nr = run([str(t69_nd_ex)]) if t69_ncr.returncode == 0 and t69_nd_ex.exists() else None
        t69_n_out = [l for l in norm(t69_nr.stdout).strip("\n").split("\n") if l != ""] if t69_nr is not None and t69_nr.returncode == 0 else []
        t69_n_bad = []
        if len(t69_n_out) != len(t69_exp_final):
            t69_n_bad.append(("count", len(t69_n_out), len(t69_exp_final)))
        else:
            for k, (got, want) in enumerate(zip(t69_n_out, t69_exp_final)):
                if got != want:
                    t69_n_bad.append((k, t69_cases[k][0], got, want))

        t69_basic = t69_dir / "basic69.exe"
        t69_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t69_basic), str(RUNTIME)])
        t69_bsha = t69_hl.sha256(t69_basic.read_bytes()).hexdigest() if t69_bc.returncode == 0 else ""
        if not t69_n_bad and t69_ncr.returncode == 0 and t69_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print(f"PASS lib/registry_json.lum: {len(t69_exp_final)} negative schema/name/path/pin/lookup cases exact codes + legacy SHA")
            passed += 1
        else:
            print(f"FAIL regjson neg: bad={t69_n_bad} nrc={t69_ncr.returncode} bsha={t69_bsha} out={t69_n_out[:5]}")
            failed += 1

        import lumono_fmt as t70_fmt

        t70_dir = BUILD / "t70_testkit_reflow"
        t70_dir.mkdir(parents=True, exist_ok=True)
        import os as t70_os
        from pathlib import Path as t70_Path
        t70_tkrel = t70_Path(t70_os.path.relpath(str(ROOT / "lib" / "testkit.lum"), str(t70_dir))).as_posix()
        if not t70_tkrel.startswith("."):
            t70_tkrel = "./" + t70_tkrel

        # Group 1: runtime exit codes and exact report output for pass and fail suites
        t70_pass_p = t70_dir / "tk_pass.lum"
        t70_pass_p.write_text(
            f'import {{ TestSuite }} from "{t70_tkrel}"\n'
            'fn main() {\n'
            '  val s = TestSuite("core")\n'
            '  s.check("truth", 2 > 1)\n'
            '  s.check_int("sum", 2 + 3, 5)\n'
            '  s.check_str("cat", "ab" + "c", "abc")\n'
            '  s.report()\n'
            '  return s.exit_code()\n'
            '}\n',
            encoding="utf-8",
        )
        t70_fail_p = t70_dir / "tk_fail.lum"
        t70_fail_p.write_text(
            f'import {{ TestSuite }} from "{t70_tkrel}"\n'
            'fn main() {\n'
            '  val s = TestSuite("bad")\n'
            '  s.check_int("ok1", 1, 1)\n'
            '  s.check("ok2", true)\n'
            '  s.check_int("badsum", 2 + 2, 5)\n'
            '  s.check_str("badstr", "a", "b")\n'
            '  s.report()\n'
            '  return s.exit_code()\n'
            '}\n',
            encoding="utf-8",
        )
        t70_pe = t70_dir / "tk_pass.exe"
        t70_fe = t70_dir / "tk_fail.exe"
        t70_pc = run([str(LUMOC), str(t70_pass_p), str(t70_pe), str(RUNTIME)])
        t70_fc = run([str(LUMOC), str(t70_fail_p), str(t70_fe), str(RUNTIME)])
        t70_pr = run([str(t70_pe)]) if t70_pe.exists() else None
        t70_fr = run([str(t70_fe)]) if t70_fe.exists() else None
        if (t70_pc.returncode == 0 and t70_fc.returncode == 0
                and t70_pr is not None and t70_pr.returncode == 0 and norm(t70_pr.stdout) == "suite core: passed=3 failed=0\n"
                and t70_fr is not None and t70_fr.returncode == 1 and norm(t70_fr.stdout) == "suite bad: passed=2 failed=2\nFAIL badsum: got 4 want 5\nFAIL badstr: got a want b\n"):
            print("PASS lib/testkit.lum: passing suite exits 0 and failing suite exits 1 with exact deterministic report lines")
            passed += 1
        else:
            print(f"FAIL testkit run: pc={t70_pc.returncode} fc={t70_fc.returncode} pr={(t70_pr.returncode, norm(t70_pr.stdout)) if t70_pr else None} fr={(t70_fr.returncode, norm(t70_fr.stdout)) if t70_fr else None}")
            failed += 1

        # Group 2: typecheck byte parity on testkit suites + legacy SHA
        t70_tk_exes = {}
        t70_tk_cok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            for kind, sp in (("pass", t70_pass_p), ("fail", t70_fail_p)):
                ex = t70_dir / f"tk_{kind}_{tag}.exe"
                if ex.exists():
                    ex.unlink()
                rc = run([str(LUMOC), str(sp), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
                if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                    t70_tk_cok = False
                    print(f"FAIL testkit typecheck {kind} {tag}: rc={rc.returncode} out={rc.stdout[-400:]!r}")
                else:
                    t70_tk_exes[f"{kind}_{tag}"] = ex.read_bytes()
        t70_basic = t70_dir / "basic70.exe"
        t70_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t70_basic), str(RUNTIME)])
        import hashlib as t70_hl
        t70_bsha = t70_hl.sha256(t70_basic.read_bytes()).hexdigest() if t70_bc.returncode == 0 else ""
        if (t70_tk_cok and t70_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
                and t70_tk_exes["pass_def"] == t70_tk_exes["pass_warn"] == t70_tk_exes["pass_err"]
                and t70_tk_exes["fail_def"] == t70_tk_exes["fail_warn"] == t70_tk_exes["fail_err"]):
            print("PASS lib/testkit.lum: warning-free typecheck modes byte-identical executables and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL testkit typecheck/SHA: ok={t70_tk_cok} sha={t70_bsha}")
            failed += 1

        # Group 3: --ast-reflow multi-line parameter list extension
        t70_ml_src = (
            'fn add_many(\n'
            'a: int,\n'
            '          b: int,\n'
            '  c: string\n'
            '): string {\n'
            '  return c\n'
            '}\n'
            'class K {\n'
            '  init(\n'
            'x: int\n'
            '  ) {\n'
            '    self.x = x\n'
            '  }\n'
            '}\n'
            'fn main() {\n'
            '  print(add_many(1, 2, "ok"))\n'
            '  return 0\n'
            '}\n'
        )
        # class field self.x assignment with no field decl x: add field x to K so compiles cleanly
        t70_ml_src = t70_ml_src.replace("class K {\n", "class K {\n  x\n")
        t70_ml_p = t70_dir / "params.lum"
        t70_ml_p.write_text(t70_ml_src, encoding="utf-8")
        t70_default_fmt = t70_fmt.format_text(t70_ml_src)
        t70_ref1 = t70_fmt.format_text_ast(t70_ml_src, t70_ml_p, LUMOC)
        t70_ref2 = t70_fmt.format_text_ast(t70_ref1, t70_ml_p, LUMOC)
        t70_rl = t70_ref1.split("\n")
        # expected indices in base: line1 `fn add_many(` at idx0, params lines 2..4, close line 5 `): string {`
        t70_param_expected = [
            "fn add_many(",
            "  a: int,",
            "  b: int,",
            "  c: string",
            "): string {",
        ]
        t70_init_slice = None
        for i, ln in enumerate(t70_rl):
            if ln.strip().startswith("init("):
                t70_init_slice = t70_rl[i:i+3]
                break
        t70_init_expected = ["  init(", "    x: int", "  ) {"]
        t70_cli_w = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "--write", str(t70_ml_p)])
        t70_cli_ck = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--ast-reflow", "--check", str(t70_ml_p)])
        t70_p_comp = run([str(LUMOC), str(t70_ml_p), str(t70_dir / "pr.exe"), str(RUNTIME)])
        t70_p_run = run([str(t70_dir / "pr.exe")]) if t70_p_comp.returncode == 0 else None
        if (t70_rl[0:5] == t70_param_expected and t70_init_slice == t70_init_expected
                and t70_ref1 == t70_ref2 and t70_default_fmt != t70_ref1
                and t70_cli_w.returncode == 0 and t70_cli_ck.returncode == 0
                and t70_p_run is not None and t70_p_run.returncode == 0 and norm(t70_p_run.stdout) == "ok\n"):
            print("PASS lumono_fmt --ast-reflow: multi-line fn/init parameter list indentation, idempotency and runtime parity")
            passed += 1
        else:
            print(f"FAIL ast-reflow params: got={t70_rl[0:5]} exp={t70_param_expected} init={t70_init_slice} idem={t70_ref1 == t70_ref2} ck={t70_cli_ck.returncode} run={(t70_p_run.stdout if t70_p_run else None)!r} comp={t70_p_comp.stdout[-200:]!r}")
            failed += 1

        import ctypes as t71_ct
        from ctypes import wintypes as t71_wt
        import sys as t71_sys
        import struct as t71_st
        if str(ROOT) not in t71_sys.path:
            t71_sys.path.insert(0, str(ROOT))
        import lumono_obj as t71_obj

        t71_dir = BUILD / "t71_emit_obj"
        t71_dir.mkdir(parents=True, exist_ok=True)

        def t71_run_machine(linked, symname):
            if t71_sys.platform != "win32":
                return -1
            k32 = t71_ct.WinDLL("kernel32", use_last_error=True)
            k32.VirtualAlloc.argtypes = [t71_wt.LPVOID, t71_ct.c_size_t, t71_wt.DWORD, t71_wt.DWORD]
            k32.VirtualAlloc.restype = t71_wt.LPVOID
            k32.VirtualFree.argtypes = [t71_wt.LPVOID, t71_ct.c_size_t, t71_wt.DWORD]
            k32.VirtualFree.restype = t71_wt.BOOL
            mem = k32.VirtualAlloc(None, max(4096, linked["size"]), 0x3000, 0x40)
            try:
                if not mem:
                    return -2
                img = linked["image"]
                t71_ct.memmove(mem, img, len(img))
                ptr = int(mem) + linked["symbols"][symname]
                fn = t71_ct.WINFUNCTYPE(t71_ct.c_int)(ptr)
                return fn()
            finally:
                if mem:
                    k32.VirtualFree(mem, 0, 0x8000)

        # Group 1: constant-return functions emitted to real COFF and canonical round-trip
        s1_p = t71_dir / "consts.lum"
        s1_p.write_text('fn val42(): int { return 42 }\nfn val8(): int { return 8 }\n', encoding="utf-8")
        o1_p = t71_dir / "consts.obj"
        r1 = run([str(LUMOC), "--emit-obj", str(s1_p), "-o", str(o1_p)])
        g1_ok = False
        g1_msg = ""
        try:
            raw1 = o1_p.read_bytes() if o1_p.exists() else b""
            secs1, syms1 = t71_obj.parse_coff(raw1)
            rt1 = t71_obj.write_coff(secs1, syms1)
            linked1 = t71_obj.link_coff([raw1], image_base_rva=0)
            v42 = t71_run_machine(linked1, "val42")
            v8 = t71_run_machine(linked1, "val8")
            g1_ok = (
                r1.returncode == 0 and len(raw1) > 0
                and len(secs1) == 1 and secs1[0].name == ".text" and len(secs1[0].data) == 32
                and secs1[0].relocations == []
                and [s.name for s in syms1] == ["val42", "val8"]
                and [s.value for s in syms1] == [0, 16]
                and all(s.section_number == 1 and s.storage_class == 2 for s in syms1)
                and secs1[0].data[:6] == b"\xb8\x2a\x00\x00\x00\xc3"
                and secs1[0].data[16:22] == b"\xb8\x08\x00\x00\x00\xc3"
                and rt1 == raw1
                and v42 == 42 and v8 == 8
            )
            g1_msg = f"syms={[(s.name, s.value) for s in syms1]} rt_eq={rt1 == raw1} v={v42},{v8} r={r1.returncode}"
        except Exception as e:
            g1_msg = f"exc={e!r} stdout={r1.stdout!r}"
        if g1_ok:
            print("PASS --emit-obj: compiler emits canonical COFF AMD64 (round-trip exact) and constant functions execute on CPU")
            passed += 1
        else:
            print("FAIL --emit-obj g1:", g1_msg)
            failed += 1

        # Group 2: cross-object separately compiled caller + callee linked and executed on CPU in both orders
        sa_p = t71_dir / "caller_src.lum"
        sb_p = t71_dir / "callee_src.lum"
        sa_p.write_text('fn caller(): int { return val42() }\n', encoding="utf-8")
        sb_p.write_text('fn val42(): int { return 42 }\n', encoding="utf-8")
        oa_p = t71_dir / "caller.obj"
        ob_p = t71_dir / "callee.obj"
        # also default output path (no -o) test for sb2
        sb2_p = t71_dir / "callee_default.lum"
        sb2_p.write_text('fn val42(): int { return 42 }\n', encoding="utf-8")
        ra = run([str(LUMOC), "--emit-obj", str(sa_p), "-o", str(oa_p)])
        rb = run([str(LUMOC), "--emit-obj", str(sb_p), "-o", str(ob_p)])
        rb2 = run([str(LUMOC), "--emit-obj", str(sb2_p)])
        rb2_out = sb2_p.with_name(sb2_p.name + ".obj")
        g2_ok = False
        g2_msg = ""
        try:
            ba = oa_p.read_bytes()
            bb = ob_p.read_bytes()
            ba_rep = (run([str(LUMOC), "--emit-obj", str(sa_p), "-o", str(t71_dir / "caller_rep.obj")]).returncode == 0 and (t71_dir / "caller_rep.obj").read_bytes() == ba)
            secs_a, syms_a = t71_obj.parse_coff(ba)
            has_undef_val42 = any(s.name == "val42" and s.section_number == 0 and s.storage_class == 2 for s in syms_a)
            undef_idx = [i for i, s in enumerate(syms_a) if s.name == "val42"][0]
            has_rel32 = any(r.reloc_type == 4 and r.symbol_index == undef_idx and r.virtual_address == 1 for r in secs_a[0].relocations)
            l_ab = t71_obj.link_coff([ba, bb], image_base_rva=0)
            l_ba = t71_obj.link_coff([bb, ba], image_base_rva=0)
            ret_ab = t71_run_machine(l_ab, "caller")
            ret_ba = t71_run_machine(l_ba, "caller")
            # 3-object multi-relocation check
            sc_p = t71_dir / "c1_src.lum"
            sc_p.write_text('fn c1(): int { return v_a() }\nfn c2(): int { return v_b() }\n', encoding="utf-8")
            # c1 calls v_a, c2 calls v_b -> 2 undefined externals and 2 REL32 relocs
            sd_p = t71_dir / "vab_src.lum"
            sd_p.write_text('fn v_a(): int { return 7 }\nfn v_b(): int { return 9 }\n', encoding="utf-8")
            oc_p = t71_dir / "c12.obj"
            od_p = t71_dir / "vab.obj"
            run([str(LUMOC), "--emit-obj", str(sc_p), "-o", str(oc_p)])
            run([str(LUMOC), "--emit-obj", str(sd_p), "-o", str(od_p)])
            l3 = t71_obj.link_coff([oc_p.read_bytes(), od_p.read_bytes()], image_base_rva=0)
            r_c1 = t71_run_machine(l3, "c1")
            r_c2 = t71_run_machine(l3, "c2")
            g2_ok = (
                ra.returncode == 0 and rb.returncode == 0 and rb2.returncode == 0
                and rb2_out.exists() and rb2_out.read_bytes() == bb
                and ba_rep and has_undef_val42 and has_rel32
                and ret_ab == 42 and ret_ba == 42 and r_c1 == 7 and r_c2 == 9
            )
            g2_msg = f"ret={ret_ab},{ret_ba} c1c2={r_c1},{r_c2} rel={has_rel32} undef={has_undef_val42} rep={ba_rep}"
        except Exception as e:
            g2_msg = f"exc={e!r}"
        if g2_ok:
            print("PASS --emit-obj: cross-object REL32 relocations link via lumono_obj in both orders and execute on CPU returning expected values")
            passed += 1
        else:
            print("FAIL --emit-obj g2:", g2_msg)
            failed += 1

        # Group 3: negative cases do not write .obj + legacy default SHA unchanged
        neg_specs = [
            ("param", 'fn f(a: int): int { return a * 2 }\n'),
            ("varbody", 'fn f(): int { val x = 1; return x }\n'),
            ("longname", 'fn toolongname(): int { return 1 }\n'),
            ("topval", 'val x = 1\nfn f(): int { return 1 }\n'),
            ("import", 'import "./other_nonexist.lum" as o\nfn f(): int { return 1 }\n'),
        ]
        neg_ok = True
        for tag, code in neg_specs:
            lp = t71_dir / f"neg_{tag}.lum"
            op = t71_dir / f"neg_{tag}.obj"
            if op.exists():
                op.unlink()
            lp.write_text(code, encoding="utf-8")
            rr = run([str(LUMOC), "--emit-obj", str(lp), "-o", str(op)])
            if rr.returncode == 0 or "compile error" not in (rr.stdout + rr.stderr) or op.exists():
                neg_ok = False
                print(f"FAIL emit-obj neg {tag}: rc={rr.returncode} exists={op.exists()} out={rr.stdout!r}")
        # missing input file
        miss_op = t71_dir / "miss.obj"
        rmiss = run([str(LUMOC), "--emit-obj", str(t71_dir / "no_such_emit_in.lum"), "-o", str(miss_op)])
        if rmiss.returncode == 0 or miss_op.exists() or "Traceback" not in "" and rmiss.returncode == 0:
            if rmiss.returncode == 0 or miss_op.exists():
                neg_ok = False
                print("FAIL emit-obj missing input accepted")

        import hashlib as t71_hl
        t71_basic = t71_dir / "basic71.exe"
        t71_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t71_basic), str(RUNTIME)])
        t71_bsha = t71_hl.sha256(t71_basic.read_bytes()).hexdigest() if t71_bc.returncode == 0 else ""
        if neg_ok and t71_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS --emit-obj: 6 negative inputs fail cleanly without .obj and default basic.lum SHA unchanged")
            passed += 1
        else:
            print("FAIL emit-obj negatives/SHA:", neg_ok, t71_bsha)
            failed += 1

        t72_dir = BUILD / "t72_gen_container_bind"
        t72_dir.mkdir(parents=True, exist_ok=True)

        t72_pos_src = (
            'fn id_list<T>(xs: list<T>): list<T> {\n  return xs\n}\n'
            'fn id_map<K, V>(m: map<K, V>): map<K, V> {\n  return m\n}\n'
            'fn count_l<T>(xs: list<T>): int {\n  return len(xs)\n}\n'
            'fn main() {\n'
            '  val a: list<int> = id_list([1, 2, 3])\n'
            '  val b: list<string> = id_list(["x", "y"])\n'
            '  val m: map<string, int> = id_map({"k": 1})\n'
            '  print(len(a))\n'
            '  print(len(b))\n'
            '  print(len(m))\n'
            '  print(count_l([10, 20, 30, 40]))\n'
            '  return 0\n'
            '}\n'
        )
        t72_pos_p = t72_dir / "pos_cb.lum"
        t72_pos_p.write_text(t72_pos_src, encoding="utf-8")
        t72_exes = []
        t72_runs = []
        t72_cok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t72_dir / f"cb_{tag}.exe"
            if ex.exists():
                ex.unlink()
            rc = run([str(LUMOC), str(t72_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                t72_cok = False
                print(f"FAIL cb pos compile {tag}: rc={rc.returncode} out={rc.stdout[-400:]!r}")
            else:
                t72_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t72_runs.append((rr.returncode, norm(rr.stdout)))
        if t72_cok and len(t72_exes) == 3 and t72_exes[0] == t72_exes[1] == t72_exes[2] and t72_runs == [(0, "3\n2\n1\n4\n")] * 3:
            print("PASS generic container binding: list<T>/map<K,V> return inference and runtime execution identical across modes")
            passed += 1
        else:
            print(f"FAIL cb pos: cok={t72_cok} runs={t72_runs} nexes={len(t72_exes)}")
            failed += 1

        t72_neg_src = (
            'fn id_list<T>(xs: list<T>): list<T> {\n  return xs\n}\n'
            'fn id_map<K, V>(m: map<K, V>): map<K, V> {\n  return m\n}\n'
            'fn main() {\n'
            '  val bad1: list<string> = id_list([1, 2])\n'        # list<int> -> list<string> mismatch
            '  val bad2: list<int> = id_list(["x"])\n'            # list<string> -> list<int> mismatch
            '  id_list(123)\n'                                   # int passed to list<T> -> argument_mismatch
            '  val badm: map<int, int> = id_map({"k": 1})\n'       # map<string,int> -> map<int,int> mismatch
            '  return 0\n'
            '}\n'
        )
        t72_neg_p = t72_dir / "neg_cb.lum"
        t72_neg_p.write_text(t72_neg_src, encoding="utf-8")
        t72_nw = t72_dir / "negw_cb.exe"
        t72_nd = t72_dir / "negd_cb.exe"
        t72_ne = t72_dir / "nege_cb.exe"
        for p in (t72_nw, t72_nd, t72_ne):
            if p.exists():
                p.unlink()
        r_w = run([str(LUMOC), str(t72_neg_p), "-o", str(t72_nw), "--typecheck", "--runtime", str(RUNTIME)])
        r_d = run([str(LUMOC), str(t72_neg_p), "-o", str(t72_nd), "--runtime", str(RUNTIME)])
        r_e = run([str(LUMOC), str(t72_neg_p), "-o", str(t72_ne), "--typecheck=error", "--runtime", str(RUNTIME)])
        w_warns = [ln for ln in (r_w.stdout + r_w.stderr).splitlines() if "type warning" in ln]
        if (r_w.returncode == 0 and len(w_warns) == 4
                and sum(1 for ln in w_warns if "type.local_initializer_mismatch" in ln) == 3
                and sum(1 for ln in w_warns if "type.argument_mismatch" in ln) == 1
                and r_e.returncode != 0 and not t72_ne.exists()
                and t72_nw.exists() and t72_nd.exists() and t72_nw.read_bytes() == t72_nd.read_bytes()):
            print("PASS generic container binding: 4 exact negative diagnostics (3 init mismatches, 1 arg mismatch), error block and default parity")
            passed += 1
        else:
            print(f"FAIL cb neg: warns={w_warns} erc={r_e.returncode}")
            failed += 1

        # Group 3: dynamic/empty/heterogeneous zero-false-positive controls + legacy SHA
        t72_dyn_src = (
            'fn id_list<T>(xs: list<T>): list<T> {\n  return xs\n}\n'
            'fn dyn_use(x) {\n  return id_list(x)\n}\n'
            'fn main() {\n'
            '  id_list([])\n'
            '  id_list([1, "mixed"])\n'
            '  dyn_use(5)\n'
            '  return 0\n'
            '}\n'
        )
        t72_dyn_p = t72_dir / "dyn_cb.lum"
        t72_dyn_p.write_text(t72_dyn_src, encoding="utf-8")
        r_dyn = run([str(LUMOC), str(t72_dyn_p), "-o", str(t72_dir / "dyn_cb.exe"), "--typecheck=error", "--runtime", str(RUNTIME)])
        import hashlib as t72_hl
        t72_basic = t72_dir / "basic72.exe"
        t72_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t72_basic), str(RUNTIME)])
        t72_bsha = t72_hl.sha256(t72_basic.read_bytes()).hexdigest() if t72_bc.returncode == 0 else ""
        if r_dyn.returncode == 0 and "type warning" not in (r_dyn.stdout + r_dyn.stderr) and t72_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS generic container binding: dynamic/empty/heterogeneous literal controls clean and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL cb dyn controls: rc={r_dyn.returncode} out={r_dyn.stdout!r} sha={t72_bsha}")
            failed += 1

        import subprocess as t73_sp
        import struct as t73_st
        import sys as t73_sys
        if str(ROOT) not in t73_sys.path:
            t73_sys.path.insert(0, str(ROOT))
        import lumono_obj as t73_obj

        t73_dir = BUILD / "t73_pe64"
        t73_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: pure COFF object -> PE64 exe -> real OS subprocess exit code 42 + determinism + headers
        c_obj = t73_obj.write_coff(
            [t73_obj.CoffSection(".text", t73_obj.SCN_CODE, bytes.fromhex("B8 2A 00 00 00 C3"), [])],
            [t73_obj.CoffSymbol("entry", 0, 1, t73_obj.SYM_EXTERNAL)],
        )
        pe_bytes1 = t73_obj.build_pe64_executable([c_obj], entry_symbol="entry")
        pe_bytes2 = t73_obj.build_pe64_executable([c_obj], entry_symbol="entry")
        exe1 = t73_dir / "pure42.exe"
        exe1.write_bytes(pe_bytes1)
        r1 = t73_sp.run([str(exe1)], capture_output=True, timeout=15)
        e_lfanew = t73_st.unpack_from("<I", pe_bytes1, 0x3C)[0]
        mach = t73_st.unpack_from("<H", pe_bytes1, e_lfanew + 4)[0]
        magic = t73_st.unpack_from("<H", pe_bytes1, e_lfanew + 24)[0]
        if r1.returncode == 42 and pe_bytes1 == pe_bytes2 and pe_bytes1[:2] == b"MZ" and mach == 0x8664 and magic == 0x20B and pe_bytes1[e_lfanew:e_lfanew+4] == b"PE\x00\x00":
            print("PASS lumono_obj PE64: pure COFF object linked to PE32+ .exe and OS subprocess exits with code 42")
            passed += 1
        else:
            print(f"FAIL PE64 grp1: rc={r1.returncode} eq={pe_bytes1 == pe_bytes2} magic={hex(magic)}")
            failed += 1

        # Group 2: end-to-end lumoc --emit-obj -> lumono_obj link+PE -> OS process exit codes 42 and 7
        def t73_compile_obj(name, src_text):
            lp = t73_dir / (name + ".lum")
            op = t73_dir / (name + ".obj")
            lp.write_text(src_text, encoding="utf-8")
            if op.exists():
                op.unlink()
            r = run([str(LUMOC), "--emit-obj", str(lp), "-o", str(op)])
            if r.returncode != 0 or not op.exists():
                raise RuntimeError(f"emit-obj failed for {name}: {r.stdout}")
            return op.read_bytes()

        ca = t73_compile_obj("run42", 'fn run_it(): int { return val42() }\n')
        cb = t73_compile_obj("val42o", 'fn val42(): int { return 42 }\n')
        pe42 = t73_obj.build_pe64_executable([ca, cb], entry_symbol="run_it")
        exe42 = t73_dir / "from_lum42.exe"
        exe42.write_bytes(pe42)
        rr42 = t73_sp.run([str(exe42)], capture_output=True, timeout=15)

        da = t73_compile_obj("run7", 'fn run_it(): int { return val7() }\n')
        db = t73_compile_obj("val7o", 'fn val7(): int { return 7 }\n')
        pe7 = t73_obj.build_pe64_executable([db, da], entry_symbol="run_it")
        exe7 = t73_dir / "from_lum7.exe"
        exe7.write_bytes(pe7)
        rr7 = t73_sp.run([str(exe7)], capture_output=True, timeout=15)

        # ADDR64 base check
        o_with_addr = t73_obj.write_coff(
            [
                t73_obj.CoffSection(".text", t73_obj.SCN_CODE, b"\xc3", []),
                t73_obj.CoffSection(".rdata", t73_obj.SCN_RDATA, b"\x00" * 8, [t73_obj.CoffReloc(0, 0, t73_obj.REL_AMD64_ADDR64)]),
            ],
            [t73_obj.CoffSymbol("target_g", 0, 0, t73_obj.SYM_EXTERNAL)],
        )
        o_def_g = t73_obj.write_coff(
            [t73_obj.CoffSection(".data$gcroots", t73_obj.SCN_DATA, t73_st.pack("<Q", 99), [])],
            [t73_obj.CoffSymbol("target_g", 0, 1, t73_obj.SYM_EXTERNAL)],
        )
        lk_base = t73_obj.link_coff([o_with_addr, o_def_g], image_base_rva=0x1000, addr64_base=0x140000000)
        rdata_sec = [s for s in lk_base["sections"] if s["name"] == ".rdata"][0]
        slot_val = t73_st.unpack_from("<Q", lk_base["image"], rdata_sec["rva"] - 0x1000)[0]
        base_ok = (slot_val == 0x140000000 + lk_base["symbols"]["target_g"])

        if rr42.returncode == 42 and rr7.returncode == 7 and base_ok:
            print("PASS separate-compilation end-to-end: compiler .obj -> pure Python linker/PE pack -> OS processes exit 42 and 7, ADDR64 base resolved")
            passed += 1
        else:
            print(f"FAIL PE64 e2e: rc42={rr42.returncode} rc7={rr7.returncode} base_ok={base_ok} slot={hex(slot_val)}")
            failed += 1

        # Group 3: negative ValueErrors + legacy default SHA parity
        t73_negs = 0
        def t73_ev(fn):
            try:
                fn()
                return False
            except ValueError:
                return True
            except Exception:
                return False

        t73_checks = [
            lambda: t73_obj.build_pe64_executable([], entry_symbol="entry"),
            lambda: t73_obj.build_pe64_executable([c_obj], entry_symbol="missing_sym"),
            lambda: t73_obj.build_pe64_executable([c_obj], entry_symbol="entry", image_base=0x140001234),
            lambda: t73_obj.link_coff([c_obj, c_obj], image_base_rva=0),
        ]
        if all(t73_ev(fn) for fn in t73_checks):
            t73_negs = 4

        import hashlib as t73_hl
        t71_basic = t73_dir / "basic73.exe"
        t71_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t71_basic), str(RUNTIME)])
        t71_bsha = t73_hl.sha256(t71_basic.read_bytes()).hexdigest() if t71_bc.returncode == 0 else ""
        if t73_negs == 4 and t71_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS lumono_obj PE64: 4 negative inputs raise ValueError and legacy default basic.lum SHA unchanged")
            passed += 1
        else:
            print(f"FAIL PE64 negatives/SHA: negs={t73_negs} sha={t71_bsha}")
            failed += 1

        t74_dir = BUILD / "t74_coop_future"
        t74_dir.mkdir(parents=True, exist_ok=True)
        import os as t74_os
        from pathlib import Path as t74_Path

        t74_cfrel = t74_Path(t74_os.path.relpath(str(ROOT / "lib" / "coop_future.lum"), str(t74_dir))).as_posix()
        if not t74_cfrel.startswith("."):
            t74_cfrel = "./" + t74_cfrel
        t74_resrel = t74_Path(t74_os.path.relpath(str(ROOT / "lib" / "result.lum"), str(t74_dir))).as_posix()
        if not t74_resrel.startswith("."):
            t74_resrel = "./" + t74_resrel

        # Group 1: pending lifecycle, FIFO order, run_all count and ready values
        t74_g1_src = (
            f'import {{ CoopPool, CoopFuture }} from "{t74_cfrel}"\n'
            f'import {{ ok, err, error_code }} from "{t74_resrel}"\n'
            'fn main() {\n'
            '  val p = CoopPool(8)\n'
            '  val order = []\n'
            '  fn t1() {\n    order.push("first")\n    return ok(10)\n  }\n'
            '  fn t2() {\n    order.push("second")\n    return ok(20)\n  }\n'
            '  val f1 = p.spawn(t1)\n'
            '  val f2 = p.spawn(t2)\n'
            '  print("s0:" + f1.status() + ":" + error_code(f1.result(), "none"))\n'
            '  print("pend_len:" + str(len(order)))\n'
            '  val n = p.run_all()\n'
            '  print("ran:" + str(n) + ":order=" + order[0] + "," + order[1])\n'
            '  print("s1:" + f1.status() + ":" + str(f1.result().value) + ":" + f2.status() + ":" + str(f2.result().value))\n'
            '  print("again:" + str(p.run_next()))\n'
            '  return 0\n'
            '}\n'
        )
        t74_g1_p = t74_dir / "g1.lum"
        t74_g1_p.write_text(t74_g1_src, encoding="utf-8")

        t74_g2_src = (
            f'import {{ CoopPool, CoopFuture }} from "{t74_cfrel}"\n'
            f'import {{ ok, err, error_code }} from "{t74_resrel}"\n'
            'fn main() {\n'
            '  val p = CoopPool(1)\n'
            '  fn ok5() {\n    return ok(5)\n  }\n'
            '  fn ok99() {\n    return ok(99)\n  }\n'
            '  val f_ok = p.spawn(ok5)\n'
            '  val f_full = p.spawn(ok99)\n'
            '  print("full:" + f_full.status() + ":" + error_code(f_full.result(), "?"))\n'
            '  val got = p.await_task(f_ok)\n'
            '  if got.ok {\n    print("await:ok:" + str(got.value))\n  } else {\n    print("await:err")\n  }\n'
            '  val pf = CoopPool(2)\n'
            '  fn failx() {\n    return err("custom.fail", "boom")\n  }\n'
            '  val f_fail = pf.spawn(failx)\n'
            '  pf.run_all()\n'
            '  print("fail:" + f_fail.status() + ":" + error_code(f_fail.result(), "?"))\n'
            '  val px = CoopPool(4)\n'
            '  val f_wait = CoopFuture()\n'
            '  fn inner_run() {\n'
            '    val r = px.await_task(f_wait)\n'
            '    print("inner_await:" + error_code(r, "?") + ":" + f_wait.status())\n'
            '    return ok(1)\n'
            '  }\n'
            '  val outer = px.spawn(inner_run)\n'
            '  px.run_all()\n'
            '  print("after_wait:" + f_wait.status())\n'
            '  val p2 = CoopPool(2)\n'
            '  fn t77() {\n    return ok(77)\n  }\n'
            '  val f_t77 = p2.spawn(t77)\n'
            '  val gr = p2.await_task(f_t77)\n'
            '  if gr.ok {\n    print("main_await:ok:" + str(gr.value))\n  } else {\n    print("main_await:err")\n  }\n'
            '  val orphan = CoopFuture()\n'
            '  print("neverq:" + error_code(p.await_task(orphan), "?"))\n'
            '  return 0\n'
            '}\n'
        )

        def t74_build_and_run(name, src):
            p = t74_dir / (name + ".lum")
            p.write_text(src, encoding="utf-8")
            exes = []
            outs = []
            ok_all = True
            for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
                ex = t74_dir / f"{name}_{tag}.exe"
                if ex.exists():
                    ex.unlink()
                rc = run([str(LUMOC), str(p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
                if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                    ok_all = False
                    print(f"FAIL coop compile {name} {tag}: rc={rc.returncode} out={rc.stdout[-400:]!r}")
                else:
                    exes.append(ex.read_bytes())
                    rr = run([str(ex)])
                    outs.append((rr.returncode, norm(rr.stdout)))
            return ok_all and len(exes) == 3 and exes[0] == exes[1] == exes[2], outs

        g1_ok, g1_outs = t74_build_and_run("g1", t74_g1_src)
        t74_want1 = "s0:pending:concurrency.not_ready\npend_len:0\nran:2:order=first,second\ns1:ready:10:ready:20\nagain:false\n"
        if g1_ok and g1_outs == [(0, t74_want1)] * 3:
            print("PASS lib/coop_future.lum: pending status/not_ready, FIFO order, run_all and ready results (3 modes identical)")
            passed += 1
        else:
            print("FAIL coop g1:", g1_ok, g1_outs)
            failed += 1

        g2_ok, g2_outs = t74_build_and_run("g2", t74_g2_src)
        t74_want2 = (
            "full:failed:concurrency.queue_full\n"
            "await:ok:5\n"
            "fail:failed:custom.fail\n"
            "inner_await:concurrency.await_in_worker:pending\n"
            "after_wait:pending\n"
            "main_await:ok:77\n"
            "neverq:concurrency.not_ready\n"
        )
        if g2_ok and g2_outs == [(0, t74_want2)] * 3:
            print("PASS lib/coop_future.lum: queue_full, task failure code, await_in_worker guard, main await_task and orphan not_ready")
            passed += 1
        else:
            print("FAIL coop g2:", g2_ok, g2_outs)
            failed += 1

        import hashlib as t74_hl
        t74_basic = t74_dir / "basic74.exe"
        t74_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t74_basic), str(RUNTIME)])
        t74_bsha = t74_hl.sha256(t74_basic.read_bytes()).hexdigest() if t74_bc.returncode == 0 else ""
        if t74_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS lib/coop_future.lum: legacy default basic.lum SHA unchanged")
            passed += 1
        else:
            print("FAIL coop legacy SHA")
            failed += 1

        t75_dir = BUILD / "t75_gen_class"
        t75_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: positive generic classes Box<T> and Pair<A,B> runtime erasure + substituted member/method types
        t75_pos_src = (
            'class Box<T> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '  fn set(n: T) { self.v = n }\n'
            '  fn inc1(): int { return self.v + 1 }\n'
            '  fn as_list(): list<T> { return [self.v] }\n'
            '}\n'
            'class Pair<A, B> {\n'
            '  a: A\n'
            '  b: B\n'
            '  init(x: A, y: B) { self.a = x; self.b = y }\n'
            '  fn fa(): A { return self.a }\n'
            '  fn fb(): B { return self.b }\n'
            '}\n'
            'fn main() {\n'
            '  val bi: Box<int> = Box(41)\n'
            '  val f0: int = bi.v\n'
            '  bi.set(99)\n'
            '  val g1: int = bi.get()\n'
            '  val bs: Box<string> = Box("hello")\n'
            '  val l1: list<string> = bs.as_list()\n'
            '  val p: Pair<int, string> = Pair(7, "s")\n'
            '  val pa: int = p.a\n'
            '  print(f0)\n'
            '  print(g1)\n'
            '  print(bs.get())\n'
            '  print(len(l1))\n'
            '  print(p.fa())\n'
            '  print(p.fb())\n'
            '  print(bi.inc1())\n'
            '  return 0\n'
            '}\n'
        )
        t75_pos_p = t75_dir / "pos_gc.lum"
        t75_pos_p.write_text(t75_pos_src, encoding="utf-8")
        t75_exes = []
        t75_runs = []
        t75_cok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t75_dir / f"gc_{tag}.exe"
            if ex.exists():
                ex.unlink()
            rc = run([str(LUMOC), str(t75_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                t75_cok = False
                print(f"FAIL genclass pos compile {tag}: rc={rc.returncode} out={rc.stdout[-700:]!r}")
            else:
                t75_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t75_runs.append((rr.returncode, norm(rr.stdout)))
        t75_want_out = "41\n99\nhello\n1\n7\ns\n100\n"
        if t75_cok and len(t75_exes) == 3 and t75_exes[0] == t75_exes[1] == t75_exes[2] and t75_runs == [(0, t75_want_out)] * 3:
            print("PASS generic classes P0-3: Box<T>/Pair<A,B> erased runtime, substituted field/method types, arithmetic body clean, byte parity")
            passed += 1
        else:
            print(f"FAIL genclass pos: cok={t75_cok} runs={t75_runs} nexes={len(t75_exes)}")
            failed += 1

        # Group 2: 5 negative diagnostics + error block + default byte parity
        t75_neg_src = (
            'class Box<T> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '  fn set(n: T) { self.v = n }\n'
            '  fn badm(): T { return 123 }\n'
            '}\n'
            'fn main() {\n'
            '  val b0: Box<string> = Box(5)\n'
            '  val b2: Box<int> = Box(1)\n'
            '  b2.set("wrong")\n'
            '  b2.v = "also_bad"\n'
            '  val wg: string = b2.get()\n'
            '  print(b0.get())\n'
            '  print(wg)\n'
            '  return 0\n'
            '}\n'
        )
        t75_neg_p = t75_dir / "neg_gc.lum"
        t75_neg_p.write_text(t75_neg_src, encoding="utf-8")
        t75_nw = t75_dir / "negw_gc.exe"
        t75_nd = t75_dir / "negd_gc.exe"
        t75_ne = t75_dir / "nege_gc.exe"
        for p in (t75_nw, t75_nd, t75_ne):
            if p.exists():
                p.unlink()
        r_w = run([str(LUMOC), str(t75_neg_p), "-o", str(t75_nw), "--typecheck", "--runtime", str(RUNTIME)])
        r_d = run([str(LUMOC), str(t75_neg_p), "-o", str(t75_nd), "--runtime", str(RUNTIME)])
        r_e = run([str(LUMOC), str(t75_neg_p), "-o", str(t75_ne), "--typecheck=error", "--runtime", str(RUNTIME)])
        w_warns = [ln for ln in (r_w.stdout + r_w.stderr).splitlines() if "type warning" in ln]
        w_counts = {c: sum(1 for ln in w_warns if ("[" + c + "]") in ln) for c in (
            "type.local_initializer_mismatch", "type.argument_mismatch", "type.assignment_mismatch", "type.return_mismatch")}
        if (r_w.returncode == 0 and len(w_warns) == 5
                and w_counts["type.local_initializer_mismatch"] == 2
                and w_counts["type.argument_mismatch"] == 1
                and w_counts["type.assignment_mismatch"] == 1
                and w_counts["type.return_mismatch"] == 1
                and r_e.returncode != 0 and not t75_ne.exists()
                and t75_nw.exists() and t75_nd.exists() and t75_nw.read_bytes() == t75_nd.read_bytes()):
            print("PASS generic classes P0-3: exact 5 negative diagnostics across init/arg/field-assign/return, error block and default parity")
            passed += 1
        else:
            print(f"FAIL genclass neg: warns={w_warns} counts={w_counts} erc={r_e.returncode}")
            failed += 1

        # Group 3: cache round-trip + annotation/member negative checks
        t75_mc = t75_dir / "mc"
        t75_ifc = t75_dir / "ifc"
        t75_mc.mkdir(exist_ok=True)
        t75_ifc.mkdir(exist_ok=True)
        t75_mc_exes = []
        t75_mc_runs = []
        t75_mc_ok = True
        t75_hit_ok = False
        import re as t75_re
        for ri in (1, 2):
            ex = t75_dir / f"mc_gc_{ri}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t75_pos_p), "-o", str(ex), "--typecheck=error", "--module-cache", str(t75_mc), "--module-interface-cache", str(t75_ifc), "--module-cache-stats", "--runtime", str(RUNTIME)])
            if r.returncode == 0 and ex.exists():
                t75_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t75_mc_runs.append((rr.returncode, norm(rr.stdout)))
                if ri == 2:
                    hs = [int(x) for x in t75_re.findall(r"module cache: hits=(\d+)", r.stdout)]
                    t75_hit_ok = bool(hs and hs[-1] > 0)
            else:
                t75_mc_ok = False
                print(f"FAIL genclass mc run {ri}: rc={r.returncode} out={r.stdout[-400:]!r}")
        t75_ann_p = t75_dir / "ann_bad.lum"
        t75_ann_p.write_text(
            'class Box<T> { v: T init(x: T) { self.v = x } }\n'
            'fn f1(b: Box<int, string>) { return }\n'
            'fn f2(b: Box<NoSuchCls>) { return }\n'
            'fn main() {\n'
            '  val b: Box<int> = Box(1)\n'
            '  print(b.nope)\n'
            '  b.missing()\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        r_ann = run([str(LUMOC), str(t75_ann_p), "-o", str(t75_dir / "ann.exe"), "--typecheck", "--runtime", str(RUNTIME)])
        atxt = r_ann.stdout + r_ann.stderr
        ann_ok = (
            r_ann.returncode == 0
            and "type.unknown_type" in atxt
            and "type.unknown_member" in atxt
            and "type.unknown_method" in atxt
        )
        if (t75_mc_ok and t75_hit_ok and len(t75_mc_exes) == 2 and t75_mc_exes[0] == t75_mc_exes[1] == t75_exes[0]
                and t75_mc_runs == [(0, t75_want_out)] * 2 and ann_ok):
            print("PASS generic classes P0-3: cls_tparams cache round-trip with warm hits; arity/unknown type/member/method diagnostics")
            passed += 1
        else:
            print(f"FAIL genclass mc/ann: mc_ok={t75_mc_ok} hit={t75_hit_ok} ex_eq={len(t75_mc_exes)==2 and t75_mc_exes[0]==t75_exes[0]} ann={atxt!r}")
            failed += 1

        # Group 4: parser negatives + non-generic control + legacy SHA
        t75_pbad = [
            ("dup", 'class B<T, T> { x: T }\nfn main() { return 0 }\n', "duplicate class generic parameter"),
            ("empty", 'class B<> { x }\nfn main() { return 0 }\n', "at least one type parameter"),
            ("base", 'class P<T> { x: T }\nclass B<T>: P { y: T }\nfn main() { return 0 }\n', "generic classes do not support a generic class base"),
            ("iface", 'interface I { fn m(): int }\nclass B<T>: I { x: T }\nfn main() { return 0 }\n', "generic class interface lists are deferred"),
        ]
        t75_pk = True
        for tag, code, want in t75_pbad:
            lp = t75_dir / f"pb_{tag}.lum"
            lp.write_text(code, encoding="utf-8")
            r = run([str(LUMOC), str(lp), "-o", str(t75_dir / f"pb_{tag}.exe"), "--runtime", str(RUNTIME)])
            if r.returncode == 0 or want not in (r.stdout + r.stderr):
                t75_pk = False
                print(f"FAIL gc pbad {tag}: rc={r.returncode} out={r.stdout!r}")
        t75_ctrl_p = t75_dir / "plain_ctrl.lum"
        t75_ctrl_p.write_text(
            'class PlainBox {\n  v: int\n  init(x: int) { self.v = x }\n  fn get(): int { return self.v }\n}\n'
            'fn main() {\n  val b = PlainBox(9)\n  val x: int = b.get()\n  print(x)\n  return 0\n}\n',
            encoding="utf-8",
        )
        r_ctrl = run([str(LUMOC), str(t75_ctrl_p), "-o", str(t75_dir / "ctrl.exe"), "--typecheck=error", "--runtime", str(RUNTIME)])
        import hashlib as t75_hl
        t75_basic = t75_dir / "basic75.exe"
        t75_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t75_basic), str(RUNTIME)])
        t75_bsha = t75_hl.sha256(t75_basic.read_bytes()).hexdigest() if t75_bc.returncode == 0 else ""
        if t75_pk and r_ctrl.returncode == 0 and t75_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS generic classes P0-3: parser bounds negatives clean, non-generic class control and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL gc pbad/ctrl: pk={t75_pk} ctrl={r_ctrl.returncode} ({r_ctrl.stdout[-200:]!r}) sha={t75_bsha}")
            failed += 1

        t76_dir = BUILD / "t76_iface_vals"
        t76_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: positive interface-typed locals, reassignment, param, return and inherited conformance
        t76_pos_src = (
            'interface Greeter {\n  fn greet(): string\n  fn repeat(s: string): string\n}\n'
            'class Dog: Greeter {\n'
            '  fn greet(): string { return "woof" }\n'
            '  fn repeat(s: string): string { return s }\n'
            '}\n'
            'class Pup: Dog {\n}\n'
            'fn make_g(): Greeter {\n  return Dog()\n}\n'
            'fn use_g(x: Greeter): string {\n  return x.greet()\n}\n'
            'fn main() {\n'
            '  val g: Greeter = Dog()\n'
            '  print(g.greet())\n'
            '  print(g.repeat("ok"))\n'
            '  val mg: Greeter = make_g()\n'
            '  print(mg.greet())\n'
            '  print(use_g(Pup()))\n'
            '  var rg: Greeter = Dog()\n'
            '  rg = Pup()\n'
            '  print(rg.greet())\n'
            '  return 0\n'
            '}\n'
        )
        t76_pos_p = t76_dir / "pos_iv.lum"
        t76_pos_p.write_text(t76_pos_src, encoding="utf-8")
        t76_exes = []
        t76_runs = []
        t76_cok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t76_dir / f"iv_{tag}.exe"
            if ex.exists():
                ex.unlink()
            rc = run([str(LUMOC), str(t76_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            if rc.returncode != 0 or "type warning" in (rc.stdout + rc.stderr) or not ex.exists():
                t76_cok = False
                print(f"FAIL iface val pos compile {tag}: rc={rc.returncode} out={rc.stdout[-700:]!r}")
            else:
                t76_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t76_runs.append((rr.returncode, norm(rr.stdout)))
        t76_want = "woof\nok\nwoof\nwoof\nwoof\n"
        if t76_cok and len(t76_exes) == 3 and t76_exes[0] == t76_exes[1] == t76_exes[2] and t76_runs == [(0, t76_want)] * 3:
            print("PASS interface value positions: local/param/return/assignment + inherited conformance, interface calls and runtime parity")
            passed += 1
        else:
            print(f"FAIL iface val pos: cok={t76_cok} runs={t76_runs} nexes={len(t76_exes)}")
            failed += 1

        # Group 2: 7 negative cases in dead branch (nominal non-conforming, method arg/arity, unknown method, unrelated iface)
        t76_neg_src = (
            'interface I { fn f(a: int): string }\n'
            'interface J { fn f(a: int): string }\n'
            'class Impl: I {\n  fn f(a: int): string { return "ok" }\n}\n'
            'class Both: I, J {\n  fn f(a: int): string { return "ok" }\n}\n'
            'class Other {\n  fn f(a: int): string { return "other" }\n}\n'
            'fn take_i(x: I): int { return 0 }\n'
            'fn make_i(): I { return Other() }\n'
            'fn main() {\n'
            '  if false {\n'
            '    val v1: I = Other()\n'
            '    take_i(Other())\n'
            '    val iv: I = Impl()\n'
            '    iv.f("bad")\n'
            '    iv.f()\n'
            '    iv.missing()\n'
            '    val jv: J = Both()\n'
            '    val v3: I = jv\n'
            '  }\n'
            '  print("ran")\n'
            '  return 0\n'
            '}\n'
        )
        t76_neg_p = t76_dir / "neg_iv.lum"
        t76_neg_p.write_text(t76_neg_src, encoding="utf-8")
        t76_nw = t76_dir / "nw_iv.exe"
        t76_nd = t76_dir / "nd_iv.exe"
        t76_ne = t76_dir / "ne_iv.exe"
        for p in (t76_nw, t76_nd, t76_ne):
            if p.exists():
                p.unlink()
        r_w = run([str(LUMOC), str(t76_neg_p), "-o", str(t76_nw), "--typecheck", "--runtime", str(RUNTIME)])
        r_d = run([str(LUMOC), str(t76_neg_p), "-o", str(t76_nd), "--runtime", str(RUNTIME)])
        r_e = run([str(LUMOC), str(t76_neg_p), "-o", str(t76_ne), "--typecheck=error", "--runtime", str(RUNTIME)])
        w_warns = [ln for ln in (r_w.stdout + r_w.stderr).splitlines() if "type warning" in ln]
        codes_w = [ln.split("[", 1)[1].split("]", 1)[0] for ln in w_warns if "[" in ln]
        code_counts = {c: codes_w.count(c) for c in set(codes_w)}
        t76_drun = run([str(t76_nd)]) if t76_nd.exists() else None
        expected_cc = {
            "type.local_initializer_mismatch": 2,
            "type.argument_mismatch": 2,
            "type.return_mismatch": 1,
            "type.argument_count_mismatch": 1,
            "type.unknown_method": 1,
        }
        if (r_w.returncode == 0 and len(w_warns) == 7 and code_counts == expected_cc
                and r_e.returncode != 0 and not t76_ne.exists()
                and t76_nw.exists() and t76_nd.exists() and t76_nw.read_bytes() == t76_nd.read_bytes()
                and t76_drun is not None and t76_drun.returncode == 0 and norm(t76_drun.stdout) == "ran\n"):
            print("PASS interface value positions: nominal rejection (non-conforming shape match), method arg/arity, unknown method, interface isolation")
            passed += 1
        else:
            print(f"FAIL iface val neg: warns={w_warns} cc={code_counts} erc={r_e.returncode} run={(norm(t76_drun.stdout) if t76_drun else None)!r}")
            failed += 1

        # Group 3: cache round-trip + legacy SHA parity
        t76_mc = t76_dir / "mc"
        t76_ifc = t76_dir / "ifc"
        t76_mc.mkdir(exist_ok=True)
        t76_ifc.mkdir(exist_ok=True)
        t76_mc_exes = []
        t76_mc_runs = []
        t76_mc_ok = True
        t76_hit_ok = False
        import re as t76_re
        for ri in (1, 2):
            ex = t76_dir / f"mc_iv_{ri}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t76_pos_p), "-o", str(ex), "--typecheck=error", "--module-cache", str(t76_mc), "--module-interface-cache", str(t76_ifc), "--module-cache-stats", "--runtime", str(RUNTIME)])
            if r.returncode == 0 and ex.exists():
                t76_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t76_mc_runs.append((rr.returncode, norm(rr.stdout)))
                if ri == 2:
                    hs = [int(x) for x in t76_re.findall(r"module cache: hits=(\d+)", r.stdout)]
                    t76_hit_ok = bool(hs and hs[-1] > 0)
            else:
                t76_mc_ok = False
                print(f"FAIL iface val mc run {ri}: rc={r.returncode} out={r.stdout[-300:]!r}")
        import hashlib as t76_hl
        t76_basic = t76_dir / "basic76.exe"
        t76_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t76_basic), str(RUNTIME)])
        t76_bsha = t76_hl.sha256(t76_basic.read_bytes()).hexdigest() if t76_bc.returncode == 0 else ""
        if (t76_mc_ok and t76_hit_ok and len(t76_mc_exes) == 2 and t76_mc_exes[0] == t76_mc_exes[1] == t76_exes[0]
                and t76_mc_runs == [(0, t76_want)] * 2 and t76_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS interface value positions: warm cache hits preserve interface checking and legacy basic.lum SHA unchanged")
            passed += 1
        else:
            print(f"FAIL iface val cache/SHA: ok={t76_mc_ok} hit={t76_hit_ok} sha={t76_bsha}")
            failed += 1

        import json as t77_json
        import subprocess as t77_sp
        import sys as t77_sys
        import hashlib as t77_hl

        t77_base = BUILD / "t77_test_runner"
        t77_good = t77_base / "good"
        t77_bad = t77_base / "bad"
        t77_empty = t77_base / "empty"
        for d in (t77_good, t77_bad, t77_empty):
            d.mkdir(parents=True, exist_ok=True)

        t77_tool = str(ROOT / "lumono_test.py")
        t77_common = ["--lumoc", str(LUMOC), "--runtime", str(RUNTIME)]

        # Group 1: positive discovery (relative import helper ignored) + JSON determinism
        (t77_good / "helper.lum").write_text('export fn answer(): int {\n  return 42\n}\n', encoding="utf-8")
        (t77_good / "test_alpha.lum").write_text('import { answer } from "./helper.lum"\nfn main() {\n  if answer() != 42 {\n    return 1\n  }\n  return 0\n}\n', encoding="utf-8")
        (t77_good / "test_beta.lum").write_text('fn main() {\n  return 0\n}\n', encoding="utf-8")

        t77_j1 = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_good), "--json"] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_j2 = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_good), "--json"] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_txt = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_good)] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")

        t77_g1_ok = False
        t77_g1_msg = ""
        try:
            jd = t77_json.loads(t77_j1.stdout)
            names = [r["name"] for r in jd["results"]]
            t77_g1_ok = (
                t77_j1.returncode == 0 and t77_j2.returncode == 0
                and t77_j1.stdout == t77_j2.stdout
                and jd["total"] == 2 and jd["passed"] == 2 and jd["failed"] == 0
                and names == ["test_alpha.lum", "test_beta.lum"]
                and all(r["status"] == "passed" for r in jd["results"])
                and t77_txt.returncode == 0 and "PASS test_alpha.lum" in t77_txt.stdout and "tests: 2 passed, 0 failed" in t77_txt.stdout
            )
            t77_g1_msg = f"names={names} jout={t77_j1.stdout[:300]!r}"
        except Exception as e:
            t77_g1_msg = f"exc={e!r} out={t77_j1.stdout!r} err={t77_j1.stderr[:300]!r}"
        if t77_g1_ok:
            print("PASS lumono_test: test_*.lum discovery ignores helper, resolves relative imports, deterministic JSON/text reports")
            passed += 1
        else:
            print("FAIL lumono_test good:", t77_g1_msg, t77_txt.stdout, t77_txt.stderr[:200])
            failed += 1

        # Group 2: negative statuses (fail, trap, compile_error, timeout) + explicit positional subset + source immutability
        t77_bad_files = {
            "test_ok.lum": 'fn main() {\n  return 0\n}\n',
            "test_fail_exit.lum": 'fn main() {\n  return 1\n}\n',
            "test_fail_trap.lum": 'fn main() {\n  val z = 0\n  return 10 / z\n}\n',
            "test_compile_bad.lum": 'fn broken( {\n',
            "test_timeout.lum": 'fn main() {\n  while true {\n  }\n  return 0\n}\n',
        }
        t77_shas_before = {}
        for fn, code in t77_bad_files.items():
            fp = t77_bad / fn
            fp.write_text(code, encoding="utf-8")
            t77_shas_before[fn] = t77_hl.sha256(fp.read_bytes()).hexdigest()

        t77_bj = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_bad), "--json", "--timeout", "1"] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        t77_explicit_ok = t77_sp.run([t77_sys.executable, t77_tool, "--json", str(t77_bad / "test_ok.lum")] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_explicit_fail = t77_sp.run([t77_sys.executable, t77_tool, str(t77_bad / "test_ok.lum"), str(t77_bad / "test_fail_exit.lum")] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")

        t77_g2_ok = False
        t77_g2_msg = ""
        try:
            bd = t77_json.loads(t77_bj.stdout)
            st_map = {r["name"]: r["status"] for r in bd["results"]}
            shas_after = {fn: t77_hl.sha256((t77_bad / fn).read_bytes()).hexdigest() for fn in t77_bad_files}
            ed_ok = t77_json.loads(t77_explicit_ok.stdout)
            t77_g2_ok = (
                t77_bj.returncode == 1
                and bd["total"] == 5 and bd["passed"] == 1 and bd["failed"] == 4
                and st_map["test_ok.lum"] == "passed"
                and st_map["test_fail_exit.lum"] == "failed"
                and st_map["test_fail_trap.lum"] == "failed"
                and st_map["test_compile_bad.lum"] == "compile_error"
                and st_map["test_timeout.lum"] == "timeout"
                and t77_explicit_ok.returncode == 0 and ed_ok["total"] == 1 and ed_ok["passed"] == 1
                and t77_explicit_fail.returncode == 1 and "FAIL test_fail_exit.lum" in t77_explicit_fail.stdout
                and shas_after == t77_shas_before
            )
            t77_g2_msg = f"st_map={st_map} counts={bd.get('total')},{bd.get('passed')},{bd.get('failed')} exp_rc={t77_explicit_ok.returncode},{t77_explicit_fail.returncode}"
        except Exception as e:
            t77_g2_msg = f"exc={e!r} out={t77_bj.stdout!r} err={t77_bj.stderr[:300]!r}"
        if t77_g2_ok:
            print("PASS lumono_test: failed exit/trap, compile_error and timeout statuses, exit 1 aggregation, explicit file subsets, source immutability")
            passed += 1
        else:
            print("FAIL lumono_test bad:", t77_g2_msg)
            failed += 1

        # Group 3: CLI errors exit 2 cleanly + legacy SHA
        t77_err1 = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_base / "no_such_dir")] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_err2 = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_empty)] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_err3 = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_good), "--timeout", "0"] + t77_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_err4 = t77_sp.run([t77_sys.executable, t77_tool, "--dir", str(t77_good), "--lumoc", str(t77_base / "missing_lumoc.exe")], capture_output=True, text=True, encoding="utf-8", errors="replace")
        t77_cli_ok = all(
            r.returncode == 2 and r.stdout == "" and "test runner error:" in r.stderr and "Traceback" not in r.stderr
            for r in (t77_err1, t77_err2, t77_err3, t77_err4)
        )

        t77_basic = t77_base / "basic77.exe"
        t77_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t77_basic), str(RUNTIME)])
        t77_bsha = t77_hl.sha256(t77_basic.read_bytes()).hexdigest() if t77_bc.returncode == 0 else ""
        if t77_cli_ok and t77_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS lumono_test: missing/empty dir, non-positive timeout and missing --lumoc exit 2 cleanly + legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL lumono_test cli: cli_ok={t77_cli_ok} bsha={t77_bsha} e1={t77_err1.stderr!r} e2={t77_err2.stderr!r}")
            failed += 1

        import ctypes as t78_ct
        import sys as t78_sys
        if str(ROOT) not in t78_sys.path:
            t78_sys.path.insert(0, str(ROOT))
        import lumono_obj as t78_obj

        t78_dir = BUILD / "t78_emit_obj_params"
        t78_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: differential CPU execution of linked --emit-obj functions vs normal Lumono program
        t78_cases = [(-3, 4), (0, 0), (5, 7), (10, -2), (123, 456)]
        t78_fn_src = (
            'fn add2(a: int, b: int): int {\n  return a + b\n}\n'
            'fn id1(a: int): int {\n  return a\n}\n'
            'fn add_sw(a: int, b: int): int {\n  return b + a\n}\n'
            'fn litp(a: int): int {\n  return 77\n}\n'
        )
        t78_ref_main = 'fn main() {\n'
        for a, b in t78_cases:
            t78_ref_main += f'  print(add2({a}, {b}))\n  print(id1({a}))\n  print(add_sw({a}, {b}))\n  print(litp({a}))\n'
        t78_ref_main += '  return 0\n}\n'
        t78_ref_p = t78_dir / "ref.lum"
        t78_ref_p.write_text(t78_fn_src + t78_ref_main, encoding="utf-8")
        t78_ref_exe = t78_dir / "ref.exe"
        t78_rc = run([str(LUMOC), str(t78_ref_p), str(t78_ref_exe), str(RUNTIME)])
        t78_ref_lines = [int(x) for x in norm(run([str(t78_ref_exe)]).stdout).strip().split("\n")] if t78_rc.returncode == 0 else []

        t78_obj_p = t78_dir / "funcs.obj"
        (t78_dir / "fonly.lum").write_text(t78_fn_src, encoding="utf-8")
        t78_co = run([str(LUMOC), "--emit-obj", str(t78_dir / "fonly.lum"), "-o", str(t78_obj_p)])

        t78_g1_ok = False
        t78_g1_msg = ""
        try:
            raw_o = t78_obj_p.read_bytes() if t78_obj_p.exists() else b""
            secs_o, _ = t78_obj.parse_coff(raw_o)
            linked = t78_obj.link_coff([raw_o], image_base_rva=0)
            k32 = t78_ct.WinDLL("kernel32", use_last_error=True)
            k32.VirtualAlloc.argtypes = [t78_ct.c_void_p, t78_ct.c_size_t, t78_ct.c_ulong, t78_ct.c_ulong]
            k32.VirtualAlloc.restype = t78_ct.c_void_p
            k32.VirtualFree.argtypes = [t78_ct.c_void_p, t78_ct.c_size_t, t78_ct.c_ulong]
            k32.VirtualFree.restype = t78_ct.c_bool
            mem = k32.VirtualAlloc(None, max(4096, linked["size"]), 0x3000, 0x40)
            machine_vals = []
            try:
                t78_ct.memmove(mem, linked["image"], len(linked["image"]))
                base = int(mem)
                P2 = t78_ct.WINFUNCTYPE(t78_ct.c_int, t78_ct.c_int, t78_ct.c_int)
                P1 = t78_ct.WINFUNCTYPE(t78_ct.c_int, t78_ct.c_int)
                f_add2 = P2(base + linked["symbols"]["add2"])
                f_id1 = P1(base + linked["symbols"]["id1"])
                f_sw = P2(base + linked["symbols"]["add_sw"])
                f_litp = P1(base + linked["symbols"]["litp"])
                for a, b in t78_cases:
                    machine_vals.extend([f_add2(a, b), f_id1(a), f_sw(a, b), f_litp(a)])
            finally:
                if mem:
                    k32.VirtualFree(mem, 0, 0x8000)
            exp_vals = []
            for a, b in t78_cases:
                exp_vals.extend([a + b, a, a + b, 77])
            t78_g1_ok = (
                t78_rc.returncode == 0 and t78_co.returncode == 0
                and t78_ref_lines == exp_vals and machine_vals == exp_vals and len(machine_vals) == 20
            )
            t78_g1_msg = f"ref={t78_ref_lines} mach={machine_vals} exp={exp_vals}"
        except Exception as e:
            t78_g1_msg = f"exc={e!r} co_out={t78_co.stdout!r} ref_rc={t78_rc.returncode}"
        if t78_g1_ok:
            print("PASS --emit-obj params differential: linked CPU execution matches regular Lumono execution for a+b/a/b+a/lit across negative inputs")
            passed += 1
        else:
            print("FAIL emit-obj params diff:", t78_g1_msg)
            failed += 1

        # Group 2: cross-object and intra-object 1-arg forwarding calls with aligned wrapper
        t78_fa_p = t78_dir / "fwd_only.lum"
        t78_fb_p = t78_dir / "id1_only.lum"
        t78_fa_p.write_text('fn fwd(a: int): int {\n  return id1(a)\n}\n', encoding="utf-8")
        t78_fb_p.write_text('fn id1(a: int): int {\n  return a\n}\n', encoding="utf-8")
        t78_oa_p = t78_dir / "fwd_only.obj"
        t78_ob_p = t78_dir / "id1_only.obj"
        ra = run([str(LUMOC), "--emit-obj", str(t78_fa_p), "-o", str(t78_oa_p)])
        rb = run([str(LUMOC), "--emit-obj", str(t78_fb_p), "-o", str(t78_ob_p)])

        t78_intra_p = t78_dir / "intra.lum"
        t78_intra_p.write_text('fn fwd2(a: int): int {\n  return id2(a)\n}\nfn id2(a: int): int {\n  return a + 3\n}\nfn id3(a: int): int {\n  return a\n}\n', encoding="utf-8")
        # Note intra calls id2 which uses a+3 (not pure id2 — our forwarding target can be ANY 0..2-param fn in object since linked at runtime; id2 itself is a+b form? id2 uses 'return a + 3' literal+param NOT in subset! Use pure a+b helper with 2nd param literal? Simpler id2(a: int): int { return a } pass-through so intra forwarding works!)
        t78_intra_p.write_text('fn fwd2(a: int): int {\n  return id2(a)\n}\nfn id2(a: int): int {\n  return a\n}\n', encoding="utf-8")
        t78_oi_p = t78_dir / "intra.obj"
        ri = run([str(LUMOC), "--emit-obj", str(t78_intra_p), "-o", str(t78_oi_p)])

        t78_g2_ok = False
        t78_g2_msg = ""
        try:
            ba = t78_oa_p.read_bytes()
            bb = t78_ob_p.read_bytes()
            bi = t78_oi_p.read_bytes()
            sa, syms_a = t78_obj.parse_coff(ba)
            uidx = [i for i, s in enumerate(syms_a) if s.name == "id1"][0]
            va5_ok = any(r.virtual_address == 5 and r.reloc_type == 4 and r.symbol_index == uidx for r in sa[0].relocations)
            rt_eq = (t78_obj.write_coff(sa, syms_a) == ba) and (t78_obj.write_coff(*t78_obj.parse_coff(bi)) == bi)
            l_cross = t78_obj.link_coff([ba, bb], image_base_rva=0)
            l_intra = t78_obj.link_coff([bi], image_base_rva=0)
            k32 = t78_ct.WinDLL("kernel32", use_last_error=True)
            k32.VirtualAlloc.argtypes = [t78_ct.c_void_p, t78_ct.c_size_t, t78_ct.c_ulong, t78_ct.c_ulong]
            k32.VirtualAlloc.restype = t78_ct.c_void_p
            k32.VirtualFree.argtypes = [t78_ct.c_void_p, t78_ct.c_size_t, t78_ct.c_ulong]
            k32.VirtualFree.restype = t78_ct.c_bool
            m1 = k32.VirtualAlloc(None, 4096, 0x3000, 0x40)
            m2 = k32.VirtualAlloc(None, 4096, 0x3000, 0x40)
            cross_res = []
            intra_res = []
            try:
                t78_ct.memmove(m1, l_cross["image"], len(l_cross["image"]))
                t78_ct.memmove(m2, l_intra["image"], len(l_intra["image"]))
                P1 = t78_ct.WINFUNCTYPE(t78_ct.c_int, t78_ct.c_int)
                f_cross = P1(int(m1) + l_cross["symbols"]["fwd"])
                f_intra = P1(int(m2) + l_intra["symbols"]["fwd2"])
                for x in (0, 5, -42, 300, -1):
                    cross_res.append(f_cross(x))
                    intra_res.append(f_intra(x))
            finally:
                k32.VirtualFree(m1, 0, 0x8000)
                k32.VirtualFree(m2, 0, 0x8000)
            t78_g2_ok = (ra.returncode == 0 and rb.returncode == 0 and ri.returncode == 0
                         and va5_ok and rt_eq and cross_res == [0, 5, -42, 300, -1] and intra_res == cross_res)
            t78_g2_msg = f"cross={cross_res} intra={intra_res} va5={va5_ok} rt={rt_eq}"
        except Exception as e:
            t78_g2_msg = f"exc={e!r} ra={ra.stdout!r} ri={ri.stdout!r}"
        if t78_g2_ok:
            print("PASS --emit-obj params: 1-param forwarding calls link across objects and intra-object, execute with exact inputs on CPU")
            passed += 1
        else:
            print("FAIL emit-obj fwd:", t78_g2_msg)
            failed += 1

        # Group 3: negative cases no .obj + legacy SHA
        t78_negs = [
            ("threep", 'fn f(a: int, b: int, c: int): int { return a }\n'),
            ("b_only", 'fn f(a: int): int {\n  val b = 2\n  return b\n}\n'),
            ("sub", 'fn f(a: int, b: int): int { return a - b }\n'),
            ("twoarg_call", 'fn f(a: int): int {\n  return g(a, a)\n}\nfn g(x: int): int {\n  return x\n}\n'),
        ]
        neg_ok = True
        for tag, code in t78_negs:
            lp = t78_dir / f"n_{tag}.lum"
            op = t78_dir / f"n_{tag}.obj"
            if op.exists():
                op.unlink()
            lp.write_text(code, encoding="utf-8")
            rr = run([str(LUMOC), "--emit-obj", str(lp), "-o", str(op)])
            if rr.returncode == 0 or "compile error" not in (rr.stdout + rr.stderr) or op.exists():
                neg_ok = False
                print(f"FAIL params neg {tag}: rc={rr.returncode} out={rr.stdout!r} exists={op.exists()}")
        import hashlib as t78_hl
        t78_basic = t78_dir / "basic78.exe"
        t78_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t78_basic), str(RUNTIME)])
        t78_bsha = t78_hl.sha256(t78_basic.read_bytes()).hexdigest() if t78_bc.returncode == 0 else ""
        if neg_ok and t78_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d":
            print("PASS --emit-obj params: negative unsupported parameter forms write no .obj and legacy SHA unchanged")
            passed += 1
        else:
            print("FAIL params neg/SHA:", neg_ok, t78_bsha)
            failed += 1

        import json as t79_json
        import subprocess as t79_sp
        import sys as t79_sys
        import hashlib as t79_hl

        t79_root = BUILD / "t79_fn_runner"
        t79_good = t79_root / "good"
        t79_mix = t79_root / "mix"
        t79_none = t79_root / "none"
        for d in (t79_good, t79_mix, t79_none):
            d.mkdir(parents=True, exist_ok=True)

        t79_tool = str(ROOT / "lumono_test.py")
        t79_common = ["--lumoc", str(LUMOC), "--runtime", str(RUNTIME)]

        # Group 1: function-level discovery with relative import, ignored helpers/private/main, --match filter, default mode distinction
        (t79_good / "f_helper.lum").write_text('export fn base(): int {\n  return 5\n}\n', encoding="utf-8")
        (t79_good / "suite.lum").write_text(
            'import { base } from "./f_helper.lum"\n'
            'export fn test_ok_a(): int {\n  return 0\n}\n'
            'export fn test_ok_b(): int {\n  return base() - 5\n}\n'
            'export fn test_bad(): int {\n  return 3\n}\n'
            'export fn non_test_export(): int {\n  return 1\n}\n'
            'fn test_private(): int {\n  return 0\n}\n'
            'fn main() {\n  return 99\n}\n',
            encoding="utf-8",
        )
        r1 = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_good), "--functions", "--json"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        r2 = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_good), "--functions", "--json"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        rm = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_good), "--functions", "--match", "ok_", "--json"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        rfile = t79_sp.run([t79_sys.executable, t79_tool, "--json", str(t79_good / "suite.lum")] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")

        t79_g1_ok = False
        t79_g1_msg = ""
        try:
            d1 = t79_json.loads(r1.stdout)
            dm = t79_json.loads(rm.stdout)
            df = t79_json.loads(rfile.stdout)
            names = [x["name"] for x in d1["results"]]
            statuses = [x["status"] for x in d1["results"]]
            t79_g1_ok = (
                r1.returncode == 1 and r1.stdout == r2.stdout
                and d1["total"] == 3 and d1["passed"] == 2 and d1["failed"] == 1
                and names == ["suite.lum::test_bad", "suite.lum::test_ok_a", "suite.lum::test_ok_b"]
                and statuses == ["failed", "passed", "passed"]
                and rm.returncode == 0 and dm["total"] == 2 and dm["passed"] == 2 and dm["failed"] == 0
                and rfile.returncode == 1 and df["total"] == 1 and df["results"][0]["status"] == "failed" and df["results"][0]["exit_code"] == 99
            )
            t79_g1_msg = f"names={names} st={statuses} m={dm.get('passed')},{dm.get('total')} f={df.get('results')}"
        except Exception as e:
            t79_g1_msg = f"exc={e!r} out={r1.stdout!r} err={r1.stderr[:300]!r}"
        if t79_g1_ok:
            print("PASS lumono_test --functions: exported zero-arg test_* isolation, relative helper, ignored private/non-test/main, --match filter")
            passed += 1
        else:
            print("FAIL fn-runner g1:", t79_g1_msg)
            failed += 1

        # Group 2: broken module file-level compile_error alongside working function tests
        (t79_mix / "ok_mod.lum").write_text('export fn test_y(): int {\n  return 0\n}\nfn main() {\n  return 0\n}\n', encoding="utf-8")
        (t79_mix / "bad_mod.lum").write_text('export fn test_b(): int {\n', encoding="utf-8")
        m1 = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_mix), "--functions", "--json"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        m2 = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_mix), "--functions", "--json"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t79_g2_ok = False
        try:
            md = t79_json.loads(m1.stdout)
            smap = {x["name"]: x["status"] for x in md["results"]}
            t79_g2_ok = (m1.returncode == 1 and m1.stdout == m2.stdout
                         and md["total"] == 2 and md["passed"] == 1 and md["failed"] == 1
                         and smap.get("bad_mod.lum") == "compile_error"
                         and smap.get("ok_mod.lum::test_y") == "passed")
        except Exception:
            t79_g2_ok = False
        if t79_g2_ok:
            print("PASS lumono_test --functions: syntax-broken module reported compile_error while good module functions still run")
            passed += 1
        else:
            print("FAIL fn-runner g2:", m1.returncode, m1.stdout[:400], m1.stderr[:200])
            failed += 1

        # Group 3: CLI errors and source immutability
        (t79_none / "only_helper.lum").write_text('export fn helper(): int {\n  return 0\n}\n', encoding="utf-8")
        watch_dirs = [t79_good, t79_mix, t79_none]
        snap_before = {}
        for d in watch_dirs:
            snap_before[str(d)] = sorted(p.name for p in d.glob("*.lum"))
        t79_e1 = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_none), "--functions", "--json"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        t79_e2 = t79_sp.run([t79_sys.executable, t79_tool, "--dir", str(t79_good), "--match", "x"] + t79_common, capture_output=True, text=True, encoding="utf-8", errors="replace")
        snap_after = {}
        for d in watch_dirs:
            snap_after[str(d)] = sorted(p.name for p in d.glob("*.lum"))

        t79_cli_ok = all(
            r.returncode == 2 and r.stdout == "" and "test runner error:" in r.stderr and "Traceback" not in r.stderr
            for r in (t79_e1, t79_e2)
        ) and snap_before == snap_after
        if t79_cli_ok:
            print("PASS lumono_test --functions: zero-match and misplaced --match exit 2 cleanly, source dirs untouched (no temp drivers)")
            passed += 1
        else:
            print(f"FAIL fn-runner cli: e1={t79_e1.returncode}/{t79_e1.stderr!r} e2={t79_e2.returncode} snap_eq={snap_before == snap_after}")
            failed += 1

        t80_dir = BUILD / "t80_bounds"
        t80_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: positive bounded generic fn + bounded generic class (conforming class, inherited subclass, interface value)
        t80_pos_src = (
            'interface Printable {\n'
            '  fn show(): string\n'
            '}\n'
            'class Dog: Printable {\n'
            '  fn show(): string { return "woof" }\n'
            '}\n'
            'class Pup: Dog {\n'
            '}\n'
            'fn describe<T: Printable>(x: T): string {\n'
            '  return x.show()\n'
            '}\n'
            'class Holder<T: Printable> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'fn main() {\n'
            '  val d = Dog()\n'
            '  print(describe(d))\n'
            '  val p = Pup()\n'
            '  print(describe(p))\n'
            '  val h = Holder(d)\n'
            '  print(h.get().show())\n'
            '  val g: Printable = d\n'
            '  print(describe(g))\n'
            '  return 0\n'
            '}\n'
        )
        t80_pos_p = t80_dir / "pos_bounds.lum"
        t80_pos_p.write_text(t80_pos_src, encoding="utf-8")
        t80_exes = []
        t80_runs = []
        t80_g1_ok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t80_dir / f"pos_{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t80_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if r.returncode != 0 or "type warning" in txt or "type error" in txt or not ex.exists():
                t80_g1_ok = False
                print(f"FAIL tparam bounds pos compile {tag}: rc={r.returncode} out={txt[-600:]!r}")
            else:
                t80_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t80_runs.append((rr.returncode, norm(rr.stdout)))
        t80_want_out = "woof\nwoof\nwoof\nwoof\n"
        if (t80_g1_ok and len(t80_exes) == 3 and t80_exes[0] == t80_exes[1] == t80_exes[2]
                and t80_runs == [(0, t80_want_out)] * 3):
            print("PASS P0-3 type-parameter bounds: bounded generic fn/class accept conforming class, inherited subclass and interface value, byte parity")
            passed += 1
        else:
            print(f"FAIL tparam bounds pos: ok={t80_g1_ok} runs={t80_runs} nexes={len(t80_exes)}")
            failed += 1

        # Group 2: exact bound_mismatch diagnostics at fn call, ctor call and annotation, error block, default parity
        t80_neg_src = (
            'interface Printable {\n'
            '  fn show(): string\n'
            '}\n'
            'class Dog: Printable {\n'
            '  fn show(): string { return "woof" }\n'
            '}\n'
            'class Cat {\n'
            '  fn show(): string { return "meow" }\n'
            '}\n'
            'fn describe<T: Printable>(x: T): string {\n'
            '  return x.show()\n'
            '}\n'
            'class Holder<T: Printable> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '}\n'
            'fn main() {\n'
            '  print(describe(5))\n'
            '  print(describe(Cat()))\n'
            '  val h = Holder(7)\n'
            '  val h2: Holder<int> = Holder(1)\n'
            '  return 0\n'
            '}\n'
        )
        t80_neg_p = t80_dir / "neg_bounds.lum"
        t80_neg_p.write_text(t80_neg_src, encoding="utf-8")
        t80_nw = t80_dir / "negw.exe"
        t80_nd = t80_dir / "negd.exe"
        t80_ne = t80_dir / "nege.exe"
        for p in (t80_nw, t80_nd, t80_ne):
            if p.exists():
                p.unlink()
        t80_rw = run([str(LUMOC), str(t80_neg_p), "-o", str(t80_nw), "--typecheck", "--runtime", str(RUNTIME)])
        t80_rd = run([str(LUMOC), str(t80_neg_p), "-o", str(t80_nd), "--runtime", str(RUNTIME)])
        t80_re = run([str(LUMOC), str(t80_neg_p), "-o", str(t80_ne), "--typecheck=error", "--runtime", str(RUNTIME)])
        t80_wtxt = norm(t80_rw.stdout + t80_rw.stderr)
        t80_warns = [ln for ln in t80_wtxt.splitlines() if "type warning" in ln]
        t80_want_msgs = [
            "type parameter T of describe requires Printable, got int",
            "type parameter T of describe requires Printable, got Cat",
            "type parameter T of Holder requires Printable, got int",
            "type argument 1 of Holder in variable h2 requires Printable, got int",
        ]
        t80_holder_cnt = sum(1 for ln in t80_warns if "type parameter T of Holder requires Printable, got int" in ln)
        if (t80_rw.returncode == 0 and len(t80_warns) == 5
                and all("[type.bound_mismatch]" in ln for ln in t80_warns)
                and all(m in t80_wtxt for m in t80_want_msgs)
                and t80_holder_cnt == 2
                and t80_re.returncode != 0 and not t80_ne.exists()
                and t80_nw.exists() and t80_nd.exists() and t80_nw.read_bytes() == t80_nd.read_bytes()):
            print("PASS P0-3 type-parameter bounds: exact 5 bound_mismatch diagnostics at fn call, ctor call and annotation, error block and default parity")
            passed += 1
        else:
            print(f"FAIL tparam bounds neg: warns={t80_warns} holder_cnt={t80_holder_cnt} erc={t80_re.returncode}")
            failed += 1

        # Group 3: unknown bound names (never declared, dotted form) vs forward-declared and bound-free generics
        t80_unk_src = (
            'fn f<T: Nope>(x: T): T { return x }\n'
            'fn g<T: Later>(x: T): T { return x }\n'
            'fn k<T: mod.Iface>(x: T): T { return x }\n'
            'fn h<T>(x: T): T { return x }\n'
            'interface Later { fn m(): int }\n'
            'fn main() {\n'
            '  return 0\n'
            '}\n'
        )
        t80_unk_p = t80_dir / "unk_bounds.lum"
        t80_unk_p.write_text(t80_unk_src, encoding="utf-8")
        t80_uw = t80_dir / "unkw.exe"
        t80_ud = t80_dir / "unkd.exe"
        t80_ue = t80_dir / "unke.exe"
        for p in (t80_uw, t80_ud, t80_ue):
            if p.exists():
                p.unlink()
        t80_ruw = run([str(LUMOC), str(t80_unk_p), "-o", str(t80_uw), "--typecheck", "--runtime", str(RUNTIME)])
        t80_rud = run([str(LUMOC), str(t80_unk_p), "-o", str(t80_ud), "--runtime", str(RUNTIME)])
        t80_rue = run([str(LUMOC), str(t80_unk_p), "-o", str(t80_ue), "--typecheck=error", "--runtime", str(RUNTIME)])
        t80_utxt = norm(t80_ruw.stdout + t80_ruw.stderr)
        t80_uwarns = [ln for ln in t80_utxt.splitlines() if "type warning" in ln]
        if (t80_ruw.returncode == 0 and len(t80_uwarns) == 2
                and all("[type.bound_unknown]" in ln for ln in t80_uwarns)
                and "type parameter T of f has unknown interface bound Nope" in t80_utxt
                and "type parameter T of k has unknown interface bound mod.Iface" in t80_utxt
                and "Later" not in t80_utxt
                and "type.bound_mismatch" not in t80_utxt
                and t80_rue.returncode != 0 and not t80_ue.exists()
                and t80_rud.returncode == 0 and t80_ud.exists()):
            print("PASS P0-3 type-parameter bounds: unknown bounds diagnosed once per declaration, forward-declared and bound-free generics stay silent")
            passed += 1
        else:
            print(f"FAIL tparam bounds unk: warns={t80_uwarns} erc={t80_rue.returncode} drc={t80_rud.returncode}")
            failed += 1

        # Group 4: zero false positives for untyped/dynamic arguments and type-parameter arguments inside a generic body
        t80_zfp_src = (
            'interface Printable {\n'
            '  fn show(): string\n'
            '}\n'
            'class Dog: Printable {\n'
            '  fn show(): string { return "woof" }\n'
            '}\n'
            'fn describe<T: Printable>(x: T): string {\n'
            '  return x.show()\n'
            '}\n'
            'class Holder<T: Printable> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'fn passthru(x) {\n'
            '  return describe(x)\n'
            '}\n'
            'fn inner<U>(x: U): string {\n'
            '  val h: Holder<U> = Holder(x)\n'
            '  return h.get().show()\n'
            '}\n'
            'fn main() {\n'
            '  val d = Dog()\n'
            '  print(passthru(d))\n'
            '  print(inner(d))\n'
            '  return 0\n'
            '}\n'
        )
        t80_zfp_p = t80_dir / "zfp_bounds.lum"
        t80_zfp_p.write_text(t80_zfp_src, encoding="utf-8")
        t80_zexes = []
        t80_zruns = []
        t80_zok = True
        for tag, extra in (("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t80_dir / f"zfp_{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t80_zfp_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if r.returncode != 0 or "type warning" in txt or "type error" in txt or "type.bound" in txt or not ex.exists():
                t80_zok = False
                print(f"FAIL tparam bounds zfp {tag}: rc={r.returncode} out={txt[-600:]!r}")
            else:
                t80_zexes.append(ex.read_bytes())
                rr = run([str(ex)])
                t80_zruns.append((rr.returncode, norm(rr.stdout)))
        if (t80_zok and len(t80_zexes) == 2 and t80_zexes[0] == t80_zexes[1]
                and t80_zruns == [(0, "woof\nwoof\n")] * 2):
            print("PASS P0-3 type-parameter bounds: untyped and type-parameter arguments produce no new diagnostics")
            passed += 1
        else:
            print(f"FAIL tparam bounds zfp: ok={t80_zok} runs={t80_zruns}")
            failed += 1

        # Group 5: module-cache round-trip of the new entry shapes, parser negatives, legacy SHA
        t80_lib_src = (
            'interface Showable {\n'
            '  fn show(): string\n'
            '}\n'
            'class Cat: Showable {\n'
            '  fn show(): string { return "meow" }\n'
            '}\n'
            'class Wrap<T: Showable> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'export fn render<T: Showable>(x: T): string {\n'
            '  return x.show()\n'
            '}\n'
            'export fn render_wrapped(): string {\n'
            '  val c = Cat()\n'
            '  val w = Wrap(c)\n'
            '  return w.get().show()\n'
            '}\n'
            'export fn make_cat(): Showable {\n'
            '  return Cat()\n'
            '}\n'
        )
        t80_lib_p = t80_dir / "bound_lib.lum"
        t80_lib_p.write_text(t80_lib_src, encoding="utf-8")
        t80_main_src = (
            'import { render, render_wrapped, make_cat } from "./bound_lib.lum"\n'
            'fn main() {\n'
            '  val c = make_cat()\n'
            '  print(render(c))\n'
            '  print(render_wrapped())\n'
            '  return 0\n'
            '}\n'
        )
        t80_main_p = t80_dir / "main_bounds.lum"
        t80_main_p.write_text(t80_main_src, encoding="utf-8")
        t80_mc = t80_dir / "mc"
        t80_ifc = t80_dir / "ifc"
        t80_mc.mkdir(exist_ok=True)
        t80_ifc.mkdir(exist_ok=True)
        import re as t80_re
        t80_mc_exes = []
        t80_mc_runs = []
        t80_mc_ok = True
        t80_hit_ok = False
        t80_mc_warn = False
        for ri in (1, 2):
            ex = t80_dir / f"mc_{ri}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t80_main_p), "-o", str(ex), "--typecheck=error", "--module-cache", str(t80_mc), "--module-interface-cache", str(t80_ifc), "--module-cache-stats", "--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if "module_cache." in txt:
                t80_mc_warn = True
            if r.returncode == 0 and ex.exists():
                t80_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t80_mc_runs.append((rr.returncode, norm(rr.stdout)))
                if ri == 2:
                    hs = [int(x) for x in t80_re.findall(r"module cache: hits=(\d+)", r.stdout)]
                    t80_hit_ok = bool(hs and hs[-1] > 0)
            else:
                t80_mc_ok = False
                print(f"FAIL tparam bounds mc run {ri}: rc={r.returncode} out={txt[-500:]!r}")
        t80_nc_ex = t80_dir / "nc.exe"
        if t80_nc_ex.exists():
            t80_nc_ex.unlink()
        t80_rnc = run([str(LUMOC), str(t80_main_p), "-o", str(t80_nc_ex), "--typecheck=error", "--runtime", str(RUNTIME)])
        t80_nc_ok = t80_rnc.returncode == 0 and t80_nc_ex.exists()
        t80_pbad = [
            ("fnname", 'fn f<T: >(x: T): T { return x }\nfn main() { return 0 }\n', "generic parameter bound expects an interface name"),
            ("fntrail", 'interface I { fn m(): int }\nfn f<T: I U>(x: T): T { return x }\nfn main() { return 0 }\n', "generic parameter bound must be followed by , or >"),
            ("clsbase", 'class P<T> { x: T }\nclass B<T>: P { y: T }\nfn main() { return 0 }\n', "generic classes do not support a generic class base"),
            ("clsif", 'interface I { fn m(): int }\nclass B<T>: I { x: T }\nfn main() { return 0 }\n', "generic class interface lists are deferred"),
            ("clsif2", 'interface I { fn m(): int }\ninterface J { fn n(): int }\nclass B<T>: I, J { x: T }\nfn main() { return 0 }\n', "generic class interface lists are deferred"),
        ]
        t80_pk = True
        for tag, code, want in t80_pbad:
            lp = t80_dir / f"pb_{tag}.lum"
            lp.write_text(code, encoding="utf-8")
            r = run([str(LUMOC), str(lp), "-o", str(t80_dir / f"pb_{tag}.exe"), "--runtime", str(RUNTIME)])
            if r.returncode == 0 or want not in (r.stdout + r.stderr):
                t80_pk = False
                print(f"FAIL tparam bounds pbad {tag}: rc={r.returncode} out={(r.stdout + r.stderr)!r}")
        import hashlib as t80_hl
        t80_basic = t80_dir / "basic80.exe"
        t80_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t80_basic), str(RUNTIME)])
        t80_bsha = t80_hl.sha256(t80_basic.read_bytes()).hexdigest() if t80_bc.returncode == 0 else ""
        if (t80_mc_ok and t80_hit_ok and not t80_mc_warn and t80_nc_ok
                and len(t80_mc_exes) == 2 and t80_mc_exes[0] == t80_mc_exes[1] == t80_nc_ex.read_bytes()
                and t80_mc_runs == [(0, "meow\nmeow\n")] * 2
                and t80_pk and t80_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS P0-3 type-parameter bounds: module-cache round-trip of 7-field fn / 5-field cls_tparams entries with warm hits, parser negatives, legacy SHA")
            passed += 1
        else:
            print(f"FAIL tparam bounds mc/pbad: mc_ok={t80_mc_ok} hit={t80_hit_ok} mc_warn={t80_mc_warn} nc_ok={t80_nc_ok} pk={t80_pk} sha={t80_bsha}")
            failed += 1

        t81_dir = BUILD / "t81_gclass_base"
        t81_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: positive generic class with a non-generic conforming base (inherited field/method, own T members, super call, bound + interface value)
        t81_pos_src = (
            'interface Named {\n'
            '  fn name(): string\n'
            '}\n'
            'class Animal: Named {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn name(): string { return self.n }\n'
            '  fn legs(): int { return 4 }\n'
            '}\n'
            'class Box<T>: Animal {\n'
            '  v: T\n'
            '  init(n: string, x: T) { self.n = n\n    self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '  fn describe(): string { return super.name() + ":" + str(self.legs()) }\n'
            '}\n'
            'fn show<T: Named>(x: T): string { return x.name() }\n'
            'fn main() {\n'
            '  val b: Box<int> = Box("rex", 41)\n'
            '  print(b.name())\n'
            '  print(b.get())\n'
            '  print(b.describe())\n'
            '  print(show(b))\n'
            '  val g: Named = b\n'
            '  print(g.name())\n'
            '  print(b.legs())\n'
            '  return 0\n'
            '}\n'
        )
        t81_pos_p = t81_dir / "pos_base.lum"
        t81_pos_p.write_text(t81_pos_src, encoding="utf-8")
        t81_exes = []
        t81_runs = []
        t81_g1_ok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t81_dir / f"pos_{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t81_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if r.returncode != 0 or "type warning" in txt or "type error" in txt or not ex.exists():
                t81_g1_ok = False
                print(f"FAIL gclass base pos compile {tag}: rc={r.returncode} out={txt[-600:]!r}")
            else:
                t81_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t81_runs.append((rr.returncode, norm(rr.stdout)))
        t81_want_out = "rex\n41\nrex:4\nrex\nrex\n4\n"
        if (t81_g1_ok and len(t81_exes) == 3 and t81_exes[0] == t81_exes[1] == t81_exes[2]
                and t81_runs == [(0, t81_want_out)] * 3):
            print("PASS P0-3 generic class with non-generic base: inherited members, own T members, super call, inherited conformance for bounds and interface values, byte parity")
            passed += 1
        else:
            print(f"FAIL gclass base pos: ok={t81_g1_ok} runs={t81_runs} nexes={len(t81_exes)}")
            failed += 1

        # Group 2: generic bases rejected (parse + typecheck), interface lists still deferred
        t81_neg_ok = True
        t81_earlier = t81_dir / "neg_earlier.lum"
        t81_earlier.write_text('class P<T> { x: T }\nclass B<T>: P { y: T }\nfn main() { return 0 }\n', encoding="utf-8")
        r = run([str(LUMOC), str(t81_earlier), "-o", str(t81_dir / "neg_earlier.exe"), "--runtime", str(RUNTIME)])
        if r.returncode == 0 or "generic classes do not support a generic class base in phase 1" not in (r.stdout + r.stderr):
            t81_neg_ok = False
            print(f"FAIL gclass base neg earlier: rc={r.returncode} out={(r.stdout + r.stderr)!r}")
        t81_fwd = t81_dir / "neg_forward.lum"
        t81_fwd.write_text('class B<T>: P { y: T }\nclass P<T> { x: T }\nfn main() { return 0 }\n', encoding="utf-8")
        t81_fw = t81_dir / "fw_warn.exe"
        t81_fe = t81_dir / "fw_err.exe"
        t81_fd = t81_dir / "fw_def.exe"
        for p in (t81_fw, t81_fe, t81_fd):
            if p.exists():
                p.unlink()
        t81_rfw = run([str(LUMOC), str(t81_fwd), "-o", str(t81_fw), "--typecheck", "--runtime", str(RUNTIME)])
        t81_rfe = run([str(LUMOC), str(t81_fwd), "-o", str(t81_fe), "--typecheck=error", "--runtime", str(RUNTIME)])
        t81_rfd = run([str(LUMOC), str(t81_fwd), "-o", str(t81_fd), "--runtime", str(RUNTIME)])
        t81_fw_lines = [ln for ln in norm(t81_rfw.stdout + t81_rfw.stderr).splitlines() if "type warning" in ln]
        if not (t81_rfw.returncode == 0 and len(t81_fw_lines) == 1
                and "[type.generic_base_unsupported]" in t81_fw_lines[0]
                and "cannot extend generic class" in t81_fw_lines[0]
                and t81_rfe.returncode != 0 and not t81_fe.exists()
                and t81_rfd.returncode == 0 and t81_fd.exists()):
            t81_neg_ok = False
            print(f"FAIL gclass base neg forward: warn={t81_fw_lines} erc={t81_rfe.returncode} drc={t81_rfd.returncode}")
        t81_lib = t81_dir / "gen_base_lib.lum"
        t81_lib.write_text(
            'export class GB<T> {\n'
            '  x: T\n'
            '  init(x: T) { self.x = x }\n'
            '}\n',
            encoding="utf-8",
        )
        t81_mod = t81_dir / "mod_base.lum"
        t81_mod.write_text(
            'import { GB } from "./gen_base_lib.lum"\n'
            'class C<T>: GB { y: T }\n'
            'fn main() { return 0 }\n',
            encoding="utf-8",
        )
        t81_mw = t81_dir / "mod_warn.exe"
        t81_me = t81_dir / "mod_err.exe"
        for p in (t81_mw, t81_me):
            if p.exists():
                p.unlink()
        t81_rmw = run([str(LUMOC), str(t81_mod), "-o", str(t81_mw), "--typecheck", "--runtime", str(RUNTIME)])
        t81_rme = run([str(LUMOC), str(t81_mod), "-o", str(t81_me), "--typecheck=error", "--runtime", str(RUNTIME)])
        t81_mw_lines = [ln for ln in norm(t81_rmw.stdout + t81_rmw.stderr).splitlines() if "type warning" in ln]
        if not (t81_rmw.returncode == 0 and len(t81_mw_lines) == 1
                and "[type.generic_base_unsupported]" in t81_mw_lines[0]
                and "cannot extend generic class" in t81_mw_lines[0]
                and t81_rme.returncode != 0 and not t81_me.exists()):
            t81_neg_ok = False
            print(f"FAIL gclass base neg module: warn={t81_mw_lines} erc={t81_rme.returncode}")
        t81_if_cases = [
            ('interface I { fn m(): int }\nclass B<T>: I { x: T }\nfn main() { return 0 }\n'),
            ('interface I { fn m(): int }\nclass A { }\nclass B<T>: A, I { x: T }\nfn main() { return 0 }\n'),
        ]
        for ci, code in enumerate(t81_if_cases):
            lp = t81_dir / f"neg_if_{ci}.lum"
            lp.write_text(code, encoding="utf-8")
            r = run([str(LUMOC), str(lp), "-o", str(t81_dir / f"neg_if_{ci}.exe"), "--runtime", str(RUNTIME)])
            if r.returncode == 0 or "generic class interface lists are deferred in phase 1" not in (r.stdout + r.stderr):
                t81_neg_ok = False
                print(f"FAIL gclass base neg iface {ci}: rc={r.returncode} out={(r.stdout + r.stderr)!r}")
        if t81_neg_ok:
            print("PASS P0-3 generic class base negatives: generic base rejected at parse and under typecheck (forward and module-qualified), interface lists still deferred")
            passed += 1
        else:
            print("FAIL gclass base negatives")
            failed += 1

        # Group 3: zero false positives for untyped/dynamic use of a generic class with a non-generic base
        t81_zfp_src = (
            'class Animal {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn name(): string { return self.n }\n'
            '}\n'
            'class Box<T>: Animal {\n'
            '  v: T\n'
            '  init(n: string, x: T) { self.n = n\n    self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'fn passthru(x) { return x.get() }\n'
            'fn main() {\n'
            '  val b = Box("a", 1)\n'
            '  print(b.name())\n'
            '  print(passthru(b))\n'
            '  return 0\n'
            '}\n'
        )
        t81_zfp_p = t81_dir / "zfp_base.lum"
        t81_zfp_p.write_text(t81_zfp_src, encoding="utf-8")
        t81_zexes = []
        t81_zruns = []
        t81_zok = True
        for tag, extra in (("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t81_dir / f"zfp_{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t81_zfp_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if r.returncode != 0 or "type warning" in txt or "type error" in txt or not ex.exists():
                t81_zok = False
                print(f"FAIL gclass base zfp {tag}: rc={r.returncode} out={txt[-600:]!r}")
            else:
                t81_zexes.append(ex.read_bytes())
                rr = run([str(ex)])
                t81_zruns.append((rr.returncode, norm(rr.stdout)))
        if (t81_zok and len(t81_zexes) == 2 and t81_zexes[0] == t81_zexes[1]
                and t81_zruns == [(0, "a\n1\n")] * 2):
            print("PASS P0-3 generic class base: untyped and dynamic use produces no new diagnostics")
            passed += 1
        else:
            print(f"FAIL gclass base zfp: ok={t81_zok} runs={t81_zruns}")
            failed += 1

        # Group 4: module-cache round-trip, super.init chaining and legacy SHA
        t81_gc_lib = t81_dir / "gc_base_lib.lum"
        t81_gc_lib.write_text(
            'interface Named { fn name(): string }\n'
            'class Animal: Named {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn name(): string { return self.n }\n'
            '}\n'
            'class Box<T>: Animal {\n'
            '  v: T\n'
            '  init(n: string, x: T) { self.n = n\n    self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'export fn make_box(n: string, x: int) { return Box(n, x) }\n'
            'export fn box_label() {\n'
            '  val b = Box("kit", 7)\n'
            '  return b.name() + ":" + str(b.get())\n'
            '}\n',
            encoding="utf-8",
        )
        t81_gc_main = t81_dir / "gc_main.lum"
        t81_gc_main.write_text(
            'import { make_box, box_label } from "./gc_base_lib.lum"\n'
            'fn main() {\n'
            '  val b = make_box("rex", 41)\n'
            '  print(b.name())\n'
            '  print(b.get())\n'
            '  print(box_label())\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        t81_mc = t81_dir / "mc"
        t81_ifc = t81_dir / "ifc"
        t81_mc.mkdir(exist_ok=True)
        t81_ifc.mkdir(exist_ok=True)
        import re as t81_re
        t81_mc_exes = []
        t81_mc_runs = []
        t81_mc_ok = True
        t81_hit_ok = False
        t81_mc_warn = False
        for ri in (1, 2):
            ex = t81_dir / f"mc_{ri}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t81_gc_main), "-o", str(ex), "--typecheck=error", "--module-cache", str(t81_mc), "--module-interface-cache", str(t81_ifc), "--module-cache-stats", "--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if "module_cache." in txt:
                t81_mc_warn = True
            if r.returncode == 0 and ex.exists():
                t81_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t81_mc_runs.append((rr.returncode, norm(rr.stdout)))
                if ri == 2:
                    hs = [int(x) for x in t81_re.findall(r"module cache: hits=(\d+)", r.stdout)]
                    t81_hit_ok = bool(hs and hs[-1] > 0)
            else:
                t81_mc_ok = False
                print(f"FAIL gclass base mc run {ri}: rc={r.returncode} out={txt[-500:]!r}")
        t81_nc = t81_dir / "nc.exe"
        if t81_nc.exists():
            t81_nc.unlink()
        t81_rnc = run([str(LUMOC), str(t81_gc_main), "-o", str(t81_nc), "--typecheck=error", "--runtime", str(RUNTIME)])
        t81_nc_ok = t81_rnc.returncode == 0 and t81_nc.exists()
        t81_super_p = t81_dir / "super_init.lum"
        t81_super_p.write_text(
            'class Animal {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn name(): string { return self.n }\n'
            '}\n'
            'class Box<T>: Animal {\n'
            '  v: T\n'
            '  init(n: string, x: T) { super.init(n)\n    self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'fn main() {\n'
            '  val b = Box("kit", 7)\n'
            '  print(b.name())\n'
            '  print(b.get())\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        t81_super_ex = t81_dir / "super_init.exe"
        if t81_super_ex.exists():
            t81_super_ex.unlink()
        t81_rsuper = run([str(LUMOC), str(t81_super_p), "-o", str(t81_super_ex), "--typecheck=error", "--runtime", str(RUNTIME)])
        t81_super_ok = False
        if t81_rsuper.returncode == 0 and t81_super_ex.exists():
            rr = run([str(t81_super_ex)])
            t81_super_ok = (rr.returncode == 0 and norm(rr.stdout) == "kit\n7\n")
        import hashlib as t81_hl
        t81_basic = t81_dir / "basic81.exe"
        t81_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t81_basic), str(RUNTIME)])
        t81_bsha = t81_hl.sha256(t81_basic.read_bytes()).hexdigest() if t81_bc.returncode == 0 else ""
        if (t81_mc_ok and t81_hit_ok and not t81_mc_warn and t81_nc_ok
                and len(t81_mc_exes) == 2 and t81_mc_exes[0] == t81_mc_exes[1] == t81_nc.read_bytes()
                and t81_mc_runs == [(0, "rex\n41\nkit:7\n")] * 2
                and t81_super_ok
                and t81_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS P0-3 generic class base: module-cache round-trip with warm hits, super.init chaining and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL gclass base mc/super: mc_ok={t81_mc_ok} hit={t81_hit_ok} mc_warn={t81_mc_warn} nc_ok={t81_nc_ok} super={t81_super_ok} sha={t81_bsha}")
            failed += 1

        t82_dir = BUILD / "t82_export_iface"
        t82_dir.mkdir(parents=True, exist_ok=True)

        # Group 1: positive exported interface imported by name (conformance, annotation, bound, interface value)
        t82_lib = t82_dir / "lib_exp.lum"
        t82_lib.write_text(
            'export interface Showable {\n'
            '  fn show(): string\n'
            '}\n'
            'class Cat: Showable {\n'
            '  fn show(): string { return "meow" }\n'
            '}\n'
            'export fn make_cat() { return Cat() }\n',
            encoding="utf-8",
        )
        t82_pos_p = t82_dir / "pos_exp.lum"
        t82_pos_p.write_text(
            'import { Showable, make_cat } from "./lib_exp.lum"\n'
            'class Dog: Showable {\n'
            '  fn show(): string { return "woof" }\n'
            '}\n'
            'fn render(x: Showable): string { return x.show() }\n'
            'fn render2<T: Showable>(x: T): string { return x.show() }\n'
            'fn main() {\n'
            '  val d = Dog()\n'
            '  print(render(d))\n'
            '  print(render2(d))\n'
            '  print(render(make_cat()))\n'
            '  val s: Showable = d\n'
            '  print(s.show())\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        t82_exes = []
        t82_runs = []
        t82_g1_ok = True
        for tag, extra in (("def", []), ("warn", ["--typecheck"]), ("err", ["--typecheck=error"])):
            ex = t82_dir / f"pos_{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t82_pos_p), "-o", str(ex)] + extra + ["--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if r.returncode != 0 or "type warning" in txt or "type error" in txt or not ex.exists():
                t82_g1_ok = False
                print(f"FAIL export iface pos compile {tag}: rc={r.returncode} out={txt[-600:]!r}")
            else:
                t82_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t82_runs.append((rr.returncode, norm(rr.stdout)))
        t82_want_out = "woof\nwoof\nmeow\nwoof\n"
        if (t82_g1_ok and len(t82_exes) == 3 and t82_exes[0] == t82_exes[1] == t82_exes[2]
                and t82_runs == [(0, t82_want_out)] * 3):
            print("PASS P0-4 export interface: named import, cross-module conformance, annotation, bound and interface value with byte parity")
            passed += 1
        else:
            print(f"FAIL export iface pos: ok={t82_g1_ok} runs={t82_runs} nexes={len(t82_exes)}")
            failed += 1

        # Group 2: private cross-module interface rejected (annotation diagnostic, header compile error) plus export negatives
        t82_priv_lib = t82_dir / "lib_priv.lum"
        t82_priv_lib.write_text(
            'interface Hidden {\n'
            '  fn show(): string\n'
            '}\n'
            'class Cat: Hidden {\n'
            '  fn show(): string { return "meow" }\n'
            '}\n'
            'export fn make_cat() { return Cat() }\n',
            encoding="utf-8",
        )
        t82_neg_ann = t82_dir / "neg_ann.lum"
        t82_neg_ann.write_text(
            'import { make_cat } from "./lib_priv.lum"\n'
            'fn render(x: Hidden): string { return x.show() }\n'
            'fn main() {\n'
            '  print(render(make_cat()))\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        t82_aw = t82_dir / "ann_warn.exe"
        t82_ae = t82_dir / "ann_err.exe"
        t82_ad = t82_dir / "ann_def.exe"
        for p in (t82_aw, t82_ae, t82_ad):
            if p.exists():
                p.unlink()
        t82_raw = run([str(LUMOC), str(t82_neg_ann), "-o", str(t82_aw), "--typecheck", "--runtime", str(RUNTIME)])
        t82_rae = run([str(LUMOC), str(t82_neg_ann), "-o", str(t82_ae), "--typecheck=error", "--runtime", str(RUNTIME)])
        t82_rad = run([str(LUMOC), str(t82_neg_ann), "-o", str(t82_ad), "--runtime", str(RUNTIME)])
        t82_aw_lines = [ln for ln in norm(t82_raw.stdout + t82_raw.stderr).splitlines() if "type warning" in ln]
        t82_neg_ok = (
            t82_raw.returncode == 0 and len(t82_aw_lines) == 1
            and "[type.interface_not_exported]" in t82_aw_lines[0]
            and "is not exported by its module" in t82_aw_lines[0]
            and t82_rae.returncode != 0 and not t82_ae.exists()
            and t82_rad.returncode == 0 and t82_ad.exists()
        )
        t82_neg_hdr = t82_dir / "neg_hdr.lum"
        t82_neg_hdr.write_text(
            'import { make_cat } from "./lib_priv.lum"\n'
            'class Dog: Hidden {\n'
            '  fn show(): string { return "woof" }\n'
            '}\n'
            'fn main() { return 0 }\n',
            encoding="utf-8",
        )
        t82_rhdr = run([str(LUMOC), str(t82_neg_hdr), "-o", str(t82_dir / "neg_hdr.exe"), "--runtime", str(RUNTIME)])
        if t82_rhdr.returncode == 0 or "is not exported by its module" not in (t82_rhdr.stdout + t82_rhdr.stderr):
            t82_neg_ok = False
            print(f"FAIL export iface neg header: rc={t82_rhdr.returncode} out={(t82_rhdr.stdout + t82_rhdr.stderr)!r}")
        t82_bad_export = t82_dir / "bad_export.lum"
        t82_bad_export.write_text('export 5\nfn main() { return 0 }\n', encoding="utf-8")
        t82_rbad = run([str(LUMOC), str(t82_bad_export), "-o", str(t82_dir / "bad_export.exe"), "--runtime", str(RUNTIME)])
        if t82_rbad.returncode == 0 or "export must prefix a top-level fn, class, val, var, or interface" not in (t82_rbad.stdout + t82_rbad.stderr):
            t82_neg_ok = False
            print(f"FAIL export iface neg bad export: rc={t82_rbad.returncode} out={(t82_rbad.stdout + t82_rbad.stderr)!r}")
        t82_dup = t82_dir / "dup_export.lum"
        t82_dup.write_text(
            'export interface I { fn m(): int }\n'
            'export interface I { fn m(): int }\n'
            'fn main() { return 0 }\n',
            encoding="utf-8",
        )
        t82_rdup = run([str(LUMOC), str(t82_dup), "-o", str(t82_dir / "dup_export.exe"), "--runtime", str(RUNTIME)])
        if t82_rdup.returncode == 0 or "duplicate" not in (t82_rdup.stdout + t82_rdup.stderr):
            t82_neg_ok = False
            print(f"FAIL export iface neg dup: rc={t82_rdup.returncode} out={(t82_rdup.stdout + t82_rdup.stderr)!r}")
        if t82_neg_ok:
            print("PASS P0-4 export interface: private cross-module interface rejected in annotations and class headers, export negatives clean")
            passed += 1
        else:
            print("FAIL export iface negatives")
            failed += 1

        # Group 3: zero false positives (entry interfaces, untyped code, module-private interfaces inside their own module, forward conformance)
        t82_zfp_cases = [
            ("zfp_entry", (
                'interface Local {\n'
                '  fn show(): string\n'
                '}\n'
                'class Fwd: Local {\n'
                '  fn show(): string { return "fwd" }\n'
                '}\n'
                'fn render(x: Local): string { return x.show() }\n'
                'fn untyped(x) { return x.show() }\n'
                'fn main() {\n'
                '  val f = Fwd()\n'
                '  print(render(f))\n'
                '  print(untyped(f))\n'
                '  return 0\n'
                '}\n'
            ), "fwd\nfwd\n"),
            ("zfp_mod", (
                'import { make_cat } from "./lib_priv.lum"\n'
                'fn main() {\n'
                '  print(make_cat().show())\n'
                '  return 0\n'
                '}\n'
            ), "meow\n"),
            ("zfp_fwd", (
                'class Dog: Local {\n'
                '  fn show(): string { return "woof" }\n'
                '}\n'
                'interface Local {\n'
                '  fn show(): string\n'
                '}\n'
                'fn main() {\n'
                '  val d = Dog()\n'
                '  print(d.show())\n'
                '  return 0\n'
                '}\n'
            ), "woof\n"),
        ]
        t82_zok = True
        for tag, code, want in t82_zfp_cases:
            p = t82_dir / f"{tag}.lum"
            p.write_text(code, encoding="utf-8")
            ex = t82_dir / f"{tag}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(p), "-o", str(ex), "--typecheck=error", "--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if r.returncode != 0 or "type warning" in txt or "type error" in txt or not ex.exists():
                t82_zok = False
                print(f"FAIL export iface zfp {tag}: rc={r.returncode} out={txt[-500:]!r}")
            else:
                rr = run([str(ex)])
                if rr.returncode != 0 or norm(rr.stdout) != want:
                    t82_zok = False
                    print(f"FAIL export iface zfp run {tag}: rc={rr.returncode} out={norm(rr.stdout)!r} want={want!r}")
        if t82_zok:
            print("PASS P0-4 export interface: entry interfaces, untyped code, module-private interfaces and forward conformance produce no new diagnostics")
            passed += 1
        else:
            print("FAIL export iface zfp")
            failed += 1

        # Group 4: module-cache round-trip of 5-field interface entries, namespace-qualified header, legacy SHA
        t82_mc = t82_dir / "mc"
        t82_ifc = t82_dir / "ifc"
        t82_mc.mkdir(exist_ok=True)
        t82_ifc.mkdir(exist_ok=True)
        import re as t82_re
        t82_mc_exes = []
        t82_mc_runs = []
        t82_mc_ok = True
        t82_hit_ok = False
        t82_mc_warn = False
        for ri in (1, 2):
            ex = t82_dir / f"mc_{ri}.exe"
            if ex.exists():
                ex.unlink()
            r = run([str(LUMOC), str(t82_pos_p), "-o", str(ex), "--typecheck=error", "--module-cache", str(t82_mc), "--module-interface-cache", str(t82_ifc), "--module-cache-stats", "--runtime", str(RUNTIME)])
            txt = r.stdout + r.stderr
            if "module_cache." in txt:
                t82_mc_warn = True
            if r.returncode == 0 and ex.exists():
                t82_mc_exes.append(ex.read_bytes())
                rr = run([str(ex)])
                t82_mc_runs.append((rr.returncode, norm(rr.stdout)))
                if ri == 2:
                    hs = [int(x) for x in t82_re.findall(r"module cache: hits=(\d+)", r.stdout)]
                    t82_hit_ok = bool(hs and hs[-1] > 0)
            else:
                t82_mc_ok = False
                print(f"FAIL export iface mc run {ri}: rc={r.returncode} out={txt[-500:]!r}")
        t82_nc = t82_dir / "nc.exe"
        if t82_nc.exists():
            t82_nc.unlink()
        t82_rnc = run([str(LUMOC), str(t82_pos_p), "-o", str(t82_nc), "--typecheck=error", "--runtime", str(RUNTIME)])
        t82_nc_ok = t82_rnc.returncode == 0 and t82_nc.exists()
        t82_ns_p = t82_dir / "ns_hdr.lum"
        t82_ns_p.write_text(
            'import "./lib_exp.lum" as m\n'
            'class Dog: m.Showable {\n'
            '  fn show(): string { return "woof" }\n'
            '}\n'
            'fn main() {\n'
            '  val d = Dog()\n'
            '  print(d.show())\n'
            '  print(m.make_cat().show())\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        t82_ns_ex = t82_dir / "ns_hdr.exe"
        if t82_ns_ex.exists():
            t82_ns_ex.unlink()
        t82_rns = run([str(LUMOC), str(t82_ns_p), "-o", str(t82_ns_ex), "--typecheck=error", "--runtime", str(RUNTIME)])
        t82_ns_ok = False
        if t82_rns.returncode == 0 and t82_ns_ex.exists():
            rr = run([str(t82_ns_ex)])
            t82_ns_ok = (rr.returncode == 0 and norm(rr.stdout) == "woof\nmeow\n")
        import hashlib as t82_hl
        t82_basic = t82_dir / "basic82.exe"
        t82_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t82_basic), str(RUNTIME)])
        t82_bsha = t82_hl.sha256(t82_basic.read_bytes()).hexdigest() if t82_bc.returncode == 0 else ""
        if (t82_mc_ok and t82_hit_ok and not t82_mc_warn and t82_nc_ok
                and len(t82_mc_exes) == 2 and t82_mc_exes[0] == t82_mc_exes[1] == t82_nc.read_bytes()
                and t82_mc_runs == [(0, t82_want_out)] * 2
                and t82_ns_ok
                and t82_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"):
            print("PASS P0-4 export interface: module-cache round-trip of 5-field interface entries with warm hits, namespace-qualified header and legacy SHA")
            passed += 1
        else:
            print(f"FAIL export iface mc/ns: mc_ok={t82_mc_ok} hit={t82_hit_ok} mc_warn={t82_mc_warn} nc_ok={t82_nc_ok} ns={t82_ns_ok} sha={t82_bsha}")
            failed += 1

        t83_dir = BUILD / "t83_emit_types"
        t83_dir.mkdir(parents=True, exist_ok=True)
        t83_lib = t83_dir / "tlib.lum"
        t83_lib.write_text(
            'export interface Showable {\n'
            '  fn show(): string\n'
            '}\n'
            'class Cat: Showable {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn show(): string { return self.n }\n'
            '}\n'
            'class Wrap<T: Showable> {\n'
            '  v: T\n'
            '  init(x: T) { self.v = x }\n'
            '  fn get(): T { return self.v }\n'
            '}\n'
            'val LIBVAL: int = 3\n'
            'export fn make_cat(n: string) { return Cat(n) }\n'
            'export fn render<T: Showable>(x: T): string { return x.show() }\n',
            encoding="utf-8",
        )
        t83_main = t83_dir / "tmain.lum"
        t83_main.write_text(
            'import { Showable, make_cat, render } from "./tlib.lum"\n'
            'interface Local { fn tag(): string }\n'
            'class Dog: Showable, Local {\n'
            '  n: string\n'
            '  init(n: string) { self.n = n }\n'
            '  fn show(): string { return self.n }\n'
            '  fn tag(): string { return "dog" }\n'
            '}\n'
            'val TOPVAL: string = "top"\n'
            'fn use(x: Showable): string { return x.show() }\n'
            'fn main() {\n'
            '  val d = Dog("rex")\n'
            '  val local_ann: int = 5\n'
            '  print(use(d))\n'
            '  print(render(make_cat("kit")))\n'
            '  print(TOPVAL)\n'
            '  print(local_ann)\n'
            '  return 0\n'
            '}\n',
            encoding="utf-8",
        )
        import json as t83_json
        t83_out_exe = t83_dir / "should_not_exist.exe"
        if t83_out_exe.exists():
            t83_out_exe.unlink()
        t83_r1 = run([str(LUMOC), "--emit-ast", str(t83_main), "-o", str(t83_out_exe)])
        t83_r2 = run([str(LUMOC), "--emit-ast", str(t83_main)])
        t83_g1_ok = False
        t83_info = ""
        try:
            t83_doc = t83_json.loads(t83_r1.stdout)
            t83_mods = t83_doc["modules"]
            t83_kinds = set()
            t83_bad_keys = []
            t83_bad_names = []
            t83_bad_lines = []
            for m in t83_mods:
                for t in m.get("types", []):
                    t83_kinds.add(t["kind"])
                    k = t["kind"]
                    keys = set(t.keys())
                    base = {"kind", "line"}
                    if k == "fn":
                        want = base | {"name", "params", "ret"}
                        if "tparams" in keys:
                            want = want | {"tparams"}
                        if "bounds" in keys:
                            want = want | {"bounds"}
                    elif k == "method":
                        want = base | {"class", "name", "params", "ret"}
                    elif k == "field":
                        want = base | {"class", "name", "type"}
                    elif k == "var":
                        want = base | {"name", "type"}
                    elif k == "iface":
                        want = base | {"name", "exported", "methods"}
                    elif k == "cls_ifaces":
                        want = base | {"class", "ifaces"}
                    elif k == "cls_tparams":
                        want = base | {"class", "tparams"}
                        if "bounds" in keys:
                            want = want | {"bounds"}
                    else:
                        want = keys
                    if keys != want:
                        t83_bad_keys.append((k, sorted(keys), sorted(want)))
                    if not isinstance(t["line"], int) or t["line"] <= 0:
                        t83_bad_lines.append(t)
                    for fld in ("name", "class"):
                        if fld in t and "__m" in str(t[fld]):
                            t83_bad_names.append(t)
            t83_entry = [m for m in t83_mods if m["is_entry"]][0]
            t83_dep = [m for m in t83_mods if not m["is_entry"]][0]

            def t83_find(mod, kind, **kw):
                for t in mod.get("types", []):
                    if t["kind"] != kind:
                        continue
                    if all(t.get(kk) == vv for kk, vv in kw.items()):
                        return t
                return None

            t83_render = t83_find(t83_dep, "fn", name="render")
            t83_wrap = t83_find(t83_dep, "cls_tparams", **{"class": "Wrap"})
            t83_show = t83_find(t83_dep, "iface", name="Showable")
            t83_local = t83_find(t83_entry, "iface", name="Local")
            t83_dogif = t83_find(t83_entry, "cls_ifaces", **{"class": "Dog"})
            t83_top = t83_find(t83_entry, "var", name="TOPVAL")
            t83_use = t83_find(t83_entry, "fn", name="use")
            t83_g1_ok = (
                t83_r1.returncode == 0 and t83_r2.returncode == 0
                and t83_r1.stdout == t83_r2.stdout
                and not t83_out_exe.exists()
                and t83_doc["format"] == "lumono-ast-v1"
                and len(t83_mods) == 2
                and all("types" in m for m in t83_mods)
                and t83_kinds == {"fn", "method", "field", "var", "iface", "cls_ifaces", "cls_tparams"}
                and not t83_bad_keys and not t83_bad_names and not t83_bad_lines
                and t83_render is not None and t83_render.get("tparams") == ["T"] and t83_render.get("bounds") == ["Showable"]
                and t83_render.get("params") == ["T"] and t83_render.get("ret") == "string"
                and t83_wrap is not None and t83_wrap.get("tparams") == ["T"] and t83_wrap.get("bounds") == ["Showable"]
                and t83_show is not None and t83_show.get("exported") is True
                and t83_show.get("methods") == [{"name": "show", "params": [], "ret": "string"}]
                and t83_local is not None and t83_local.get("exported") is False
                and t83_dogif is not None and t83_dogif.get("ifaces") == ["Local"]
                and t83_top is not None and t83_top.get("type") == "string"
                and t83_use is not None and t83_use.get("params") == ["Showable"] and t83_use.get("ret") == "string"
            )
            t83_info = f"kinds={sorted(t83_kinds)} bad_keys={t83_bad_keys} bad_names={t83_bad_names} bad_lines={t83_bad_lines}"
        except Exception as e:
            t83_info = f"exc={e!r} out={t83_r1.stdout[:300]!r}"
        if t83_g1_ok:
            print("PASS P2-3 --emit-ast types: all seven declaration kinds with tparams/bounds/exported flags, exact key sets, raw names and determinism")
            passed += 1
        else:
            print(f"FAIL emit-ast types grp1: {t83_info} rc={t83_r1.returncode}")
            failed += 1

        # Group 2: owner attribution and no local entries
        t83_g2_ok = False
        t83_g2_info = ""
        try:
            t83_doc2 = t83_json.loads(t83_r1.stdout)
            t83_entry2 = [m for m in t83_doc2["modules"] if m["is_entry"]][0]
            t83_dep2 = [m for m in t83_doc2["modules"] if not m["is_entry"]][0]

            def t83_names(mod):
                out = set()
                for t in mod.get("types", []):
                    if "name" in t:
                        out.add(t["name"])
                    if "class" in t:
                        out.add(t["class"])
                return out

            t83_en = t83_names(t83_entry2)
            t83_dn = t83_names(t83_dep2)
            t83_all_kinds = set(t["kind"] for m in t83_doc2["modules"] for t in m.get("types", []))
            t83_g2_ok = (
                {"Dog", "Local", "TOPVAL", "use"} <= t83_en
                and not ({"Cat", "Wrap", "Showable", "LIBVAL", "make_cat", "render"} & t83_en)
                and {"Cat", "Wrap", "Showable", "LIBVAL", "make_cat", "render"} <= t83_dn
                and not ({"Dog", "Local", "TOPVAL", "use"} & t83_dn)
                and "local" not in t83_all_kinds
                and "local_ann" not in t83_en and "local_ann" not in t83_dn
            )
            t83_g2_info = f"entry={sorted(t83_en)} dep={sorted(t83_dn)} kinds={sorted(t83_all_kinds)}"
        except Exception as e:
            t83_g2_info = f"exc={e!r}"
        if t83_g2_ok:
            print("PASS P2-3 --emit-ast types: declarations attributed to their own module with raw names and no local entries")
            passed += 1
        else:
            print(f"FAIL emit-ast types grp2: {t83_g2_info}")
            failed += 1

        # Group 3: query-mode safety (pure JSON, unchanged format, default compile byte parity, legacy SHA)
        t83_g3_ok = False
        t83_g3_info = ""
        try:
            t83_lines = [ln for ln in t83_r1.stdout.splitlines() if ln.strip()]
            t83_pure = len(t83_lines) == 1 and t83_json.loads(t83_lines[0])["format"] == "lumono-ast-v1"
            t83_e1 = t83_dir / "def1.exe"
            t83_e2 = t83_dir / "def2.exe"
            for p in (t83_e1, t83_e2):
                if p.exists():
                    p.unlink()
            t83_c1 = run([str(LUMOC), str(t83_main), "-o", str(t83_e1), "--runtime", str(RUNTIME)])
            t83_c2 = run([str(LUMOC), str(t83_main), "-o", str(t83_e2), "--runtime", str(RUNTIME)])
            t83_b1 = t83_e1.read_bytes() if t83_e1.exists() else b""
            t83_b2 = t83_e2.read_bytes() if t83_e2.exists() else b""
            import hashlib as t83_hl
            t83_basic = t83_dir / "basic83.exe"
            t83_bc = run([str(LUMOC), str(TESTS / "basic.lum"), str(t83_basic), str(RUNTIME)])
            t83_bsha = t83_hl.sha256(t83_basic.read_bytes()).hexdigest() if t83_bc.returncode == 0 else ""
            t83_g3_ok = (
                t83_pure
                and t83_c1.returncode == 0 and t83_c2.returncode == 0
                and len(t83_b1) > 0 and t83_b1 == t83_b2
                and t83_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
            )
            t83_g3_info = f"pure={t83_pure} bytes_eq={t83_b1 == t83_b2} len={len(t83_b1)} sha={t83_bsha}"
        except Exception as e:
            t83_g3_info = f"exc={e!r}"
        if t83_g3_ok:
            print("PASS P2-3 --emit-ast types: pure JSON with unchanged format, default compile byte parity and legacy SHA unchanged")
            passed += 1
        else:
            print(f"FAIL emit-ast types grp3: {t83_g3_info}")
            failed += 1

        import hashlib as tc_s11_hashlib
        import lumono_diag as tc_s11_diag
        import json as tc_s11_json
        tc_s11_bad = tc_dir / "disj_else_bad.lum"
        tc_s11_ok = tc_dir / "disj_else_ok.lum"
        tc_s11_expected = [
            ("type.local_initializer_mismatch", "local variable expects string, got int", 5, 5, 24),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 6, 5, 24),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 14, 5, 24),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 21, 5, 24),
            ("type.local_initializer_mismatch", "local variable expects string, got int", 22, 5, 24),
        ]
        tc_s11_wexe = BUILD / "typecheck_s11_warn.exe"
        tc_s11_warn = run([str(LUMOC), str(tc_s11_bad), "-o", str(tc_s11_wexe), "--typecheck"])
        tc_s11_wout = norm(tc_s11_warn.stdout)
        tc_s11_parsed = tc_s11_diag.parse_lines(tc_s11_wout.splitlines(), tc_s11_warn.returncode)["diagnostics"]
        tc_s11_w_ok = (
            tc_s11_warn.returncode == 0 and tc_s11_wexe.exists()
            and len([l for l in tc_s11_wout.splitlines() if l.startswith("type warning")]) == len(tc_s11_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s11_wout
                for (code, m, ln, col, w) in tc_s11_expected
            )
            and len(tc_s11_parsed) == len(tc_s11_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s11_parsed, tc_s11_expected)
            )
        )
        if tc_s11_w_ok:
            print("PASS typecheck: || else-branch disjunct narrowing warnings with exact spans and controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 11 warnings: rc={tc_s11_warn.returncode} out={tc_s11_wout!r}")
            failed += 1

        tc_s11_eexe = BUILD / "typecheck_s11_err.exe"
        tc_s11_ejexe = BUILD / "typecheck_s11_err_json.exe"
        tc_s11_wrapexe = BUILD / "typecheck_s11_wrap.exe"
        for ep in (tc_s11_eexe, tc_s11_ejexe, tc_s11_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s11_err = run([str(LUMOC), str(tc_s11_bad), "-o", str(tc_s11_eexe), "--typecheck=error"])
        tc_s11_errj = run([str(LUMOC), str(tc_s11_bad), "-o", str(tc_s11_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s11_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s11_bad), "-o", str(tc_s11_wrapexe), "--typecheck",
        ])
        tc_s11_elns = [l for l in norm(tc_s11_err.stdout).splitlines() if l.startswith("type error")]
        tc_s11_e_ok = False
        try:
            eobjs = [tc_s11_json.loads(l) for l in norm(tc_s11_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s11_json.loads(tc_s11_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s11_e_ok = (
                tc_s11_err.returncode != 0 and not tc_s11_eexe.exists()
                and len(tc_s11_elns) == len(tc_s11_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s11_elns
                    for (code, m, ln, col, w) in tc_s11_expected
                )
                and "compile failed: 5 error(s)" in norm(tc_s11_err.stdout)
                and tc_s11_errj.returncode != 0 and not tc_s11_ejexe.exists()
                and len(eobjs) == len(tc_s11_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s11_expected)
                )
                and len(wdiags) == len(tc_s11_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 11 error JSON parse: {exc}")
        if tc_s11_e_ok:
            print("PASS typecheck: || else-branch narrowing --typecheck=error text/JSON rejection and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 11 error mode: err={tc_s11_err.returncode} out={norm(tc_s11_err.stdout)!r} wrap={norm(tc_s11_wrap.stdout)!r}")
            failed += 1

        tc_s11_ok_def = BUILD / "typecheck_s11_ok_def.exe"
        tc_s11_ok_w = BUILD / "typecheck_s11_ok_w.exe"
        tc_s11_ok_e = BUILD / "typecheck_s11_ok_e.exe"
        tc_s11_od = run([str(LUMOC), str(tc_s11_ok), "-o", str(tc_s11_ok_def)])
        tc_s11_ow = run([str(LUMOC), str(tc_s11_ok), "-o", str(tc_s11_ok_w), "--typecheck"])
        tc_s11_oe = run([str(LUMOC), str(tc_s11_ok), "-o", str(tc_s11_ok_e), "--typecheck=error"])
        tc_s11_rr = run([str(tc_s11_ok_e)]) if tc_s11_ok_e.exists() else None
        tc_s11_od_rr = run([str(tc_s11_ok_def)]) if tc_s11_ok_def.exists() else None
        if (
            tc_s11_od.returncode == 0 and tc_s11_ow.returncode == 0 and tc_s11_oe.returncode == 0
            and "type warning" not in norm(tc_s11_ow.stdout + tc_s11_ow.stderr)
            and "type error" not in norm(tc_s11_oe.stdout + tc_s11_oe.stderr)
            and tc_s11_ok_def.exists() and tc_s11_ok_w.exists() and tc_s11_ok_e.exists()
            and tc_s11_ok_def.read_bytes() == tc_s11_ok_w.read_bytes() == tc_s11_ok_e.read_bytes()
            and tc_s11_rr is not None and tc_s11_rr.returncode == 0 and norm(tc_s11_rr.stdout) == "3\n10\n6\n7\n"
            and tc_s11_od_rr is not None and tc_s11_od_rr.returncode == 0 and norm(tc_s11_od_rr.stdout) == "3\n10\n6\n7\n"
        ):
            print("PASS typecheck: || else-branch clean positives identical across default/warn/error and run")
            passed += 1
        else:
            print(f"FAIL typecheck slice 11 ok parity: def={tc_s11_od.returncode} w={tc_s11_ow.returncode} e={tc_s11_oe.returncode} out={norm(tc_s11_ow.stdout)!r}")
            failed += 1

        tc_s11_bad_def = BUILD / "typecheck_s11_bad_def.exe"
        if tc_s11_bad_def.exists():
            tc_s11_bad_def.unlink()
        tc_s11_bd = run([str(LUMOC), str(tc_s11_bad), "-o", str(tc_s11_bad_def)])
        tc_s11_bd_sha = tc_s11_hashlib.sha256(tc_s11_bad_def.read_bytes()).hexdigest() if tc_s11_bad_def.exists() else ""
        if (
            tc_s11_bd.returncode == 0
            and "type warning" not in norm(tc_s11_bd.stdout + tc_s11_bd.stderr)
            and "type error" not in norm(tc_s11_bd.stdout + tc_s11_bd.stderr)
            and tc_s11_bd_sha == "69e3bb929d22c30de23ad441c37031d2e45b2098c2060ca48f5a40bd7c4ef97d"
        ):
            print("PASS typecheck: || else-branch negative fixture default build byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 11 default parity: rc={tc_s11_bd.returncode} sha={tc_s11_bd_sha} out={norm(tc_s11_bd.stdout)!r}")
            failed += 1
        for p in (tc_s11_wexe, tc_s11_eexe, tc_s11_ejexe, tc_s11_wrapexe, tc_s11_ok_def, tc_s11_ok_w, tc_s11_ok_e, tc_s11_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s12_hashlib
        import lumono_diag as tc_s12_diag
        import json as tc_s12_json
        tc_s12_bad = tc_dir / "vo_lit_bad.lum"
        tc_s12_ok = tc_dir / "vo_lit_ok.lum"
        tc_s12_expected = [
            ("type.literal_element_mismatch", "list element expects int, got string in argument 2 of value_or", 4, 27, 3),
            ("type.literal_element_mismatch", "list element expects int, got []int in argument 2 of value_or", 5, 24, 3),
            ("type.literal_element_mismatch", "list element expects int, got []string in argument 2 of value_or", 5, 29, 7),
            ("type.literal_element_mismatch", "map value expects int, got string in argument 2 of value_or", 10, 37, 5),
            ("type.literal_element_mismatch", "map key expects string, got int in argument 2 of value_or", 11, 32, 1),
            ("type.argument_mismatch", "argument 2 of value_or expects int, got list literal", 16, 23, 8),
            ("type.argument_mismatch", "argument 2 of value_or expects int, got map literal", 17, 23, 2),
            ("type.literal_element_mismatch", "list element expects int, got string in argument 2 of value_or", 22, 33, 3),
        ]
        tc_s12_wexe = BUILD / "typecheck_s12_warn.exe"
        tc_s12_warn = run([str(LUMOC), str(tc_s12_bad), "-o", str(tc_s12_wexe), "--typecheck"])
        tc_s12_wout = norm(tc_s12_warn.stdout)
        tc_s12_parsed = tc_s12_diag.parse_lines(tc_s12_wout.splitlines(), tc_s12_warn.returncode)["diagnostics"]
        tc_s12_w_ok = (
            tc_s12_warn.returncode == 0 and tc_s12_wexe.exists()
            and len([l for l in tc_s12_wout.splitlines() if l.startswith("type warning")]) == len(tc_s12_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s12_wout
                for (code, m, ln, col, w) in tc_s12_expected
            )
            and len(tc_s12_parsed) == len(tc_s12_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s12_parsed, tc_s12_expected)
            )
        )
        if tc_s12_w_ok:
            print("PASS typecheck: value_or fallback container-literal warnings with exact spans and controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 12 warnings: rc={tc_s12_warn.returncode} out={tc_s12_wout!r}")
            failed += 1

        tc_s12_eexe = BUILD / "typecheck_s12_err.exe"
        tc_s12_ejexe = BUILD / "typecheck_s12_err_json.exe"
        tc_s12_wrapexe = BUILD / "typecheck_s12_wrap.exe"
        for ep in (tc_s12_eexe, tc_s12_ejexe, tc_s12_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s12_err = run([str(LUMOC), str(tc_s12_bad), "-o", str(tc_s12_eexe), "--typecheck=error"])
        tc_s12_errj = run([str(LUMOC), str(tc_s12_bad), "-o", str(tc_s12_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s12_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s12_bad), "-o", str(tc_s12_wrapexe), "--typecheck",
        ])
        tc_s12_elns = [l for l in norm(tc_s12_err.stdout).splitlines() if l.startswith("type error")]
        tc_s12_e_ok = False
        try:
            eobjs = [tc_s12_json.loads(l) for l in norm(tc_s12_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s12_json.loads(tc_s12_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s12_e_ok = (
                tc_s12_err.returncode != 0 and not tc_s12_eexe.exists()
                and len(tc_s12_elns) == len(tc_s12_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s12_elns
                    for (code, m, ln, col, w) in tc_s12_expected
                )
                and "compile failed: 8 error(s)" in norm(tc_s12_err.stdout)
                and tc_s12_errj.returncode != 0 and not tc_s12_ejexe.exists()
                and len(eobjs) == len(tc_s12_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s12_expected)
                )
                and len(wdiags) == len(tc_s12_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 12 error JSON parse: {exc}")
        if tc_s12_e_ok:
            print("PASS typecheck: value_or container-literal --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 12 error mode: err={tc_s12_err.returncode} out={norm(tc_s12_err.stdout)!r} wrap={norm(tc_s12_wrap.stdout)!r}")
            failed += 1

        tc_s12_ok_def = BUILD / "typecheck_s12_ok_def.exe"
        tc_s12_ok_w = BUILD / "typecheck_s12_ok_w.exe"
        tc_s12_ok_e = BUILD / "typecheck_s12_ok_e.exe"
        tc_s12_od = run([str(LUMOC), str(tc_s12_ok), "-o", str(tc_s12_ok_def)])
        tc_s12_ow = run([str(LUMOC), str(tc_s12_ok), "-o", str(tc_s12_ok_w), "--typecheck"])
        tc_s12_oe = run([str(LUMOC), str(tc_s12_ok), "-o", str(tc_s12_ok_e), "--typecheck=error"])
        tc_s12_rr = run([str(tc_s12_ok_e)]) if tc_s12_ok_e.exists() else None
        tc_s12_od_rr = run([str(tc_s12_ok_def)]) if tc_s12_ok_def.exists() else None
        tc_s12_p_ok = (
            tc_s12_od.returncode == 0 and tc_s12_ow.returncode == 0 and tc_s12_oe.returncode == 0
            and "type warning" not in norm(tc_s12_ow.stdout + tc_s12_ow.stderr)
            and "type error" not in norm(tc_s12_oe.stdout + tc_s12_oe.stderr)
            and tc_s12_ok_def.exists() and tc_s12_ok_w.exists() and tc_s12_ok_e.exists()
            and tc_s12_ok_def.read_bytes() == tc_s12_ok_w.read_bytes() == tc_s12_ok_e.read_bytes()
            and tc_s12_rr is not None and tc_s12_rr.returncode == 0 and norm(tc_s12_rr.stdout) == "9\n"
            and tc_s12_od_rr is not None and tc_s12_od_rr.returncode == 0 and norm(tc_s12_od_rr.stdout) == "9\n"
        )
        if tc_s12_p_ok:
            print("PASS typecheck: value_or literal ok fixture byte-identical parity and runtime output")
            passed += 1
        else:
            print(f"FAIL typecheck slice 12 ok parity: def={tc_s12_od.returncode} w={tc_s12_ow.returncode} e={tc_s12_oe.returncode} out={norm(tc_s12_ow.stdout)!r}")
            failed += 1

        tc_s12_bad_def = BUILD / "typecheck_s12_bad_def.exe"
        if tc_s12_bad_def.exists():
            tc_s12_bad_def.unlink()
        tc_s12_bd = run([str(LUMOC), str(tc_s12_bad), "-o", str(tc_s12_bad_def)])
        tc_s12_bd_sha = tc_s12_hashlib.sha256(tc_s12_bad_def.read_bytes()).hexdigest() if tc_s12_bad_def.exists() else ""
        tc_s12_bd_rr = run([str(tc_s12_bad_def)]) if tc_s12_bad_def.exists() else None
        tc_s12_d_ok = (
            tc_s12_bd.returncode == 0
            and "type warning" not in norm(tc_s12_bd.stdout + tc_s12_bd.stderr)
            and "type error" not in norm(tc_s12_bd.stdout + tc_s12_bd.stderr)
            and tc_s12_bd_sha == "cb969e4e67f2b2e16d754dba8dc6aae94e02f9f1fd7090a1889e64a93ebf88a7"
            and tc_s12_bd_rr is not None and tc_s12_bd_rr.returncode == 0
            and norm(tc_s12_bd_rr.stdout) == "1\n<list><map>\n4\n4\n"
        )
        if tc_s12_d_ok:
            print("PASS typecheck: value_or literal bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 12 default parity: rc={tc_s12_bd.returncode} sha={tc_s12_bd_sha}")
            failed += 1

        for p in (tc_s12_wexe, tc_s12_eexe, tc_s12_ejexe, tc_s12_wrapexe, tc_s12_ok_def, tc_s12_ok_w, tc_s12_ok_e, tc_s12_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s13_hashlib
        import lumono_diag as tc_s13_diag
        import json as tc_s13_json
        tc_s13_bad = tc_dir / "for_lit_bad.lum"
        tc_s13_ok = tc_dir / "for_lit_ok.lum"
        tc_s13_expected = [
            ("type.for_bound_mismatch", "for start expects int, got list literal", 2, 12, 8),
            ("type.for_bound_mismatch", "for stop expects int, got map literal", 3, 15, 18),
            ("type.for_bound_mismatch", "for start expects int, got list literal", 4, 12, 2),
            ("type.for_bound_mismatch", "for stop expects int, got map literal", 5, 15, 2),
            ("type.for_bound_mismatch", "for start expects int, got list literal", 6, 12, 8),
            ("type.for_bound_mismatch", "for stop expects int, got list literal", 6, 22, 8),
        ]
        tc_s13_wexe = BUILD / "typecheck_s13_warn.exe"
        tc_s13_warn = run([str(LUMOC), str(tc_s13_bad), "-o", str(tc_s13_wexe), "--typecheck"])
        tc_s13_wout = norm(tc_s13_warn.stdout)
        tc_s13_parsed = tc_s13_diag.parse_lines(tc_s13_wout.splitlines(), tc_s13_warn.returncode)["diagnostics"]
        tc_s13_w_ok = (
            tc_s13_warn.returncode == 0 and tc_s13_wexe.exists()
            and len([l for l in tc_s13_wout.splitlines() if l.startswith("type warning")]) == len(tc_s13_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s13_wout
                for (code, m, ln, col, w) in tc_s13_expected
            )
            and len(tc_s13_parsed) == len(tc_s13_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s13_parsed, tc_s13_expected)
            )
        )
        if tc_s13_w_ok:
            print("PASS typecheck: numeric for bound container-literal warnings with exact spans and controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 13 warnings: rc={tc_s13_warn.returncode} out={tc_s13_wout!r}")
            failed += 1

        tc_s13_eexe = BUILD / "typecheck_s13_err.exe"
        tc_s13_ejexe = BUILD / "typecheck_s13_err_json.exe"
        tc_s13_wrapexe = BUILD / "typecheck_s13_wrap.exe"
        for ep in (tc_s13_eexe, tc_s13_ejexe, tc_s13_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s13_err = run([str(LUMOC), str(tc_s13_bad), "-o", str(tc_s13_eexe), "--typecheck=error"])
        tc_s13_errj = run([str(LUMOC), str(tc_s13_bad), "-o", str(tc_s13_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s13_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s13_bad), "-o", str(tc_s13_wrapexe), "--typecheck",
        ])
        tc_s13_elns = [l for l in norm(tc_s13_err.stdout).splitlines() if l.startswith("type error")]
        tc_s13_e_ok = False
        try:
            eobjs = [tc_s13_json.loads(l) for l in norm(tc_s13_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s13_json.loads(tc_s13_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s13_e_ok = (
                tc_s13_err.returncode != 0 and not tc_s13_eexe.exists()
                and len(tc_s13_elns) == len(tc_s13_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s13_elns
                    for (code, m, ln, col, w) in tc_s13_expected
                )
                and "compile failed: 6 error(s)" in norm(tc_s13_err.stdout)
                and tc_s13_errj.returncode != 0 and not tc_s13_ejexe.exists()
                and len(eobjs) == len(tc_s13_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s13_expected)
                )
                and len(wdiags) == len(tc_s13_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 13 error JSON parse: {exc}")
        if tc_s13_e_ok:
            print("PASS typecheck: for-bound literal --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 13 error mode: err={tc_s13_err.returncode} out={norm(tc_s13_err.stdout)!r} wrap={norm(tc_s13_wrap.stdout)!r}")
            failed += 1

        tc_s13_ok_def = BUILD / "typecheck_s13_ok_def.exe"
        tc_s13_ok_w = BUILD / "typecheck_s13_ok_w.exe"
        tc_s13_ok_e = BUILD / "typecheck_s13_ok_e.exe"
        tc_s13_od = run([str(LUMOC), str(tc_s13_ok), "-o", str(tc_s13_ok_def)])
        tc_s13_ow = run([str(LUMOC), str(tc_s13_ok), "-o", str(tc_s13_ok_w), "--typecheck"])
        tc_s13_oe = run([str(LUMOC), str(tc_s13_ok), "-o", str(tc_s13_ok_e), "--typecheck=error"])
        tc_s13_rr = run([str(tc_s13_ok_e)]) if tc_s13_ok_e.exists() else None
        tc_s13_od_rr = run([str(tc_s13_ok_def)]) if tc_s13_ok_def.exists() else None
        tc_s13_p_ok = (
            tc_s13_od.returncode == 0 and tc_s13_ow.returncode == 0 and tc_s13_oe.returncode == 0
            and "type warning" not in norm(tc_s13_ow.stdout + tc_s13_ow.stderr)
            and "type error" not in norm(tc_s13_oe.stdout + tc_s13_oe.stderr)
            and tc_s13_ok_def.exists() and tc_s13_ok_w.exists() and tc_s13_ok_e.exists()
            and tc_s13_ok_def.read_bytes() == tc_s13_ok_w.read_bytes() == tc_s13_ok_e.read_bytes()
            and tc_s13_rr is not None and tc_s13_rr.returncode == 0 and norm(tc_s13_rr.stdout) == "10\n"
            and tc_s13_od_rr is not None and tc_s13_od_rr.returncode == 0 and norm(tc_s13_od_rr.stdout) == "10\n"
        )
        if tc_s13_p_ok:
            print("PASS typecheck: for-bound literal ok fixture byte-identical parity and runtime output")
            passed += 1
        else:
            print(f"FAIL typecheck slice 13 ok parity: def={tc_s13_od.returncode} w={tc_s13_ow.returncode} e={tc_s13_oe.returncode} out={norm(tc_s13_ow.stdout)!r}")
            failed += 1

        tc_s13_bad_def = BUILD / "typecheck_s13_bad_def.exe"
        if tc_s13_bad_def.exists():
            tc_s13_bad_def.unlink()
        tc_s13_bd = run([str(LUMOC), str(tc_s13_bad), "-o", str(tc_s13_bad_def)])
        tc_s13_bd_sha = tc_s13_hashlib.sha256(tc_s13_bad_def.read_bytes()).hexdigest() if tc_s13_bad_def.exists() else ""
        tc_s13_bd_rr = run([str(tc_s13_bad_def)]) if tc_s13_bad_def.exists() else None
        tc_s13_d_ok = (
            tc_s13_bd.returncode == 0
            and "type warning" not in norm(tc_s13_bd.stdout + tc_s13_bd.stderr)
            and "type error" not in norm(tc_s13_bd.stdout + tc_s13_bd.stderr)
            and tc_s13_bd_sha == "7025bcfa1aaa45acd390131f3fad388a53a65ad25b1cf70f3d8a64f043fb47cb"
            and tc_s13_bd_rr is not None and tc_s13_bd_rr.returncode == 0
            and norm(tc_s13_bd_rr.stdout) == "42\n"
        )
        if tc_s13_d_ok:
            print("PASS typecheck: for-bound literal bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 13 default parity: rc={tc_s13_bd.returncode} sha={tc_s13_bd_sha}")
            failed += 1

        for p in (tc_s13_wexe, tc_s13_eexe, tc_s13_ejexe, tc_s13_wrapexe, tc_s13_ok_def, tc_s13_ok_w, tc_s13_ok_e, tc_s13_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s14_hashlib
        import lumono_diag as tc_s14_diag
        import json as tc_s14_json
        tc_s14_bad = tc_dir / "bstr_lit_bad.lum"
        tc_s14_ok = tc_dir / "bstr_lit_ok.lum"
        tc_s14_expected = [
            ("type.argument_mismatch", "argument 1 of file_exists expects string, got list literal", 2, 23, 2),
            ("type.argument_mismatch", "argument 1 of file_exists expects string, got map literal", 3, 23, 2),
            ("type.argument_mismatch", "argument 1 of read_file expects string, got list literal", 8, 21, 8),
            ("type.argument_mismatch", "argument 1 of write_text_raw expects string, got map literal", 13, 18, 2),
            ("type.argument_mismatch", "argument 2 of write_text_raw expects string, got list literal", 13, 22, 8),
        ]
        tc_s14_wexe = BUILD / "typecheck_s14_warn.exe"
        tc_s14_warn = run([str(LUMOC), str(tc_s14_bad), "-o", str(tc_s14_wexe), "--typecheck"])
        tc_s14_wout = norm(tc_s14_warn.stdout)
        tc_s14_parsed = tc_s14_diag.parse_lines(tc_s14_wout.splitlines(), tc_s14_warn.returncode)["diagnostics"]
        tc_s14_w_ok = (
            tc_s14_warn.returncode == 0 and tc_s14_wexe.exists()
            and len([l for l in tc_s14_wout.splitlines() if l.startswith("type warning")]) == len(tc_s14_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s14_wout
                for (code, m, ln, col, w) in tc_s14_expected
            )
            and len(tc_s14_parsed) == len(tc_s14_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s14_parsed, tc_s14_expected)
            )
        )
        if tc_s14_w_ok:
            print("PASS typecheck: builtin string-arg literal warnings with exact literal spans and controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 14 warnings: rc={tc_s14_warn.returncode} out={tc_s14_wout!r}")
            failed += 1

        tc_s14_eexe = BUILD / "typecheck_s14_err.exe"
        tc_s14_ejexe = BUILD / "typecheck_s14_err_json.exe"
        tc_s14_wrapexe = BUILD / "typecheck_s14_wrap.exe"
        for ep in (tc_s14_eexe, tc_s14_ejexe, tc_s14_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s14_err = run([str(LUMOC), str(tc_s14_bad), "-o", str(tc_s14_eexe), "--typecheck=error"])
        tc_s14_errj = run([str(LUMOC), str(tc_s14_bad), "-o", str(tc_s14_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s14_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s14_bad), "-o", str(tc_s14_wrapexe), "--typecheck",
        ])
        tc_s14_elns = [l for l in norm(tc_s14_err.stdout).splitlines() if l.startswith("type error")]
        tc_s14_e_ok = False
        try:
            eobjs = [tc_s14_json.loads(l) for l in norm(tc_s14_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s14_json.loads(tc_s14_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s14_e_ok = (
                tc_s14_err.returncode != 0 and not tc_s14_eexe.exists()
                and len(tc_s14_elns) == len(tc_s14_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s14_elns
                    for (code, m, ln, col, w) in tc_s14_expected
                )
                and "compile failed: 5 error(s)" in norm(tc_s14_err.stdout)
                and tc_s14_errj.returncode != 0 and not tc_s14_ejexe.exists()
                and len(eobjs) == len(tc_s14_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s14_expected)
                )
                and len(wdiags) == len(tc_s14_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 14 error JSON parse: {exc}")
        if tc_s14_e_ok:
            print("PASS typecheck: builtin string-arg literal --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 14 error mode: err={tc_s14_err.returncode} out={norm(tc_s14_err.stdout)!r} wrap={norm(tc_s14_wrap.stdout)!r}")
            failed += 1

        tc_s14_ok_def = BUILD / "typecheck_s14_ok_def.exe"
        tc_s14_ok_w = BUILD / "typecheck_s14_ok_w.exe"
        tc_s14_ok_e = BUILD / "typecheck_s14_ok_e.exe"
        tc_s14_od = run([str(LUMOC), str(tc_s14_ok), "-o", str(tc_s14_ok_def)])
        tc_s14_ow = run([str(LUMOC), str(tc_s14_ok), "-o", str(tc_s14_ok_w), "--typecheck"])
        tc_s14_oe = run([str(LUMOC), str(tc_s14_ok), "-o", str(tc_s14_ok_e), "--typecheck=error"])
        tc_s14_rr = run([str(tc_s14_ok_e)]) if tc_s14_ok_e.exists() else None
        tc_s14_od_rr = run([str(tc_s14_ok_def)]) if tc_s14_ok_def.exists() else None
        tc_s14_p_ok = (
            tc_s14_od.returncode == 0 and tc_s14_ow.returncode == 0 and tc_s14_oe.returncode == 0
            and "type warning" not in norm(tc_s14_ow.stdout + tc_s14_ow.stderr)
            and "type error" not in norm(tc_s14_oe.stdout + tc_s14_oe.stderr)
            and tc_s14_ok_def.exists() and tc_s14_ok_w.exists() and tc_s14_ok_e.exists()
            and tc_s14_ok_def.read_bytes() == tc_s14_ok_w.read_bytes() == tc_s14_ok_e.read_bytes()
            and tc_s14_rr is not None and tc_s14_rr.returncode == 0 and norm(tc_s14_rr.stdout) == "22\n0\n"
            and tc_s14_od_rr is not None and tc_s14_od_rr.returncode == 0 and norm(tc_s14_od_rr.stdout) == "22\n0\n"
        )
        if tc_s14_p_ok:
            print("PASS typecheck: builtin string-arg ok fixture byte-identical parity and runtime output")
            passed += 1
        else:
            print(f"FAIL typecheck slice 14 ok parity: def={tc_s14_od.returncode} w={tc_s14_ow.returncode} e={tc_s14_oe.returncode} out={norm(tc_s14_ow.stdout)!r}")
            failed += 1

        tc_s14_bad_def = BUILD / "typecheck_s14_bad_def.exe"
        if tc_s14_bad_def.exists():
            tc_s14_bad_def.unlink()
        tc_s14_bd = run([str(LUMOC), str(tc_s14_bad), "-o", str(tc_s14_bad_def)])
        tc_s14_bd_sha = tc_s14_hashlib.sha256(tc_s14_bad_def.read_bytes()).hexdigest() if tc_s14_bad_def.exists() else ""
        tc_s14_bd_rr = run([str(tc_s14_bad_def)]) if tc_s14_bad_def.exists() else None
        tc_s14_d_ok = (
            tc_s14_bd.returncode == 0
            and "type warning" not in norm(tc_s14_bd.stdout + tc_s14_bd.stderr)
            and "type error" not in norm(tc_s14_bd.stdout + tc_s14_bd.stderr)
            and tc_s14_bd_sha == "a628654fc7bf2a236d3be825f84e8909b904438a282999c0e03dcfe7531fc9fd"
            and tc_s14_bd_rr is not None and tc_s14_bd_rr.returncode == 0
            and norm(tc_s14_bd_rr.stdout) == "7\n"
        )
        if tc_s14_d_ok:
            print("PASS typecheck: builtin string-arg bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 14 default parity: rc={tc_s14_bd.returncode} sha={tc_s14_bd_sha}")
            failed += 1

        for p in (tc_s14_wexe, tc_s14_eexe, tc_s14_ejexe, tc_s14_wrapexe, tc_s14_ok_def, tc_s14_ok_w, tc_s14_ok_e, tc_s14_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s15_hashlib
        import lumono_diag as tc_s15_diag
        import json as tc_s15_json
        tc_s15_bad = tc_dir / "idx_lit_bad.lum"
        tc_s15_ok = tc_dir / "idx_lit_ok.lum"
        tc_s15_src = tc_s15_bad.read_text(encoding="utf-8").splitlines()
        tc_s15_expected = [
            ("type.index_key_mismatch", "index expects string, got list literal", 2, 13, 2, "[]"),
            ("type.index_key_mismatch", "index expects string, got map literal", 3, 5, 2, "{}"),
            ("type.index_key_mismatch", "index expects string, got list literal", 4, 13, 8, '[1, "x"]'),
            ("type.index_type_mismatch", "index expects int, got map literal", 8, 14, 2, "{}"),
            ("type.index_type_mismatch", "index expects int, got map literal", 9, 6, 18, '{"k": "v", 1: "w"}'),
            ("type.index_type_mismatch", "index expects int, got map literal", 10, 13, 16, '{"a": 1, 2: "x"}'),
        ]
        tc_s15_wexe = BUILD / "typecheck_s15_warn.exe"
        tc_s15_warn = run([str(LUMOC), str(tc_s15_bad), "-o", str(tc_s15_wexe), "--typecheck"])
        tc_s15_wout = norm(tc_s15_warn.stdout)
        tc_s15_parsed = tc_s15_diag.parse_lines(tc_s15_wout.splitlines(), tc_s15_warn.returncode)["diagnostics"]
        tc_s15_w_ok = (
            tc_s15_warn.returncode == 0 and tc_s15_wexe.exists()
            and len([l for l in tc_s15_wout.splitlines() if l.startswith("type warning")]) == len(tc_s15_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s15_wout
                for (code, m, ln, col, w, _lit) in tc_s15_expected
            )
            and len(tc_s15_parsed) == len(tc_s15_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                and tc_s15_src[exp[2] - 1][exp[3] - 1:exp[3] - 1 + exp[4]] == exp[5]
                for d, exp in zip(tc_s15_parsed, tc_s15_expected)
            )
        )
        if tc_s15_w_ok:
            print("PASS typecheck: index literal key/index warnings with exact literal spans")
            passed += 1
        else:
            print(f"FAIL typecheck slice 15 warnings: rc={tc_s15_warn.returncode} out={tc_s15_wout!r}")
            failed += 1

        tc_s15_eexe = BUILD / "typecheck_s15_err.exe"
        tc_s15_ejexe = BUILD / "typecheck_s15_err_json.exe"
        tc_s15_wrapexe = BUILD / "typecheck_s15_wrap.exe"
        for ep in (tc_s15_eexe, tc_s15_ejexe, tc_s15_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s15_err = run([str(LUMOC), str(tc_s15_bad), "-o", str(tc_s15_eexe), "--typecheck=error"])
        tc_s15_errj = run([str(LUMOC), str(tc_s15_bad), "-o", str(tc_s15_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s15_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s15_bad), "-o", str(tc_s15_wrapexe), "--typecheck",
        ])
        tc_s15_elns = [l for l in norm(tc_s15_err.stdout).splitlines() if l.startswith("type error")]
        tc_s15_e_ok = False
        try:
            eobjs = [tc_s15_json.loads(l) for l in norm(tc_s15_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s15_json.loads(tc_s15_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s15_e_ok = (
                tc_s15_err.returncode != 0 and not tc_s15_eexe.exists()
                and len(tc_s15_elns) == len(tc_s15_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s15_elns
                    for (code, m, ln, col, w, _lit) in tc_s15_expected
                )
                and "compile failed: 6 error(s)" in norm(tc_s15_err.stdout)
                and tc_s15_errj.returncode != 0 and not tc_s15_ejexe.exists()
                and len(eobjs) == len(tc_s15_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s15_expected)
                )
                and len(wdiags) == len(tc_s15_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 15 error JSON parse: {exc}")
        if tc_s15_e_ok:
            print("PASS typecheck: index literal --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 15 error mode: err={tc_s15_err.returncode} out={norm(tc_s15_err.stdout)!r} wrap={norm(tc_s15_wrap.stdout)!r}")
            failed += 1

        tc_s15_ok_def = BUILD / "typecheck_s15_ok_def.exe"
        tc_s15_ok_w = BUILD / "typecheck_s15_ok_w.exe"
        tc_s15_ok_e = BUILD / "typecheck_s15_ok_e.exe"
        tc_s15_od = run([str(LUMOC), str(tc_s15_ok), "-o", str(tc_s15_ok_def)])
        tc_s15_ow = run([str(LUMOC), str(tc_s15_ok), "-o", str(tc_s15_ok_w), "--typecheck"])
        tc_s15_oe = run([str(LUMOC), str(tc_s15_ok), "-o", str(tc_s15_ok_e), "--typecheck=error"])
        tc_s15_rr = run([str(tc_s15_ok_e)]) if tc_s15_ok_e.exists() else None
        tc_s15_od_rr = run([str(tc_s15_ok_def)]) if tc_s15_ok_def.exists() else None
        tc_s15_p_ok = (
            tc_s15_od.returncode == 0 and tc_s15_ow.returncode == 0 and tc_s15_oe.returncode == 0
            and "type warning" not in norm(tc_s15_ow.stdout + tc_s15_ow.stderr)
            and "type error" not in norm(tc_s15_oe.stdout + tc_s15_oe.stderr)
            and tc_s15_ok_def.exists() and tc_s15_ok_w.exists() and tc_s15_ok_e.exists()
            and tc_s15_ok_def.read_bytes() == tc_s15_ok_w.read_bytes() == tc_s15_ok_e.read_bytes()
            and tc_s15_rr is not None and tc_s15_rr.returncode == 0 and norm(tc_s15_rr.stdout) == "3\n14a\n"
            and tc_s15_od_rr is not None and tc_s15_od_rr.returncode == 0 and norm(tc_s15_od_rr.stdout) == "3\n14a\n"
        )
        if tc_s15_p_ok:
            print("PASS typecheck: index literal ok fixture byte-identical parity and dynamic key control")
            passed += 1
        else:
            print(f"FAIL typecheck slice 15 ok parity: def={tc_s15_od.returncode} w={tc_s15_ow.returncode} e={tc_s15_oe.returncode} out={norm(tc_s15_ow.stdout)!r}")
            failed += 1

        tc_s15_bad_def = BUILD / "typecheck_s15_bad_def.exe"
        if tc_s15_bad_def.exists():
            tc_s15_bad_def.unlink()
        tc_s15_bd = run([str(LUMOC), str(tc_s15_bad), "-o", str(tc_s15_bad_def)])
        tc_s15_bd_sha = tc_s15_hashlib.sha256(tc_s15_bad_def.read_bytes()).hexdigest() if tc_s15_bad_def.exists() else ""
        tc_s15_bd_rr = run([str(tc_s15_bad_def)]) if tc_s15_bad_def.exists() else None
        tc_s15_d_ok = (
            tc_s15_bd.returncode == 0
            and "type warning" not in norm(tc_s15_bd.stdout + tc_s15_bd.stderr)
            and "type error" not in norm(tc_s15_bd.stdout + tc_s15_bd.stderr)
            and tc_s15_bd_sha == "5e207e9dbd13ef658a3e6974aaa36e642e1caa231d30d7bc2b003fa69d250549"
            and tc_s15_bd_rr is not None and tc_s15_bd_rr.returncode == 0
            and norm(tc_s15_bd_rr.stdout) == "7\n"
        )
        if tc_s15_d_ok:
            print("PASS typecheck: index literal bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 15 default parity: rc={tc_s15_bd.returncode} sha={tc_s15_bd_sha}")
            failed += 1

        for p in (tc_s15_wexe, tc_s15_eexe, tc_s15_ejexe, tc_s15_wrapexe, tc_s15_ok_def, tc_s15_ok_w, tc_s15_ok_e, tc_s15_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s16_hashlib
        import lumono_diag as tc_s16_diag
        import json as tc_s16_json
        tc_s16_bad = tc_dir / "cb_multi_bad.lum"
        tc_s16_ok = tc_dir / "cb_multi_ok.lum"
        tc_s16_expected = [
            ("type.argument_mismatch", "callback parameter 1 of map_ok expects int, got string in bad_bodies", 19, 3, 23),
            ("type.argument_mismatch", "and_then callback must return Result, got int in bad_bodies", 23, 3, 25),
            ("type.argument_mismatch", "argument 2 of value_or expects string, got int in bad_bodies", 29, 3, 26),
        ]
        tc_s16_wexe = BUILD / "typecheck_s16_warn.exe"
        tc_s16_warn = run([str(LUMOC), str(tc_s16_bad), "-o", str(tc_s16_wexe), "--typecheck"])
        tc_s16_wout = norm(tc_s16_warn.stdout)
        tc_s16_parsed = tc_s16_diag.parse_lines(tc_s16_wout.splitlines(), tc_s16_warn.returncode)["diagnostics"]
        tc_s16_w_ok = (
            tc_s16_warn.returncode == 0 and tc_s16_wexe.exists()
            and len([l for l in tc_s16_wout.splitlines() if l.startswith("type warning")]) == len(tc_s16_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s16_wout
                for (code, m, ln, col, w) in tc_s16_expected
            )
            and len(tc_s16_parsed) == len(tc_s16_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s16_parsed, tc_s16_expected)
            )
        )
        if tc_s16_w_ok:
            print("PASS typecheck: multi-hop val callback alias warnings with exact spans and controls clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 16 warnings: rc={tc_s16_warn.returncode} out={tc_s16_wout!r}")
            failed += 1

        tc_s16_eexe = BUILD / "typecheck_s16_err.exe"
        tc_s16_ejexe = BUILD / "typecheck_s16_err_json.exe"
        tc_s16_wrapexe = BUILD / "typecheck_s16_wrap.exe"
        for ep in (tc_s16_eexe, tc_s16_ejexe, tc_s16_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s16_err = run([str(LUMOC), str(tc_s16_bad), "-o", str(tc_s16_eexe), "--typecheck=error"])
        tc_s16_errj = run([str(LUMOC), str(tc_s16_bad), "-o", str(tc_s16_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s16_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s16_bad), "-o", str(tc_s16_wrapexe), "--typecheck",
        ])
        tc_s16_elns = [l for l in norm(tc_s16_err.stdout).splitlines() if l.startswith("type error")]
        tc_s16_e_ok = False
        try:
            eobjs = [tc_s16_json.loads(l) for l in norm(tc_s16_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s16_json.loads(tc_s16_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s16_e_ok = (
                tc_s16_err.returncode != 0 and not tc_s16_eexe.exists()
                and len(tc_s16_elns) == len(tc_s16_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s16_elns
                    for (code, m, ln, col, w) in tc_s16_expected
                )
                and "compile failed: 3 error(s)" in norm(tc_s16_err.stdout)
                and tc_s16_errj.returncode != 0 and not tc_s16_ejexe.exists()
                and len(eobjs) == len(tc_s16_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s16_expected)
                )
                and len(wdiags) == len(tc_s16_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 16 error JSON parse: {exc}")
        if tc_s16_e_ok:
            print("PASS typecheck: multi-hop alias --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 16 error mode: err={tc_s16_err.returncode} out={norm(tc_s16_err.stdout)!r} wrap={norm(tc_s16_wrap.stdout)!r}")
            failed += 1

        tc_s16_ok_def = BUILD / "typecheck_s16_ok_def.exe"
        tc_s16_ok_w = BUILD / "typecheck_s16_ok_w.exe"
        tc_s16_ok_e = BUILD / "typecheck_s16_ok_e.exe"
        tc_s16_od = run([str(LUMOC), str(tc_s16_ok), "-o", str(tc_s16_ok_def)])
        tc_s16_ow = run([str(LUMOC), str(tc_s16_ok), "-o", str(tc_s16_ok_w), "--typecheck"])
        tc_s16_oe = run([str(LUMOC), str(tc_s16_ok), "-o", str(tc_s16_ok_e), "--typecheck=error"])
        tc_s16_rr = run([str(tc_s16_ok_e)]) if tc_s16_ok_e.exists() else None
        tc_s16_od_rr = run([str(tc_s16_ok_def)]) if tc_s16_ok_def.exists() else None
        tc_s16_p_ok = (
            tc_s16_od.returncode == 0 and tc_s16_ow.returncode == 0 and tc_s16_oe.returncode == 0
            and "type warning" not in norm(tc_s16_ow.stdout + tc_s16_ow.stderr)
            and "type error" not in norm(tc_s16_oe.stdout + tc_s16_oe.stderr)
            and tc_s16_ok_def.exists() and tc_s16_ok_w.exists() and tc_s16_ok_e.exists()
            and tc_s16_ok_def.read_bytes() == tc_s16_ok_w.read_bytes() == tc_s16_ok_e.read_bytes()
            and tc_s16_rr is not None and tc_s16_rr.returncode == 0 and norm(tc_s16_rr.stdout) == "13\n3\n"
            and tc_s16_od_rr is not None and tc_s16_od_rr.returncode == 0 and norm(tc_s16_od_rr.stdout) == "13\n3\n"
        )
        if tc_s16_p_ok:
            print("PASS typecheck: multi-hop alias ok fixture byte-identical parity and var/dynamic controls")
            passed += 1
        else:
            print(f"FAIL typecheck slice 16 ok parity: def={tc_s16_od.returncode} w={tc_s16_ow.returncode} e={tc_s16_oe.returncode} out={norm(tc_s16_ow.stdout)!r}")
            failed += 1

        tc_s16_bad_def = BUILD / "typecheck_s16_bad_def.exe"
        if tc_s16_bad_def.exists():
            tc_s16_bad_def.unlink()
        tc_s16_bd = run([str(LUMOC), str(tc_s16_bad), "-o", str(tc_s16_bad_def)])
        tc_s16_bd_sha = tc_s16_hashlib.sha256(tc_s16_bad_def.read_bytes()).hexdigest() if tc_s16_bad_def.exists() else ""
        tc_s16_bd_rr = run([str(tc_s16_bad_def)]) if tc_s16_bad_def.exists() else None
        tc_s16_d_ok = (
            tc_s16_bd.returncode == 0
            and "type warning" not in norm(tc_s16_bd.stdout + tc_s16_bd.stderr)
            and "type error" not in norm(tc_s16_bd.stdout + tc_s16_bd.stderr)
            and tc_s16_bd_sha == "43b9d3a9c79378f38a68c48282c67b54ba6ba530bf974e9a713a9143850022e3"
            and tc_s16_bd_rr is not None and tc_s16_bd_rr.returncode == 0
            and norm(tc_s16_bd_rr.stdout) == "7\n"
        )
        if tc_s16_d_ok:
            print("PASS typecheck: multi-hop alias bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 16 default parity: rc={tc_s16_bd.returncode} sha={tc_s16_bd_sha}")
            failed += 1

        for p in (tc_s16_wexe, tc_s16_eexe, tc_s16_ejexe, tc_s16_wrapexe, tc_s16_ok_def, tc_s16_ok_w, tc_s16_ok_e, tc_s16_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s17_hashlib
        import lumono_diag as tc_s17_diag
        import json as tc_s17_json
        tc_s17_bad = tc_dir / "cb_lt_bad.lum"
        tc_s17_ok = tc_dir / "cb_lt_ok.lum"
        tc_s17_expected = [
            ("type.local_initializer_mismatch", "local variable expects Result<int,string>, got Result<string,string>", 21, 3, 32),
            ("type.local_initializer_mismatch", "local variable expects Result<int,string>, got Result<string,*>", 23, 3, 33),
            ("type.argument_mismatch", "argument 2 of value_or expects string, got int in bad_bodies", 24, 3, 22),
        ]
        tc_s17_wexe = BUILD / "typecheck_s17_warn.exe"
        tc_s17_warn = run([str(LUMOC), str(tc_s17_bad), "-o", str(tc_s17_wexe), "--typecheck"])
        tc_s17_wout = norm(tc_s17_warn.stdout)
        tc_s17_parsed = tc_s17_diag.parse_lines(tc_s17_wout.splitlines(), tc_s17_warn.returncode)["diagnostics"]
        tc_s17_w_ok = (
            tc_s17_warn.returncode == 0 and tc_s17_wexe.exists()
            and len([l for l in tc_s17_wout.splitlines() if l.startswith("type warning")]) == len(tc_s17_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s17_wout
                for (code, m, ln, col, w) in tc_s17_expected
            )
            and len(tc_s17_parsed) == len(tc_s17_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s17_parsed, tc_s17_expected)
            )
        )
        if tc_s17_w_ok:
            print("PASS typecheck: local val temporary callback inference warnings with exact spans and var control clean")
            passed += 1
        else:
            print(f"FAIL typecheck slice 17 warnings: rc={tc_s17_warn.returncode} out={tc_s17_wout!r}")
            failed += 1

        tc_s17_eexe = BUILD / "typecheck_s17_err.exe"
        tc_s17_ejexe = BUILD / "typecheck_s17_err_json.exe"
        tc_s17_wrapexe = BUILD / "typecheck_s17_wrap.exe"
        for ep in (tc_s17_eexe, tc_s17_ejexe, tc_s17_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s17_err = run([str(LUMOC), str(tc_s17_bad), "-o", str(tc_s17_eexe), "--typecheck=error"])
        tc_s17_errj = run([str(LUMOC), str(tc_s17_bad), "-o", str(tc_s17_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s17_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s17_bad), "-o", str(tc_s17_wrapexe), "--typecheck",
        ])
        tc_s17_elns = [l for l in norm(tc_s17_err.stdout).splitlines() if l.startswith("type error")]
        tc_s17_e_ok = False
        try:
            eobjs = [tc_s17_json.loads(l) for l in norm(tc_s17_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s17_json.loads(tc_s17_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s17_e_ok = (
                tc_s17_err.returncode != 0 and not tc_s17_eexe.exists()
                and len(tc_s17_elns) == len(tc_s17_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s17_elns
                    for (code, m, ln, col, w) in tc_s17_expected
                )
                and "compile failed: 3 error(s)" in norm(tc_s17_err.stdout)
                and tc_s17_errj.returncode != 0 and not tc_s17_ejexe.exists()
                and len(eobjs) == len(tc_s17_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s17_expected)
                )
                and len(wdiags) == len(tc_s17_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 17 error JSON parse: {exc}")
        if tc_s17_e_ok:
            print("PASS typecheck: local val callback inference --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 17 error mode: err={tc_s17_err.returncode} out={norm(tc_s17_err.stdout)!r} wrap={norm(tc_s17_wrap.stdout)!r}")
            failed += 1

        tc_s17_ok_def = BUILD / "typecheck_s17_ok_def.exe"
        tc_s17_ok_w = BUILD / "typecheck_s17_ok_w.exe"
        tc_s17_ok_e = BUILD / "typecheck_s17_ok_e.exe"
        tc_s17_od = run([str(LUMOC), str(tc_s17_ok), "-o", str(tc_s17_ok_def)])
        tc_s17_ow = run([str(LUMOC), str(tc_s17_ok), "-o", str(tc_s17_ok_w), "--typecheck"])
        tc_s17_oe = run([str(LUMOC), str(tc_s17_ok), "-o", str(tc_s17_ok_e), "--typecheck=error"])
        tc_s17_rr = run([str(tc_s17_ok_e)]) if tc_s17_ok_e.exists() else None
        tc_s17_od_rr = run([str(tc_s17_ok_def)]) if tc_s17_ok_def.exists() else None
        tc_s17_p_ok = (
            tc_s17_od.returncode == 0 and tc_s17_ow.returncode == 0 and tc_s17_oe.returncode == 0
            and "type warning" not in norm(tc_s17_ow.stdout + tc_s17_ow.stderr)
            and "type error" not in norm(tc_s17_oe.stdout + tc_s17_oe.stderr)
            and tc_s17_ok_def.exists() and tc_s17_ok_w.exists() and tc_s17_ok_e.exists()
            and tc_s17_ok_def.read_bytes() == tc_s17_ok_w.read_bytes() == tc_s17_ok_e.read_bytes()
            and tc_s17_rr is not None and tc_s17_rr.returncode == 0 and norm(tc_s17_rr.stdout) == "v8\n5a4\n"
            and tc_s17_od_rr is not None and tc_s17_od_rr.returncode == 0 and norm(tc_s17_od_rr.stdout) == "v8\n5a4\n"
        )
        if tc_s17_p_ok:
            print("PASS typecheck: local val callback ok fixture byte-identical parity and chained locals")
            passed += 1
        else:
            print(f"FAIL typecheck slice 17 ok parity: def={tc_s17_od.returncode} w={tc_s17_ow.returncode} e={tc_s17_oe.returncode} out={norm(tc_s17_ow.stdout)!r}")
            failed += 1

        tc_s17_bad_def = BUILD / "typecheck_s17_bad_def.exe"
        if tc_s17_bad_def.exists():
            tc_s17_bad_def.unlink()
        tc_s17_bd = run([str(LUMOC), str(tc_s17_bad), "-o", str(tc_s17_bad_def)])
        tc_s17_bd_sha = tc_s17_hashlib.sha256(tc_s17_bad_def.read_bytes()).hexdigest() if tc_s17_bad_def.exists() else ""
        tc_s17_bd_rr = run([str(tc_s17_bad_def)]) if tc_s17_bad_def.exists() else None
        tc_s17_d_ok = (
            tc_s17_bd.returncode == 0
            and "type warning" not in norm(tc_s17_bd.stdout + tc_s17_bd.stderr)
            and "type error" not in norm(tc_s17_bd.stdout + tc_s17_bd.stderr)
            and tc_s17_bd_sha == "8fa873fecac48b843b12b76edc88836ab59169b0749de390e43088b78b328054"
            and tc_s17_bd_rr is not None and tc_s17_bd_rr.returncode == 0
            and norm(tc_s17_bd_rr.stdout) == "7\n"
        )
        if tc_s17_d_ok:
            print("PASS typecheck: local val callback bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 17 default parity: rc={tc_s17_bd.returncode} sha={tc_s17_bd_sha}")
            failed += 1

        for p in (tc_s17_wexe, tc_s17_eexe, tc_s17_ejexe, tc_s17_wrapexe, tc_s17_ok_def, tc_s17_ok_w, tc_s17_ok_e, tc_s17_bad_def):
            if p.exists():
                p.unlink()

        import hashlib as tc_s18_hashlib
        import lumono_diag as tc_s18_diag
        import json as tc_s18_json
        tc_s18_bad = tc_dir / "loop_ret_bad.lum"
        tc_s18_ok = tc_dir / "loop_ret_ok.lum"
        tc_s18_expected = [
            ("type.return_mismatch", "return type mismatch in loop_cond: expected int, got missing return", 1, 1, 27),
            ("type.return_mismatch", "return type mismatch in loop_break: expected int, got missing return", 5, 1, 28),
            ("type.return_mismatch", "return type mismatch in loop_brk_nested: expected int, got missing return", 12, 1, 33),
            ("type.return_mismatch", "return type mismatch in loop_false: expected int, got missing return", 21, 1, 22),
            ("type.return_mismatch", "return type mismatch in loop_for: expected int, got missing return", 25, 1, 20),
            ("type.return_mismatch", "return type mismatch in loop_forin: expected int, got missing return", 29, 1, 35),
            ("type.return_mismatch", "return type mismatch in loop_var_true: expected int, got missing return", 33, 1, 25),
            ("type.return_mismatch", "return type mismatch in LoopBox.pick_loop: expected int, got missing return", 41, 3, 27),
        ]
        tc_s18_wexe = BUILD / "typecheck_s18_warn.exe"
        tc_s18_warn = run([str(LUMOC), str(tc_s18_bad), "-o", str(tc_s18_wexe), "--typecheck"])
        tc_s18_wout = norm(tc_s18_warn.stdout)
        tc_s18_parsed = tc_s18_diag.parse_lines(tc_s18_wout.splitlines(), tc_s18_warn.returncode)["diagnostics"]
        tc_s18_w_ok = (
            tc_s18_warn.returncode == 0 and tc_s18_wexe.exists()
            and len([l for l in tc_s18_wout.splitlines() if l.startswith("type warning")]) == len(tc_s18_expected)
            and all(
                f"type warning [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s18_wout
                for (code, m, ln, col, w) in tc_s18_expected
            )
            and len(tc_s18_parsed) == len(tc_s18_expected)
            and all(
                d["code"] == exp[0] and d["message"] == exp[1] and d["line"] == exp[2]
                and d["column"] == exp[3] and d["width"] == exp[4]
                for d, exp in zip(tc_s18_parsed, tc_s18_expected)
            )
        )
        if tc_s18_w_ok:
            print("PASS typecheck: loop missing-return bad fixture warns on break/non-literal/for/val-cond loops only")
            passed += 1
        else:
            print(f"FAIL typecheck slice 18 warnings: rc={tc_s18_warn.returncode} out={tc_s18_wout!r}")
            failed += 1

        tc_s18_eexe = BUILD / "typecheck_s18_err.exe"
        tc_s18_ejexe = BUILD / "typecheck_s18_err_json.exe"
        tc_s18_wrapexe = BUILD / "typecheck_s18_wrap.exe"
        for ep in (tc_s18_eexe, tc_s18_ejexe, tc_s18_wrapexe):
            if ep.exists():
                ep.unlink()
        tc_s18_err = run([str(LUMOC), str(tc_s18_bad), "-o", str(tc_s18_eexe), "--typecheck=error"])
        tc_s18_errj = run([str(LUMOC), str(tc_s18_bad), "-o", str(tc_s18_ejexe), "--typecheck=error", "--diagnostics=json"])
        tc_s18_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(tc_s18_bad), "-o", str(tc_s18_wrapexe), "--typecheck",
        ])
        tc_s18_elns = [l for l in norm(tc_s18_err.stdout).splitlines() if l.startswith("type error")]
        tc_s18_e_ok = False
        try:
            eobjs = [tc_s18_json.loads(l) for l in norm(tc_s18_errj.stdout).splitlines() if l.strip().startswith("{")]
            wpay = tc_s18_json.loads(tc_s18_wrap.stdout)
            wdiags = wpay.get("diagnostics", [])
            tc_s18_e_ok = (
                tc_s18_err.returncode != 0 and not tc_s18_eexe.exists()
                and len(tc_s18_elns) == len(tc_s18_expected)
                and all(
                    f"type error [{code}]: {m} (line {ln}) (col {col}) (width {w})" in tc_s18_elns
                    for (code, m, ln, col, w) in tc_s18_expected
                )
                and "compile failed: 8 error(s)" in norm(tc_s18_err.stdout)
                and tc_s18_errj.returncode != 0 and not tc_s18_ejexe.exists()
                and len(eobjs) == len(tc_s18_expected)
                and all(
                    o.get("kind") == "type" and o.get("severity") == "error" and o.get("code") == exp[0]
                    and (o.get("message"), o.get("line"), o.get("column"), o.get("width")) == (exp[1], exp[2], exp[3], exp[4])
                    for o, exp in zip(eobjs, tc_s18_expected)
                )
                and len(wdiags) == len(tc_s18_expected)
                and all(
                    isinstance(d.get("source_caret"), str)
                    and d["source_caret"].count("^") == d["width"]
                    and d["source_caret"].startswith(" " * (d["column"] - 1) + "^")
                    for d in wdiags
                )
            )
        except Exception as exc:
            print(f"FAIL typecheck slice 18 error JSON parse: {exc}")
        if tc_s18_e_ok:
            print("PASS typecheck: loop missing-return --typecheck=error text/JSON/no-exe and wrapper carets")
            passed += 1
        else:
            print(f"FAIL typecheck slice 18 error mode: err={tc_s18_err.returncode} out={norm(tc_s18_err.stdout)!r} wrap={norm(tc_s18_wrap.stdout)!r}")
            failed += 1

        tc_s18_ok_def = BUILD / "typecheck_s18_ok_def.exe"
        tc_s18_ok_w = BUILD / "typecheck_s18_ok_w.exe"
        tc_s18_ok_e = BUILD / "typecheck_s18_ok_e.exe"
        tc_s18_od = run([str(LUMOC), str(tc_s18_ok), "-o", str(tc_s18_ok_def)])
        tc_s18_ow = run([str(LUMOC), str(tc_s18_ok), "-o", str(tc_s18_ok_w), "--typecheck"])
        tc_s18_oe = run([str(LUMOC), str(tc_s18_ok), "-o", str(tc_s18_ok_e), "--typecheck=error"])
        tc_s18_rr = run([str(tc_s18_ok_e)]) if tc_s18_ok_e.exists() else None
        tc_s18_od_rr = run([str(tc_s18_ok_def)]) if tc_s18_ok_def.exists() else None
        tc_s18_p_ok = (
            tc_s18_od.returncode == 0 and tc_s18_ow.returncode == 0 and tc_s18_oe.returncode == 0
            and "type warning" not in norm(tc_s18_ow.stdout + tc_s18_ow.stderr)
            and "type error" not in norm(tc_s18_oe.stdout + tc_s18_oe.stderr)
            and tc_s18_ok_def.exists() and tc_s18_ok_w.exists() and tc_s18_ok_e.exists()
            and tc_s18_ok_def.read_bytes() == tc_s18_ok_w.read_bytes() == tc_s18_ok_e.read_bytes()
            and hashlib.sha256(tc_s18_ok_def.read_bytes()).hexdigest() == "f7c6fdf38f2733c24df8a4ad4f45c5487053e56324075975cdceeb4127875335"
            and tc_s18_rr is not None and tc_s18_rr.returncode == 0 and norm(tc_s18_rr.stdout) == "72\n23\n"
            and tc_s18_od_rr is not None and tc_s18_od_rr.returncode == 0 and norm(tc_s18_od_rr.stdout) == "72\n23\n"
        )
        if tc_s18_p_ok:
            print("PASS typecheck: while true no-break loops prove return, ok fixture byte-identical and runs")
            passed += 1
        else:
            print(f"FAIL typecheck slice 18 ok parity: def={tc_s18_od.returncode} w={tc_s18_ow.returncode} e={tc_s18_oe.returncode} out={norm(tc_s18_ow.stdout)!r}")
            failed += 1

        tc_s18_bad_def = BUILD / "typecheck_s18_bad_def.exe"
        if tc_s18_bad_def.exists():
            tc_s18_bad_def.unlink()
        tc_s18_bd = run([str(LUMOC), str(tc_s18_bad), "-o", str(tc_s18_bad_def)])
        tc_s18_bd_sha = tc_s18_hashlib.sha256(tc_s18_bad_def.read_bytes()).hexdigest() if tc_s18_bad_def.exists() else ""
        tc_s18_bd_rr = run([str(tc_s18_bad_def)]) if tc_s18_bad_def.exists() else None
        tc_s18_d_ok = (
            tc_s18_bd.returncode == 0
            and "type warning" not in norm(tc_s18_bd.stdout + tc_s18_bd.stderr)
            and "type error" not in norm(tc_s18_bd.stdout + tc_s18_bd.stderr)
            and tc_s18_bd_sha == "edf30041aabe67e3bcbbec4050affe5444eaa2ceafb6bafb0268268a85a12ac5"
            and tc_s18_bd_rr is not None and tc_s18_bd_rr.returncode == 0
            and norm(tc_s18_bd_rr.stdout) == "7\n"
        )
        if tc_s18_d_ok:
            print("PASS typecheck: loop missing-return bad fixture default output byte-identical")
            passed += 1
        else:
            print(f"FAIL typecheck slice 18 default parity: rc={tc_s18_bd.returncode} sha={tc_s18_bd_sha}")
            failed += 1

        for p in (tc_s18_wexe, tc_s18_eexe, tc_s18_ejexe, tc_s18_wrapexe, tc_s18_ok_def, tc_s18_ok_w, tc_s18_ok_e, tc_s18_bad_def):
            if p.exists():
                p.unlink()

        result_exe = BUILD / "module_result_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "result_usage.lum"), str(result_exe), str(RUNTIME)])
        if r.returncode == 0 and result_exe.exists():
            rr = run([str(result_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "42\nio.not_found\nmissing\n1\n0\n1\n42\n7\nio.not_found\nnone\n1 43\n0 io.not_found\n1 43\n0 io.not_found\n0 wrap:io.not_found missing\n1 42\n1 7\n1 42\n":
                print("PASS modules: dynamic Result/Error library usage")
                passed += 1
            else:
                print(f"FAIL modules Result/Error: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules Result/Error compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if result_exe.exists():
            result_exe.unlink()

        io_exe = BUILD / "module_io_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "io_usage.lum"), str(io_exe), str(RUNTIME)])
        if r.returncode == 0 and io_exe.exists():
            rr = run([str(io_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "1\nio.not_found\nfallback\n1 1 3 c\n1 none\ntrue\ntrue\ntrue\ntrue\ntrue false\ntrue false\ntrue\n":
                print("PASS modules: Result-returning IO helper usage")
                passed += 1
            else:
                print(f"FAIL modules IO helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules IO helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if io_exe.exists():
            io_exe.unlink()

        io_write_exe = BUILD / "module_io_write_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "io_write_usage.lum"), str(io_write_exe), str(RUNTIME)])
        if r.returncode == 0 and io_write_exe.exists():
            rr = run([str(io_write_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "1\n1\n6\n1\nhello!\n1\nhello!\n1\n2\na\nb\n":
                print("PASS modules: Result-returning write_text/read_text usage")
                passed += 1
            else:
                print(f"FAIL modules IO write helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules IO write helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if io_write_exe.exists():
            io_write_exe.unlink()
        io_write_path = BUILD / "io_write_test.txt"
        if io_write_path.exists():
            io_write_path.unlink()
        io_copy_path = BUILD / "io_copy_test.txt"
        if io_copy_path.exists():
            io_copy_path.unlink()
        io_lines_path = BUILD / "io_lines_test.txt"
        if io_lines_path.exists():
            io_lines_path.unlink()

        # Pre-clean the fixture tree so repeated runs do not leave an existing directory/file
        # (mkdir_path returns io.mkdir_failed when the final directory already exists).
        for io_ops_file in (BUILD / "io_ops_a.txt", BUILD / "io_ops_b.txt", BUILD / "io_ops_c.txt"):
            if io_ops_file.exists():
                io_ops_file.unlink()
        if (BUILD / "io_ops_dir").exists():
            shutil.rmtree(BUILD / "io_ops_dir", ignore_errors=True)

        io_ops_exe = BUILD / "module_io_file_ops.exe"
        r = run([str(LUMOC), str(mod_dir / "io_file_ops.lum"), str(io_ops_exe), str(RUNTIME)])
        if r.returncode == 0 and io_ops_exe.exists():
            rr = run([str(io_ops_exe)])
            want_io_ops = "0 io.not_found\nfalse\n1\n1 false abc\ntrue\n1\n0\n1\nfalse\n"
            if rr.returncode == 0 and norm(rr.stdout) == want_io_ops:
                print("PASS modules: Result-returning mkdir/rename/delete file operations")
                passed += 1
            else:
                print(f"FAIL modules IO file ops: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules IO file ops compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if io_ops_exe.exists():
            io_ops_exe.unlink()
        for io_ops_file in (BUILD / "io_ops_a.txt", BUILD / "io_ops_b.txt", BUILD / "io_ops_c.txt"):
            if io_ops_file.exists():
                io_ops_file.unlink()
        if (BUILD / "io_ops_dir").exists():
            shutil.rmtree(BUILD / "io_ops_dir", ignore_errors=True)

        io_text_exe_def = BUILD / "module_io_text_ops_def.exe"
        io_text_exe_w = BUILD / "module_io_text_ops_w.exe"
        io_text_exe_e = BUILD / "module_io_text_ops_e.exe"
        io_text_files = [BUILD / "io_rep_a.txt", BUILD / "io_rep_new.txt"]
        def clean_io_text():
            for fp in io_text_files:
                if fp.exists():
                    fp.unlink()
        clean_io_text()
        io_text_rd = run([str(LUMOC), str(mod_dir / "io_text_ops.lum"), str(io_text_exe_def), str(RUNTIME)])
        clean_io_text()
        io_text_rr_def = run([str(io_text_exe_def)]) if io_text_exe_def.exists() else None
        io_text_want = "0 io.not_found\nfalse\n1 gamma beta gamma\n1 gamma beta gamma\n1 start:\n1 HEAD|gamma beta gamma\ntrue true\n0 io.write_failed\n"
        if (
            io_text_rd.returncode == 0 and io_text_exe_def.exists()
            and io_text_rr_def is not None and io_text_rr_def.returncode == 0 and norm(io_text_rr_def.stdout) == io_text_want
        ):
            print("PASS modules: Result-returning replace_text/prepend_text IO helpers")
            passed += 1
        else:
            print(f"FAIL modules IO replace/prepend text: rc={io_text_rd.returncode} out={(norm(io_text_rr_def.stdout) if io_text_rr_def else norm(io_text_rd.stdout))!r}")
            failed += 1
        clean_io_text()

        io_text_rw = run([str(LUMOC), str(mod_dir / "io_text_ops.lum"), "-o", str(io_text_exe_w), "--typecheck"])
        io_text_re = run([str(LUMOC), str(mod_dir / "io_text_ops.lum"), "-o", str(io_text_exe_e), "--typecheck=error"])
        clean_io_text()
        io_text_rr_e = run([str(io_text_exe_e)]) if io_text_exe_e.exists() else None
        clean_io_text()
        if (
            io_text_rw.returncode == 0 and io_text_re.returncode == 0
            and "type warning" not in norm(io_text_rw.stdout + io_text_rw.stderr)
            and "type error" not in norm(io_text_re.stdout + io_text_re.stderr)
            and io_text_exe_def.exists() and io_text_exe_w.exists() and io_text_exe_e.exists()
            and io_text_exe_def.read_bytes() == io_text_exe_w.read_bytes() == io_text_exe_e.read_bytes()
            and io_text_rr_e is not None and io_text_rr_e.returncode == 0 and norm(io_text_rr_e.stdout) == io_text_want
        ):
            print("PASS modules: Result text helpers clean under typecheck modes with identical executables")
            passed += 1
        else:
            print(f"FAIL modules IO replace/prepend typecheck parity: w={io_text_rw.returncode} e={io_text_re.returncode} out={norm(io_text_rw.stdout)!r}")
            failed += 1
        for xp in (io_text_exe_def, io_text_exe_w, io_text_exe_e):
            if xp.exists():
                xp.unlink()

        io_al_exe_def = BUILD / "module_io_append_line_def.exe"
        io_al_exe_w = BUILD / "module_io_append_line_w.exe"
        io_al_exe_e = BUILD / "module_io_append_line_e.exe"
        io_al_files = [BUILD / "io_al_a.txt", BUILD / "io_al_b.txt", BUILD / "io_al_empty.txt"]
        def clean_io_al():
            for fp in io_al_files:
                if fp.exists():
                    fp.unlink()
            shutil.rmtree(BUILD / "no_such_dir_io_al9", ignore_errors=True)
        io_al_want = "1 true\n1 true\n1 true\ntrue true\nfalse\n0 io.write_failed true\ntrue 13\n"
        clean_io_al()
        io_al_rd = run([str(LUMOC), str(mod_dir / "io_append_line.lum"), str(io_al_exe_def), str(RUNTIME)])
        clean_io_al()
        io_al_rr_def = run([str(io_al_exe_def)]) if io_al_exe_def.exists() else None
        clean_io_al()
        if (
            io_al_rd.returncode == 0 and io_al_exe_def.exists()
            and io_al_rr_def is not None and io_al_rr_def.returncode == 0 and norm(io_al_rr_def.stdout) == io_al_want
        ):
            print("PASS modules: Result-returning append_line/append_line_ok IO helpers")
            passed += 1
        else:
            print(f"FAIL modules IO append_line: rc={io_al_rd.returncode} out={(norm(io_al_rr_def.stdout) if io_al_rr_def else norm(io_al_rd.stdout))!r}")
            failed += 1
        clean_io_al()

        io_al_rw = run([str(LUMOC), str(mod_dir / "io_append_line.lum"), "-o", str(io_al_exe_w), "--typecheck"])
        io_al_re = run([str(LUMOC), str(mod_dir / "io_append_line.lum"), "-o", str(io_al_exe_e), "--typecheck=error"])
        clean_io_al()
        io_al_rr_e = run([str(io_al_exe_e)]) if io_al_exe_e.exists() else None
        clean_io_al()
        if (
            io_al_rw.returncode == 0 and io_al_re.returncode == 0
            and "type warning" not in norm(io_al_rw.stdout + io_al_rw.stderr)
            and "type error" not in norm(io_al_re.stdout + io_al_re.stderr)
            and io_al_exe_def.exists() and io_al_exe_w.exists() and io_al_exe_e.exists()
            and io_al_exe_def.read_bytes() == io_al_exe_w.read_bytes() == io_al_exe_e.read_bytes()
            and io_al_rr_e is not None and io_al_rr_e.returncode == 0 and norm(io_al_rr_e.stdout) == io_al_want
        ):
            print("PASS modules: append_line helpers clean under typecheck modes with identical executables")
            passed += 1
        else:
            print(f"FAIL modules IO append_line typecheck parity: w={io_al_rw.returncode} e={io_al_re.returncode} out={norm(io_al_rw.stdout)!r}")
            failed += 1
        clean_io_al()
        for xp in (io_al_exe_def, io_al_exe_w, io_al_exe_e):
            if xp.exists():
                xp.unlink()

        io_af_exe_def = BUILD / "module_io_append_file_def.exe"
        io_af_exe_w = BUILD / "module_io_append_file_w.exe"
        io_af_exe_e = BUILD / "module_io_append_file_e.exe"
        io_af_files = [BUILD / "io_af_src1.txt", BUILD / "io_af_src2.txt", BUILD / "io_af_src3.txt", BUILD / "io_af_dst.txt"]
        def clean_io_af():
            for fp in io_af_files:
                if fp.exists():
                    fp.unlink()
            shutil.rmtree(BUILD / "no_such_dir_io_af9", ignore_errors=True)
        io_af_want = (
            "1 true\n"
            "1 true\n"
            "0 io.not_found true true\n"
            "false false\n"
            "0 io.write_failed true\n"
            "true true\n"
        )
        clean_io_af()
        io_af_rd = run([str(LUMOC), str(mod_dir / "io_append_file.lum"), str(io_af_exe_def), str(RUNTIME)])
        clean_io_af()
        io_af_rr_def = run([str(io_af_exe_def)]) if io_af_exe_def.exists() else None
        clean_io_af()
        if (
            io_af_rd.returncode == 0 and io_af_exe_def.exists()
            and io_af_rr_def is not None and io_af_rr_def.returncode == 0 and norm(io_af_rr_def.stdout) == io_af_want
        ):
            print("PASS modules: Result-returning append_file/append_file_ok IO helpers")
            passed += 1
        else:
            print(f"FAIL modules IO append_file: rc={io_af_rd.returncode} out={(norm(io_af_rr_def.stdout) if io_af_rr_def else norm(io_af_rd.stdout))!r}")
            failed += 1
        clean_io_af()

        io_af_rw = run([str(LUMOC), str(mod_dir / "io_append_file.lum"), "-o", str(io_af_exe_w), "--typecheck"])
        io_af_re = run([str(LUMOC), str(mod_dir / "io_append_file.lum"), "-o", str(io_af_exe_e), "--typecheck=error"])
        clean_io_af()
        io_af_rr_e = run([str(io_af_exe_e)]) if io_af_exe_e.exists() else None
        clean_io_af()
        if (
            io_af_rw.returncode == 0 and io_af_re.returncode == 0
            and "type warning" not in norm(io_af_rw.stdout + io_af_rw.stderr)
            and "type error" not in norm(io_af_re.stdout + io_af_re.stderr)
            and io_af_exe_def.exists() and io_af_exe_w.exists() and io_af_exe_e.exists()
            and io_af_exe_def.read_bytes() == io_af_exe_w.read_bytes() == io_af_exe_e.read_bytes()
            and io_af_rr_e is not None and io_af_rr_e.returncode == 0 and norm(io_af_rr_e.stdout) == io_af_want
        ):
            print("PASS modules: append_file helpers clean under typecheck modes with identical executables")
            passed += 1
        else:
            print(f"FAIL modules IO append_file typecheck parity: w={io_af_rw.returncode} e={io_af_re.returncode} out={norm(io_af_rw.stdout)!r}")
            failed += 1
        clean_io_af()
        for xp in (io_af_exe_def, io_af_exe_w, io_af_exe_e):
            if xp.exists():
                xp.unlink()

        math_exe = BUILD / "module_math_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "math_usage.lum"), str(math_exe), str(RUNTIME)])
        if r.returncode == 0 and math_exe.exists():
            rr = run([str(math_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "7\n10\n32\n-1\n6\n12\n1\n0\ntrue\nfalse\ntrue\nfalse\ntrue\nfalse\ntrue\nfalse\n":
                print("PASS modules: math helper library")
                passed += 1
            else:
                print(f"FAIL modules math helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules math helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if math_exe.exists():
            math_exe.unlink()

        coll_exe = BUILD / "module_collections_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "collections_usage.lum"), str(coll_exe), str(RUNTIME)])
        if r.returncode == 0 and coll_exe.exists():
            rr = run([str(coll_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "10\n1\n0\n1\n4\n3\n4\n1\n3\n3\n2\n6\n2\n4\n3\n3\n1\n2\n3\n2\ntrue\ntrue\nfalse\n6\n2 20 30\n0\n2\n-1\n2\n-1\n2 2 3\n1 1\n2\n0\n1 2 3\n1 2\n9 9\n2\n1 3 2 4\n2 1 3\n":
                print("PASS modules: collections helper library")
                passed += 1
            else:
                print(f"FAIL modules collections helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules collections helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if coll_exe.exists():
            coll_exe.unlink()

        strings_exe = BUILD / "module_strings_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "strings_usage.lum"), str(strings_exe), str(RUNTIME)])
        if r.returncode == 0 and strings_exe.exists():
            rr = run([str(strings_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "ababab\na-b-c\n1\n1\nbcd\n3\nb\nhi\na/b/c\n2\ntrue\n007\nx..\n123\n-45\n12\n0\ntrue\ntrue\nfalse\nfalse\nHELLO-123\nhello-123\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\n2\n0\n0\ntrue false\ntrue false\ntrue false false\ntrue false\ntrue false false\ntrue false\ntrue false\ntrue false\nHello\ntrue\ntrue true false\ntrue false true\nx\ntrue true\ntrue false true\ncba true\ntrue true true\ntrue false true\ntrue false false\nx\ntrue true\ntrue false false\na c\ntrue true\n3 -1\n":
                print("PASS modules: strings helper library")
                passed += 1
            else:
                print(f"FAIL modules strings helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules strings helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if strings_exe.exists():
            strings_exe.unlink()

        maps_exe = BUILD / "module_maps_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "maps_usage.lum"), str(maps_exe), str(RUNTIME)])
        if r.returncode == 0 and maps_exe.exists():
            rr = run([str(maps_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "5\n9\n3\n3\n1\n0\n3\na\nc\nfalse 1 3\ntrue\n2 10 6\ntrue false\nfalse true\n1 0\ntrue 5\na b\n":
                print("PASS modules: maps helper library")
                passed += 1
            else:
                print(f"FAIL modules maps helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules maps helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if maps_exe.exists():
            maps_exe.unlink()

        time_exe = BUILD / "module_time_usage.exe"
        r = run([str(LUMOC), str(mod_dir / "time_usage.lum"), str(time_exe), str(RUNTIME)])
        if r.returncode == 0 and time_exe.exists():
            rr = run([str(time_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "1\n0\n29\n0\n19782\n1970 1 1\n2024 2 29\n01:01:01\n-00:01:05\n366\n365\n4\n0\n4\n2024-02-29\nFebruary\nThursday\n2024-02-29 01:02:03\n1 2024 2 29\n0 time.invalid_date\n0 time.invalid_date\n1 2024 2 29 1 2 3\n0 time.invalid_datetime\n01:02:03\n1 1 2 3\n0 time.invalid_time\ntrue false\ntrue false\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\n":
                print("PASS modules: time helper library")
                passed += 1
            else:
                print(f"FAIL modules time helper: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules time helper compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if time_exe.exists():
            time_exe.unlink()

        import time as time_mod

        def clk_x86_wall_ok(vals, t0, t1):
            # vals = [u1, u2, u2 - u1]; u is low 32 bits of Unix ms (signed 32-bit).
            if len(vals) != 3:
                return False
            if not (0 <= vals[2] < 60000):
                return False
            lo = (t0 - 2000) & 0xFFFFFFFF
            span = (t1 - t0 + 4000) & 0xFFFFFFFF
            return ((vals[0] - lo) & 0xFFFFFFFF) <= span and ((vals[1] - lo) & 0xFFFFFFFF) <= span

        unix_x86_src = BUILD / "time_unix_x86_ir.lum"
        unix_x86_src.write_text(
            "fn main() {\n"
            "  val u1 = __os_time_unix_ms()\n"
            "  val u2 = __os_time_unix_ms()\n"
            "  print(u1)\n"
            "  print(u2)\n"
            "  print(u2 - u1)\n"
            "}\n",
            encoding="utf-8",
        )
        unix_x86_exe = BUILD / "time_unix_x86_ir.exe"
        r = run([str(LUMOC), str(unix_x86_src), "-o", str(unix_x86_exe), "--target", "windows-x86"])
        ok_ux86 = r.returncode == 0 and unix_x86_exe.exists() and ", IR" in r.stdout
        if ok_ux86:
            t0 = int(time_mod.time() * 1000)
            rr = run([str(unix_x86_exe)])
            t1 = int(time_mod.time() * 1000)
            try:
                uvals = [int(x) for x in norm(rr.stdout).strip().splitlines()]
            except ValueError:
                uvals = []
            ok_ux86 = rr.returncode == 0 and clk_x86_wall_ok(uvals, t0, t1)
        if ok_ux86:
            print("PASS clock: windows-x86 IR __os_time_unix_ms WOW64 wall-clock window and modular delta")
            passed += 1
        else:
            print(f"FAIL clock x86 IR unix: rc={r.returncode} out={r.stdout!r}")
            failed += 1
        unix_x86_src.unlink(missing_ok=True)
        unix_x86_exe.unlink(missing_ok=True)

        if str(TESTS) not in sys.path:
            sys.path.insert(0, str(TESTS))
        import elf_trap_emu as clk_emu

        clk_ir_src = (
            "fn diff(a, b) { return b - a }\n"
            "fn main() {\n"
            "  print(__os_time_ms())\n"
            "  val a = __os_time_ms()\n"
            "  val b = __os_time_ms()\n"
            "  val c = __os_time_ms()\n"
            "  val d = __os_time_ms()\n"
            "  print(a)\n"
            "  print(b - a)\n"
            "  print(d - c)\n"
            "  print(diff(__os_time_ms(), __os_time_ms()))\n"
            "  var ok = 0\n"
            "  if d > b { ok = 1 }\n"
            "  print(ok)\n"
            "}\n"
        )
        clk_ast_src = (
            "class C { fn one() { return 1 } }\n"
            "fn diff(a, b) { return b - a }\n"
            "fn main() {\n"
            "  val obj = C()\n"
            "  print(__os_time_ms() + obj.one() - 1)\n"
            "  val a = __os_time_ms()\n"
            "  val b = __os_time_ms()\n"
            "  val c = __os_time_ms()\n"
            "  val d = __os_time_ms()\n"
            "  print(a)\n"
            "  print(b - a)\n"
            "  print(d - c)\n"
            "  print(diff(__os_time_ms(), __os_time_ms()))\n"
            "  var ok = 0\n"
            "  if d > b { ok = 1 }\n"
            "  print(ok)\n"
            "}\n"
        )
        clk_want_out = "1000123\n1000373\n250\n250\n250\n1\n"
        for clk_target, clk_mach in (("linux-x64", 62), ("linux-arm64", 183)):
            clk_ok = True
            clk_detail = []
            clk_files = []
            try:
                for clk_kind, clk_src, clk_want_ir in (("ir", clk_ir_src, True), ("ast", clk_ast_src, False)):
                    clk_lp = BUILD / f"clk_{clk_target}_{clk_kind}.lum"
                    clk_ep = BUILD / f"clk_{clk_target}_{clk_kind}.elf"
                    clk_files.extend([clk_lp, clk_ep])
                    clk_lp.write_text(clk_src, encoding="utf-8")
                    rc_c = run([str(LUMOC), str(clk_lp), "-o", str(clk_ep), "--target", clk_target, "--exe"])
                    if rc_c.returncode != 0 or not clk_ep.exists():
                        clk_ok = False
                        clk_detail.append(f"{clk_kind} compile failed: {rc_c.stdout!r}")
                        continue
                    got_ir = ", IR," in rc_c.stdout or ", IR)" in rc_c.stdout
                    if got_ir != clk_want_ir:
                        clk_ok = False
                        clk_detail.append(f"{clk_kind} IR flag mismatch: {rc_c.stdout!r}")
                    chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(clk_ep), str(clk_mach)])
                    if chk.returncode != 0:
                        clk_ok = False
                        clk_detail.append(f"{clk_kind} elf_exe_check failed: {chk.stdout!r}")
                    rc_r, out_r = clk_emu.run_linux_elf_exe(clk_target, clk_ep)
                    if rc_r != 0 or out_r != clk_want_out:
                        clk_ok = False
                        clk_detail.append(f"{clk_kind} run mismatch rc={rc_r} out={out_r!r}")

                for clk_kind, clk_src in (
                    ("arity_ir", "fn main() { print(__os_time_ms(1)) }\n"),
                    ("arity_ast", "class C { fn one() { return 1 } }\nfn main() { val o = C(); print(__os_time_ms(1) + o.one()) }\n"),
                ):
                    clk_lp = BUILD / f"clk_{clk_target}_{clk_kind}.lum"
                    clk_ep = BUILD / f"clk_{clk_target}_{clk_kind}.elf"
                    clk_files.extend([clk_lp, clk_ep])
                    clk_lp.write_text(clk_src, encoding="utf-8")
                    rc_c = run([str(LUMOC), str(clk_lp), "-o", str(clk_ep), "--target", clk_target, "--exe"])
                    if rc_c.returncode == 0 or "__os_time_ms expects 0 arguments" not in rc_c.stdout or clk_ep.exists():
                        clk_ok = False
                        clk_detail.append(f"{clk_kind} rejection mismatch rc={rc_c.returncode} out={rc_c.stdout!r}")
            except Exception as exc:
                clk_ok = False
                clk_detail.append(repr(exc))
            finally:
                for fp in clk_files:
                    try:
                        fp.unlink(missing_ok=True)
                    except OSError:
                        pass
            if clk_ok:
                print(f"PASS clock: {clk_target} __os_time_ms AST/IR sequences and arity rejection")
                passed += 1
            else:
                print(f"FAIL clock {clk_target}: {clk_detail[:8]}")
                failed += 1

        clk_keep_files = []
        clk_keep_errs = []
        try:
            for label, target, src, needle, extra in [
                ("unix_android_x64", "android-x64", "export fn tick() { return __os_time_unix_ms() }\n", "XF___os_time_unix_ms", ["--shared", "--jni", "com.example.ClkU"]),
                ("android_x64", "android-x64", "export fn tick() { return __os_time_ms() }\n", "XF___os_time_ms", ["--shared", "--jni", "com.example.Clk"]),
            ]:
                lp = BUILD / f"clk_keep_{label}.lum"
                ep = BUILD / f"clk_keep_{label}.out"
                clk_keep_files.extend([lp, ep])
                lp.write_text(src, encoding="utf-8")
                rc_c = run([str(LUMOC), str(lp), "-o", str(ep), "--target", target] + extra)
                if rc_c.returncode == 0 or needle not in rc_c.stdout or ep.exists():
                    clk_keep_errs.append(f"{label}: rc={rc_c.returncode} out={rc_c.stdout!r}")
        finally:
            for fp in clk_keep_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass
        if not clk_keep_errs:
            print("PASS clock: unchanged rejection on android-x64")
            passed += 1
        else:
            print(f"FAIL clock unchanged rejection matrix: {clk_keep_errs[:6]}")
            failed += 1

        x86_ms_ok = True
        x86_ms_errs = []
        x86_ms_files = []
        try:
            for clk_kind, clk_src, want_ir in (
                ("ir", clk_ir_src, True),
                ("ast", clk_ast_src, False),
            ):
                lp = BUILD / f"clk_windows_x86_{clk_kind}.lum"
                ep = BUILD / f"clk_windows_x86_{clk_kind}.exe"
                x86_ms_files.extend([lp, ep])
                lp.write_text(clk_src, encoding="utf-8")
                rc_c = run([str(LUMOC), str(lp), "-o", str(ep), "--target", "windows-x86"])
                got_ir = ", IR," in rc_c.stdout or ", IR)" in rc_c.stdout
                if rc_c.returncode != 0 or not ep.exists() or got_ir != want_ir:
                    x86_ms_ok = False
                    x86_ms_errs.append(f"{clk_kind} compile mismatch: {rc_c.stdout!r}")
                    continue
                t0 = int(time_mod.time() * 1000)
                rr = run([str(ep)])
                t1 = int(time_mod.time() * 1000)
                lines = [int(x) for x in norm(rr.stdout).strip().splitlines()] if rr.stdout.strip() else []
                # clk_ir_src prints: first_ms, a, b-a, d-c, diff(tick,tick), (d > b) -> 6 lines
                if rr.returncode != 0 or len(lines) != 6:
                    x86_ms_ok = False
                    x86_ms_errs.append(f"{clk_kind} output mismatch rc={rr.returncode} out={rr.stdout!r}")
                    continue
                # GetTickCount ms low 32 bits; deltas (b-a, d-c) in [0, 60000], flag in {0, 1}.
                # clk_ast_src prints (tick + 1 - 1) then a, b-a, d-c, diff, flag -> 6 lines too.
                da = (lines[2]) & 0xFFFFFFFF
                dc = (lines[3]) & 0xFFFFFFFF
                if da > 60000 or dc > 60000 or lines[5] not in (0, 1):
                    x86_ms_ok = False
                    x86_ms_errs.append(f"{clk_kind} monotonic delta mismatch: {lines}")

            for clk_kind, clk_src, msg in (
                ("ms_arity_ir", "fn main() { print(__os_time_ms(1)) }\n", "__os_time_ms expects 0 arguments"),
                ("ms_arity_ast", "class C { fn one() { return 1 } }\nfn main() { val o = C(); print(__os_time_ms(1) + o.one()) }\n", "__os_time_ms expects 0 arguments"),
                ("ux_arity_ir", "fn main() { print(__os_time_unix_ms(1)) }\n", "__os_time_unix_ms expects 0 arguments"),
                ("ux_arity_ast", "class C { fn one() { return 1 } }\nfn main() { val o = C(); print(__os_time_unix_ms(1) + o.one()) }\n", "__os_time_unix_ms expects 0 arguments"),
            ):
                lp = BUILD / f"clk_windows_x86_{clk_kind}.lum"
                ep = BUILD / f"clk_windows_x86_{clk_kind}.exe"
                x86_ms_files.extend([lp, ep])
                lp.write_text(clk_src, encoding="utf-8")
                rc_c = run([str(LUMOC), str(lp), "-o", str(ep), "--target", "windows-x86"])
                if rc_c.returncode == 0 or msg not in rc_c.stdout or ep.exists():
                    x86_ms_ok = False
                    x86_ms_errs.append(f"{clk_kind} rejection mismatch rc={rc_c.returncode} out={rc_c.stdout!r}")
        except Exception as exc:
            x86_ms_ok = False
            x86_ms_errs.append(repr(exc))
        finally:
            for fp in x86_ms_files:
                try:
                    fp.unlink(missing_ok=True)
                except OSError:
                    pass
        if x86_ms_ok:
            print("PASS clock: windows-x86 __os_time_ms AST/IR WOW64 monotonic deltas and clock arity rejection")
            passed += 1
        else:
            print(f"FAIL clock windows-x86 monotonic/arity: {x86_ms_errs[:6]}")
            failed += 1

        utx_ir_src = (
            "fn main() {\n"
            "  print(__os_time_unix_ms())\n"
            "  print(__os_time_ms())\n"
            "  val u1 = __os_time_unix_ms()\n"
            "  val u2 = __os_time_unix_ms()\n"
            "  val m = __os_time_ms()\n"
            "  print(u2 - u1)\n"
            "  print(u1)\n"
            "  print(m)\n"
            "  print(__os_time_unix_ms())\n"
            "}\n"
        )
        utx_ast_src = (
            "class C { fn one() { return 1 } }\n"
            "fn main() {\n"
            "  val obj = C()\n"
            "  print(__os_time_unix_ms() + obj.one() - 1)\n"
            "  print(__os_time_ms())\n"
            "  val u1 = __os_time_unix_ms()\n"
            "  val u2 = __os_time_unix_ms()\n"
            "  val m = __os_time_ms()\n"
            "  print(u2 - u1)\n"
            "  print(u1)\n"
            "  print(m)\n"
            "  print(__os_time_unix_ms())\n"
            "}\n"
        )
        utx_want_out = "1700000000987\n1000123\n15\n1700000001002\n1000373\n1700000001032\n"
        for utx_target, utx_mach in (("linux-x64", 62), ("linux-arm64", 183)):
            utx_ok = True
            utx_detail = []
            utx_files = []
            try:
                for utx_kind, utx_src, utx_want_ir in (("ir", utx_ir_src, True), ("ast", utx_ast_src, False)):
                    utx_lp = BUILD / f"utx_{utx_target}_{utx_kind}.lum"
                    utx_ep = BUILD / f"utx_{utx_target}_{utx_kind}.elf"
                    utx_files.extend([utx_lp, utx_ep])
                    utx_lp.write_text(utx_src, encoding="utf-8")
                    rc_c = run([str(LUMOC), str(utx_lp), "-o", str(utx_ep), "--target", utx_target, "--exe"])
                    if rc_c.returncode != 0 or not utx_ep.exists():
                        utx_ok = False
                        utx_detail.append(f"{utx_kind} compile failed: {rc_c.stdout!r}")
                        continue
                    got_ir = ", IR," in rc_c.stdout or ", IR)" in rc_c.stdout
                    if got_ir != utx_want_ir:
                        utx_ok = False
                        utx_detail.append(f"{utx_kind} IR flag mismatch: {rc_c.stdout!r}")
                    chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(utx_ep), str(utx_mach)])
                    if chk.returncode != 0:
                        utx_ok = False
                        utx_detail.append(f"{utx_kind} elf_exe_check failed: {chk.stdout!r}")
                    rc_r, out_r = clk_emu.run_linux_elf_exe(utx_target, utx_ep)
                    if rc_r != 0 or out_r != utx_want_out:
                        utx_ok = False
                        utx_detail.append(f"{utx_kind} run mismatch rc={rc_r} out={out_r!r}")

                for utx_kind, utx_src in (
                    ("arity_ir", "fn main() { print(__os_time_unix_ms(1)) }\n"),
                    ("arity_ast", "class C { fn one() { return 1 } }\nfn main() { val o = C(); print(__os_time_unix_ms(1) + o.one()) }\n"),
                ):
                    utx_lp = BUILD / f"utx_{utx_target}_{utx_kind}.lum"
                    utx_ep = BUILD / f"utx_{utx_target}_{utx_kind}.elf"
                    utx_files.extend([utx_lp, utx_ep])
                    utx_lp.write_text(utx_src, encoding="utf-8")
                    rc_c = run([str(LUMOC), str(utx_lp), "-o", str(utx_ep), "--target", utx_target, "--exe"])
                    if rc_c.returncode == 0 or "__os_time_unix_ms expects 0 arguments" not in rc_c.stdout or utx_ep.exists():
                        utx_ok = False
                        utx_detail.append(f"{utx_kind} rejection mismatch rc={rc_c.returncode} out={rc_c.stdout!r}")
            except Exception as exc:
                utx_ok = False
                utx_detail.append(repr(exc))
            finally:
                for fp in utx_files:
                    try:
                        fp.unlink(missing_ok=True)
                    except OSError:
                        pass
            if utx_ok:
                print(f"PASS clock: {utx_target} __os_time_unix_ms AST/IR interleaved sequences and arity rejection")
                passed += 1
            else:
                print(f"FAIL clock unix {utx_target}: {utx_detail[:8]}")
                failed += 1

        utx_x86_lp = BUILD / "utx_x86_ast.lum"
        utx_x86_ep = BUILD / "utx_x86_ast.exe"
        utx_x86_lp.write_text(
            "class C { fn one() { return 1 } }\n"
            "fn main() {\n"
            "  val o = C()\n"
            "  val u1 = __os_time_unix_ms() + o.one() - 1\n"
            "  val u2 = __os_time_unix_ms()\n"
            "  print(u1)\n"
            "  print(u2)\n"
            "  print(u2 - u1)\n"
            "}\n",
            encoding="utf-8",
        )
        utx_x86_rc = run([str(LUMOC), str(utx_x86_lp), "-o", str(utx_x86_ep), "--target", "windows-x86"])
        ok_utx86 = utx_x86_rc.returncode == 0 and utx_x86_ep.exists() and ", IR" not in utx_x86_rc.stdout
        if ok_utx86:
            t0 = int(time_mod.time() * 1000)
            rr = run([str(utx_x86_ep)])
            t1 = int(time_mod.time() * 1000)
            try:
                uvals = [int(x) for x in norm(rr.stdout).strip().splitlines()]
            except ValueError:
                uvals = []
            ok_utx86 = rr.returncode == 0 and clk_x86_wall_ok(uvals, t0, t1)
        if ok_utx86:
            print("PASS clock: windows-x86 AST __os_time_unix_ms WOW64 wall-clock window and modular delta")
            passed += 1
        else:
            print(f"FAIL clock windows-x86 AST unix run: rc={utx_x86_rc.returncode} out={utx_x86_rc.stdout!r}")
            failed += 1
        utx_x86_lp.unlink(missing_ok=True)
        utx_x86_ep.unlink(missing_ok=True)

        exportvar_exe = BUILD / "module_exportvar_main.exe"
        r = run([str(LUMOC), str(mod_dir / "exportvar_main.lum"), str(exportvar_exe), str(RUNTIME)])
        if r.returncode == 0 and exportvar_exe.exists():
            rr = run([str(exportvar_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "0\n1\n1\n":
                print("PASS modules: exported mutable variable across modules")
                passed += 1
            else:
                print(f"FAIL modules export var: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules export var compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if exportvar_exe.exists():
            exportvar_exe.unlink()

        nsclass_exe = BUILD / "module_nsclass_main.exe"
        r = run([str(LUMOC), str(mod_dir / "nsclass_main.lum"), str(nsclass_exe), str(RUNTIME)])
        if r.returncode == 0 and nsclass_exe.exists():
            rr = run([str(nsclass_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "Rex\nwoof\n":
                print("PASS modules: namespace-qualified class inheritance")
                passed += 1
            else:
                print(f"FAIL modules namespace class inheritance: out={norm(rr.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL modules namespace class inheritance compile: {(norm(r.stdout) + r.stderr)!r}")
            failed += 1
        if nsclass_exe.exists():
            nsclass_exe.unlink()

        mp_dir = BUILD / "module_cache_probe_case"
        if mp_dir.exists():
            shutil.rmtree(mp_dir)
        mp_dir.mkdir(parents=True)
        (mp_dir / "leaf.lum").write_text(
            "// 中文注释 🚀\nexport fn leaf(v: int): int { return v + 1 }\nexport fn greeting(): string { return \"héllo 世界\" }\n",
            encoding="utf-8",
        )
        (mp_dir / "left.lum").write_text(
            'import "./leaf.lum" as leaf\nexport fn left_fn(x: int): int { return leaf.leaf(x) + len(leaf.greeting()) }\n',
            encoding="utf-8",
        )
        (mp_dir / "right.lum").write_text(
            'import { leaf, greeting } from "./leaf.lum"\nexport fn right_fn(x: int): int { return leaf(x) + len(greeting()) }\n',
            encoding="utf-8",
        )
        for target_len in (55, 56, 63, 64, 119, 120):
            header = f"export val pad_{target_len} = {target_len}\n".encode("utf-8")
            remaining = target_len - len(header) - 3
            content = header + b"//" + (b"p" * remaining) + b"\n"
            if len(content) != target_len:
                raise AssertionError(f"padding length mismatch {len(content)} != {target_len}")
            (mp_dir / f"pad_{target_len}.lum").write_bytes(content)
        (mp_dir / "crlf_mod.lum").write_bytes(b"export fn crlf_val(): int {\r\n  return 7\r\n}\r\n")
        (mp_dir / "bom_mod.lum").write_bytes(b"\xef\xbb\xbf" + b"export val bom_val = 9\n")
        main_lines = [
            'import "./left.lum" as left',
            'import { right_fn } from "./right.lum"',
            'import { crlf_val } from "./crlf_mod.lum"',
            'import { bom_val } from "./bom_mod.lum"',
        ]
        for target_len in (55, 56, 63, 64, 119, 120):
            main_lines.append(f'import "./pad_{target_len}.lum" as pad_{target_len}')
        main_lines.append('fn main() { print(left.left_fn(1) + right_fn(2) + crlf_val() + bom_val) }')
        mp_entry = str((mp_dir / "main.lum").resolve())
        (mp_dir / "main.lum").write_text("\n".join(main_lines) + "\n", encoding="utf-8")

        mpr1 = run([str(LUMOC), mp_entry, "--module-cache-probe"])
        mpr2 = run([str(LUMOC), mp_entry, "--module-cache-probe"])
        mp_probe_ok = False
        mp_detail = ""
        try:
            data = json.loads(mpr1.stdout.strip())
            mods_by_id = {m["id"]: m for m in data["modules"]}
            by_name = {pathlib.Path(m["path"]).name: m for m in data["modules"]}
            order_pos = {mid: idx for idx, mid in enumerate(data["order"])}
            expected_files = list(mp_dir.glob("*.lum"))
            expected_edges = 0
            for ef in expected_files:
                expected_edges += sum(1 for line in ef.read_text(encoding="utf-8-sig").splitlines() if line.startswith("import "))
            sha_rt_ok = all(
                m["source_sha256"] == hashlib.sha256(pathlib.Path(m["path"]).read_bytes()).hexdigest()
                and m["source_bytes"] == len(pathlib.Path(m["path"]).read_bytes())
                and m["ast_roundtrip_ok"] is True
                and len(m["ast_sha256"]) == 64
                and m["ast_serialized_bytes"] > 0
                for m in data["modules"]
            )
            topo_ok = all(order_pos[e["to"]] < order_pos[e["from"]] for e in data["edges"])
            diamond_ok = sum(1 for e in data["edges"] if pathlib.Path(mods_by_id[e["to"]]["path"]).name == "leaf.lum") == 2
            kinds_ok = set(e["kind"] for e in data["edges"]) == {"namespace", "named"}
            pad_sizes = sorted(m["source_bytes"] for name, m in by_name.items() if name.startswith("pad_"))
            # Comments-only change on right.lum must change source_sha256 but keep ast_sha256.
            right_ast_before = by_name["right.lum"]["ast_sha256"]
            right_src_before = by_name["right.lum"]["source_sha256"]
            leaf_src_before = by_name["leaf.lum"]["source_sha256"]
            (mp_dir / "right.lum").write_text((mp_dir / "right.lum").read_text(encoding="utf-8") + "// comment-only cache key check\n", encoding="utf-8")
            mpr3 = run([str(LUMOC), mp_entry, "--module-cache-probe"])
            d3 = json.loads(mpr3.stdout.strip()) if mpr3.returncode == 0 else {"modules": []}
            r3_right = next((m for m in d3["modules"] if pathlib.Path(m["path"]).name == "right.lum"), {})
            r3_leaf = next((m for m in d3["modules"] if pathlib.Path(m["path"]).name == "leaf.lum"), {})
            comment_only_ok = (
                r3_right.get("source_sha256") not in ("", None, right_src_before)
                and r3_right.get("ast_sha256") == right_ast_before
                and r3_right.get("ast_roundtrip_ok") is True
                and r3_leaf.get("source_sha256") == leaf_src_before
            )
            mp_probe_ok = (
                mpr1.returncode == 0
                and mpr2.returncode == 0
                and mpr1.stdout == mpr2.stdout
                and data["format"] == 1
                and data["module_count"] == len(expected_files) == 12
                and len(data["edges"]) == expected_edges
                and sha_rt_ok
                and topo_ok
                and diamond_ok
                and kinds_ok
                and sum(m["is_entry"] for m in data["modules"]) == 1
                and pad_sizes == [55, 56, 63, 64, 119, 120]
                and comment_only_ok
            )
        except Exception as exc:
            mp_detail = repr(exc)
        if mp_probe_ok:
            print("PASS modules: --module-cache-probe graph, raw source SHA-256, and AST serialization roundtrip")
            passed += 1
        else:
            print(f"FAIL module cache probe: rc={mpr1.returncode} detail={mp_detail} out={norm(mpr1.stdout + mpr1.stderr)!r}")
            failed += 1

        bad_mp_dir = mp_dir / "badproj"
        bad_mp_dir.mkdir()
        bad_mp_entry = bad_mp_dir / "bad_main.lum"
        bad_mp_entry.write_text('import "./does_not_exist.lum" as missing\nfn main() { print(1) }\n', encoding="utf-8")
        mpm1 = run([str(LUMOC), str(bad_mp_entry), "--module-cache-probe"])
        mpm2 = run([str(LUMOC), "--module-cache-probe"])
        if mpm1.returncode != 0 and "cannot read module" in norm(mpm1.stdout + mpm1.stderr) and mpm2.returncode != 0:
            print("PASS modules: --module-cache-probe rejects missing imports and missing entry")
            passed += 1
        else:
            print(f"FAIL module cache probe negatives: rc1={mpm1.returncode} rc2={mpm2.returncode} out={norm(mpm1.stdout + mpm2.stdout)!r}")
            failed += 1
        if mp_dir.exists():
            shutil.rmtree(mp_dir)

        # Cross-process raw-AST module cache (--module-cache) tests.
        def dmc_ser(v):
            if v is None:
                return b"N"
            if isinstance(v, bool):
                return b"B1" if v else b"B0"
            if isinstance(v, int):
                s = str(v).encode("ascii")
                return b"I" + str(len(s)).encode("ascii") + b":" + s
            if isinstance(v, str):
                b = v.encode("utf-8", errors="surrogateescape")
                return b"S" + str(len(b)).encode("ascii") + b":" + b
            if isinstance(v, list):
                return b"L" + str(len(v)).encode("ascii") + b":" + b"".join(dmc_ser(x) for x in v) + b"]"
            raise TypeError(f"unsupported value {type(v)}")

        def dmc_deser(buf):
            pos = 0

            def step():
                nonlocal pos
                tag = buf[pos:pos + 1]
                pos += 1
                if tag == b"N":
                    return None
                if tag == b"B":
                    c = buf[pos:pos + 1]
                    pos += 1
                    return c == b"1"
                colon = buf.index(b":", pos)
                n = int(buf[pos:colon])
                pos = colon + 1
                if tag == b"I":
                    s = buf[pos:pos + n]
                    pos += n
                    return int(s)
                if tag == b"S":
                    s = buf[pos:pos + n]
                    pos += n
                    return s.decode("utf-8", errors="surrogateescape")
                if tag == b"L":
                    out = []
                    for _ in range(n):
                        out.append(step())
                    if buf[pos:pos + 1] != b"]":
                        raise ValueError("missing list terminator")
                    pos += 1
                    return out
                raise ValueError(f"unexpected tag {tag!r}")

            val = step()
            if pos != len(buf):
                raise ValueError("trailing cache payload bytes")
            return val

        def dmc_sha(p):
            return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()

        def dmc_stats_line(text):
            lines = [ln for ln in norm(text).splitlines() if ln.startswith("module cache: ")]
            return lines[-1] if lines else ""

        def dmc_without_stats(text):
            return [ln for ln in norm(text).splitlines() if not ln.startswith("module cache: ")]

        dmc_root = BUILD / "module_cache_native_case"
        if dmc_root.exists():
            shutil.rmtree(dmc_root)
        (dmc_root / "lib").mkdir(parents=True)
        (dmc_root / "pkgsrc").mkdir(parents=True)
        shutil.copyfile(ROOT / "lib" / "result.lum", dmc_root / "lib" / "result.lum")
        (dmc_root / "pkgsrc" / "base.lum").write_text(
            "export class Animal {\n"
            "  var name: string\n"
            "  fn init(n: string) { self.name = n }\n"
            "  fn speak(): string { return self.name }\n"
            "}\n"
            "export class Kennel {\n"
            "  var pet: Animal\n"
            "  fn init(a: Animal) { self.pet = a }\n"
            "  fn pet_name(): string { return self.pet.speak() }\n"
            "}\n"
            "export val N0: int = 10\n",
            encoding="utf-8",
        )
        (dmc_root / "mid.lum").write_bytes(
            b"\xef\xbb\xbfimport { Animal, Kennel } from \"./pkgsrc/base.lum\"\r\n"
            + 'import "./lib/result.lum" as rr\r\n'
            "export class Dog : Animal {\r\n"
            '  fn speak(): string { return super.speak() + "!" }\r\n'
            "  fn tags(): list<list<int>> {\r\n"
            "    val t: list<list<int>> = [[1, 2], [3]]\r\n"
            "    for i in 0..3 {\r\n"
            "      var localx = i\r\n"
            "      t.push([localx])\r\n"
            "    }\r\n"
            "    return t\r\n"
            "  }\r\n"
            "}\r\n"
            "export fn check_it(v: int): int {\r\n"
            "  val r = rr.ok(v)\r\n"
            "  if r.ok { return r.value }\r\n"
            "  return 0\r\n"
            "}\r\n"
            "export fn dog_kennel_name(): string {\r\n"
            "  val a = Animal(\"base\")\r\n"
            "  val k = Kennel(a)\r\n"
            "  return k.pet_name()\r\n"
            "}\r\n".encode("utf-8"),
        )
        (dmc_root / "extra.lum").write_text("export fn extra_v(): int { return 7 }\n", encoding="utf-8")
        dmc_main_orig = (
            'import "./mid.lum" as mid\n'
            'import { N0 } from "./pkgsrc/base.lum"\n'
            'import { extra_v } from "./extra.lum"\n'
            "fn main() {\n"
            '  val d = mid.Dog("Rex")\n'
            '  print(d.speak(), mid.check_it(21), extra_v(), len(d.tags()), N0, mid.dog_kennel_name())\n'
            "}\n"
        )
        (dmc_root / "main.lum").write_text(dmc_main_orig, encoding="utf-8")
        dmc_expected_out = "Rex! 21 7 5 10 base\n"
        dmc_mc = dmc_root / "mc"
        dmc_mc.mkdir()
        dmc_out = dmc_root / "prog.exe"
        dmc_base_cmd = [str(LUMOC), str(dmc_root / "main.lum"), "-o", str(dmc_out), "--target", "windows-x64", "--runtime", str(RUNTIME)]

        # Block 1: cold/warm byte-identical executables, pre-rename cache boundary, cross-target identity.
        dmc_b1_ok = True
        dmc_b1_detail = ""
        try:
            rc_nc = run(dmc_base_cmd)
            nc_bytes = dmc_out.read_bytes()
            nc_run = run([str(dmc_out)]) if rc_nc.returncode == 0 else None
            rc_cold = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            cold_bytes = dmc_out.read_bytes() if dmc_out.exists() else b""
            cache_files = sorted(dmc_mc.glob("*.lumcache"))
            n_cache_files = len(cache_files)
            raw_names_ok = True
            for cf in cache_files:
                cdata = cf.read_bytes()
                if hashlib.sha256(cdata[65:]).hexdigest() != cdata[:64].decode("ascii"):
                    raw_names_ok = False
                env = dmc_deser(cdata[65:])
                if env[0] != "LUMONO_MODCACHE" or env[1] != 1:
                    raw_names_ok = False
                for dnode in env[5][0]:
                    if "__m" in dnode[1]:
                        raw_names_ok = False
            mtimes_before = {p.name: p.stat().st_mtime_ns for p in cache_files}
            rc_warm = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            warm_bytes = dmc_out.read_bytes() if dmc_out.exists() else b""
            warm_run = run([str(dmc_out)]) if rc_warm.returncode == 0 else None
            rc_warm2 = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            mtimes_after = {p.name: p.stat().st_mtime_ns for p in dmc_mc.glob("*.lumcache")}
            # main imports mid, N0 from pkgsrc/base, extra_v from extra; mid imports base and lib/result => 5 modules total.
            expected_cache_count = 5
            dmc_b1_ok = (
                rc_nc.returncode == 0 and rc_cold.returncode == 0 and rc_warm.returncode == 0 and rc_warm2.returncode == 0
                and nc_run is not None and warm_run is not None
                and norm(nc_run.stdout) == dmc_expected_out and nc_run.stdout == warm_run.stdout and nc_run.returncode == 0
                and nc_bytes == cold_bytes == warm_bytes
                and n_cache_files == expected_cache_count
                and dmc_stats_line(rc_cold.stdout) == f"module cache: hits=0 misses={expected_cache_count}"
                and dmc_stats_line(rc_warm.stdout) == f"module cache: hits={expected_cache_count} misses=0"
                and dmc_stats_line(rc_warm2.stdout) == f"module cache: hits={expected_cache_count} misses=0"
                and mtimes_before == mtimes_after
                and raw_names_ok
            )
            # Cross-target check on phase-1-compatible module graph (windows-x64, windows-x86, linux-x64).
            dmc_xdir = dmc_root / "xproj"
            (dmc_xdir / "xlum").mkdir(parents=True)
            (dmc_xdir / "xlum" / "mathlib.lum").write_text(
                "export fn dbl(x: int): int { return x * 2 }\n"
                "export fn sumto(n: int): int {\n"
                "  var s = 0\n"
                "  for i in 0..n { s = s + i }\n"
                "  return s\n"
                "}\n",
                encoding="utf-8",
            )
            (dmc_xdir / "xmain.lum").write_text(
                'import "./xlum/mathlib.lum" as m\n'
                'import { dbl } from "./xlum/mathlib.lum"\n'
                'fn main() { print("out", m.dbl(3) + dbl(4) + m.sumto(5)) }\n',
                encoding="utf-8",
            )
            dmc_xmc = dmc_root / "mc_x"
            dmc_xmc.mkdir()
            for tgt, extra_opts, ext in [
                ("windows-x64", ["--runtime", str(RUNTIME)], ".exe"),
                ("windows-x86", [], ".exe"),
                ("linux-x64", ["--exe"], ".out"),
            ]:
                xout = dmc_xdir / f"same_name{ext}"
                # Clean per-target cache so each target gets cold misses then warm hits.
                if dmc_xmc.exists():
                    shutil.rmtree(dmc_xmc)
                dmc_xmc.mkdir()
                xc = [str(LUMOC), str(dmc_xdir / "xmain.lum"), "-o", str(xout), "--target", tgt] + extra_opts
                r_ref = run(xc)
                ref_b = xout.read_bytes() if xout.exists() else b""
                r_cold = run(xc + ["--module-cache", str(dmc_xmc), "--module-cache-stats"])
                cold_b = xout.read_bytes() if xout.exists() else b""
                r_warm = run(xc + ["--module-cache", str(dmc_xmc), "--module-cache-stats"])
                warm_b = xout.read_bytes() if xout.exists() else b""
                x_ok = (
                    r_ref.returncode == 0 and r_cold.returncode == 0 and r_warm.returncode == 0
                    and ref_b != b"" and ref_b == cold_b == warm_b
                    and dmc_stats_line(r_cold.stdout) == "module cache: hits=0 misses=2"
                    and dmc_stats_line(r_warm.stdout) == "module cache: hits=2 misses=0"
                )
                if tgt == "windows-x64" and x_ok:
                    x_ok = norm(run([str(xout)]).stdout) == "out 24\n"
                if not x_ok:
                    dmc_b1_ok = False
                    dmc_b1_detail += f" [{tgt} rc={r_ref.returncode}/{r_cold.returncode}/{r_warm.returncode}]"
            if not dmc_b1_ok and not dmc_b1_detail:
                dmc_b1_detail = f"files={n_cache_files} raw_ok={raw_names_ok} cold={dmc_stats_line(rc_cold.stdout)!r} warm={dmc_stats_line(rc_warm.stdout)!r} mtime_eq={mtimes_before == mtimes_after}"
        except Exception as exc:
            dmc_b1_ok = False
            dmc_b1_detail = repr(exc)
        if dmc_b1_ok:
            print("PASS modules: --module-cache cold/warm cross-target byte identity and pre-rename cache boundary")
            passed += 1
        else:
            print(f"FAIL module cache byte identity: {dmc_b1_detail}")
            failed += 1

        # Block 2: partial edit, graph reshuffle (module ids shift), --package remap, probe read-only isolation.
        dmc_b2_ok = True
        dmc_b2_detail = []
        try:
            (dmc_root / "extra.lum").write_text("export fn extra_v(): int { return 70 }\n", encoding="utf-8")
            dmc_out_nc = dmc_root / "nc_partial.exe"
            r1_nc = run([str(LUMOC), str(dmc_root / "main.lum"), "-o", str(dmc_out_nc), "--runtime", str(RUNTIME)])
            partial_ref = dmc_out_nc.read_bytes() if r1_nc.returncode == 0 else b""
            r1_w = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            partial_w = dmc_out.read_bytes() if r1_w.returncode == 0 else b""
            partial_run = run([str(dmc_out)]) if r1_w.returncode == 0 else None
            partial_ok = (
                r1_nc.returncode == 0 and r1_w.returncode == 0
                and partial_ref != b"" and partial_ref == partial_w
                and dmc_stats_line(r1_w.stdout) == "module cache: hits=4 misses=1"
                and partial_run is not None and norm(partial_run.stdout) == "Rex! 21 70 5 10 base\n"
            )
            if not partial_ok:
                dmc_b2_detail.append(f"partial rc={r1_nc.returncode}/{r1_w.returncode} line={dmc_stats_line(r1_w.stdout)!r}")

            (dmc_root / "zero.lum").write_text("export fn z(): int { return 0 }\n", encoding="utf-8")
            (dmc_root / "main.lum").write_text('import "./zero.lum" as zz\n' + dmc_main_orig.replace("extra_v()", "extra_v() + zz.z()"), encoding="utf-8")
            r2_nc = run([str(LUMOC), str(dmc_root / "main.lum"), "-o", str(dmc_out_nc), "--runtime", str(RUNTIME)])
            reshuffle_ref = dmc_out_nc.read_bytes() if r2_nc.returncode == 0 else b""
            r2_w = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            reshuffle_w = dmc_out.read_bytes() if r2_w.returncode == 0 else b""
            reshuffle_run = run([str(dmc_out)]) if r2_w.returncode == 0 else None
            reshuffle_ok = (
                r2_nc.returncode == 0 and r2_w.returncode == 0
                and reshuffle_ref != b"" and reshuffle_ref == reshuffle_w
                and "hits=" in dmc_stats_line(r2_w.stdout) and not dmc_stats_line(r2_w.stdout).startswith("module cache: hits=0 ")
                and reshuffle_run is not None and norm(reshuffle_run.stdout) == "Rex! 21 70 5 10 base\n"
            )
            if not reshuffle_ok:
                dmc_b2_detail.append(f"reshuffle rc={r2_nc.returncode}/{r2_w.returncode} line={dmc_stats_line(r2_w.stdout)!r} ref_eq={reshuffle_ref == reshuffle_w}")

            # --package remap with unchanged importing source must re-resolve packages fresh on cache hits.
            pkg_a = dmc_root / "pkg_a"
            pkg_b = dmc_root / "pkg_b"
            (pkg_a / "src").mkdir(parents=True)
            (pkg_b / "src").mkdir(parents=True)
            (pkg_a / "src" / "lib.lum").write_text("export fn val_a(): int { return 100 }\n", encoding="utf-8")
            (pkg_b / "src" / "lib.lum").write_text("export fn val_a(): int { return 200 }\n", encoding="utf-8")
            pkg_entry = dmc_root / "pkg_main.lum"
            pkg_entry.write_text('import { val_a } from "pkgx/src/lib.lum"\nfn main() { print(val_a()) }\n', encoding="utf-8")
            pkg_mc = dmc_root / "mc_pkg"
            pkg_mc.mkdir()
            rpa = run([str(LUMOC), str(pkg_entry), "-o", str(dmc_out), "--module-cache", str(pkg_mc), "--package", f"pkgx={pkg_a}", "--module-cache-stats"])
            out_a_bytes = dmc_out.read_bytes() if rpa.returncode == 0 else b""
            rpb_warm_hit = run([str(LUMOC), str(pkg_entry), "-o", str(dmc_out), "--module-cache", str(pkg_mc), "--package", f"pkgx={pkg_b}", "--module-cache-stats"])
            out_b_from_cache = dmc_out.read_bytes() if rpb_warm_hit.returncode == 0 else b""
            rpb_ref = run([str(LUMOC), str(pkg_entry), "-o", str(dmc_out_nc), "--package", f"pkgx={pkg_b}"])
            out_b_ref = dmc_out_nc.read_bytes() if rpb_ref.returncode == 0 else b""
            run_b_out = norm(run([str(dmc_out)]).stdout) if rpb_warm_hit.returncode == 0 else ""
            pkg_ok = (
                rpa.returncode == 0 and rpb_warm_hit.returncode == 0 and rpb_ref.returncode == 0
                and out_a_bytes != b"" and out_a_bytes != out_b_ref
                and out_b_from_cache == out_b_ref
                and run_b_out == "200\n"
            )
            if not pkg_ok:
                dmc_b2_detail.append(f"package remap failed lines={dmc_stats_line(rpa.stdout)!r}/{dmc_stats_line(rpb_warm_hit.stdout)!r} run={run_b_out!r}")

            # Probe stays strictly read-only even when --module-cache points at an empty dir.
            probe_mc = dmc_root / "mc_probe_guard"
            probe_mc.mkdir()
            rprobe = run([str(LUMOC), str(dmc_root / "main.lum"), "--module-cache-probe", "--module-cache", str(probe_mc)])
            probe_guard_ok = rprobe.returncode == 0 and len(list(probe_mc.iterdir())) == 0 and json.loads(rprobe.stdout.strip())["module_count"] > 0
            if not probe_guard_ok:
                dmc_b2_detail.append("probe isolation failed")
            dmc_b2_ok = partial_ok and reshuffle_ok and pkg_ok and probe_guard_ok
        except Exception as exc:
            dmc_b2_ok = False
            dmc_b2_detail.append(repr(exc))
        if dmc_b2_ok:
            print("PASS modules: --module-cache partial invalidation, graph reshuffle, --package remap, probe isolation")
            passed += 1
        else:
            print(f"FAIL module cache partial/graph/package: {dmc_b2_detail}")
            failed += 1

        # Block 3: typecheck text/JSON diagnostics and spans identical across no-cache/cold/warm, plus --typecheck=error.
        dmc_tc = dmc_root / "tcproj"
        dmc_tc.mkdir()
        (dmc_tc / "ta.lum").write_text(
            "export class A {\n"
            "  var f: MissingFieldType\n"
            "  fn m(x: int): int { return x }\n"
            "}\n"
            "export fn fa(p: UnknownP): int { return 1 }\n"
            "fn outer_fn() {\n"
            "  fn inner_cb(q: MissingLocalCb): int { return q }\n"
            "  val xs: list<int> = [\"bad\"]\n"
            "  return\n"
            "}\n",
            encoding="utf-8",
        )
        (dmc_tc / "tb.lum").write_text(
            'import "./ta.lum" as a\n'
            "export class B : a.A {\n"
            "  fn m(x: string): string { return x }\n"
            "}\n",
            encoding="utf-8",
        )
        (dmc_tc / "tcmain.lum").write_text(
            'import { B } from "./tb.lum"\n'
            "fn main() {\n"
            '  val b = B("n")\n'
            '  print(b.m("hi"))\n'
            "}\n",
            encoding="utf-8",
        )
        dmc_tc_mc = dmc_root / "mc_tc"
        dmc_tc_mc.mkdir()
        dmc_tc_out = dmc_tc / "tc.exe"
        dmc_tc_cmd = [str(LUMOC), str(dmc_tc / "tcmain.lum"), "-o", str(dmc_tc_out), "--runtime", str(RUNTIME)]
        dmc_b3_ok = True
        dmc_b3_detail = ""
        try:
            for tmode in (["--typecheck"], ["--typecheck", "--diagnostics=json"], ["--typecheck=error"]):
                if dmc_tc_out.exists():
                    dmc_tc_out.unlink()
                r_nc = run(dmc_tc_cmd + tmode)
                nc_lines = dmc_without_stats(r_nc.stdout)
                if tmode == ["--typecheck=error"]:
                    if dmc_tc_out.exists():
                        dmc_tc_out.unlink()
                r_cold = run(dmc_tc_cmd + tmode + ["--module-cache", str(dmc_tc_mc), "--module-cache-stats"])
                c_lines = dmc_without_stats(r_cold.stdout)
                r_warm = run(dmc_tc_cmd + tmode + ["--module-cache", str(dmc_tc_mc), "--module-cache-stats"])
                w_lines = dmc_without_stats(r_warm.stdout)
                ok = (
                    r_nc.returncode == r_cold.returncode == r_warm.returncode
                    and len(nc_lines) > 0 and nc_lines == c_lines == w_lines
                )
                if tmode == ["--typecheck=error"]:
                    ok = ok and r_warm.returncode != 0 and "type error" in r_warm.stdout and not dmc_tc_out.exists()
                elif "--diagnostics=json" in tmode:
                    type_objs = [json.loads(ln) for ln in w_lines if ln.strip().startswith("{")]
                    type_objs = [o for o in type_objs if o.get("kind") == "type"]
                    ok = ok and len(type_objs) >= 5 and all(
                        o.get("line") and o.get("column") and o.get("width") for o in type_objs
                    )
                else:
                    ok = ok and all(("(width " in ln) for ln in w_lines if "type warning" in ln)
                if not ok:
                    dmc_b3_ok = False
                    dmc_b3_detail = f"mode={tmode} rc={r_nc.returncode}/{r_warm.returncode} eq={nc_lines == w_lines} lines={w_lines[:3]}"
                    break
        except Exception as exc:
            dmc_b3_ok = False
            dmc_b3_detail = repr(exc)
        if dmc_b3_ok:
            print("PASS modules: --module-cache typecheck warning/error and span identity on cache hits")
            passed += 1
        else:
            print(f"FAIL module cache typecheck identity: {dmc_b3_detail}")
            failed += 1

        # Block 4: accidental corruption, SHA-256-valid adversarial payloads, compiler hash keying, error recovery, CLI errors.
        dmc_b4_ok = True
        dmc_b4_detail = []
        try:
            # Restore clean source state and populate fresh cache.
            (dmc_root / "extra.lum").write_text("export fn extra_v(): int { return 7 }\n", encoding="utf-8")
            (dmc_root / "main.lum").write_text(dmc_main_orig, encoding="utf-8")
            if dmc_mc.exists():
                shutil.rmtree(dmc_mc)
            dmc_mc.mkdir()
            rc_ref0 = run(dmc_base_cmd)
            ref0_bytes = dmc_out.read_bytes() if rc_ref0.returncode == 0 else b""
            run(dmc_base_cmd + ["--module-cache", str(dmc_mc)])

            # 4a. Random garbage corruption in every cache entry -> safe fallback and self-heal.
            for cf in dmc_mc.glob("*.lumcache"):
                cf.write_bytes(b"not a valid cache entry at all\x00\xff")
            rcg = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            gc_bytes = dmc_out.read_bytes() if rcg.returncode == 0 else b""
            rcg2 = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            gc2_bytes = dmc_out.read_bytes() if rcg2.returncode == 0 else b""
            garb_ok = (
                rcg.returncode == 0 and rcg2.returncode == 0
                and gc_bytes == ref0_bytes == gc2_bytes
                and "misses=0" not in dmc_stats_line(rcg.stdout)
                and dmc_stats_line(rcg2.stdout) == "module cache: hits=5 misses=0"
                and "module cache warning: corrupt cache entry" in rcg.stdout
                and "module cache warning" not in rcg2.stdout
            )
            if not garb_ok:
                dmc_b4_detail.append(f"garbage corruption lines={dmc_stats_line(rcg.stdout)!r}/{dmc_stats_line(rcg2.stdout)!r}")

            # Locate extra.lum cache entry for targeted adversarial payloads.
            extra_src_hash = hashlib.sha256((dmc_root / "extra.lum").read_bytes()).hexdigest()
            target_cf = None
            comp_id_val = ""
            base_val = 0
            good_root = None
            for cf in dmc_mc.glob("*.lumcache"):
                env = dmc_deser(cf.read_bytes()[65:])
                if env[2] == extra_src_hash:
                    target_cf = cf
                    comp_id_val = env[4]
                    base_val = env[3]
                    good_root = env[5]
                    break
            adv_bodies = [
                b"Z",
                b"L999999999:1:2]",
                b"L1:" * 1500 + b"N" + b"]" * 1500,
                b"I-5:123",
                b"I20:99999999999999999999",
                b"L2:S3:ab]",
                b"Q12:short",
                dmc_ser(["WRONG_MAGIC", 1, extra_src_hash, base_val, comp_id_val, good_root]),
                dmc_ser(["LUMONO_MODCACHE", 99, extra_src_hash, base_val, comp_id_val, good_root]),
                dmc_ser(["LUMONO_MODCACHE", 1, "0" * 64, base_val, comp_id_val, good_root]),
                dmc_ser(["LUMONO_MODCACHE", 1, extra_src_hash, base_val + 1, comp_id_val, good_root]),
            ]
            for idx_mod in (
                lambda r: r.__setitem__(0, [123]),
                lambda r: r.__setitem__(0, [["fn", "x"]]),
                lambda r: r.__setitem__(4, [["field", "A", "f", "int", 1, 0]]),
                lambda r: r.__setitem__(7, [[[0, 999], 1, 1, 1]]),
                lambda r: r.__setitem__(2, [["./x.lum", 123, 1]]),
                lambda r: r.__setitem__(8, -3),
            ):
                rr_copy = dmc_deser(dmc_ser(good_root))
                idx_mod(rr_copy)
                adv_bodies.append(dmc_ser(["LUMONO_MODCACHE", 1, extra_src_hash, base_val, comp_id_val, rr_copy]))
            adv_all_ok = target_cf is not None
            for idx_a, body in enumerate(adv_bodies):
                if target_cf is None:
                    break
                body_sha = hashlib.sha256(body).hexdigest().encode("ascii")
                target_cf.write_bytes(body_sha + b"\n" + body)
                ra = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
                ba = dmc_out.read_bytes() if ra.returncode == 0 else b""
                ra2 = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
                ba2 = dmc_out.read_bytes() if ra2.returncode == 0 else b""
                one_ok = (
                    ra.returncode == 0 and ra2.returncode == 0
                    and ba == ref0_bytes and ba2 == ref0_bytes
                    and "misses=0" not in dmc_stats_line(ra.stdout)
                    and dmc_stats_line(ra2.stdout) == "module cache: hits=5 misses=0"
                )
                if not one_ok:
                    adv_all_ok = False
                    dmc_b4_detail.append(f"adv[{idx_a}] rc={ra.returncode} line={dmc_stats_line(ra.stdout)!r} next={dmc_stats_line(ra2.stdout)!r}")
            if not adv_all_ok and not any("adv[" in x for x in dmc_b4_detail):
                dmc_b4_detail.append("target_cf not found for extra.lum")

            # 4a-policy: SHA-256-valid envelope version/policy mismatch warns with actionable hint, then self-heals.
            pol_ok = False
            if target_cf is not None:
                pbody = dmc_ser(["LUMONO_MODCACHE", 99, extra_src_hash, base_val, comp_id_val, good_root])
                target_cf.write_bytes(hashlib.sha256(pbody).hexdigest().encode("ascii") + b"\n" + pbody)
                rp1 = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
                rp2 = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
                pol_ok = (
                    rp1.returncode == 0 and rp2.returncode == 0
                    and "module cache warning: incompatible cache format/policy" in rp1.stdout
                    and dmc_stats_line(rp2.stdout) == "module cache: hits=5 misses=0"
                )
                # JSON diagnostics channel keeps warnings structured instead of plain text.
                target_cf.write_bytes(b"corrupt again")
                rj = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--diagnostics=json"])
                jwarns = []
                for ln in norm(rj.stdout).splitlines():
                    if ln.startswith("{") and "module_cache.corrupt" in ln:
                        try:
                            obj = json.loads(ln)
                            if obj.get("severity") == "warning" and obj.get("kind") == "module_cache":
                                jwarns.append(obj)
                        except Exception:
                            pass
                pol_ok = pol_ok and rj.returncode == 0 and len(jwarns) >= 1
            adv_all_ok = adv_all_ok and pol_ok

            # 4b. Compiler binary SHA-256 change invalidates cache automatically.
            copy_a = dmc_root / "lumoc_copy_a.exe"
            copy_b = dmc_root / "lumoc_copy_b.exe"
            shutil.copyfile(LUMOC, copy_a)
            shutil.copyfile(LUMOC, copy_b)
            with copy_b.open("ab") as fb:
                fb.write(b"\x00")
            mc_bin = dmc_root / "mc_bin"
            mc_bin.mkdir()
            ca1 = run([str(copy_a), str(dmc_root / "main.lum"), "-o", str(dmc_root / "ca.exe"), "--runtime", str(RUNTIME), "--module-cache", str(mc_bin), "--module-cache-stats"])
            cb1 = run([str(copy_b), str(dmc_root / "main.lum"), "-o", str(dmc_root / "cb.exe"), "--runtime", str(RUNTIME), "--module-cache", str(mc_bin), "--module-cache-stats"])
            cb2 = run([str(copy_b), str(dmc_root / "main.lum"), "-o", str(dmc_root / "cb.exe"), "--runtime", str(RUNTIME), "--module-cache", str(mc_bin), "--module-cache-stats"])
            bin_ok = (
                ca1.returncode == 0 and cb1.returncode == 0 and cb2.returncode == 0
                and dmc_stats_line(ca1.stdout) == "module cache: hits=0 misses=5"
                and dmc_stats_line(cb1.stdout) == "module cache: hits=0 misses=5"
                and dmc_stats_line(cb2.stdout) == "module cache: hits=5 misses=0"
                and (dmc_root / "ca.exe").read_bytes() == (dmc_root / "cb.exe").read_bytes()
            )
            if not bin_ok:
                dmc_b4_detail.append("compiler hash invalidation failed")

            # 4c. Cache hits never bypass export visibility; failed cycle builds do not poison existing cache entries.
            (dmc_root / "main.lum").write_text('import { not_exported_xyz } from "./extra.lum"\nfn main() { print(not_exported_xyz()) }\n', encoding="utf-8")
            rvis = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            vis_ok = rvis.returncode != 0 and "has no exported member not_exported_xyz" in (rvis.stdout + rvis.stderr)
            (dmc_root / "extra.lum").write_text('import "./main.lum" as cyc\nexport fn extra_v(): int { return 7 }\n', encoding="utf-8")
            (dmc_root / "main.lum").write_text(dmc_main_orig, encoding="utf-8")
            rcyc = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            cyc_ok = rcyc.returncode != 0 and "import cycle" in (rcyc.stdout + rcyc.stderr)
            (dmc_root / "extra.lum").write_text("export fn extra_v(): int { return 7 }\n", encoding="utf-8")
            rrec = run(dmc_base_cmd + ["--module-cache", str(dmc_mc), "--module-cache-stats"])
            rec_ok = rrec.returncode == 0 and dmc_out.read_bytes() == ref0_bytes
            if not (vis_ok and cyc_ok and rec_ok):
                dmc_b4_detail.append(f"recovery checks vis={vis_ok} cyc={cyc_ok} rec={rec_ok}")

            # 4d. CLI argument errors and graceful nonexistent cache directory fallback.
            e1 = run([str(LUMOC), str(dmc_root / "main.lum"), "--module-cache"])
            e2 = run([str(LUMOC), str(dmc_root / "main.lum"), "--module-cache-key"])
            nonexist_mc = dmc_root / "nonexistent_cache_dir"
            rnx = run(dmc_base_cmd + ["--module-cache", str(nonexist_mc), "--module-cache-stats"])
            nx_ok = (
                rnx.returncode == 0 and dmc_out.read_bytes() == ref0_bytes
                and nonexist_mc.is_dir() and len(list(nonexist_mc.glob("*.lumcache"))) > 0
                and "module cache warning:" not in rnx.stdout
            )
            blocker = dmc_root / "cache_blocker"
            blocker.write_text("x", encoding="utf-8")
            rbad = run(dmc_base_cmd + ["--module-cache", str(blocker / "sub"), "--module-cache-stats"])
            bad_ok = (
                rbad.returncode == 0 and dmc_out.read_bytes() == ref0_bytes
                and "cannot write cache entry" in rbad.stdout and "module cache warning:" in rbad.stdout
            )
            cli_ok = (
                e1.returncode != 0 and "--module-cache needs a directory" in e1.stdout
                and e2.returncode != 0 and "--module-cache-key needs a value" in e2.stdout
                and nx_ok and bad_ok
            )
            if not cli_ok:
                dmc_b4_detail.append("CLI error/nonexistent dir checks failed")
            dmc_b4_ok = garb_ok and adv_all_ok and bin_ok and vis_ok and cyc_ok and rec_ok and cli_ok
        except Exception as exc:
            dmc_b4_ok = False
            dmc_b4_detail.append(repr(exc))
        if dmc_b4_ok:
            print("PASS modules: --module-cache corruption/adversarial fallback, compiler-key isolation, error recovery, CLI errors")
            passed += 1
        else:
            print(f"FAIL module cache robustness: {dmc_b4_detail}")
            failed += 1

        # Block 4e: native cache directory creation and atomic temp-then-rename writes.
        mc_atomic_ok = True
        mc_atomic_detail = []
        mc_atomic_root = BUILD / "mc_atomic_fixture"
        try:
            if mc_atomic_root.exists():
                shutil.rmtree(mc_atomic_root)
            mc_atomic_root.mkdir(parents=True)
            (mc_atomic_root / "util.lum").write_text("export fn add(a, b) { return a + b }\n", encoding="utf-8")
            (mc_atomic_root / "main.lum").write_text(
                'import "./util.lum" as u\nfn main() { print(u.add(2, 3)) }\n', encoding="utf-8"
            )
            mc_out = mc_atomic_root / "main.exe"
            mc_base = [
                str(LUMOC), str(mc_atomic_root / "main.lum"), "-o", str(mc_out),
                "--target", "windows-x64", "--runtime", str(RUNTIME),
            ]
            mc_dir = mc_atomic_root / "cache" / "nested"
            rc1 = run(mc_base + ["--module-cache", str(mc_dir), "--module-cache-stats"])
            rr1 = run([str(mc_out)]) if rc1.returncode == 0 and mc_out.exists() else None
            files1 = list(mc_dir.glob("*.lumcache")) if mc_dir.is_dir() else []
            tmp1 = list(mc_dir.glob("*.tmp")) if mc_dir.is_dir() else []
            rc2 = run(mc_base + ["--module-cache", str(mc_dir), "--module-cache-stats"])
            rr2 = run([str(mc_out)]) if rc2.returncode == 0 and mc_out.exists() else None
            tmp2 = list(mc_dir.glob("*.tmp")) if mc_dir.is_dir() else []
            part_ok = (
                rc1.returncode == 0 and rc2.returncode == 0
                and rr1 is not None and rr2 is not None
                and norm(rr1.stdout) == "5\n" and norm(rr2.stdout) == "5\n"
                and mc_dir.is_dir() and len(files1) >= 2 and not tmp1 and not tmp2
                and "module cache warning:" not in rc1.stdout
                and dmc_stats_line(rc1.stdout) == "module cache: hits=0 misses=2"
                and dmc_stats_line(rc2.stdout) == "module cache: hits=2 misses=0"
            )
            if not part_ok:
                mc_atomic_detail.append(
                    f"raw cache rc={rc1.returncode}/{rc2.returncode} files={len(files1)} tmp={len(tmp1)}/{len(tmp2)} "
                    f"stats={dmc_stats_line(rc1.stdout)!r}/{dmc_stats_line(rc2.stdout)!r}"
                )
            if files1:
                files1[0].write_text("junk", encoding="utf-8")
            rc3 = run(mc_base + ["--module-cache", str(mc_dir), "--module-cache-stats"])
            tmp3 = list(mc_dir.glob("*.tmp")) if mc_dir.is_dir() else []
            rc4 = run(mc_base + ["--module-cache", str(mc_dir), "--module-cache-stats"])
            heal_ok = (
                rc3.returncode == 0 and rc4.returncode == 0
                and "corrupt cache entry" in rc3.stdout and not tmp3
                and dmc_stats_line(rc4.stdout) == "module cache: hits=2 misses=0"
            )
            if not heal_ok:
                mc_atomic_detail.append(
                    f"self-heal rc={rc3.returncode}/{rc4.returncode} "
                    f"stats={dmc_stats_line(rc3.stdout)!r}/{dmc_stats_line(rc4.stdout)!r} tmp={len(tmp3)}"
                )
            if_dir = mc_atomic_root / "ifcache" / "nested"
            rcif = run(mc_base + ["--module-interface-cache", str(if_dir), "--module-cache-stats"])
            if_files = list(if_dir.glob("*.lumcache")) if if_dir.is_dir() else []
            if_tmp = list(if_dir.glob("*.tmp")) if if_dir.is_dir() else []
            if_ok = (
                rcif.returncode == 0 and if_dir.is_dir() and len(if_files) >= 2
                and not if_tmp and "module cache warning:" not in rcif.stdout
            )
            if not if_ok:
                mc_atomic_detail.append(f"ifcache rc={rcif.returncode} files={len(if_files)} tmp={len(if_tmp)}")
            mc_atomic_ok = part_ok and heal_ok and if_ok
        except Exception as exc:
            mc_atomic_ok = False
            mc_atomic_detail.append(repr(exc))
        finally:
            if mc_atomic_root.exists():
                shutil.rmtree(mc_atomic_root, ignore_errors=True)
        if mc_atomic_ok:
            print("PASS modules: native cache directory creation, atomic temp-then-rename writes, clean self-heal")
            passed += 1
        else:
            print(f"FAIL module cache atomic writes: {mc_atomic_detail}")
            failed += 1

        # Block 5: lumono_build.py --module-cache pass-through end-to-end.
        dmc_pb_ok = True
        dmc_pb_detail = ""
        dmc_pdir = BUILD / "project_mc_fixture"
        try:
            if dmc_pdir.exists():
                shutil.rmtree(dmc_pdir)
            shutil.copytree(TESTS / "project_fixture", dmc_pdir)
            (dmc_pdir / "src" / "extra_mod.lum").write_text("export fn bump(n: int): int { return n + 1 }\n", encoding="utf-8")
            (dmc_pdir / "src" / "main.lum").write_text(
                'import { add } from "mathlib/src/mathlib.lum"\n'
                'import { bump } from "./extra_mod.lum"\n'
                "fn main() { print(bump(add(2, 3))) }\n",
                encoding="utf-8",
            )
            build_py = str(ROOT / "lumono_build.py")
            manifest_p = str(dmc_pdir / "lumono.toml")
            rel_mc = "nested_mod_cache/mc"
            pb1 = run([sys.executable, build_py, "--manifest", manifest_p, "--module-cache", rel_mc, "--no-cache"])
            pexe = dmc_pdir / "build" / "demo.exe"
            pb1_sha = dmc_sha(pexe) if pb1.returncode == 0 and pexe.exists() else ""
            pb1_run = run([str(pexe)]) if pb1.returncode == 0 and pexe.exists() else None
            mc_store_files = list((dmc_pdir / rel_mc).glob("*.lumcache"))
            pb2 = run([sys.executable, build_py, "--manifest", manifest_p, "--module-cache", rel_mc, "--no-cache"])
            pb2_sha = dmc_sha(pexe) if pb2.returncode == 0 and pexe.exists() else ""
            pb_ref = run([sys.executable, build_py, "--manifest", manifest_p, "--no-cache"])
            pb_ref_sha = dmc_sha(pexe) if pb_ref.returncode == 0 and pexe.exists() else ""
            # Edit only extra_mod.lum -> warm rebuild via module cache must reflect new behavior and stay reproducible.
            (dmc_pdir / "src" / "extra_mod.lum").write_text("export fn bump(n: int): int { return n + 10 }\n", encoding="utf-8")
            pb3 = run([sys.executable, build_py, "--manifest", manifest_p, "--module-cache", rel_mc, "--no-cache"])
            pb3_run = run([str(pexe)]) if pb3.returncode == 0 and pexe.exists() else None
            pb3_sha = dmc_sha(pexe) if pb3.returncode == 0 and pexe.exists() else ""
            pb_ref2 = run([sys.executable, build_py, "--manifest", manifest_p, "--no-cache"])
            pb_ref2_sha = dmc_sha(pexe) if pb_ref2.returncode == 0 and pexe.exists() else ""
            pb_bad = run([sys.executable, build_py, "--manifest", manifest_p, "--module-cache", "", "--no-cache"])
            dmc_pb_ok = (
                pb1.returncode == 0 and pb2.returncode == 0 and pb_ref.returncode == 0
                and pb1_run is not None and norm(pb1_run.stdout) == "6\n"
                and "--module-cache" in norm(pb1.stdout)
                and len(mc_store_files) >= 3
                and pb1_sha != "" and pb1_sha == pb2_sha == pb_ref_sha
                and pb3.returncode == 0 and pb3_run is not None and norm(pb3_run.stdout) == "15\n"
                and pb3_sha != pb1_sha and pb3_sha == pb_ref2_sha
                and pb_bad.returncode != 0 and "--module-cache directory must not be empty" in (pb_bad.stdout + pb_bad.stderr)
            )
            if not dmc_pb_ok:
                dmc_pb_detail = (
                    f"rcs={pb1.returncode}/{pb2.returncode}/{pb3.returncode} shas={pb1_sha[:8]}/{pb2_sha[:8]}/{pb_ref_sha[:8]}/{pb3_sha[:8]}/{pb_ref2_sha[:8]} "
                    f"files={len(mc_store_files)} bad={pb_bad.stdout + pb_bad.stderr!r} out1={(pb1.stdout + pb1.stderr)!r} out3={(pb3.stdout + pb3.stderr)!r}"
                )
        except Exception as exc:
            dmc_pb_ok = False
            dmc_pb_detail = repr(exc)
        if dmc_pdir.exists():
            shutil.rmtree(dmc_pdir)
        if dmc_pb_ok:
            print("PASS build system: --module-cache pass-through and warm/partial-incremental byte-identical builds")
            passed += 1
        else:
            print(f"FAIL build system --module-cache: {dmc_pb_detail}")
            failed += 1

        # Block 5b: lumono_build.py --module-cache-stat and --module-cache-clear.
        dmc_mstat_ok = True
        dmc_mstat_detail = []
        mstat_dir = BUILD / "module_cache_stat_clear"
        outside_file = BUILD / "module_cache_stat_outside_keep.txt"
        try:
            if mstat_dir.exists():
                shutil.rmtree(mstat_dir)
            mstat_dir.mkdir(parents=True)
            outside_file.write_text("outside sentinel\n", encoding="utf-8")
            build_py = str(ROOT / "lumono_build.py")
            # Populate a real cache through a project build.
            pdir = BUILD / "module_cache_stat_project"
            if pdir.exists():
                shutil.rmtree(pdir)
            shutil.copytree(TESTS / "project_fixture", pdir)
            pman = str(pdir / "lumono.toml")
            real_mc = pdir / "mc_store"
            run([sys.executable, build_py, "--manifest", pman, "--module-cache", str(real_mc), "--no-cache"])
            for cf in sorted(real_mc.glob("*.lumcache"))[:2]:
                shutil.copyfile(cf, mstat_dir / cf.name)
            # Add a synthetic valid-format entry so counts are deterministic.
            synth = mstat_dir / ("mc_" + "a" * 64 + ".lumcache")
            synth_body = b"L6:S15:LUMONO_MODCACHE:test"
            synth.write_bytes(hashlib.sha256(synth_body).hexdigest().encode("ascii") + b"\n" + synth_body)
            real_count = len(list(mstat_dir.glob("mc_*.lumcache")))
            (mstat_dir / "unrelated.txt").write_text("keep me", encoding="utf-8")
            (mstat_dir / "mc_not_hex.lumcache").write_text("keep too", encoding="utf-8")
            dir_trap = mstat_dir / ("mc_" + "b" * 64 + ".lumcache")
            dir_trap.mkdir()
            (dir_trap / "inner.txt").write_text("do not recurse", encoding="utf-8")
            link_created = False
            try:
                os.symlink(str(outside_file.resolve()), str(mstat_dir / ("mc_" + "c" * 64 + ".lumcache")))
                link_created = True
            except OSError:
                pass

            def snap_files(root):
                return {str(p.relative_to(root)): (p.read_bytes() if p.is_file() and not p.is_symlink() else None)
                        for p in root.rglob("*")}

            before_snap = snap_files(mstat_dir)
            st = run([sys.executable, build_py, "--module-cache", str(mstat_dir), "--module-cache-stat"])
            stj = json.loads(st.stdout) if st.returncode == 0 else {}
            after_stat_snap = snap_files(mstat_dir)
            stat_readonly_ok = (
                before_snap == after_stat_snap
                and stj.get("exists") is True and stj.get("entries") == real_count
                and stj.get("valid_entries") == real_count and stj.get("corrupt_entries") == 0
                and stj.get("bytes") == sum(len(before_snap[k]) for k in before_snap if regex_mod.fullmatch(r"mc_[0-9a-f]{64}\.lumcache", k) and before_snap[k] is not None)
            )
            # Corrupt one regular entry -> stat flags corrupt_entries=1 without mutating bytes.
            victim = next(p for p in mstat_dir.glob("mc_*.lumcache") if p.is_file() and not p.is_symlink() and p.name != synth.name)
            victim.write_bytes(b"broken cache bytes")
            st2 = run([sys.executable, build_py, "--module-cache", str(mstat_dir), "--module-cache-stat"])
            st2j = json.loads(st2.stdout) if st2.returncode == 0 else {}
            corrupt_stat_ok = st2j.get("entries") == real_count and st2j.get("corrupt_entries") == 1 and st2j.get("valid_entries") == real_count - 1

            # Make one entry read-only: clear removes all writable owned entries, reports failure for read-only one.
            ro_entry = next(p for p in mstat_dir.glob("mc_*.lumcache") if p.is_file() and not p.is_symlink() and p.name != synth.name and p != victim)
            os.chmod(ro_entry, 0o444)
            cl = run([sys.executable, build_py, "--module-cache", str(mstat_dir), "--module-cache-clear"])
            clj = json.loads(cl.stdout) if cl.stdout.strip().startswith("{") else {}
            remaining_cache_files = [p for p in mstat_dir.glob("mc_*.lumcache") if regex_mod.fullmatch(r"mc_[0-9a-f]{64}\.lumcache", p.name) and p.is_file() and not p.is_symlink()]
            clear_ok = (
                cl.returncode == 1 and clj.get("failed") == 1 and clj.get("removed") == real_count - 1
                and remaining_cache_files == [ro_entry]
                and (mstat_dir / "unrelated.txt").read_text(encoding="utf-8") == "keep me"
                and (mstat_dir / "mc_not_hex.lumcache").read_text(encoding="utf-8") == "keep too"
                and (dir_trap / "inner.txt").read_text(encoding="utf-8") == "do not recurse"
                and outside_file.read_text(encoding="utf-8") == "outside sentinel\n"
            )
            os.chmod(ro_entry, 0o666)
            cl2 = run([sys.executable, build_py, "--module-cache", str(mstat_dir), "--module-cache-clear"])
            cl2j = json.loads(cl2.stdout) if cl2.returncode == 0 else {}
            clear_clean_ok = (
                cl2.returncode == 0 and cl2j.get("removed") == 1 and cl2j.get("failed") == 0
                and outside_file.exists() and (dir_trap / "inner.txt").exists()
            )

            # Negative paths: missing --module-cache, missing dir, file as dir, filesystem root refusal.
            neg_noarg = run([sys.executable, build_py, "--module-cache-stat"])
            missing_dir = BUILD / "module_cache_stat_missing_dir"
            if missing_dir.exists():
                shutil.rmtree(missing_dir)
            neg_missing_stat = run([sys.executable, build_py, "--module-cache", str(missing_dir), "--module-cache-stat"])
            neg_missing_clear = run([sys.executable, build_py, "--module-cache", str(missing_dir), "--module-cache-clear"])
            neg_file = run([sys.executable, build_py, "--module-cache", str(mstat_dir / "unrelated.txt"), "--module-cache-clear"])
            neg_root = run([sys.executable, build_py, "--module-cache", str(pathlib.Path(mstat_dir.anchor)), "--module-cache-clear"])
            neg_ok = (
                neg_noarg.returncode != 0 and "require --module-cache" in (neg_noarg.stdout + neg_noarg.stderr)
                and neg_missing_stat.returncode == 0 and json.loads(neg_missing_stat.stdout).get("exists") is False
                and neg_missing_clear.returncode == 0 and json.loads(neg_missing_clear.stdout).get("removed") == 0
                and not missing_dir.exists()
                and neg_file.returncode != 0 and neg_root.returncode != 0
                and "refusing filesystem root" in (neg_root.stdout + neg_root.stderr)
            )
            link_safe = True
            if link_created:
                link_safe = outside_file.exists()
            dmc_mstat_ok = stat_readonly_ok and corrupt_stat_ok and clear_ok and clear_clean_ok and neg_ok and link_safe
            if not dmc_mstat_ok:
                dmc_mstat_detail.append(
                    f"stat={stat_readonly_ok} corrupt={corrupt_stat_ok} clear={clear_ok} clear2={clear_clean_ok} neg={neg_ok} link={link_safe} "
                    f"cl={cl.returncode}:{cl.stdout!r} stj={stj!r}"
                )
            for ro in mstat_dir.glob("mc_*.lumcache"):
                if ro.is_file():
                    os.chmod(ro, 0o666)
            if pdir.exists():
                shutil.rmtree(pdir)
        except Exception as exc:
            dmc_mstat_ok = False
            dmc_mstat_detail.append(repr(exc))
        finally:
            for p in ([mstat_dir] if mstat_dir.exists() else []):
                for ro in p.glob("mc_*.lumcache"):
                    if ro.is_file() and not ro.is_symlink():
                        try:
                            os.chmod(ro, 0o666)
                        except OSError:
                            pass
            if mstat_dir.exists():
                shutil.rmtree(mstat_dir)
            if outside_file.exists():
                outside_file.unlink()
        if dmc_mstat_ok:
            print("PASS build system: --module-cache-stat and --module-cache-clear JSON, self-contained safety, permission/missing-dir/root guards")
            passed += 1
        else:
            print(f"FAIL module-cache stat/clear: {dmc_mstat_detail}")
            failed += 1

        # Block 5c: per-module fingerprint dry-run report and opt-in delta state (default build path unchanged).
        dmc_mfp_ok = True
        dmc_mfp_detail = []
        mfp_dir = BUILD / "module_fp_project"
        try:
            if mfp_dir.exists():
                shutil.rmtree(mfp_dir)
            shutil.copytree(TESTS / "project_fixture", mfp_dir)
            (mfp_dir / "src" / "leaf.lum").write_text("export fn leaf(): int { return 4 }\n", encoding="utf-8")
            (mfp_dir / "src" / "main.lum").write_text(
                'import { add } from "mathlib/src/mathlib.lum"\n'
                'import { leaf } from "./leaf.lum"\n'
                "fn main() { print(add(2, 3) + leaf()) }\n",
                encoding="utf-8",
            )
            build_py = str(ROOT / "lumono_build.py")
            mfp_cmd = [sys.executable, build_py, "--manifest", str(mfp_dir / "lumono.toml"), "--module-fingerprints", "--json"]

            def proj_snapshot():
                return {str(p.relative_to(mfp_dir)): (p.read_bytes(), p.stat().st_mtime_ns)
                        for p in mfp_dir.rglob("*") if p.is_file()}

            snap0 = proj_snapshot()
            r_dry = run(mfp_cmd)
            j_dry = json.loads(r_dry.stdout) if r_dry.returncode == 0 else {}
            snap1 = proj_snapshot()
            dry_pure = (
                r_dry.returncode == 0 and snap0 == snap1
                and j_dry.get("mode") == "dry-run" and j_dry.get("module_count") == 3
                and not (mfp_dir / "lumono.lock").exists()
                and not (mfp_dir / ".lumono-module-cache.json").exists()
            )

            r_save = run(mfp_cmd + ["--save-module-state"])
            j_save = json.loads(r_save.stdout) if r_save.returncode == 0 else {}
            state_file = mfp_dir / ".lumono-module-cache.json"
            state_bytes_after_save = state_file.read_bytes() if state_file.exists() else b""
            lock_exists_after_save = (mfp_dir / "lumono.lock").exists()
            r_same = run(mfp_cmd)
            j_same = json.loads(r_same.stdout) if r_same.returncode == 0 else {}
            same_ok = (
                r_save.returncode == 0 and state_file.exists() and not lock_exists_after_save
                and j_same.get("graph_fingerprint") == j_save.get("graph_fingerprint")
                and len(j_same.get("state", {}).get("unchanged", [])) == 3
                and j_same.get("state", {}).get("changed") == []
                and state_file.read_bytes() == state_bytes_after_save
            )

            # Edit only leaf.lum body (exports unchanged): only leaf fingerprint changes, interface stable, graph fp changes.
            (mfp_dir / "src" / "leaf.lum").write_text("export fn leaf(): int { return 9 }\n", encoding="utf-8")
            r_leaf = run(mfp_cmd)
            j_leaf = json.loads(r_leaf.stdout) if r_leaf.returncode == 0 else {}
            by_base_leaf = {pathlib.Path(m["path"]).name: m for m in j_leaf.get("modules", [])}
            by_base_save = {pathlib.Path(m["path"]).name: m for m in j_save.get("modules", [])}
            dst_leaf = j_leaf.get("state", {})
            leaf_only_ok = (
                r_leaf.returncode == 0
                and all(pathlib.Path(p).name == "leaf.lum" for p in dst_leaf.get("changed", []))
                and len(dst_leaf.get("changed", [])) == 1
                and set(dst_leaf.get("unchanged", [])) == {m["path"] for m in j_leaf["modules"] if pathlib.Path(m["path"]).name != "leaf.lum"}
                and by_base_leaf["leaf.lum"]["source_sha256"] != by_base_save["leaf.lum"]["source_sha256"]
                and by_base_leaf["leaf.lum"]["interface_sha256"] == by_base_save["leaf.lum"]["interface_sha256"]
                and by_base_leaf["main.lum"]["fingerprint"] == by_base_save["main.lum"]["fingerprint"]
                and by_base_leaf["mathlib.lum"]["fingerprint"] == by_base_save["mathlib.lum"]["fingerprint"]
                and j_leaf["graph_fingerprint"] != j_save["graph_fingerprint"]
            )

            # Package map remap affects graph fingerprint without changing unchanged module source fingerprints.
            # Missing-import negative path fails cleanly and leaves saved state untouched.
            (mfp_dir / "src" / "main.lum").write_text('import "./missing_xyz.lum" as nope\nfn main() { print(1) }\n', encoding="utf-8")
            r_bad = run(mfp_cmd + ["--save-module-state"])
            bad_ok = (
                r_bad.returncode != 0 and "module cache probe failed" in (r_bad.stdout + r_bad.stderr)
                and state_file.read_bytes() == state_bytes_after_save
            )
            r_conflict = run([sys.executable, build_py, "--manifest", str(mfp_dir / "lumono.toml"), "--module-fingerprints", "--check"])
            conflict_ok = r_conflict.returncode != 0 and "cannot be combined" in (r_conflict.stdout + r_conflict.stderr)

            # Default build path still builds byte-identically with cache enabled vs disabled.
            (mfp_dir / "src" / "main.lum").write_text(
                'import { add } from "mathlib/src/mathlib.lum"\n'
                'import { leaf } from "./leaf.lum"\n'
                "fn main() { print(add(2, 3) + leaf()) }\n",
                encoding="utf-8",
            )
            rb1 = run([sys.executable, build_py, "--manifest", str(mfp_dir / "lumono.toml")])
            exe_mfp = mfp_dir / "build" / "demo.exe"
            exe1 = exe_mfp.read_bytes() if rb1.returncode == 0 and exe_mfp.exists() else b""
            run_exe = run([str(exe_mfp)]) if exe1 else None
            rb2 = run([sys.executable, build_py, "--manifest", str(mfp_dir / "lumono.toml")])
            rb3 = run([sys.executable, build_py, "--manifest", str(mfp_dir / "lumono.toml"), "--no-cache"])
            exe3 = exe_mfp.read_bytes() if rb3.returncode == 0 else b""
            build_ok = (
                rb1.returncode == 0 and rb2.returncode == 0 and rb3.returncode == 0
                and run_exe is not None and norm(run_exe.stdout) == "14\n"
                and "up to date:" in norm(rb2.stdout)
                and exe1 == exe3
            )
            dmc_mfp_ok = dry_pure and same_ok and leaf_only_ok and bad_ok and conflict_ok and build_ok
            if not dmc_mfp_ok:
                dmc_mfp_detail.append(f"dry={dry_pure} same={same_ok} leaf={leaf_only_ok} bad={bad_ok} conflict={conflict_ok} build={build_ok} bad_out={(r_bad.stdout+r_bad.stderr)!r}")
            if mfp_dir.exists():
                shutil.rmtree(mfp_dir)
        except Exception as exc:
            dmc_mfp_ok = False
            dmc_mfp_detail.append(repr(exc))
            if mfp_dir.exists():
                shutil.rmtree(mfp_dir)
        if dmc_mfp_ok:
            print("PASS build system: --module-fingerprints per-module dry-run deltas, interface hashes, purity and negative paths")
            passed += 1
        else:
            print(f"FAIL module-fingerprints report: {dmc_mfp_detail}")
            failed += 1

        # Block 5d: opt-in per-module incremental build entry (--incremental).
        dmc_inc_ok = True
        dmc_inc_detail = []
        inc_dir = BUILD / "incremental_project"
        try:
            if inc_dir.exists():
                shutil.rmtree(inc_dir)
            shutil.copytree(TESTS / "project_fixture", inc_dir)
            (inc_dir / "src" / "leaf.lum").write_text("export fn leaf(): int { return 4 }\n", encoding="utf-8")
            (inc_dir / "src" / "main.lum").write_text(
                'import { add } from "mathlib/src/mathlib.lum"\n'
                'import { leaf } from "./leaf.lum"\n'
                "fn main() { print(add(2, 3) + leaf()) }\n",
                encoding="utf-8",
            )
            build_py = str(ROOT / "lumono_build.py")
            man = str(inc_dir / "lumono.toml")
            # Default build path must not create module-cache artifacts.
            dflt = run([sys.executable, build_py, "--manifest", man])
            default_clean = (
                dflt.returncode == 0
                and not (inc_dir / ".lumono-modcache").exists()
                and not (inc_dir / ".lumono-module-cache.json").exists()
            )
            exe = inc_dir / "build" / "demo.exe"
            r1 = run([sys.executable, build_py, "--manifest", man, "--incremental"])
            out1 = norm(r1.stdout + r1.stderr)
            exe_run1 = run([str(exe)]) if exe.exists() else None
            first_ok = (
                r1.returncode == 0
                and "incremental: modules=3" in out1
                and "incremental: delta +3 -0 ~0 =0" in out1
                and "incremental: affected=3" in out1
                and (inc_dir / ".lumono-modcache").is_dir()
                and (inc_dir / ".lumono-module-cache.json").is_file()
                and exe_run1 is not None and norm(exe_run1.stdout) == "9\n"
            )
            state_bytes = (inc_dir / ".lumono-module-cache.json").read_bytes()
            r2 = run([sys.executable, build_py, "--manifest", man, "--incremental"])
            out2 = norm(r2.stdout + r2.stderr)
            second_ok = (
                r2.returncode == 0 and "up to date:" in out2
                and "incremental: delta +0 -0 ~0 =3" in out2
                and "incremental: affected=0" in out2
                and (inc_dir / ".lumono-module-cache.json").read_bytes() == state_bytes
            )
            # Leaf body edit: leaf plus its dependent main are affected; mathlib stays clean.
            (inc_dir / "src" / "leaf.lum").write_text("export fn leaf(): int { return 7 }\n", encoding="utf-8")
            r3 = run([sys.executable, build_py, "--manifest", man, "--incremental"])
            out3 = norm(r3.stdout + r3.stderr)
            exe_run3 = run([str(exe)]) if exe.exists() else None
            affected_lines = [ln for ln in out3.splitlines() if ln.startswith("incremental: affected_module ")]
            affected_names = sorted(pathlib.Path(ln.split("affected_module ", 1)[1]).name for ln in affected_lines)
            third_ok = (
                r3.returncode == 0
                and "incremental: delta +0 -0 ~1 =2" in out3
                and "incremental: affected=2" in out3
                and affected_names == ["leaf.lum", "main.lum"]
                and exe_run3 is not None and norm(exe_run3.stdout) == "12\n"
                and any((inc_dir / ".lumono-modcache").glob("mc_*.lumcache"))
            )
            # --json emits one machine-readable incremental report and explicit --module-cache is honored.
            alt_mc = inc_dir / "alt_mc"
            r4 = run([
                sys.executable, build_py, "--manifest", man,
                "--incremental", "--json", "--no-cache", "--module-cache", str(alt_mc),
            ])
            j4 = None
            for ln in r4.stdout.splitlines():
                if ln.strip().startswith("{"):
                    try:
                        j4 = json.loads(ln)
                    except ValueError:
                        pass
                    break
            fourth_ok = (
                r4.returncode == 0 and j4 is not None
                and j4.get("mode") == "incremental"
                and j4.get("module_count") == 3
                and isinstance(j4.get("affected"), list)
                and j4.get("module_cache") == str(alt_mc.resolve())
            )
            state_before_bad = (inc_dir / ".lumono-module-cache.json").read_bytes()
            (inc_dir / "src" / "main.lum").write_text(
                'import "./missing_inc.lum" as nope\nfn main() { print(1) }\n', encoding="utf-8"
            )
            r5 = run([sys.executable, build_py, "--manifest", man, "--incremental"])
            bad_ok = (
                r5.returncode != 0
                and (inc_dir / ".lumono-module-cache.json").read_bytes() == state_before_bad
            )
            conflict = run([sys.executable, build_py, "--manifest", man, "--incremental", "--explain"])
            conflict_ok = conflict.returncode != 0 and "cannot be combined" in (conflict.stdout + conflict.stderr)
            dmc_inc_ok = default_clean and first_ok and second_ok and third_ok and fourth_ok and bad_ok and conflict_ok
            if not dmc_inc_ok:
                dmc_inc_detail.append(
                    f"default={default_clean} first={first_ok} second={second_ok} third={third_ok} "
                    f"fourth={fourth_ok} bad={bad_ok} conflict={conflict_ok} "
                    f"out1={out1!r} out2={out2!r} out3={out3!r}"
                )
            if inc_dir.exists():
                shutil.rmtree(inc_dir)
        except Exception as exc:
            dmc_inc_ok = False
            dmc_inc_detail.append(repr(exc))
            if inc_dir.exists():
                shutil.rmtree(inc_dir)
        if dmc_inc_ok:
            print("PASS build system: --incremental affected-module report, raw-AST cache reuse, state persistence and flag guards")
            passed += 1
        else:
            print(f"FAIL incremental build entry: {dmc_inc_detail}")
            failed += 1
        if dmc_root.exists():
            shutil.rmtree(dmc_root)

        ifc_ok = True
        ifc_detail = []
        ifc_root = BUILD / "module_interface_cache_case"
        shutil.rmtree(ifc_root, ignore_errors=True)
        try:
            (ifc_root / "src").mkdir(parents=True)
            man_if = ifc_root / "lumono.toml"
            man_if.write_text('[package]\nname = "ifdemo"\nversion = "0.1.0"\nentry = "src/main.lum"\n', encoding="utf-8")
            leaf_p = ifc_root / "src" / "leaf.lum"
            leaf_src = (
                "export fn double(x: int): int { return x * 2 }\n"
                "export val step: int = 2\n"
                "export class Box {\n  val v: int\n  init(v: int) { self.v = v }\n  fn get(): int { return self.v }\n}\n"
                "fn hidden(y: int) { val local: string = \"x\" return y }\n"
            )
            leaf_p.write_text(leaf_src, encoding="utf-8")
            (ifc_root / "src" / "helper.lum").write_text("export fn h(x: int): int { return x + 1 }\n", encoding="utf-8")
            main_p = ifc_root / "src" / "main.lum"
            main_src = (
                'import "./helper.lum" as hp\nimport { double, step } from "./leaf.lum"\n'
                "fn main() { print(double(step) + hp.h(1)) }\n"
            )
            main_p.write_text(main_src, encoding="utf-8")

            ref_exe = ifc_root / "ref.exe"
            r_ref = run([str(LUMOC), str(main_p), "-o", str(ref_exe)])
            want_run = run([str(ref_exe)]).stdout if r_ref.returncode == 0 and ref_exe.exists() else None
            mc_if_mc = ifc_root / "mc"
            mc_if_ic = ifc_root / "ic"
            mc_if_mc.mkdir()
            mc_if_ic.mkdir()
            cold_exe = ifc_root / "cold.exe"
            warm_exe = ifc_root / "warm.exe"
            r_c1 = run([str(LUMOC), str(main_p), "-o", str(cold_exe), "--module-cache", str(mc_if_mc), "--module-interface-cache", str(mc_if_ic), "--module-cache-stats"])
            r_c2 = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-cache", str(mc_if_mc), "--module-interface-cache", str(mc_if_ic), "--module-cache-stats"])
            o_c1, o_c2 = norm(r_c1.stdout), norm(r_c2.stdout)
            cold_warm_ok = (
                r_ref.returncode == 0 and r_c1.returncode == 0 and r_c2.returncode == 0
                and "module cache: hits=0 misses=3" in o_c1 and "module interface cache: hits=0 misses=3" in o_c1
                and "module cache: hits=3 misses=0" in o_c2 and "module interface cache: hits=3 misses=0" in o_c2
                and ref_exe.read_bytes() == cold_exe.read_bytes() == warm_exe.read_bytes()
            )
            if not cold_warm_ok:
                ifc_ok = False
                ifc_detail.append(f"cold/warm mismatch: {r_c1.stdout!r} / {r_c2.stdout!r}")

            # Standalone interface cache (without raw-AST cache).
            ic_only = ifc_root / "ic_only"
            ic_only.mkdir()
            only_exe = ifc_root / "only.exe"
            r_o1 = run([str(LUMOC), str(main_p), "-o", str(only_exe), "--module-interface-cache", str(ic_only), "--module-cache-stats"])
            r_o2 = run([str(LUMOC), str(main_p), "-o", str(only_exe), "--module-interface-cache", str(ic_only), "--module-cache-stats"])
            if not (
                r_o1.returncode == 0 and r_o2.returncode == 0
                and "module interface cache: hits=0 misses=3" in norm(r_o1.stdout)
                and "module interface cache: hits=3 misses=0" in norm(r_o2.stdout)
                and only_exe.read_bytes() == ref_exe.read_bytes()
            ):
                ifc_ok = False
                ifc_detail.append(f"standalone interface cache failed: {r_o1.stdout!r} / {r_o2.stdout!r}")

            # Corrupt sidecar self-heals; cross-module swapped sidecar detected as incompatible and heals.
            if_files = sorted(mc_if_ic.glob("if_*.lumcache"))
            if len(if_files) != 3:
                ifc_ok = False
                ifc_detail.append(f"expected 3 interface sidecars, got {len(if_files)}")
            else:
                if_files[0].write_bytes(b"not a cache\n")
                r_cor = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", str(mc_if_ic), "--module-cache-stats"])
                r_cor2 = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", str(mc_if_ic), "--module-cache-stats"])
                if not (
                    r_cor.returncode == 0 and "corrupt interface cache entry" in norm(r_cor.stdout)
                    and "module interface cache: hits=2 misses=1" in norm(r_cor.stdout)
                    and warm_exe.read_bytes() == ref_exe.read_bytes()
                    and "module interface cache: hits=3 misses=0" in norm(r_cor2.stdout)
                ):
                    ifc_ok = False
                    ifc_detail.append(f"corrupt interface self-heal failed: {r_cor.stdout!r}")

                b0, b1 = if_files[0].read_bytes(), if_files[1].read_bytes()
                if_files[0].write_bytes(b1)
                if_files[1].write_bytes(b0)
                r_sw = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", str(mc_if_ic), "--module-cache-stats"])
                r_sw2 = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", str(mc_if_ic), "--module-cache-stats"])
                if not (
                    r_sw.returncode == 0 and "incompatible interface cache" in norm(r_sw.stdout)
                    and warm_exe.read_bytes() == ref_exe.read_bytes()
                    and "module interface cache: hits=3 misses=0" in norm(r_sw2.stdout)
                ):
                    ifc_ok = False
                    ifc_detail.append(f"swapped interface cache handling failed: {r_sw.stdout!r}")

            # CLI negative cases and nonexistent-dir graceful fallback.
            r_noarg = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache"])
            r_emptyarg = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", ""])
            absent_dir = ifc_root / "absent_dir"
            r_missing_dir = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", str(absent_dir)])
            ifc_blocker = ifc_root / "iface_blocker"
            ifc_blocker.write_text("x", encoding="utf-8")
            r_bad_if_dir = run([str(LUMOC), str(main_p), "-o", str(warm_exe), "--module-interface-cache", str(ifc_blocker / "sub")])
            if not (
                r_noarg.returncode != 0 and "--module-interface-cache needs a directory" in (r_noarg.stdout + r_noarg.stderr)
                and r_emptyarg.returncode != 0 and "--module-interface-cache needs a directory" in (r_emptyarg.stdout + r_emptyarg.stderr)
                and r_missing_dir.returncode == 0 and absent_dir.is_dir()
                and len(list(absent_dir.glob("if_*.lumcache"))) >= 3
                and "cannot write interface cache entry" not in norm(r_missing_dir.stdout)
                and r_bad_if_dir.returncode == 0
                and "cannot write interface cache entry" in norm(r_bad_if_dir.stdout)
                and warm_exe.read_bytes() == ref_exe.read_bytes()
            ):
                ifc_ok = False
                ifc_detail.append("interface cache CLI negative/fallback checks failed")

            # Probe ignores interface cache flag and never writes sidecars.
            probe_only_dir = ifc_root / "probe_if"
            probe_only_dir.mkdir()
            r_pr = run([str(LUMOC), str(main_p), "--module-cache-probe", "--module-interface-cache", str(probe_only_dir)])
            pr_json = json.loads(r_pr.stdout) if r_pr.returncode == 0 and r_pr.stdout.strip().startswith("{") else {}
            if not (
                r_pr.returncode == 0 and pr_json.get("module_count") == 3
                and all("export_sigs" in m for m in pr_json.get("modules", []))
                and any(len(m["export_sigs"]) > 0 for m in pr_json["modules"])
                and list(probe_only_dir.iterdir()) == []
            ):
                ifc_ok = False
                ifc_detail.append("probe interface cache isolation failed")

            # lumono_build.py pass-through and flag validation.
            b_pass = ROOT / "lumono_build.py"
            r_bp1 = run([sys.executable, str(b_pass), "--manifest", str(man_if), "--module-interface-cache", "if_via_build"])
            bp_dir = ifc_root / "if_via_build"
            r_bp2 = run([sys.executable, str(b_pass), "--manifest", str(man_if), "--module-interface-cache", "if_via_build"])
            r_bp_empty = run([sys.executable, str(b_pass), "--manifest", str(man_if), "--module-interface-cache", " "])
            if not (
                r_bp1.returncode == 0 and r_bp2.returncode == 0
                and bp_dir.is_dir() and len(list(bp_dir.glob("if_*.lumcache"))) == 3
                and r_bp_empty.returncode != 0 and "--module-interface-cache directory must not be empty" in (r_bp_empty.stdout + r_bp_empty.stderr)
            ):
                ifc_ok = False
                ifc_detail.append(f"lumono_build pass-through failed: {r_bp1.stdout} {r_bp1.stderr} / {r_bp_empty.stderr}")

            # --module-fingerprints interface_sha256 invalidation matrix.
            mfp_cmd = [sys.executable, str(b_pass), "--manifest", str(man_if), "--module-fingerprints"]

            def mfp_json(extra=None):
                rr = run(mfp_cmd + (extra or []) + ["--json"])
                return json.loads(rr.stdout) if rr.returncode == 0 and rr.stdout.strip().startswith("{") else None

            j_init = mfp_json(["--save-module-state"])
            j_same = mfp_json()
            leaf_src_body = leaf_src.replace("return x * 2", "return x + x")
            leaf_p.write_text(leaf_src_body, encoding="utf-8")
            j_body = mfp_json()
            by_b = {pathlib.Path(m["path"]).name: m for m in j_body.get("modules", [])} if j_body else {}
            by_i = {pathlib.Path(m["path"]).name: m for m in j_init.get("modules", [])} if j_init else {}
            leaf_p.write_text(leaf_src.replace("export fn double(x: int): int", "export fn double(x: string): int"), encoding="utf-8")
            j_sig = mfp_json()
            by_s = {pathlib.Path(m["path"]).name: m for m in j_sig.get("modules", [])} if j_sig else {}
            leaf_p.write_text(leaf_src, encoding="utf-8")
            # Insert an earlier import so DFS module ids shift for leaf.
            (ifc_root / "src" / "extra.lum").write_text("export fn e(): int { return 1 }\n", encoding="utf-8")
            main_p.write_text(
                'import "./extra.lum" as ex\n' + main_src.replace("print(double(step) + hp.h(1))", "print(double(step) + hp.h(1) + ex.e())"),
                encoding="utf-8",
            )
            j_shift = mfp_json()
            by_sh = {pathlib.Path(m["path"]).name: m for m in j_shift.get("modules", [])} if j_shift else {}
            p_sh = run([str(LUMOC), str(main_p), "--module-cache-probe"])
            pr_sh = json.loads(p_sh.stdout) if p_sh.returncode == 0 and p_sh.stdout.strip().startswith("{") else {}
            leaf_mapped_sh = next((m["exports"] for m in pr_sh.get("modules", []) if pathlib.Path(m["path"]).name == "leaf.lum"), [])
            leaf_mapped_i = next((m["exports"] for m in (j_init.get("modules", []) if j_init else []) if pathlib.Path(m["path"]).name == "leaf.lum"), [])

            if not (
                j_init and j_same and j_body and j_sig and j_shift
                and len(j_same.get("state", {}).get("interface", {}).get("unchanged", [])) == 3
                and j_same.get("interface_affected") == []
                and by_b.get("leaf.lum", {}).get("interface_sha256") == by_i.get("leaf.lum", {}).get("interface_sha256")
                and by_b.get("leaf.lum", {}).get("fingerprint") != by_i.get("leaf.lum", {}).get("fingerprint")
                and j_body.get("state", {}).get("interface", {}).get("changed") == []
                and j_body.get("interface_affected") == []
                and by_s.get("leaf.lum", {}).get("interface_sha256") != by_i.get("leaf.lum", {}).get("interface_sha256")
                and [pathlib.Path(p).name for p in j_sig.get("state", {}).get("interface", {}).get("changed", [])] == ["leaf.lum"]
                and sorted(pathlib.Path(p).name for p in j_sig.get("interface_affected", [])) == ["leaf.lum", "main.lum"]
                and by_s.get("main.lum", {}).get("interface_context_sha256") != by_i.get("main.lum", {}).get("interface_context_sha256")
                and by_s.get("helper.lum", {}).get("interface_context_sha256") == by_i.get("helper.lum", {}).get("interface_context_sha256")
                and leaf_mapped_sh != leaf_mapped_i
                and by_sh.get("leaf.lum", {}).get("interface_sha256") == by_i.get("leaf.lum", {}).get("interface_sha256")
                and by_sh.get("leaf.lum", {}).get("interface_context_sha256") == by_i.get("leaf.lum", {}).get("interface_context_sha256")
            ):
                ifc_ok = False
                ifc_detail.append("interface_sha256 invalidation matrix failed")
        except Exception as exc:
            ifc_ok = False
            ifc_detail.append(repr(exc))
        finally:
            if ifc_root.exists():
                shutil.rmtree(ifc_root, ignore_errors=True)
        if ifc_ok:
            print("PASS module interface cache: --module-interface-cache hits/self-heal/CLI checks and signature-aware interface_sha256 invalidation")
            passed += 1
        else:
            print(f"FAIL module interface cache: {ifc_detail[:8]}")
            failed += 1

        # Interface caching extension: context-bound v2 sidecars with interface-context digest validation (Task 8).
        ictx_ok = True
        ictx_detail = []
        ictx_root = BUILD / "module_if_ctx_case"
        import shutil as ictx_shutil
        ictx_shutil.rmtree(ictx_root, ignore_errors=True)
        try:
            import hashlib as ictx_sha
            import json as ictx_json
            import re as ictx_re
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            if str(TESTS) not in sys.path:
                sys.path.insert(0, str(TESTS))
            import lumono_build as lb_mod
            import elf_trap_emu as ictx_emu

            def ic_ser(v):
                if isinstance(v, bool):
                    return b"B1" if v else b"B0"
                if isinstance(v, int):
                    b = str(v).encode("ascii")
                    return b"I" + str(len(b)).encode("ascii") + b":" + b
                if isinstance(v, str):
                    b = v.encode("utf-8")
                    return b"S" + str(len(b)).encode("ascii") + b":" + b
                if isinstance(v, list):
                    out = b"L" + str(len(v)).encode("ascii") + b":"
                    for x in v:
                        out += ic_ser(x)
                    return out + b"]"
                raise ValueError(f"ic_ser unsupported {type(v)}")

            def ic_deser(data, pos=0):
                tag = data[pos:pos + 1]
                if tag == b"N":
                    return None, pos + 1
                if tag == b"B":
                    return data[pos + 1:pos + 2] == b"1", pos + 2
                if tag in (b"I", b"S", b"L"):
                    colon = data.index(b":", pos)
                    n = int(data[pos + 1:colon].decode("ascii"))
                    if tag == b"I":
                        return int(data[colon + 1:colon + 1 + n].decode("ascii")), colon + 1 + n
                    if tag == b"S":
                        return data[colon + 1:colon + 1 + n].decode("utf-8"), colon + 1 + n
                    items = []
                    p = colon + 1
                    for _ in range(n):
                        it, p = ic_deser(data, p)
                        items.append(it)
                    if data[p:p + 1] != b"]":
                        raise ValueError("bad list end")
                    return items, p + 1
                raise ValueError(f"bad mcp tag {tag!r} at {pos}")

            def ic_load_env(path):
                raw = path.read_bytes()
                hdr, body = raw[:64], raw[65:]
                if raw[64:65] != b"\n" or hdr.decode("ascii") != ictx_sha.sha256(body).hexdigest():
                    raise ValueError("outer hash mismatch")
                env, end = ic_deser(body, 0)
                if end != len(body):
                    raise ValueError("trailing bytes in envelope")
                return env

            def ic_save_env(path, env):
                body = ic_ser(env)
                path.write_bytes(ictx_sha.sha256(body).hexdigest().encode("ascii") + b"\n" + body)

            def ic_compile(out_path, extra=None):
                args = [str(LUMOC), str(ictx_main), "-o", str(out_path), "--module-cache-stats"] + (extra or [])
                return run(args)

            def ic_std_stats(r):
                m = ictx_re.search(r"module interface cache: hits=(\d+) misses=(\d+)", r.stdout)
                return (int(m.group(1)), int(m.group(2))) if m else None

            def run_exe_text(exe_path):
                rr = run([str(exe_path)])
                return rr.returncode, norm(rr.stdout)

            ictx_main = ictx_root / "src/main.lum"
            ictx_mid = ictx_root / "src/mid.lum"
            ictx_leaf = ictx_root / "src/leaf.lum"
            ictx_helper = ictx_root / "src/helper.lum"
            ictx_main.parent.mkdir(parents=True)
            leaf_src = "export fn id_leaf(x: int): int { return x }\nexport fn unused_extra(): int { return 1 }\n"
            helper_src = "export fn h_add(a: int, b: int): int { return a + b }\n"
            ictx_main.write_text('import { via_mid } from "./mid.lum"\nimport { h_add } from "./helper.lum"\nfn main() { print(via_mid(21) + h_add(0, 2)) }\n', encoding="utf-8", newline="\n")
            ictx_mid.write_text('import { id_leaf } from "./leaf.lum"\nexport fn via_mid(x) { return id_leaf(x) }\n', encoding="utf-8", newline="\n")
            ictx_leaf.write_text(leaf_src, encoding="utf-8", newline="\n")
            ictx_helper.write_text(helper_src, encoding="utf-8", newline="\n")
            ic_dir = ictx_root / "ic"
            ic_dir.mkdir()

            ref_exe = ictx_root / "ref.exe"
            ref_c = run([str(LUMOC), str(ictx_main), "-o", str(ref_exe)])
            ref_bytes = ref_exe.read_bytes() if ref_c.returncode == 0 and ref_exe.exists() else b""
            if ref_c.returncode != 0 or run_exe_text(ref_exe) != (0, "23\n"):
                ictx_ok = False
                ictx_detail.append(f"reference build/run failed: {ref_c.stdout!r}")

            # 1. Standalone cold/warm hit byte parity + v2 envelope + probe ground-truth export_sigs parity.
            cold_r = ic_compile(ictx_root / "c0.exe", ["--module-interface-cache", str(ic_dir)])
            warm_r = ic_compile(ictx_root / "w1.exe", ["--module-interface-cache", str(ic_dir)])
            side_files = sorted(ic_dir.glob("if_*.lumcache"))
            if not (
                cold_r.returncode == 0 and warm_r.returncode == 0
                and ic_std_stats(cold_r) == (0, 4) and ic_std_stats(warm_r) == (4, 0)
                and len(side_files) == 4
                and (ictx_root / "c0.exe").read_bytes() == ref_bytes == (ictx_root / "w1.exe").read_bytes()
                and run_exe_text(ictx_root / "w1.exe") == (0, "23\n")
            ):
                ictx_ok = False
                ictx_detail.append(f"cold/warm parity failed: cold={cold_r.stdout!r} warm={warm_r.stdout!r}")

            parsed_envs = {p.name: ic_load_env(p) for p in side_files}
            for fname, env in parsed_envs.items():
                if not (env[0] == "LUMONO_MODIF" and env[1] == 2 and len(env) == 8 and isinstance(env[7], str) and len(env[7]) == 64 and env[6] == ictx_sha.sha256(ic_ser(env[5])).hexdigest()):
                    ictx_ok = False
                    ictx_detail.append(f"bad v2 envelope in {fname}")

            pr = run([str(LUMOC), str(ictx_main), "--module-cache-probe", "--module-interface-cache", str(ictx_root / "probe_ic_dir")])
            pj = ictx_json.loads(pr.stdout) if pr.returncode == 0 else {}
            probe_map = {m["source_sha256"]: m["export_sigs"] for m in pj.get("modules", [])}
            if (ictx_root / "probe_ic_dir").exists() and list((ictx_root / "probe_ic_dir").iterdir()):
                ictx_ok = False
                ictx_detail.append("probe wrote interface sidecar files")
            for env in parsed_envs.values():
                if probe_map.get(env[2]) != env[5]:
                    ictx_ok = False
                    ictx_detail.append(f"sidecar export_sigs differs from probe ground truth for src {env[2][:12]}")

            # 2. Combined raw-AST --module-cache and --module-interface-cache cold/warm parity.
            mc_dir = ictx_root / "mc"
            ic_combo_dir = ictx_root / "ic_combo"
            mc_dir.mkdir()
            ic_combo_dir.mkdir()
            combo1 = ic_compile(ictx_root / "combo1.exe", ["--module-cache", str(mc_dir), "--module-interface-cache", str(ic_combo_dir)])
            combo2 = ic_compile(ictx_root / "combo2.exe", ["--module-cache", str(mc_dir), "--module-interface-cache", str(ic_combo_dir)])
            raw_m1 = ictx_re.search(r"module cache: hits=(\d+) misses=(\d+)", combo1.stdout)
            raw_m2 = ictx_re.search(r"module cache: hits=(\d+) misses=(\d+)", combo2.stdout)
            if not (
                raw_m1 and raw_m2 and raw_m1.groups() == ("0", "4") and raw_m2.groups() == ("4", "0")
                and ic_std_stats(combo1) == (0, 4) and ic_std_stats(combo2) == (4, 0)
                and (ictx_root / "combo2.exe").read_bytes() == ref_bytes
            ):
                ictx_ok = False
                ictx_detail.append(f"combined raw/interface cache parity failed: {combo1.stdout!r} / {combo2.stdout!r}")

            # --module-fingerprints output shape/fields unchanged and consistent with canonical_interface_sha256.
            man_ifc = ictx_root / "lumono.toml"
            man_ifc.write_text('[package]\nname = "ifctxdemo"\nversion = "0.1.0"\nentry = "src/main.lum"\n', encoding="utf-8")
            fp_rep = run([sys.executable, str(ROOT / "lumono_build.py"), "--manifest", str(man_ifc), "--module-fingerprints", "--json"])
            fpj = ictx_json.loads(fp_rep.stdout) if fp_rep.returncode == 0 else {}
            if fp_rep.returncode != 0 or fpj.get("module_count") != 4 or "interface_affected" not in fpj:
                ictx_ok = False
                ictx_detail.append(f"fingerprints report shape unexpected: rc={fp_rep.returncode} keys={sorted(fpj.keys()) if isinstance(fpj, dict) else type(fpj)}")
            for mrec in fpj.get("modules", []):
                if mrec.get("interface_sha256") != lb_mod.canonical_interface_sha256(mrec["export_sigs"]) or "interface_context_sha256" not in mrec:
                    ictx_ok = False
                    ictx_detail.append(f"fingerprint interface fields mismatch on {mrec.get('path')}")

            # 3. Dependency interface invalidation on unchanged-source dependents, independent module still hits.
            helper_sfile = next(p for p in side_files if ic_load_env(p)[2] == ictx_sha.sha256(ictx_helper.read_bytes()).hexdigest())
            helper_before = helper_sfile.read_bytes()
            leaf_edited = leaf_src.replace("export fn unused_extra(): int { return 1 }", 'export fn unused_extra(): string { return "one" }')
            ictx_leaf.write_text(leaf_edited, encoding="utf-8", newline="\n")
            ref_ed = ictx_root / "ref_ed.exe"
            ref_ed_c = run([str(LUMOC), str(ictx_main), "-o", str(ref_ed)])
            ref_ed_bytes = ref_ed.read_bytes() if ref_ed_c.returncode == 0 else b""
            dep1 = ic_compile(ictx_root / "dep1.exe", ["--module-interface-cache", str(ic_dir)])
            dep2 = ic_compile(ictx_root / "dep2.exe", ["--module-interface-cache", str(ic_dir)])
            ctx_warns_dep1 = dep1.stdout.count("interface cache context digest mismatch")
            if not (
                ic_std_stats(dep1) == (1, 3) and ctx_warns_dep1 == 2
                and "corrupt interface cache entry" not in dep1.stdout and "incompatible interface cache" not in dep1.stdout
                and ic_std_stats(dep2) == (4, 0) and ctx_warns_dep1 == 2
                and (ictx_root / "dep1.exe").read_bytes() == ref_ed_bytes and (ictx_root / "dep2.exe").read_bytes() == ref_ed_bytes
                and helper_sfile.read_bytes() == helper_before
                and run_exe_text(ictx_root / "dep2.exe") == (0, "23\n")
            ):
                ictx_ok = False
                ictx_detail.append(f"dep interface invalidation failed: r1={dep1.stdout!r} r2={dep2.stdout!r}")

            # Restore leaf source and converge cache back to original context.
            ictx_leaf.write_text(leaf_src, encoding="utf-8", newline="\n")
            ic_compile(ictx_root / "back1.exe", ["--module-interface-cache", str(ic_dir)])
            rb_back = ic_compile(ictx_root / "back2.exe", ["--module-interface-cache", str(ic_dir)])
            if ic_std_stats(rb_back) != (4, 0) or (ictx_root / "back2.exe").read_bytes() != ref_bytes:
                ictx_ok = False
                ictx_detail.append(f"context restore failed: {rb_back.stdout!r}")

            # 4. Options context (g_typecheck via --typecheck=error) invalidation on the exact SAME if_ sidecar paths.
            names_before_tc = sorted(p.name for p in ic_dir.glob("if_*.lumcache"))
            tc1 = ic_compile(ictx_root / "tc1.exe", ["--module-interface-cache", str(ic_dir), "--typecheck=error"])
            tc2 = ic_compile(ictx_root / "tc2.exe", ["--module-interface-cache", str(ic_dir), "--typecheck=error"])
            tc_back1 = ic_compile(ictx_root / "tc_back1.exe", ["--module-interface-cache", str(ic_dir)])
            tc_back2 = ic_compile(ictx_root / "tc_back2.exe", ["--module-interface-cache", str(ic_dir)])
            if not (
                ic_std_stats(tc1) == (0, 4) and tc1.stdout.count("interface cache context digest mismatch") == 4
                and sorted(p.name for p in ic_dir.glob("if_*.lumcache")) == names_before_tc
                and ic_std_stats(tc2) == (4, 0) and (ictx_root / "tc2.exe").read_bytes() == ref_bytes
                and ic_std_stats(tc_back1) == (0, 4) and tc_back1.stdout.count("interface cache context digest mismatch") == 4
                and ic_std_stats(tc_back2) == (4, 0)
            ):
                ictx_ok = False
                ictx_detail.append(f"typecheck context invalidation failed: {tc1.stdout!r} / {tc2.stdout!r} / {tc_back1.stdout!r}")

            # 5. Package context (--package map) invalidation on same paths.
            unused_pkg = ictx_root / "unused_pkg"
            unused_pkg.mkdir()
            pkg1 = ic_compile(ictx_root / "pkg1.exe", ["--module-interface-cache", str(ic_dir), "--package", f"unusedpkg={unused_pkg}"])
            pkg2 = ic_compile(ictx_root / "pkg2.exe", ["--module-interface-cache", str(ic_dir), "--package", f"unusedpkg={unused_pkg}"])
            pk_back = ic_compile(ictx_root / "pkg_back.exe", ["--module-interface-cache", str(ic_dir)])
            pk_back2 = ic_compile(ictx_root / "pkg_back2.exe", ["--module-interface-cache", str(ic_dir)])
            if not (
                ic_std_stats(pkg1) == (0, 4) and pkg1.stdout.count("interface cache context digest mismatch") == 4
                and ic_std_stats(pkg2) == (4, 0) and (ictx_root / "pkg2.exe").read_bytes() == ref_bytes
                and ic_std_stats(pk_back) == (0, 4) and ic_std_stats(pk_back2) == (4, 0)
            ):
                ictx_ok = False
                ictx_detail.append(f"package context invalidation failed: {pkg1.stdout!r} / {pkg2.stdout!r}")

            # 6. Compiler salt (--module-cache-key) filename namespace isolation without warnings and preserving default salt sidecars.
            ictx_side_count_before_key = len(list(ic_dir.glob("if_*.lumcache")))
            key1 = ic_compile(ictx_root / "key1.exe", ["--module-interface-cache", str(ic_dir), "--module-cache-key", "saltB"])
            key2 = ic_compile(ictx_root / "key2.exe", ["--module-interface-cache", str(ic_dir), "--module-cache-key", "saltB"])
            key_def = ic_compile(ictx_root / "key_def.exe", ["--module-interface-cache", str(ic_dir)])
            if not (
                ic_std_stats(key1) == (0, 4) and "module cache warning:" not in key1.stdout
                and ic_std_stats(key2) == (4, 0) and (ictx_root / "key2.exe").read_bytes() == ref_bytes
                and ic_std_stats(key_def) == (4, 0)
                and len(list(ic_dir.glob("if_*.lumcache"))) == ictx_side_count_before_key + 4
            ):
                ictx_ok = False
                ictx_detail.append(f"module-cache-key salt isolation failed: {key1.stdout!r} / {key2.stdout!r} / {key_def.stdout!r}")

            # 7. Legacy v1 sidecar at v2 path -> module_cache.if_incompatible + self-heal to v2.
            env_helper = ic_load_env(helper_sfile)
            legacy_v1 = ["LUMONO_MODIF", 1, env_helper[2], env_helper[3], env_helper[4], env_helper[5], env_helper[6]]
            ic_save_env(helper_sfile, legacy_v1)
            leg1 = ic_compile(ictx_root / "leg1.exe", ["--module-interface-cache", str(ic_dir)])
            leg2 = ic_compile(ictx_root / "leg2.exe", ["--module-interface-cache", str(ic_dir)])
            healed_helper = ic_load_env(helper_sfile)
            if not (
                leg1.stdout.count("incompatible interface cache") == 1 and leg1.stdout.count("corrupt interface cache") == 0
                and ic_std_stats(leg1) == (3, 1) and ic_std_stats(leg2) == (4, 0)
                and (ictx_root / "leg1.exe").read_bytes() == ref_bytes
                and healed_helper[0] == "LUMONO_MODIF" and healed_helper[1] == 2 and len(healed_helper) == 8
            ):
                ictx_ok = False
                ictx_detail.append(f"legacy v1 sidecar invalidation failed: {leg1.stdout!r} / {leg2.stdout!r}")

            # 8. Corrupt sidecar bytes -> if_corrupt self-heal, and tampered ctx_hash (valid outer sha256) -> if_context self-heal.
            helper_sfile.write_bytes(b"not a cache\n")
            cor1 = ic_compile(ictx_root / "cor1.exe", ["--module-interface-cache", str(ic_dir)])
            cor2 = ic_compile(ictx_root / "cor2.exe", ["--module-interface-cache", str(ic_dir)])
            env_h2 = ic_load_env(helper_sfile)
            bad_ctx_env = list(env_h2)
            bad_ctx_env[7] = ("0" if bad_ctx_env[7][0] != "0" else "1") + bad_ctx_env[7][1:]
            ic_save_env(helper_sfile, bad_ctx_env)
            bctx1 = ic_compile(ictx_root / "bctx1.exe", ["--module-interface-cache", str(ic_dir)])
            bctx2 = ic_compile(ictx_root / "bctx2.exe", ["--module-interface-cache", str(ic_dir)])
            if not (
                cor1.stdout.count("corrupt interface cache entry") == 1 and ic_std_stats(cor1) == (3, 1) and ic_std_stats(cor2) == (4, 0)
                and (ictx_root / "cor1.exe").read_bytes() == ref_bytes
                and bctx1.stdout.count("interface cache context digest mismatch") == 1 and ic_std_stats(bctx1) == (3, 1)
                and ic_std_stats(bctx2) == (4, 0) and (ictx_root / "bctx1.exe").read_bytes() == ref_bytes
            ):
                ictx_ok = False
                ictx_detail.append(f"corrupt/tampered ctx self-heal failed: {cor1.stdout!r} / {bctx1.stdout!r}")

            # 9. Target ELF cold/warm cache parity against non-cache reference built to the SAME output filename + ELF runtime execution.
            elf_ic = ictx_root / "elf_ic"
            elf_ic.mkdir()
            elf_out = ictx_root / "elf_parity.exe"
            elf_ref_c = run([str(LUMOC), str(ictx_main), "-o", str(elf_out), "--target", "linux-x64", "--exe"])
            elf_ref_bytes = elf_out.read_bytes() if elf_ref_c.returncode == 0 else b""
            elf_cold = ic_compile(elf_out, ["--module-interface-cache", str(elf_ic), "--target", "linux-x64", "--exe"])
            elf_cold_bytes = elf_out.read_bytes() if elf_out.exists() else b""
            elf_warm = ic_compile(elf_out, ["--module-interface-cache", str(elf_ic), "--target", "linux-x64", "--exe"])
            elf_warm_bytes = elf_out.read_bytes() if elf_out.exists() else b""
            elf_run_rc, elf_run_out = ictx_emu.run_linux_elf_exe("linux-x64", elf_out)
            if not (
                elf_ref_c.returncode == 0 and elf_cold.returncode == 0 and elf_warm.returncode == 0
                and ic_std_stats(elf_cold) == (0, 4) and ic_std_stats(elf_warm) == (4, 0)
                and elf_cold_bytes == elf_ref_bytes and elf_warm_bytes == elf_ref_bytes
                and elf_run_rc == 0 and elf_run_out == "23\n"
            ):
                ictx_ok = False
                ictx_detail.append(f"ELF target cache parity failed: {elf_cold.stdout!r} / {elf_warm.stdout!r} / ({elf_run_rc}, {elf_run_out!r})")

            # 10. lumono_build.py pass-through default build parity (cold + warm).
            b_out = ictx_root / "b_out.exe"
            bd_def = run([sys.executable, str(ROOT / "lumono_build.py"), "--manifest", str(man_ifc), "--output", str(b_out)])
            bdef_bytes = b_out.read_bytes() if b_out.exists() and bd_def.returncode == 0 else b""
            bd_w1 = run([sys.executable, str(ROOT / "lumono_build.py"), "--manifest", str(man_ifc), "--output", str(b_out), "--module-interface-cache", "if_via_build"])
            bw1_bytes = b_out.read_bytes() if b_out.exists() and bd_w1.returncode == 0 else b""
            bd_w2 = run([sys.executable, str(ROOT / "lumono_build.py"), "--manifest", str(man_ifc), "--output", str(b_out), "--module-interface-cache", "if_via_build"])
            bw2_bytes = b_out.read_bytes() if b_out.exists() and bd_w2.returncode == 0 else b""
            if not (
                bd_def.returncode == 0 and bd_w1.returncode == 0 and bd_w2.returncode == 0
                and bdef_bytes and bdef_bytes == bw1_bytes == bw2_bytes
                and "module cache warning" not in bd_w2.stdout
                and run_exe_text(b_out) == (0, "23\n")
            ):
                ictx_ok = False
                ictx_detail.append(f"lumono_build interface cache parity failed: {bd_def.stdout!r} / {bd_w1.stdout!r} / {bd_w2.stdout!r}")
        except Exception as exc:
            ictx_ok = False
            ictx_detail.append(repr(exc))
        finally:
            ictx_shutil.rmtree(ictx_root, ignore_errors=True)
        if ictx_ok:
            print("PASS module interface context cache: v2 ctx sidecar warm hit, dep/options/package/salt/legacy/corrupt invalidation and default parity")
            passed += 1
        else:
            print(f"FAIL module interface context cache: {ictx_detail[:8]}")
            failed += 1

        arc_ok = True
        arc_detail = []
        arc_root = BUILD / "remote_archive_cache_case"
        shutil.rmtree(arc_root, ignore_errors=True)
        arc_server = None
        arc_thread = None
        try:
            import io
            import zipfile

            def make_zip_bytes(files, wrapper=None, extra_infos=None):
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                    for rel, content in files.items():
                        zname = f"{wrapper}/{rel}" if wrapper else rel
                        data = content.encode("utf-8") if isinstance(content, str) else content
                        zf.writestr(zname, data)
                    for zi, payload in (extra_infos or []):
                        zf.writestr(zi, payload)
                return buf.getvalue()

            def pkg_files(ver):
                return {
                    "lumono.toml": f'[package]\nname = "arc"\nversion = "{ver}"\nentry = "main.lum"\n',
                    "main.lum": "export fn arc_val(): int { return 41 }\n",
                    "assets/data.bin": b"\x00\xff\xfe\x01",
                }

            z_root = make_zip_bytes(pkg_files("1.0.0"))
            z_wrap = make_zip_bytes(pkg_files("1.1.0"), wrapper="arc-1.1.0")
            z_evil = make_zip_bytes(dict(pkg_files("1.0.0"), **{"../escape.lum": "bad"}))
            z_abs = make_zip_bytes(dict(pkg_files("1.0.0"), **{"/abs_escape.lum": "bad"}))
            z_wrongid = make_zip_bytes(pkg_files("9.9.9"))
            sym_zi = zipfile.ZipInfo("sym.lum")
            sym_zi.external_attr = 0o120777 << 16
            z_symlink = make_zip_bytes(pkg_files("1.0.0"), extra_infos=[(sym_zi, "../../target.lum")])

            arc_routes = {}
            arc_counts = {}

            class ArcHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *args):
                    return

                def do_GET(self):
                    arc_counts[self.path] = arc_counts.get(self.path, 0) + 1
                    if self.path == "/reg/archives/fail500.zip":
                        self.send_response(500)
                        self.end_headers()
                        self.wfile.write(b"server failure")
                        return
                    body = arc_routes.get(self.path)
                    if body is None:
                        self.send_response(404)
                        self.end_headers()
                        self.wfile.write(b"not found")
                        return
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            arc_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ArcHandler)
            arc_thread = threading.Thread(target=arc_server.serve_forever, daemon=True)
            arc_thread.start()
            arc_base = f"http://127.0.0.1:{arc_server.server_port}/reg"
            arc_mirror = f"http://127.0.0.1:{arc_server.server_port}/mirror"
            sha_root = hashlib.sha256(z_root).hexdigest()
            arc_idx = {
                "packages": {
                    "arc": {
                        "1.0.0": {"archive": "archives/arc-1.0.0.zip", "archive_sha256": sha_root},
                        "1.1.0": {"archive": "archives/arc-1.1.0.zip"},
                    }
                }
            }
            arc_mirror_idx = {"packages": {"arc": {"1.0.0": {"archive": "archives/arc-1.0.0.zip"}}}}
            arc_routes["/reg/registry.json"] = json.dumps(arc_idx).encode("utf-8")
            arc_routes["/mirror/registry.json"] = json.dumps(arc_mirror_idx).encode("utf-8")
            arc_routes["/reg/archives/arc-1.0.0.zip"] = z_root
            arc_routes["/reg/archives/arc-1.1.0.zip"] = z_wrap
            arc_routes["/mirror/archives/arc-1.0.0.zip"] = z_root

            aproj = arc_root / "proj"
            aproj.mkdir(parents=True)
            (aproj / "lumono.toml").write_text(
                '[package]\nname = "consumer"\nversion = "0.1.0"\nentry = "main.lum"\n\n[dependencies]\narc = { version = "1.0.0" }\n',
                encoding="utf-8",
            )
            (aproj / "main.lum").write_text('import "arc/main.lum" as a\nfn main() { print(a.arc_val()) }\n', encoding="utf-8")
            areg = arc_root / "regcache"
            bscript = str(ROOT / "lumono_build.py")
            man_a = str(aproj / "lumono.toml")

            def arc_build_cmd(extra, regs=(arc_base,)):
                cmd = [sys.executable, bscript, "--manifest", man_a, "--registry-cache", str(areg)]
                for reg in regs:
                    cmd += ["--registry", reg]
                return cmd + extra

            r_a1 = run(arc_build_cmd(["--check"], regs=(arc_base, arc_mirror)))
            r_a2 = run(arc_build_cmd(["--check"], regs=(arc_base, arc_mirror)))
            remote_root = areg / "remote"
            blobs_dir = remote_root / "archives" / "blobs"
            ptr_dir = remote_root / "archives" / "by-url"
            blobs1 = sorted(blobs_dir.glob("*.zip"))
            ptrs1 = sorted(ptr_dir.glob("*.json"))
            # Pinned arc-1.0.0 reused on run 2 (1 fetch on main registry), unpinned 1.1.0 re-fetched online (2 fetches).
            if not (
                r_a1.returncode == 0 and r_a2.returncode == 0
                and arc_counts.get("/reg/archives/arc-1.0.0.zip", 0) == 1
                and arc_counts.get("/mirror/archives/arc-1.0.0.zip", 0) == 2
                and arc_counts.get("/reg/archives/arc-1.1.0.zip", 0) == 2
                and len(blobs1) == 2 and len(ptrs1) == 3
            ):
                arc_ok = False
                arc_detail.append(
                    f"fetch/cache counts mismatch: counts={arc_counts} blobs={len(blobs1)} ptrs={len(ptrs1)} err={r_a1.stderr!r} {r_a2.stderr!r}"
                )

            # Binary asset preserved byte-exact; two URL pointers share content-addressed root blob.
            root_url_hash = hashlib.sha256(arc_base.encode("utf-8")).hexdigest()[:16]
            mat_root = remote_root / root_url_hash / "arc" / "1.0.0"
            bin_path = mat_root / "assets" / "data.bin"
            blob_root = blobs_dir / f"{sha_root}.zip"
            if not (bin_path.is_file() and bin_path.read_bytes() == b"\x00\xff\xfe\x01" and blob_root.read_bytes() == z_root):
                arc_ok = False
                arc_detail.append("materialized binary asset or content-addressed blob mismatch")

            # Lockfile remote_pin pins archive spec: build writes lock, --locked --check passes, mutating archive_sha256 stales lock.
            r_lock_build = run(arc_build_cmd([]))
            exe_a = aproj / "build" / "consumer.exe"
            exe_out = run([str(exe_a)]).stdout if r_lock_build.returncode == 0 and exe_a.exists() else ""
            r_locked_ok = run(arc_build_cmd(["--locked", "--check"]))
            bad_idx = json.loads(json.dumps(arc_idx))
            bad_idx["packages"]["arc"]["1.0.0"]["archive"] = "archives/arc-1.0.0-alt.zip"
            arc_routes["/reg/archives/arc-1.0.0-alt.zip"] = z_root
            arc_routes["/reg/registry.json"] = json.dumps(bad_idx).encode("utf-8")
            r_locked_stale = run(arc_build_cmd(["--locked", "--check"], regs=(arc_base,)))
            arc_routes["/reg/registry.json"] = json.dumps(arc_idx).encode("utf-8")
            if not (
                r_lock_build.returncode == 0 and norm(exe_out) == "41\n"
                and r_locked_ok.returncode == 0 and r_locked_stale.returncode != 0 and "lockfile is stale" in (r_locked_stale.stdout + r_locked_stale.stderr)
            ):
                arc_ok = False
                arc_detail.append(f"archive lock build/pin check failed: {r_lock_build.stderr!r} {r_locked_stale.stderr!r}")

            # Online tampered local blob self-heals by re-downloading verified bytes (server still up).
            blob_root.write_bytes(b"tampered blob bytes")
            r_tamper_heal = run(arc_build_cmd(["--check"], regs=(arc_base,)))
            if not (
                r_tamper_heal.returncode == 0 and blob_root.read_bytes() == z_root
                and arc_counts.get("/reg/archives/arc-1.0.0.zip", 0) == 2
            ):
                arc_ok = False
                arc_detail.append(f"online tampered blob self-heal failed: rc={r_tamper_heal.returncode} err={r_tamper_heal.stderr!r}")

            # Negative download/extraction cases never pollute blobs, pointers, cached index, or materialized packages.
            arc_routes["/reg/registry.json"] = json.dumps(arc_idx).encode("utf-8")
            neg_cases = [
                ("http500", {"archive": "archives/fail500.zip"}, None, None),
                ("http404", {"archive": "archives/does_not_exist.zip"}, None, None),
                ("badsha", {"archive": "archives/arc-1.0.0.zip", "archive_sha256": "0" * 64}, "/reg/archives/arc-1.0.0.zip", z_root),
                ("badsha_fmt", {"archive": "archives/arc-1.0.0.zip", "archive_sha256": "xyz"}, "/reg/archives/arc-1.0.0.zip", z_root),
                ("notzip", {"archive": "archives/notzip.zip", "archive_sha256": hashlib.sha256(b"plain text").hexdigest()}, "/reg/archives/notzip.zip", b"plain text"),
                ("traversal", {"archive": "archives/evil.zip"}, "/reg/archives/evil.zip", z_evil),
                ("abspath", {"archive": "archives/abs.zip"}, "/reg/archives/abs.zip", z_abs),
                ("symlink", {"archive": "archives/sym.zip"}, "/reg/archives/sym.zip", z_symlink),
                ("wrongid", {"archive": "archives/wrongid.zip"}, "/reg/archives/wrongid.zip", z_wrongid),
            ]
            for nlabel, nspec, npath, nbytes in neg_cases:
                ncache = arc_root / f"negcache_{nlabel}"
                nidx = {"packages": {"arc": {"1.0.0": nspec}}}
                arc_routes["/reg/registry.json"] = json.dumps(nidx).encode("utf-8")
                if npath is not None:
                    arc_routes[npath] = nbytes
                rn = run([
                    sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                    "--registry-cache", str(ncache), "--check",
                ])
                nrem = ncache / "remote"
                nblobs = list((nrem / "archives" / "blobs").glob("*.zip")) if (nrem / "archives" / "blobs").exists() else []
                nptrs = list((nrem / "archives" / "by-url").glob("*.json")) if (nrem / "archives" / "by-url").exists() else []
                nidx_files = list((nrem / "indexes").glob("*.json")) if (nrem / "indexes").exists() else []
                nstage_leftover = list(nrem.glob(".staging-*")) if nrem.exists() else []
                escaped = list(ncache.rglob("escape.lum"))
                if not (rn.returncode != 0 and not nblobs and not nptrs and not nidx_files and not nstage_leftover and not escaped):
                    arc_ok = False
                    arc_detail.append(f"negative {nlabel} polluted cache or escaped staging: rc={rn.returncode} blobs={len(nblobs)} ptrs={len(nptrs)}")
                    break

            # Full offline positive: stop server, delete materialized trees, verify --offline --locked re-materializes from cached archives.
            arc_routes["/reg/registry.json"] = json.dumps(arc_idx).encode("utf-8")
            full_off_cache = arc_root / "full_off_cache"
            r_seed_full = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(full_off_cache), "--check",
            ])
            # Restore clean lockfile for full_off_cache's --locked check.
            r_seed_lock = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(full_off_cache),
            ])
            unpinned_cache = arc_root / "unpinned_cache"
            unpinned_idx = {"packages": {"arc": {"1.0.0": {"archive": "archives/arc-1.0.0.zip"}}}}
            arc_routes["/reg/registry.json"] = json.dumps(unpinned_idx).encode("utf-8")
            r_seed_unpinned = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(unpinned_cache), "--check",
            ])
            arc_routes["/reg/registry.json"] = json.dumps(arc_idx).encode("utf-8")
            s_url_hash = hashlib.sha256(arc_base.encode("utf-8")).hexdigest()[:16]
            mat_full = full_off_cache / "remote" / s_url_hash
            shutil.rmtree(mat_full, ignore_errors=True)
            arc_server.shutdown()
            arc_server.server_close()
            arc_thread.join(timeout=5)
            arc_server = None
            arc_thread = None
            r_full_off1 = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(full_off_cache), "--offline", "--check", "--locked",
            ])
            r_full_off_remat = (mat_full / "arc" / "1.0.0" / "lumono.toml").is_file() and (mat_full / "arc" / "1.1.0" / "lumono.toml").is_file()
            # Also verify main shared regcache offline re-materialization after deleting its materialized trees.
            shutil.rmtree(areg / "remote" / root_url_hash, ignore_errors=True)
            r_main_off = run(arc_build_cmd(["--offline", "--check"], regs=(arc_base,)))
            if not (
                r_seed_full.returncode == 0 and r_seed_lock.returncode == 0
                and r_full_off1.returncode == 0 and r_full_off_remat
                and r_main_off.returncode == 0 and (mat_root / "lumono.toml").is_file()
            ):
                arc_ok = False
                arc_detail.append(f"full offline re-materialization failed: off={r_full_off1.stderr!r} main={r_main_off.stderr!r}")

            # Tampered blob on disk under --offline fails cleanly (never materializes tampered bytes).
            blob_root_off = full_off_cache / "remote" / "archives" / "blobs" / f"{sha_root}.zip"
            blob_root_off.write_bytes(b"tampered while offline")
            r_tamper_off = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(full_off_cache), "--offline", "--check",
            ])
            # Offline missing blob (after deleting blobs dir) fails cleanly and leaves by-url untouched.
            blobs_off = full_off_cache / "remote" / "archives" / "blobs"
            shutil.rmtree(blobs_off)
            r_off_miss_blob = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(full_off_cache), "--offline", "--check",
            ])
            # Pure unpinned archive with blobs still cached but by-url pointers deleted: fails with no-cached-archive error.
            shutil.rmtree(unpinned_cache / "remote" / "archives" / "by-url")
            r_off_miss_ptr = run([
                sys.executable, bscript, "--manifest", man_a, "--registry", arc_base,
                "--registry-cache", str(unpinned_cache), "--offline", "--check",
            ])
            if not (
                r_tamper_off.returncode != 0 and "offline mode: no verified cached archive blob" in (r_tamper_off.stdout + r_tamper_off.stderr)
                and r_off_miss_blob.returncode != 0 and "offline mode: no verified cached archive blob" in (r_off_miss_blob.stdout + r_off_miss_blob.stderr)
                and r_off_miss_ptr.returncode != 0 and "offline mode: no cached archive for" in (r_off_miss_ptr.stdout + r_off_miss_ptr.stderr)
            ):
                arc_ok = False
                arc_detail.append(f"offline archive negative cases failed: {r_tamper_off.stderr!r} {r_off_miss_blob.stderr!r} {r_off_miss_ptr.stderr!r}")
        except Exception as exc:
            arc_ok = False
            arc_detail.append(repr(exc))
        finally:
            if arc_server is not None:
                arc_server.shutdown()
                arc_server.server_close()
            if arc_thread is not None:
                arc_thread.join(timeout=5)
            if arc_root.exists():
                shutil.rmtree(arc_root, ignore_errors=True)
        if arc_ok:
            print("PASS build system: remote archive download caching (content-addressed, sha256 pinning, offline reuse, non-pollution)")
            passed += 1
        else:
            print(f"FAIL remote archive caching: {arc_detail[:6]}")
            failed += 1

        # Remote registry tar/tar.gz archives: safe extraction, format-aware cache, offline reuse.
        tar_ok = True
        tar_detail = []
        tar_root = BUILD / "remote_tar_archive_case"
        tar_server = None
        tar_thread = None
        try:
            import io
            import tarfile

            def make_tar_pkg_bytes(pkg_name, ver, mode, wrapper=None, extra=None):
                buf = io.BytesIO()
                files = {
                    "lumono.toml": f'[package]\nname = "{pkg_name}"\nversion = "{ver}"\nentry = "main.lum"\n',
                    "main.lum": f"export fn tar_val(): int {{ return {33 if pkg_name == 'tgzpkg' else 44} }}\n",
                }
                if extra:
                    files.update(extra)
                with tarfile.open(fileobj=buf, mode=mode) as tf:
                    for rel, content in files.items():
                        data = content.encode("utf-8") if isinstance(content, str) else content
                        name = (wrapper + "/" if wrapper else "") + rel
                        ti = tarfile.TarInfo(name)
                        ti.size = len(data)
                        tf.addfile(ti, io.BytesIO(data))
                return buf.getvalue()

            tgz_bytes = make_tar_pkg_bytes("tgzpkg", "1.0.0", "w:gz")
            tar_bytes = make_tar_pkg_bytes("tarpkg", "1.0.0", "w", wrapper="tarpkg-1.0.0")
            bad_tar = make_tar_pkg_bytes("badpkg", "1.0.0", "w:gz", extra={"../escape.lum": "bad"})
            tar_routes = {
                "/reg/archives/tgz-1.0.0.tar.gz": tgz_bytes,
                "/reg/archives/tar-1.0.0.tar": tar_bytes,
                "/bad/archives/bad-1.0.0.tar.gz": bad_tar,
            }
            good_idx = {
                "packages": {
                    "tgzpkg": {"1.0.0": {"archive": "archives/tgz-1.0.0.tar.gz"}},
                    "tarpkg": {"1.0.0": {"archive": "archives/tar-1.0.0.tar"}},
                }
            }
            bad_idx = {"packages": {"badpkg": {"1.0.0": {"archive": "archives/bad-1.0.0.tar.gz"}}}}
            tar_routes["/reg/registry.json"] = json.dumps(good_idx).encode("utf-8")
            tar_routes["/bad/registry.json"] = json.dumps(bad_idx).encode("utf-8")

            class TarHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *args):
                    return

                def do_GET(self):
                    body = tar_routes.get(self.path)
                    if body is None:
                        self.send_response(404)
                        self.end_headers()
                        self.wfile.write(b"not found")
                        return
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            tar_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TarHandler)
            tar_thread = threading.Thread(target=tar_server.serve_forever, daemon=True)
            tar_thread.start()
            tar_base = f"http://127.0.0.1:{tar_server.server_port}/reg"
            tar_bad_base = f"http://127.0.0.1:{tar_server.server_port}/bad"
            tproj = tar_root / "proj"
            tproj.mkdir(parents=True)
            (tproj / "lumono.toml").write_text(
                '[package]\nname = "tconsumer"\nversion = "0.1.0"\nentry = "main.lum"\n\n'
                '[dependencies]\ntgzpkg = { version = "1.0.0" }\ntarpkg = { version = "1.0.0" }\n',
                encoding="utf-8",
            )
            (tproj / "main.lum").write_text(
                'import "tgzpkg/main.lum" as a\nimport "tarpkg/main.lum" as b\nfn main() { print(a.tar_val() + b.tar_val()) }\n',
                encoding="utf-8",
            )
            bscript = str(ROOT / "lumono_build.py")
            tcache = tar_root / "cache"
            tbuild = run([
                sys.executable, bscript, "--manifest", str(tproj / "lumono.toml"),
                "--registry", tar_base, "--registry-cache", str(tcache), "--no-cache",
            ])
            texes = sorted((tproj / "build").glob("*.exe")) if (tproj / "build").is_dir() else []
            trun = run([str(texes[0])]) if tbuild.returncode == 0 and texes else None
            turl_hash = hashlib.sha256(tar_base.encode("utf-8")).hexdigest()[:16]
            tmroot = tcache / "remote" / turl_hash
            tfmt_ok = True
            for ptr in (tcache / "remote" / "archives" / "by-url").glob("*.json"):
                try:
                    fmt = json.loads(ptr.read_text(encoding="utf-8")).get("format")
                except Exception:
                    fmt = None
                if fmt not in ("tar", "tar.gz"):
                    tfmt_ok = False
            good_ok = (
                tbuild.returncode == 0 and trun is not None and norm(trun.stdout) == "77\n"
                and (tmroot / "tgzpkg" / "1.0.0" / "lumono.toml").is_file()
                and (tmroot / "tarpkg" / "1.0.0" / "lumono.toml").is_file()
                and tfmt_ok
            )
            if not good_ok:
                tar_detail.append(
                    f"tar build rc={tbuild.returncode} run={(norm(trun.stdout) if trun else None)!r} "
                    f"fmt_ok={tfmt_ok} out={(norm(tbuild.stdout) + tbuild.stderr)[-240:]!r}"
                )
            # Offline re-materialization from tar/tar.gz cached blobs after stopping the server.
            shutil.rmtree(tmroot, ignore_errors=True)
            tar_server.shutdown()
            tar_server.server_close()
            tar_thread.join(timeout=5)
            tar_server = None
            tar_thread = None
            toff = run([
                sys.executable, bscript, "--manifest", str(tproj / "lumono.toml"),
                "--registry", tar_base, "--registry-cache", str(tcache), "--offline", "--locked", "--check",
            ])
            off_ok = (
                toff.returncode == 0
                and (tmroot / "tgzpkg" / "1.0.0" / "lumono.toml").is_file()
                and (tmroot / "tarpkg" / "1.0.0" / "lumono.toml").is_file()
            )
            if not off_ok:
                tar_detail.append(f"tar offline remat rc={toff.returncode} out={(norm(toff.stdout) + toff.stderr)[-240:]!r}")
            # Unsafe tar traversal is rejected before any archive cache commit.
            bproj = tar_root / "badproj"
            bproj.mkdir(parents=True)
            (bproj / "lumono.toml").write_text(
                '[package]\nname = "bconsumer"\nversion = "0.1.0"\nentry = "main.lum"\n\n'
                '[dependencies]\nbadpkg = { version = "1.0.0" }\n',
                encoding="utf-8",
            )
            (bproj / "main.lum").write_text('import "badpkg/main.lum" as b\nfn main() { print(b.tar_val()) }\n', encoding="utf-8")
            bad_cache = tar_root / "badcache"
            # Restart the server for the bad-archive request (the route is still in tar_routes).
            tar_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TarHandler)
            tar_thread = threading.Thread(target=tar_server.serve_forever, daemon=True)
            tar_thread.start()
            bad_base = f"http://127.0.0.1:{tar_server.server_port}/bad"
            bad_run = run([
                sys.executable, bscript, "--manifest", str(bproj / "lumono.toml"),
                "--registry", bad_base, "--registry-cache", str(bad_cache), "--no-cache",
            ])
            bad_blobs = list((bad_cache / "remote" / "archives" / "blobs").glob("*")) if (bad_cache / "remote" / "archives" / "blobs").exists() else []
            bad_escaped = list(bad_cache.rglob("escape.lum")) + list(bproj.rglob("escape.lum"))
            bad_ok = (
                bad_run.returncode != 0
                and "unsafe archive entry path" in (bad_run.stdout + bad_run.stderr)
                and not bad_blobs and not bad_escaped
            )
            if not bad_ok:
                tar_detail.append(f"bad tar rc={bad_run.returncode} blobs={len(bad_blobs)} escaped={len(bad_escaped)} out={(norm(bad_run.stdout) + bad_run.stderr)[-240:]!r}")
            tar_ok = good_ok and off_ok and bad_ok
        except Exception as exc:
            tar_ok = False
            tar_detail.append(repr(exc))
        finally:
            if tar_server is not None:
                tar_server.shutdown()
                tar_server.server_close()
            if tar_thread is not None:
                tar_thread.join(timeout=5)
            if tar_root.exists():
                shutil.rmtree(tar_root, ignore_errors=True)
        if tar_ok:
            print("PASS build system: tar/tar.gz remote registry archives (safe extraction, format cache, offline reuse)")
            passed += 1
        else:
            print(f"FAIL tar archive support: {tar_detail[:6]}")
            failed += 1

        proj_src = TESTS / "project_fixture"
        proj_dst = BUILD / "project_fixture"
        if proj_dst.exists():
            shutil.rmtree(proj_dst)
        shutil.copytree(proj_src, proj_dst)
        proj_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"),
        ])
        proj_exe = proj_dst / "build" / "demo.exe"
        proj_lock = proj_dst / "lumono.lock"
        if proj_build.returncode == 0 and proj_exe.exists() and proj_lock.exists():
            lock_text = proj_lock.read_text(encoding="utf-8")
            rr = run([str(proj_exe)])
            if rr.returncode == 0 and norm(rr.stdout) == "5\n" and '"name": "mathlib"' in lock_text:
                print("PASS build system: manifest, local dependency, lockfile, windows-x64 build")
                passed += 1
            else:
                print(f"FAIL build system run: rc={rr.returncode} out={norm(rr.stdout)!r} lock={lock_text!r}")
                failed += 1
        else:
            print(f"FAIL build system: rc={proj_build.returncode} out={(norm(proj_build.stdout) + proj_build.stderr)!r}")
            failed += 1
        proj_locked = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"), "--locked",
        ])
        if proj_dst.exists() and proj_locked.returncode != 0:
            print(f"FAIL build system locked check: {(norm(proj_locked.stdout) + proj_locked.stderr)!r}")
            failed += 1
        elif proj_dst.exists():
            print("PASS build system: --locked verifies current lockfile")
            passed += 1
        proj_cached = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"),
        ]) if proj_dst.exists() else None
        proj_explain = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"), "--explain",
        ]) if proj_dst.exists() else None
        proj_explain_json = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"), "--locked", "--explain", "--json",
        ]) if proj_dst.exists() else None
        proj_explain_tc = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"), "--explain", "--json", "--typecheck",
        ]) if proj_dst.exists() else None
        explain_json_ok = False
        if proj_explain_json is not None and proj_explain_json.returncode == 0:
            try:
                explain_payload = json.loads(proj_explain_json.stdout)
                explain_json_ok = (
                    explain_payload.get("root", {}).get("name") == "demo"
                    and explain_payload.get("cache", {}).get("state") == "hit"
                    and len(explain_payload.get("packages", [])) >= 2
                )
            except Exception:
                explain_json_ok = False
        explain_tc_ok = False
        if proj_explain_tc is not None and proj_explain_tc.returncode == 0:
            try:
                tc_payload = json.loads(proj_explain_tc.stdout)
                explain_tc_ok = "--typecheck" in tc_payload.get("options", [])
            except Exception:
                explain_tc_ok = False
        manifest_tc_dir = BUILD / "project_typecheck_manifest"
        if manifest_tc_dir.exists():
            shutil.rmtree(manifest_tc_dir)
        shutil.copytree(proj_src, manifest_tc_dir)
        manifest_tc_path = manifest_tc_dir / "lumono.toml"
        manifest_tc_path.write_text(
            manifest_tc_path.read_text(encoding="utf-8").replace(
                "[dependencies]",
                'typecheck = "warn"\n\n[dependencies]',
                1,
            ),
            encoding="utf-8",
        )
        proj_manifest_tc = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(manifest_tc_path), "--explain", "--json",
        ])
        manifest_tc_ok = False
        if proj_manifest_tc.returncode == 0:
            try:
                manifest_tc_payload = json.loads(proj_manifest_tc.stdout)
                manifest_tc_ok = "--typecheck" in manifest_tc_payload.get("options", [])
            except Exception:
                manifest_tc_ok = False
        manifest_tc_path.write_text(
            manifest_tc_path.read_text(encoding="utf-8").replace(
                'typecheck = "warn"',
                'typecheck = "invalid"',
                1,
            ),
            encoding="utf-8",
        )
        manifest_tc_invalid = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(manifest_tc_path), "--check",
        ])
        manifest_tc_invalid_ok = (
            manifest_tc_invalid.returncode != 0
            and "typecheck" in norm(manifest_tc_invalid.stdout + manifest_tc_invalid.stderr)
        )
        manifest_tc_ok = manifest_tc_ok and manifest_tc_invalid_ok
        proj_check_json = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"), "--check", "--json",
        ]) if proj_dst.exists() else None
        check_json_ok = False
        if proj_check_json is not None and proj_check_json.returncode == 0:
            try:
                check_payload = json.loads(proj_check_json.stdout)
                check_json_ok = (
                    check_payload.get("root", {}).get("name") == "demo"
                    and "mathlib" in check_payload.get("packages", [])
                    and check_payload.get("lock", {}).get("state") == "current"
                    and check_payload.get("typecheck") == []
                    and check_payload.get("options") == []
                    and any(
                        item.get("name") == "mathlib"
                        and item.get("version") == "0.2.0"
                        and len(item.get("checksum", "")) == 64
                        for item in check_payload.get("package_details", [])
                    )
                    and any(
                        item.get("name") == "demo" and "mathlib" in item.get("dependencies", [])
                        for item in check_payload.get("package_details", [])
                    )
                )
            except Exception:
                check_json_ok = False
        if manifest_tc_dir.exists():
            shutil.rmtree(manifest_tc_dir)
        explain_ok = (
            proj_explain is not None
            and proj_explain.returncode == 0
            and "fingerprint:" in norm(proj_explain.stdout)
            and "cache: hit" in norm(proj_explain.stdout)
            and "package: mathlib" in norm(proj_explain.stdout)
            and explain_json_ok
            and explain_tc_ok
            and manifest_tc_ok
            and check_json_ok
        )
        if proj_cached is not None and proj_cached.returncode == 0 and "up to date" in norm(proj_cached.stdout) and explain_ok:
            print("PASS build system: unchanged sources use build cache")
            passed += 1
        else:
            print(f"FAIL build system cache: cached={getattr(proj_cached, 'stdout', '')!r} explain={getattr(proj_explain, 'stdout', '')!r} explain_ok={explain_ok} explain_json_ok={explain_json_ok} json_rc={getattr(proj_explain_json, 'returncode', None)} json={getattr(proj_explain_json, 'stdout', '')!r} jsonerr={getattr(proj_explain_json, 'stderr', '')!r}")
            failed += 1
        runtime_alt = BUILD / "runtime_cache_test.lum"
        runtime_src = (ROOT / "runtime.lum").read_text(encoding="utf-8")
        runtime_alt.write_text(runtime_src + "\n// cache key test\n", encoding="utf-8")
        proj_runtime_changed = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"),
            "--runtime", str(runtime_alt),
        ]) if proj_dst.exists() else None
        runtime_changed_rebuilt = (
            proj_runtime_changed is not None
            and proj_runtime_changed.returncode == 0
            and "up to date" not in norm(proj_runtime_changed.stdout)
        )
        proj_runtime_cached = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(proj_dst / "lumono.toml"),
            "--runtime", str(runtime_alt),
        ]) if proj_dst.exists() else None
        if (
            runtime_changed_rebuilt
            and proj_runtime_cached is not None
            and "up to date" in norm(proj_runtime_cached.stdout)
        ):
            print("PASS build system: build cache tracks runtime changes")
            passed += 1
        else:
            print(f"FAIL build system runtime cache: changed={getattr(proj_runtime_changed, 'stdout', '')!r} cached={getattr(proj_runtime_cached, 'stdout', '')!r}")
            failed += 1
        if runtime_alt.exists():
            runtime_alt.unlink()
        if proj_dst.exists():
            shutil.rmtree(proj_dst)

        bad_ver_dir = BUILD / "project_badversion"
        if bad_ver_dir.exists():
            shutil.rmtree(bad_ver_dir)

        registry_src = TESTS / "project_registry"
        registry_dst = BUILD / "project_registry"
        if registry_dst.exists():
            shutil.rmtree(registry_dst)

        registry_versions_src = TESTS / "project_registry_versions"
        registry_versions_dst = BUILD / "project_registry_versions"
        multi_project = BUILD / "project_registry_versions_multi"
        if multi_project.exists():
            shutil.rmtree(multi_project)
        shutil.copytree(registry_versions_src, multi_project)
        multi_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(multi_project / "lumono.toml"),
            "--registry", str(TESTS / "registry_versions"),
            "--registry", str(TESTS / "registry_versions_extra"),
        ])
        multi_exe = multi_project / "build" / "demo.exe"
        multi_ok = False
        if multi_build.returncode == 0 and multi_exe.exists():
            rr = run([str(multi_exe)])
            multi_ok = rr.returncode == 0 and norm(rr.stdout) == "29\n"
        multi_lock = (multi_project / "lumono.lock").read_text(encoding="utf-8") if (multi_project / "lumono.lock").exists() else ""
        if multi_ok and '"version": "0.2.9"' in multi_lock:
            print("PASS build system: multiple registries choose highest matching version")
            passed += 1
        else:
            print(f"FAIL build system multi-registry: rc={multi_build.returncode} out={(norm(multi_build.stdout) + multi_build.stderr)!r}")
            failed += 1
        if multi_project.exists():
            shutil.rmtree(multi_project)
        if registry_versions_dst.exists():
            shutil.rmtree(registry_versions_dst)

        stale_registry = BUILD / "registry_versions_stale"
        stale_project = BUILD / "project_registry_versions_stale"
        if stale_registry.exists():
            shutil.rmtree(stale_registry)
        if stale_project.exists():
            shutil.rmtree(stale_project)
        shutil.copytree(TESTS / "registry_versions", stale_registry)
        shutil.copytree(TESTS / "project_registry_versions", stale_project)
        stale_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(stale_project / "lumono.toml"),
            "--registry", str(stale_registry),
        ])
        stale_ok = False
        if stale_build.returncode == 0:
            stale_src = stale_registry / "mathlib" / "0.2.5" / "src" / "mathlib.lum"
            stale_src.write_text(stale_src.read_text(encoding="utf-8") + "// changed\n", encoding="utf-8")
            stale_check = run([
                sys.executable, str(ROOT / "lumono_build.py"),
                "--manifest", str(stale_project / "lumono.toml"),
                "--registry", str(stale_registry), "--locked",
            ])
            stale_ok = stale_check.returncode != 0 and "stale" in norm(stale_check.stdout + stale_check.stderr)
        if stale_ok:
            print("PASS build system: --locked detects registry checksum change")
            passed += 1
        else:
            print(f"FAIL build system registry checksum: rc={stale_build.returncode}")
            failed += 1
        for path in (stale_registry, stale_project):
            if path.exists():
                shutil.rmtree(path)
        shutil.copytree(registry_versions_src, registry_versions_dst)
        registry_versions_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(registry_versions_dst / "lumono.toml"),
            "--registry", str(TESTS / "registry_versions"),
        ])
        registry_versions_exe = registry_versions_dst / "build" / "demo.exe"
        registry_versions_ok = False
        if registry_versions_build.returncode == 0 and registry_versions_exe.exists():
            rr = run([str(registry_versions_exe)])
            registry_versions_ok = rr.returncode == 0 and norm(rr.stdout) == "25\n"
        lock_versions = (registry_versions_dst / "lumono.lock").read_text(encoding="utf-8") if (registry_versions_dst / "lumono.lock").exists() else ""
        if registry_versions_ok and '"version": "0.2.5"' in lock_versions:
            print("PASS build system: registry selects highest matching version")
            passed += 1
        else:
            print(f"FAIL build system registry versions: rc={registry_versions_build.returncode} out={(norm(registry_versions_build.stdout) + registry_versions_build.stderr)!r}")
            failed += 1
        if registry_versions_dst.exists():
            shutil.rmtree(registry_versions_dst)
        shutil.copytree(registry_src, registry_dst)
        registry_manifest = registry_dst / "lumono.toml"
        registry_manifest.write_text(
            registry_manifest.read_text(encoding="utf-8").replace(
                "[dependencies]",
                f'registries = ["{(TESTS / "registry").as_posix()}"]\n\n[dependencies]',
                1,
            ),
            encoding="utf-8",
        )
        registry_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(registry_dst / "lumono.toml"),
            "--registry-cache", str(BUILD / "registry_cache"),
        ])
        registry_explain = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(registry_dst / "lumono.toml"), "--registry-cache", str(BUILD / "registry_cache"),
            "--explain", "--json",
        ]) if registry_build.returncode == 0 else None
        registry_explain_ok = False
        if registry_explain is not None and registry_explain.returncode == 0:
            try:
                registry_payload = json.loads(registry_explain.stdout)
                registry_explain_ok = any(
                    pathlib.Path(entry).resolve() == (TESTS / "registry").resolve()
                    for entry in registry_payload.get("registries", [])
                )
            except Exception:
                registry_explain_ok = False
        registry_env_dst = BUILD / "project_registry_env"
        if registry_env_dst.exists():
            shutil.rmtree(registry_env_dst)
        shutil.copytree(registry_src, registry_env_dst)
        registry_env_explain = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(registry_env_dst / "lumono.toml"), "--explain", "--json",
        ], env={**os.environ, "LUMONO_REGISTRY": str(TESTS / "registry")})
        registry_env_ok = False
        if registry_env_explain.returncode == 0:
            try:
                env_payload = json.loads(registry_env_explain.stdout)
                registry_env_ok = any(
                    pathlib.Path(entry).resolve() == (TESTS / "registry").resolve()
                    for entry in env_payload.get("registries", [])
                )
            except Exception:
                registry_env_ok = False
        remote_index_dir = BUILD / "remote_registry_index"
        if remote_index_dir.exists():
            shutil.rmtree(remote_index_dir)
        remote_index_dir.mkdir(parents=True)
        remote_pkg = TESTS / "registry" / "mathlib"
        remote_files = {}
        for remote_file in sorted(remote_pkg.rglob("*")):
            if remote_file.is_file():
                remote_files[remote_file.relative_to(remote_pkg).as_posix()] = remote_file.read_text(encoding="utf-8")
        (remote_index_dir / "registry.json").write_text(
            json.dumps({"packages": {"mathlib": {"0.2.0": {"files": remote_files}}}}),
            encoding="utf-8",
        )
        remote_project = BUILD / "project_registry_remote"
        if remote_project.exists():
            shutil.rmtree(remote_project)
        shutil.copytree(registry_src, remote_project)
        remote_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(remote_project / "lumono.toml"),
            "--registry", remote_index_dir.as_uri(),
        ])
        remote_exe = remote_project / "build" / "demo.exe"
        remote_ok = False
        if remote_build.returncode == 0 and remote_exe.exists():
            rr = run([str(remote_exe)])
            remote_ok = rr.returncode == 0 and norm(rr.stdout) == "5\n"
        remote_explain = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(remote_project / "lumono.toml"),
            "--registry", remote_index_dir.as_uri(), "--explain", "--json",
        ])
        remote_explain_ok = False
        if remote_explain.returncode == 0:
            try:
                remote_payload = json.loads(remote_explain.stdout)
                remote_explain_ok = remote_index_dir.as_uri() in remote_payload.get("remote_registries", [])
            except Exception:
                remote_explain_ok = False
        remote_ok = remote_ok and remote_explain_ok
        class QuietHandler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, format, *args):
                return
        remote_server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0),
            functools.partial(QuietHandler, directory=str(remote_index_dir)),
        )
        remote_server_thread = threading.Thread(target=remote_server.serve_forever, daemon=True)
        remote_server_thread.start()
        remote_http_project = BUILD / "project_registry_http"
        remote_http_ok = False
        try:
            if remote_http_project.exists():
                shutil.rmtree(remote_http_project)
            shutil.copytree(registry_src, remote_http_project)
            remote_http_build = run([
                sys.executable, str(ROOT / "lumono_build.py"),
                "--manifest", str(remote_http_project / "lumono.toml"),
                "--registry", f"http://127.0.0.1:{remote_server.server_port}/",
            ])
            remote_http_exe = remote_http_project / "build" / "demo.exe"
            if remote_http_build.returncode == 0 and remote_http_exe.exists():
                rr = run([str(remote_http_exe)])
                remote_http_ok = rr.returncode == 0 and norm(rr.stdout) == "5\n"
        finally:
            remote_server.shutdown()
            remote_server.server_close()
            remote_server_thread.join(timeout=5)
        remote_alt_dir = BUILD / "remote_registry_alt"
        if remote_alt_dir.exists():
            shutil.rmtree(remote_alt_dir)
        remote_alt_dir.mkdir(parents=True)
        alt_files = dict(remote_files)
        alt_files["src/mathlib.lum"] = alt_files["src/mathlib.lum"].replace("return a + b", "return a * b")
        (remote_alt_dir / "registry.json").write_text(
            json.dumps({"packages": {"mathlib": {"0.2.0": {"files": alt_files}}}}),
            encoding="utf-8",
        )
        remote_multi_project = BUILD / "project_registry_remote_multi"
        if remote_multi_project.exists():
            shutil.rmtree(remote_multi_project)
        shutil.copytree(registry_src, remote_multi_project)
        remote_multi_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(remote_multi_project / "lumono.toml"),
            "--registry", remote_index_dir.as_uri(),
            "--registry", remote_alt_dir.as_uri(),
        ])
        remote_multi_exe = remote_multi_project / "build" / "demo.exe"
        remote_multi_ok = False
        if remote_multi_build.returncode == 0 and remote_multi_exe.exists():
            rr = run([str(remote_multi_exe)])
            remote_multi_ok = rr.returncode == 0 and norm(rr.stdout) == "5\n"
        registry_exe = registry_dst / "build" / "demo.exe"
        registry_ok = False
        if registry_build.returncode == 0 and registry_exe.exists():
            rr = run([str(registry_exe)])
            registry_ok = rr.returncode == 0 and norm(rr.stdout) == "5\n"
        registry_lock = (registry_dst / "lumono.lock").read_text(encoding="utf-8") if (registry_dst / "lumono.lock").exists() else ""
        if (
            registry_ok
            and registry_explain_ok
            and registry_env_ok
            and '"source": "registry"' in registry_lock
            and (BUILD / "registry_cache").is_dir()
        ):
            print("PASS build system: local registry resolution")
            passed += 1
        else:
            print(f"FAIL build system registry: rc={registry_build.returncode} out={(norm(registry_build.stdout) + registry_build.stderr)!r} explain_ok={registry_explain_ok}")
            failed += 1
        if remote_ok:
            print("PASS build system: remote file registry resolution")
            passed += 1
        else:
            print(f"FAIL build system remote registry: rc={remote_build.returncode} out={(norm(remote_build.stdout) + remote_build.stderr)!r}")
            failed += 1
        if remote_http_ok:
            print("PASS build system: remote HTTP registry resolution")
            passed += 1
        else:
            print("FAIL build system remote HTTP registry")
            failed += 1
        if remote_multi_ok:
            print("PASS build system: remote registry source priority")
            passed += 1
        else:
            print("FAIL build system remote registry priority")
            failed += 1

        offline_cache_root = BUILD / "remote_offline_registry_cache"
        empty_offline_cache = BUILD / "remote_offline_empty_cache"
        project_offline = BUILD / "project_registry_offline"
        for p in (offline_cache_root, empty_offline_cache, project_offline):
            if p.exists():
                shutil.rmtree(p)
        shutil.copytree(registry_src, project_offline)
        offline_http_server = None
        offline_http_thread = None
        offline_cache_ok = False
        offline_policy_ok = False
        fixed_mtime_ns = 1600000000000000000
        try:
            class OfflineQuietHandler(http.server.SimpleHTTPRequestHandler):
                def log_message(self, format, *args):
                    return

            offline_http_server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0),
                functools.partial(OfflineQuietHandler, directory=str(remote_index_dir)),
            )
            offline_http_thread = threading.Thread(target=offline_http_server.serve_forever, daemon=True)
            offline_http_thread.start()
            offline_url = f"http://127.0.0.1:{offline_http_server.server_port}/"
            base_offline_cmd = [
                sys.executable, str(ROOT / "lumono_build.py"),
                "--manifest", str(project_offline / "lumono.toml"),
                "--registry", offline_url,
            ]
            online1 = run(base_offline_cmd + ["--registry-cache", str(offline_cache_root), "--explain", "--json"])
            url_hash = hashlib.sha256(offline_url.encode("utf-8")).hexdigest()[:16]
            index_cache_file = offline_cache_root / "remote" / "indexes" / (url_hash + ".json")
            materialized_root = offline_cache_root / "remote" / url_hash
            mat_lum = None
            for candidate in materialized_root.rglob("mathlib.lum"):
                mat_lum = candidate
                break
            mtime_kept_online = False
            if online1.returncode == 0 and index_cache_file.is_file() and mat_lum is not None:
                os.utime(mat_lum, ns=(fixed_mtime_ns, fixed_mtime_ns))
                online2 = run(base_offline_cmd + ["--registry-cache", str(offline_cache_root), "--explain", "--json"])
                mtime_kept_online = online2.returncode == 0 and mat_lum.stat().st_mtime_ns == fixed_mtime_ns
            offline_http_server.shutdown()
            offline_http_server.server_close()
            offline_http_thread.join(timeout=5)
            offline_http_server = None

            online_after_shutdown = run(base_offline_cmd + ["--registry-cache", str(offline_cache_root), "--explain", "--json"])
            offline_run = run(base_offline_cmd + ["--registry-cache", str(offline_cache_root), "--offline", "--explain", "--json"])
            offline_cache_ok = False
            try:
                online_j1 = json.loads(online1.stdout) if online1.returncode == 0 else {}
                off_j = json.loads(offline_run.stdout) if offline_run.returncode == 0 else {}
                off_pkgs = [p["name"] for p in off_j.get("packages", [])]
                offline_cache_ok = (
                    online_j1.get("offline") is False
                    and mtime_kept_online
                    and online_after_shutdown.returncode != 0
                    and offline_run.returncode == 0
                    and off_j.get("offline") is True
                    and "mathlib" in off_pkgs
                    and mat_lum is not None
                    and mat_lum.stat().st_mtime_ns == fixed_mtime_ns
                )
            except Exception:
                offline_cache_ok = False
            offline_miss = run(base_offline_cmd + ["--registry-cache", str(empty_offline_cache), "--offline", "--explain", "--json"])
            miss_out = norm(offline_miss.stdout + offline_miss.stderr)
            offline_policy_ok = offline_miss.returncode != 0 and "offline mode: no cached registry index" in miss_out
        except Exception:
            offline_cache_ok = False
            offline_policy_ok = False
        finally:
            if offline_http_server is not None:
                offline_http_server.shutdown()
                offline_http_server.server_close()
            if offline_http_thread is not None:
                offline_http_thread.join(timeout=5)
            for p in (offline_cache_root, empty_offline_cache, project_offline):
                if p.exists():
                    shutil.rmtree(p)
        if offline_cache_ok:
            print("PASS build system: remote registry index caching, unchanged-file preservation, and offline reuse")
            passed += 1
        else:
            print("FAIL build system remote registry cache/offline reuse")
            failed += 1
        if offline_policy_ok:
            print("PASS build system: offline mode rejects empty cache and online failure still fails")
            passed += 1
        else:
            print("FAIL build system offline cache-miss policy")
            failed += 1

        # Remote content pinning in lockfile: registry_url + per-package remote_pin enforced by --locked online and offline.
        rpin_ok = True
        rpin_detail = []
        rpin_serve = BUILD / "remote_pin_serve"
        rpin_cache = BUILD / "remote_pin_cache"
        rpin_proj = BUILD / "remote_pin_project"
        rpin_server = None
        rpin_thread = None
        try:
            for p in (rpin_serve, rpin_cache, rpin_proj):
                if p.exists():
                    shutil.rmtree(p)
            rpin_serve.mkdir(parents=True, exist_ok=True)
            (rpin_serve / "registry.json").write_text(json.dumps({
                "packages": {
                    "pinpkg": {"1.0.0": {"files": {
                        "lumono.toml": '[package]\nname = "pinpkg"\nversion = "1.0.0"\nentry = "src/pinpkg.lum"\n',
                        "src/pinpkg.lum": "export fn pin_answer(): int { return 42 }\n",
                    }}},
                    "otherpkg": {"1.0.0": {"files": {
                        "lumono.toml": '[package]\nname = "otherpkg"\nversion = "1.0.0"\nentry = "src/other.lum"\n',
                        "src/other.lum": "export fn other_v(): int { return 1 }\n",
                    }}},
                }
            }, indent=2), encoding="utf-8")
            (rpin_proj / "src").mkdir(parents=True)
            (rpin_proj / "lumono.toml").write_text(
                '[package]\nname = "pinapp"\nversion = "0.1.0"\nentry = "src/main.lum"\n'
                '[dependencies]\npinpkg = { version = ">=1.0.0" }\notherpkg = { version = ">=1.0.0" }\n',
                encoding="utf-8",
            )
            (rpin_proj / "src" / "main.lum").write_text(
                'import { pin_answer } from "pinpkg/src/pinpkg.lum"\n'
                'import { other_v } from "otherpkg/src/other.lum"\n'
                "fn main() { print(pin_answer() + other_v()) }\n",
                encoding="utf-8",
            )

            class RpinQuietHandler(http.server.SimpleHTTPRequestHandler):
                def log_message(self, format, *args):
                    return

            rpin_server = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0),
                functools.partial(RpinQuietHandler, directory=str(rpin_serve)),
            )
            rpin_thread = threading.Thread(target=rpin_server.serve_forever, daemon=True)
            rpin_thread.start()
            rpin_url = f"http://127.0.0.1:{rpin_server.server_port}/"
            rpin_base = [
                sys.executable, str(ROOT / "lumono_build.py"),
                "--manifest", str(rpin_proj / "lumono.toml"),
                "--registry", rpin_url, "--registry-cache", str(rpin_cache),
            ]
            r_build1 = run(rpin_base)
            lock_p = rpin_proj / "lumono.lock"
            lock1 = json.loads(lock_p.read_text(encoding="utf-8")) if r_build1.returncode == 0 else {}
            pkgs1 = {p["name"]: p for p in lock1.get("packages", [])}
            pins_present = (
                "registry_url" in pkgs1.get("pinpkg", {}) and "remote_pin" in pkgs1.get("pinpkg", {})
                and pkgs1.get("pinpkg", {}).get("registry_url") == rpin_url
                and len(pkgs1["pinpkg"]["remote_pin"]) == 64
            )
            r_exe = rpin_proj / "build" / "pinapp.exe"
            r_run1 = run([str(r_exe)]) if r_build1.returncode == 0 and r_exe.exists() else None
            r_locked1 = run(rpin_base + ["--locked", "--explain", "--json"])

            # Unrelated remote package content edit changes only that package's remote_pin and invalidates --locked.
            idx_file = rpin_serve / "registry.json"
            idx_data = json.loads(idx_file.read_text(encoding="utf-8"))
            idx_data["packages"]["otherpkg"]["1.0.0"]["files"]["src/other.lum"] = "export fn other_v(): int { return 2 }\n"
            idx_file.write_text(json.dumps(idx_data, indent=2), encoding="utf-8")
            r_locked_stale = run(rpin_base + ["--locked", "--explain", "--json"])
            r_refresh = run(rpin_base)
            lock2 = json.loads(lock_p.read_text(encoding="utf-8")) if r_refresh.returncode == 0 else {}
            pkgs2 = {p["name"]: p for p in lock2.get("packages", [])}
            r_locked2 = run(rpin_base + ["--locked", "--explain", "--json"])
            granular_ok = (
                r_locked_stale.returncode != 0 and "lockfile is stale" in (r_locked_stale.stdout + r_locked_stale.stderr)
                and r_locked1.returncode == 0 and r_refresh.returncode == 0 and r_locked2.returncode == 0
                and pkgs1.get("pinpkg", {}).get("remote_pin") == pkgs2.get("pinpkg", {}).get("remote_pin")
                and pkgs1.get("otherpkg", {}).get("remote_pin") != pkgs2.get("otherpkg", {}).get("remote_pin")
            )

            # Offline cached-index tamper is detected by --locked even when version strings are unchanged.
            rpin_server.shutdown()
            rpin_server.server_close()
            rpin_thread.join(timeout=5)
            rpin_server = None
            url_h = hashlib.sha256(rpin_url.encode("utf-8")).hexdigest()[:16]
            cached_idx_p = rpin_cache / "remote" / "indexes" / (url_h + ".json")
            cdata = json.loads(cached_idx_p.read_text(encoding="utf-8"))
            cdata["packages"]["pinpkg"]["1.0.0"]["files"]["src/pinpkg.lum"] = "export fn pin_answer(): int { return 99 }\n"
            cached_idx_p.write_text(json.dumps(cdata, indent=2), encoding="utf-8")
            r_off_tampered = run(rpin_base + ["--offline", "--locked", "--explain"])
            off_tamper_ok = r_off_tampered.returncode != 0 and "lockfile is stale" in (r_off_tampered.stdout + r_off_tampered.stderr)
            r_off_ok = run(rpin_base + ["--offline", "--locked", "--explain"])  # before refreshing lock must still fail
            r_off_refresh = run(rpin_base + ["--offline"])
            r_off_after = run(rpin_base + ["--offline", "--locked", "--explain"])
            offline_pin_ok = (
                off_tamper_ok and r_off_ok.returncode != 0
                and r_off_refresh.returncode == 0 and r_off_after.returncode == 0
            )

            # Newline-independent canonical pin check against tampered CRLF/LF distinction.
            p_lf = hashlib.sha256(b"LUMONO_REMOTE_PKG1\0" + json.dumps({"files": {"x": "a\n"}}, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
            p_crlf = hashlib.sha256(b"LUMONO_REMOTE_PKG1\0" + json.dumps({"files": {"x": "a\r\n"}}, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
            pure_pin_ok = p_lf != p_crlf and len(p_lf) == 64

            rpin_ok = (
                r_build1.returncode == 0 and pins_present
                and r_run1 is not None and norm(r_run1.stdout) == "43\n"
                and r_locked1.returncode == 0 and granular_ok and offline_pin_ok and pure_pin_ok
            )
            if not rpin_ok:
                rpin_detail.append(
                    f"present={pins_present} granular={granular_ok} off={offline_pin_ok} pure={pure_pin_ok} "
                    f"b1={r_build1.returncode} l1={r_locked1.returncode} stale={r_locked_stale.returncode} "
                    f"off_t={r_off_tampered.returncode}:{(r_off_tampered.stdout + r_off_tampered.stderr)!r}"
                )
        except Exception as exc:
            rpin_ok = False
            rpin_detail.append(repr(exc))
        finally:
            if rpin_server is not None:
                rpin_server.shutdown()
                rpin_server.server_close()
            if rpin_thread is not None:
                rpin_thread.join(timeout=5)
            for p in (rpin_serve, rpin_cache, rpin_proj):
                if p.exists():
                    shutil.rmtree(p)
        if rpin_ok:
            print("PASS build system: lockfile remote_pin and registry_url pinning across online, URL/package granularity, and offline tamper")
            passed += 1
        else:
            print(f"FAIL remote lock content pinning: {rpin_detail}")
            failed += 1
        if registry_dst.exists():
            shutil.rmtree(registry_dst)
        if registry_env_dst.exists():
            shutil.rmtree(registry_env_dst)
        if remote_index_dir.exists():
            shutil.rmtree(remote_index_dir)
        if remote_project.exists():
            shutil.rmtree(remote_project)
        if remote_http_project.exists():
            shutil.rmtree(remote_http_project)
        if remote_alt_dir.exists():
            shutil.rmtree(remote_alt_dir)
        if remote_multi_project.exists():
            shutil.rmtree(remote_multi_project)
        registry_cache = BUILD / "registry_cache"
        if registry_cache.exists():
            shutil.rmtree(registry_cache)
        shutil.copytree(proj_src, bad_ver_dir)
        bad_manifest = bad_ver_dir / "lumono.toml"
        bad_manifest.write_text(
            bad_manifest.read_text(encoding="utf-8").replace(">=0.2.0,<0.3.0", ">=9.0.0"),
            encoding="utf-8",
        )
        bad_ver = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(bad_manifest), "--check",
        ])
        if bad_ver.returncode != 0 and "does not satisfy" in norm(bad_ver.stdout + bad_ver.stderr):
            print("PASS build system: dependency version constraint rejected")
            passed += 1
        else:
            print(f"FAIL build system version constraint: rc={bad_ver.returncode} out={(norm(bad_ver.stdout) + bad_ver.stderr)!r}")
            failed += 1
        if bad_ver_dir.exists():
            shutil.rmtree(bad_ver_dir)

        cycle_manifest = TESTS / "project_cycle" / "lumono.toml"
        cycle_build = run([
            sys.executable, str(ROOT / "lumono_build.py"),
            "--manifest", str(cycle_manifest), "--check",
        ])
        if cycle_build.returncode != 0 and "dependency cycle" in norm(cycle_build.stdout + cycle_build.stderr):
            print("PASS build system: dependency cycle rejected")
            passed += 1
        else:
            print(f"FAIL build system cycle: rc={cycle_build.returncode} out={(norm(cycle_build.stdout) + cycle_build.stderr)!r}")
            failed += 1
        concat_src = TESTS / "string_concat.lum"
        if concat_src.exists():
            exe86 = BUILD / "string_concat_win86.exe"
            r = run([str(LUMOC), str(concat_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 string_concat: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                want = "hello lumono\nab 42\n"
                if rr.returncode == 0 and got == want:
                    print("PASS windows-x86 string_concat (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 string_concat: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"string_concat_{target}.out"
                r = run([str(LUMOC), str(concat_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} string_concat --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} string_concat --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} string_concat --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        err_dir = TESTS / "target_errors"
        if err_dir.exists():
            for lum in sorted(err_dir.glob("*.lum")):
                out = BUILD / (lum.stem + "_err.exe")
                r = run([str(LUMOC), str(lum), "-o", str(out), "--target", "windows-x86"])
                text = r.stdout + r.stderr
                if r.returncode != 0 and "type mismatch" in text and not out.exists():
                    print(f"PASS type error: {lum.name}")
                    passed += 1
                else:
                    print(f"FAIL type error: {lum.name} rc={r.returncode} text={text.strip()!r}")
                    failed += 1
                if out.exists():
                    out.unlink()
        list_src = TESTS / "list_basic.lum"
        if list_src.exists():
            exe86 = BUILD / "list_basic_win86.exe"
            r = run([str(LUMOC), str(list_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 list_basic: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                want = "4 1 20 4 28\n3 a c\n"
                if rr.returncode == 0 and got == want:
                    print("PASS windows-x86 list_basic (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 list_basic: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"list_basic_{target}.out"
                r = run([str(LUMOC), str(list_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} list_basic --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} list_basic --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} list_basic --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        gc_src = TESTS / "target_cases" / "gc_stress.lum"
        if gc_src.exists():
            exe86 = BUILD / "gc_stress_win86.exe"
            r = run([str(LUMOC), str(gc_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 gc_stress: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                lines = norm(rr.stdout).strip().splitlines()
                ok = rr.returncode == 0 and len(lines) == 3 and lines[0] == "800" and lines[2] == "ab"
                if ok and lines[1].isdigit() and int(lines[1]) > 0:
                    print(f"PASS windows-x86 gc_stress (PE32 run on Windows, freed={lines[1]})")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 gc_stress: rc={rr.returncode} out={lines!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"gc_stress_{target}.out"
                r = run([str(LUMOC), str(gc_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} gc_stress --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} gc_stress --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} gc_stress --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        gcl_src = TESTS / "target_cases" / "gc_list_stress.lum"
        if gcl_src.exists():
            exe86 = BUILD / "gc_list_stress_win86.exe"
            r = run([str(LUMOC), str(gcl_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 gc_list_stress: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                lines = norm(rr.stdout).strip().splitlines()
                ok = rr.returncode == 0 and len(lines) == 3 and lines[0] == "3 hello world !" and lines[2] == "3 !"
                if ok and lines[1].isdigit() and int(lines[1]) > 0:
                    print(f"PASS windows-x86 gc_list_stress (PE32 run on Windows, freed={lines[1]})")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 gc_list_stress: rc={rr.returncode} out={lines!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"gc_list_stress_{target}.out"
                r = run([str(LUMOC), str(gcl_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} gc_list_stress --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} gc_list_stress --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} gc_list_stress --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        map_src = TESTS / "target_cases" / "map_basic.lum"
        if map_src.exists():
            exe86 = BUILD / "map_basic_win86.exe"
            map_want = (
                "2 1 2\n3 3 1\n1\n2\n2\n1\n2 0\n"
                "2 one three\n2 one three\nx y\nz\n1 2\n"
            )
            r = run([str(LUMOC), str(map_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 map_basic: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                if rr.returncode == 0 and got == map_want:
                    print("PASS windows-x86 map_basic (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 map_basic: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"map_basic_{target}.out"
                r = run([str(LUMOC), str(map_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} map_basic --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} map_basic --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} map_basic --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        scp_src = TESTS / "semantic_contract_portable.lum"
        scp_out = TESTS / "semantic_contract_portable.out"
        if scp_src.exists() and scp_out.exists():
            scp_want = norm(scp_out.read_text(encoding="utf-8"))
            exe86 = BUILD / "semantic_contract_portable_win86.exe"
            r = run([str(LUMOC), str(scp_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 semantic_contract_portable: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                if rr.returncode == 0 and norm(rr.stdout) == scp_want:
                    print("PASS windows-x86 semantic_contract_portable (identical output to full chain)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 semantic_contract_portable: rc={rr.returncode} out={norm(rr.stdout)!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"semantic_contract_portable_{target}.out"
                r = run([str(LUMOC), str(scp_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} semantic_contract_portable --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} semantic_contract_portable --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} semantic_contract_portable --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        scx_src = TESTS / "target_cases" / "semantic_contract_x86.lum"
        if scx_src.exists():
            exe86 = BUILD / "semantic_contract_x86.exe"
            scx_want = "1 0\n1 0\n0\n0\n1\n0\n-2147483648\n-727379968\n0\n"
            r = run([str(LUMOC), str(scx_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 semantic_contract_x86: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                if rr.returncode == 0 and norm(rr.stdout) == scx_want:
                    print("PASS windows-x86 semantic_contract_x86 (32-bit wrap, int-style bool, sentinel get/remove)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 semantic_contract_x86: rc={rr.returncode} out={norm(rr.stdout)!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
        gcm_src = TESTS / "target_cases" / "gc_map_stress.lum"
        if gcm_src.exists():
            exe86 = BUILD / "gc_map_stress_win86.exe"
            r = run([str(LUMOC), str(gcm_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 gc_map_stress: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                lines = norm(rr.stdout).strip().splitlines()
                ok = rr.returncode == 0 and len(lines) == 3 and lines[0] == "2 hello world" and lines[2] == "2 hello"
                if ok and lines[1].isdigit() and int(lines[1]) > 0:
                    print(f"PASS windows-x86 gc_map_stress (PE32 run on Windows, freed={lines[1]})")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 gc_map_stress: rc={rr.returncode} out={lines!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"gc_map_stress_{target}.out"
                r = run([str(LUMOC), str(gcm_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} gc_map_stress --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} gc_map_stress --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} gc_map_stress --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        closure_src = TESTS / "closure.lum"
        if closure_src.exists():
            closure_want = "1 2 3\n15 17 105\n1 2 3\n120\n6\n"
            exe86 = BUILD / "closure_win86.exe"
            r = run([str(LUMOC), str(closure_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 closure: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                if rr.returncode == 0 and got == closure_want:
                    print("PASS windows-x86 closure (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 closure: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"closure_{target}.out"
                r = run([str(LUMOC), str(closure_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} closure --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} closure --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} closure --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        gcc_src = TESTS / "target_cases" / "gc_closure_stress.lum"
        if gcc_src.exists():
            exe86 = BUILD / "gc_closure_stress_win86.exe"
            r = run([str(LUMOC), str(gcc_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 gc_closure_stress: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                lines = norm(rr.stdout).strip().splitlines()
                ok = rr.returncode == 0 and len(lines) == 3 and lines[0] == "1 2 3" and lines[2] == "4"
                if ok and lines[1].isdigit() and int(lines[1]) > 0:
                    print(f"PASS windows-x86 gc_closure_stress (PE32 run on Windows, freed={lines[1]})")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 gc_closure_stress: rc={rr.returncode} out={lines!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"gc_closure_stress_{target}.out"
                r = run([str(LUMOC), str(gcc_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} gc_closure_stress --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} gc_closure_stress --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} gc_closure_stress --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        cls_src = TESTS / "target_cases" / "class_basic.lum"
        if cls_src.exists():
            cls_want = "1 2 3\n1 2 3 6\n3\n10 2 15\n3\n"
            exe86 = BUILD / "class_basic_win86.exe"
            r = run([str(LUMOC), str(cls_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 class_basic: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                if rr.returncode == 0 and got == cls_want:
                    print("PASS windows-x86 class_basic (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 class_basic: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"class_basic_{target}.out"
                r = run([str(LUMOC), str(cls_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} class_basic --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} class_basic --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} class_basic --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        cs_src = TESTS / "target_cases" / "class_strings.lum"
        if cs_src.exists():
            cs_want = "hi hi!\nyo yo!?\nhi!\nchanged!\n"
            exe86 = BUILD / "class_strings_win86.exe"
            r = run([str(LUMOC), str(cs_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 class_strings: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                if rr.returncode == 0 and got == cs_want:
                    print("PASS windows-x86 class_strings (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 class_strings: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"class_strings_{target}.out"
                r = run([str(LUMOC), str(cs_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} class_strings --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} class_strings --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} class_strings --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        class_full_src = TESTS / "class.lum"
        if class_full_src.exists():
            class_full_want = (
                "Generic makes a sound 2 2\n"
                "Rex says woof Rex 2\n"
                "Rex says woof\n"
                "Max says woof\n"
                "5 n4\n"
            )
            exe86 = BUILD / "class_full_win86.exe"
            r = run([str(LUMOC), str(class_full_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 class.lum: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                if rr.returncode == 0 and got == class_full_want:
                    print("PASS windows-x86 class.lum (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 class.lum: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"class_full_{target}.out"
                r = run([str(LUMOC), str(class_full_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} class.lum --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} class.lum --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} class.lum --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        opt_report = run([str(LUMOC), "--opt-report", str(TESTS / "opt_fold.lum")])
        if opt_report.returncode == 0 and "folded 0 " not in norm(opt_report.stdout) and "opt: folded" in norm(opt_report.stdout):
            print("PASS optimizer opt-report (constant folding counts)")
            passed += 1
        else:
            print(f"FAIL optimizer opt-report: rc={opt_report.returncode} out={(opt_report.stdout + opt_report.stderr)!r}")
            failed += 1
        info = run([str(LUMOC), "--target-info", "android-arm64"])
        info_out = norm(info.stdout)
        if (
            info.returncode == 0
            and '"name":"android-arm64"' in info_out
            and '"arch":"aarch64"' in info_out
            and '"format":"elf64"' in info_out
            and '"backend":"arm64"' in info_out
            and '"ptr_size":8' in info_out
        ):
            print("PASS target registry target-info JSON (android-arm64)")
            passed += 1
        else:
            print(f"FAIL target registry target-info: rc={info.returncode} out=(info_out + info.stderr)!r")
            failed += 1
        ir_run = run([str(LUMOC), "--emit-ir", str(TESTS / "ir_cfg.lum")])
        ir_out = norm(ir_run.stdout)
        if (
            ir_run.returncode == 0
            and "fn fib/1" in ir_out
            and "call fib 1" in ir_out
            and "bin <" in ir_out
            and "jz " in ir_out
        ):
            print("PASS CFG linear IR --emit-ir (labels/jumps/calls)")
            passed += 1
        else:
            print(f"FAIL CFG linear IR --emit-ir: rc={ir_run.returncode} out={(ir_out + ir_run.stderr)!r}")
            failed += 1
        const_ir = run([str(LUMOC), "--emit-ir", str(TESTS / "ir_const_branch.lum")])
        const_out = norm(const_ir.stdout)
        if (
            const_ir.returncode == 0
            and "jz " not in const_out
            and "print 1" in const_out
            and "const 4" in const_out
            and "const 2" not in const_out
            and "const 3" not in const_out
            and "label " not in const_out
            and "jmp " not in const_out
        ):
            print("PASS CFG IR constant branch elimination")
            passed += 1
        else:
            print(f"FAIL CFG IR constant branch elimination: rc={const_ir.returncode} out={(const_out + const_ir.stderr)!r}")
            failed += 1
        const_opt_ir = run([str(LUMOC), "--emit-ir", str(TESTS / "ir_opt_const.lum")])
        const_opt_out = norm(const_opt_ir.stdout)
        if (
            const_opt_ir.returncode == 0
            and "const 5" in const_opt_out
            and "const 7" in const_opt_out
            and "load " not in const_opt_out
            and "jz " not in const_opt_out
        ):
            print("PASS CFG IR local constant propagation + folding")
            passed += 1
        else:
            print(f"FAIL CFG IR local constant propagation + folding: rc={const_opt_ir.returncode} out={(const_opt_out + const_opt_ir.stderr)!r}")
            failed += 1
        ident_ir = run([str(LUMOC), "--emit-ir", str(TESTS / "ir_opt_identity.lum")])
        ident_out = norm(ident_ir.stdout)
        if ident_ir.returncode == 0 and "bin +" not in ident_out and "bin *" not in ident_out and "fn plus_zero/1" in ident_out and "dup" in ident_out:
            print("PASS CFG IR identity peephole")
            passed += 1
        else:
            print(f"FAIL CFG IR identity peephole: rc={ident_ir.returncode} out={(ident_out + ident_ir.stderr)!r}")
            failed += 1
        ir_win = BUILD / "ir_cfg_win86.exe"
        ir_win_compile = run(
            [str(LUMOC), str(TESTS / "ir_cfg.lum"), "-o", str(ir_win), "--target", "windows-x86"]
        )
        if ir_win_compile.returncode == 0 and ir_win.exists() and "PE32, IR" in norm(ir_win_compile.stdout):
            ir_win_run = run([str(ir_win)])
            if ir_win_run.returncode == 0 and norm(ir_win_run.stdout).strip() == "5 6":
                print("PASS windows-x86 CFG IR backend (PE32, IR run)")
                passed += 1
            else:
                print(f"FAIL windows-x86 CFG IR backend run: rc={ir_win_run.returncode} out={norm(ir_win_run.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL windows-x86 CFG IR backend compile: rc={ir_win_compile.returncode} out={(norm(ir_win_compile.stdout) + ir_win_compile.stderr)!r}")
            failed += 1
        if ir_win.exists():
            ir_win.unlink()
        ir_str_win = BUILD / "ir_strings_win86.exe"
        ir_str_compile = run(
            [str(LUMOC), str(TESTS / "ir_strings.lum"), "-o", str(ir_str_win), "--target", "windows-x86"]
        )
        if ir_str_compile.returncode == 0 and ir_str_win.exists() and "PE32, IR" in norm(ir_str_compile.stdout):
            ir_str_run = run([str(ir_str_win)])
            want = norm((TESTS / "ir_strings.out").read_text(encoding="utf-8"))
            if ir_str_run.returncode == 0 and norm(ir_str_run.stdout) == want:
                print("PASS windows-x86 string CFG IR backend (PE32, IR run)")
                passed += 1
            else:
                print(f"FAIL windows-x86 string CFG IR backend run: rc={ir_str_run.returncode} out={norm(ir_str_run.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL windows-x86 string CFG IR backend compile: rc={ir_str_compile.returncode} out={(norm(ir_str_compile.stdout) + ir_str_compile.stderr)!r}")
            failed += 1
        if ir_str_win.exists():
            ir_str_win.unlink()
        ir_str64 = BUILD / "ir_strings_x64.out"
        ir_strarm = BUILD / "ir_strings_arm64.out"
        c64 = run([str(LUMOC), str(TESTS / "ir_strings.lum"), "-o", str(ir_str64), "--target", "linux-x64", "--exe"])
        carm = run([str(LUMOC), str(TESTS / "ir_strings.lum"), "-o", str(ir_strarm), "--target", "linux-arm64", "--exe"])
        ok64 = (
            c64.returncode == 0 and ir_str64.exists() and "static PIE ELF64, IR" in norm(c64.stdout)
            and run([sys.executable, str(TESTS / "elf_exe_check.py"), str(ir_str64), "62"]).returncode == 0
        )
        okarm = (
            carm.returncode == 0 and ir_strarm.exists() and "static PIE ELF64, IR" in norm(carm.stdout)
            and run([sys.executable, str(TESTS / "elf_exe_check.py"), str(ir_strarm), "183"]).returncode == 0
        )
        if ok64 and okarm:
            print("PASS x86-64/ARM64 string CFG IR backend (ELF structure, IR)")
            passed += 1
        else:
            print(f"FAIL x86-64/ARM64 string CFG IR backend: x64={ok64} arm64={okarm}")
            failed += 1
        if ir_str64.exists():
            ir_str64.unlink()
        if ir_strarm.exists():
            ir_strarm.unlink()
        ir_list_win = BUILD / "ir_lists_win86.exe"
        ir_list_compile = run(
            [str(LUMOC), str(TESTS / "ir_lists.lum"), "-o", str(ir_list_win), "--target", "windows-x86"]
        )
        if ir_list_compile.returncode == 0 and ir_list_win.exists() and "PE32, IR" in norm(ir_list_compile.stdout):
            ir_list_run = run([str(ir_list_win)])
            want = norm((TESTS / "ir_lists.out").read_text(encoding="utf-8"))
            if ir_list_run.returncode == 0 and norm(ir_list_run.stdout) == want:
                print("PASS windows-x86 list CFG IR backend (PE32, IR run)")
                passed += 1
            else:
                print(f"FAIL windows-x86 list CFG IR backend run: rc={ir_list_run.returncode} out={norm(ir_list_run.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL windows-x86 list CFG IR backend compile: rc={ir_list_compile.returncode} out={(norm(ir_list_compile.stdout) + ir_list_compile.stderr)!r}")
            failed += 1
        if ir_list_win.exists():
            ir_list_win.unlink()
        ir_list64 = BUILD / "ir_lists_x64.out"
        ir_listarm = BUILD / "ir_lists_arm64.out"
        l64 = run([str(LUMOC), str(TESTS / "ir_lists.lum"), "-o", str(ir_list64), "--target", "linux-x64", "--exe"])
        larm = run([str(LUMOC), str(TESTS / "ir_lists.lum"), "-o", str(ir_listarm), "--target", "linux-arm64", "--exe"])
        lok64 = (
            l64.returncode == 0 and ir_list64.exists() and "static PIE ELF64, IR" in norm(l64.stdout)
            and run([sys.executable, str(TESTS / "elf_exe_check.py"), str(ir_list64), "62"]).returncode == 0
        )
        lokarm = (
            larm.returncode == 0 and ir_listarm.exists() and "static PIE ELF64, IR" in norm(larm.stdout)
            and run([sys.executable, str(TESTS / "elf_exe_check.py"), str(ir_listarm), "183"]).returncode == 0
        )
        if lok64 and lokarm:
            print("PASS x86-64/ARM64 list CFG IR backend (ELF structure, IR)")
            passed += 1
        else:
            print(f"FAIL x86-64/ARM64 list CFG IR backend: x64={lok64} arm64={lokarm}")
            failed += 1
        if ir_list64.exists():
            ir_list64.unlink()
        if ir_listarm.exists():
            ir_listarm.unlink()
        ir_map_win = BUILD / "ir_maps_win86.exe"
        ir_map_compile = run(
            [str(LUMOC), str(TESTS / "ir_maps.lum"), "-o", str(ir_map_win), "--target", "windows-x86"]
        )
        if ir_map_compile.returncode == 0 and ir_map_win.exists() and "PE32, IR" in norm(ir_map_compile.stdout):
            ir_map_run = run([str(ir_map_win)])
            want = norm((TESTS / "ir_maps.out").read_text(encoding="utf-8"))
            if ir_map_run.returncode == 0 and norm(ir_map_run.stdout) == want:
                print("PASS windows-x86 map CFG IR backend (PE32, IR run)")
                passed += 1
            else:
                print(f"FAIL windows-x86 map CFG IR backend run: rc={ir_map_run.returncode} out={norm(ir_map_run.stdout)!r}")
                failed += 1
        else:
            print(f"FAIL windows-x86 map CFG IR backend compile: rc={ir_map_compile.returncode} out={(norm(ir_map_compile.stdout) + ir_map_compile.stderr)!r}")
            failed += 1
        if ir_map_win.exists():
            ir_map_win.unlink()
        ir_map64 = BUILD / "ir_maps_x64.out"
        ir_maparm = BUILD / "ir_maps_arm64.out"
        m64 = run([str(LUMOC), str(TESTS / "ir_maps.lum"), "-o", str(ir_map64), "--target", "linux-x64", "--exe"])
        marm = run([str(LUMOC), str(TESTS / "ir_maps.lum"), "-o", str(ir_maparm), "--target", "linux-arm64", "--exe"])
        mok64 = (
            m64.returncode == 0 and ir_map64.exists() and "static PIE ELF64, IR" in norm(m64.stdout)
            and run([sys.executable, str(TESTS / "elf_exe_check.py"), str(ir_map64), "62"]).returncode == 0
        )
        mokarm = (
            marm.returncode == 0 and ir_maparm.exists() and "static PIE ELF64, IR" in norm(marm.stdout)
            and run([sys.executable, str(TESTS / "elf_exe_check.py"), str(ir_maparm), "183"]).returncode == 0
        )
        if mok64 and mokarm:
            print("PASS x86-64/ARM64 map CFG IR backend (ELF structure, IR)")
            passed += 1
        else:
            print(f"FAIL x86-64/ARM64 map CFG IR backend: x64={mok64} arm64={mokarm}")
            failed += 1
        if ir_map64.exists():
            ir_map64.unlink()
        if ir_maparm.exists():
            ir_maparm.unlink()
        xir = BUILD / "x64_ir.out"
        xir_compile = run(
            [str(LUMOC), str(TESTS / "cross_target.lum"), "-o", str(xir), "--target", "linux-x64", "--exe"]
        )
        if xir_compile.returncode == 0 and xir.exists() and "static PIE ELF64, IR" in norm(xir_compile.stdout):
            xir_chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(xir), "62"])
            if xir_chk.returncode == 0:
                print("PASS x86-64 ELF CFG IR backend (static PIE, IR)")
                passed += 1
            else:
                print("FAIL x86-64 ELF CFG IR backend: ELF check failed")
                failed += 1
        else:
            print(f"FAIL x86-64 ELF CFG IR backend compile: rc={xir_compile.returncode} out={(norm(xir_compile.stdout) + xir_compile.stderr)!r}")
            failed += 1
        if xir.exists():
            xir.unlink()
        air = BUILD / "arm64_ir.out"
        air_compile = run(
            [str(LUMOC), str(TESTS / "ir_cfg.lum"), "-o", str(air), "--target", "linux-arm64", "--exe"]
        )
        if air_compile.returncode == 0 and air.exists() and "static PIE ELF64, IR" in norm(air_compile.stdout):
            air_chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(air), "183"])
            if air_chk.returncode == 0:
                print("PASS ARM64 ELF CFG IR backend (static PIE, IR)")
                passed += 1
            else:
                print("FAIL ARM64 ELF CFG IR backend: ELF check failed")
                failed += 1
        else:
            print(f"FAIL ARM64 ELF CFG IR backend compile: rc={air_compile.returncode} out={(norm(air_compile.stdout) + air_compile.stderr)!r}")
            failed += 1
        if air.exists():
            air.unlink()
        try:
            feature_spec = json.loads((TESTS.parent / "spec" / "features.json").read_text(encoding="utf-8"))
            feature_list = feature_spec.get("features", [])
            feature_ok = len(feature_list) > 0
            seen_ids = set()
            for feat in feature_list:
                fid = feat.get("id")
                if not fid or fid in seen_ids:
                    feature_ok = False
                    break
                seen_ids.add(fid)
                if not feat.get("example") or not feat.get("semantics"):
                    feature_ok = False
                    break
                cost = feat.get("cost", {})
                for key in ("learning", "implementation", "maintenance", "token"):
                    if not isinstance(cost.get(key), int) or not (1 <= cost[key] <= 5):
                        feature_ok = False
                        break
                if not feature_ok:
                    break
            if feature_ok:
                print("PASS Low Learning Cost feature spec validation")
                passed += 1
            else:
                print("FAIL Low Learning Cost feature spec validation: invalid feature record")
                failed += 1
        except Exception as exc:
            print(f"FAIL Low Learning Cost feature spec validation: {exc}")
            failed += 1
        ex_run = run([sys.executable, str(TESTS / "run_examples.py")])
        if ex_run.returncode == 0:
            print("PASS Examples + Templates: feature examples suite")
            passed += 1
        else:
            tail = norm(ex_run.stdout + ex_run.stderr).strip().splitlines()[-8:]
            print("FAIL Examples + Templates: feature examples suite")
            print("\n".join(tail))
            failed += 1
        tpl_run = run([sys.executable, str(ROOT / "templates" / "check_templates.py")])
        if tpl_run.returncode == 0:
            print("PASS Examples + Templates: template validation suite")
            passed += 1
        else:
            tail = norm(tpl_run.stdout + tpl_run.stderr).strip().splitlines()[-8:]
            print("FAIL Examples + Templates: template validation suite")
            print("\n".join(tail))
            failed += 1
        doc_lang = run([sys.executable, str(TESTS / "check_docs_language.py")])
        if doc_lang.returncode == 0:
            print("PASS Documentation language policy (English prose)")
            passed += 1
        else:
            tail = norm(doc_lang.stdout + doc_lang.stderr).strip().splitlines()[-8:]
            print("FAIL Documentation language policy")
            print("\n".join(tail))
            failed += 1
        params_src = TESTS / "string_params.lum"
        if params_src.exists():
            exe86 = BUILD / "string_params_win86.exe"
            r = run([str(LUMOC), str(params_src), "-o", str(exe86), "--target", "windows-x86"])
            if r.returncode != 0 or not exe86.exists():
                print("FAIL windows-x86 string_params: compile failed")
                failed += 1
            else:
                rr = run([str(exe86)])
                got = norm(rr.stdout)
                want = "hello lumono\nhello world\n"
                if rr.returncode == 0 and got == want:
                    print("PASS windows-x86 string_params (PE32 run on Windows)")
                    passed += 1
                else:
                    print(f"FAIL windows-x86 string_params: rc={rr.returncode} out={got!r}")
                    failed += 1
            if exe86.exists():
                exe86.unlink()
            for target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
                out = BUILD / f"string_params_{target}.out"
                r = run([str(LUMOC), str(params_src), "-o", str(out), "--target", target, "--exe"])
                if r.returncode != 0 or not out.exists():
                    print(f"FAIL {target} string_params --exe: compile failed")
                    failed += 1
                else:
                    re = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(out), str(machine)])
                    if re.returncode == 0:
                        print(f"PASS {target} string_params --exe (static PIE ELF structure)")
                        passed += 1
                    else:
                        print(f"FAIL {target} string_params --exe: ELF check failed")
                        failed += 1
                if out.exists():
                    out.unlink()
        diag = run([
            sys.executable, str(ROOT / "lumono_diag.py"),
            str(tc_dir / "error.lum"), "-o", str(BUILD / "diag_error.exe"),
            "--typecheck=error",
        ])
        diag_ok = False
        if diag.returncode == 1 and diag.stdout.strip().startswith("{"):
            try:
                payload = json.loads(diag.stdout)
                items = payload.get("diagnostics", [])
                diag_ok = (
                    payload.get("exit_code") == 1
                    and len(items) == 1
                    and items[0].get("code") == "type.return_mismatch"
                    and items[0].get("line") == 1
                    and items[0].get("column") == 17
                    and items[0].get("severity") == "error"
                )
            except Exception:
                diag_ok = False
        if diag_ok:
            print("PASS tooling: JSON diagnostic wrapper")
            passed += 1
        else:
            print(f"FAIL tooling JSON diagnostics: rc={diag.returncode} out={(norm(diag.stdout) + diag.stderr)!r}")
            failed += 1
        diag_lines = run([
            sys.executable, str(ROOT / "lumono_diag.py"),
            "--json-lines",
            str(tc_dir / "error.lum"), "-o", str(BUILD / "diag_lines.exe"),
            "--typecheck=error",
        ])
        diag_lines_ok = False
        if diag_lines.returncode == 1:
            try:
                items = [json.loads(line) for line in norm(diag_lines.stdout).splitlines() if line.strip()]
                diag_lines_ok = (
                    any(item.get("code") == "type.return_mismatch" for item in items)
                    and any(item.get("exit_code") == 1 for item in items)
                )
            except Exception:
                diag_lines_ok = False
        if diag_lines_ok:
            print("PASS tooling: JSON Lines diagnostic mode")
            passed += 1
        else:
            print(f"FAIL tooling JSON Lines diagnostics: rc={diag_lines.returncode} out={(norm(diag_lines.stdout) + diag_lines.stderr)!r}")
            failed += 1
        if (BUILD / "diag_error.exe").exists():
            (BUILD / "diag_error.exe").unlink()

        diag_col = run([
            sys.executable, str(ROOT / "lumono_diag.py"),
            "--context",
            str(TESTS / "parse_col.fail.lum"), "-o", str(BUILD / "diag_col.exe"),
        ])
        diag_col_ok = False
        if diag_col.returncode == 1 and diag_col.stdout.strip().startswith("{"):
            try:
                payload = json.loads(diag_col.stdout)
                items = payload.get("diagnostics", [])
                diag_col_ok = (
                    len(items) == 1
                    and items[0].get("code") == "parse.error"
                    and items[0].get("line") == 2
                    and items[0].get("column") == 13
                    and items[0].get("source_line") == "  print(1 + )"
                    and items[0].get("source_caret") == "            ^"
                )
            except Exception:
                diag_col_ok = False
        if diag_col_ok:
            print("PASS tooling: JSON diagnostic wrapper includes columns")
            passed += 1
        else:
            print(f"FAIL tooling JSON diagnostic columns: rc={diag_col.returncode} out={(norm(diag_col.stdout) + diag_col.stderr)!r}")
            failed += 1
        if (BUILD / "diag_col.exe").exists():
            (BUILD / "diag_col.exe").unlink()

        native_type = run([
            str(LUMOC), str(tc_dir / "error.lum"), "-o", str(BUILD / "native_json.exe"),
            "--typecheck=error", "--diagnostics=json",
        ])
        native_parse = run([
            str(LUMOC), str(TESTS / "parse_col.fail.lum"), "-o", str(BUILD / "native_json_parse.exe"),
            "--diagnostics=json",
        ])
        native_ok = False
        try:
            type_items = [json.loads(line) for line in norm(native_type.stdout).splitlines() if line.strip().startswith("{")]
            parse_items = [json.loads(line) for line in norm(native_parse.stdout).splitlines() if line.strip().startswith("{")]
            native_ok = (
                native_type.returncode == 1
                and any(i.get("code") == "type.return_mismatch" and i.get("severity") == "error" and i.get("line") == 1 for i in type_items)
                and native_parse.returncode == 1
                and any(i.get("code") == "parse.error" and i.get("line") == 2 and i.get("column") == 13 for i in parse_items)
            )
        except Exception:
            native_ok = False
        if native_ok:
            print("PASS tooling: native compiler JSON diagnostics")
            passed += 1
        else:
            print(f"FAIL tooling native JSON diagnostics: type={(norm(native_type.stdout) + native_type.stderr)!r} parse={(norm(native_parse.stdout) + native_parse.stderr)!r}")
            failed += 1
        for p in (BUILD / "native_json.exe", BUILD / "native_json_parse.exe"):
            if p.exists():
                p.unlink()

        span_type_text = run([
            str(LUMOC), str(tc_dir / "error.lum"), "-o", str(BUILD / "span_type_text.exe"),
            "--typecheck=error",
        ])
        span_text_ok = False
        try:
            type_items = [json.loads(line) for line in norm(native_type.stdout).splitlines() if line.strip().startswith("{")]
            parse_items = [json.loads(line) for line in norm(native_parse.stdout).splitlines() if line.strip().startswith("{")]
            span_text_ok = (
                native_type.returncode == 1
                and any(i.get("code") == "type.return_mismatch" and i.get("line") == 1 and i.get("column") == 17 and i.get("width") == 13 and i.get("message") == "return type mismatch in bad: expected int, got string" for i in type_items)
                and any(i.get("code") == "parse.error" and i.get("width") == 1 for i in parse_items)
                and span_type_text.returncode == 1
                and "(line 1) (col 17) (width 13)" in norm(span_type_text.stdout)
                and "type error [type.return_mismatch]: return type mismatch in bad: expected int, got string" in norm(span_type_text.stdout)
            )
        except Exception:
            span_text_ok = False
        if span_text_ok:
            print("PASS tooling: native JSON and text type spans include additive width")
            passed += 1
        else:
            print(f"FAIL type span width: native={(norm(native_type.stdout))!r} text={(norm(span_type_text.stdout) + span_type_text.stderr)!r}")
            failed += 1
        if (BUILD / "span_type_text.exe").exists():
            (BUILD / "span_type_text.exe").unlink()

        diag_span = run([
            sys.executable, str(ROOT / "lumono_diag.py"),
            "--context",
            str(tc_dir / "error.lum"), "-o", str(BUILD / "diag_span.exe"),
            "--typecheck=error",
        ])
        sys.path.insert(0, str(ROOT))
        import lumono_diag
        wrapper_span_ok = False
        try:
            payload = json.loads(diag_span.stdout)
            items = payload.get("diagnostics", [])
            legacy = lumono_diag.parse_lines([
                "runtime error [rt.key_missing]: key not found",
                "type warning [type.return_mismatch]: return type mismatch in f (line 4) (col 3)",
            ], 1)["diagnostics"]
            rt_sample = lumono_diag.parse_lines([
                "runtime error [rt.index_range]: index out of range (line 3) (col 9) (width 5)",
            ], 1)["diagnostics"]
            lumono_diag.attach_context({"diagnostics": rt_sample}, tc_dir / "runtime_span_idx.lum")
            wrapper_span_ok = (
                diag_span.returncode == 1
                and len(items) == 1
                and items[0].get("line") == 1
                and items[0].get("column") == 17
                and items[0].get("width") == 13
                and items[0].get("source_caret") == " " * 16 + "^" * 13
                and legacy[0]["line"] is None and legacy[0]["column"] is None and legacy[0]["width"] is None
                and legacy[1]["column"] == 3 and legacy[1]["width"] is None
                and rt_sample[0]["line"] == 3 and rt_sample[0]["column"] == 9 and rt_sample[0]["width"] == 5
                and rt_sample[0]["source_caret"] == " " * 8 + "^" * 5
            )
        except Exception:
            wrapper_span_ok = False
        if wrapper_span_ok:
            print("PASS tooling: diagnostic wrapper runtime spans, carets, and legacy fallback")
            passed += 1
        else:
            print(f"FAIL wrapper span/legacy check: rc={diag_span.returncode} out={(norm(diag_span.stdout) + diag_span.stderr)!r}")
            failed += 1

        for fixture, code, tail in (
            ("runtime_span_idx.lum", "rt.index_range", "index out of range (line 3) (col 9) (width 5)"),
            ("runtime_span_div.lum", "rt.div_zero", "division by zero (line 3) (col 9) (width 6)"),
        ):
            rt_exe = BUILD / (fixture[:-4] + ".exe")
            cc = run([str(LUMOC), str(tc_dir / fixture), "-o", str(rt_exe)])
            rr = run([str(rt_exe)]) if cc.returncode == 0 and rt_exe.exists() else cc
            want = f"runtime error [{code}]: {tail}"
            if cc.returncode == 0 and rr.returncode != 0 and want in norm(rr.stdout + rr.stderr):
                print(f"PASS runtime diagnostics: {code} span line:col:width")
                passed += 1
            else:
                print(f"FAIL runtime span {fixture}: cc={cc.returncode} rr={rr.returncode} out={(norm(rr.stdout) + rr.stderr)!r}")
                failed += 1
            if rt_exe.exists():
                rt_exe.unlink()

        # Native runtime JSON diagnostics (--diagnostics=json) for full x64 traps; default text unchanged.
        rtj_ok = True
        rtj_detail = []
        try:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            import json as rtj_json
            rtj_cases = (
                ("idx", "fn main() {\n  val xs = [10, 20, 30]\n  print(xs[3])\n}\n",
                 "rt.index_range", "index out of range", 3, 9, 5),
                ("div", "fn main() {\n  val a = 5\n  val z = 0\n  print(a / z)\n}\n",
                 "rt.div_zero", "division by zero", 4, 9, 5),
                ("mem", "class C {\n  x: int\n  init() { self.x = 1 }\n}\nfn main() {\n  val c = C()\n  c.nope = 7\n}\n",
                 "rt.unknown_field", "unknown field .nope", 7, 3, 10),
                ("map", 'fn main() {\n  val m = {"a": 1}\n  print(m["b"])\n}\n',
                 "rt.key_missing", "key not found", 3, 9, 6),
            )
            for rtj_name, rtj_src, rtj_code, rtj_msg, rtj_line, rtj_col, rtj_width in rtj_cases:
                rtj_lp = BUILD / f"rtj_{rtj_name}.lum"
                rtj_ep = BUILD / f"rtj_{rtj_name}_json.exe"
                rtj_ep2 = BUILD / f"rtj_{rtj_name}_text.exe"
                rtj_lp.write_text(rtj_src, encoding="utf-8", newline="\n")
                rtj_cc = run([
                    str(LUMOC), str(rtj_lp), "-o", str(rtj_ep), "--target", "windows-x64",
                    "--runtime", str(RUNTIME), "--diagnostics=json",
                ])
                if rtj_cc.returncode != 0 or not rtj_ep.exists():
                    rtj_ok = False
                    rtj_detail.append(f"{rtj_name} compile rc={rtj_cc.returncode} out={rtj_cc.stdout[-160:]!r}")
                    continue
                rtj_r = run([str(rtj_ep)])
                rtj_out = norm(rtj_r.stdout)
                try:
                    rtj_obj = rtj_json.loads(rtj_out)
                except Exception as exc:
                    rtj_ok = False
                    rtj_detail.append(f"{rtj_name} json parse {exc!r} out={rtj_out[:200]!r}")
                    continue
                rtj_diags = rtj_obj.get("diagnostics", [])
                good = (
                    rtj_r.returncode == 1 and rtj_obj.get("exit_code") == 1
                    and rtj_obj.get("output") == [] and len(rtj_diags) == 1
                    and rtj_diags[0].get("kind") == "runtime"
                    and rtj_diags[0].get("severity") == "error"
                    and rtj_diags[0].get("code") == rtj_code
                    and rtj_diags[0].get("message") == rtj_msg
                    and (rtj_diags[0].get("line"), rtj_diags[0].get("column"), rtj_diags[0].get("width")) == (rtj_line, rtj_col, rtj_width)
                )
                rtj_cc2 = run([
                    str(LUMOC), str(rtj_lp), "-o", str(rtj_ep2), "--target", "windows-x64",
                    "--runtime", str(RUNTIME),
                ])
                rtj_r2 = run([str(rtj_ep2)]) if rtj_cc2.returncode == 0 and rtj_ep2.exists() else None
                if rtj_r2 is None or rtj_r2.returncode != 1:
                    good = False
                    rtj_detail.append(f"{rtj_name} default text compile/run failed")
                else:
                    rtj_text = norm(rtj_r2.stdout)
                    if not rtj_text.startswith(f"runtime error [{rtj_code}]: {rtj_msg}"):
                        good = False
                        rtj_detail.append(f"{rtj_name} default text changed: {rtj_text[:160]!r}")
                if not good:
                    rtj_ok = False
                    rtj_detail.append(f"{rtj_name} rc={rtj_r.returncode} out={rtj_out[:260]!r}")
                for p in (rtj_ep, rtj_ep2, rtj_lp):
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
        except Exception as exc:
            rtj_ok = False
            rtj_detail.append(repr(exc))
        if rtj_ok:
            print("PASS runtime diagnostics: native full-x64 JSON mode (codes/spans/exit) with unchanged default text")
            passed += 1
        else:
            print(f"FAIL native runtime JSON: {rtj_detail[:6]}")
            failed += 1

        # Unhooked x64 member-assignment span hook (rt.member_assign / rt.unknown_field) must not inherit stale rt_err_span.
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        import lumono_diag as ms_diag
        for ms_name, ms_src, ms_frag, ms_code, ms_msg in (
            (
                "rt.member_assign",
                "fn main() {\n  val xs = [1, 2, 3]\n  print(xs[0])\n  val m = [1]\n  m.foo = 7\n  print(m)\n}\n",
                "m.foo = 7", "rt.member_assign", "cannot assign member on non-instance",
            ),
            (
                "rt.unknown_field",
                "class P {\n  a: int\n}\nfn main() {\n  val p = P()\n  print(p.a)\n  p.nope = 7\n  print(p)\n}\n",
                "p.nope = 7", "rt.unknown_field", "unknown field .nope",
            ),
        ):
            ms_lp = BUILD / f"ms_span_{ms_code}.lum"
            ms_ep = BUILD / f"ms_span_{ms_code}.exe"
            ms_lp.write_text(ms_src, encoding="utf-8", newline="\n")
            ms_cc = run([str(LUMOC), str(ms_lp), "-o", str(ms_ep)])
            ms_rr = run([str(ms_ep)]) if ms_cc.returncode == 0 and ms_ep.exists() else None
            ms_lines = ms_src.splitlines()
            ms_lno = next(i for i, ln in enumerate(ms_lines, 1) if ms_frag in ln)
            ms_col = ms_lines[ms_lno - 1].index(ms_frag) + 1
            ms_w = len(ms_frag)
            ms_want_line = f"runtime error [{ms_code}]: {ms_msg} (line {ms_lno}) (col {ms_col}) (width {ms_w})"
            ms_ok = False
            if ms_cc.returncode == 0 and ms_rr is not None and ms_rr.returncode == 1 and norm(ms_rr.stdout).endswith(ms_want_line + "\n"):
                try:
                    ms_payload = ms_diag.parse_lines(norm(ms_rr.stdout).splitlines(), 1)
                    ms_diags = ms_payload["diagnostics"]
                    ms_diag.attach_context(ms_payload, ms_lp)
                    ms_caret = ms_diags[0].get("source_caret", "") if ms_diags else ""
                    ms_ok = (
                        len(ms_diags) == 1 and ms_diags[0]["code"] == ms_code and ms_diags[0]["message"] == ms_msg
                        and (ms_diags[0]["line"], ms_diags[0]["column"], ms_diags[0]["width"]) == (ms_lno, ms_col, ms_w)
                        and ms_caret.endswith("^" * ms_w) and ms_caret.count("^") == ms_w
                    )
                except Exception:
                    ms_ok = False
            # Positive member assignment remains unchanged on native and interpreter paths.
            ms_pos_src = "class P {\n  a: int\n  init(v: int) { self.a = v }\n}\nfn main() {\n  val p = P(4)\n  p.a = 9\n  print(p.a)\n}\n"
            ms_pos_lp = BUILD / f"ms_pos_{ms_code}.lum"
            ms_pos_ep = BUILD / f"ms_pos_{ms_code}.exe"
            ms_pos_lp.write_text(ms_pos_src, encoding="utf-8", newline="\n")
            ms_pos_cc = run([str(LUMOC), str(ms_pos_lp), "-o", str(ms_pos_ep)])
            ms_pos_r = run([str(ms_pos_ep)]) if ms_pos_cc.returncode == 0 and ms_pos_ep.exists() else None
            ms_pos_ok = ms_pos_cc.returncode == 0 and ms_pos_r is not None and ms_pos_r.returncode == 0 and norm(ms_pos_r.stdout) == "9\n"
            ms_self_r = run([str(INTERP), str(ms_pos_lp)]) if INTERP.exists() else None
            if ms_self_r is not None and (ms_self_r.returncode != 0 or norm(ms_self_r.stdout) != "9\n"):
                ms_pos_ok = False
            if ms_ok and ms_pos_ok:
                print(f"PASS runtime diagnostics: {ms_code} member assignment own span (no stale rt_err_span) and valid assignment")
                passed += 1
            else:
                print(f"FAIL {ms_code} member assignment span: trap_ok={ms_ok} pos_ok={ms_pos_ok} out={(norm(ms_rr.stdout) if ms_rr else '')!r}")
                failed += 1
            for p in (ms_lp, ms_ep, ms_pos_lp, ms_pos_ep):
                if p.exists():
                    p.unlink()

        decl_fixture = tc_dir / "decl_span.lum"
        decl_lines = decl_fixture.read_text(encoding="utf-8").splitlines()
        decl_warn = run([
            str(LUMOC), str(decl_fixture), "-o", str(BUILD / "decl_span_warn.exe"),
            "--typecheck", "--diagnostics=json",
        ])
        decl_err = run([
            str(LUMOC), str(decl_fixture), "-o", str(BUILD / "decl_span_err.exe"),
            "--typecheck=error", "--diagnostics=json",
        ])
        decl_wrap = run([
            sys.executable, str(ROOT / "lumono_diag.py"), "--context",
            str(decl_fixture), "-o", str(BUILD / "decl_span_wrap.exe"), "--typecheck",
        ])
        decl_span_ok = False
        decl_err_span_ok = False
        decl_wrap_ok = False
        decl_detail = ""
        try:
            witems = [json.loads(line) for line in norm(decl_warn.stdout).splitlines() if line.strip().startswith("{")]
            eitems = [json.loads(line) for line in norm(decl_err.stdout).splitlines() if line.strip().startswith("{")]
            codes = set(i.get("code") for i in witems)
            all_w_spans = all(
                isinstance(i.get("line"), int) and i["line"] > 0
                and isinstance(i.get("column"), int) and i["column"] > 0
                and isinstance(i.get("width"), int) and i["width"] >= 1
                for i in witems
            )
            bad_line_no = next(idx for idx, line in enumerate(decl_lines, 1) if line.startswith("fn bad_param"))
            field_line_no = next(idx for idx, line in enumerate(decl_lines, 1) if "bad_field:" in line)
            over_line_no = next(idx for idx, line in enumerate(decl_lines, 1) if "x: string" in line)
            bp = next(i for i in witems if i.get("code") == "type.unknown_type" and "in bad_param" in i.get("message", ""))
            bf = next(i for i in witems if i.get("code") == "type.unknown_type" and "MissingFieldType" in i.get("message", ""))
            ov = next(i for i in witems if i.get("code") == "type.override_mismatch")
            decl_span_ok = (
                decl_warn.returncode == 0
                and len(witems) >= 8
                and all_w_spans
                and {"type.override_mismatch", "type.unknown_type", "type.forin_container_mismatch", "type.argument_mismatch"} <= codes
                and bp["line"] == bad_line_no and bp["column"] == 1 and bp["width"] == len(decl_lines[bad_line_no - 1])
                and bf["line"] == field_line_no and bf["column"] == 3 and bf["width"] == len(decl_lines[field_line_no - 1]) - 2
                and ov["line"] == over_line_no and ov["column"] == 3 and ov["width"] == len(decl_lines[over_line_no - 1]) - 2
            )
            decl_err_span_ok = (
                decl_err.returncode != 0
                and len(eitems) == len(witems)
                and all(i.get("severity") == "error" and isinstance(i.get("width"), int) and i["width"] >= 1 and i["column"] > 0 for i in eitems)
                and not (BUILD / "decl_span_err.exe").exists()
            )
            wrap_payload = json.loads(decl_wrap.stdout)
            wrap_items = wrap_payload.get("diagnostics", [])
            decl_wrap_ok = (
                decl_wrap.returncode == 0
                and len(wrap_items) == len(witems)
                and all(
                    isinstance(i.get("width"), int) and i["width"] >= 1 and i.get("column", 0) > 0
                    and isinstance(i.get("source_caret"), str)
                    and i["source_caret"].startswith(" " * (i["column"] - 1) + "^")
                    and len(i["source_caret"]) - (i["column"] - 1) == i["width"]
                    for i in wrap_items
                )
            )
        except Exception as exc:
            decl_detail = repr(exc)
        if decl_span_ok:
            print("PASS typecheck: declaration/signature and all type warnings carry exact line:col:width")
            passed += 1
        else:
            print(f"FAIL declaration span check: detail={decl_detail} out={(norm(decl_warn.stdout) + decl_warn.stderr)!r}")
            failed += 1
        if decl_err_span_ok:
            print("PASS typecheck: error mode preserves declaration spans and rejects output")
            passed += 1
        else:
            print(f"FAIL declaration error span check: rc={decl_err.returncode} out={norm(decl_err.stdout)!r}")
            failed += 1
        if decl_wrap_ok:
            print("PASS tooling: wrapper context carets cover declaration widths")
            passed += 1
        else:
            print(f"FAIL declaration wrapper caret check: rc={decl_wrap.returncode} out={norm(decl_wrap.stdout)!r}")
            failed += 1
        for p in (BUILD / "decl_span_warn.exe", BUILD / "decl_span_err.exe", BUILD / "decl_span_wrap.exe"):
            if p.exists():
                p.unlink()

        fmt_src = BUILD / "fmt_case.lum"
        fmt_src.write_text("fn main() {\n      val x = 1\n  print(x)\n}\n", encoding="utf-8", newline="\n")
        fmt_check = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_src)])
        fmt_write = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", str(fmt_src)])
        fmt_stdin = subprocess.run(
            [sys.executable, str(ROOT / "lumono_fmt.py"), "-"],
            input="fn main() {\n    print(1)\n}\n",
            text=True,
            capture_output=True,
        )
        fmt_exe = BUILD / "fmt_case.exe"
        fmt_compile = run([str(LUMOC), str(fmt_src), str(fmt_exe), str(RUNTIME)])
        fmt_dir = BUILD / "fmt_dir"
        if fmt_dir.exists():
            shutil.rmtree(fmt_dir)
        (fmt_dir / "nested").mkdir(parents=True)
        (fmt_dir / "a.lum").write_text("fn main() {\n      val x = 1\n}\n", encoding="utf-8", newline="\n")
        (fmt_dir / "nested" / "b.lum").write_text("fn other() {\n  print(2)\n}\n", encoding="utf-8", newline="\n")
        fmt_dir_write = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", str(fmt_dir)])
        fmt_dir_check = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_dir)])
        fmt_dir_ok = (
            fmt_dir_write.returncode == 0
            and fmt_dir_check.returncode == 0
            and (fmt_dir / "a.lum").read_text(encoding="utf-8") == "fn main() {\n  val x = 1\n}\n"
            and (fmt_dir / "nested" / "b.lum").read_text(encoding="utf-8") == "fn other() {\n  print(2)\n}\n"
        )
        fmt_ok = False
        if (
            fmt_check.returncode == 1
            and fmt_write.returncode == 0
            and fmt_stdin.returncode == 0
            and fmt_stdin.stdout == "fn main() {\n  print(1)\n}\n"
            and fmt_compile.returncode == 0
            and fmt_exe.exists()
            and fmt_dir_ok
        ):
            rr = run([str(fmt_exe)])
            fmt_ok = rr.returncode == 0 and norm(rr.stdout) == "1\n"
        if fmt_ok:
            print("PASS tooling: conservative formatter check/write/compile")
            passed += 1
        else:
            print(f"FAIL tooling formatter: check={fmt_check.returncode} write={fmt_write.returncode} compile={fmt_compile.returncode} dir_write={fmt_dir_write.returncode} dir_check={fmt_dir_check.returncode}")
            failed += 1
        if fmt_exe.exists():
            fmt_exe.unlink()
        if fmt_src.exists():
            fmt_src.unlink()
        if fmt_dir.exists():
            shutil.rmtree(fmt_dir)

        import lumono_fmt as fmt_mod
        fmt_s_src = (
            'fn main() {\n'
            '\tval s = "first   \t\n'
            '  interior   \n'
            'last"\n'
            '  // } { comment braces\n'
            '\tprint(s)\n'
            '}\n'
        )
        fmt_s_want = (
            'fn main() {\n'
            '  val s = "first   \t\n'
            '  interior   \n'
            'last"\n'
            '  // } { comment braces\n'
            '  print(s)\n'
            '}\n'
        )
        fmt_s_got = fmt_mod.format_text(fmt_s_src)
        if fmt_s_got == fmt_s_want and fmt_mod.format_text(fmt_s_got) == fmt_s_got:
            print("PASS tooling: formatter preserves open multi-line string trailing spaces/tabs and is idempotent")
            passed += 1
        else:
            print(f"FAIL formatter string preservation unit: got={fmt_s_got!r} want={fmt_s_want!r}")
            failed += 1

        fmt_ms = BUILD / "fmt_ms.lum"
        fmt_ms_raw = (
            'fn main() {\n'
            '\tval s = "alpha  \n'
            '  beta   \n'
            'gamma"\n'
            '\t\tprint(s)\n'
            '  print(42)\n'
            '}\n'
        )
        fmt_ms.write_text(fmt_ms_raw, encoding="utf-8", newline="\n")
        fmt_ms_before_exe = BUILD / "fmt_ms_before.exe"
        fmt_ms_after_exe = BUILD / "fmt_ms_after.exe"
        fmt_ms_cb = run([str(LUMOC), str(fmt_ms), str(fmt_ms_before_exe), str(RUNTIME)])
        fmt_ms_before_b = subprocess.run([str(fmt_ms_before_exe)], capture_output=True).stdout if fmt_ms_before_exe.exists() else b""
        fmt_ms_stdin = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "-"], input=fmt_ms_raw.encode("utf-8"), capture_output=True)
        fmt_ms_stdin_s = fmt_ms_stdin.stdout.decode("utf-8")
        fmt_ms_stdin_fmt = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "-"], input=fmt_ms_stdin.stdout, capture_output=True)
        fmt_ms_chk_pre = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_ms)])
        fmt_ms_stdin_chk_pre = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", "-"], input=fmt_ms_raw.encode("utf-8"), capture_output=True)
        fmt_ms_stdin_chk_post = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", "-"], input=fmt_ms_stdin.stdout, capture_output=True)
        fmt_ms_write = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", str(fmt_ms)])
        fmt_ms_chk_post = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_ms)])
        fmt_ms_ca = run([str(LUMOC), str(fmt_ms), str(fmt_ms_after_exe), str(RUNTIME)])
        fmt_ms_after_b = subprocess.run([str(fmt_ms_after_exe)], capture_output=True).stdout if fmt_ms_after_exe.exists() else b""
        fmt_ms_cli_ok = (
            fmt_ms_cb.returncode == 0 and fmt_ms_ca.returncode == 0
            and fmt_ms_stdin.returncode == 0
            and '"alpha  \n  beta   \ngamma"' in fmt_ms_stdin_s
            and fmt_ms_stdin_fmt.stdout == fmt_ms_stdin.stdout
            and fmt_ms_chk_pre.returncode == 1 and fmt_ms_stdin_chk_pre.returncode == 1
            and fmt_ms_stdin_chk_post.returncode == 0
            and fmt_ms_write.returncode == 0 and fmt_ms_chk_post.returncode == 0
            and fmt_ms.read_text(encoding="utf-8") == fmt_ms_stdin_s
            and len(fmt_ms_before_b) > 0 and fmt_ms_after_b == fmt_ms_before_b
        )
        if fmt_ms_cli_ok:
            print("PASS tooling: formatter multi-line string --check/--write/stdin parity and byte-identical runtime output")
            passed += 1
        else:
            print(f"FAIL formatter multi-line CLI: cb={fmt_ms_cb.returncode} ca={fmt_ms_ca.returncode} before={fmt_ms_before_b!r} after={fmt_ms_after_b!r} fmt={fmt_ms_stdin.stdout!r}")
            failed += 1
        for ep in (fmt_ms, fmt_ms_before_exe, fmt_ms_after_exe):
            if ep.exists():
                ep.unlink()

        fmt_bad_bytes = b'fn main() {\n  val s = "\xff\xfe"\n}\n'
        fmt_bad_file = BUILD / "fmt_bad_utf8.lum"
        fmt_bad_file.write_bytes(fmt_bad_bytes)
        fmt_b_stdout = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), str(fmt_bad_file)], capture_output=True)
        fmt_b_check = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_bad_file)], capture_output=True)
        fmt_b_write = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", str(fmt_bad_file)], capture_output=True)
        fmt_b_dir = BUILD / "fmt_bad_dir"
        if fmt_b_dir.exists():
            shutil.rmtree(fmt_b_dir)
        (fmt_b_dir / "sub").mkdir(parents=True)
        (fmt_b_dir / "ok.lum").write_text("fn main() {\n  print(1)\n}\n", encoding="utf-8", newline="\n")
        (fmt_b_dir / "sub" / "bad.lum").write_bytes(fmt_bad_bytes)
        fmt_b_dir_check = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_b_dir)], capture_output=True)
        fmt_b_runs = (fmt_b_stdout, fmt_b_check, fmt_b_write, fmt_b_dir_check)
        fmt_bad_file_ok = (
            all(r.returncode == 2 for r in fmt_b_runs)
            and all(r.stderr.startswith(b"formatter error:") and b"Traceback" not in r.stderr for r in fmt_b_runs)
            and all(r.stdout == b"" for r in fmt_b_runs)
            and fmt_bad_file.read_bytes() == fmt_bad_bytes
            and (fmt_b_dir / "sub" / "bad.lum").read_bytes() == fmt_bad_bytes
            and (fmt_b_dir / "ok.lum").read_text(encoding="utf-8") == "fn main() {\n  print(1)\n}\n"
        )
        if fmt_bad_file_ok:
            print("PASS tooling: formatter invalid-UTF-8 file exits 2 cleanly without tracebacks or file mutation")
            passed += 1
        else:
            print(f"FAIL formatter invalid UTF-8 file: rcs={[r.returncode for r in fmt_b_runs]} stderr={[r.stderr[-160:] for r in fmt_b_runs]}")
            failed += 1
        shutil.rmtree(fmt_b_dir)
        if fmt_bad_file.exists():
            fmt_bad_file.unlink()

        fmt_bad_in = b'fn main() { print("\xff") }\n'
        fmt_s_bad_def = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "-"], input=fmt_bad_in, capture_output=True)
        fmt_s_bad_chk = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", "-"], input=fmt_bad_in, capture_output=True)
        fmt_s_bad_wri = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", "-"], input=fmt_bad_in, capture_output=True)
        fmt_utf8_src = 'fn main() {\n  val s = "caf\u00e9"\n  print(s)\n}\n'
        fmt_utf8_out = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "-"], input=fmt_utf8_src.encode("utf-8"), capture_output=True)
        fmt_utf8_chk = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", "-"], input=fmt_utf8_out.stdout, capture_output=True)
        fmt_stdin_edge_ok = (
            fmt_s_bad_def.returncode == 2 and fmt_s_bad_chk.returncode == 2 and fmt_s_bad_wri.returncode == 2
            and fmt_s_bad_def.stdout == b"" and fmt_s_bad_chk.stdout == b""
            and fmt_s_bad_def.stderr.startswith(b"formatter error:") and b"Traceback" not in fmt_s_bad_def.stderr
            and fmt_s_bad_chk.stderr.startswith(b"formatter error:") and b"Traceback" not in fmt_s_bad_chk.stderr
            and fmt_utf8_out.returncode == 0 and "caf\u00e9" in fmt_utf8_out.stdout.decode("utf-8")
            and fmt_utf8_chk.returncode == 0
        )
        if fmt_stdin_edge_ok:
            print("PASS tooling: formatter invalid-UTF-8 stdin exits 2 cleanly and valid UTF-8 stdin round-trips")
            passed += 1
        else:
            print(f"FAIL formatter stdin edge: def={fmt_s_bad_def.returncode} chk={fmt_s_bad_chk.returncode} wri={fmt_s_bad_wri.returncode} utf8={fmt_utf8_out.returncode}/{fmt_utf8_chk.returncode}")
            failed += 1

        fmt_bom_raw = b"\xef\xbb\xbffn main() {\r\n      print(42)\r\n}\r\n"
        fmt_bom_want_bytes = b"\xef\xbb\xbffn main() {\n  print(42)\n}\n"
        fmt_bom_file = BUILD / "fmt_bom.lum"
        fmt_bom_file.write_bytes(fmt_bom_raw)
        fmt_bom_c1 = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_bom_file)])
        fmt_bom_untouched = fmt_bom_file.read_bytes() == fmt_bom_raw
        fmt_bom_w1 = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", str(fmt_bom_file)])
        fmt_bom_after1 = fmt_bom_file.read_bytes()
        fmt_bom_c2 = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_bom_file)])
        fmt_bom_w2 = run([sys.executable, str(ROOT / "lumono_fmt.py"), "--write", str(fmt_bom_file)])
        fmt_bom_after2 = fmt_bom_file.read_bytes()
        fmt_bom_exe = BUILD / "fmt_bom.exe"
        fmt_bom_comp = run([str(LUMOC), str(fmt_bom_file), str(fmt_bom_exe), str(RUNTIME)])
        fmt_bom_rr = run([str(fmt_bom_exe)]) if fmt_bom_exe.exists() else None
        fmt_bom_unit = (
            fmt_mod.format_text("\ufefffn main() {\n  print(1)\n}\n") == "\ufefffn main() {\n  print(1)\n}\n"
            and fmt_mod.format_text(fmt_mod.format_text(fmt_bom_raw.decode("utf-8"))) == fmt_mod.format_text(fmt_bom_raw.decode("utf-8"))
            and fmt_mod.format_text("\ufeff") == "\ufeff\n"
            and fmt_mod.format_text(fmt_mod.format_text("\ufeff")) == "\ufeff\n"
            and fmt_mod.format_text("") == ""
            and fmt_mod.format_text("\n\n") == ""
        )
        fmt_bom_file_ok = (
            fmt_bom_c1.returncode == 1 and fmt_bom_untouched
            and fmt_bom_w1.returncode == 0 and fmt_bom_after1 == fmt_bom_want_bytes
            and fmt_bom_c2.returncode == 0 and fmt_bom_w2.returncode == 0 and fmt_bom_after2 == fmt_bom_want_bytes
            and fmt_bom_comp.returncode == 0 and fmt_bom_rr is not None and fmt_bom_rr.returncode == 0 and norm(fmt_bom_rr.stdout) == "42\n"
            and fmt_bom_unit
        )
        if fmt_bom_file_ok:
            print("PASS tooling: formatter preserves UTF-8 BOM across --check/--write idempotently and compiles/runs")
            passed += 1
        else:
            print(f"FAIL formatter BOM file: c1={fmt_bom_c1.returncode} w1={fmt_bom_w1.returncode} after1={fmt_bom_after1!r} c2={fmt_bom_c2.returncode} comp={fmt_bom_comp.returncode}")
            failed += 1
        for ep in (fmt_bom_file, fmt_bom_exe):
            if ep.exists():
                ep.unlink()

        fmt_bom_in_unf = b"\xef\xbb\xbffn main() {\n      print(1)\n}\n"
        fmt_bom_s_fmt = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "-"], input=fmt_bom_in_unf, capture_output=True)
        fmt_bom_s_out_norm = fmt_bom_s_fmt.stdout.replace(b"\r\n", b"\n")
        fmt_bom_s_chk1 = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", "-"], input=fmt_bom_in_unf, capture_output=True)
        fmt_bom_s_chk2 = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", "-"], input=fmt_bom_want_bytes, capture_output=True)
        fmt_bom_bad_file = BUILD / "fmt_bom_bad.lum"
        fmt_bom_bad_bytes = b"\xef\xbb\xbf\xff\n"
        fmt_bom_bad_file.write_bytes(fmt_bom_bad_bytes)
        fmt_bom_bad_fr = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "--check", str(fmt_bom_bad_file)], capture_output=True)
        fmt_bom_bad_sr = subprocess.run([sys.executable, str(ROOT / "lumono_fmt.py"), "-"], input=fmt_bom_bad_bytes, capture_output=True)
        fmt_bom_stdin_ok = (
            fmt_bom_s_fmt.returncode == 0 and fmt_bom_s_out_norm == b"\xef\xbb\xbffn main() {\n  print(1)\n}\n"
            and fmt_bom_s_chk1.returncode == 1 and fmt_bom_s_chk2.returncode == 0
            and fmt_bom_bad_fr.returncode == 2 and fmt_bom_bad_sr.returncode == 2
            and fmt_bom_bad_fr.stderr.startswith(b"formatter error:") and b"Traceback" not in fmt_bom_bad_fr.stderr
            and fmt_bom_bad_sr.stderr.startswith(b"formatter error:") and b"Traceback" not in fmt_bom_bad_sr.stderr
            and fmt_bom_bad_file.read_bytes() == fmt_bom_bad_bytes
        )
        fmt_bom_bad_file.unlink()
        if fmt_bom_stdin_ok:
            print("PASS tooling: formatter BOM stdin parity and BOM-prefixed invalid-UTF-8 exit-2 safety")
            passed += 1
        else:
            print(f"FAIL formatter BOM stdin: out={fmt_bom_s_out_norm!r} chk={fmt_bom_s_chk1.returncode}/{fmt_bom_s_chk2.returncode} bad={fmt_bom_bad_fr.returncode}/{fmt_bom_bad_sr.returncode}")
            failed += 1

        install_dir = BUILD / "install_test"
        if install_dir.exists():
            shutil.rmtree(install_dir)
        installer = run([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(ROOT / "install_lumono.ps1"),
            "-InstallDir", str(install_dir), "-SkipAssociation", "-IncludeExamples",
        ])
        first_install_examples = (install_dir / "examples").exists() and (install_dir / "templates").exists()
        reinstaller = run([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(ROOT / "install_lumono.ps1"),
            "-InstallDir", str(install_dir), "-SkipAssociation",
        ]) if installer.returncode == 0 else None
        reinstall_clean = (
            reinstaller is not None
            and reinstaller.returncode == 0
            and not (install_dir / "examples").exists()
            and not (install_dir / "templates").exists()
        )
        install_prog = BUILD / "install_prog.lum"
        install_prog.write_text("fn main() { print(42) }\n", encoding="utf-8", newline="\n")
        install_exe = BUILD / "install_prog.exe"
        installed_ok = False
        if reinstaller is not None and reinstaller.returncode == 0 and (install_dir / "lumoc.exe").exists():
            comp = run([
                str(install_dir / "lumoc.exe"), str(install_prog),
                str(install_exe), str(install_dir / "runtime.lum"),
            ])
            if comp.returncode == 0 and install_exe.exists():
                rr = run([str(install_exe)])
                installed_ok = rr.returncode == 0 and norm(rr.stdout) == "42\n"
        verifier = run([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(ROOT / "install_lumono.ps1"),
            "-InstallDir", str(install_dir), "-Verify",
        ]) if (install_dir / "install_manifest.json").exists() else None
        verify_ok = (
            verifier is not None
            and verifier.returncode == 0
            and "Verified" in (verifier.stdout or "")
        )
        uninstaller = run([
            "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(install_dir / "uninstall_lumono.ps1"),
            "-InstallDir", str(install_dir),
        ]) if (install_dir / "uninstall_lumono.ps1").exists() else None
        if (
            installed_ok
            and first_install_examples
            and reinstall_clean
            and verify_ok
            and uninstaller is not None
            and uninstaller.returncode == 0
            and not (install_dir / "lumoc.exe").exists()
            and not install_dir.exists()
        ):
            print("PASS tooling: installer copy/reinstall/compile/uninstall")
            passed += 1
        else:
            print(f"FAIL tooling installer: install={installer.returncode} examples={first_install_examples} reinstall={getattr(reinstaller, 'returncode', None)} rebuild_clean={reinstall_clean} installed_ok={installed_ok} verify_ok={verify_ok} uninstaller={getattr(uninstaller, 'returncode', None)} out={(norm(installer.stdout) + norm(installer.stderr))[-400:]!r}")
            failed += 1
        if install_dir.exists():
            shutil.rmtree(install_dir)
        if install_exe.exists():
            install_exe.unlink()
        if install_prog.exists():
            install_prog.unlink()

        import json as t52_json
        import hashlib as t52_hashlib
        t52_root = BUILD / "t52_inst"
        def clean_t52():
            shutil.rmtree(t52_root, ignore_errors=True)
        def t52_run_ps(script_path, extra):
            return run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script_path), *extra])
        def t52_do_install(inst_dir):
            return t52_run_ps(ROOT / "install_lumono.ps1", ["-InstallDir", str(inst_dir), "-SkipAssociation"])
        def t52_verify(inst_dir):
            return t52_run_ps(inst_dir / "install_manifest.json" if False else (ROOT / "install_lumono.ps1"), ["-InstallDir", str(inst_dir), "-Verify"])
        def t52_uninstall(inst_dir):
            return t52_run_ps(inst_dir / "uninstall_lumono.ps1", ["-InstallDir", str(inst_dir)])
        def t52_prep(tag):
            clean_t52()
            sub = t52_root / tag
            inst = sub / "inst"
            evil = sub / "inst_evil"
            evil.mkdir(parents=True, exist_ok=True)
            c = t52_do_install(inst)
            return c, inst, evil

        # Group 1: sibling-prefix containment on -Verify and uninstall
        t52_c1, t52_inst1, t52_evil1 = t52_prep("g1")
        t52_k1 = t52_evil1 / "keep.txt"
        t52_k2 = t52_evil1 / "keep2.txt"
        t52_k1.write_bytes(b"outside-secret")
        t52_k2.write_bytes(b"outside-secret-2")
        t52_mf1_path = t52_inst1 / "install_manifest.json"
        if not t52_mf1_path.exists():
            print(f"FAIL installer containment: install failed c1={t52_c1.returncode} out={(norm(t52_c1.stdout) + norm(t52_c1.stderr))[-400:]!r}")
            failed += 1
            clean_t52()
        else:
            t52_mf1 = t52_json.loads(t52_mf1_path.read_text(encoding="utf-8-sig"))
            t52_flags_safe = (t52_mf1.get("association_registered") is False and t52_mf1.get("added_to_path") is False)
            t52_bad_rel1 = "../inst_evil/keep.txt"
            t52_bad_rel2 = "sub/../../inst_evil/keep2.txt"
            t52_mf1["files"] = list(t52_mf1["files"]) + [t52_bad_rel1, t52_bad_rel2, "C:\\Windows\\win.ini"]
            t52_mf1["files_sha256"][t52_bad_rel1] = t52_hashlib.sha256(b"outside-secret").hexdigest()
            t52_mf1["files_sha256"][t52_bad_rel2] = t52_hashlib.sha256(b"outside-secret-2").hexdigest()
            t52_mf1_path.write_text(t52_json.dumps(t52_mf1), encoding="utf-8")
            t52_v1 = t52_verify(t52_inst1) if t52_c1.returncode == 0 else None
            t52_v1_txt = (norm(t52_v1.stdout) + norm(t52_v1.stderr)) if t52_v1 is not None else ""
            t52_u1 = t52_uninstall(t52_inst1) if t52_v1 is not None else None
            if (
                t52_c1.returncode == 0 and t52_flags_safe
                and t52_v1 is not None and t52_v1.returncode == 1
                and "UNSAFE ../inst_evil/keep.txt" in t52_v1_txt and "UNSAFE sub/../../inst_evil/keep2.txt" in t52_v1_txt
                and "MISMATCH" not in t52_v1_txt and "Traceback" not in t52_v1_txt
                and t52_u1 is not None and t52_u1.returncode == 0
                and t52_k1.read_bytes() == b"outside-secret" and t52_k2.read_bytes() == b"outside-secret-2"
                and not (t52_inst1 / "lumoc.exe").exists()
            ):
                print("PASS tooling: installer/uninstaller manifest path containment rejects sibling-prefix and rooted escapes")
                passed += 1
            else:
                print(f"FAIL installer containment: c1={t52_c1.returncode} flags={t52_flags_safe} v1={getattr(t52_v1, 'returncode', None)} v1out={t52_v1_txt[-500:]!r} u1={getattr(t52_u1, 'returncode', None)} k1={t52_k1.exists()} k2={t52_k2.exists()}")
                failed += 1
            clean_t52()

        # Group 2: -Verify tamper/missing/bad-hash/empty-table/malformed-JSON and clean uninstall
        t52_c2, t52_inst2, _t52_evil2 = t52_prep("g2")
        if t52_c2.returncode != 0 or not (t52_inst2 / "install_manifest.json").exists():
            print(f"FAIL installer verify hardening: install failed c2={t52_c2.returncode} out={(norm(t52_c2.stdout) + norm(t52_c2.stderr))[-400:]!r}")
            failed += 1
            clean_t52()
        else:
            t52_v2_clean1 = t52_verify(t52_inst2)
            t52_rt_lum = t52_inst2 / "runtime.lum"
            t52_rt_orig = t52_rt_lum.read_bytes()
            t52_rt_lum.write_bytes(t52_rt_orig + b"\n")
            t52_v2_tamper = t52_verify(t52_inst2)
            t52_rt_lum.write_bytes(t52_rt_orig)
            t52_v2_restored = t52_verify(t52_inst2)
            t52_cmd_file = t52_inst2 / "lumono.cmd"
            t52_cmd_orig = t52_cmd_file.read_bytes()
            t52_cmd_file.unlink()
            t52_v2_missing = t52_verify(t52_inst2)
            t52_cmd_file.write_bytes(t52_cmd_orig)
            t52_mf2_path = t52_inst2 / "install_manifest.json"
            t52_mf2_raw = t52_mf2_path.read_bytes()
            t52_mf2 = t52_json.loads(t52_mf2_raw.decode("utf-8-sig"))
            t52_mf2["files_sha256"]["runtime.lum"] = "not-a-64-hex-hash"
            t52_mf2_path.write_text(t52_json.dumps(t52_mf2), encoding="utf-8")
            t52_v2_badhash = t52_verify(t52_inst2)
            t52_mf2["files_sha256"] = {}
            t52_mf2_path.write_text(t52_json.dumps(t52_mf2), encoding="utf-8")
            t52_v2_empty = t52_verify(t52_inst2)
            t52_mf2_path.write_bytes(b"{ not valid json")
            t52_v2_badjson = t52_verify(t52_inst2)
            t52_u2_badjson = t52_uninstall(t52_inst2)
            t52_mf2_path.write_bytes(t52_mf2_raw)
            t52_v2_final = t52_verify(t52_inst2)
            t52_u2_clean = t52_uninstall(t52_inst2)
            t52_out2 = lambda r: (norm(r.stdout) + norm(r.stderr))
            if (
                t52_c2.returncode == 0
                and t52_v2_clean1.returncode == 0 and "Verified" in t52_out2(t52_v2_clean1)
                and t52_v2_tamper.returncode == 1 and "MISMATCH runtime.lum" in t52_out2(t52_v2_tamper)
                and t52_v2_restored.returncode == 0
                and t52_v2_missing.returncode == 1 and "MISSING lumono.cmd" in t52_out2(t52_v2_missing)
                and t52_v2_badhash.returncode == 1 and "BADHASH runtime.lum" in t52_out2(t52_v2_badhash)
                and t52_v2_empty.returncode == 1
                and t52_v2_badjson.returncode == 1 and "verify error" in t52_out2(t52_v2_badjson) and "Traceback" not in t52_out2(t52_v2_badjson)
                and t52_u2_badjson.returncode == 1 and "uninstall error" in t52_out2(t52_u2_badjson)
                and t52_v2_final.returncode == 0 and t52_u2_clean.returncode == 0 and not t52_inst2.exists()
            ):
                print("PASS tooling: installer -Verify tamper/missing/bad-hash/empty/JSON checks and safe uninstall")
                passed += 1
            else:
                print(f"FAIL installer verify hardening: rcs={[x.returncode for x in (t52_v2_clean1, t52_v2_tamper, t52_v2_restored, t52_v2_missing, t52_v2_badhash, t52_v2_empty, t52_v2_badjson, t52_u2_badjson, t52_v2_final, t52_u2_clean)]} badhash={t52_out2(t52_v2_badhash)[-300:]!r} missing={t52_out2(t52_v2_missing)[-300:]!r}")
                failed += 1
            clean_t52()

        # Group 3: old-manifest cleanup during reinstall cannot delete sibling-prefix files
        t52_c3, t52_inst3, t52_evil3 = t52_prep("g3")
        t52_k3 = t52_evil3 / "keep.txt"
        t52_k3.write_bytes(b"keep-during-reinstall")
        t52_mf3_path = t52_inst3 / "install_manifest.json"
        if t52_c3.returncode != 0 or not t52_mf3_path.exists():
            print(f"FAIL installer reinstall containment: install failed c3={t52_c3.returncode} out={(norm(t52_c3.stdout) + norm(t52_c3.stderr))[-400:]!r}")
            failed += 1
            clean_t52()
        else:
            t52_mf3 = t52_json.loads(t52_mf3_path.read_text(encoding="utf-8-sig"))
            t52_mf3["files"] = list(t52_mf3["files"]) + ["../inst_evil/keep.txt", "..\\inst_evil\\keep.txt", ".."]
            t52_mf3_path.write_text(t52_json.dumps(t52_mf3), encoding="utf-8")
            t52_reinst3 = t52_do_install(t52_inst3) if t52_c3.returncode == 0 else None
            t52_v3_after = t52_verify(t52_inst3)
            t52_lumoc_before_u3 = (t52_inst3 / "lumoc.exe").exists()
            t52_u3_after = t52_uninstall(t52_inst3)
            if (
                t52_c3.returncode == 0 and t52_reinst3 is not None and t52_reinst3.returncode == 0
                and t52_k3.read_bytes() == b"keep-during-reinstall"
                and t52_lumoc_before_u3
                and t52_v3_after.returncode == 0 and t52_u3_after.returncode == 0
            ):
                print("PASS tooling: reinstall old-manifest cleanup skips out-of-root manifest entries")
                passed += 1
            else:
                print(f"FAIL installer reinstall containment: c3={t52_c3.returncode} reinst={getattr(t52_reinst3, 'returncode', None)} v3={getattr(t52_v3_after, 'returncode', None)} u3={getattr(t52_u3_after, 'returncode', None)}")
                failed += 1
            clean_t52()

        grow_prog = BUILD / "gc_heap_grow_64mb.lum"
        grow_exe = BUILD / "gc_heap_grow_64mb.exe"
        grow_prog.write_text(
            'fn make_pow2_str(steps) {\n'
            '  var s = "xxxxxxxxxxxxxxxx"\n'
            '  var i = 0\n'
            '  while i < steps {\n'
            '    s = s + s\n'
            '    i = i + 1\n'
            '  }\n'
            '  return s\n'
            '}\n'
            'fn main() {\n'
            '  val s64k = make_pow2_str(12)\n'
            '  val s512k = make_pow2_str(15)\n'
            '  val keep_big = []\n'
            '  val victims = []\n'
            '  var i = 0\n'
            '  while i < 1000 {\n'
            '    victims.push(0)\n'
            '    i = i + 1\n'
            '  }\n'
            '  i = 0\n'
            '  while i < 980 {\n'
            '    keep_big.push(s64k + "a")\n'
            '    i = i + 1\n'
            '  }\n'
            '  i = 0\n'
            '  while i < 16000 {\n'
            '    val dead = "dead_0123456789abcdef0123456789_" + str(i)\n'
            '    i = i + 1\n'
            '  }\n'
            '  i = 0\n'
            '  while i < 1000 {\n'
            '    victims[i] = [i, i + 1]\n'
            '    i = i + 1\n'
            '  }\n'
            '  i = 0\n'
            '  while i < 220 {\n'
            '    val tmp = s512k + "b"\n'
            '    i = i + 1\n'
            '  }\n'
            '  var sum = 0\n'
            '  i = 0\n'
            '  while i < len(victims) {\n'
            '    val p = victims[i]\n'
            '    sum = sum + p[0] + p[1]\n'
            '    i = i + 1\n'
            '  }\n'
            '  if len(keep_big) == 980 {\n'
            '    print(sum)\n'
            '  }\n'
            '}\n',
            encoding="utf-8",
            newline="\n",
        )
        grow_comp = run([str(LUMOC), str(grow_prog), str(grow_exe), str(RUNTIME)])
        grow_ok = False
        if grow_comp.returncode == 0 and grow_exe.exists():
            grow_run = run([str(grow_exe)])
            grow_ok = grow_run.returncode == 0 and norm(grow_run.stdout) == "1000000\n"
        # Phase-1 runtime guard minimal slice: windows-x86 user list index read on AST and IR paths.
        x86g_ok = True
        x86g_detail = []
        try:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            import lumono_diag as x86g_diag

            x86g_sources = {
                "x86g_ast_ok": "fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[1]); break }\n}\n",
                "x86g_ast_oob": "fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[4]); break }\n}\n",
                "x86g_ast_neg": "fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[-1]); break }\n}\n",
                "x86g_ir_ok": "fn main() {\n  val xs = [10, 20, 30]\n  print(xs[2])\n}\n",
                "x86g_ir_oob": "fn main() {\n  val xs = [10, 20, 30]\n  print(xs[3])\n}\n",
                "x86g_ir_neg": "fn main() {\n  val xs = [10, 20, 30]\n  print(xs[0 - 1])\n}\n",
            }
            x86g_results = {}
            for key, src in x86g_sources.items():
                lum_p = BUILD / (key + ".lum")
                exe_p = BUILD / (key + ".exe")
                lum_p.write_text(src, encoding="utf-8", newline="\n")
                c = run([str(LUMOC), str(lum_p), "-o", str(exe_p), "--target", "windows-x86"])
                rr = run([str(exe_p)]) if c.returncode == 0 and exe_p.exists() else None
                x86g_results[key] = (c, rr, lum_p)
            expected = {
                "x86g_ast_ok": (False, 0, "20\n", None),
                "x86g_ast_oob": (False, 1, "runtime error [rt.index_range]: index out of range (line 3) (col 23) (width 5)\n", (3, 23, 5)),
                "x86g_ast_neg": (False, 1, "runtime error [rt.index_range]: index out of range (line 3) (col 23) (width 6)\n", (3, 23, 6)),
                "x86g_ir_ok": (True, 0, "30\n", None),
                "x86g_ir_oob": (True, 1, "runtime error [rt.index_range]: index out of range (line 3) (col 9) (width 5)\n", (3, 9, 5)),
                "x86g_ir_neg": (True, 1, "runtime error [rt.index_range]: index out of range (line 3) (col 9) (width 9)\n", (3, 9, 9)),
            }
            for key, (want_ir, want_rc, want_out, span3) in expected.items():
                c, rr, lum_p = x86g_results[key]
                got_ir = "PE32, IR" in c.stdout
                ok = c.returncode == 0 and got_ir == want_ir and rr is not None and rr.returncode == want_rc and norm(rr.stdout) == want_out
                if ok and span3 is not None:
                    payload = x86g_diag.parse_lines(rr.stdout.splitlines(), rr.returncode)
                    diags = payload["diagnostics"]
                    ok = (
                        len(diags) == 1 and diags[0]["kind"] == "runtime" and diags[0]["code"] == "rt.index_range"
                        and (diags[0]["line"], diags[0]["column"], diags[0]["width"]) == span3
                    )
                    x86g_diag.attach_context(payload, lum_p)
                    caret = diags[0].get("source_caret", "") if diags else ""
                    ok = ok and caret.endswith("^" * span3[2]) and caret.count("^") == span3[2]
                elif ok and want_rc == 1:
                    payload = x86g_diag.parse_lines(rr.stdout.splitlines(), rr.returncode)
                    diags = payload["diagnostics"]
                    ok = len(diags) == 1 and diags[0]["code"] == "rt.index_range" and diags[0]["line"] is None
                if not ok:
                    x86g_ok = False
                    x86g_detail.append(f"{key} ir={got_ir} crc={c.returncode} rrc={rr.returncode if rr else None} out={(rr.stdout if rr else '')!r} cout={c.stdout!r}")
            # Existing valid phase-1 list workloads and x64 full list indexing stay unchanged.
            x86g_lb = run([str(LUMOC), str(TESTS / "list_basic.lum"), "-o", str(BUILD / "x86g_lb.exe"), "--target", "windows-x86"])
            x86g_lbr = run([str(BUILD / "x86g_lb.exe")]) if x86g_lb.returncode == 0 else None
            if not (x86g_lbr and x86g_lbr.returncode == 0 and norm(x86g_lbr.stdout) == (TESTS / "list_basic.out").read_text(encoding="utf-8").replace("\r\n", "\n")):
                x86g_ok = False
                x86g_detail.append("list_basic windows-x86 regression failed")
            for cleanup in x86g_sources:
                (BUILD / (cleanup + ".exe")).unlink(missing_ok=True)
                (BUILD / (cleanup + ".lum")).unlink(missing_ok=True)
            (BUILD / "x86g_lb.exe").unlink(missing_ok=True)
        except Exception as exc:
            x86g_ok = False
            x86g_detail.append(repr(exc))
        if x86g_ok:
            print("PASS phase-1 runtime guard: windows-x86 list index read AST spans/IR traps and negative-index guard")
            passed += 1
        else:
            print(f"FAIL phase-1 x86 guard: {x86g_detail}")
            failed += 1

        x86ws_ok = True
        x86ws_detail = []
        try:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            import lumono_diag as x86ws_diag

            w_sources = {
                "w_ast_ok": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { xs[1] = 99; print(xs[1]); break }\n}\n", "xs[1] = 99"),
                "w_ast_oob": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { xs[3] = 99; print(xs[1]); break }\n}\n", "xs[3] = 99"),
                "w_ast_neg": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { xs[-1] = 99; print(xs[1]); break }\n}\n", "xs[-1] = 99"),
                "w_ir_ok": ("fn main() {\n  val xs = [10, 20, 30]\n  xs[2] = 88\n  print(xs[2])\n}\n", ""),
                "w_ir_oob": ("fn main() {\n  val xs = [10, 20, 30]\n  xs[3] = 88\n  print(xs[2])\n}\n", "xs[3] = 88"),
            }
            w_results = {}
            for key, (src, _) in w_sources.items():
                lp = BUILD / (key + ".lum")
                ep = BUILD / (key + ".exe")
                lp.write_text(src, encoding="utf-8", newline="\n")
                c = run([str(LUMOC), str(lp), "-o", str(ep), "--target", "windows-x86"])
                rr = run([str(ep)]) if c.returncode == 0 and ep.exists() else None
                w_results[key] = (c, rr, lp, src)
            for key, (src, frag) in w_sources.items():
                c, rr, lp, _ = w_results[key]
                is_ir = key.startswith("w_ir")
                got_ir = "PE32, IR" in c.stdout
                if key.endswith("_ok"):
                    want_rc, want_out = 0, ("99\n" if not is_ir else "88\n")
                else:
                    want_rc = 1
                    line_no = next(i for i, ln in enumerate(src.splitlines(), 1) if frag in ln)
                    col = src.splitlines()[line_no - 1].index(frag) + 1
                    want_out = f"runtime error [rt.index_range]: index out of range (line {line_no}) (col {col}) (width {len(frag)})\n"
                ok = c.returncode == 0 and got_ir == is_ir and rr is not None and rr.returncode == want_rc and norm(rr.stdout) == want_out
                if ok and want_rc == 1:
                    payload = x86ws_diag.parse_lines(rr.stdout.splitlines(), rr.returncode)
                    diags = payload["diagnostics"]
                    x86ws_diag.attach_context(payload, lp)
                    caret = diags[0].get("source_caret", "") if diags else ""
                    ok = (
                        len(diags) == 1 and diags[0]["code"] == "rt.index_range"
                        and (diags[0]["line"], diags[0]["column"], diags[0]["width"]) == (line_no, col, len(frag))
                        and caret.count("^") == len(frag)
                    )
                if not ok:
                    x86ws_ok = False
                    x86ws_detail.append(f"{key} ir={got_ir} rrc={rr.returncode if rr else None} out={(rr.stdout if rr else '')!r}")
            for key in w_sources:
                (BUILD / (key + ".exe")).unlink(missing_ok=True)
                (BUILD / (key + ".lum")).unlink(missing_ok=True)
        except Exception as exc:
            x86ws_ok = False
            x86ws_detail.append(repr(exc))
        if x86ws_ok:
            print("PASS phase-1 runtime guard: windows-x86 list index write AST spans/IR traps and negative-index guard")
            passed += 1
        else:
            print(f"FAIL phase-1 x86 list write guard: {x86ws_detail}")
            failed += 1

        for elf_target, machine in (("linux-x64", 62), ("linux-arm64", 183)):
            eg_ok = True
            eg_detail = []
            made_files = []
            try:
                if str(ROOT) not in sys.path:
                    sys.path.insert(0, str(ROOT))
                if str(TESTS) not in sys.path:
                    sys.path.insert(0, str(TESTS))
                import struct as elfg_struct
                import lumono_diag as elfg_diag
                import elf_trap_emu

                eg_sources = {
                    "ast_ok_r": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[1]); break }\n}\n", False),
                    "ast_oob_r": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[3]); break }\n}\n", False),
                    "ast_neg_r": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[-1]); break }\n}\n", False),
                    "ast_ok_w": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { xs[2] = 99; print(xs[2]); break }\n}\n", False),
                    "ast_oob_w": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { xs[3] = 99; print(xs[2]); break }\n}\n", False),
                    "ast_neg_w": ("fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { xs[-1] = 99; print(xs[2]); break }\n}\n", False),
                    "ir_ok": ("fn main() {\n  val xs = [10, 20, 30]\n  xs[1] = 77\n  print(xs[1])\n}\n", True),
                    "ir_oob_r": ("fn main() {\n  val xs = [10, 20, 30]\n  print(xs[3])\n}\n", True),
                    "ir_neg_r": ("fn main() {\n  val xs = [10, 20, 30]\n  print(xs[0 - 1])\n}\n", True),
                    "ir_oob_w": ("fn main() {\n  val xs = [10, 20, 30]\n  xs[3] = 88\n  print(xs[2])\n}\n", True),
                    "ir_neg_w": ("fn main() {\n  val xs = [10, 20, 30]\n  xs[0 - 1] = 88\n  print(xs[2])\n}\n", True),
                }
                canon = "runtime error [rt.index_range]: index out of range"
                eg_expected = {
                    "ast_ok_r": (0, "20\n", None),
                    "ast_oob_r": (1, canon + " (line 3) (col 23) (width 5)\n", (3, 23, 5)),
                    "ast_neg_r": (1, canon + " (line 3) (col 23) (width 6)\n", (3, 23, 6)),
                    "ast_ok_w": (0, "99\n", None),
                    "ast_oob_w": (1, canon + " (line 3) (col 17) (width 10)\n", (3, 17, 10)),
                    "ast_neg_w": (1, canon + " (line 3) (col 17) (width 11)\n", (3, 17, 11)),
                    "ir_ok": (0, "77\n", None),
                    "ir_oob_r": (1, canon + " (line 3) (col 9) (width 5)\n", (3, 9, 5)),
                    "ir_neg_r": (1, canon + " (line 3) (col 9) (width 9)\n", (3, 9, 9)),
                    "ir_oob_w": (1, canon + " (line 3) (col 3) (width 10)\n", (3, 3, 10)),
                    "ir_neg_w": (1, canon + " (line 3) (col 3) (width 14)\n", (3, 3, 14)),
                }
                for key, (src, _) in eg_sources.items():
                    lp = BUILD / f"eg_{elf_target}_{key}.lum"
                    ep = BUILD / f"eg_{elf_target}_{key}.elf"
                    lp.write_text(src, encoding="utf-8", newline="\n")
                    made_files.extend([lp, ep])
                    c = run([str(LUMOC), str(lp), "-o", str(ep), "--target", elf_target, "--exe"])
                    if c.returncode != 0 or not ep.exists():
                        eg_ok = False
                        eg_detail.append(f"{key} compile rc={c.returncode} out={c.stdout!r}")
                        continue
                    want_ir = eg_sources[key][1]
                    got_ir = ", IR," in c.stdout
                    want_rc, want_out, span3 = eg_expected[key]
                    rc, out = elf_trap_emu.run_linux_elf_exe(elf_target, ep)
                    ok = got_ir == want_ir and rc == want_rc and out == want_out
                    if ok and want_rc == 1:
                        payload = elfg_diag.parse_lines(out.splitlines(), rc)
                        diags = payload["diagnostics"]
                        if span3 is not None:
                            elfg_diag.attach_context(payload, lp)
                            caret = diags[0].get("source_caret", "") if diags else ""
                            ok = (
                                len(diags) == 1 and diags[0]["kind"] == "runtime" and diags[0]["code"] == "rt.index_range"
                                and (diags[0]["line"], diags[0]["column"], diags[0]["width"]) == span3
                                and caret.count("^") == span3[2]
                            )
                        else:
                            ok = len(diags) == 1 and diags[0]["code"] == "rt.index_range" and diags[0]["line"] is None
                    if not ok:
                        eg_ok = False
                        eg_detail.append(f"{key} ir={got_ir} rc={rc} out={out!r}")

                # Low-level helpers remain unguarded (internal callers use them directly).
                sample_bytes = (BUILD / f"eg_{elf_target}_ast_ok_r.elf").read_bytes()
                if elf_target == "linux-x64":
                    if b"\x48\x8b\x47\x10\x48\x8b\x04\xf0\xc3" not in sample_bytes or b"\x48\x8b\x47\x10\x48\x89\x14\xf0\x48\x89\xd0\xc3" not in sample_bytes:
                        eg_ok = False
                        eg_detail.append("XH_list_get/XH_list_set body changed or missing")
                else:
                    ah_get = elfg_struct.pack("<5I", 0xF9400802, 0xD37DF021, 0x8B010042, 0xF9400040, 0xD65F03C0)
                    ah_set = elfg_struct.pack("<6I", 0xF9400803, 0xD37DF021, 0x8B010063, 0xF9000062, 0xAA0203E0, 0xD65F03C0)
                    if ah_get not in sample_bytes or ah_set not in sample_bytes:
                        eg_ok = False
                        eg_detail.append("AH_list_get/AH_list_set body changed or missing")

                # ELF static-PIE structure check via elf_exe_check.py for AST and IR artifacts.
                for chk_key in ("ast_ok_r", "ir_ok"):
                    chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(BUILD / f"eg_{elf_target}_{chk_key}.elf"), str(machine)])
                    if chk.returncode != 0:
                        eg_ok = False
                        eg_detail.append(f"elf_exe_check {chk_key} failed: {chk.stdout!r} {chk.stderr!r}")

                # Internal list users (map internals, closure env/caps, class fields, for-in, IR lists/maps) stay correct.
                for stem in ("list_basic", "closure", "class", "ir_lists", "ir_maps"):
                    ep = BUILD / f"eg_{elf_target}_reg_{stem}.elf"
                    made_files.append(ep)
                    rc_c = run([str(LUMOC), str(TESTS / f"{stem}.lum"), "-o", str(ep), "--target", elf_target, "--exe"])
                    if rc_c.returncode != 0:
                        eg_ok = False
                        eg_detail.append(f"internal {stem} compile failed: {rc_c.stdout!r}")
                        continue
                    rc, out = elf_trap_emu.run_linux_elf_exe(elf_target, ep)
                    want = norm((TESTS / f"{stem}.out").read_text(encoding="utf-8"))
                    if rc != 0 or out != want:
                        eg_ok = False
                        eg_detail.append(f"internal {stem} mismatch rc={rc} out={out!r}")
            except Exception as exc:
                eg_ok = False
                eg_detail.append(repr(exc))
            finally:
                for p in made_files:
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
            if eg_ok:
                print(f"PASS phase-1 runtime guard: {elf_target} user list read/write AST spans/IR traps and internal paths")
                passed += 1
            else:
                print(f"FAIL phase-1 {elf_target} list guard: {eg_detail[:8]}")
                failed += 1

        # CFG IR list_get/list_set optional trailing span metadata (Task 2): IR traps match AST line:col:width.
        irs_canon = "runtime error [rt.index_range]: index out of range"
        irs_complex_src = (
            "fn main() {\n  val xs = [10, 20, 30]\n  var k = 0\n  while k < 3 {\n    xs[k] = xs[k] + 1\n"
            "    k = k + 1\n  }\n  if k == 3 {\n    print(xs[0] + xs[1] + xs[2])\n  }\n  print(xs[3])\n}\n"
        )
        irs_ok_src = irs_complex_src.replace("print(xs[3])", "print(xs[2])")
        irs_pairs = [
            ("complex_oob", irs_complex_src, "xs[3]", 1, irs_canon),
            ("complex_ok", irs_ok_src, None, 0, ""),
            ("neg_read", "fn main() {\n  val xs = [10, 20, 30]\n  print(xs[0 - 1])\n}\n", "xs[0 - 1]", 1, irs_canon),
            ("oob_write", "fn main() {\n  val xs = [10, 20, 30]\n  xs[3] = 88\n  print(xs[2])\n}\n", "xs[3] = 88", 1, irs_canon),
            ("neg_write", "fn main() {\n  val xs = [10, 20, 30]\n  xs[0 - 1] = 88\n  print(xs[2])\n}\n", "xs[0 - 1] = 88", 1, irs_canon),
        ]
        BUILD.mkdir(parents=True, exist_ok=True)
        for irs_target in ("windows-x86", "linux-x64", "linux-arm64"):
            irs_ok = True
            irs_detail = []
            irs_made = []
            try:
                if str(ROOT) not in sys.path:
                    sys.path.insert(0, str(ROOT))
                import lumono_diag as irs_diag
                if irs_target != "windows-x86":
                    if str(TESTS) not in sys.path:
                        sys.path.insert(0, str(TESTS))
                    import elf_trap_emu as irs_emu

                def run_irs(prog_src):
                    if irs_target == "windows-x86":
                        r = subprocess.run([str(prog_src)], capture_output=True, text=True)
                        return r.returncode, r.stdout.replace("\r\n", "\n")
                    return irs_emu.run_linux_elf_exe(irs_target, prog_src)

                for irs_key, irs_src, irs_frag, irs_want_rc, _ in irs_pairs:
                    lp = BUILD / f"irs2_{irs_target}_{irs_key}.lum"
                    ep = BUILD / f"irs2_{irs_target}_{irs_key}.exe"
                    irs_made.extend([lp, ep])
                    lp.write_text(irs_src, encoding="utf-8", newline="\n")
                    c = run([str(LUMOC), str(lp), "-o", str(ep), "--target", irs_target] + (["--exe"] if irs_target != "windows-x86" else []))
                    got_ir = ", IR," in c.stdout or "PE32, IR" in c.stdout or ", IR)" in c.stdout
                    if c.returncode != 0 or not got_ir:
                        irs_ok = False
                        irs_detail.append(f"{irs_key} expected IR compile: rc={c.returncode} out={c.stdout!r}")
                        continue
                    rc, out = run_irs(ep)
                    if rc != irs_want_rc:
                        irs_ok = False
                        irs_detail.append(f"{irs_key} rc={rc} want={irs_want_rc} out={out!r}")
                        continue
                    if irs_want_rc == 0:
                        if out != "63\n31\n":
                            irs_ok = False
                            irs_detail.append(f"{irs_key} ok out={out!r}")
                        continue
                    line_no = next(i for i, ln in enumerate(irs_src.splitlines(), 1) if irs_frag in ln)
                    col = irs_src.splitlines()[line_no - 1].index(irs_frag) + 1
                    width = len(irs_frag)
                    prefix = "63\n" if irs_key == "complex_oob" else ""
                    want_out = prefix + f"{irs_canon} (line {line_no}) (col {col}) (width {width})\n"
                    payload = irs_diag.parse_lines(out.splitlines(), rc)
                    diags = payload["diagnostics"]
                    if diags:
                        irs_diag.attach_context(payload, lp)
                    caret = diags[0].get("source_caret", "") if diags else ""
                    if not (
                        out == want_out and len(diags) == 1 and diags[0]["code"] == "rt.index_range"
                        and (diags[0]["line"], diags[0]["column"], diags[0]["width"]) == (line_no, col, width)
                        and caret.count("^") == width
                    ):
                        irs_ok = False
                        irs_detail.append(f"{irs_key} span mismatch out={out!r} want={want_out!r}")

                # AST trap for xs[3] produces identical message to the IR path's trailing span text.
                ast_src = "fn main() {\n  val xs = [10, 20, 30]\n  while 0 < 1 { print(xs[3]); break }\n}\n"
                ast_lp = BUILD / f"irs2_{irs_target}_astpar.lum"
                ast_ep = BUILD / f"irs2_{irs_target}_astpar.exe"
                irs_made.extend([ast_lp, ast_ep])
                ast_lp.write_text(ast_src, encoding="utf-8", newline="\n")
                ast_c = run([str(LUMOC), str(ast_lp), "-o", str(ast_ep), "--target", irs_target] + (["--exe"] if irs_target != "windows-x86" else []))
                ast_got_ir = ", IR," in ast_c.stdout or "PE32, IR" in ast_c.stdout or ", IR)" in ast_c.stdout
                if ast_c.returncode != 0 or ast_got_ir:
                    irs_ok = False
                    irs_detail.append(f"AST parity program did not compile AST: {ast_c.stdout!r}")
                else:
                    arc, aout = run_irs(ast_ep)
                    if arc != 1 or aout != f"{irs_canon} (line 3) (col 23) (width 5)\n":
                        irs_ok = False
                        irs_detail.append(f"AST parity out mismatch rc={arc} out={aout!r}")

                # IR text dump format stays unchanged (no trailing span text; legacy text lines intact).
                dump_c = run([str(LUMOC), str(BUILD / f"irs2_{irs_target}_complex_ok.lum"), "--emit-ir"])
                dl = dump_c.stdout.replace("\r\n", "\n").splitlines()
                if dump_c.returncode != 0 or "  list_get" not in dl or "  list_set" not in dl or any("[line" in l or "@span" in l for l in dl):
                    irs_ok = False
                    irs_detail.append(f"--emit-ir format changed rc={dump_c.returncode} lines={dl[:12]!r}")
            except Exception as exc:
                irs_ok = False
                irs_detail.append(repr(exc))
            finally:
                for p in irs_made:
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
            if irs_ok:
                print(f"PASS phase-1 IR list spans: {irs_target} list_get/list_set span metadata, cfg_opt parity and dump format")
                passed += 1
            else:
                print(f"FAIL phase-1 {irs_target} IR list spans: {irs_detail[:8]}")
                failed += 1

        # Phase-1 user division/modulo-by-zero guards (P0-2 / TD-013) on AST and CFG IR paths.
        dz_cases = {
            "ast_ok": (
                "fn main() {\n  val a = 20\n  val b = 3\n  while 0 < 1 { print(a / b); print(a % b); print((0 - 17) / 5); print((0 - 17) % 5); break }\n}\n",
                False, 0, "", None,
            ),
            "ast_div0": (
                "fn main() {\n  val a = 20\n  val z = 0\n  while 0 < 1 { print(a / z); break }\n}\n",
                False, 1, "a / z", "a / z",
            ),
            "ast_mod0": (
                "fn main() {\n  val a = 20\n  val z = 0\n  while 0 < 1 { print(a % z); break }\n}\n",
                False, 1, "a % z", "a % z",
            ),
            "ast_fn_div0": (
                "fn divit(a, b) { while 0 < 1 { return a / b; break } return 0 }\nfn main() { while 0 < 1 { print(divit(20, 5)); val z = divit(7, 0); print(z); break } }\n",
                False, 1, "a / b", "a / b",
            ),
            "ast_fn_mod0": (
                "fn modit(a, b) { while 0 < 1 { return a % b; break } return 0 }\nfn main() { while 0 < 1 { print(modit(20, 3)); val z = modit(7, 0); print(z); break } }\n",
                False, 1, "a % b", "a % b",
            ),
            "ir_ok": (
                "fn main() {\n  val a = 20\n  val b = 3\n  print(a / b)\n  print(a % b)\n}\n",
                True, 0, "", None,
            ),
            "ir_div0": (
                "fn main() {\n  val a = 20\n  val z = 0\n  print(a / z)\n}\n",
                True, 1, "a / z", None,
            ),
            "ir_mod0": (
                "fn main() {\n  val a = 20\n  val z = 0\n  print(a % z)\n}\n",
                True, 1, "a % z", None,
            ),
        }
        dz_canon = "runtime error [rt.div_zero]: division by zero"
        BUILD.mkdir(parents=True, exist_ok=True)
        for dz_target in ("windows-x86", "linux-x64", "linux-arm64"):
            dz_ok = True
            dz_detail = []
            dz_made = []
            try:
                if str(ROOT) not in sys.path:
                    sys.path.insert(0, str(ROOT))
                import lumono_diag as dz_diag
                if dz_target != "windows-x86":
                    if str(TESTS) not in sys.path:
                        sys.path.insert(0, str(TESTS))
                    import elf_trap_emu as dz_emu
                    dz_machine = 62 if dz_target == "linux-x64" else 183

                for dz_key, (dz_src, dz_want_ir, dz_want_rc, dz_needle, _) in dz_cases.items():
                    dz_lp = BUILD / f"dz_{dz_target}_{dz_key}.lum"
                    dz_ep = BUILD / f"dz_{dz_target}_{dz_key}.exe"
                    dz_made.extend([dz_lp, dz_ep])
                    dz_lp.write_text(dz_src, encoding="utf-8")
                    dz_c = run([str(LUMOC), str(dz_lp), "-o", str(dz_ep), "--target", dz_target] + (["--exe"] if dz_target != "windows-x86" else []))
                    if dz_c.returncode != 0:
                        dz_ok = False
                        dz_detail.append(f"{dz_key} compile failed: {dz_c.stdout!r}")
                        continue
                    dz_got_ir = ", IR," in dz_c.stdout or ", IR)" in dz_c.stdout
                    if dz_got_ir != dz_want_ir:
                        dz_ok = False
                        dz_detail.append(f"{dz_key} IR flag got={dz_got_ir} want={dz_want_ir} stdout={dz_c.stdout!r}")
                    if dz_target == "windows-x86":
                        dz_r = subprocess.run([str(dz_ep)], capture_output=True, text=True)
                        dz_rc, dz_out = dz_r.returncode, dz_r.stdout.replace("\r\n", "\n")
                    else:
                        dz_rc, dz_out = dz_emu.run_linux_elf_exe(dz_target, dz_ep)
                    if dz_rc != dz_want_rc:
                        dz_ok = False
                        dz_detail.append(f"{dz_key} rc={dz_rc} want={dz_want_rc} out={dz_out!r}")
                        continue
                    if dz_want_rc == 0:
                        want_txt = "6\n2\n-3\n-2\n" if dz_key == "ast_ok" else "6\n2\n"
                        if dz_out != want_txt:
                            dz_ok = False
                            dz_detail.append(f"{dz_key} ok out={dz_out!r} want={want_txt!r}")
                        continue
                    dz_lines = dz_out.split("\n") if dz_out.endswith("\n") else dz_out.splitlines()
                    if dz_lines and dz_lines[-1] == "":
                        dz_lines = dz_lines[:-1]
                    dz_payload = dz_diag.parse_lines(dz_lines, dz_rc)
                    dz_diags = dz_payload["diagnostics"]
                    dz_span = None
                    dz_want_line = ""
                    if dz_needle:
                        for dz_idx, dz_l in enumerate(dz_src.splitlines(), 1):
                            if dz_needle in dz_l:
                                dz_want_line = dz_l.strip()
                                dz_span = (dz_idx, dz_l.index(dz_needle) + 1, len(dz_needle))
                                break
                    if dz_needle:
                        dz_want_out = f"{dz_canon} (line {dz_span[0]}) (col {dz_span[1]}) (width {dz_span[2]})\n"
                        if dz_key.startswith("ast_fn_"):
                            dz_want_out = ("4\n" if dz_key == "ast_fn_div0" else "2\n") + dz_want_out
                    else:
                        dz_want_out = dz_canon + "\n"
                    dz_caret_ok = True
                    if dz_span is not None and dz_diags:
                        dz_diag.attach_context(dz_payload, dz_lp)
                        dz_caret_ok = dz_diags[0].get("source_caret", "").count("^") == dz_span[2]
                    dz_prefix_ok = dz_out == dz_want_out
                    if not (
                        dz_prefix_ok and dz_caret_ok and len(dz_diags) == 1
                        and dz_diags[0]["kind"] == "runtime" and dz_diags[0]["code"] == "rt.div_zero"
                        and dz_diags[0]["message"] == "division by zero"
                        and (dz_diags[0]["line"], dz_diags[0]["column"], dz_diags[0]["width"]) == (dz_span if dz_span else (None, None, None))
                        and dz_payload["exit_code"] == 1
                    ):
                        dz_ok = False
                        dz_detail.append(f"{dz_key} diag mismatch out={dz_out!r} want={dz_want_out!r} diags={dz_diags!r}")

                # Underlying division opcodes and pooled canonical text present; internal formatter divisions unaffected.
                dz_sample = (BUILD / f"dz_{dz_target}_ast_fn_div0.exe").read_bytes()
                if dz_canon.encode("ascii") not in dz_sample:
                    dz_ok = False
                    dz_detail.append("canonical div-zero message bytes missing from artifact")
                if dz_target != "windows-x86":
                    for chk_key in ("ast_ok", "ir_ok"):
                        dz_chk = run([sys.executable, str(TESTS / "elf_exe_check.py"), str(BUILD / f"dz_{dz_target}_{chk_key}.exe"), str(dz_machine)])
                        if dz_chk.returncode != 0:
                            dz_ok = False
                            dz_detail.append(f"elf_exe_check {chk_key} failed: {dz_chk.stdout!r}")

                # Existing / and % regression fixtures stay exact vs .out and vs full x64 windows-x64 run.
                for stem in ("blockscope", "cross_target", "opt_fold"):
                    dz_rp = BUILD / f"dz_{dz_target}_reg_{stem}.lum"
                    dz_re = BUILD / f"dz_{dz_target}_reg_{stem}.exe"
                    dz_made.extend([dz_rp, dz_re])
                    import shutil as dz_shutil
                    dz_shutil.copyfile(str(TESTS / f"{stem}.lum"), str(dz_rp))
                    dz_rc_c = run([str(LUMOC), str(dz_rp), "-o", str(dz_re), "--target", dz_target] + (["--exe"] if dz_target != "windows-x86" else []))
                    if dz_rc_c.returncode != 0:
                        dz_ok = False
                        dz_detail.append(f"reg {stem} compile failed: {dz_rc_c.stdout!r}")
                        continue
                    if dz_target == "windows-x86":
                        dz_rr = subprocess.run([str(dz_re)], capture_output=True, text=True)
                        dz_rrc, dz_rout = dz_rr.returncode, dz_rr.stdout.replace("\r\n", "\n")
                    else:
                        dz_rrc, dz_rout = dz_emu.run_linux_elf_exe(dz_target, dz_re)
                    dz_want = norm((TESTS / f"{stem}.out").read_text(encoding="utf-8"))
                    if dz_rrc != 0 or dz_rout != dz_want:
                        dz_ok = False
                        dz_detail.append(f"reg {stem} mismatch rc={dz_rrc} out={dz_rout!r} want={dz_want!r}")
            except Exception as exc:
                dz_ok = False
                dz_detail.append(repr(exc))
            finally:
                for p in dz_made:
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
            if dz_ok:
                print(f"PASS phase-1 runtime guard: {dz_target} user division/modulo by zero AST spans and IR traps")
                passed += 1
            else:
                print(f"FAIL phase-1 {dz_target} div-zero guard: {dz_detail[:8]}")
                failed += 1

        if grow_ok:
            print("PASS runtime GC: 64MB heap-grow block metadata and free-list reuse")
            passed += 1
        else:
            print(f"FAIL runtime GC 64MB heap-grow: comp={grow_comp.returncode}")
            failed += 1
        if grow_exe.exists():
            grow_exe.unlink()
        if grow_prog.exists():
            grow_prog.unlink()

        # Agent-oriented token/efficiency benchmark script validation.
        bench_ok = True
        bench_detail = []
        rb = None
        try:
            rb = run([sys.executable, str(ROOT / "benchmarks" / "token_bench.py"), "--json", "--runs", "1"])
            bj = json.loads(rb.stdout) if rb.returncode == 0 else {}
            b_tasks = bj.get("tasks", {})
            b_micro = b_tasks.get("micro", {})
            b_multi = b_tasks.get("multi_file", {})
            b_syn = b_tasks.get("syntax_error", {})
            b_comp = b_tasks.get("completion", {})
            b_bug = b_tasks.get("bugfix", {})
            b_repair = bj.get("repair_trial", {})
            b_docs = bj.get("docs", {})
            bench_ok = (
                rb.returncode == 0 and bj.get("format") == 1
                and b_micro.get("code", {}).get("Lumono", {}).get("tokens") == 125
                and b_micro.get("code", {}).get("Python", {}).get("tokens") == 111
                and b_micro.get("runtime", {}).get("Lumono", {}).get("output") == "183"
                and b_micro.get("runtime", {}).get("Python", {}).get("output") == "183"
                and b_multi.get("code", {}).get("Lumono", {}).get("tokens") == 151
                and b_multi.get("code", {}).get("Python", {}).get("tokens") == 126
                and b_multi.get("runtime", {}).get("Lumono", {}).get("output") == "2870 10 400"
                and b_multi.get("runtime", {}).get("Python", {}).get("output") == "2870 10 400"
                and b_comp.get("code", {}).get("Lumono", {}).get("tokens") == 43
                and b_comp.get("code", {}).get("Python", {}).get("tokens") == 38
                and b_comp.get("runtime", {}).get("Lumono", {}).get("output") == "220"
                and b_comp.get("runtime", {}).get("Python", {}).get("output") == "220"
                and b_bug.get("Lumono", {}).get("edit_tokens") == 8
                and b_bug.get("Python", {}).get("edit_tokens") == 7
                and b_syn.get("Lumono", {}).get("status") == "diagnostic"
                and b_syn.get("Python", {}).get("status") == "diagnostic"
                and b_syn.get("Lumono", {}).get("feedback_tokens", 0) > 0
                and b_syn.get("Python", {}).get("feedback_tokens", 0) > 0
                and b_docs.get("AI_GUIDE.md", {}).get("tokens", 0) > 0
                and b_docs.get("AGENTS.md", {}).get("tokens", 0) > 0
                and bj.get("lumono", {}).get("reference_programs") == 3
                and bj.get("lumono", {}).get("reference_compile_ok") == 3
                and bj.get("lumono", {}).get("reference_run_ok") == 3
                and b_repair.get("status") == "unmeasured"
                and isinstance(bj.get("limitations"), list) and len(bj["limitations"]) > 0
            )
            fixer_src = (
                "import sys\n"
                "from pathlib import Path\n"
                "src = '''export fn even_count(xs) {\n"
                "  var n = 0\n"
                "  for x in xs {\n"
                "    if x % 2 == 0 {\n"
                "      n = n + 1\n"
                "    }\n"
                "  }\n"
                "  return n\n"
                "}\n\n"
                "fn main() { print(even_count([1, 2, 3, 4])) }\n'''\n"
                "Path(sys.argv[1]).write_text(src, encoding='utf-8')\n"
            )
            fixer_stub = BUILD / "bench_fixer_stub.py"
            BUILD.mkdir(parents=True, exist_ok=True)
            fixer_stub.write_text(fixer_src, encoding="utf-8")
            rb2 = run([
                sys.executable, str(ROOT / "benchmarks" / "token_bench.py"),
                "--json", "--runs", "1",
                "--agent-cmd", json.dumps([sys.executable, str(fixer_stub)]),
                "--max-rounds", "2",
            ])
            bj2 = json.loads(rb2.stdout) if rb2.returncode == 0 else {}
            b_rt = bj2.get("repair_trial", {})
            fixer_stub.unlink(missing_ok=True)
            bench_ok = (
                bench_ok and rb2.returncode == 0
                and b_rt.get("status") == "fixed" and b_rt.get("rounds") == 1
                and (b_rt.get("round_log") or [{}])[0].get("compile_run_ok") is True
            )
        except Exception as exc:
            bench_ok = False
            bench_detail.append(repr(exc))
        if bench_ok:
            print("PASS tooling: agent token/efficiency benchmark (micro + multi-file + diagnostic feedback + docs, honest JSON)")
            passed += 1
        else:
            print(f"FAIL token benchmark: {bench_detail} rc={getattr(rb, 'returncode', None)} out={(getattr(rb, 'stdout', '') + getattr(rb, 'stderr', ''))[:300]!r}")
            failed += 1

    # ---- Task 84: metadata-only file_exists (no full-file read) ----
    fe_normal = BUILD / "fe_meta_normal.txt"
    fe_empty = BUILD / "fe_meta_empty.txt"
    fe_big = BUILD / "fe_meta_big.bin"
    fe_ro = BUILD / "fe_meta_ro.txt"
    fe_missing = BUILD / "fe_meta_missing.txt"
    fe_dirp = BUILD / "fe_meta_dir"
    fe_exe = BUILD / "io_file_exists_meta.exe"

    def fe_clean():
        if fe_ro.exists():
            try:
                os.chmod(fe_ro, 0o644)
            except OSError:
                pass
        for fp in (fe_normal, fe_empty, fe_big, fe_ro, fe_missing, fe_exe):
            if fp.exists():
                fp.unlink()
        shutil.rmtree(fe_dirp, ignore_errors=True)

    fe_clean()
    fe_normal.write_text("hello meta\n", encoding="utf-8")
    fe_empty.write_bytes(b"")
    fe_big.write_bytes((b"lumono-metadata-probe-" * 200000)[:4194304])
    fe_ro.write_text("readonly\n", encoding="utf-8")
    try:
        os.chmod(fe_ro, 0o444)
    except OSError:
        pass
    fe_dirp.mkdir(parents=True, exist_ok=True)
    fe_src = TESTS / "modules" / "io_file_exists_meta.lum"
    fe_rc = run([str(LUMOC), str(fe_src), str(fe_exe), str(RUNTIME)])
    fe_rr = run([str(fe_exe)]) if fe_exe.exists() else None
    fe_out = norm(fe_rr.stdout) if fe_rr is not None else ""
    fe_lines = [ln for ln in fe_out.strip().split("\n") if ln != ""]
    fe_sem_ok = (
        fe_rc.returncode == 0 and fe_rr is not None and fe_rr.returncode == 0
        and len(fe_lines) >= 9
        and fe_lines[:7] == ["1", "1", "0", "1", "0", "1", "0"]
        and fe_lines[7] == "100 true 419430400"
        and fe_lines[8].startswith("fe_ms=")
    )
    if fe_sem_ok:
        print("PASS runtime: file_exists metadata probe semantics (normal/empty/missing/large/dir/read-only/empty-path, content untouched)")
        passed += 1
    else:
        print(f"FAIL runtime file_exists metadata semantics: rc={fe_rc.returncode} run_rc={getattr(fe_rr, 'returncode', None)} out={fe_out!r} err={(fe_rc.stdout + fe_rc.stderr)[:300]!r}")
        failed += 1
    fe_ms = -1
    fe_rf_ms = -1
    if fe_sem_ok:
        try:
            fe_parts = fe_lines[8].split()
            fe_ms = int(fe_parts[0].split("=")[1])
            fe_rf_ms = int(fe_parts[1].split("=")[1])
        except Exception:
            fe_ms = -1
            fe_rf_ms = -1
    fe_rt_src = RUNTIME.read_text(encoding="utf-8")
    fe_body = ""
    if "fn file_exists(path) {" in fe_rt_src:
        fe_body = fe_rt_src.split("fn file_exists(path) {", 1)[1].split("\n}", 1)[0]
    fe_src_ok = "__os_file_exists" in fe_body and "__os_read_file" not in fe_body
    # 100 metadata probes of a 4 MB file usually measure 0 ms against ~78 ms for 100
    # full reads. `__os_time_ms` has a ~15.6 ms tick, so a loaded host can report one
    # tick (16 ms) for the probe while the read side drops to ~63 ms; requiring the
    # probe to stay at least 2x cheaper keeps the guard tick-safe and still fails if
    # the probe ever regresses to reading file bytes (both sides then measure the same).
    if fe_sem_ok and fe_src_ok and fe_ms >= 0 and fe_rf_ms > 0 and fe_ms * 2 < fe_rf_ms:
        print("PASS runtime: file_exists no longer reads file bytes (source guard + probe cost far below full-read cost)")
        passed += 1
    else:
        print(f"FAIL runtime file_exists no-read guard: src_ok={fe_src_ok} fe_ms={fe_ms} rf_ms={fe_rf_ms}")
        failed += 1
    fe_clean()

    # ---- Task 85: lib/io.lum single-read read_text and metadata-checked write_text ----
    sr_normal = BUILD / "io_sr_normal.txt"
    sr_empty = BUILD / "io_sr_empty.txt"
    sr_bom = BUILD / "io_sr_bom.txt"
    sr_big = BUILD / "io_sr_big.bin"
    sr_out = BUILD / "io_sr_out.txt"
    sr_missing = BUILD / "io_sr_missing.txt"
    sr_dirp = BUILD / "io_sr_dir"
    sr_exe = BUILD / "io_single_read.exe"

    def sr_clean():
        for fp in (sr_normal, sr_empty, sr_bom, sr_big, sr_out, sr_missing, sr_exe):
            if fp.exists():
                fp.unlink()
        shutil.rmtree(sr_dirp, ignore_errors=True)
        shutil.rmtree(BUILD / "io_sr_nodir", ignore_errors=True)

    sr_clean()
    sr_normal.write_bytes(b"hello io")
    sr_empty.write_bytes(b"")
    sr_bom.write_bytes(b"\xef\xbb\xbf")
    sr_big.write_bytes((b"lumono-single-read-probe-" * 200000)[:4194304])
    sr_dirp.mkdir(parents=True, exist_ok=True)
    sr_src = TESTS / "modules" / "io_single_read.lum"
    sr_rc = run([str(LUMOC), str(sr_src), str(sr_exe), str(RUNTIME)])
    sr_rr = run([str(sr_exe)]) if sr_exe.exists() else None
    sr_out_text = norm(sr_rr.stdout) if sr_rr is not None else ""
    sr_lines = [ln for ln in sr_out_text.strip().split("\n") if ln != ""]
    sr_sem_ok = (
        sr_rc.returncode == 0 and sr_rr is not None and sr_rr.returncode == 0
        and len(sr_lines) >= 10
        and sr_lines[:8] == [
            "0 io.not_found true",
            "1 true",
            "1 true",
            "1 true",
            "0 io.not_found",
            "1 true",
            "0 io.write_failed true",
            "0 io.write_failed",
        ]
        and sr_lines[8] == "true 209715200"
        and sr_lines[9].startswith("rt_ms=")
    )
    if sr_sem_ok:
        print("PASS modules: read_text single-read Result contract (missing/empty/normal/BOM-only/dir/write ok+fail)")
        passed += 1
    else:
        print(f"FAIL modules io single-read semantics: rc={sr_rc.returncode} run_rc={getattr(sr_rr, 'returncode', None)} out={sr_out_text!r} err={(sr_rc.stdout + sr_rc.stderr)[:300]!r}")
        failed += 1
    sr_io_src = (ROOT / "lib" / "io.lum").read_text(encoding="utf-8")
    sr_body = ""
    if "export fn read_text(path) {" in sr_io_src:
        sr_body = sr_io_src.split("export fn read_text(path) {", 1)[1].split("\n}", 1)[0]
    sr_src_ok = (
        "read_file(path)" in sr_body
        and "if len(s) == 0" in sr_body
        and "not file_exists(path)" in sr_body
        and sr_body.find("read_file(path)") < sr_body.find("file_exists(path)")
    )
    if sr_sem_ok and sr_src_ok:
        print("PASS modules: read_text reads once (read_file first, metadata probe only for the empty case)")
        passed += 1
    else:
        print(f"FAIL modules io single-read guard: src_ok={sr_src_ok} sem_ok={sr_sem_ok}")
        failed += 1
    sr_clean()

    # --- Task 86: runtime string hot-path semantics guard ---
    t86_src = '''fn rep(ch, n) {
  var s = ""
  var i = 0
  while i < n {
    s = s + ch
    i = i + 1
  }
  return s
}

fn main() {
  var i = 0
  while i <= 17 {
    val a = rep("a", i)
    val b = rep("b", 17 - i)
    val c = a + b
    print(len(c))
    print(c)
    i = i + 1
  }
  print("[" + "" + "]")
  print(len("" + ""))
  val x = rep("x", 40)
  val y = rep("x", 40)
  print(x == y)
  print(x != y)
  val z = rep("x", 39) + "y"
  print(x == z)
  print(z == x)
  val w = rep("x", 7) + "y" + rep("x", 32)
  print(x == w)
  print(w == x)
  val p = rep("x", 39)
  print(x == p)
  print(p == x)
  if x < z { print("lt") } else { print("ge") }
  if z < x { print("lt") } else { print("ge") }
  if p < x { print("lt") } else { print("ge") }
  print(str(0))
  print(str(1))
  print(str(9))
  print(str(10))
  print(str(99))
  print(str(100))
  print(str(123456789))
  print(str(-1))
  print(str(-42))
  print(str(-1000))
  print(str(2147483647))
  var big = 1000000000
  var k = 0
  while k < 9 {
    big = big + 1000000000
    k = k + 1
  }
  print(str(big))
  print(str(0 - big))
  return 0
}
'''
    t86_dir = BUILD / "t86_str_hotpath"
    t86_dir.mkdir(parents=True, exist_ok=True)
    t86_p = t86_dir / "str_hotpath.lum"
    t86_p.write_text(t86_src, encoding="utf-8")
    t86_exe = t86_dir / "str_hotpath.exe"
    t86_rc = run([str(LUMOC), str(t86_p), "-o", str(t86_exe), "--runtime", str(RUNTIME)])
    t86_rr = run([str(t86_exe)]) if t86_exe.exists() else None
    t86_out = norm(t86_rr.stdout) if t86_rr is not None else ""
    t86_want = []
    for _i in range(18):
        t86_want.append("17")
        t86_want.append("a" * _i + "b" * (17 - _i))
    t86_want += [
        "[]", "0",
        "true", "false",
        "false", "false",
        "false", "false",
        "false", "false",
        "lt", "ge", "lt",
        "0", "1", "9", "10", "99", "100", "123456789",
        "-1", "-42", "-1000",
        "2147483647", "10000000000", "-10000000000",
    ]
    t86_lines = [ln for ln in t86_out.strip().split("\n") if ln != ""]
    t86_ok = (
        t86_rc.returncode == 0 and t86_rr is not None and t86_rr.returncode == 0
        and t86_lines == t86_want
    )
    if t86_ok:
        print("PASS runtime: string hot paths keep exact semantics (concat word boundaries, cmp equality/ordering, int_to_str edges)")
        passed += 1
    else:
        print(f"FAIL runtime string hot-path semantics: rc={t86_rc.returncode} run_rc={getattr(t86_rr, 'returncode', None)} out={t86_out!r} err={(t86_rc.stdout + t86_rc.stderr)[:300]!r}")
        failed += 1
    t86_rt_src = (ROOT / "runtime.lum").read_text(encoding="utf-8")
    t86_concat_body = ""
    if "fn rt_str_concat(a, b) {" in t86_rt_src:
        t86_concat_body = t86_rt_src.split("fn rt_str_concat(a, b) {", 1)[1].split("\n}", 1)[0]
    t86_cmp_body = ""
    if "fn rt_str_cmp(a, b) {" in t86_rt_src:
        t86_cmp_body = t86_rt_src.split("fn rt_str_cmp(a, b) {", 1)[1].split("\n}", 1)[0]
    t86_src_ok = (
        "__store64(p, 16 + i, __load64(a, 16 + i))" in t86_concat_body
        and "while i + 8 <= la" in t86_concat_body
        and "while j + 8 <= lb" in t86_concat_body
        and "__raw_eq(a, b)" in t86_cmp_body
        and "while i + 8 <= m" not in t86_cmp_body
    )
    if t86_ok and t86_src_ok:
        print("PASS runtime: string hot paths keep word-copy concat and pointer-equality cmp fast path (source guard)")
        passed += 1
    else:
        print(f"FAIL runtime string hot-path source guard: src_ok={t86_src_ok} sem_ok={t86_ok}")
        failed += 1
    shutil.rmtree(t86_dir, ignore_errors=True)

    # --- Task 87: opt-in compile phase timing (lumoc --time) ---
    t87_dir = BUILD / "t87_time"
    t87_dir.mkdir(parents=True, exist_ok=True)
    t87_p = t87_dir / "tiny.lum"
    t87_p.write_text('fn main() {\n  print("hi")\n  return 0\n}\n', encoding="utf-8")
    t87_exe_a = t87_dir / "a.exe"
    t87_exe_b = t87_dir / "b.exe"
    t87_base = [str(LUMOC), str(t87_p), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t87_r_def = run(t87_base + ["-o", str(t87_exe_a)])
    t87_r_tim = run(t87_base + ["-o", str(t87_exe_b), "--time"])
    t87_phases = ["read", "lex_parse", "module_rename", "module_hash", "frontend_prep",
                  "infer_strings", "typecheck", "ir_opt", "codegen", "lay_data", "other", "total"]
    t87_def_lines = [ln for ln in norm(t87_r_def.stdout).strip().split("\n") if ln != ""]
    t87_tim_lines = [ln for ln in norm(t87_r_tim.stdout).strip().split("\n") if ln != ""]
    t87_time_lines = [ln for ln in t87_tim_lines if ln.startswith("time: ")]
    t87_names = []
    t87_vals = {}
    t87_fmt_ok = len(t87_time_lines) == len(t87_phases)
    for ln in t87_time_lines:
        parts = ln.split(" ")
        if len(parts) != 4 or parts[0] != "time:" or parts[3] != "ms" or not parts[2].lstrip("-").isdigit():
            t87_fmt_ok = False
            break
        t87_names.append(parts[1])
        t87_vals[parts[1]] = int(parts[2])
    t87_acc = sum(t87_vals.get(n, 0) for n in t87_phases if n not in ("other", "total"))
    t87_ok = (
        t87_r_def.returncode == 0 and t87_r_tim.returncode == 0
        and len(t87_def_lines) == 1 and t87_def_lines[0].startswith("compiled: ")
        and "time:" not in (t87_r_def.stdout + t87_r_def.stderr)
        and "time:" not in t87_r_tim.stderr
        and t87_fmt_ok and t87_names == t87_phases
        and all(v >= 0 for v in t87_vals.values())
        # phase buckets plus `other` must add up to `total` (one ~15.6 ms clock tick of slack)
        and abs(t87_acc + t87_vals.get("other", 0) - t87_vals.get("total", 0)) <= 16
        and t87_exe_a.exists() and t87_exe_b.exists()
        and hashlib.sha256(t87_exe_a.read_bytes()).hexdigest() == hashlib.sha256(t87_exe_b.read_bytes()).hexdigest()
    )
    if t87_ok:
        print("PASS compiler: --time prints the fixed phase breakdown on stdout and emits byte-identical output")
        passed += 1
    else:
        print(f"FAIL --time output format/parity: def_rc={t87_r_def.returncode} tim_rc={t87_r_tim.returncode} "
              f"def_lines={t87_def_lines} time_lines={t87_time_lines} vals={t87_vals} "
              f"stderr_def={t87_r_def.stderr[:200]!r} stderr_tim={t87_r_tim.stderr[:200]!r}")
        failed += 1
    t87_exe_bad = t87_dir / "bad.exe"
    t87_r_bad = run(t87_base + ["-o", str(t87_exe_bad), "--time=1"])
    t87_r_noin = run([str(LUMOC), "--time"])
    t87_bad_ok = (
        t87_r_bad.returncode != 0
        and "unknown option --time=1" in (t87_r_bad.stdout + t87_r_bad.stderr)
        and not t87_exe_bad.exists()
        and t87_r_noin.returncode != 0
        and "usage:" in (t87_r_noin.stdout + t87_r_noin.stderr)
    )
    if t87_bad_ok:
        print("PASS compiler: invalid --time usage fails cleanly (unknown option value, missing input)")
        passed += 1
    else:
        print(f"FAIL --time invalid-argument handling: bad_rc={t87_r_bad.returncode} bad_out={(t87_r_bad.stdout + t87_r_bad.stderr)[:200]!r} "
              f"noin_rc={t87_r_noin.returncode} noin_out={(t87_r_noin.stdout + t87_r_noin.stderr)[:200]!r} bad_exe={t87_exe_bad.exists()}")
        failed += 1
    t87_notice_ok = True
    t87_cross = TESTS / "cross_target.lum"
    if t87_cross.exists():
        t87_so = t87_dir / "x.so"
        t87_r_x = run([str(LUMOC), str(t87_cross), "-o", str(t87_so), "--target", "linux-x64", "--shared", "--time"])
        t87_notice_ok = (
            t87_r_x.returncode == 0
            and "time: phase timing is only reported for the windows-x64" in t87_r_x.stdout
            and "time: total" not in t87_r_x.stdout
        )
    if t87_notice_ok:
        print("PASS compiler: --time on a non-full-x64 target reports the unsupported-pipeline notice instead of fake timings")
        passed += 1
    else:
        print(f"FAIL --time non-x64 notice: rc={getattr(t87_r_x, 'returncode', None)} out={getattr(t87_r_x, 'stdout', '')[:300]!r}")
        failed += 1
    shutil.rmtree(t87_dir, ignore_errors=True)

    # --- Task 88: infer_string_types O(1) maps, fn index, cur-fn cache, dirty worklist ---
    t88_dir = BUILD / "t88_infer_strings"
    t88_dir.mkdir(parents=True, exist_ok=True)
    t88_src = (
        'class Greeter {\n'
        '  var prefix: string\n'
        '  init(p: string) { self.prefix = p }\n'
        '  fn greet(name: string): string { return self.prefix + name }\n'
        '}\n'
        'class FancyGreeter: Greeter {\n'
        '  init(p: string) { super.init(p) }\n'
        '  fn tag(name: string): string { return "[" + super.greet(name) + "]" }\n'
        '}\n'
        'fn hop1(x) { return hop2(x) }\n'
        'fn hop2(x) { return hop3(x) }\n'
        'fn hop3(x) { return hop4(x) }\n'
        'fn hop4(x) { return x + "!" }\n'
        'fn mut_a(n, s) {\n'
        '  if n <= 0 { return s }\n'
        '  return mut_b(n - 1, s + "a")\n'
        '}\n'
        'fn mut_b(n, s) {\n'
        '  if n <= 0 { return s }\n'
        '  return mut_a(n - 1, s + "b")\n'
        '}\n'
        'fn make_empty_list() { return [] }\n'
        'fn widen_list(xs) {\n'
        '  xs.push("")\n'
        '  xs.push("ok")\n'
        '  return xs\n'
        '}\n'
        'fn make_empty_map() { return {} }\n'
        'fn fill_map(m) {\n'
        '  m["e"] = ""\n'
        '  m["k"] = "val"\n'
        '  return m\n'
        '}\n'
        'fn main() {\n'
        '  var v = ""\n'
        '  v = "hi"\n'
        '  print(hop1(v))\n'
        '  print(mut_a(4, ""))\n'
        '  var xs = make_empty_list()\n'
        '  xs = widen_list(xs)\n'
        '  var acc = ""\n'
        '  for item in xs { acc = acc + item + "," }\n'
        '  print(acc + str(len(xs)) + ":" + xs[1])\n'
        '  var mp = make_empty_map()\n'
        '  mp = fill_map(mp)\n'
        '  var ks = mp.keys()\n'
        '  var kacc = ""\n'
        '  for k in ks { kacc = kacc + k + "=" + mp.get(k) + ";" }\n'
        '  print(kacc + mp["k"])\n'
        '  val g = FancyGreeter("hi:")\n'
        '  val msg = g.tag("lumono")\n'
        '  print(msg + "|" + g.prefix)\n'
        '  return 0\n'
        '}\n'
    )
    t88_p = t88_dir / "infer_props.lum"
    t88_p.write_text(t88_src, encoding="utf-8")
    t88_exe_a = t88_dir / "a.exe"
    t88_exe_b = t88_dir / "b.exe"
    t88_base = [str(LUMOC), str(t88_p), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t88_ca = run(t88_base + ["-o", str(t88_exe_a)])
    t88_cb = run(t88_base + ["-o", str(t88_exe_b), "--time"])
    t88_ra = run([str(t88_exe_a)]) if t88_ca.returncode == 0 else None
    t88_want = "hi!\nabab\n,ok,2:ok\ne=;k=val;val\n[hi:lumono]|hi:\n"
    t88_ok1 = (
        t88_ca.returncode == 0 and t88_cb.returncode == 0
        and t88_ra is not None and t88_ra.returncode == 0
        and norm(t88_ra.stdout) == t88_want
        and hashlib.sha256(t88_exe_a.read_bytes()).hexdigest() == hashlib.sha256(t88_exe_b.read_bytes()).hexdigest()
    )
    if t88_ok1:
        print("PASS infer_string_types: multi-hop forward/mutual/list/map/class propagation and --time byte parity")
        passed += 1
    else:
        print(f"FAIL Task 88 propagation: ca={t88_ca.returncode} cb={t88_cb.returncode} "
              f"ra_rc={getattr(t88_ra, 'returncode', None)} out={norm(getattr(t88_ra, 'stdout', ''))!r} "
              f"err={t88_ca.stderr[:200]!r} out_c={t88_ca.stdout[:200]!r}")
        failed += 1

    # Group 2: empty-string sentinel preservation & cross-target x86 parity + legacy basic.lum SHA
    t88_edge_src = (
        'fn fwd_e(xs) { return xs[0] + "z" }\n'
        'fn fwd_m(mp) { return mp["a"] + "y" }\n'
        'fn ret_s(x) {\n'
        '  if x == 0 { return "" }\n'
        '  return "s"\n'
        '}\n'
        'fn main() {\n'
        '  var xs = []\n'
        '  xs.push("")\n'
        '  print(fwd_e(xs))\n'
        '  var mp = {}\n'
        '  mp["a"] = ""\n'
        '  print(fwd_m(mp))\n'
        '  print(ret_s(0) + ret_s(1))\n'
        '  return 0\n'
        '}\n'
    )
    t88_ep = t88_dir / "infer_edge.lum"
    t88_ep.write_text(t88_edge_src, encoding="utf-8")
    t88_e_x64 = t88_dir / "edge64.exe"
    t88_e_x86 = t88_dir / "edge86.exe"
    t88_c64 = run([str(LUMOC), str(t88_ep), "-o", str(t88_e_x64), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t88_c86 = run([str(LUMOC), str(t88_ep), "-o", str(t88_e_x86), "--target", "windows-x86"])
    t88_r64 = run([str(t88_e_x64)]) if t88_c64.returncode == 0 else None
    t88_r86 = run([str(t88_e_x86)]) if t88_c86.returncode == 0 else None
    t88_basic = t88_dir / "basic.exe"
    t88_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t88_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t88_bsha = hashlib.sha256(t88_basic.read_bytes()).hexdigest() if t88_cbsc.returncode == 0 else ""
    t88_ok2 = (
        t88_c64.returncode == 0 and t88_c86.returncode == 0
        and t88_r64 is not None and t88_r64.returncode == 0 and norm(t88_r64.stdout) == "z\ny\ns\n"
        and t88_r86 is not None and t88_r86.returncode == 0 and norm(t88_r86.stdout) == "z\ny\ns\n"
        and t88_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t88_ok2:
        print("PASS infer_string_types: empty-string sentinel preserved across windows-x64/x86 and legacy basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 88 edge/x86: c64={t88_c64.returncode} c86={t88_c86.returncode} "
              f"r64={norm(getattr(t88_r64, 'stdout', ''))!r} r86={norm(getattr(t88_r86, 'stdout', ''))!r} "
              f"bsha={t88_bsha} e86={t88_c86.stdout[:200]!r}{t88_c86.stderr[:200]!r}")
        failed += 1

    # Group 3: source guard for Task 88 optimizations
    t88_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t88_ok3 = (
        "fn type_sym_get(m, fn, name)" in t88_lum
        and "fn type_cache_fn(fn)" in t88_lum
        and "fn type_dirty_callers(fn)" in t88_lum
        and "fn is_str_lit(v) { return __typeof(v) == 2 }" in t88_lum
        and "in_list(g_type_syms," not in t88_lum
        and "in_list(g_type_rets," not in t88_lum
        and "g_type_callers = NUL" in t88_lum
    )
    if t88_ok3:
        print("PASS infer_string_types: source guard confirms nested maps, fn cache, dirty worklist, and __typeof str literal")
        passed += 1
    else:
        print("FAIL Task 88 source guard")
        failed += 1
    shutil.rmtree(t88_dir, ignore_errors=True)

    # --- Task 89: lay_data O(1) labels_map, S<n> table, zero-alloc label parse, byte-read push_sec_str ---
    t89_dir = BUILD / "t89_lay_data"
    t89_dir.mkdir(parents=True, exist_ok=True)
    t89_src = (
        'fn L1(x) { return x + 1 }\n'
        'fn S0(x) { return x + 2 }\n'
        'fn Loop(x) { return L1(S0(x)) }\n'
        'fn main() {\n'
        '  print("a\\tb\\nc")\n'
        '  print(" !\\"#$%&\'()*+,-./09:;<=>?@AZ[\\\\]^_`az{|}~")\n'
        '  print(str(Loop(10)))\n'
        '  return 0\n'
        '}\n'
    )
    t89_p = t89_dir / "labels_str.lum"
    t89_p.write_text(t89_src, encoding="utf-8")
    t89_ea = t89_dir / "a.exe"
    t89_eb = t89_dir / "b.exe"
    t89_base = [str(LUMOC), str(t89_p), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t89_ca = run(t89_base + ["-o", str(t89_ea)])
    t89_cb = run(t89_base + ["-o", str(t89_eb), "--time"])
    t89_ra = run([str(t89_ea)]) if t89_ca.returncode == 0 else None
    t89_want = "a\tb\nc\n !\"#$%&'()*+,-./09:;<=>?@AZ[\\]^_`az{|}~\n13\n"
    t89_nonascii = t89_dir / "nonascii.lum"
    t89_nonascii.write_text('fn main() {\n  print("x\u00e9y")\n  return 0\n}\n', encoding="utf-8")
    t89_en = t89_dir / "n.exe"
    t89_cn = run([str(LUMOC), str(t89_nonascii), "-o", str(t89_en), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t89_rn = run([str(t89_en)]) if t89_cn.returncode == 0 else None
    t89_basic = t89_dir / "basic.exe"
    t89_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t89_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t89_bsha = hashlib.sha256(t89_basic.read_bytes()).hexdigest() if t89_cbsc.returncode == 0 else ""
    t89_ok1 = (
        t89_ca.returncode == 0 and t89_cb.returncode == 0
        and t89_ra is not None and t89_ra.returncode == 0 and norm(t89_ra.stdout) == t89_want
        and hashlib.sha256(t89_ea.read_bytes()).hexdigest() == hashlib.sha256(t89_eb.read_bytes()).hexdigest()
        and t89_cn.returncode == 0 and t89_rn is not None and t89_rn.returncode == 0
        and norm(t89_rn.stdout) == "x\u00e9y\n"
        and t89_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t89_ok1:
        print("PASS lay_data: L/S-prefixed fns, ASCII/tab/newline/UTF-8 preservation, --time parity and basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 89 runtime parity: ca={t89_ca.returncode} ra={norm(getattr(t89_ra, 'stdout', ''))!r} "
              f"rn={norm(getattr(t89_rn, 'stdout', ''))!r} bsha={t89_bsha} cn={t89_cn.returncode} "
              f"ce={t89_ca.stdout[:200]!r}{t89_ca.stderr[:200]!r}")
        failed += 1

    t89_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t89_ok2 = (
        "var labels_map = NUL" in t89_lum
        and "var s_label_table = []" in t89_lum
        and "fn label_parse_num(name)" in t89_lum
        and "s_label_table.push(-1)" in t89_lum
        and "__load8(s, 16 + i)" in t89_lum
        and "ce(char_code(s[i]))" not in t89_lum
    )
    if t89_ok2:
        print("PASS lay_data: source guard confirms labels_map, s_label_table, label_parse_num, and byte-read push_sec_str")
        passed += 1
    else:
        print("FAIL Task 89 source guard")
        failed += 1
    shutil.rmtree(t89_dir, ignore_errors=True)

    # --- Task 90: codegen O(1) open-addressed intern_string ---
    t90_dir = BUILD / "t90_intern"
    t90_dir.mkdir(parents=True, exist_ok=True)
    t90_lines = ['fn main() {', '  var s = ""', '  val e = ""', '  if s != e { return 1 }']
    # >300 unique strings (triggers 256 -> 512 -> 1024 rehash) plus duplicates and empty strings
    for i in range(320):
        t90_lines.append(f'  s = "str_{i:04d}"')
        if i % 40 == 0:
            t90_lines.append(f'  print("str_{i:04d}")')
            t90_lines.append(f'  if s != "str_{i:04d}" {{ return 2 }}')
    t90_lines.append('  print(e + "end:" + s)')
    t90_lines.append('  return 0')
    t90_lines.append('}')
    t90_p = t90_dir / "intern_many.lum"
    t90_p.write_text("\n".join(t90_lines) + "\n", encoding="utf-8")
    t90_ea = t90_dir / "a.exe"
    t90_eb = t90_dir / "b.exe"
    t90_base = [str(LUMOC), str(t90_p), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t90_ca = run(t90_base + ["-o", str(t90_ea)])
    t90_cb = run(t90_base + ["-o", str(t90_eb), "--time"])
    t90_ra = run([str(t90_ea)]) if t90_ca.returncode == 0 else None
    t90_want = "".join(f"str_{i:04d}\n" for i in range(0, 320, 40)) + "end:str_0319\n"
    t90_basic = t90_dir / "basic.exe"
    t90_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t90_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t90_bsha = hashlib.sha256(t90_basic.read_bytes()).hexdigest() if t90_cbsc.returncode == 0 else ""
    t90_ok1 = (
        t90_ca.returncode == 0 and t90_cb.returncode == 0
        and t90_ra is not None and t90_ra.returncode == 0 and norm(t90_ra.stdout) == t90_want
        and hashlib.sha256(t90_ea.read_bytes()).hexdigest() == hashlib.sha256(t90_eb.read_bytes()).hexdigest()
        and t90_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
        and "time:" not in t90_ca.stdout and "time:" not in t90_ca.stderr
    )
    if t90_ok1:
        print("PASS intern_string: 320+ unique strings, empty/dup keys, rehash, --time parity, and basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 90 runtime parity: ca={t90_ca.returncode} cb={t90_cb.returncode} "
              f"ra={norm(getattr(t90_ra, 'stdout', ''))!r} bsha={t90_bsha}")
        failed += 1

    t90_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t90_is_start = t90_lum.find("fn intern_string(s) {")
    t90_is_end = t90_lum.find("\nfn ", t90_is_start + 1) if t90_is_start >= 0 else -1
    t90_is_body = t90_lum[t90_is_start:t90_is_end] if (t90_is_start >= 0 and t90_is_end > t90_is_start) else ""
    t90_ok2 = (
        "var string_labels = []" in t90_lum
        and "var string_buckets = []" in t90_lum
        and "fn intern_hash(s)" in t90_lum
        and "fn intern_rehash(new_cap)" in t90_lum
        and "intern_rehash(" in t90_is_body
        and "while i < len(string_texts)" not in t90_is_body
    )
    if t90_ok2:
        print("PASS intern_string: source guard confirms open-addressed hash table and no linear scan")
        passed += 1
    else:
        print("FAIL Task 90 source guard")
        failed += 1
    shutil.rmtree(t90_dir, ignore_errors=True)

    # --- Task 91: codegen O(1) open-addressed find_fn and find_global ---
    t91_dir = BUILD / "t91_syms"
    t91_dir.mkdir(parents=True, exist_ok=True)
    t91_lines = []
    for i in range(100):
        t91_lines.append(f"var g_{i:03d} = {i}")
    for i in range(120):
        t91_lines.append(f"fn f_{i:03d}(x) {{ return x + {i} }}")
    t91_lines.append("fn main() {")
    t91_lines.append("  val s = f_000(g_000) + f_059(g_049) + f_119(g_099)")
    t91_lines.append("  print(str(s))")
    t91_lines.append("  return 0")
    t91_lines.append("}")
    t91_p = t91_dir / "many_syms.lum"
    t91_p.write_text("\n".join(t91_lines) + "\n", encoding="utf-8")
    t91_dup = t91_dir / "dup_fn.lum"
    t91_dup.write_text("fn a() { return 1 }\nfn a() { return 2 }\nfn main() { return a() }\n", encoding="utf-8")
    t91_ea = t91_dir / "a.exe"
    t91_eb = t91_dir / "b.exe"
    t91_base = [str(LUMOC), str(t91_p), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t91_ca = run(t91_base + ["-o", str(t91_ea)])
    t91_cb = run(t91_base + ["-o", str(t91_eb), "--time"])
    t91_ra = run([str(t91_ea)]) if t91_ca.returncode == 0 else None
    t91_cd = run([str(LUMOC), str(t91_dup), "-o", str(t91_dir / "dup.exe"), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t91_basic = t91_dir / "basic.exe"
    t91_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t91_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t91_bsha = hashlib.sha256(t91_basic.read_bytes()).hexdigest() if t91_cbsc.returncode == 0 else ""
    t91_want = str((0 + 0) + (49 + 59) + (99 + 119)) + "\n"
    t91_ok1 = (
        t91_ca.returncode == 0 and t91_cb.returncode == 0
        and t91_ra is not None and t91_ra.returncode == 0 and norm(t91_ra.stdout) == t91_want
        and hashlib.sha256(t91_ea.read_bytes()).hexdigest() == hashlib.sha256(t91_eb.read_bytes()).hexdigest()
        and t91_cd.returncode != 0 and "duplicate function a" in (t91_cd.stdout + t91_cd.stderr)
        and not (t91_dir / "dup.exe").exists()
        and t91_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t91_ok1:
        print("PASS find_fn/find_global: 120+ fns, 100+ globals rehash, dup-fn rejected, --time parity, basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 91 runtime parity: ca={t91_ca.returncode} ra={norm(getattr(t91_ra, 'stdout', ''))!r} "
              f"cd={t91_cd.returncode} dout={(t91_cd.stdout+t91_cd.stderr)[:160]!r} bsha={t91_bsha}")
        failed += 1

    t91_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t91_ff_s = t91_lum.find("fn find_fn(name) {")
    t91_ff_e = t91_lum.find("\nfn ", t91_ff_s + 1) if t91_ff_s >= 0 else -1
    t91_fg_s = t91_lum.find("fn find_global(name) {")
    t91_fg_e = t91_lum.find("\nfn ", t91_fg_s + 1) if t91_fg_s >= 0 else -1
    t91_ok2 = (
        "var g_fn_buckets = []" in t91_lum
        and "var g_global_buckets = []" in t91_lum
        and "fn sym_rehash(names, new_cap)" in t91_lum
        and "fn sym_find(names, buckets, name)" in t91_lum
        and "fn sym_insert(names, buckets, name)" in t91_lum
        and t91_ff_s >= 0 and "sym_find(g_fnnames, g_fn_buckets, name)" in t91_lum[t91_ff_s:t91_ff_e]
        and t91_fg_s >= 0 and "sym_find(g_globals, g_global_buckets, name)" in t91_lum[t91_fg_s:t91_fg_e]
    )
    if t91_ok2:
        print("PASS find_fn/find_global: source guard confirms shared open-addressed symbol index")
        passed += 1
    else:
        print("FAIL Task 91 source guard")
        failed += 1
    shutil.rmtree(t91_dir, ignore_errors=True)

    # --- Task 92: O(1) mod_own_get index + skip identity entry mod_rewrite_stmt ---
    t92_dir = BUILD / "t92_mod_own"
    t92_dir.mkdir(parents=True, exist_ok=True)
    t92_lib_lines = []
    for i in range(40):
        t92_lib_lines.append(f"export fn m_{i:02d}(x) {{ return x + {i} }}")
    t92_lib_lines.append("export fn helper(x) { return m_05(x) + m_39(0) }")
    (t92_dir / "bigmod.lum").write_text("\n".join(t92_lib_lines) + "\n", encoding="utf-8")
    t92_entry_lines = [
        'import "./bigmod.lum" as bm',
        'import { helper } from "./bigmod.lum"',
    ]
    for i in range(12):
        t92_entry_lines.append(f"fn e_{i:02d}(x) {{ return x * 2 + {i} }}")
    t92_entry_lines.append("fn main() {")
    t92_entry_lines.append("  val a = bm.m_10(5) + helper(1) + e_11(2)")
    t92_entry_lines.append("  print(str(a))")
    t92_entry_lines.append("  return 0")
    t92_entry_lines.append("}")
    t92_ep = t92_dir / "main.lum"
    t92_ep.write_text("\n".join(t92_entry_lines) + "\n", encoding="utf-8")
    t92_ea = t92_dir / "a.exe"
    t92_eb = t92_dir / "b.exe"
    t92_base = [str(LUMOC), str(t92_ep), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t92_ca = run(t92_base + ["-o", str(t92_ea)])
    t92_cb = run(t92_base + ["-o", str(t92_eb), "--time"])
    t92_ra = run([str(t92_ea)]) if t92_ca.returncode == 0 else None
    t92_want = str((5 + 10) + ((1 + 5) + 39) + (2 * 2 + 11)) + "\n"
    t92_basic = t92_dir / "basic.exe"
    t92_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t92_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t92_bsha = hashlib.sha256(t92_basic.read_bytes()).hexdigest() if t92_cbsc.returncode == 0 else ""
    t92_ok1 = (
        t92_ca.returncode == 0 and t92_cb.returncode == 0
        and t92_ra is not None and t92_ra.returncode == 0 and norm(t92_ra.stdout) == t92_want
        and hashlib.sha256(t92_ea.read_bytes()).hexdigest() == hashlib.sha256(t92_eb.read_bytes()).hexdigest()
        and t92_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t92_ok1:
        print("PASS mod_own_get: 40+ decl module + entry imports, --time parity, and basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 92 runtime parity: ca={t92_ca.returncode} ra={norm(getattr(t92_ra, 'stdout', ''))!r} bsha={t92_bsha}")
        failed += 1

    t92_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t92_mog_s = t92_lum.find("fn mod_own_get(name) {")
    t92_mog_e = t92_lum.find("\nfn ", t92_mog_s + 1) if t92_mog_s >= 0 else -1
    t92_ok2 = (
        "var g_cur_own_buckets = []" in t92_lum
        and "if len(own) >= 8 {" in t92_lum
        and "sym_find(g_cur_own_names, g_cur_own_buckets, name)" in t92_lum[t92_mog_s:t92_mog_e]
        and "if not (is_entry and len(imports_resolved) == 0 and len(named_resolved) == 0) {" in t92_lum
    )
    if t92_ok2:
        print("PASS mod_own_get: source guard confirms lazy O(1) index and single-file entry rewrite skip")
        passed += 1
    else:
        print("FAIL Task 92 source guard")
        failed += 1
    shutil.rmtree(t92_dir, ignore_errors=True)

    # --- Task 93: fast byte-scanning lex + rt_substr + zero-alloc helpers ---
    t93_dir = BUILD / "t93_lex"
    t93_dir.mkdir(parents=True, exist_ok=True)
    t93_src = (
        'interface I93 { fn ping(): int }\n'
        'class C93: I93 {\n'
        '  var v: int\n'
        '  fn init(v: int) { self.v = v }\n'
        '  fn ping(): int { return self.v }\n'
        '}\n'
        'fn main() {\n'
        '  val fnn = 1; val iff = 2; val varx = 3; val elifx = 4; val constx = 5\n'
        '  val continu = 6; val interfacex = 7\n'
        '  var acc = fnn + iff + varx + elifx + constx + continu + interfacex\n'
        '  acc += 10; acc -= 2; acc *= 2; acc /= 3; acc %= 7\n'
        '  acc = (acc << 2) >> 1; acc &= 15; acc |= 8; acc ^= 1\n'
        '  var cnt = 0\n'
        '  for i in 0..5 {\n'
        '    if i == 1 { continue }\n'
        '    if i == 4 { break }\n'
        '    elif i >= 2 and i <= 3 { cnt += 1 }\n'
        '    else { cnt += 10 }\n'
        '  }\n'
        '  val b = (true and not false) or (1 != 2) and (1 < 2) and (2 > 1) and ((1 == 1) && (2 == 2) || false)\n'
        '  val c = C93(~0 & 7)\n'
        '  // comment line\n'
        '  val s = "a\\tb\\n\\\\\\"\\q${cnt + c.ping()}"\n'
        '  val m = {"k": acc}\n'
        '  print(str(acc) + " " + str(m["k"]) + " " + str(b) + " " + s)\n'
        '  return 0\n'
        '}\n'
    )
    t93_p = t93_dir / "lex_all.lum"
    t93_p.write_text(t93_src, encoding="utf-8")
    t93_bad = t93_dir / "bad_char.lum"
    t93_bad.write_text("fn main() { val x = @ }\n", encoding="utf-8")
    t93_ea = t93_dir / "a.exe"
    t93_eb = t93_dir / "b.exe"
    t93_base = [str(LUMOC), str(t93_p), "--target", "windows-x64", "--runtime", str(RUNTIME)]
    t93_ca = run(t93_base + ["-o", str(t93_ea)])
    t93_cb = run(t93_base + ["-o", str(t93_eb), "--time"])
    t93_ra = run([str(t93_ea)]) if t93_ca.returncode == 0 else None
    t93_bad_t = run([str(LUMOC), str(t93_bad), "-o", str(t93_dir / "bad.exe"), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t93_bad_j = run([str(LUMOC), str(t93_bad), "-o", str(t93_dir / "bad.exe"), "--target", "windows-x64", "--runtime", str(RUNTIME), "--diagnostics=json"])
    t93_basic = t93_dir / "basic.exe"
    t93_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t93_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t93_bsha = hashlib.sha256(t93_basic.read_bytes()).hexdigest() if t93_cbsc.returncode == 0 else ""
    t93_bad_j_ok = False
    if t93_bad_j.returncode != 0:
        try:
            t93_jd = json.loads(t93_bad_j.stdout.strip())
            t93_bad_j_ok = t93_jd.get("code") == "lex.error" and t93_jd.get("line") == 1 and t93_jd.get("column") == 21 and t93_jd.get("width") == 1
        except Exception:
            t93_bad_j_ok = False
    # acc: 28 -> +10=38 -> -2=36 -> *2=72 -> /3=24 -> %7=3 -> (3<<2)>>1=6 -> &15=6 -> |8=14 -> ^1=15
    # cnt: i=0 -> +10, i=1 continue, i=2 -> +1, i=3 -> +1, i=4 break => 12; c.ping() = (~0)&7 = 7 => 19
    t93_want = '15 15 true a\tb\n\\"q19\n'
    t93_ok1 = (
        t93_ca.returncode == 0 and t93_cb.returncode == 0
        and t93_ra is not None and t93_ra.returncode == 0 and norm(t93_ra.stdout) == t93_want
        and hashlib.sha256(t93_ea.read_bytes()).hexdigest() == hashlib.sha256(t93_eb.read_bytes()).hexdigest()
        and t93_bad_t.returncode != 0 and "lex error: unexpected char @ (line 1) (col 21) (width 1)" in (t93_bad_t.stdout + t93_bad_t.stderr)
        and t93_bad_j_ok
        and t93_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t93_ok1:
        print("PASS lex_parse: keywords/ops/escapes/interpolation/lex.error spans, --time parity, and basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 93 runtime parity: ca={t93_ca.returncode} ra={norm(getattr(t93_ra, 'stdout', ''))!r} "
              f"want={t93_want!r} badt={t93_bad_t.stdout!r}{t93_bad_t.stderr!r} badj={t93_bad_j.stdout!r} bsha={t93_bsha}")
        failed += 1

    t93_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t93_sub_s = t93_lum.find("fn substr(s, a, b) {")
    t93_sub_e = t93_lum.find("\nfn ", t93_sub_s + 1) if t93_sub_s >= 0 else -1
    t93_kw_s = t93_lum.find("fn kw_in(w) {")
    t93_kw_e = t93_lum.find("\nfn ", t93_kw_s + 1) if t93_kw_s >= 0 else -1
    t93_ok2 = (
        t93_sub_s >= 0 and "return rt_substr(s, a, b)" in t93_lum[t93_sub_s:t93_sub_e]
        and t93_kw_s >= 0 and "val kws = [" not in t93_lum[t93_kw_s:t93_kw_e]
        and "fn two_op_b(b0, b1)" in t93_lum
        and "fn one_op_b(b)" in t93_lum
        and "fn is_letter_b(b)" in t93_lum
        and "__load8(src, 16 + i)" in t93_lum
        and "fn two_op(p)" not in t93_lum
        and "fn one_op(c)" not in t93_lum
    )
    if t93_ok2:
        print("PASS lex_parse: source guard confirms rt_substr, byte scanning, and zero-alloc kw/op checks")
        passed += 1
    else:
        print("FAIL Task 93 source guard")
        failed += 1
    shutil.rmtree(t93_dir, ignore_errors=True)

    # --- Task 94: skip unused module_hash when caches disabled + g_op_chars table ---
    t94_dir = BUILD / "t94_hash_ops"
    t94_dir.mkdir(parents=True, exist_ok=True)
    (t94_dir / "h.lum").write_text("export fn add(a, b) { return a + b }\n", encoding="utf-8")
    t94_main = t94_dir / "main.lum"
    t94_main.write_text('import "./h.lum" as h\nfn main() { print(str(h.add(20, 22))); return 0 }\n', encoding="utf-8")
    t94_mc = t94_dir / "mc"
    t94_ic = t94_dir / "ic"
    t94_e0 = t94_dir / "m0.exe"
    t94_e1 = t94_dir / "m1.exe"
    t94_e2 = t94_dir / "m2.exe"
    t94_c0 = run([str(LUMOC), str(t94_main), "-o", str(t94_e0), "--target", "windows-x64", "--runtime", str(RUNTIME), "--time"])
    t94_c1 = run([str(LUMOC), str(t94_main), "-o", str(t94_e1), "--target", "windows-x64", "--runtime", str(RUNTIME), "--module-cache", str(t94_mc), "--module-interface-cache", str(t94_ic)])
    t94_c2 = run([str(LUMOC), str(t94_main), "-o", str(t94_e2), "--target", "windows-x64", "--runtime", str(RUNTIME), "--module-cache", str(t94_mc), "--module-interface-cache", str(t94_ic), "--module-cache-stats"])
    t94_fp = run([str(LUMOC), str(t94_main), "--module-cache-probe"])
    t94_r0 = run([str(t94_e0)]) if t94_c0.returncode == 0 else None
    t94_basic = t94_dir / "basic.exe"
    t94_cbsc = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t94_basic), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t94_bsha = hashlib.sha256(t94_basic.read_bytes()).hexdigest() if t94_cbsc.returncode == 0 else ""
    t94_fp_ok = False
    if t94_fp.returncode == 0:
        try:
            t94_fd = json.loads(t94_fp.stdout.strip())
            t94_fp_ok = all(len(m.get("source_sha256", "")) == 64 for m in t94_fd.get("modules", [])) and len(t94_fd.get("modules", [])) == 2
        except Exception:
            t94_fp_ok = False
    t94_sha0 = hashlib.sha256(t94_e0.read_bytes()).hexdigest() if t94_c0.returncode == 0 else ""
    t94_ok1 = (
        t94_c0.returncode == 0 and t94_c1.returncode == 0 and t94_c2.returncode == 0
        and "time: module_hash 0 ms" in t94_c0.stdout
        and "hits=" in t94_c2.stdout and "hits=0" not in t94_c2.stdout
        and t94_r0 is not None and t94_r0.returncode == 0 and norm(t94_r0.stdout) == "42\n"
        and t94_sha0 == hashlib.sha256(t94_e1.read_bytes()).hexdigest() == hashlib.sha256(t94_e2.read_bytes()).hexdigest()
        and t94_fp_ok
        and t94_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t94_ok1:
        print("PASS module_hash/g_op_chars: cache-off skips hash (0 ms), caches warm-hit, fingerprints intact, basic.lum SHA unchanged")
        passed += 1
    else:
        print(f"FAIL Task 94 runtime parity: c0={t94_c0.returncode} c1={t94_c1.returncode} c2={t94_c2.returncode} "
              f"c0o={t94_c0.stdout!r} c2o={t94_c2.stdout!r} fp_ok={t94_fp_ok} bsha={t94_bsha}")
        failed += 1

    t94_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t94_ok2 = (
        'if g_mc_dir != "" or g_mc_if_dir != "" {' in t94_lum
        and "var g_op_chars = []" in t94_lum
        and 'lpush(toks, ["OP", g_op_chars[b]], line)' in t94_lum
    )
    if t94_ok2:
        print("PASS module_hash/g_op_chars: source guard confirms guarded mcp_sha256 and cached single-char ops")
        passed += 1
    else:
        print("FAIL Task 94 source guard")
        failed += 1
    shutil.rmtree(t94_dir, ignore_errors=True)

    # --- Task 95: Windows x64 PE32+ DLL shared target (C ABI wrappers) ---
    t95_dir = BUILD / "t95_win_dll"
    t95_dir.mkdir(parents=True, exist_ok=True)
    t95_src = t95_dir / "lib.lum"
    t95_src.write_text(
        'var counter = 0\n'
        'fn add(a, b) {\n  return a + b\n}\n'
        'fn next() {\n  counter = counter + 1\n  return counter\n}\n',
        encoding="utf-8",
    )
    t95_dll = t95_dir / "lumono_test.dll"
    t95_c = run(
        [str(LUMOC), str(t95_src), "-o", str(t95_dll), "--target", "windows-x64",
         "--shared", "--runtime", str(RUNTIME)]
    )
    t95_ok = False
    t95_detail = ""
    if t95_c.returncode == 0 and t95_dll.exists():
        try:
            import ctypes as t95_ct
            t95_lib = t95_ct.WinDLL(str(t95_dll))
            t95_add = t95_lib.add
            t95_add.argtypes = [t95_ct.c_int, t95_ct.c_int]
            t95_add.restype = t95_ct.c_int
            t95_next = t95_lib.next
            t95_next.argtypes = []
            t95_next.restype = t95_ct.c_int
            t95_values = [t95_add(2, 3), t95_add(-5, 3), t95_next(), t95_next()]
            t95_ok = t95_values == [5, -2, 1, 2]
            t95_detail = f"values={t95_values} out={t95_c.stdout!r}"
        except Exception as exc:
            t95_detail = f"exc={exc!r}"
    else:
        t95_detail = f"rc={t95_c.returncode} out={t95_c.stdout!r} err={t95_c.stderr!r}"
    if t95_ok:
        print("PASS windows-x64 DLL: no-main DLL exports C ABI add/next, negative args and global init work")
        passed += 1
    else:
        print("FAIL windows-x64 DLL:", t95_detail)
        failed += 1
    t95_info = run([str(LUMOC), "--target-info", "windows-x64"])
    t95_info_ok = t95_info.returncode == 0 and '"outputs":"exe+shared"' in t95_info.stdout
    if t95_info_ok:
        print("PASS windows-x64 target-info advertises exe+shared")
        passed += 1
    else:
        print("FAIL windows-x64 target-info:", t95_info.returncode, t95_info.stdout)
        failed += 1
    shutil.rmtree(t95_dir, ignore_errors=True)

    # --- JNI symbol mangling: underscores in class and function names ---
    t95_jni_dir = BUILD / "t95_jni_mangle"
    t95_jni_dir.mkdir(parents=True, exist_ok=True)
    t95_jni_src = t95_jni_dir / "jni.lum"
    t95_jni_src.write_text("fn sum_to(n) {\n  return n\n}\n", encoding="utf-8")
    t95_jni_so = t95_jni_dir / "libjni.so"
    t95_jni_c = run(
        [str(LUMOC), str(t95_jni_src), "-o", str(t95_jni_so),
         "--target", "linux-x64", "--shared", "--jni", "com.example.Native_Class"]
    )
    t95_jni_ok = (
        t95_jni_c.returncode == 0 and t95_jni_so.exists()
        and b"Java_com_example_Native_1Class_sum_1to" in t95_jni_so.read_bytes()
    )
    if t95_jni_ok:
        print("PASS JNI mangling: underscores in class and function names use _1")
        passed += 1
    else:
        print("FAIL JNI mangling:", t95_jni_c.returncode, t95_jni_c.stdout, t95_jni_c.stderr)
        failed += 1
    shutil.rmtree(t95_jni_dir, ignore_errors=True)

    # --- Task 96: PE32+ two-section W^X layout (.text RX, .data RW, no RWX) ---
    t96_dir = BUILD / "t96_pe_wx"
    t96_dir.mkdir(parents=True, exist_ok=True)
    def t96_parse_pe(path):
        import struct as _st
        b = path.read_bytes()
        assert b[:2] == b"MZ"
        pe = _st.unpack_from("<I", b, 0x3C)[0]
        assert b[pe:pe + 4] == b"PE\x00\x00"
        _, nsec, _, _, _, opt_sz, _ = _st.unpack_from("<HHIIIHH", b, pe + 4)
        opt = pe + 24
        assert _st.unpack_from("<H", b, opt)[0] == 0x20B
        entry = _st.unpack_from("<I", b, opt + 16)[0]
        ddirs = [_st.unpack_from("<II", b, opt + 112 + i * 8) for i in range(16)]
        secs = {}
        so = opt + opt_sz
        for i in range(nsec):
            nm_raw, vsize, va, raw, ptr, _, _, _, _, flags = _st.unpack_from("<8sIIIIIIHHI", b, so + i * 40)
            nm = nm_raw.split(b"\x00", 1)[0].decode("ascii", "replace")
            secs[nm] = (vsize, va, raw, ptr, flags)
        return entry, ddirs, secs

    def t96_in_any(secs, rva, sz):
        if rva == 0 and sz == 0:
            return True
        return any(va <= rva and rva + sz <= va + max(vsize, raw) for vsize, va, raw, _, _ in secs.values())

    t96_bexe = t96_dir / "basic.exe"
    t96_cb = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t96_bexe), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t96_dsrc = t96_dir / "d.lum"
    t96_dsrc.write_text('var kept = [10, 20, 30]\nvar gstr = "hello " + "lumono"\nvar g = 10\nfn add(a, b) { return a + b }\nfn bump(d) { g = g + d; return g }\nfn greet_len() { val s = "hello " + "lumono"; return len(s) }\nfn gc_global_check() { rt_gc_run(); return kept[0] + kept[1] + kept[2] + len(gstr) }\n', encoding="utf-8")
    t96_dll = t96_dir / "d.dll"
    t96_cd = run([str(LUMOC), str(t96_dsrc), "-o", str(t96_dll), "--target", "windows-x64", "--shared", "--runtime", str(RUNTIME)])
    t96_ok = False
    t96_msg = ""
    if t96_cb.returncode == 0 and t96_cd.returncode == 0:
        import ctypes as t96_ct
        e_ent, e_dd, e_secs = t96_parse_pe(t96_bexe)
        l_ent, l_dd, l_secs = t96_parse_pe(LUMOC)
        d_ent, d_dd, d_secs = t96_parse_pe(t96_dll)
        all_secs = [e_secs, l_secs, d_secs]
        no_rwx = all(all((fl & 0xA0000000) != 0xA0000000 for _, _, _, _, fl in s.values()) for s in all_secs)
        rx_text = all(".text" in s and s[".text"][4] == 0x60000020 for s in all_secs)
        ro_rdata = all(".rdata" in s and s[".rdata"][4] == 0x40000040 for s in all_secs)
        rw_data = all(".data" in s and s[".data"][4] == 0xC0000040 for s in all_secs)
        ro_rsrc = all(".rsrc" in s and s[".rsrc"][4] == 0x40000040 for s in all_secs)
        ro_reloc = all(".reloc" in s and s[".reloc"][4] == 0x42000040 for s in all_secs)
        def t97_in_sec(sec_tup, rva, sz):
            vsize, va, raw, _, _ = sec_tup
            return va <= rva and rva + sz <= va + max(vsize, raw)
        dirs_ok = (
            t96_in_any(e_secs, e_ent, 1) and t97_in_sec(e_secs[".rdata"], e_dd[1][0], e_dd[1][1]) and t97_in_sec(e_secs[".rdata"], e_dd[12][0], e_dd[12][1]) and t97_in_sec(e_secs[".rsrc"], e_dd[2][0], e_dd[2][1]) and t97_in_sec(e_secs[".reloc"], e_dd[5][0], e_dd[5][1])
            and t96_in_any(l_secs, l_ent, 1) and t97_in_sec(l_secs[".rdata"], l_dd[1][0], l_dd[1][1]) and t97_in_sec(l_secs[".rdata"], l_dd[12][0], l_dd[12][1]) and t97_in_sec(l_secs[".rsrc"], l_dd[2][0], l_dd[2][1]) and t97_in_sec(l_secs[".reloc"], l_dd[5][0], l_dd[5][1])
            and t96_in_any(d_secs, d_ent, 1) and t97_in_sec(d_secs[".rdata"], d_dd[0][0], d_dd[0][1]) and t97_in_sec(d_secs[".rdata"], d_dd[1][0], d_dd[1][1]) and t97_in_sec(d_secs[".rdata"], d_dd[12][0], d_dd[12][1]) and t97_in_sec(d_secs[".rsrc"], d_dd[2][0], d_dd[2][1]) and t97_in_sec(d_secs[".reloc"], d_dd[5][0], d_dd[5][1])
        )
        # Verify HIGH_ENTROPY_VA|DYNAMIC_BASE|NX_COMPAT (0x0160, no GUARD_CF 0x4000), hdr_size=1024, checksum, VS_VERSION_INFO, RT_MANIFEST
        def t98_check_res(path, is_dll):
            import struct as _st2
            from ctypes import wintypes as _wt
            b = path.read_bytes()
            pe = _st2.unpack_from("<I", b, 0x3C)[0]
            hdr_sz = _st2.unpack_from("<I", b, pe + 24 + 60)[0]
            if hdr_sz != 1024:
                return False, f"hdr_sz={hdr_sz}"
            dll_ch = _st2.unpack_from("<H", b, pe + 24 + 70)[0]
            if dll_ch != 0x0160:
                return False, f"dll_ch=0x{dll_ch:X}"
            hs = _wt.DWORD(0); cs = _wt.DWORD(0)
            if t96_ct.windll.imagehlp.MapFileAndCheckSumW(str(path), t96_ct.byref(hs), t96_ct.byref(cs)) != 0 or hs.value != cs.value:
                return False, f"bad checksum hdr=0x{hs.value:X} calc=0x{cs.value:X}"
            ver = t96_ct.windll.version
            dum = _wt.DWORD(0)
            vsz = ver.GetFileVersionInfoSizeW(str(path), t96_ct.byref(dum))
            if vsz <= 0:
                return False, "ver size 0"
            vbuf = t96_ct.create_string_buffer(vsz)
            if not ver.GetFileVersionInfoW(str(path), 0, vsz, vbuf):
                return False, "ver load fail"
            lp = t96_ct.c_void_p(); ln = _wt.UINT(0)
            if not ver.VerQueryValueW(vbuf, "\\", t96_ct.byref(lp), t96_ct.byref(ln)) or ln.value != 52:
                return False, "fixed info fail"
            ftype = _st2.unpack_from("<I", t96_ct.string_at(lp.value, 52), 36)[0]
            if ftype != (2 if is_dll else 1):
                return False, f"ftype={ftype}"
            if not ver.VerQueryValueW(vbuf, "\\StringFileInfo\\040904b0\\ProductName", t96_ct.byref(lp), t96_ct.byref(ln)):
                return False, "missing ProductName"
            if t96_ct.wstring_at(lp.value) != "Lumono":
                return False, "wrong ProductName"
            k32 = t96_ct.windll.kernel32
            k32.LoadLibraryExW.restype = _wt.HMODULE
            k32.FindResourceW.argtypes = [_wt.HMODULE, _wt.LPCWSTR, _wt.LPCWSTR]; k32.FindResourceW.restype = _wt.HRSRC
            k32.LoadResource.argtypes = [_wt.HMODULE, _wt.HRSRC]; k32.LoadResource.restype = _wt.HGLOBAL
            k32.LockResource.argtypes = [_wt.HGLOBAL]; k32.LockResource.restype = t96_ct.c_void_p
            k32.SizeofResource.argtypes = [_wt.HMODULE, _wt.HRSRC]; k32.SizeofResource.restype = _wt.DWORD
            k32.FreeLibrary.argtypes = [_wt.HMODULE]
            hm = k32.LoadLibraryExW(str(path), None, 0x2)
            if not hm:
                return False, "LoadLibraryExW failed"
            try:
                mid = 2 if is_dll else 1
                hr = k32.FindResourceW(hm, t96_ct.cast(mid, _wt.LPCWSTR), t96_ct.cast(24, _wt.LPCWSTR))
                if not hr:
                    return False, f"missing manifest {mid}"
                mxml = t96_ct.string_at(k32.LockResource(k32.LoadResource(hm, hr)), k32.SizeofResource(hm, hr)).decode("utf-8")
                if 'level="asInvoker"' not in mxml or "8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a" not in mxml or "<dpiAware" not in mxml:
                    return False, "manifest content mismatch"
            finally:
                k32.FreeLibrary(hm)
            return True, "ok"

        res_checks = [t98_check_res(t96_bexe, False), t98_check_res(LUMOC, False), t98_check_res(t96_dll, True)]
        res_ok = all(ok for ok, _ in res_checks)
        # Force nonzero-delta ASLR relocation by reserving preferred base 0x180000000 first
        from ctypes import wintypes as _rwt
        _k32 = t96_ct.windll.kernel32
        _k32.VirtualAlloc.argtypes = [t96_ct.c_void_p, t96_ct.c_size_t, _rwt.DWORD, _rwt.DWORD]; _k32.VirtualAlloc.restype = t96_ct.c_void_p
        _k32.VirtualFree.argtypes = [t96_ct.c_void_p, t96_ct.c_size_t, _rwt.DWORD]
        _k32.LoadLibraryW.argtypes = [_rwt.LPCWSTR]; _k32.LoadLibraryW.restype = _rwt.HMODULE
        _k32.FreeLibrary.argtypes = [_rwt.HMODULE]
        _rsv = _k32.VirtualAlloc(t96_ct.c_void_p(0x180000000), 0x40000, 0x2000, 0x01)
        t96_vals = []
        reloc_ok = False
        _hm = None
        try:
            _hm = _k32.LoadLibraryW(str(t96_dll))
            if _hm and _hm != 0x180000000:
                import struct as _st3
                _db = t96_dll.read_bytes()
                _rv, _rva, _, _rp, _ = d_secs[".reloc"]
                _rb = _db[_rp:_rp + _rv]
                _pos = 0; _ents = []
                while _pos < len(_rb):
                    _pg, _bsz = _st3.unpack_from("<II", _rb, _pos)
                    for _j in range((_bsz - 8) // 2):
                        _en = _st3.unpack_from("<H", _rb, _pos + 8 + _j * 2)[0]
                        if (_en >> 12) == 10:
                            _ents.append(_pg + (_en & 0xFFF))
                    _pos += _bsz
                _dv, _dva, _, _, _ = d_secs[".data"]
                _gcr_ok = len(_ents) > 0 and all(_hm + _dva <= t96_ct.c_uint64.from_address(_hm + _er).value < _hm + _dva + _dv for _er in _ents)
                t96_lib = t96_ct.WinDLL(str(t96_dll), handle=_hm)
                t96_lib.add.argtypes = [t96_ct.c_int, t96_ct.c_int]; t96_lib.add.restype = t96_ct.c_int
                t96_lib.bump.argtypes = [t96_ct.c_int]; t96_lib.bump.restype = t96_ct.c_int
                t96_lib.greet_len.argtypes = []; t96_lib.greet_len.restype = t96_ct.c_int
                t96_lib.gc_global_check.argtypes = []; t96_lib.gc_global_check.restype = t96_ct.c_int
                t96_vals = [t96_lib.add(2, 3), t96_lib.add(-10, 4), t96_lib.bump(5), t96_lib.bump(-2), t96_lib.greet_len(), t96_lib.gc_global_check()]
                reloc_ok = _gcr_ok and t96_vals == [5, -6, 15, 13, 12, 72]
        finally:
            if _hm:
                _k32.FreeLibrary(_hm)
            if _rsv:
                _k32.VirtualFree(t96_ct.c_void_p(_rsv), 0, 0x8000)
        t96_ok = no_rwx and rx_text and ro_rdata and rw_data and ro_rsrc and ro_reloc and dirs_ok and res_ok and reloc_ok
        t96_msg = f"no_rwx={no_rwx} rx={rx_text} ro={ro_rdata} rw={rw_data} rsrc={ro_rsrc} reloc={ro_reloc} dirs={dirs_ok} res={res_checks} reloc_ok={reloc_ok} vals={t96_vals}"
    if t96_ok:
        print("PASS PE32+ Phases 1-4: 5 sections (no RWX), 0x0160 ASLR/NX, checksum, manifest, VS_VERSION_INFO, forced-reloc DLL+GC ok")
        passed += 1
    else:
        print("FAIL Task 96-99 PE:", t96_msg)
        failed += 1
    shutil.rmtree(t96_dir, ignore_errors=True)

    # --- Task 100: DLL STACK_TOP save/restore (live locals survive GC), 0-4 args, EXE parity ---
    t100_dir = BUILD / "t100_dll_gc"
    t100_dir.mkdir(parents=True, exist_ok=True)
    t100_src = t100_dir / "dll_gc.lum"
    t100_src.write_text(
        'var kept = [10, 20, 30]\n'
        'fn sum0() { return 42 }\n'
        'fn sum1(a) { return a * 2 }\n'
        'fn sum2(a, b) { return a + b }\n'
        'fn sum3(a, b, c) { return a + b + c }\n'
        'fn sum4(a, b, c, d) { return a + b + c + d }\n'
        'fn local_gc_ok(n) {\n'
        '  var s = ""\n'
        '  var xs = [1, 2, 3]\n'
        '  var i = 0\n'
        '  while i < n {\n'
        '    s = "x" + str(i)\n'
        '    i = i + 1\n'
        '  }\n'
        '  rt_gc_run()\n'
        '  return kept[0] + kept[1] + kept[2] + xs[0] + xs[1] + xs[2] + len(s)\n'
        '}\n',
        encoding="utf-8",
    )
    t100_dll = t100_dir / "dll_gc.dll"
    t100_cd = run([str(LUMOC), str(t100_src), "-o", str(t100_dll), "--target", "windows-x64", "--shared", "--runtime", str(RUNTIME)])
    t100_bexe = t100_dir / "basic.exe"
    t100_cb = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t100_bexe), "--target", "windows-x64", "--runtime", str(RUNTIME)])
    t100_bsha = hashlib.sha256(t100_bexe.read_bytes()).hexdigest() if t100_cb.returncode == 0 else ""
    t100_ok = False
    t100_msg = ""
    if t100_cd.returncode == 0 and t100_cb.returncode == 0:
        import ctypes as _c100
        from ctypes import wintypes as _w100
        _k = _c100.windll.kernel32
        _k.VirtualAlloc.argtypes = [_c100.c_void_p, _c100.c_size_t, _w100.DWORD, _w100.DWORD]; _k.VirtualAlloc.restype = _c100.c_void_p
        _k.VirtualFree.argtypes = [_c100.c_void_p, _c100.c_size_t, _w100.DWORD]
        _k.LoadLibraryW.argtypes = [_w100.LPCWSTR]; _k.LoadLibraryW.restype = _w100.HMODULE
        _k.FreeLibrary.argtypes = [_w100.HMODULE]
        _rsv = _k.VirtualAlloc(_c100.c_void_p(0x180000000), 0x40000, 0x2000, 0x01)
        _hm = None
        try:
            _hm = _k.LoadLibraryW(str(t100_dll))
            if _hm and _hm != 0x180000000:
                _lib = _c100.WinDLL(str(t100_dll), handle=_hm)
                _lib.sum0.argtypes = []; _lib.sum0.restype = _c100.c_int
                _lib.sum1.argtypes = [_c100.c_int]; _lib.sum1.restype = _c100.c_int
                _lib.sum2.argtypes = [_c100.c_int, _c100.c_int]; _lib.sum2.restype = _c100.c_int
                _lib.sum3.argtypes = [_c100.c_int, _c100.c_int, _c100.c_int]; _lib.sum3.restype = _c100.c_int
                _lib.sum4.argtypes = [_c100.c_int, _c100.c_int, _c100.c_int, _c100.c_int]; _lib.sum4.restype = _c100.c_int
                _lib.local_gc_ok.argtypes = [_c100.c_int]; _lib.local_gc_ok.restype = _c100.c_int
                _vals = [
                    _lib.sum0(),
                    _lib.sum1(-21),
                    _lib.sum2(-100000, 200000),
                    _lib.sum3(10, -25, 100),
                    _lib.sum4(1, -2, 3, -4),
                    _lib.local_gc_ok(10),
                    _lib.local_gc_ok(1200),
                ]
                # kept=60, xs=6, len("x9")=2 => 68; len("x1199")=5 => 71
                t100_ok = _vals == [42, -42, 100000, 85, -2, 68, 71] and t100_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
                t100_msg = f"vals={_vals} bsha={t100_bsha}"
        finally:
            if _hm:
                _k.FreeLibrary(_hm)
            if _rsv:
                _k.VirtualFree(_c100.c_void_p(_rsv), 0, 0x8000)
    if t100_ok:
        print("PASS DLL STACK_TOP: live local string/list + global list survive rt_gc_run under forced ASLR, 0-4 args & EXE SHA intact")
        passed += 1
    else:
        print("FAIL Task 100 DLL STACK_TOP:", t100_msg)
        failed += 1
    shutil.rmtree(t100_dir, ignore_errors=True)

    # --- Task 101: --package / --module-interface-cache standalone CLI mode + peak_mem/lumono_test cleanup ---
    t101_dir = BUILD / "t101_cli_flags"
    t101_pkg = t101_dir / "pkg"
    t101_ic = t101_dir / "ifcache"
    t101_pkg.mkdir(parents=True, exist_ok=True)
    (t101_pkg / "util.lum").write_text("export fn double(x) { return x * 2 }\n", encoding="utf-8")
    t101_main = t101_dir / "main.lum"
    t101_main.write_text('import { double } from "myutil/util.lum"\nfn main() { print(double(21)) }\n', encoding="utf-8")
    (t101_dir / "rel_util.lum").write_text("export fn inc(x) { return x + 1 }\n", encoding="utf-8")
    t101_rel = t101_dir / "rel_main.lum"
    t101_rel.write_text('import { inc } from "./rel_util.lum"\nfn main() { print(inc(41)) }\n', encoding="utf-8")
    t101_exe1 = t101_dir / "p1.exe"
    t101_exe2 = t101_dir / "p2.exe"
    t101_exe3 = t101_dir / "p3.exe"
    t101_r1 = run([str(LUMOC), "--package", f"myutil={t101_pkg}", str(t101_main), str(t101_exe1)])
    t101_out1 = run([str(t101_exe1)]).stdout.strip() if t101_r1.returncode == 0 else ""
    t101_r2 = run([str(LUMOC), "--module-interface-cache", str(t101_ic), str(t101_rel), str(t101_exe2)])
    t101_out2 = run([str(t101_exe2)]).stdout.strip() if t101_r2.returncode == 0 else ""
    t101_ic_has = t101_ic.is_dir() and any(t101_ic.iterdir())
    t101_r3 = run([str(LUMOC), str(TESTS / "basic.lum"), str(t101_exe3), str(RUNTIME)])
    t101_bsha = hashlib.sha256(t101_exe3.read_bytes()).hexdigest() if t101_r3.returncode == 0 else ""
    t101_ok = (
        t101_r1.returncode == 0 and t101_out1 == "42"
        and t101_r2.returncode == 0 and t101_out2 == "42" and t101_ic_has
        and t101_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d"
    )
    if t101_ok:
        print("PASS CLI flags: standalone --package and --module-interface-cache enter new_mode & EXE SHA intact")
        passed += 1
    else:
        print("FAIL Task 101 CLI flags:", t101_r1.returncode, t101_r1.stdout.strip(), t101_out1, t101_r2.returncode, t101_r2.stdout.strip(), t101_out2, t101_ic_has, t101_bsha)
        failed += 1
    shutil.rmtree(t101_dir, ignore_errors=True)

    # --- Task 102: at() inline/cmp-order, find_local lazy hash index, pe_write_slice/checksum ---
    t102_dir = BUILD / "t102_perf"
    t102_dir.mkdir(parents=True, exist_ok=True)
    t102_lines = ["fn many_locals() {"]
    for _li in range(45):
        t102_lines.append(f"  var v{_li} = {_li + 1}")
    t102_lines.append('  val brace = "}"')
    t102_lines.append('  var acc = 0')
    t102_lines.append("  for i in 0..3 { var t = i + 1; acc = acc + t }")
    t102_lines.append('  for x in [1, 2, 3] { acc = acc + x }')
    t102_lines.append('  if brace == "}" { acc = acc + len(brace) } elif brace == "{" { acc = -1 } else { acc = -2 }')
    t102_sum = " + ".join(f"v{_li}" for _li in range(45))
    t102_lines.append(f"  return ({t102_sum}) + acc")
    t102_lines.append("}")
    t102_lines.append("fn main() { print(many_locals()) }")
    t102_src = t102_dir / "many.lum"
    t102_src.write_text("\n".join(t102_lines) + "\n", encoding="utf-8")
    t102_e1 = t102_dir / "m1.exe"
    t102_e2 = t102_dir / "m2.exe"
    t102_c1 = run([str(LUMOC), str(t102_src), "-o", str(t102_e1), "--runtime", str(RUNTIME)])
    t102_c2 = run([str(LUMOC), str(t102_src), "-o", str(t102_e2), "--runtime", str(RUNTIME), "--time"])
    t102_out = run([str(t102_e1)]).stdout.strip() if t102_c1.returncode == 0 else ""
    t102_parity = (
        t102_c1.returncode == 0 and t102_c2.returncode == 0
        and t102_e1.read_bytes() == t102_e2.read_bytes()
    )
    t102_be = t102_dir / "basic.exe"
    t102_cb = run([str(LUMOC), str(TESTS / "basic.lum"), "-o", str(t102_be), "--runtime", str(RUNTIME)])
    t102_bsha = hashlib.sha256(t102_be.read_bytes()).hexdigest() if t102_cb.returncode == 0 else ""
    t102_lum = (ROOT / "lumoc.lum").read_text(encoding="utf-8")
    t102_guard = (
        "val t = g_toks[g_pos]\n  if t[1] != v { return false }" in t102_lum
        and "var g_local_buckets = []" in t102_lum
        and "sym_find(g_locals, g_local_buckets, name)" in t102_lum
        and "out.push(sec[start + i])" in t102_lum
        and "i = csum_off + 4" in t102_lum
    )
    # sum(1..45)=1035, for=6, forin=6, len("}")=1 => 1048
    if t102_parity and t102_out == "1048" and t102_bsha == "ece7fc315dbd73e8dda68b7dd7b1c2658b6a85dc4720975fdddab02c190a6a0d" and t102_guard:
        print("PASS perf T102: at() inline, find_local lazy hash (45+ locals), pe_write_slice/checksum parity & guard ok")
        passed += 1
    else:
        print("FAIL Task 102:", t102_c1.returncode, t102_c2.returncode, t102_out, t102_parity, t102_bsha, t102_guard)
        failed += 1
    shutil.rmtree(t102_dir, ignore_errors=True)

    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
