# Dataset Card: Lumono Token-Efficiency Benchmark

## Summary

- **Dataset name:** none (no training, evaluation, or fine-tuning dataset is distributed).
- **Repository asset:** `benchmarks/token_bench.py`
- **Purpose:** compare the code-token footprint, execution cost, and diagnostic-feedback cost of small agent-style tasks in Lumono, Python, C, and Kotlin where toolchains are available.
- **Data type:** embedded source-code samples, documentation token estimates, and measured runtimes; no external corpus.
- **Language:** English documentation; source samples are code.
- **License:** project code is MITNC-1.0 unless a file says otherwise. The benchmark contains no third-party dataset or copied third-party source.
- **Version/date:** measured 2026-12-23 with the current repository state (`lumoc.exe` 1,049,088 bytes).

## Contents

`benchmarks/token_bench.py` embeds five task groups:

1. **micro** - the same integer/loop/function task (`fib` + `sum_to` + `compute(10)`) in Lumono, Python, C, and Kotlin.
2. **multi_file** - an agent-style two-file utility (`util` + `main`) that computes the sum, even count, and maximum of the squares 1..20; sampled in Lumono and Python (C/Kotlin not sampled for this task).
3. **completion** - a function-completion snippet (`sum_even_squares`) where only the solution function tokens are counted; a tiny harness is appended for execution checks (`220`). Lumono 43 tokens vs Python 38 tokens (regex estimate vs `tokenize`).
4. **bugfix** - a small helper fix (`even_count` gains the parity check): regex token-diff edit footprint 8 added tokens for Lumono vs 7 added tokens for Python (before 25/21, after 33/28); this measures edit-change size, not repair-round count.
5. **syntax_error** - deliberately broken snippets used to measure diagnostic feedback token cost in Lumono and Python. This is a deterministic proxy for repair-context cost, not a simulated agent repair-round count.

### micro source footprint

| Sample | Lines | Nonblank | Chars | Bytes | Tokens | Method |
|---|---:|---:|---:|---:|---:|---|
| Lumono | 27 | 27 | 358 | 358 | 125 | regex estimate |
| Python | 23 | 20 | 365 | 365 | 111 | stdlib `tokenize` |
| C | 23 | 23 | 411 | 411 | 157 | regex estimate |
| Kotlin | 21 | 21 | 381 | 381 | 128 | regex estimate |

### multi_file source footprint (two files each)

| Sample | Lines | Chars | Bytes | Tokens | Method |
|---|---:|---:|---:|---:|---|
| Lumono (`main.lum` + `util.lum`) | 35 | 500 | 500 | 151 | regex estimate |
| Python (`main.py` + `util.py`) | 27 | 432 | 432 | 126 | stdlib `tokenize` |

### Measured runtime (example run, available toolchains only)

| Metric | Value | Notes |
|---|---|---|
| Lumono micro compile | ~285 ms | one compile, `lumoc.exe` + `runtime.lum` |
| Lumono micro run `compute(10)` | 183; ~38 ms | median of 3 runs |
| Python micro run `compute(10)` | 183; ~87 ms | median of 3 runs |
| Lumono multi-file compile | ~310 ms | one compile |
| Lumono multi-file run | `2870 10 400`; ~53 ms | median of 3 runs |
| Python multi-file run | `2870 10 400`; ~94 ms | median of 3 runs |
| Lumono completion run | `220`; compile ~117 ms, run ~9 ms | snippet harness, example run |
| Python completion run | `220`; run ~34 ms | snippet harness, example run |
| C runtime | skipped | no gcc/clang in this environment |
| Kotlin runtime | skipped | kotlinc/java not in this environment |
| Peak memory (measured separately by `benchmarks/peak_mem.py`) | `lumoc.exe` self-compile median 247.61 MiB; `tests/basic.lum` compile median 28.98 MiB | 5 runs each via `psapi.GetProcessMemoryInfo` `PeakWorkingSetSize`; see `Peak Working-Set Memory Measurement` below |
| Real repair rounds / edits | not measured | requires an agent trial harness; syntax-error feedback tokens are the current proxy |

### Diagnostic feedback (syntax error, regex-estimated text tokens)

| Sample | Exit | Chars | Tokens | Feedback |
|---|---:|---:|---:|---|
| Lumono | 1 | 87 | 26 | parse error line/column/width message |
| Python | 1 | 138 | 38 | SyntaxError traceback |

### Bugfix edit footprint (regex token diff estimate)

| Language | Before tokens | After tokens | Added | Removed | Edit tokens |
|---|---:|---:|---:|---:|---:|
| Lumono | 25 | 33 | 8 | 0 | 8 |
| Python | 21 | 28 | 7 | 0 | 7 |

### Lumono reference snippet success

`lumono.reference_programs` tracks the embedded canonical Lumono snippets (micro, multi_file, completion): `reference_compile_ok=3/3` and `reference_run_ok=3/3` on the current environment. This is a deterministic reference-snippet check, not an independent agent first-compile-success trial.

### Repair-round trial harness

`--agent-cmd '<JSON command list>' --max-rounds N` runs an external fixer command against the buggy `even_count` Lumono file (arguments: target_file, prompt_file, round) and records `repair_trial.status`/`rounds`/`round_log`. Without `--agent-cmd` the report says `status=unmeasured`; a test-only stub fixer validates the harness (`status=fixed`, `rounds=1`, `compile_run_ok=true`). Real Kimi/Trae agent trials have not been run yet.

### Peak Working-Set Memory Measurement (`benchmarks/peak_mem.py`, measured 2026-12-25)

