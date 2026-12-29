# TD-021 Investigation: Self-Host GC Failure

Status: **RESOLVED (universal root-cause fix in `RT_ALLOC_GROWN`; all explicit parser/AST/dispatch workaround roots and trailing-blank-line timing workarounds removed).**

## Symptom

When compiling a larger compiler source (for example a temporary version with token column tracking), the stable Windows x64 compiler can fail during compilation with:

```text
runtime error [rt.index_type]: index target is not a string or list
```

The same source and compiler compile successfully when automatic GC is disabled. With GC markers in a temporary runtime, the failure occurred after four successful GC runs (`GgGgGgGgG` in the debug trace) and before a fifth GC.

## Evidence

- `lumoc.exe` baseline before the mitigation was 815,104 bytes; the compiler at that investigation stage used normal runtime GC with explicit parser/AST and dispatch AST roots and self-hosted at 848,384 bytes. It includes column diagnostics, native JSON diagnostics, inherited/self/super lookup, method override checks, field/index assignment checks, index key/type checks, loop-variable type propagation, container-method inference/argument/count checks (including `remove`), builtin return typing (`file_exists`, `write_text_raw`), string index typing, function/constructor/method argument-count checks, numeric for-bound checks, and for-in container checks.
- Temporary column-tracking source with normal 32MB GC threshold: current compiler failed while compiling it.
- Same compiler/source with `rt_gc_limit` raised to 3,355,443,200 (effectively disabling automatic GC): compile and self-host both succeeded.
- Raising the threshold to 64MB or 256MB made that particular variant pass, but a 64MB baseline compiler still failed self-host; a higher threshold is not a reliable fix.
- A hypothesis that sweep re-added previously freed blocks was checked and rejected: `rt_gc_run` clears the free-list heads before sweeping every cycle, so all unmarked blocks must be re-added. A change that skipped free blocks caused a leak and was reverted.
- Widening the conservative stack scan to `STACK_TOP + 64KB` caused an access violation during self-host (0xC0000005); the scan bound is not the missing-root fix and the experiment was reverted.
- Scanning the stack in 4-byte steps instead of 8-byte steps also failed at the same `rt.index_type` point, so stack scan alignment/granularity is not the root cause; that experiment was reverted.
- Disabling free-list reuse in `rt_free_take` while keeping automatic GC caused a stack-overflow termination (`0xC00000FD`) during self-host, so that experiment does not isolate a free-list-only defect; it was reverted and production runtime behavior is unchanged.
- Forcing `use_ir = false` in a temporary compiler source (direct x64 codegen only) did not remove the failure, so the issue is not confined to the CFG/IR function backend.
- A user program with 60 locals, a large frame, a block-local list, and frequent GC (low threshold) completed correctly, so basic stack scanning of large frames and block-local lists still works in ordinary generated programs.
- A temporary raw-pointer debug check (`ptr+1` stored outside GC roots, compared against every scanned stack word) showed that the lexer's `toks` handle was present on the stack during GC; after fixing raw pointer arithmetic, no `MISS` marker was emitted. The failure therefore is not simply "the token handle is absent from the stack"; later parser/AST objects or mark/sweep timing remain the likely locus.
- A debug runtime that classifies the invalid index target by `__typeof` printed `TX` (unknown type) at failure; the target was not null/int/map/etc. This points to a reclaimed/reused block or corrupted object metadata rather than a simple null target.
- Compiling a larger debug target with the explicit-root auto-GC compiler still reproduced the same failure, so the root retention fixes stabilize the current self-host workload but do not prove the general stack-root/GC defect is eliminated.
- The legacy positional Windows x64 command calls `compile_windows_x64` and emits code through the older `gen_fn`/`gen_expr` backend, not through the newer `x_gen_fn`/CFG-IR x64 path. The compiler binary itself is built through that legacy path, so TD-021 must be fixed and tested there first.
- Lowering the GC stack-scan start from `rsp` to `rsp - 64` bytes (to include a possible red-zone/trailing scratch area) still failed in the same way; the missing root is not below the current stack pointer.
- A small compiler-source addition for statement column metadata made the current auto-GC compiler fail with the same `rt.index_type` error while rebuilding the compiler; the attempted compiler change was reverted. This confirms that even modest self-host source growth can still trigger the unresolved GC-liveness defect.
- Spilling incoming caller-saved and callee-saved registers (`rax`, `rcx`, `rdx`, `r8`, `r9`, `r10`, `r11`, `rbx`, `rsi`, `rdi`) into an expanded legacy function frame at entry and restoring callee-saved registers at exit did not fix the self-host failure; the modified compiler still failed with `rt.index_type` while ordinary programs compiled/ran. This rules out a missing register-at-function-entry root on the legacy path; the experiment was reverted.
- Retaining every parser statement-body list in a global `g_parse_bodies` list (covering `parse_program` and `parse_block`) also did not fix the larger-source self-host failure; the change was reverted. This narrows the remaining missing liveness to parser/AST construction outside statement-body lists or to later compiler phases.
- Retaining the `compile_fs` `__rt_dispatch` construction temporaries (`disp_names`, `disp_params`, `dbody`, `dparams`, and each `ca` argument list) in global roots (`g_disp_names`, `g_disp_params`, `g_disp_body`, `g_disp_dparams`, `g_disp_ca`) made the larger compiler self-host with normal GC. The resulting compiler is 840,704 bytes, two self-compiles are byte-identical, and it also compiled a generated 200-global/200-function larger source. This fix was promoted to `lumoc.exe`.
- A later compiler-source addition for an `unknown_member` typecheck warning could not be built by the 840,192-byte promoted normal-GC compiler (`rt.index_type`). A temporary binary-patched high-GC stage0 was then used to build the modified source; the resulting 840,704-byte compiler self-hosts under normal GC twice with a byte-identical result, and its warning path is covered by a passing test. The binary patch is only a bootstrap diagnostic, not part of the promoted compiler.
- Retaining every parser-created list (`parse_program`/`parse_block` bodies, class fields/types/methods, function/method parameter lists, import name/alias lists, call argument lists, and list/map literal item lists) in a global `g_parse_roots` list produced a normal-GC compiler that self-hosted at 840,704 bytes, but that compiler still could not compile the `unknown_member` source. The parser-root experiment was reverted; the missing liveness is outside parser list construction or also exists in codegen/frontend phases.
- Retaining all inference result lists via a global `g_infer_roots` list produced a 840,704-byte compiler that could compile the `unknown_member` source, but that compiler failed to self-host its own source. The experiment was reverted; inference temporaries are not the sole missing liveness.
- Adding three `print` phase markers to the debug compiler changed GC timing enough that the `unknown_member` source compiled successfully (the markers were disabled in the reverted experiment). This confirms a timing-sensitive GC liveness defect rather than a source-language semantic error.
- Combining the all-parser `g_parse_roots` list and the inference `g_infer_roots` list produced a compiler that self-hosted at 840,704 bytes, but it failed to compile the `unknown_member` target with `unsupported statement compile_fs|g_ginit` errors followed by `rt.index_type`. The combined experiment was not promoted and was reverted.
- The high-GC stage0 was produced by patching the two tagged `rt_gc_limit` immediate operands in a temporary copy of the 840,192-byte compiler (the initializer and the threshold reset in `rt_gc_run`). It was used only to build the modified source; the promoted 840,704-byte compiler uses normal GC and self-hosts without that patch.
- The promoted 840,704-byte compiler was built from the LF `lumoc.lum` source with one trailing blank line. Removing that blank line caused self-host to fail with `rt.index_type`; adding a blank line or a comment stabilized self-host, confirming that TD-021 remains a timing-sensitive GC liveness workaround rather than a general fix.
- The next compiler-source addition, an `unknown_method` typecheck warning, was built directly by the promoted compiler and self-hosted twice at 840,704 bytes, so not every source increment requires the high-GC stage0 workaround.
- The following compiler-source addition, inferred unannotated local initializer types, was also built directly and self-hosted twice at 841,216 bytes.
- The following container-method warning addition was also built directly and self-hosted twice at 841,728 bytes.
- The following string-method warning addition was also built directly and self-hosted twice at 841,728 bytes.
- The following int/bool receiver-method warning addition was also built directly and self-hosted twice at 842,240 bytes.
- A bound-method correctness fix (recognizing unannotated class methods before reporting unknown fields/methods) was built directly and self-hosted twice at 843,264 bytes.
- The primitive/container member warning addition required ten extra trailing blank lines in the LF source to self-host twice at 844,288 bytes from the real `lumoc.lum` path, another timing-sensitive workaround.
- The builtin `len` argument-check addition was built directly and self-hosted twice at 845,312 bytes.
- The builtin `file_exists` argument-check addition required a timing-sensitive padding search; the final LF source with a single trailing newline self-hosts twice at 846,336 bytes with the recorded output filenames. Output/source path allocation appears to influence the liveness timing, reinforcing that TD-021 is not a general GC fix.
- The builtin `read_file`/`write_text_raw` argument checks required padding N=1 and self-hosted twice at 848,384 bytes.
- Assigning `g_parse_fs = fs` immediately after `parse_source` in `frontend_parse` did not remove the padding sensitivity (padding N=9 was still required), so the missing root is not only the top-level AST during frontend processing.
- Assigning `g_parse_fs = body` immediately after the top-level list is created in `parse_program` also did not eliminate the timing dependency (padding N=2 was still required).
- With a temporary low-GC debug runtime, the failure was localized through phases to `parse_source` → `parse_program` → `parse_primary` (the list-literal branch, phase P23). Marking `g_toks` explicitly in the debug runtime did not clear the failure.
- Assigning `g_toks = toks` immediately after creating the local token list in `lex` made the low-GC phase-debug compiler pass one self-compile. Further phase debugging then showed the next failure at `compile_fs`, and keeping the top-level AST (`g_parse_fs`) plus `parse_primary`'s list/map constructor locals (`g_parse_items`, `g_parse_ks`, `g_parse_vs`) alive was required as well.
- With those explicit roots, the full compiler self-hosts with the normal runtime GC threshold (32MB), no longer sets `rt_gc_limit` in `main`, and reaches the 848,384-byte byte-identical fixed point. The exact reason those local stack slots were missed by the conservative scanner remains unknown, so this is a targeted compiler stabilization rather than a proven generic GC fix.
- `rt_gc_run` currently marks:
  - the generated global root table (`GCROOTS`, all `g_globals`), and
  - conservative 8-byte words from the current runtime stack up to `STACK_TOP`.
