# Lumono Tooling

Status: **JSON diagnostic wrapper (including JSON Lines mode and source-line context), native `lumoc --diagnostics=json` and `--emit-ast` channels, and conservative formatter with opt-in `--ast-reflow` implemented**; LSP, debugger, and full expression reflow remain planned.

## Conservative Formatter

`lumono_fmt.py` normalizes line endings, trailing whitespace (outside multi-line string literals), the final newline, and indentation derived from brace depth while preserving strings, comments, and statement boundaries. Multi-line string content is byte-preserved: lines that start inside a multi-line string are emitted verbatim, and a line that opens an unclosed multi-line string is only re-indented before the opening quote (`raw.lstrip()`) so trailing spaces/tabs inside the string on that line are never stripped (Task 32). With `--check` or `--write`, directory arguments are expanded recursively to `.lum` files. A leading UTF-8 BOM is preserved byte-identically in both file modes (`--check`/`--write`) and stdin mode (Task 40), so `--write` never silently strips a BOM and file/stdin `--check` agree. File inputs are read via raw `read_bytes().decode("utf-8")` (no `read_text` universal-newline translation) and stdin inputs are compared before any pre-normalization, so CRLF or lone-CR line endings are treated as formatting differences by both `--check` (exit `1` before write) and `--write` (rewrites to LF; post-write file/stdin `--check` exit `0` and repeated `--write` is byte-idempotent), matching stdout mode's LF output and the documented line-ending normalization (Task 48).

```bat
python lumono_fmt.py --check src\main.lum
python lumono_fmt.py --write src\main.lum
python lumono_fmt.py src\main.lum
python lumono_fmt.py -
```

`--check` exits `0` when already formatted, `1` when formatting would change a file (or stdin differs), and `2` on usage, I/O, or UTF-8 decoding errors; `--write` updates in place; stdout mode accepts one file. `-` reads source from stdin and writes formatted source to stdout (or compares it with `--check`; `--write` with stdin is rejected). Non-UTF-8 input files or stdin bytes are rejected with a single `formatter error: ...` line on stderr and exit code `2` (never an uncaught `UnicodeDecodeError` traceback or exit code `1`), without modifying input files or writing partial stdout (Task 37). It does not join/split statements, format comments, or make semantic changes.

### Opt-in AST-assisted continuation indentation (`--ast-reflow`)

Passing `--ast-reflow` (optionally with `--lumoc <path>`, defaulting to `PATH` `lumoc` or `lumoc.exe` next to `lumono_fmt.py`) runs `lumoc --emit-ast` on the original file and layers a conservative continuation-indent pass on top of default `format_text`. It re-indents interior lines of multi-line `call`/`mcall`/`list`/`map`/`index` spans and multi-line `fn`/`method` parameter lists (Task 70 extension — parameter span stops at its matching `)` and never touches body braces, preserving closing-line suffixes such as `): string {` and `) {`) (`s` line:col spans from `--emit-ast`, closing delimiter aligned with the opening line) **only when no line in the span contains `"` or `//`** — so string literals (including multi-line strings) and comments are left exactly as default formatting leaves them. The pass is idempotent and supports stdout, `--check`, and `--write`. It rejects stdin `-`, syntax errors (`--emit-ast` failure), and missing `lumoc` with `formatter error: ...` on stderr and exit code `2` without modifying any file (Task 60). Default invocation without `--ast-reflow` is byte-identical to previous versions.

```bat
python lumono_fmt.py --ast-reflow src\main.lum
python lumono_fmt.py --ast-reflow --check src\main.lum
```

## API Documentation Extractor (`lumono_doc.py`)

`lumono_doc.py` is a standalone, read-only API documentation extractor (Task 62) that drives `lumoc --emit-ast` (Task 59) and combines pre-rename AST declaration nodes with source header spans (`s` line/column) to recover exact type-annotated signatures. By default it documents only exported top-level `fn`, `class`, `val`, and `var` symbols (matching module `exports` `[public_name, internal_name]` pairs so module-mangled declaration names are mapped back to public names); `--all` also includes non-exported top-level symbols with `"exported": false` and original source names (stripping `__mN_` prefixes). Class entries list fields and method signatures.

```bat
python lumono_doc.py src\main.lum
python lumono_doc.py src\main.lum --json
python lumono_doc.py src\main.lum --json --all --lumoc path\to\lumoc.exe
```

