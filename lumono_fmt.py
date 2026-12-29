#!/usr/bin/env python3
"""Conservative line-based Lumono formatter.

Normalizes line endings, trailing whitespace, final newline, and indentation
from brace depth. It never joins or splits statements and preserves line-level
strings/comments and a leading UTF-8 BOM.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def scan_line(line, in_string):
    depth = 0
    escaped = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        else:
            if ch == '"':
                in_string = True
            elif ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                break
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        i += 1
    return depth, in_string


def format_text(text):
    has_bom = text.startswith("\ufeff")
    if has_bom:
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    out = []
    depth = 0
    in_string = False
    for raw in lines:
        if in_string:
            out.append(raw)
            _, in_string = scan_line(raw, True)
            continue
        stripped = raw.strip()
        if stripped == "":
            out.append("")
            continue
        net, next_in_string = scan_line(raw, False)
        effective = depth
        if stripped.startswith("}") and effective > 0:
            effective -= 1
        body = raw.lstrip() if next_in_string else stripped
        out.append("  " * effective + body)
        depth = max(0, depth + net)
        in_string = next_in_string
    while out and out[-1] == "":
        out.pop()
    if not out:
        return "\ufeff\n" if has_bom else ""
    body = "\n".join(out) + "\n"
    return "\ufeff" + body if has_bom else body


class AstReflowError(Exception):
    pass


def _collect_reflow_spans(doc, orig_lines):
    spans = []

    def walk(v):
        if isinstance(v, dict):
            if set(v.keys()) == {"k", "s", "f"}:
                k = v["k"]
                s = v["s"]
                if k in ("call", "mcall", "list", "map", "index", "fn", "method") and isinstance(s, list) and s[0] >= 1:
                    sl, sc = s[0], s[1]
                    if sl <= len(orig_lines):
                        ltxt = orig_lines[sl - 1]
                        if '"' not in ltxt and "//" not in ltxt:
                            start_col = max(0, sc - 1)
                            open_idx = -1
                            for ci in range(start_col, len(ltxt)):
                                if ltxt[ci] in "([{":
                                    open_idx = ci
                                    break
                            if open_idx >= 0:
                                stack = []
                                el = -1
                                bad = False
                                for r in range(sl, len(orig_lines) + 1):
                                    row = orig_lines[r - 1]
                                    if '"' in row or "//" in row:
                                        bad = True
                                        break
                                    for ch in row:
                                        if ch in "([{":
                                            stack.append(ch)
                                        elif ch in ")]}":
                                            if stack and ((stack[-1] == "(" and ch == ")") or (stack[-1] == "[" and ch == "]") or (stack[-1] == "{" and ch == "}")):
                                                stack.pop()
                                            if not stack:
                                                el = r
                                                break
                                    if el >= 0:
                                        break
                                if not bad and el > sl and el <= len(orig_lines):
                                    spans.append((sl, el))
            for val in v.values():
                walk(val)
        elif isinstance(v, list):
            for item in v:
                walk(item)

    walk(doc)
    spans = sorted(set(spans), key=lambda p: (p[0], -p[1]))
    return spans


def format_text_ast(text, source_path, lumoc_bin):
    """Opt-in AST-assisted continuation indentation layered on top of format_text.

    Only touches multi-line call/method/list/map/index spans and function/method parameter lists that contain no string
    literals (`"`) and no line comments (`//`) on any line of the span. Default
    format_text behavior and output bytes are unchanged when this is not called.
    """
    try:
        proc = subprocess.run(
            [str(lumoc_bin), "--emit-ast", str(source_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AstReflowError(f"--emit-ast failed: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = detail[0] if detail else f"exit {proc.returncode}"
        raise AstReflowError(f"--emit-ast failed for {source_path}: {msg[:200]}")
    try:
        doc = json.loads(proc.stdout)
    except ValueError as exc:
        raise AstReflowError(f"--emit-ast produced invalid JSON: {exc}") from exc

    norm_src = text
    if norm_src.startswith("\ufeff"):
        norm_src = norm_src[1:]
    norm_src = norm_src.replace("\r\n", "\n").replace("\r", "\n")
    orig_lines = norm_src.split("\n")

    base = format_text(text)
    lines = base.split("\n")
    spans = _collect_reflow_spans(doc, orig_lines)

    for sl, el in spans:
        if sl - 1 >= len(lines) or el - 1 >= len(lines):
            continue
        sl_line = lines[sl - 1]
        sl_stripped = sl_line.lstrip(" ")
        if sl_stripped == "" or sl_stripped.startswith("}"):
            continue
        bad = False
        for r in range(sl, el + 1):
            if '"' in orig_lines[r - 1] or "//" in orig_lines[r - 1]:
                bad = True
                break
        if bad:
            continue
        base_indent = len(sl_line) - len(sl_stripped)
        d = 0
        for ln in range(sl + 1, el + 1):
            cur = lines[ln - 1]
            st = cur.strip()
            if st != "":
                line_net = sum(1 for ch in st if ch in "([{") - sum(1 for ch in st if ch in ")]}")
                if st[0] in ")]}":
                    target = base_indent + 2 * max(0, d)
                else:
                    target = base_indent + 2 * (max(0, d) + 1)
                lines[ln - 1] = " " * target + st
                d = max(0, d + line_net)
    return "\n".join(lines)


def expand_files(names):
    out = []
    for name in names:
        p = Path(name)
        if p.is_dir():
            out.extend(sorted(x for x in p.rglob("*.lum") if x.is_file()))
        else:
            out.append(p)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Conservative Lumono source formatter")
    parser.add_argument("files", nargs="+")
    parser.add_argument("--check", action="store_true", help="exit non-zero if formatting would change a file")
    parser.add_argument("--write", action="store_true", help="rewrite files in place")
    parser.add_argument("--ast-reflow", action="store_true", help="opt-in AST-assisted indentation of safe multi-line expression continuations via lumoc --emit-ast")
    parser.add_argument("--lumoc", default=None, help="path to lumoc executable for --ast-reflow (default: PATH lumoc or sibling lumoc.exe)")
    args = parser.parse_args(argv)
    if args.check and args.write:
        print("formatter error: --check and --write cannot be combined", file=sys.stderr)
        return 2
    if args.ast_reflow and "-" in args.files:
        print("formatter error: --ast-reflow cannot be used with stdin '-'", file=sys.stderr)
        return 2
    lumoc_bin = None
    if args.ast_reflow:
        lumoc_bin = args.lumoc or shutil.which("lumoc") or str(Path(__file__).resolve().with_name("lumoc.exe"))
        if not Path(lumoc_bin).is_file():
            print(f"formatter error: lumoc executable not found for --ast-reflow: {lumoc_bin}", file=sys.stderr)
            return 2
    if "-" in args.files:
        if args.write:
            print("formatter error: --write cannot be used with stdin", file=sys.stderr)
            return 2
        if len(args.files) != 1:
            print("formatter error: stdin '-' must be the only input", file=sys.stderr)
            return 2
        try:
            original = sys.stdin.buffer.read().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"formatter error: invalid UTF-8 input on stdin: {exc}", file=sys.stderr)
            return 2
        formatted = format_text(original)
        if args.check:
            if formatted != original:
                print("needs formatting: <stdin>")
                return 1
            return 0
        sys.stdout.buffer.write(formatted.encode("utf-8"))
        return 0
    if not args.check and not args.write:
        if len(args.files) != 1 or Path(args.files[0]).is_dir():
            print("formatter error: stdout mode accepts exactly one file", file=sys.stderr)
            return 2
    targets = expand_files(args.files) if (args.check or args.write) else [Path(args.files[0])]
    failed = False
    for p in targets:
        try:
            original = p.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"formatter error: {exc}", file=sys.stderr)
            return 2
        if args.ast_reflow:
            try:
                formatted = format_text_ast(original, p, lumoc_bin)
            except AstReflowError as exc:
                print(f"formatter error: {exc}", file=sys.stderr)
                return 2
        else:
            formatted = format_text(original)
        if args.check:
            if formatted != original:
                print(f"needs formatting: {p}")
                failed = True
        elif args.write:
            if formatted != original:
                p.write_text(formatted, encoding="utf-8", newline="\n")
                print(f"formatted: {p}")
        else:
            sys.stdout.buffer.write(formatted.encode("utf-8"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