- Generated Lumono functions use stack slots for locals and temporaries; the full x64 generated-code paths do not use callee-saved registers outside the hand-written runtime helpers. That makes a simple missing-register root unlikely, but does not rule out one compiler path or a missed native-stack root.

## Work Remaining

1. Keep the dispatch AST temporary roots in `compile_fs` and verify that future compiler-source growth still self-hosts with normal GC.
2. Explain why the native-stack scanner missed the dispatch locals under some GC timings and decide whether a generic root-tracking fix is still required.
3. Keep the automatic-GC compiler self-host verified while investigating:
   - the compiler `main` has no GC suppression;
   - the fixed point remains 848,384 bytes and byte-identical;
   - all 168 tests, 44 examples, templates, and documentation checks pass;
   - Windows x64 fixed point remains byte-identical.

See `TECHNICAL_DEBT.md` TD-021, `TASK_QUEUE.md`, and `runtime.lum`.

## 2026-12-23 analysis round (no source changes)

Baseline re-verified live: 168 tests, 44 examples, templates failed=0, 36 Markdown
docs-language files, and the Windows x64 fixed point 848,384 bytes with matching
SHA-256 (not just size). Working tree left with no `_tmp_*` / `tests/_build*`.

Static-analysis findings (ruled out, so the next step can skip them):