`--json` prints a single deterministic JSON object (`format: "lumono-doc-v1"`, `sort_keys=True`, stable module and source declaration order — byte-identical across runs) with `entry` and `modules[]` (`path`, `is_entry`, `symbols[]`). Each symbol has `name`, `kind` (`fn`/`class`/`val`/`var`), `exported`, `signature` (including type annotations), `span` (`[line, col, width]`), plus `params` for functions and `fields`/`methods` for classes. Default output is Markdown on stdout. Errors (input not a file, missing `lumoc`, `--emit-ast` failure/syntax error) print one `docgen error: ...` line on stderr and exit `2` with empty stdout and no tracebacks; source files are never modified. LSP, debugger, and a reusable unit-test framework remain unimplemented.

## Discovery-Based Compiled Test Runner (`lumono_test.py`)

`lumono_test.py` (Task 77) discovers user test files and runs them as compiled native executables without leaving build artifacts in the repository. By default it scans `--dir` (default `.`) non-recursively for `test_*.lum` sorted by filename, or runs the explicit positional `.lum` files passed on the command line. Each test is compiled with `lumoc` into a private temporary directory (`tempfile.mkdtemp`, removed in `finally`) with `--runtime` (default `runtime.lum` next to `lumono_test.py`) and optional `--typecheck`, and executed with `--timeout` seconds (default 20). Both compiler and test executable run with working directory set to the test file's parent directory so `./helper.lum` relative imports work naturally (non-`test_` helpers are not executed as tests).

Statuses per test are `passed` (exit 0), `failed` (non-zero exit code), `timeout` (compile or run timeout, cleanly killed), and `compile_error` (compiler failed or produced no executable). Exit code is `0` only when every test passed (`passed == total` and `total > 0`), `1` if any test failed/timed out/failed to compile, and `2` for usage errors (`--dir` not an existing directory, no `test_*.lum` found, explicit file missing, `--timeout <= 0`, missing `lumoc`/`runtime.lum`), which print one `test runner error: ...` line on stderr with empty stdout. `--json` emits a deterministic JSON report (`sort_keys=True`, no timing fields — byte-identical across repeated runs): `{"total", "passed", "failed", "results": [{"name", "status", "exit_code", "message"}]}` where `failed` counts all non-passing tests. Combine with `lib/testkit.lum` for rich in-test assertions returning `s.exit_code()` from `main()`.

### Function-Level Test Discovery (`--functions`)

Passing `--functions` switches from per-file execution to function-level test discovery over `--emit-ast`. In `--dir` mode it scans `*.lum` files in that directory (or runs explicit positional `.lum` files), extracts each module's exported, zero-argument `test_*` functions (`export fn test_name(): int`) via `lumoc --emit-ast`, and runs each in isolation by compiling a tiny temporary driver that imports the module by relative path (`import "<relpath>" as m`) and calls `m.test_name()`. Original `fn main()` bodies in test modules are never executed, non-exported `test_*` helpers and exported non-`test_*` symbols are ignored, and optional `--match <substr>` filters exported test names (using `--match` without `--functions` exits `2` with `test runner error:`). Contract: `test_*` returns `int` (`0` = pass, non-zero = fail).

Results use names `<file_basename>::<function_name>` sorted by name (with any file-level `compile_error` results for syntax-broken modules sorted alongside; good modules still run) and deterministic JSON byte-identical across runs. Files with zero matching functions are skipped; when zero functions and zero file errors remain, the runner prints `test runner error: no matching exported test_* functions found` and exits `2`. All temporary driver `.lum` files and executables are written to temporary directories outside the test files' own directories (per-drive temp dirs handle cross-drive cases so relative import paths resolve cleanly) and removed in `finally`; source directories are never modified.

```bat
python lumono_test.py --dir tests_user --functions
python lumono_test.py --dir tests_user --functions --match parser --json
```

```bat
python lumono_test.py --dir tests_user
python lumono_test.py --dir tests_user --json --typecheck
python lumono_test.py test_one.lum test_two.lum
```

## JSON Diagnostics Wrapper

`lumono_diag.py` runs the existing text-based `lumoc.exe` and converts coded diagnostics into JSON without changing `lumoc` itself.

```bat
python lumono_diag.py tests\typecheck\error.lum -o build\error.exe --typecheck=error
python lumono_diag.py --compiler path\to\lumoc.exe input.lum -o output.exe
python lumono_diag.py --context tests\parse_col.fail.lum -o build\error.exe
```

Example result:

