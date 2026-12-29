"""Agent-oriented token-efficiency and task benchmark for Lumono.

Measurement method (honest):
- Code lines/chars/bytes are exact counts from the embedded source strings.
- Python code tokens use the stdlib `tokenize` module (excluding whitespace,
  comments, and structural-only tokens: ENCODING, ENDMARKER, NEWLINE, NL,
  INDENT, DEDENT, COMMENT).
- Lumono/C/Kotlin code tokens are a regex ESTIMATE (identifiers, numbers,
  string literals, multi-char operators, single punctuation); whitespace and
  comments are skipped. This is not a production compiler tokenizer and must
  be labelled as an estimate in reports.
- Documentation/prompt tokens and diagnostic-feedback tokens use the same
  regex-like token estimate for all languages; they are labelled separately
  from code-token methods.
- Timings use time.perf_counter with a median over `--runs` repetitions, and
  only toolchains present in the environment are executed; missing toolchains
  are reported as skipped, never fabricated.
- Peak memory and real multi-round agent repair statistics are NOT measured by
  this script. Syntax-error diagnostic feedback tokens are reported as a
  deterministic proxy for the repair-context cost; they are not a repair-round
  simulation.
"""
import argparse
import difflib
import json
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import tokenize
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LUMONO = r'''fn fib(n) {
  if n < 2 { return n }
  return fib(n - 1) + fib(n - 2)
}
fn sum_to(n) {
  var s = 0
  var i = 1
  while i <= n {
    s = s + i
    i = i + 1
  }
  return s
}
fn compute(n) {
  var s = 0
  for i in 1..n + 1 {
    if i % 2 == 0 {
      s = s + fib(i)
    } else {
      s = s + sum_to(i)
    }
  }
  return s
}
fn main() {
  print(compute(10))
}
'''

PYTHON = r'''def fib(n):
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)

def sum_to(n):
    s = 0
    i = 1
    while i <= n:
        s = s + i
        i = i + 1
    return s

def compute(n):
    s = 0
    for i in range(1, n + 1):
        if i % 2 == 0:
            s = s + fib(i)
        else:
            s = s + sum_to(i)
    return s

print(compute(10))
'''

C = r'''#include <stdio.h>
int fib(int n) {
  if (n < 2) return n;
  return fib(n - 1) + fib(n - 2);
}
int sum_to(int n) {
  int s = 0;
  int i = 1;
  while (i <= n) {
    s = s + i;
    i = i + 1;
  }
  return s;
}
int compute(int n) {
  int s = 0;
  for (int i = 1; i <= n; i++) {
    if (i % 2 == 0) s = s + fib(i);
    else s = s + sum_to(i);
  }
  return s;
}
int main() { printf("%d\n", compute(10)); return 0; }
'''

KOTLIN = r'''fun fib(n: Int): Int {
    if (n < 2) return n
    return fib(n - 1) + fib(n - 2)
}
fun sumTo(n: Int): Int {
    var s = 0
    var i = 1
    while (i <= n) {
        s += i
        i++
    }
    return s
}
fun compute(n: Int): Int {
    var s = 0
    for (i in 1..n) {
        if (i % 2 == 0) s += fib(i) else s += sumTo(i)
    }
    return s
}
fun main() { println(compute(10)) }
'''

# Multi-file agent-style task: compute sum, even count, and max over squares 1..20.
LUMONO_UTIL = r'''export fn total(xs) {
  var s = 0
  for x in xs {
    s = s + x
  }
  return s
}
export fn even_count(xs) {
  var n = 0
  for x in xs {
    if x % 2 == 0 {
      n = n + 1
    }
  }
  return n
}
export fn largest(xs) {
  var m = xs[0]
  for x in xs {
    if x > m {
      m = x
    }
  }
  return m
}
'''

LUMONO_MAIN = r'''import { total, even_count, largest } from "./util.lum"
fn main() {
  val xs = []
  var i = 1
  while i <= 20 {
    xs.push(i * i)
    i = i + 1
  }
  print(total(xs), even_count(xs), largest(xs))
}
'''

PYTHON_UTIL = r'''def total(xs):
    s = 0
    for x in xs:
        s = s + x
    return s

def even_count(xs):
    n = 0
    for x in xs:
        if x % 2 == 0:
            n = n + 1
    return n

def largest(xs):
    m = xs[0]
    for x in xs:
        if x > m:
            m = x
    return m
'''

