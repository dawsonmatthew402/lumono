#!/usr/bin/env python3
"""Discovery-based user test runner for compiled Lumono tests (P2-3).

Runs `test_*.lum` files (or explicitly listed `.lum` files) by compiling each with
`lumoc` into a private temporary build directory and executing the produced
executable with a timeout. Reports deterministic text or JSON summaries.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def make_temp_dir(prefix):
    base = Path(__file__).resolve().parent / ".lumono_tmp"
    base.mkdir(parents=True, exist_ok=True)
    return tempfile.mkdtemp(prefix=prefix, dir=str(base))


def cleanup_temp_dir(path):
    shutil.rmtree(path, ignore_errors=True)
    base = Path(__file__).resolve().parent / ".lumono_tmp"
    try:
        if base.is_dir():
            base.rmdir()
    except OSError:
        pass


def _short_msg(proc_out, proc_err, strip_path=None, limit=180):
    text = (proc_err or "") + "\n" + (proc_out or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    msg = lines[0] if lines else ""
    if strip_path:
        msg = msg.replace(str(strip_path), "<tmp>")
        msg = msg.replace(str(strip_path).replace("\\", "/"), "<tmp>")
    return msg[:limit]


def run_tests(files, lumoc_bin, runtime_path, use_typecheck, timeout_sec):
    results = []
    tmpdir = make_temp_dir("lumono_test_")
    try:
        for idx, f in enumerate(files):
            abs_f = Path(f).resolve()
            name = abs_f.name
            work_cwd = str(abs_f.parent)
            exe = Path(tmpdir) / f"test_{idx}.exe"
            cmd = [str(lumoc_bin), str(abs_f), "-o", str(exe), "--runtime", str(runtime_path)]
            if use_typecheck:
                cmd.append("--typecheck")
            try:
                cr = subprocess.run(
                    cmd, cwd=work_cwd, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout_sec,
                )
            except subprocess.TimeoutExpired:
                results.append({"name": name, "status": "timeout", "exit_code": None, "message": "compile timeout"})
                continue
            except OSError as exc:
                results.append({"name": name, "status": "compile_error", "exit_code": None, "message": f"compile os error: {exc}"[:180]})
                continue
            if cr.returncode != 0 or not exe.exists():
                results.append({
                    "name": name, "status": "compile_error", "exit_code": cr.returncode,
                    "message": _short_msg(cr.stdout, cr.stderr, strip_path=exe),
                })
                continue
            try:
                rr = subprocess.run(
                    [str(exe)], cwd=work_cwd, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout_sec,
                )
            except subprocess.TimeoutExpired:
                results.append({"name": name, "status": "timeout", "exit_code": None, "message": "run timeout"})
                continue
            if rr.returncode == 0:
                results.append({"name": name, "status": "passed", "exit_code": 0, "message": ""})
            else:
                results.append({
                    "name": name, "status": "failed", "exit_code": rr.returncode,
                    "message": _short_msg(rr.stdout, rr.stderr, strip_path=exe, limit=120),
                })
    finally:
        cleanup_temp_dir(tmpdir)
    return results

def run_function_tests(files, lumoc_bin, runtime_path, use_typecheck, timeout_sec, match_str):
    import os
    results = []
    work = []
    tmpdir = make_temp_dir("lumono_fn_test_")
    drv_dirs = {}
    tmpdirs_to_clean = [tmpdir]
    try:
        for f in files:
            abs_f = Path(f).resolve()
            try:
                ar = subprocess.run(
                    [str(lumoc_bin), "--emit-ast", str(abs_f)],
                    cwd=str(abs_f.parent), capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout_sec,
                )
            except subprocess.TimeoutExpired:
                results.append({"name": abs_f.name, "status": "compile_error", "exit_code": None, "message": "AST discovery timeout"})
                continue
            if ar.returncode != 0:
                msg = ar.stdout.strip().splitlines()
                snippet = msg[0][:120] if msg else f"--emit-ast exit {ar.returncode}"
                results.append({"name": abs_f.name, "status": "compile_error", "exit_code": ar.returncode, "message": snippet})
                continue
            try:
                doc = json.loads(ar.stdout)
            except ValueError:
                results.append({"name": abs_f.name, "status": "compile_error", "exit_code": ar.returncode, "message": "invalid --emit-ast JSON"})
                continue
            em = None
            for mod in doc.get("modules", []):
                if mod.get("is_entry"):
                    em = mod
                    break
            if em is None:
                results.append({"name": abs_f.name, "status": "compile_error", "exit_code": None, "message": "entry module missing in AST"})
                continue
            emap = {}
            for e in em.get("exports", []):
                if isinstance(e, list) and len(e) >= 2 and isinstance(e[0], str) and isinstance(e[1], str):
                    emap[e[1]] = e[0]
                    emap.setdefault(e[0], e[0])
                elif isinstance(e, str):
                    emap.setdefault(e, e)
            names = set()
            for d in em.get("decls", []):
                if not (isinstance(d, dict) and d.get("k") == "fn"):
                    continue
                fvals = d.get("f", [])
                if not fvals or not isinstance(fvals[0], str):
                    continue
                raw_name = fvals[0]
                if raw_name not in emap:
                    continue
                pub = emap[raw_name]
                params = fvals[1] if len(fvals) > 1 and isinstance(fvals[1], list) else []
                if pub.startswith("test_") and len(params) == 0:
                    if match_str == "" or match_str in pub:
                        names.add(pub)
            for pub in sorted(names):
                work.append((abs_f, pub))

        work.sort(key=lambda item: (item[0].name, item[1]))
        if not work and not results:
            return None

        for idx, (abs_f, pub) in enumerate(work):
            anchor = abs_f.anchor or "drive"
            if anchor not in drv_dirs:
                base_parent = abs_f.parent.parent
                if not base_parent.is_dir():
                    base_parent = abs_f.parent
                dd = tempfile.mkdtemp(prefix="lumono_fn_drv_", dir=str(base_parent))
                drv_dirs[anchor] = dd
                tmpdirs_to_clean.append(dd)
            rel = os.path.relpath(str(abs_f), drv_dirs[anchor]).replace("\\", "/")
            driver_src = (
                f'import "{rel}" as m\n'
                'fn main() {\n'
                f'  val r = m.{pub}()\n'
                '  if r == 0 {\n    return 0\n  }\n  return 1\n}\n'
            )
            drv = Path(drv_dirs[anchor]) / f"fn_drv_{idx}.lum"
            drv.write_text(driver_src, encoding="utf-8")
            exe = Path(tmpdir) / f"fn_test_{idx}.exe"
            name = f"{abs_f.name}::{pub}"
            cmd = [str(lumoc_bin), str(drv), "-o", str(exe), "--runtime", str(runtime_path)]
            if use_typecheck:
                cmd.append("--typecheck")
            work_cwd = str(abs_f.parent)
            try:
                cr = subprocess.run(
                    cmd, cwd=work_cwd, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout_sec,
                )
            except subprocess.TimeoutExpired:
                results.append({"name": name, "status": "timeout", "exit_code": None, "message": "compile timeout"})
                continue
            if cr.returncode != 0 or not exe.exists():
                results.append({
                    "name": name, "status": "compile_error", "exit_code": cr.returncode,
                    "message": _short_msg(cr.stdout, cr.stderr, strip_path=exe),
                })
                continue
            try:
                rr = subprocess.run(
                    [str(exe)], cwd=work_cwd, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout_sec,
                )
            except subprocess.TimeoutExpired:
                results.append({"name": name, "status": "timeout", "exit_code": None, "message": "run timeout"})
                continue
            if rr.returncode == 0:
                results.append({"name": name, "status": "passed", "exit_code": 0, "message": ""})
            else:
                results.append({
                    "name": name, "status": "failed", "exit_code": rr.returncode,
                    "message": _short_msg(rr.stdout, rr.stderr, strip_path=exe, limit=120),
                })
    finally:
        for dpath in tmpdirs_to_clean:
            cleanup_temp_dir(dpath)
    results.sort(key=lambda r: r["name"])
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description="Discovery-based compiled Lumono test runner")
    parser.add_argument("files", nargs="*", help="explicit .lum test files (override --dir discovery)")
    parser.add_argument("--dir", default=None, help="directory to scan for test_*.lum (default: current directory)")
    parser.add_argument("--json", action="store_true", help="emit deterministic JSON report")
    parser.add_argument("--lumoc", default=None, help="path to lumoc executable")
    parser.add_argument("--runtime", default=None, help="path to runtime.lum")
    parser.add_argument("--typecheck", action="store_true", help="pass --typecheck to compiler")
    parser.add_argument("--functions", action="store_true", help="discover exported zero-arg test_* functions per file via --emit-ast")
    parser.add_argument("--match", default="", help="substring filter on exported test function name (requires --functions)")
    parser.add_argument("--timeout", type=float, default=20.0, help="per-compile and per-test timeout in seconds (default 20)")
    args = parser.parse_args(argv)

    if args.timeout <= 0:
        print("test runner error: --timeout must be positive", file=sys.stderr)
        return 2

    here = Path(__file__).resolve().parent
    lumoc_bin = args.lumoc or shutil.which("lumoc") or str(here / "lumoc.exe")
    runtime_path = args.runtime or str(here / "runtime.lum")
    if not Path(lumoc_bin).is_file():
        print(f"test runner error: lumoc executable not found: {lumoc_bin}", file=sys.stderr)
        return 2
    if not Path(runtime_path).is_file():
        print(f"test runner error: runtime file not found: {runtime_path}", file=sys.stderr)
        return 2

    if args.files:
        files = [Path(f).resolve() for f in args.files]
        files.sort(key=lambda p: str(p))
        for f in files:
            if not f.is_file():
                print(f"test runner error: test file not found: {f}", file=sys.stderr)
                return 2
    else:
        d = Path(args.dir) if args.dir is not None else Path(".")
        if not d.is_dir():
            print(f"test runner error: --dir is not an existing directory: {d}", file=sys.stderr)
            return 2
        pattern = "*.lum" if args.functions else "test_*.lum"
        files = sorted((p.resolve() for p in d.glob(pattern) if p.is_file()), key=lambda p: p.name)

    if not files:
        print("test runner error: no test_*.lum files found", file=sys.stderr)
        return 2

    if args.match != "" and not args.functions:
        print("test runner error: --match requires --functions", file=sys.stderr)
        return 2
    if args.functions:
        results = run_function_tests(files, lumoc_bin, runtime_path, args.typecheck, args.timeout, args.match)
        if results is None:
            print("test runner error: no matching exported test_* functions found", file=sys.stderr)
            return 2
    else:
        results = run_tests(files, lumoc_bin, runtime_path, args.typecheck, args.timeout)
    total = len(results)
    passed = sum(1 for r in results if r["status"] == "passed")
    failed = total - passed

    if args.json:
        doc = {"total": total, "passed": passed, "failed": failed, "results": results}
        sys.stdout.buffer.write((json.dumps(doc, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
    else:
        lines = []
        for r in results:
            st = r["status"]
            if st == "passed":
                lines.append(f"PASS {r['name']}")
            elif st == "failed":
                lines.append(f"FAIL {r['name']} (exit {r['exit_code']})")
            elif st == "timeout":
                lines.append(f"TIMEOUT {r['name']}")
            else:
                lines.append(f"COMPILE_ERROR {r['name']}")
        lines.append(f"tests: {passed} passed, {failed} failed")
        for r in results:
            if r["message"]:
                lines.append(f"  {r['name']}: {r['message']}")
        sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8"))

    return 0 if (total > 0 and failed == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