```json
{
  "exit_code": 1,
  "diagnostics": [
    {
      "kind": "type",
      "severity": "error",
      "code": "type.return_mismatch",
      "message": "return type mismatch in bad: expected int, got string",
      "line": 1,
      "column": 17,
      "width": 13
    }
  ],
  "output": ["compile failed: 1 error(s)"],
  "compiler": "D:\\lumono\\lumoc.exe"
}
```

Parsed channels:

- `compile error [code]: message (line N) [(col M)] [(width W)]` -> `kind: compile`, `severity: error`, with optional `column` and `width` (`null` when absent)
- `type warning/error [code]: message (line N) (col M) (width W)` -> `kind: type` (every type warning/error now carries non-null `line`, `column`, and `width`: expression checks span from the reported column to the end of the checked expression; declaration/signature warnings such as `type.unknown_type` and `type.override_mismatch` use declaration or method/field start and span to the end of the starting source-line tokens via identity side table `g_node_spans`)
- `runtime error [code]: message (line L) (col C) (width W)` -> `kind: runtime` with `line`, `column`, `width` keys (`null` when the corresponding suffix is absent)

All three `line`/`column`/`width` keys are present on parsed wrapper entries (`None`/`null` when absent), and legacy text lines without `(width W)` parse unchanged.

The wrapper exits with the same code as `lumoc`. It preserves compiler-emitted columns and widths when present, does not invent them, does not run programs, and does not implement LSP behavior. With `--context`, diagnostics that have a line number also receive `source_line` containing that source file line and, when a column is known, `source_caret` containing spaces plus `width` carets (at least one `^`); `--context` can be combined with `--json-lines`. The context source is the first positional input path after skipping values of `lumoc` value-taking options (`-o`, `--target`, `--runtime`, `--package`, `--registry`, etc.), returned when it ends in `.lum` and is an existing file, so `-o out.lum` or `--package` values cannot be mistaken for the input source (Task 44). Context source lines are read as `utf-8-sig` so a leading UTF-8 BOM is stripped and line-1 `source_line`/`source_caret` align with compiler columns (Task 44).

