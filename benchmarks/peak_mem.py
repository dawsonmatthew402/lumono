#!/usr/bin/env python3
"""Reproducible peak working-set measurement for Lumono compiler workloads (stdlib only).

Uses Windows psapi.GetProcessMemoryInfo on an explicitly opened process handle queried
after process termination (before CloseHandle), so PeakWorkingSetSize reflects the
true high-water mark even if pages were reclaimed on process exit. No peak-memory
numbers are estimated or fabricated; unsupported platforms fail with a clear error.
"""

import argparse
import ctypes
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _kernel32_and_psapi():
    if os.name != "nt":
        raise RuntimeError("peak_mem.py currently requires Windows (psapi.GetProcessMemoryInfo)")
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    return k32, psapi


def measure_process_peak(cmd, cwd=None, timeout=180.0):
    """Run cmd and return returncode, peak_working_set_bytes, working_set_bytes, wall_ms.

    Raises OSError if the executable cannot be launched and TimeoutError if the child
    exceeds timeout (child is killed and its handle closed before re-raising).
    """
    k32, psapi = _kernel32_and_psapi()
    start = time.perf_counter()
    proc = subprocess.Popen(list(cmd), cwd=str(cwd) if cwd is not None else None, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    handle = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, proc.pid)
    try:
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise TimeoutError(f"process exceeded timeout of {timeout}s: {cmd[0]}")
        wall_ms = (time.perf_counter() - start) * 1000.0
        peak = 0
        ws = 0
        if handle:
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
            if not ok:
                raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
            peak = int(counters.PeakWorkingSetSize)
            ws = int(counters.WorkingSetSize)
        else:
            raise OSError(ctypes.get_last_error(), "OpenProcess failed")
        return {
            "returncode": int(proc.returncode),
            "peak_working_set_bytes": peak,
            "peak_working_set_mb": round(peak / (1024.0 * 1024.0), 2),
            "working_set_bytes": ws,
            "wall_ms": round(wall_ms, 2),
            "stdout_bytes": len(out),
            "stderr_bytes": len(err),
        }
    finally:
        if handle:
            k32.CloseHandle(handle)


