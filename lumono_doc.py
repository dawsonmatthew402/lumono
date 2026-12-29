#!/usr/bin/env python3
"""Standalone Lumono API documentation extractor using `lumoc --emit-ast`.

Extracts exported (or `--all`) top-level function/class/val/var signatures from
pre-rename AST nodes and source header spans. Read-only and deterministic.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

_PARAM_PREFIX = re.compile(r"^\$f\d+_")
_MOD_PREFIX = re.compile(r"^__m\d+_")


def clean_param_name(p):
    if isinstance(p, str):
        return _PARAM_PREFIX.sub("", p)
    return str(p)


def header_signature(line_text, col, kind):
    start = max(0, col - 1)
    sub = line_text[start:] if start < len(line_text) else line_text.strip()
    # Find first top-level delimiter ('{' for fn/class, '=' for val/var) outside strings/parens/brackets.
    depth = 0
    in_str = False
    esc = False
    end = len(sub)
    stop_char = "=" if kind in ("val", "var") else "{"
    i = 0
    while i < len(sub):
        ch = sub[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "/" and i + 1 < len(sub) and sub[i + 1] == "/":
                end = i
                break
            elif ch in "([":
                depth += 1
            elif ch in ")]":
                if depth > 0:
                    depth -= 1
            elif ch == stop_char and depth == 0:
                end = i
                break
        i += 1
    sig = sub[:end].strip()
    if kind in ("fn", "method"):
        if sig.startswith("export fn "):
            sig = sig[len("export "):]
        elif sig.startswith("export "):
            sig = sig[len("export "):]
        if not sig.startswith("fn "):
            sig = "fn " + sig
    elif kind in ("val", "var"):
        if sig.startswith("export "):
            sig = sig[len("export "):]
    return " ".join(sig.split())


def extract_module_symbols(mod, source_lines, include_all):
    export_map = {}
    for e in mod.get("exports", []):
        if isinstance(e, list) and len(e) >= 2 and isinstance(e[0], str) and isinstance(e[1], str):
            export_map[e[1]] = e[0]
            export_map.setdefault(e[0], e[0])
        elif isinstance(e, str):
            export_map.setdefault(e, e)

    symbols = []
    for d in mod.get("decls", []):
        if not (isinstance(d, dict) and set(d.keys()) == {"k", "s", "f"}):
            continue
        k = d["k"]
        if k not in ("fn", "class", "val", "var"):
            continue
        f = d["f"]
        if not f or not isinstance(f[0], str):
            continue
        raw_name = f[0]
        is_exp = raw_name in export_map
        if not is_exp and not include_all:
            continue
        name = export_map[raw_name] if is_exp else _MOD_PREFIX.sub("", raw_name)
        s = d["s"]
        line_no, col = s[0], s[1]
        line_text = source_lines[line_no - 1] if 1 <= line_no <= len(source_lines) else ""
        sig = header_signature(line_text, col, k)
        sym = {
            "name": name,
            "kind": k,
            "exported": is_exp,
            "signature": sig,
            "span": [s[0], s[1], s[2]],
        }
        if k == "fn":
            params = f[1] if len(f) > 1 and isinstance(f[1], list) else []
            sym["params"] = [clean_param_name(p) for p in params]
        elif k == "class":
            fields = f[2] if len(f) > 2 and isinstance(f[2], list) else []
            sym["fields"] = [x for x in fields if isinstance(x, str)]
            methods = []
            mlist = f[3] if len(f) > 3 and isinstance(f[3], list) else []
            for m in mlist:
                if isinstance(m, dict) and m.get("k") == "method" and m.get("f"):
                    ms = m["s"]
                    mf = m["f"]
                    mline = source_lines[ms[0] - 1] if 1 <= ms[0] <= len(source_lines) else ""
                    mparams = mf[1] if len(mf) > 1 and isinstance(mf[1], list) else []
                    methods.append({
                        "name": mf[0],
                        "signature": header_signature(mline, ms[1], "method"),
                        "params": [clean_param_name(p) for p in mparams],
                        "span": [ms[0], ms[1], ms[2]],
                    })
            sym["methods"] = methods
        symbols.append(sym)
    return symbols


def extract_docs(source_path, lumoc_bin, include_all=False):
    try:
        proc = subprocess.run(
            [str(lumoc_bin), "--emit-ast", str(source_path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"--emit-ast failed: {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip().splitlines()
        msg = detail[0] if detail else f"exit {proc.returncode}"
        raise RuntimeError(f"--emit-ast failed for {source_path}: {msg[:200]}")
    try:
        doc = json.loads(proc.stdout)
    except ValueError as exc:
        raise RuntimeError(f"--emit-ast produced invalid JSON: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("format") != "lumono-ast-v1":
        raise RuntimeError("--emit-ast returned unexpected schema format")

    raw_src = Path(source_path).read_bytes().decode("utf-8")
    if raw_src.startswith("\ufeff"):
        raw_src = raw_src[1:]
    norm = raw_src.replace("\r\n", "\n").replace("\r", "\n")
    entry_lines = norm.split("\n")

    out_modules = []
    for m in doc.get("modules", []):
        mpath = Path(m["path"])
        try:
            mtext = mpath.read_bytes().decode("utf-8")
            if mtext.startswith("\ufeff"):
                mtext = mtext[1:]
            mlines = mtext.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        except (OSError, UnicodeDecodeError):
            mlines = entry_lines if m.get("is_entry") else []
        syms = extract_module_symbols(m, mlines, include_all)
        if syms:
            out_modules.append({
                "path": m["path"],
                "is_entry": bool(m.get("is_entry")),
                "symbols": syms,
            })
    return {
        "format": "lumono-doc-v1",
        "entry": doc.get("entry", str(source_path)),
        "modules": out_modules,
    }


def render_markdown(data):
    out = ["# API Reference", ""]
    for m in data["modules"]:
        out.append(f"## Module `{m['path']}`")
        out.append("")
        for s in m["symbols"]:
            tag = "" if s["exported"] else " (internal)"
            out.append(f"- `{s['signature']}`{tag} — line {s['span'][0]}")
            if s["kind"] == "class":
                if s["fields"]:
                    fields = ", ".join(f"`{f}`" for f in s["fields"])
                    out.append(f"  - Fields: {fields}")
                for meth in s["methods"]:
                    out.append(f"  - Method `{meth['signature']}` — line {meth['span'][0]}")
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Extract Lumono API docs from lumoc --emit-ast")
    parser.add_argument("input", help="input .lum entry file")
    parser.add_argument("--json", action="store_true", help="emit JSON (lumono-doc-v1) instead of Markdown")
    parser.add_argument("--all", action="store_true", help="include non-exported top-level symbols")
    parser.add_argument("--lumoc", default=None, help="path to lumoc executable")
    args = parser.parse_args(argv)

    p = Path(args.input)
    if not p.is_file():
        print(f"docgen error: input file not found: {p}", file=sys.stderr)
        return 2
    lumoc_bin = args.lumoc or shutil.which("lumoc") or str(Path(__file__).resolve().with_name("lumoc.exe"))
    if not Path(lumoc_bin).is_file():
        print(f"docgen error: lumoc executable not found: {lumoc_bin}", file=sys.stderr)
        return 2
    try:
        data = extract_docs(p, lumoc_bin, include_all=args.all)
    except (RuntimeError, OSError, UnicodeDecodeError) as exc:
        print(f"docgen error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        sys.stdout.buffer.write((json.dumps(data, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8"))
    else:
        sys.stdout.buffer.write(render_markdown(data).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