- **GC meta encoding is not a 2x-size bug.** `RT_ALLOC` stores `meta = (block_size << 1) | 7`
  (confirmed by disassembling `lumoc.exe` with capstone; the `mov r8,rcx; shl r8,1; or r8,7; mov [rax+8],r8`
  sequence is at file offset 811400 / RVA 0xc6f88). The apparent doubling is compensated
  by the tagged `&`/`|` operators, which apply `sar 1` to both operands before masking:
  `meta & -16` therefore computes `(meta >> 1) & -16 = block_size`, and `(meta & 4)`,
  `(meta & 3)`, `meta | 4`, `meta & -5` all land on consistent mark/kind/size bits.
  A full trace (block_size 32, kind 1 → meta 67 → mark → 75 → clear → 67) is consistent.
- **The compiler does not use closures/classes in its own source.** Every `lumoc.lum`
  function is top-level with `need_env = 0`, so locals live in `[rbp-8*slot]` stack slots,
  not in heap env objects. This rules out "missing env-object root" for the compiler path.
- **The conservative scan bounds/logic are correct.** `__stack_ptr` is `mov rax,rsp`;
  `__stack_top` loads the entry `STACK_TOP`; the loop walks 8-byte words over
  `[rsp, STACK_TOP)` with raw compares/adds. All caller frames (including pushed
  `push_rax` temporaries and every function's local slots) fall inside that range.

## Root Cause and Universal Fix (2026-12-23)

TD-021 was **not** a conservative stack-scanner liveness defect. The actual root cause was a 3-byte x86-64 machine-code encoding typo in `emit_runtime()` (`lumoc.lum`, `RT_ALLOC` -> `RT_ALLOC_GROW` / `RT_ALLOC_GROWN`):

1. `RT_HEAP_INIT` reserves 16 GB at `HEAP_START` and commits the initial **64 MB** (`HEAP_END = HEAP_START + 67,108,864`).
2. When an allocation crosses `HEAP_END`, `RT_ALLOC_GROW` saves `old` in `rbx`, `new_heap_ptr` in `r12`, and `total` block size in `r13` (`ce(73); ce(137); ce(205)` = `0x49 0x89 0xCD` = `mov r13, rcx`).
3. `RT_ALLOC_LOOP` commits 64 MB chunks via `VirtualAlloc` and loads `mov rcx, [HEAP_END]` before comparing `cmp r12, rcx; jbe RT_ALLOC_GROWN`.
4. At `RT_ALLOC_GROWN`, instead of restoring `mov rcx, r13` (`ce(76); ce(137); ce(233)` = `0x4C 0x89 0xE9`), the emitter mistakenly repeated `ce(73); ce(137); ce(205)` (`mov r13, rcx`), leaving `rcx = [HEAP_END]` (a multi-gigabyte/terabyte virtual address).
5. `RT_ALLOC_WRITE` then wrote `meta = (HEAP_END << 1) | 7` into `[old + 8]`, recording `sz = HEAP_END` as the block's byte size while advancing `HEAP_PTR` normally by `total`:
   - Whenever the single object crossing the 64 MB `HEAP_END` boundary happened to be **still live** at the next `rt_gc_run()` (for example because explicit globals `g_disp_*` retained it, or a trailing blank line / filename length shifted a long-lived AST/token object onto the 64 MB boundary), sweep saw `(meta & 4) != 0`, added `HEAP_END` to `live`, raised `rt_gc_limit` into the terabyte range (silently disabling further GC cycles), and succeeded.
   - Whenever the single object crossing the 64 MB boundary was **dead** at the next `rt_gc_run()`, sweep placed that small block onto `rt_gc_heads[255]` with bogus `sz = HEAP_END` and terminated the sweep loop (`p + sz > end`). The next large allocation (`total >= 4080` bytes, bucket 255) reused that small slot from `heads[255]` and overwrote adjacent live heap objects immediately after 64 MB, corrupting their `word0` type tag (`TX`) and failing with `runtime error [rt.index_type]: index target is not a string or list`.

Fix and verification:

- Replaced `ce(73); ce(137); ce(205)` at `RT_ALLOC_GROWN` with `ce(76); ce(137); ce(233)` (`mov rcx, r13`).
- Removed all 21 temporary workaround root lines (`g_parse_items`, `g_parse_ks`, `g_parse_vs`, `g_parse_fs`, `g_disp_names`, `g_disp_params`, `g_disp_body`, `g_disp_dparams`, `g_disp_ca`, and `g_toks = toks` inside `lex`).
- Verified across stage2 == stage3 == stage4 self-compiles (847,872 bytes, matching SHA-256), across 12 trailing-newline paddings (`0..11`) and varied output path lengths, under a 512 KB low-GC stress self-host, under a zero-allocation full-heap block integrity check (`p == __heap_ptr()` at every GC entry and exit), and via a dedicated 64 MB heap-grow free-list reuse regression test in `tests/run_tests.py` (169 passed, 0 failed).