PYTHON_MAIN = r'''from util import total, even_count, largest

xs = []
i = 1
while i <= 20:
    xs.append(i * i)
    i = i + 1
print(total(xs), even_count(xs), largest(xs))
'''

# Completion task: only the solution function is counted; a tiny harness is appended for execution checks.
LUMONO_COMPLETION = r'''fn sum_even_squares(limit) {
  var total = 0
  var i = 1
  while i <= limit {
    if i % 2 == 0 {
      total = total + i * i
    }
    i = i + 1
  }
  return total
}
'''

LUMONO_COMPLETION_HARNESS = "\nfn main() { print(sum_even_squares(10)) }\n"

PYTHON_COMPLETION = r'''def sum_even_squares(limit):
    total = 0
    i = 1
    while i <= limit:
        if i % 2 == 0:
            total = total + i * i
        i = i + 1
    return total
'''

PYTHON_COMPLETION_HARNESS = "\nprint(sum_even_squares(10))\n"

# Bug-fix task: measure the token edit footprint of a small realistic fix
# (even_count initially counts every element; the fix adds the parity check).
LUMONO_FIX_BEFORE = r'''export fn even_count(xs) {
  var n = 0
  for x in xs {
    n = n + 1
  }
  return n
}
'''

LUMONO_FIX_AFTER = r'''export fn even_count(xs) {
  var n = 0
  for x in xs {
    if x % 2 == 0 {
      n = n + 1
    }
  }
  return n
}
'''

PYTHON_FIX_BEFORE = r'''def even_count(xs):
    n = 0
    for x in xs:
        n = n + 1
    return n
'''

PYTHON_FIX_AFTER = r'''def even_count(xs):
    n = 0
    for x in xs:
        if x % 2 == 0:
            n = n + 1
    return n
'''

# Deliberately broken snippets used to measure diagnostic feedback token cost.
LUMONO_SYNTAX_ERROR = "fn main() {\n  print(1\n}\n"
PYTHON_SYNTAX_ERROR = "def main():\n    print(1\n\nmain()\n"

TOKEN_RE = re.compile(
    r'''[A-Za-z_][A-Za-z0-9_]*|\d+|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|'''
    r'''==|!=|<=|>=|&&|\|\||<<|>>|\+\+|--|\+=|-=|\*=|/=|%=|\.\.|::|[{}()\[\];,.:+\-*/%<>=!&|^~]'''
)

TEXT_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|[^\s\w]")

DOC_FILES = [
    "AGENTS_QUICK.md",
    "AI_GUIDE.md",
    "AGENTS.md",
    "LANGUAGE_SPEC.md",
    "LEARNING_COST.md",
]

LIMITATIONS = [
    "one micro task, one multi-file task, one function-completion snippet, and one small bug-fix edit; not a broad task corpus",
    "Lumono/C/Kotlin code token counts are regex estimates; only Python uses a real tokenizer",
    "documentation and diagnostic tokens are regex estimates over raw text for all languages",
    "syntax-error feedback tokens are a deterministic proxy, not a measured agent repair-round count",
    "repair rounds are measured only when --agent-cmd is supplied; the default report leaves them unmeasured",
    "peak memory and real first-compile-success rates require separate agent trials",
    "lumono.reference_compile_ok/run_ok track canonical reference snippets only, not an independent agent's first-compile success",
    "runtime timings include process startup and are sensitive to host load",
]


def rough_tokens(src):
    return len(TOKEN_RE.findall(src))


def py_tokens(src):
    skip = {tokenize.ENCODING, tokenize.ENDMARKER, tokenize.NEWLINE,
            tokenize.NL, tokenize.INDENT, tokenize.DEDENT, tokenize.COMMENT}
    n = 0
    for tok in tokenize.generate_tokens(StringIO(src).readline):
        if tok.type not in skip:
            n += 1
    return n


def text_tokens(text):
    return len(TEXT_TOKEN_RE.findall(text))


