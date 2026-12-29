#!/usr/bin/env python3
"""Run lumoc and expose its coded diagnostics as JSON.

The wrapper is intentionally additive: lumoc's text contract is unchanged.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
COMPILE_RE = re.compile(r"^compile error \[([^\]]+)\]: (.*?)(?: \(line (\d+)\))?(?: \(col (\d+)\))?(?: \(width (\d+)\))?$")
TYPE_RE = re.compile(r"^type (warning|error) \[([^\]]+)\]: (.*?)(?: \(line (\d+)\))?(?: \(col (\d+)\))?(?: \(width (\d+)\))?$")
RUNTIME_RE = re.compile(r"^runtime error \[([^\]]+)\]: (.*?)(?: \(line (\d+)\))?(?: \(col (\d+)\))?(?: \(width (\d+)\))?$")


def parse_lines(lines, exit_code):
    diagnostics = []
    output = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            continue
        m = COMPILE_RE.match(line)
        if m:
            diagnostics.append({
                "kind": "compile",
                "severity": "error",
                "code": m.group(1),
                "message": m.group(2),
                "line": int(m.group(3)) if m.group(3) else None,
                "column": int(m.group(4)) if m.group(4) else None,
                "width": int(m.group(5)) if m.group(5) else None,
            })
            continue
        m = TYPE_RE.match(line)
        if m:
            diagnostics.append({
                "kind": "type",
                "severity": m.group(1),
                "code": m.group(2),
                "message": m.group(3),
                "line": int(m.group(4)) if m.group(4) else None,
                "column": int(m.group(5)) if m.group(5) else None,
                "width": int(m.group(6)) if m.group(6) else None,
            })
            continue
        m = RUNTIME_RE.match(line)
        if m:
            diagnostics.append({
                "kind": "runtime",
                "severity": "error",
                "code": m.group(1),
                "message": m.group(2),
                "line": int(m.group(3)) if m.group(3) else None,
                "column": int(m.group(4)) if m.group(4) else None,
                "width": int(m.group(5)) if m.group(5) else None,
            })
            continue
        output.append(line)
    return {"exit_code": exit_code, "diagnostics": diagnostics, "output": output}

VALUE_OPTS = {
    "-o", "--target", "--runtime", "--jni", "--package", "--registry",
    "--target-info", "--module-cache", "--module-interface-cache",
    "--module-cache-key", "--compiler",
}


def source_for(args):
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in VALUE_OPTS:
            i += 2
            continue
        if arg.startswith("-"):
            i += 1
            continue
        if arg.endswith(".lum") and Path(arg).is_file():
            return Path(arg)
        return None
    return None


def attach_context(payload, source):
    if source is None:
        return
    try:
        lines = source.read_text(encoding="utf-8-sig").splitlines()
    except Exception:
        return
    for item in payload["diagnostics"]:
        line = item.get("line")
        if isinstance(line, int) and 1 <= line <= len(lines):
            item["source_line"] = lines[line - 1]
            column = item.get("column")
            if isinstance(column, int) and column > 0:
                width = item.get("width")
                carets = width if isinstance(width, int) and width > 0 else 1
                item["source_caret"] = " " * (column - 1) + "^" * carets


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    compiler = SCRIPT_DIR / "lumoc.exe"
    json_lines = False
    context = False
    while args:
        if len(args) >= 2 and args[0] == "--compiler":
            compiler = Path(args[1])
            args = args[2:]
        elif args[0] == "--json-lines":
            json_lines = True
            args = args[1:]
        elif args[0] == "--context":
            context = True
            args = args[1:]
        else:
            break
    if not args:
        print("usage: python lumono_diag.py [--compiler PATH] <lumoc args...>", file=sys.stderr)
        return 2
    if not compiler.is_file():
        print(f"diagnostic wrapper error: compiler not found: {compiler}", file=sys.stderr)
        return 2
    result = subprocess.run(
        [str(compiler), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    lines = (result.stdout + result.stderr).splitlines()
    payload = parse_lines(lines, result.returncode)
    payload["compiler"] = str(compiler)
    if context:
        attach_context(payload, source_for(args))
    if json_lines:
        for item in payload["diagnostics"]:
            print(json.dumps(item, ensure_ascii=False))
        print(json.dumps({
            "exit_code": payload["exit_code"],
            "diagnostic_count": len(payload["diagnostics"]),
            "output": payload["output"],
            "compiler": payload["compiler"],
        }, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