`benchmarks/peak_mem.py` (stdlib-only, Windows) opens each child process with `OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ)`, waits for it to exit, and queries `psapi.GetProcessMemoryInfo` `PeakWorkingSetSize` **after exit and before `CloseHandle`**. Because Windows retains the peak working-set counter on the process object, this captures the true memory high-water mark even when pages are released before process exit (unlike reading `WorkingSetSize` after exit, which measured ~32 KB in probes). It never estimates or fabricates numbers.

Environment of recorded run (`benchmarks/peak_mem_results.json`): Windows 11 (10.0.26200), CPU `AMD64 Family 26 Model 36 Stepping 0, AuthenticAMD`, Python 3 stdlib ctypes, `lumoc.exe` 1,201,664 bytes SHA-256 `E28E5D29D887B6323E51EC981C8FE01C0B03D0B242A169D20E50194B5C220002` (the recorded self-host fixed point of that measurement). `self_compile` output size was 1,201,664 bytes (byte-identical to fixed point).

| Workload (5 runs each) | Peak working set min / median / max (MiB) | Median peak bytes | Wall time min / median / max (ms) | All exit 0 |
|---|---:|---:|---:|---|
| `lumoc.exe lumoc.lum out.exe runtime.lum` (`self_compile`) | 247.61 / 247.61 / 247.61 | 259,633,152 | 9,852.68 / 10,039.23 / 12,660.35 | yes |
| `lumoc.exe tests/basic.lum out.exe runtime.lum` (`basic_compile`) | 28.98 / 28.98 / 28.99 | 30,392,320 | 83.39 / 85.04 / 86.79 | yes |

Reproduce locally (requires Windows and the built `lumoc.exe`):

```bat
python benchmarks\peak_mem.py --runs 5 --out benchmarks\peak_mem_results.json
python benchmarks\peak_mem.py --runs 1 --basic-only --json
```

Scope and still-unmeasured items (checked explicitly in the JSON report's `toolchain_and_agent_cli_availability` and `limitations` fields):

- These numbers measure a single `lumoc.exe` compiler process peak working set, including Windows image/heap pages; they vary with host load and are not C/Kotlin peak-memory comparisons (`gcc`/`clang`/`cl`/`kotlinc`/`java` are all absent on this host).
- Real multi-round agent repair statistics and independent agent first-compile success rates remain **unmeasured**: no external agent CLI (`claude`, `codex`, `aider`, `kimi`, `trae`) is available on this host, and `token_bench.py` only runs a real repair trial when an explicit `--agent-cmd` is supplied. The deterministic `--agent-cmd` stub test validates the harness only, not a real agent trial.

### Documentation token cost (regex estimate over raw text)

| File | Bytes | Tokens |
|---|---:|---:|
| `AGENTS_QUICK.md` | 1,841 | 595 |
| `AI_GUIDE.md` | 8,403 | 2,088 |
| `AGENTS.md` | 18,797 | 4,581 |
| `LANGUAGE_SPEC.md` | 8,005 | 2,154 |
| `LEARNING_COST.md` | 6,795 | 1,615 |

## Measurement Method

- Lines, characters, and UTF-8 bytes are exact counts from the embedded source strings.
- Python code token count uses the standard-library `tokenize` module, excluding whitespace/comment/structural-only token types (`ENCODING`, `ENDMARKER`, `NEWLINE`, `NL`, `INDENT`, `DEDENT`, `COMMENT`).
- Lumono/C/Kotlin code token counts are **regex estimates** (identifiers, numbers, string literals, multi-character operators, single punctuation), not compiler-tokenizer production counts.
- Documentation and diagnostic-feedback tokens use a regex-like text token estimate (`[A-Za-z_][A-Za-z0-9_]*|\\d+|[^\\s\\w]`) for all languages; they are reported separately from code-token methods.
- Runtime values use `time.perf_counter`, a median over `--runs` repetitions (default 3), and only toolchains present in the environment. Missing toolchains are skipped, never fabricated.
- `--json` emits one machine-readable object with `tasks`, `docs`, and `limitations`.
- Results are environment-dependent and are not a cross-language performance guarantee.

## Limitations and Biases

- One micro task, one multi-file task, one function-completion snippet, and one small bug-fix edit; may not represent larger programs, error repair, or full agent workflow cost.
- C and Kotlin use different syntactic conveniences (types, loop/index forms), so token differences are not a pure language ranking.
- Lumono/C/Kotlin token counts are estimates; only Python uses a real tokenizer.
- Syntax-error feedback tokens are a deterministic proxy, not a measured repair-round count; no multi-round agent trial has been run yet.
- `lumono.reference_compile_ok`/`reference_run_ok` cover canonical reference snippets only, not an independent agent's first-compile success.
- Repair rounds are measured only via the explicit `--agent-cmd` harness; default benchmark runs leave them unmeasured.
- Documentation token counts measure the whole current documents, not the minimal prompt an agent would actually need.
- Peak-memory statistics are now measured for `lumoc.exe` compile workloads by `benchmarks/peak_mem.py` (see below); peak memory of C/Kotlin compilers and independent agent first-compile-success statistics remain unmeasured because those compilers and external agent CLIs are absent on this host.
- Runtime measurement includes process startup and is sensitive to host load.

## Usage and Maintenance

```bat
python benchmarks\token_bench.py
python benchmarks\token_bench.py --json
python benchmarks\token_bench.py --runs 5
python benchmarks\peak_mem.py --runs 5 --out benchmarks\peak_mem_results.json
```

Re-run the script after changes and update this card and `README.md` when the environment or baseline changes. Preserve the method labels (regex estimate vs stdlib tokenize) in any citation.

## Ethical / Legal Notes

- The benchmark contains only project-authored snippets; no external dataset or model weights are included.
- No personal data, user data, or sensitive information is present.
- If external datasets are added later, record source, license, consent, privacy, preprocessing, splits, and intended use here before use.