def edit_stats(before, after):
    a = TOKEN_RE.findall(before)
    b = TOKEN_RE.findall(after)
    matcher = difflib.SequenceMatcher(None, a, b)
    added = 0
    removed = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed += i2 - i1
        if tag in ("replace", "insert"):
            added += j2 - j1
    return {
        "before_tokens": len(a),
        "after_tokens": len(b),
        "added_tokens": added,
        "removed_tokens": removed,
        "edit_tokens": added + removed,
        "token_method": "regex token diff estimate (same estimator for both languages)",
    }


def source_stats(language, files):
    lines = 0
    chars = 0
    byte_count = 0
    tokens = 0
    for src in files.values():
        lines += len(src.splitlines())
        chars += len(src)
        byte_count += len(src.encode("utf-8"))
        tokens += py_tokens(src) if language == "Python" else rough_tokens(src)
    return {
        "files": sorted(files.keys()),
        "lines": lines,
        "chars": chars,
        "bytes": byte_count,
        "tokens": tokens,
        "token_method": "stdlib tokenize" if language == "Python" else "regex estimate",
    }


def timed(cmd, runs=3):
    vals = []
    last = None
    for _ in range(runs):
        t0 = time.perf_counter()
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        vals.append(time.perf_counter() - t0)
        last = r
        if r.returncode != 0:
            return None, r.returncode, (r.stdout or "") + (r.stderr or "")
    return statistics.median(vals) * 1000.0, 0, ""


def write_files(base, files):
    paths = {}
    for name, src in files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(src, encoding="utf-8")
        paths[name] = p
    return paths