def _sha256_upper(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def _summarize_runs(samples):
    peaks = [s["peak_working_set_bytes"] for s in samples]
    walls = [s["wall_ms"] for s in samples]
    return {
        "runs": len(samples),
        "all_returncode_zero": all(s["returncode"] == 0 for s in samples),
        "peak_working_set_mb_min": round(min(peaks) / (1024.0 * 1024.0), 2),
        "peak_working_set_mb_median": round(statistics.median(peaks) / (1024.0 * 1024.0), 2),
        "peak_working_set_mb_max": round(max(peaks) / (1024.0 * 1024.0), 2),
        "peak_working_set_bytes_median": int(statistics.median(peaks)),
        "wall_ms_median": round(statistics.median(walls), 2),
        "wall_ms_min": round(min(walls), 2),
        "wall_ms_max": round(max(walls), 2),
    }


def probe_toolchain_availability():
    names = ["gcc", "clang", "cl", "kotlinc", "java", "claude", "codex", "aider", "kimi", "trae"]
    return {name: (shutil.which(name) is not None) for name in names}


def collect(runs=5, lumoc=None, basic_only=False):
    if runs < 1:
        raise ValueError("runs must be >= 1")
    lumoc_path = Path(lumoc) if lumoc is not None else (ROOT / "lumoc.exe")
    if not lumoc_path.is_file():
        raise FileNotFoundError(f"lumoc executable not found: {lumoc_path}")
    runtime = ROOT / "runtime.lum"
    cpu = os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or "unknown"
    tmp_base = ROOT / ".lumono_tmp"
    tmp_base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="lumono_peak_mem_", dir=str(tmp_base)))
    try:
        workloads = {}
        if not basic_only:
            out_self = tmp / "lumoc_self.exe"
            samples_self = []
            for _ in range(runs):
                out_self.unlink(missing_ok=True)
                res = measure_process_peak([str(lumoc_path), str(ROOT / "lumoc.lum"), str(out_self), str(runtime)], cwd=str(ROOT))
                if res["returncode"] != 0 or not out_self.exists() or out_self.stat().st_size == 0:
                    raise RuntimeError(f"self-compile failed during measurement: rc={res['returncode']}")
                samples_self.append(res)
            workloads["self_compile"] = {
                "command_shape": "lumoc.exe lumoc.lum <tmp>/lumoc_self.exe runtime.lum",
                "source_bytes": (ROOT / "lumoc.lum").stat().st_size,
                "output_bytes": out_self.stat().st_size,
                "summary": _summarize_runs(samples_self),
                "samples": samples_self,
            }

        out_basic = tmp / "basic.exe"
        basic_src = ROOT / "tests" / "basic.lum"
        samples_basic = []
        for _ in range(runs):
            out_basic.unlink(missing_ok=True)
            res = measure_process_peak([str(lumoc_path), str(basic_src), str(out_basic), str(runtime)], cwd=str(ROOT))
            if res["returncode"] != 0 or not out_basic.exists() or out_basic.stat().st_size == 0:
                raise RuntimeError(f"basic compile failed during measurement: rc={res['returncode']}")
            samples_basic.append(res)
        workloads["basic_compile"] = {
            "command_shape": "lumoc.exe tests/basic.lum <tmp>/basic.exe runtime.lum",
            "source_bytes": basic_src.stat().st_size,
            "output_bytes": out_basic.stat().st_size,
            "summary": _summarize_runs(samples_basic),
            "samples": samples_basic,
        }

        return {
            "measured_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "method": "Windows OpenProcess(PROCESS_QUERY_INFORMATION|PROCESS_VM_READ) + psapi.GetProcessMemoryInfo PeakWorkingSetSize queried after child exit before CloseHandle",
            "platform": platform.platform(),
            "cpu": cpu,
            "python_version": platform.python_version(),
            "lumoc_path": str(lumoc_path),
            "lumoc_size_bytes": lumoc_path.stat().st_size,
            "lumoc_sha256": _sha256_upper(lumoc_path),
            "basic_only": bool(basic_only),
            "workloads": workloads,
            "toolchain_and_agent_cli_availability": probe_toolchain_availability(),
            "limitations": [
                "Peak working set includes Windows process image/runtime heap pages and varies with host load; it measures the compiler process only, not a whole package graph build.",
                "Peak memory for C/Kotlin compilers is not measured because gcc/clang/cl/kotlinc/java are absent on this host.",
                "Real agent repair rounds and independent agent first-compile success remain unmeasured because no external agent CLI is available on this host; token_bench.py repair harness requires --agent-cmd.",
            ],
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            if tmp_base.is_dir():
                tmp_base.rmdir()
        except OSError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure Lumono compiler peak working-set memory reproducibly.")
    parser.add_argument("--runs", type=int, default=5, help="number of repetitions per workload (default 5, >=1)")
    parser.add_argument("--lumoc", default=None, help="path to lumoc.exe (default: repo lumoc.exe)")
    parser.add_argument("--basic-only", action="store_true", help="measure only the small tests/basic.lum compile workload (quick smoke)")
    parser.add_argument("--out", default=None, help="optional path to write the full JSON report")
    parser.add_argument("--json", action="store_true", help="print the full JSON report to stdout")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be >= 1")
    report = collect(runs=args.runs, lumoc=args.lumoc, basic_only=args.basic_only)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"lumoc: {report['lumoc_size_bytes']} bytes SHA-256 {report['lumoc_sha256']}")
        for name, wl in report["workloads"].items():
            s = wl["summary"]
            print(f"{name}: runs={s['runs']} peak MB min/median/max={s['peak_working_set_mb_min']}/{s['peak_working_set_mb_median']}/{s['peak_working_set_mb_max']} wall ms median={s['wall_ms_median']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