Compiled windows-x64 programs also append `(line L) (col C) (width W)` to hooked runtime fatal errors (index read/write, `len`, member get, **member assignment** (`rt.member_assign` on non-instance and `rt.unknown_field` on assignment), method calls/list push, indirect closure calls, and `/`/`%` division by zero; `__rt_env_get` closure-environment variable reads are also hooked). The backend packs `(line << 40) + (col << 20) + width` into runtime global `rt_err_span` before those operations (only inside non-runtime functions, so runtime helpers never overwrite the user span); `rt_die` decodes it and `RT_DIV0` delegates to `rt_die_div` so division by zero uses the same path. Member assignment previously lacked a local `emit_rt_loc(e)` and inherited stale spans from a prior hooked line (`rt.member_assign`/`rt.unknown_field` reported the earlier expression's line/col/width); it now emits its own hook before `gen_rtcall("__rt_member_set", ...)`. As with existing `__rt_member_get`/`__rt_mcall` hooks placed before `gen_rtcall`, complex hooked sub-expressions inside evaluated base/RHS arguments can overwrite `rt_err_span` with the inner sub-expression span (simple identifier bases and literal RHS preserve the outer node span); interpreter error text and unhooked/native-JSON runtime diagnostics are unchanged.

Phase-1 non-x64 runtime span feasibility (evaluated, not implemented): `XH_list_get` (`lumoc.lum`), `YH_list_get`, and `AH_list_get` emit raw unchecked element loads with no bounds branch and no runtime diagnostic string, and division-by-zero is explicitly unguarded/non-portable in `SEMANTICS.md` §11. Adding spans on those targets is therefore first a decision to introduce fatal fault guards (changing currently unchecked OOB behavior) and error codes, not only a span formatter change. If approved, the low-cost design is to bake a per-fault-site static message string including `(line L) (col C) (width W)` into the data pool from AST `@span` metadata at compile time and call each backend's existing write + exit routines (no per-ISA integer formatting needed), covering both AST fallback and IR emitters (`x_ir_*`/`y_ir_*`/`arm_ir_*`) and updating `SEMANTICS.md` §11 plus cross-target tests.

## Native JSON Diagnostics

`lumoc --diagnostics=json` emits JSON Lines directly for compile, parse/lex, and type diagnostics:

```text
{"kind":"type","severity":"error","code":"type.return_mismatch","message":"...","line":1,"column":17,"width":13}
{"kind":"compile","severity":"error","code":"parse.error","message":"...","line":2,"column":13,"width":1}
```

`width` is an additive field; all existing keys and values (`line`, `column`, `message`, `code`, `kind`, `severity`) are unchanged. `width` is `null` when no span width applies or `column` is null.

`--diagnostics=text` restores the default text format. Non-diagnostic status text such as `compiled:` or `compile failed:` may still appear in JSON mode; the JSON channel is additive and does not change exit codes.

## Opt-in Compile Phase Timing (`lumoc --time`)

`lumoc --time` (Task 87) is a diagnostics-only flag for the full Windows x64 compile pipeline. It appends one `time: <phase> <ms> ms` line per phase on stdout after the usual `compiled:` line, in the fixed order `read`, `lex_parse`, `module_rename`, `module_hash`, `frontend_prep`, `infer_strings`, `typecheck`, `ir_opt`, `codegen`, `lay_data`, `other`, `total`. Phases accumulate across modules (entry plus imports), `other` is `total` minus the measured phases, and values come from `__os_time_ms`, whose ~15.6 ms tick means short phases can report `0`.

```bat
mkdir .lumono_tmp
lumoc.exe lumoc.lum -o .lumono_tmp\timing_check.exe --target windows-x64 --runtime runtime.lum --time
rmdir /s /q .lumono_tmp
```

`lumoc.exe` (built from `lumoc.lum` + `runtime.lum`) is the single authoritative compiler; delete any temporary self-compile output right after use and do not keep a second compiler copy. `lumono_self.exe` and `lumono_interp.py` are interpreters used only for dual-chain verification.

Without `--time` the compiler reads no clock, prints no extra line, and emits byte-identical program bytes; the flag never changes exit codes or diagnostics. Non-full-x64 targets print a single `time: phase timing is only reported for the windows-x64 (full-x64) compile pipeline` line instead of numbers, and query modes that return before compiling (`--opt-report`, `--emit-ir`, `--emit-ast`, `--emit-obj`, `--target-info`) print no timing. `--time=<value>` is an unknown option (exit 1) and `--time` without an input prints usage and exits 1.

## Planned

## Installer Scripts

`install_lumono.ps1` copies the native compiler/runtime, interpreter launcher, helper tools, and `lib/` into an install directory; writes `install_manifest.json` with a SHA-256 checksum for every installed file; optionally registers the `.lum` association (with `-ForceAssociation` for an existing non-Lumono association) and adds the directory to the user PATH. `install_lumono.ps1 -InstallDir PATH -Verify` re-hashes the installed files against the manifest and reports missing or modified files without changing the installation. Both `-Verify`, uninstall file deletion, and reinstall stale-file cleanup enforce strict path containment via `Resolve-ContainedPath` (rejects rooted paths, NUL/`:` characters, invalid paths, and any resolved path outside `<InstallDir>`'s trailing-separator root — so sibling-prefix entries like `../inst_evil/keep.txt` can never be verified as valid or deleted; `-Verify` reports them as `UNSAFE` and exits `1` while uninstall/reinstall safely skip them). `-Verify` also rejects malformed non-64-hex expected checksums (`BADHASH`), empty `files_sha256` tables, unreadable files, and malformed manifest JSON with exit `1`. `uninstall_lumono.ps1` removes only manifest-listed in-root files, skips out-of-root entries, cleanly rejects invalid manifest JSON (`uninstall error`), cleans owned registry/PATH entries, and deletes an empty install directory.

The installer is currently a PowerShell script, not a signed MSI/MSIX/EXE package. Code signing is blocked on this build host: `signtool.exe` and `C:\Program Files (x86)\Windows Kits\10\bin` are absent and `Cert:\CurrentUser\My` contains no code-signing certificates (0 with EKU `1.3.6.1.5.5.7.3.3` out of 8); signatures are never faked or substituted with ad-hoc self-signed release certs. Manifest SHA-256 checksums are integrity checks only (an attacker modifying both files and the unsigned manifest is outside their scope). See `INSTALLER_REQUIREMENTS.md`.

- Native runtime JSON diagnostics for traps, non-x64 remaining unhooked spans (phase-1 IR `bin` `/`/`%`), and span-aware formatter (parse/type and hooked windows-x64 runtime line:col:width spans — including member assignment — are implemented)
- Formatter with token-preserving round-trip tests
- LSP/debugger integration over the JSON channel
- Native `lumoc` JSON diagnostic output as an additive flag

Related: `API_REFERENCE.md`, `TESTING.md`, `ROADMAP.md`.