def lumono_compile_and_run(td, files, entry, out_name, runs):
    base = td / "lumono"
    paths = write_files(base, files)
    exe = base / out_name
    lumoc = ROOT / "lumoc.exe"
    runtime = ROOT / "runtime.lum"
    if not lumoc.exists():
        return {"status": "skipped", "reason": "lumoc.exe missing"}
    compile_ms, rc, err = timed([str(lumoc), str(paths[entry]), str(exe), str(runtime)], runs=1)
    if rc != 0:
        return {"status": "compile_failed", "exit_code": rc, "feedback": err[:400]}
    run = subprocess.run([str(exe)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    run_ms, rc2, err2 = timed([str(exe)], runs=runs)
    if rc2 != 0:
        return {"status": "run_failed", "exit_code": rc2, "feedback": err2[:400]}
    return {
        "status": "ok",
        "compile_ms": compile_ms,
        "run_ms": run_ms,
        "output": run.stdout.strip(),
        "exit_code": run.returncode,
    }


def python_run(td, files, entry, runs):
    base = td / "python"
    paths = write_files(base, files)
    proc = subprocess.run([sys.executable, str(paths[entry])], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        return {"status": "run_failed", "exit_code": proc.returncode,
                "feedback": (proc.stdout or "") + (proc.stderr or "")}
    run_ms, rc, err = timed([sys.executable, str(paths[entry])], runs=runs)
    if rc != 0:
        return {"status": "run_failed", "exit_code": rc, "feedback": err[:400]}
    return {"status": "ok", "run_ms": run_ms, "output": proc.stdout.strip(), "exit_code": proc.returncode}


def c_compile_and_run(td, src, runs):
    cc = shutil.which("gcc") or shutil.which("clang")
    if not cc:
        return {"status": "skipped", "reason": "no gcc/clang in environment"}
    base = td / "c"
    p = write_files(base, {"bench.c": src})["bench.c"]
    exe = base / "bench_c.exe"
    compile_ms, rc, err = timed([cc, "-O2", str(p), "-o", str(exe)], runs=1)
    if rc != 0:
        return {"status": "compile_failed", "exit_code": rc, "feedback": err[:400]}
    proc = subprocess.run([str(exe)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    run_ms, rc2, err2 = timed([str(exe)], runs=runs)
    if rc2 != 0:
        return {"status": "run_failed", "exit_code": rc2, "feedback": err2[:400]}
    return {"status": "ok", "compile_ms": compile_ms, "run_ms": run_ms,
            "output": proc.stdout.strip(), "exit_code": proc.returncode}


def kotlin_compile_and_run(td, src, runs):
    kotlinc = shutil.which("kotlinc")
    java = shutil.which("java")
    if not kotlinc or not java:
        return {"status": "skipped", "reason": "kotlinc/java not in environment"}
    base = td / "kotlin"
    p = write_files(base, {"bench.kt": src})["bench.kt"]
    jar = base / "bench.jar"
    compile_ms, rc, err = timed([kotlinc, str(p), "-include-runtime", "-d", str(jar)], runs=1)
    if rc != 0:
        return {"status": "compile_failed", "exit_code": rc, "feedback": err[:400]}
    proc = subprocess.run([java, "-jar", str(jar)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace")
    run_ms, rc2, err2 = timed([java, "-jar", str(jar)], runs=runs)
    if rc2 != 0:
        return {"status": "run_failed", "exit_code": rc2, "feedback": err2[:400]}
    return {"status": "ok", "compile_ms": compile_ms, "run_ms": run_ms,
            "output": proc.stdout.strip(), "exit_code": proc.returncode}


def syntax_error_feedback(td, runs_unused=None):
    result = {}
    lumoc = ROOT / "lumoc.exe"
    runtime = ROOT / "runtime.lum"
    if lumoc.exists():
        base = td / "syntax_lumono"
        p = write_files(base, {"bad.lum": LUMONO_SYNTAX_ERROR})["bad.lum"]
        r = subprocess.run([str(lumoc), str(p), str(base / "bad.exe"), str(runtime)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        text = ((r.stdout or "") + (r.stderr or "")).strip()
        result["Lumono"] = {
            "status": "diagnostic" if r.returncode != 0 else "unexpected_success",
            "exit_code": r.returncode,
            "feedback_chars": len(text),
            "feedback_tokens": text_tokens(text),
            "feedback": text[:400],
        }
    else:
        result["Lumono"] = {"status": "skipped", "reason": "lumoc.exe missing"}
    base = td / "syntax_python"
    p = write_files(base, {"bad.py": PYTHON_SYNTAX_ERROR})["bad.py"]
    r = subprocess.run([sys.executable, str(p)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    text = ((r.stdout or "") + (r.stderr or "")).strip()
    result["Python"] = {
        "status": "diagnostic" if r.returncode != 0 else "unexpected_success",
        "exit_code": r.returncode,
        "feedback_chars": len(text),
        "feedback_tokens": text_tokens(text),
        "feedback": text[:400],
    }
    return result


def repair_trial(agent_cmd, max_rounds):
    """Run an external agent command repeatedly on a small Lumono bug until it compiles and prints 2."""
    if not agent_cmd:
        return {"status": "unmeasured", "rounds": 0,
                "reason": "no --agent-cmd supplied; pass a JSON command list to run a real agent trial"}
    try:
        if agent_cmd.lstrip().startswith("["):
            cmd = json.loads(agent_cmd)
        else:
            cmd = shlex.split(agent_cmd)
    except (ValueError, TypeError) as exc:
        return {"status": "invalid_agent_cmd", "rounds": 0, "reason": str(exc)}
    if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) for x in cmd):
        return {"status": "invalid_agent_cmd", "rounds": 0, "reason": "command must be a non-empty string list"}
    lumoc = ROOT / "lumoc.exe"
    runtime = ROOT / "runtime.lum"
    if not lumoc.exists():
        return {"status": "skipped", "rounds": 0, "reason": "lumoc.exe missing"}

    with tempfile.TemporaryDirectory() as td_name:
        td = Path(td_name)
        target = td / "even_count.lum"
        prompt = td / "prompt.md"
        exe = td / "trial.exe"
        target.write_text(
            LUMONO_FIX_BEFORE + "\nfn main() { print(even_count([1, 2, 3, 4])) }\n",
            encoding="utf-8",
        )
        prompt.write_text(
            "Fix even_count in the target file so it counts even numbers. "
            "Expected output when run: 2. Compile with: lumoc.exe even_count.lum trial.exe runtime.lum\n",
            encoding="utf-8",
        )

        def check():
            comp = subprocess.run(
                [str(lumoc), str(target), str(exe), str(runtime)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            diag = (comp.stdout or "") + (comp.stderr or "")
            if comp.returncode != 0 or not exe.exists():
                return False, diag, None
            run = subprocess.run(
                [str(exe)], capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            return run.returncode == 0 and run.stdout.strip() == "2", diag, run.stdout

        ok, diag, out = check()
        round_log = []
        if ok:
            return {"status": "already_passing", "rounds": 0, "round_log": round_log}
        for rnd in range(1, max_rounds + 1):
            try:
                agent = subprocess.run(
                    cmd + [str(target), str(prompt), str(rnd)],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                )
            except Exception as exc:
                return {"status": "agent_error", "rounds": len(round_log), "round_log": round_log,
                        "reason": repr(exc)}
            ok, diag, out = check()
            round_log.append({
                "round": rnd,
                "agent_rc": agent.returncode,
                "compile_run_ok": ok,
                "output": out.strip() if out is not None else None,
                "diagnostic_tokens": text_tokens(diag),
            })
            if ok:
                return {"status": "fixed", "rounds": rnd, "round_log": round_log}
        return {"status": "unfixed", "rounds": max_rounds, "round_log": round_log}


def collect_docs():
    docs = {}
    for name in DOC_FILES:
        p = ROOT / name
        if not p.is_file():
            docs[name] = {"status": "missing"}
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        docs[name] = {
            "bytes": len(text.encode("utf-8")),
            "tokens": text_tokens(text),
            "method": "regex estimate over raw documentation text",
        }
    return docs


def collect(runs=3, agent_cmd=None, max_rounds=3):
    tasks = {}
    with tempfile.TemporaryDirectory() as td_name:
        td = Path(td_name)

        micro_code = {
            "Lumono": source_stats("Lumono", {"main.lum": LUMONO}),
            "Python": source_stats("Python", {"main.py": PYTHON}),
            "C": source_stats("C", {"main.c": C}),
            "Kotlin": source_stats("Kotlin", {"main.kt": KOTLIN}),
        }
        micro_runs = {
            "Lumono": lumono_compile_and_run(td, {"main.lum": LUMONO}, "main.lum", "bench.exe", runs),
            "Python": python_run(td, {"main.py": PYTHON}, "main.py", runs),
            "C": c_compile_and_run(td, C, runs),
            "Kotlin": kotlin_compile_and_run(td, KOTLIN, runs),
        }
        tasks["micro"] = {"code": micro_code, "runtime": micro_runs}

        multi_code = {
            "Lumono": source_stats("Lumono", {"util.lum": LUMONO_UTIL, "main.lum": LUMONO_MAIN}),
            "Python": source_stats("Python", {"util.py": PYTHON_UTIL, "main.py": PYTHON_MAIN}),
        }
        multi_runs = {
            "Lumono": lumono_compile_and_run(td, {"util.lum": LUMONO_UTIL, "main.lum": LUMONO_MAIN},
                                             "main.lum", "multi.exe", runs),
            "Python": python_run(td, {"util.py": PYTHON_UTIL, "main.py": PYTHON_MAIN}, "main.py", runs),
        }
        tasks["multi_file"] = {"code": multi_code, "runtime": multi_runs}

        comp_code = {
            "Lumono": source_stats("Lumono", {"sum_even_squares.lum": LUMONO_COMPLETION}),
            "Python": source_stats("Python", {"sum_even_squares.py": PYTHON_COMPLETION}),
        }
        comp_runs = {
            "Lumono": lumono_compile_and_run(
                td, {"sum_even_squares.lum": LUMONO_COMPLETION + LUMONO_COMPLETION_HARNESS},
                "sum_even_squares.lum", "completion.exe", runs,
            ),
            "Python": python_run(
                td, {"sum_even_squares.py": PYTHON_COMPLETION + PYTHON_COMPLETION_HARNESS},
                "sum_even_squares.py", runs,
            ),
        }
        tasks["completion"] = {
            "scope": "solution function tokens only; harness appended for execution",
            "code": comp_code,
            "runtime": comp_runs,
        }

        tasks["bugfix"] = {
            "scope": "token-level edit footprint of a small helper fix; no repair-round simulation",
            "Lumono": edit_stats(LUMONO_FIX_BEFORE, LUMONO_FIX_AFTER),
            "Python": edit_stats(PYTHON_FIX_BEFORE, PYTHON_FIX_AFTER),
        }

        tasks["syntax_error"] = syntax_error_feedback(td)

    reference = []
    for task_name in ("micro", "multi_file", "completion"):
        rt = tasks[task_name]["runtime"]["Lumono"]
        ok = rt.get("status") == "ok"
        reference.append({
            "task": task_name,
            "status": rt.get("status"),
            "compile_ok": ok,
            "run_ok": ok and rt.get("exit_code") == 0,
        })
    lumono_summary = {
        "note": "canonical reference snippets only; not an independent agent first-compile trial",
        "reference_programs": len(reference),
        "reference_compile_ok": sum(1 for r in reference if r["compile_ok"]),
        "reference_run_ok": sum(1 for r in reference if r["run_ok"]),
        "reference": reference,
    }
    return {
        "format": 1,
        "tasks": tasks,
        "lumono": lumono_summary,
        "repair_trial": repair_trial(agent_cmd, max_rounds),
        "docs": collect_docs(),
        "limitations": LIMITATIONS,
    }


def print_human(data):
    for task_name in ("micro", "multi_file", "completion"):
        print(f"== {task_name} source footprint ==")
        if "scope" in data["tasks"][task_name]:
            print("scope: " + data["tasks"][task_name]["scope"])
        for lang, st in sorted(data["tasks"][task_name]["code"].items()):
            files = ",".join(st["files"])
            print(f"{lang:7} files={files} lines={st['lines']:2} chars={st['chars']:4} "
                  f"bytes={st['bytes']:4} tokens={st['tokens']:3} ({st['token_method']})")
        print(f"== {task_name} runtime (available toolchains only) ==")
        for lang, rt in sorted(data["tasks"][task_name]["runtime"].items()):
            if rt.get("status") != "ok":
                print(f"{lang:7} {rt.get('status')}: {rt.get('reason') or rt.get('feedback', '')[:120]}")
                continue
            parts = []
            if "compile_ms" in rt:
                parts.append(f"compile={rt['compile_ms']:.1f}ms")
            parts.append(f"run={rt['run_ms']:.1f}ms")
            parts.append(f"output={rt['output']!r}")
            print(f"{lang:7} " + " ".join(parts))
    print("== syntax_error diagnostic feedback (proxy, not repair-round count) ==")
    for lang, st in sorted(data["tasks"]["syntax_error"].items()):
        if st.get("status") != "diagnostic":
            print(f"{lang:7} {st.get('status')}: {st.get('reason') or st.get('feedback', '')[:120]}")
        else:
            print(f"{lang:7} exit={st['exit_code']} chars={st['feedback_chars']} "
                  f"tokens={st['feedback_tokens']} (regex estimate)")
    print("== bugfix edit footprint (proxy, not repair-round count) ==")
    for lang in ("Lumono", "Python"):
        st = data["tasks"]["bugfix"][lang]
        print(f"{lang:7} before={st['before_tokens']} after={st['after_tokens']} "
              f"added={st['added_tokens']} removed={st['removed_tokens']} "
              f"edit={st['edit_tokens']} ({st['token_method']})")
    ls = data["lumono"]
    print(f"== Lumono reference snippets == compile_ok={ls['reference_compile_ok']}/{ls['reference_programs']} "
          f"run_ok={ls['reference_run_ok']}/{ls['reference_programs']} "
          f"({ls['note']})")
    rt = data["repair_trial"]
    if rt.get("status") == "unmeasured":
        print(f"== repair trial == unmeasured ({rt.get('reason')})")
    else:
        print(f"== repair trial == status={rt.get('status')} rounds={rt.get('rounds')}")
    print("== documentation token cost (regex estimate over raw text) ==")
    for name, st in data["docs"].items():
        if st.get("status") == "missing":
            print(f"{name}: missing")
        else:
            print(f"{name}: bytes={st['bytes']} tokens={st['tokens']}")
    print("Limitations: " + "; ".join(data["limitations"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lumono token-efficiency and agent-task benchmark")
    parser.add_argument("--json", action="store_true", help="print one machine-readable JSON object")
    parser.add_argument("--runs", type=int, default=3, help="timing repetitions (default 3)")
    parser.add_argument("--agent-cmd", help="JSON command list for an external fixer agent; receives target_file prompt_file round")
    parser.add_argument("--max-rounds", type=int, default=3, help="maximum repair trial rounds (default 3)")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be >= 1")
    data = collect(runs=args.runs, agent_cmd=args.agent_cmd, max_rounds=args.max_rounds)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        print_human(data)


if __name__ == "__main__":
    main()
