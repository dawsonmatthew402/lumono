# Lumono 2.0 Roadmap (working plan)

Status legend: DONE = implemented and verified here, PARTIAL = implemented but
only partially verified, DESIGN = planned.

## Audit-driven next phase (2026-12-22, DESIGN ONLY)

This is the proposed plan from `LANGUAGE_AUDIT.md`; it is not approved for
implementation. The historical phases below remain the record of what has
already been built. Design references:

- `MODULE_SYSTEM_DESIGN.md`
- `TYPE_SYSTEM_DESIGN.md`
- `ERROR_HANDLING_DESIGN.md`
- `TECHNICAL_DEBT.md`
- `INSTALLER_REQUIREMENTS.md`

### Gate 0 — Baseline and evidence

- Keep `python tests\run_tests.py`, examples/templates, docs language check, and
  the Windows x64 self-host fixed point as hard gates.
- Add a portable semantic matrix for maps, integer widths, `print`/bool output,
  `get`/`remove`, and `gc()` before changing runtime behavior.
- Add a source-span/structured-diagnostic representation as the first
  frontend-only refactor (supports type and module diagnostics).

### P0 — Foundation (must precede stdlib/package work)

| ID | Deliverable | Depends on | Acceptance |
|---|---|---|---|
| P0-1 | File-as-module system: `export`, namespace/named `import`, resolution, cycle rejection, whole-program flattening | Gate 0 | **PARTIAL core implemented**: namespace/named/package-qualified imports, aliases, visibility, relative parent-path normalization, cycle rejection, named-imported class inheritance, whole-program lowering, and in-process canonical-path module dedup; read-only `--module-cache-probe` and opt-in cross-process raw-AST cache `--module-cache <dir>` (`--module-cache-key`, `--module-cache-stats`, keyed by source/compiler SHA-256 + `base`, strict bounded deserializer + structural/span-path validation, corrupt self-healing fallback with actionable `module_cache.corrupt`/`module_cache.incompatible`/`module_cache.write_failed` warnings, warm/cold byte-identical outputs and diagnostics); standalone `lumono_build.py --module-cache DIR --module-cache-stat` (read-only JSON) and `--module-cache-clear` (namespace- and containment-checked safe cleanup) implemented; interface/export-header caching `--module-interface-cache <dir>` caches position-independent `export_sigs` headers in context-validated `LUMONO_MODIF` v2 sidecars (skips only `mod_export_sigs` derivation on hits, validates `if_hash` and native context digest `ctx_hash` binding self interface, transitive dependency interface context and compiler target/typecheck/strict/package salt, `MCIF2` key namespace, corrupt/legacy/self-heal, warm/cold byte-identical) and `--module-fingerprints` reports signature-aware position-independent `interface_sha256`, `interface_context_sha256` and `interface_affected` (`MODULE_SYSTEM_DESIGN.md` §10.10); separate compilation, interface-level incremental typechecking, and registry-driven package resolution remain (atomic cache rename and recursive native cache-directory creation are now implemented) Native `lumoc --registry` local version-subdir selection (Task 27/36) enforces strict `major.minor[.patch]` versions and top-level/`[package]`-scoped `name`/`version` fields with first-root source-order and `--package` precedence preserved. Task 39 native `--registry` containment/identity hardening: `reg_pkg_name_ok` blocks backslash `..` escape outside registry roots and version-subdir manifests require `name == <pkg>`. Task 41: native `--registry` `reg_toml_str_field` accepts TOML single-quoted literal strings for `name`/`version` alongside double-quoted strings.  Task 42: native `--registry` `reg_toml_str_field` accepts TOML bracket whitespace (`[ package ]`) and trailing `#` comments after `]`, and rejects junk after `]` and unterminated strings.  Task 43: native `reg_toml_str_field` supports quoted TOML keys (`"name"`/`'name'`) and validates post-value trailers via `reg_toml_tail_ok` (rejecting `version = "1.2.0"junk`).  Task 47: native `reg_toml_str_field` accepts root-table TOML dotted `package.name`/`package.version` keys (bare/quoted segments, optional spaces around `.`) matching `tomllib`, while still ignoring section-scoped `package.name` nested keys and decoys.  Task 49: native `--registry` manifest double-quoted basic-string values now decode TOML escapes (`\uXXXX`, `\UXXXXXXXX`, simple escapes) with `tomllib`-matching rejection of invalid escapes, non-scalar codepoints, and unescaped control bytes; single-quoted literal values remain undecoded.  Task 50: native root-table inline-table `package = { ... }` (escape decoding, quoted keys, structural value skipping, full-table validation, `sec_mode == 0` scoping); §10.11 cross-root source-order vs `lumono_build.py` global-highest docs reconciled.  Task 55 remaining native gaps: native compiler `--registry` resolves local direct and version-subdir manifests (strict `major.minor[.patch]`, TOML literal/basic escapes, dotted and inline `package` table) with source-order roots and `--package` precedence, but native `lumoc` still does not solve semver ranges like `>=1.2,<2.0` in `<version>` dirs and does not fetch/materialize remote `registry.json` natively (Python `lumono_build.py` already does both with offline cache, `remote_pin`, and archive hashing). Minimal native next slice: pure-Lumono semver comparator/constraint parser (`reg_semver_*`) shared by native version-dir filtering with `tomllib`/Python cross-check fixtures; remote native HTTP/JSON remains blocked on native HTTP/JSON parser cost vs reusing Python build driver.  Task 56: native `lumoc --registry` now solves semver constraints via repeatable `--constraint <pkg>=<range>` (exact `lumono_build.version_matches` grammar: `>=`,`<=`,`==`,`!=`,`<`,`>`,`^`,`~`,bare,`*`, comma AND; pure-Lumono `reg_semver_*` parser/matcher with oracle differential tests) while preserving `--package` precedence, direct manifest first (on satisfaction, else same-root subdir fall-through), source-order root priority, `nm == pkg` containment, and interface-cache salt isolation (unconstrained salt bit-identical). Remaining native gaps: reading root `lumono.toml` `[dependencies]` into constraints automatically, cross-root global-highest policy option (intentionally not default), and native remote `registry.json`.  Task 57: opt-in native `--manifest <lumono.toml>` loads `[dependencies]` matching `lumono_build` spec shapes (string = local path, `{path,version}` = local path + version check, `{version}` = native `--registry` constraint) resolved relative to manifest dir with `--package` > manifest path > `--registry` precedence and `tomllib`-aligned TOML boundary checks. Native remote `registry.json` HTTP/JSON/archive fetching re-confirmed blocked by absent native HTTP/TLS/JSON/inflate stack and intentionally kept in `lumono_build.py`.  Task 63: toy COFF AMD64 object-ABI/relocation/GC-root merge plan written in `MODULE_SYSTEM_DESIGN.md` §10.6.1 (L1 pure-Python `lumono_obj.py` `struct` writer/parser + golden tests unblocked without external linker; `cl`/`clang`/`gcc`/`lld`/`ld`/`dumpbin`/`llvm-readobj` all re-verified `None` on this host). Separate compilation code generation itself remains unimplemented.  Task 64: L1+L2 implemented in pure Python `lumono_obj.py` (`write_coff`/`parse_coff`/`link_coff`/`compute_rel32`) with CPU-executed linked AMD64 machine code tests (REL32 call and ADDR64 global pointer resolution verified at runtime) and 11 negative cases; zero compiler/default-exe impact. L3 compiler `.obj` emission remains unimplemented.  Task 67: first native JSON slice for remote registry — pure-Lumono `lib/json.lum` RFC 8259 `parse_json`/`stringify_json`/`json_obj_get` with strict surrogate/number/control rules and `json.parse_error`/`json.depth_exceeded` codes (differential-tested against Python `json.loads`, zero compiler/runtime changes). Bounded remote slice plan (J1–J4) added to `PACKAGE_SYSTEM.md`; HTTP/TLS and archive inflate remain unimplemented natively.  Task 69: J2 offline `registry.json` validator/lookup module `lib/registry_json.lum` landed (`validate_registry_json`, `registry_select_version`, `registry_get_spec`, `registry_verify_archive_sha256` using J1 JSON and J3 SHA-256 pure-Lumono modules). J1/J2/J3 offline JSON+schema+hash slices now all implemented with zero compiler/runtime changes; only J4 native HTTP/archive transport remains unimplemented.  Task 71: opt-in toy compiler object emission `lumoc --emit-obj` landed (emits canonical COFF `.text` + symbol table + `REL32` call relocations for restricted zero-arg int-literal/call functions; default `build_pe` untouched). Verified by `lumono_obj.parse_coff` byte-exact round-trip and cross-object CPU execution of linked compiler-emitted functions. Full module `.obj` emission (L3+) remains large unimplemented work.  Task 73: `lumono_obj.build_pe64_executable` (non-ASLR PE32+ `.exe` writer with `ExitProcess` import stub and stack-aligned wrapper) and `link_coff` `addr64_base` landed in pure Python. End-to-end `lumoc --emit-obj` -> pure Python link + PE pack -> Windows subprocess exiting 42 and 7 verified without external tools.  Task 78: extended toy compiler `--emit-obj` subset to 0–2 parameter functions (`return a`, `a + b`/`b + a` sums, 1-arg forwarding call `callee(a)` with `sub rsp,40` stack alignment, while keeping zero-param bytes/reloc VAs unchanged). Differential-tested on CPU against regular `lumoc` execution over negative and positive inputs plus cross-object and intra-object forwarding. |
| P0-2 | Gradual type-system core: type AST, annotated signatures, local inference, primitive/container checks | Gate 0; cross-module names from P0-1 | **PARTIAL first increment**: `--typecheck` warning/error modes with stable diagnostic codes check local/global initializers, assignments, container literal inference, annotated returns/arguments, class constructor/method/field types and argument checks, unknown/generic-shape types, local type propagation, and line diagnostics; structured annotation type nodes (`tc_type_node`) now back validity/equality with `[]T` ≡ `list<T>` normalization at any nesting depth, and nested generic annotations parse on all three parsers (`>>`/`>=` annotation tokenization fixed); type/parse diagnostic line:col:width spans and hooked windows-x64 runtime line:col:width spans emit with additive JSON `width`; declaration/signature spans, non-x64 guard spans, AST-integrated type nodes, and richer inference remain (all type warnings now emit line:col:width); phase-1 user list index read and write guards implemented on all three phase-1 backends (`windows-x86`, x86-64 ELF, ARM64 ELF) on AST and CFG IR paths (AST line:col:width static pooled message via existing write helper, IR `rt.index_range` also with matching `line:col:width` via optional trailing `list_get`/`list_set` span metadata, exit 1, negative indices trap, low-level `YH_*`/`XH_*`/`AH_*` helpers and internal callers unguarded; contract in `SEMANTICS.md` §11 and `ERROR_HANDLING_DESIGN.md` §11); phase-1 user `/` and `%` division-by-zero guards implemented on all three phase-1 backends AST (`rt.div_zero` + `line:col:width`) and CFG IR (`line:col:width` via optional IR `bin` spans; legacy span-less IR canonical text), `INT_MIN/-1` overflow explicitly documented non-portable; checked error-mode expansion slice 1 checks heterogeneous/nested container literal element/key/value shapes against expected `list`/`map` annotations (`type.literal_element_mismatch`) and explicit `: void` value returns / non-`void` bare `return`s (`type.return_mismatch`) with exact `line:col:width` in warn and error modes; slice 2 locks annotated class method `: void` value / non-`void` bare-return checks and adds the `init` return policy (`return value` in `init` warns via `type.return_mismatch` since runtime returns the instance; bare `return` allowed in unannotated/`: void` `init`); slice 3 adds strict binary/unary operator operand typing (`type.operator_mismatch` on `- * / % & | ^ << >>`, non-string `+`, and unary `-`/`~` with exact operand `line:col:width`, skipping `string +` concatenation and dynamic/`any`/`bool`/`void` operands); slice 4 broadens Result guard-path narrowing (`is_err(r)`/`not is_err(r)` and short-circuit `&&`/`||` condition RHS narrowing via `tc_scan_cond`, applied only to typed `Result` `.value`/`.error` members so dynamic/`any` targets stay unchecked); slice 5 adds read-only Result callback return-type inference for unannotated/partially-annotated single-parameter named callbacks (`map_ok`/`and_then` result typing from receiver-`T` param inference plus homogeneous terminal `return` bodies, and `and_then` non-`Result` callback return rejection via `type.argument_mismatch`); slice 6 extends `tc_check_container_lit` so scalar/class (`int`/`string`/`bool`/class) expected types reject `list`/`map` literals (including heterogeneous literals whose whole-expression type is unknown) at exact literal spans under the enclosing site's mismatch code); slice 7 adds `while` loop guard narrowing and compound `&&` conjunction guard narrowing in `if` then-branches (`||` then-branches and loop reassignment invalidation remain conservative); slice 8 adds `type.return_mismatch` all-paths missing-return checks on annotated known non-`void` top-level functions and non-`init` class methods via `tc_body_guarantees_return` (bare-return bodies de-duplicated) at exact declaration spans; slice 10 resolves single-hop immutable `val` aliases (`val f = cb`) of named `map_ok`/`and_then` callbacks via `g_tc_cb_alias`/`tc_cb_target_name` for callback parameter/`and_then` return checks and result-type inference, while mutable `var` and dynamic callback targets remain untracked (slice 16 extends `tc_cb_target_name` to cycle-bounded multi-hop chains of up to 16 immutable `val` hops so multi-hop aliases participate in the same callback checks and result-type inference; slice 17 infers unannotated callback return types through conservative straight-line top-level `val` local temporaries in `tc_cb_infer_rtype`, bailing out without warnings on `var`/shadowing/branching/unknown types); slice 18 proves non-fall-through for literal `while true` loops without body `break` (`tc_body_has_break`) in missing-return checks without changing bare-return checks or pre-existing fixture outputs); slice 11 adds sound `||` `else`-branch inverted disjunct guard narrowing via `tc_narrow_disj_guards` (`||` then-branches remain unnarrowed and mixed `&&` disjuncts conservatively skipped); slice 12 checks `value_or` fallback list/map literals whose whole-literal type is `""` via `tc_check_container_lit` (`type.literal_element_mismatch` on bad items, `type.argument_mismatch` on scalar/class-expected literal shapes; `any`/`*` wildcards skipped); slice 13 checks `fstart`/`fstop` unknown-kind `for` start/stop list/map literal bounds via `tc_check_container_lit` against `int` under `type.for_bound_mismatch` at literal spans, keeping unannotated dynamic bounds clean; slice 14 checks unknown-kind list/map literal arguments to strict string builtins `file_exists`/`read_file`/`write_text_raw` via `tc_check_container_lit` against `string` under `type.argument_mismatch` at exact literal spans, keeping untyped params clean; slice 15 audits method-argument/member-assignment literal paths (already covered) and checks unknown-kind map index key / list and string index list/map literals via `tc_check_container_lit` under `type.index_key_mismatch`/`type.index_type_mismatch` at exact literal spans, keeping dynamic untyped index expressions clean  Task 55 closure of unsound/blocked P0-2 paths: member-target guard narrowing is UNSOUND (Task 34 counterexamples recorded), mutable `var` callback alias tracking UNSOUND (rebinding after capture), `||` then-branch narrowing UNSOUND (disjunctive truth does not constrain each disjunct on left-true path — only `else`-branch inverted disjuncts are sound and implemented), non-linear/non-conservative callback return inference UNSOUND, non-literal/break loop missing-return proofs UNSOUND, and `m.remove` return-kind change conflicts with `tests/container_method.lum` (pinned `int`). Remaining sound P0-2 large design item: AST-integrated type nodes on all nodes + isolated per-module type contexts (blocked by global merged `g_type_decls` whole-program typecheck, TD-005). |
| P0-3 | Generic type representation, generic functions/classes, erasure; constraint syntax reserved | P0-2 | **PARTIAL (generic functions `fn<T>` and bounded generic classes `class<T>` implemented Tasks 65/72/75; explicit call-site `<T>`, generic-class generic bases and generic-class interface lists NOT IMPLEMENTED; `T: Iface` type-parameter bounds implemented in Task 80 and generic classes with a non-generic base implemented in Task 81)** (Task 55 verified: `TYPE_SYSTEM.md` lines 35–36 and 93 record `float`, `any`, and generic type parameters not implemented; only `[]T`/`list<T>`/`map<K,V>`/`Result<T,E>` annotation shapes and container key inference are checked; `fn id<T>(x: T)` / `class Box<T>` generic parameter syntax is not a supported checked feature). Original gate: positive/negative generic tests and self-host fixed point  Task 46 aligns `map<K,V>` key inference across `m.keys()` (`[]K`) and `for-in` key bindings with existing index/method key-type checks (eliminating false positives and false negatives on non-string key annotations while keeping `map<string,...>` behavior unchanged).  Task 58: erasure/type-node plan documented in `TYPE_SYSTEM_DESIGN.md` (`Generic type-node and erasure implementation plan (Task 58)` — runtime-erased representation, `tc_type_node` canonical nodes, side-table `g_decl_tparams` rule so AST tuple layout never changes, Phases A–C for future `fn <T>`/`class <T>` params); user type parameters still NOT IMPLEMENTED. Landed checked generic-shape slice: `tc_check_result_ok_arg` closes `ok(<heterogeneous literal>)` `Result<*,*>` wildcard escape at all 7 expected-type boundaries with zero false positives on dynamic/unannotated inputs.  Task 65: top-level user generic functions `fn name<T>(...)` IMPLEMENTED (runtime-erased compilation, inference-only calls, `g_type_decls` optional 6th field `tparams` validated by `mc_valid_ty_entry` and round-tripped through `--module-cache`, `["tparam"]` type nodes, left-to-right direct-`T` binding + param/return substitution under `--typecheck`; 4 test groups incl. cross-module cache hits and negative return/init/arg diagnostics). Still remaining: `class Box<T>`, `list<T>` parameter inference, explicit `<T>` call syntax, `T: Iface` constraints.  Task 72: generic container-parameter inference implemented (`list<T>`, `map<K,V>`, `Result<T,E>` nested patterns via `tc_gen_unify_nodes` structural `tc_type_node` unification in `tc_gen_bind_tvals`) with 4 exact negative return/argument mismatch diagnostics and zero false positives on dynamic/empty/heterogeneous inputs. Remaining P0-3: `class<T>`, explicit `<T>` call syntax, `T: Iface` constraints.  Task 75: generic classes `class Box<T>`/`class Pair<A,B>` first bounded slice implemented (runtime-erased ordinary classes, `cls_tparams` cache-validated `g_type_decls` entries, `gclass` type nodes for type-position `Box<int>` annotations with arity/arg validity, inference-only constructor `Box(5)` binding from `init`, field/method type substitution on receivers, class tparam scope in method/field checks). Explicit `<T>` call syntax, generic-class inheritance/interface lists, and `T: Iface` bounds remain for follow-up slices per `TYPE_SYSTEM_DESIGN.md` plan.  Task 80: `T: Iface` type-parameter bounds implemented (optional `: IfaceName` per type parameter on top-level generic functions and generic classes, cache-validated 7-field `fn` / 5-field `cls_tparams` bounds lists, `type.bound_unknown` + `type.bound_mismatch` under `--typecheck` at call sites, constructor calls and `gclass` annotation arguments, nominal Task 76 conformance, erased runtime, zero new false positives); explicit `<T>` call-site type arguments and generic-class inheritance/interface lists remain.  Task 81: generic classes may extend a non-generic base class (`class C<T>: Base`), with parse-time rejection of resolvable generic bases, a `type.generic_base_unsupported` typecheck guard for forward and module-qualified generic bases, `gclass` receivers resolving to their base class for nominal interface conformance (so inherited conformance satisfies interface value positions and Task 80 bounds), and `init` excluded from override signature checks; generic-class generic bases and interface conformance lists remain. |
| P0-4 | Nominal interfaces/traits and class conformance checks | P0-2/P0-3 | **PARTIAL (Task 66/76 landed module-local interfaces, strict conformance, and interface-typed value positions/calls; Task 82 landed `export interface`, cross-module conformance and cross-module visibility; interface inheritance NOT IMPLEMENTED)**: `interface` is not in `kw_in` (`lumoc.lum:475`, 22 keywords) and there is no trait/conformance checker. Blocked on P0-3 type representation and method-signature AST design. Minimal next step: spec-only nominal interface design in `TYPE_SYSTEM_DESIGN.md` (single conformance list, no multiple inheritance, method signature match rules) after generic type nodes exist. Original gate: class/interface tests; no multiple inheritance or operator overloading  Task 58: spec-only phase-1 nominal-interface specification written in `TYPE_SYSTEM_DESIGN.md` (`Nominal interface phase-1 specification (Task 58 design only, NOT IMPLEMENTED)`): single class base first rule, explicit nominal conformance, no interface bodies/fields/default methods/operator overloading/multiple class bases, exact non-wildcard signature matching, `type.interface_mismatch` code plan, `interface` reserved-keyword compatibility audit (0 identifier hits in tests/examples), 3-slice implementation plan.   Task 76: interface-typed value positions implemented (`x: I` annotations in local/global init, assignment, argument and return boundaries via `tc_type_compat_to_expected` nominal class->interface check and `iface` type nodes, plus interface receiver `mcall` return/arg/unknown-method checking from interface signatures). `export interface`/cross-module interfaces and interface inheritance remain for follow-up slices.  Task 82: `export interface` parses in entry and module scope, interface declarations carry `[owner_mod_id, exported]` in a cache-validated 5th field, exported interface names join the module export table unrenamed (`import { Iface }`, `class C: m.Iface`), deferred class-header conformance converts interface parents into `cls_ifaces` entries before `cls_collect`, and cross-module private interfaces report `type.interface_not_exported` (declaration type texts) or a clear compile error (class headers); interface inheritance and `local`-annotation visibility remain. |

Alternative module/type designs and their risks are analyzed in the design
documents; implementation must not begin until the syntax and compatibility
choices are approved.

### P1 — Libraries and project infrastructure

| ID | Deliverable | Depends on | Acceptance |
|---|---|---|---|
| P1-1 | Unified error contract and `Result`/`Error` values; structured diagnostics | P0-2 | **PARTIAL**: dynamic Result/Error library in `lib/result.lum`, Result-returning `read_text`/`write_text` in `lib/io.lum`; typecheck/parse/module/runtime diagnostics have stable codes; typecheck-only `Result<T,E>` generic annotations, structural equality, and `ok`/`value_or`/`map_ok`/`and_then` type contracts plus `if r.ok`/`else` control-flow narrowing implemented (runtime-erased); line:col:width spans implemented for parse/type expression checks and hooked windows-x64 runtime errors including member assignment (JSON `width` additive)  Task 51: `lib/io.lum` `append_lines(path, [])` fixed to no-op (`ok(0)`, no stray newline, no rewrite) on existing files while still creating empty missing files or returning `io.write_failed`.  Task 61: binary-exact `copy_file`/`copy_file_ok` and `read_binary`/`read_binary_ok`/`write_binary`/`write_binary_ok` landed purely in `lib/io.lum` using existing `__os_read_file`/`__os_write_file` intrinsics and `rt_alloc`/`__load8`/`__store8` (`RT_READFILE` assembly never strips BOM — stripping was only in `runtime.lum` wrapper). Preserves BOM/NUL/0xFF/empty files; Result codes `io.not_found`/`io.read_failed`/`io.write_failed`; warning-free in all typecheck modes; default executables and FP byte-identical. Directory listing remains unexposed (`__os_list_dirs` glob/non-glob return ambiguity probed in Task 61).  Task 68: pure-Lumono `lib/sha256.lum` (`sha256_hex` byte-exact, `sha256_file_hex` Result helper over `read_binary`) landed and verified against FIPS-180 KAT and Python `hashlib.sha256` on 46 binary payloads up to 64 KiB; J3 hash-verification slice of native registry plan complete (zero compiler/runtime changes). |
| P1-2 | Minimal cross-platform standard library (I/O, strings, lists/maps, math/time where target-appropriate) | P0-1, P1-1 | **PARTIAL**: `lib/math.lum`, `lib/collections.lum`, `lib/strings.lum`, `lib/maps.lum`, `lib/time.lum` (calendar/duration + monotonic `now_ms` + windows-x64 wall-clock `now_unix_ms`/`unix_seconds` via `__os_time_unix_ms`/`GetSystemTimeAsFileTime`), `lib/result.lum`, `lib/io.lum` (including Result-returning `replace_text`/`prepend_text`, `append_line` and `*_ok` wrappers), raw `__os_time_ms()`/`__os_time_unix_ms()` monotonic and wall-clock intrinsics on `linux-x64`/`linux-arm64` phase-1 AST/IR via `clock_gettime` and on `windows-x86` AST/IR via PE32 IAT `GetTickCount`/`GetSystemTimeAsFileTime` (32-bit wrapping values; `lib/time.lum` wrapper module still full-x64-only because of `strings.lum` string indexing and `result.lum` member lowering); broader IO and `lib/time.lum` wrapper portability remain Task 38: pure-Lumono `lib/io.lum` `append_file`/`append_file_ok` Result helpers compose `read_text`+`append_text` (stable `io.not_found`/`io.write_failed` codes, zero runtime/compiler edits).  Task 45: pure-Lumono `lib/io.lum` `touch_file`/`touch_file_ok` Result helpers compose `file_exists`+`write_text` (no-clobber create-if-missing, stable `io.write_failed` code, zero runtime/compiler edits).  Task 51: re-verified `lib/time.lum` phase-1 blockers with exact messages (`strings.lum` line 26 `s[i]` -> `<backend> backend: indexing requires a list or map (line 26)`; `result.lum` line 31 `r.ok` -> `unknown member base (line 31)` on x86/x86_64/arm64, while raw `__os_time_ms` compiles on all three); `read_file` BOM-strip confirmed (`EF BB BF` dropped, non-BOM bytes exact) so binary-exact `copy_file` deferred.  Task 61: deeper `lib/time.lum` phase-1 blocker evidence recorded in `STANDARD_LIBRARY.md` — `strings.lum` `substring` itself loops `s[i]` (40 sites), `substr` builtin missing on phase-1 (`YF_substr`/`XF_substr`/`AF_substr`), full x64 `s[i]` returns 1-char string and `SEMANTICS.md` §11 declares `s[i]` full-chain-only; `cls_of_expr` resolves `cls_var_get` from local initializers only so `r: Result` typed param `r.ok` still fails `unknown member base` on x86/x86_64/arm64. |
| P1-3 | Project manifest, build command, dependency declaration, local packages, lockfile, target config | P0-1 | **PARTIAL first increment**: `lumono_build.py`, `lumono.toml` local packages and semver constraints, `--package` map and package-qualified imports, repeatable local directory registries (`--registry`) with highest-matching-version selection, dependency checksums, dependency-cycle detection, deterministic `lumono.lock`, `--locked` verification, fingerprint build cache, Windows/Linux target invocation; remote URL registries with highest-version/source-priority resolution, validated index caching and `--offline` cache reuse, content-addressed `--registry-cache`, and `--module-cache DIR` pass-through to the compiler raw-AST cache exist, plus `--module-fingerprints` dry-run per-module/interface/graph fingerprints (opt-in `--save-module-state`, default build path unchanged), `--incremental` opt-in per-module affected-module report/state persistence/auto raw-AST cache, and lockfile remote content pinning (`registry_url` + per-package canonical `remote_pin` enforced by `--locked` online and `--offline`, including cached-index tamper detection), and remote external ZIP/tar/tar.gz archive support (`archive` URL + optional `archive_sha256` in `registry.json`) with content-addressed blob + by-url pointer caching (`<remote-cache>/archives/blobs` and `by-url`), pinned online blob reuse without re-download, `--offline` archive cache reuse and hash verification, safe ZIP/tar/tar.gz extraction (traversal/symlink rejection, binary-asset preservation), deferred cache commit on full index success (no cache pollution on failure), and lockfile `remote_pin` pinning of archive specs (`PACKAGE_SYSTEM.md`); native compiler `--registry <dir>` local lookup implemented (direct `<root>/<pkg>/lumono.toml` plus highest local `<root>/<pkg>/<version>/lumono.toml` version subdirectories with `--package` precedence and interface-cache context salt isolation); native semver-constraint matching implemented via `--constraint <pkg>=<range>` (Task 56; automatic `[dependencies]` table reading still Python); native remote `registry.json` resolution remains  Task 55: remote URL registries (`registry.json` online/offline/archive/pinning) are implemented and verified in Python `lumono_build.py`; remaining native `lumoc` semver-range version selection and native remote HTTP/JSON fetching are intentionally deferred as recorded in P0-1 row note. |
| P1-4 | Target semantic/parity pass and documentation sync | Gate 0 | **DONE (contract pass)**: verified per-target matrix + explicit portable/non-portable contract in `SEMANTICS.md` §11; `semantic_contract_portable` runs identically on full chain/interpreter/windows-x86 and compiles for Linux PIE targets; `semantic_contract_x64`/`semantic_contract_x86`/`semantic_contract_gc.fail` pin target-specific behavior; runtime alignment of non-portable items remains an explicit future decision (TD-006/TD-007) |

### P2 — Longer-term capabilities

| ID | Deliverable | Depends on | Notes |
|---|---|---|---|
| P2-1 | Thread/async model, Future/Promise, scheduler | P0-2, P1-1, P1-2; GC thread-safe roots | **DESIGN DRAFT**: isolated worker heaps + copied messages + Future/scheduler proposal in `CONCURRENCY_DESIGN.md`; no syntax/runtime yet  Task 55: all 5 `CONCURRENCY_DESIGN.md` open questions resolved with concrete phase-1 semantics; runtime implementation remains blocked on process-global GC/allocator state (`runtime.lum:520/523/524`, non-atomic `rt_alloc` check/bump at `runtime.lum:689-690`) and single fixed `STACK_TOP`/`GCROOTS` emission (`lumoc.lum:2634-2643`, `3920`, `3930-3933`); planned `RtContext` migration path recorded in `CONCURRENCY_DESIGN.md` (intentional runtime ABI change, not default-byte-identical).  Task 61: added concrete 128-byte `RtContext` field-offset table and 4-step mechanical `emit_runtime` patch plan in `CONCURRENCY_DESIGN.md` (current label/line touch points verified). Explicitly not landed in `emit_runtime` because context-indirection loads alter default user executable bytes (requires separately approved runtime ABI/FP increment).  Task 74: added non-perturbing pure-Lumono cooperative phase-0 `lib/coop_future.lum` (`CoopPool`/`CoopFuture` with `concurrency.queue_full`/`concurrency.not_ready`/`concurrency.await_in_worker` semantics, explicitly single-thread and NOT isolated heaps). Does NOT close P2-1 OS-thread concurrency — `RtContext` ABI migration still gated on default-exe byte approval. |
| P2-2 | Formatter and JSON diagnostics | Gate 0/P0-2 | **PARTIAL**: `lumono_diag.py` JSON wrapper, native `lumoc --diagnostics=json` compile/type/lex channel with additive `width`, line:col:width spans on parse/type checks and hooked windows-x64 runtime errors (including member assignment `rt.member_assign`/`rt.unknown_field`), and conservative `lumono_fmt.py` (including multi-line string content byte-preservation on opening lines, Task 32); full AST-span-aware expression layout remains Task 37: invalid-UTF-8 file/stdin input exits `2` cleanly with `formatter error:` (no traceback, exit `1` reserved for `--check` diffs, input files never modified). Task 40: leading UTF-8 BOM preserved consistently across file `--check`/`--write` and stdin (no silent BOM loss, idempotent).  Task 44: `lumono_diag.py --context` resolves source via `lumoc`-style option-value skipping + first positional input (no `-o`/option-value `.lum` decoys) and strips a leading UTF-8 BOM for line-1 `source_line`/`source_caret` parity.  Task 48: `lumono_fmt.py` `--check`/`--write` now detect and apply CRLF/lone-CR to LF line-ending normalization for both files (`read_bytes().decode`) and stdin (no pre-comparison normalization), with file/stdin byte parity and idempotency.  Task 55 blocker check: AST-span intra-expression formatter is blocked on missing AST span-tree export — `lumoc.lum` has `--emit-ir` (CFG text without full expression layout spans) and `--emit-ast` is absent (0 occurrences); `lumono_fmt.py` is a 140-line conservative line-based formatter. Minimal next slice: add opt-in `lumoc --emit-ast <input.lum>` emitting a pure JSON AST tree with existing `expr_span`/`g_node_spans` line/col/width (zero effect on default compile), then build a separate span-driven expression layout pass over `--emit-ast` JSON with byte-parity/idempotency gates.  Task 59: `lumoc --emit-ast <input.lum>` implemented (opt-in pure JSON `lumono-ast-v1` pre-rename AST span tree with strict JSON string escaping, `g_node_spans`/`expr_span` line:col:width spans, JSONL diagnostics + exit 1 on parse failure, no exe written, default compile bytes unchanged). Remaining P2-2 work: build a conservative opt-in span-aware expression formatter consumer over `--emit-ast`.  Task 60: opt-in `lumono_fmt.py --ast-reflow [--lumoc <path>]` landed using Task 59 `--emit-ast` spans for safe multi-line continuation indentation (skips all string- or comment-bearing spans; idempotent, default formatter bytes unchanged). Remaining broader formatter work: full expression reflow with string/comment-aware token stream and line splitting/joining.  Task 70: `--ast-reflow` extended to multi-line `fn`/`method` parameter lists (parameter parens bracket-matched from AST spans so body braces untouched; idempotency and mode parity tested). |
| P2-3 | LSP, debugger, documentation generator, reusable unit-test framework | P0-2, P1-1 | Needs diagnostics/spans and stable modules  Task 55 blocker check: LSP/debugger/doc generator/unit-test framework remain NOT STARTED. All four depend on a machine-readable AST + symbol/type graph export (same `--emit-ast` prerequisite as P2-2) and stable cross-module type signatures (P0-3/TD-005); debugger additionally needs line-table/COFF or PE debug directory emission and a debug adapter transport. Minimal next slice: after `--emit-ast`, build a standalone Python AST-doc extractor producing deterministic Markdown/JSON API summaries from `export` signatures (zero compiler runtime impact).  Task 59 + Task 62 DONE the smallest next step: AST export (`lumoc --emit-ast`) plus standalone doc generator (`lumono_doc.py`, `lumono-doc-v1` JSON and Markdown with exact type-annotated signatures, exported filtering, `--all`, deterministic output, clean exit-2 errors). LSP, debugger, and reusable unit-test framework remain NOT STARTED (LSP needs incremental symbol/type graph + JSON-RPC server and module type stability; debugger needs line-table/debug directory emission + DAP transport; unit-test framework can be designed over existing `--package`/test runner conventions as a separate stdlib/test-runner design).  Task 70: pure-Lumono `lib/testkit.lum` `TestSuite` assertion/reporting class added (`check`/`check_int`/`check_str`, `report()`, `exit_code()` for `main()` exit status; deterministic non-aborting failure reporting, verified exit 0 and exit 1 cases with byte-identical typecheck executables). LSP and debugger remain unimplemented (external design prerequisites).  Task 77: discovery-based compiled user test runner `lumono_test.py` implemented (`test_*.lum` discovery or explicit files, temp-dir compile cleaned in `finally`, test-dir cwd for relative imports, `passed`/`failed`/`timeout`/`compile_error` statuses, deterministic timing-free JSON, exit 0/1/2 contract, verified source immutability). LSP and debugger remain unimplemented (large design/external prerequisites).  Task 79: function-level test discovery `--functions` mode added to `lumono_test.py` (finds exported zero-arg `test_*` functions via `--emit-ast` and runs each in an isolated temporary driver importing the module namespace; `--match` filter; ignores non-exported/non-`test_` helpers and module `main`; deterministic output; source dirs untouched). LSP and debugger remain unimplemented (large design/external prerequisites).  Task 83: `--emit-ast` now emits an additive per-module `types` array of stable symbol/type records (`fn`/`method`/`field`/`var`/`iface`/`cls_ifaces`/`cls_tparams` with params/returns/types, tparams, bounds and interface export flags, raw names, deterministic declaration order, `local` entries excluded) while `format` stays `lumono-ast-v1`, default compilation stays byte-identical and `lumono_doc.py`/formatter/`lumono_test.py --functions` are unaffected; LSP and DAP debugger remain unimplemented. |
| P2-4 | Installer packaging and registry integration | P1-2/P1-3 | **PARTIAL**: PowerShell install/uninstall scripts with manifest, per-file SHA-256 verification, optional association/PATH, uninstall ownership checks, and reinstall cleanup of stale owned files; signed packaging/clean-machine acceptance remain  Task 52: `Resolve-ContainedPath` trailing-separator containment now enforced in `-Verify`, uninstall deletion, and reinstall old-manifest cleanup (blocks sibling-prefix `../inst_evil/...` escapes), plus `-Verify` `BADHASH`/empty-table/JSON error hardening; signing re-verified blocked (`signtool.exe` and Windows Kits `10\bin` absent, 0 of 8 `CurrentUser` certs have code-signing EKU — never faked), clean-machine acceptance still pending.  Task 63 fresh re-audit (2026-12-25): `signtool.exe` None, Windows Kits `10\bin` absent, `Cert:\CurrentUser\My` 8 certs / 0 code-signing EKU; `install_lumono.ps1` containment/`BADHASH` hardening from Task 52 remains current. Signing remains blocked on real tools/certificates — never faked. |

### Dependency order

```text
Gate 0 -> P0-1 (modules) -> P0-2 (type core) -> P0-3/P0-4 (generics/interfaces)
                         \-> P1-1 (errors) -> P1-2 (stdlib) -> P1-3 (packages)
P0-2 + P1-2 + GC thread-safety -> P2-1 (concurrency)
P0-2 + P1-1 -> P2-2/P2-3 (tooling)
P1-2/P1-3 -> P2-4 (installer)
```

### Small-step execution rule

Each task is split into independently testable changes: add frontend data
structures/tests first, keep old semantics behind the current path, update
examples/docs, run the full regression, and verify the self-host fixed point.
Do not combine module, type, and error-system rewrites in one batch.

## Phase 0 — Windows x64 baseline (DONE)
- Self-hosted `lumoc.lum` → PE32+ exe; runtime.lum GC; closures/class/map;
  block scopes; 16 params; dual-chain tests; line-numbered compile errors.
- Self-host byte fixed point and legacy CLI preserved.

## Phase 1 — Multi-target scaffold + Android ARM64 minimal closed loop (DONE — scope below)
Implemented:
- CLI: `--target windows-x64|android-arm64`, `--shared`, `-o`, `--jni`,
  `--runtime`, `--help`, `--targets`; legacy positional invocation unchanged.
- Shared frontend (`frontend_parse` = lex + parse + block-scope rename).
- AArch64 backend subset (PIC, integer/bool, control flow, functions, 6 JNI int
  params) + x86-64 backend subset (PIC, SysV ABI, 4 JNI int params) + shared
  ELF64 writer (machine 183/62, minimal section headers for Android 16 bionic).
- Targets: android-arm64, android-x64, linux-arm64, linux-x64 shared objects
  (Linux targets support optional `--jni`; otherwise plain exported symbols).
- Windows x86 (32-bit) PE32 executable backend (`--target windows-x86`),
  integer subset + print(int)/exit code, verified on Windows x64 via WOW64.
- Strings + print on ARM64/x86-64 ELF and Windows x86: string literals,
  local string variables, `print(int/string)` via raw `write` syscall or
  WriteFile; static string pools.
- Shared frontend string type inference (`infer_string_types`): flow-insensitive
  fixed-point propagation for locals/params/return values, used by backends to
  select integer vs string print paths; enables string params/returns and
  `greet(getName())`.
- Strict string/int validation (`validate_string_program`) enabled for new
  backends: rejects mixed `+`, invalid assignments/returns/conditions;
  target-specific `.fail` cases in tests/target_errors.
- String concatenation with dynamic allocation (`+`): ELF uses anonymous mmap
  (x86-64 syscall 9, ARM64 syscall 222), Windows x86 uses VirtualAlloc;
  allocation is managed by the GC heap.
- GC foundation on all three new backends: 16/32-byte object headers, page
  allocations, 1MB threshold, conservative stack-root mark-sweep, munmap /
  VirtualFree, adaptive threshold, `gc()` intrinsic returning freed count;
  ELF RW PT_LOAD at vaddr 0x10000; PE32 section RWX. Currently only dynamic
  strings are heap objects; object graph marking is still pending.
- Lists on x86-64, ARM64 and Windows x86: list/data heap objects, literals,
  len/index/index-assign/push/for-in, int/string elements only; shared list
  type inference + strict validation. All three backends now iteratively mark
  object payload graphs; gc_list_stress verifies live lists survive GC.
- Maps on x86-64, ARM64 and Windows x86: list-payload alternating key/value
  entries, string keys, uniform int/string values; literal/len/index get+set/
  has/get/remove/keys/for-in; gc_map_stress verifies live maps survive GC.
- Closures (phase 1) on x86-64, ARM64 and Windows x86: nested function lifting,
  function values in variables/params/lists, indirect call dispatch, self
  recursion, snapshot capture env; gc_closure_stress verifies closure/env
  objects survive GC. No classes/bound methods or shared outer-cell write-back.
- Classes (phase 1) on x86-64, ARM64 and Windows x86: field flattening across
  inheritance, lifted methods with self env, constructors/init, super calls,
  field read/write, method calls and bound methods; class_basic verified on
  Windows x86, x86-64 emulator and physical ARM64 phone. Field type annotations
  and method/bound-method return string inference now work; class_strings
  verified on the same three targets. `str()` (int-to-string) is implemented
  on all three backends and full tests/class.lum passes on all three targets.
- Physical ARM64 Android 17 phone verification: linux-arm64 static PIE strings/
  GC/lists run via adb; Android ARM64 JNI APK loads native lib and logs
  `Lumono compute(10) = 183`.
- Runtime GC: fixed `RT_ALLOC_GROWN` 64 MB commit-boundary block-size metadata register restore (`mov rcx, r13`), removed all temporary parser/AST/dispatch GC root workarounds, and verified self-host fixed point with normal runtime GC at 848,896 bytes (two self-compiles byte-identical). Added startup guard
  in `rt_gc_run` for uninitialized `rt_gc_heads`.
- Wall-clock timestamp (2026-12-23): `__os_time_unix_ms` intrinsic +
  `RT_TIME_UNIX_MS` (`GetSystemTimeAsFileTime`, 11th kernel32 import, IAT
  directory 88->96 bytes), `lib/time.lum` `now_unix_ms()`/`unix_seconds()`
  (windows-x64 only; other targets reject at compile time), property tests and
  a windows-x86 rejection test; self-host fixed point now 850,944 bytes
  (SHA-256 byte-identical), regression 170 passed.
- DONE: full x64 runtime and x86-64 phase-1 maps use a lazy 64-bucket hash
  index at 8+ keys; ARM64/Windows x86 phase-1 still use list-payload linear
  scanning.
- DONE: all three phase-1 GCs (x86-64 ELF, ARM64 ELF, Windows x86 PE32) reuse
  freed blocks through a free list before fresh allocation.
- DONE: x86-64 ELF GC bump-allocates 16-byte-aligned objects from 1MB slabs;
  free-list reuse still takes priority.
- Linux static PIE executables (`--target linux-x64 --exe` and
  `--target linux-arm64 --exe`), entry `_start` calling main then exit syscall;
  verified on Android emulator kernels (x86_64 API 36 and ARM64 API 28).
- Windows x64 backend untouched; full language still only on x64.
- Tests: cross_target.lum compiles to Windows exe, Android/Linux ARM64 and
  x86-64 ELF; ELF validator + AArch64 instruction emulator confirms
  `compute(1)=1, compute(5)=26, compute(10)=183`.
- Real Android 16 x86_64 emulator (WHPX): Kotlin Gradle APK installed, JNI call
  logged `LumonoDemo: Lumono compute(10) = 183`, activity displayed same text.
- Windows x86 PE32 executable runs on this host and prints 183 (exit 0).
- Android Kotlin/Gradle project with Gradle 8.9 Wrapper, AGP 8.7.3, Kotlin
  2.2.10, `android/build.cmd` (and `build.ps1`) reproducible build script;
  build verified and Kotlin APK installed/run on Android 16 x86_64 emulator.

Verified here: ELF headers/dynamic/hash/dynsym, emulated ARM JNI/plain ABI,
Windows/ARM results consistent, x86-64 Android 16 emulator APK/JNI end-to-end,
Windows x86 PE32 on WOW64, Linux static PIE on x86_64/ARM64 Android emulators.
String params/returns verified on Windows x64/x86 and both Linux static PIE
targets (emulator kernels).
String concat verified on Windows x86 and both Linux static PIE targets;
strict type errors verified.
NOT verified here: Kotlin Gradle APK on an ARM64 Android runtime (ARM64 TCG
emulator unstable; physical phone was disconnected when the Kotlin APK was
built; ARM64 JNI `.so` was verified on the phone via the Java Activity APK);
Linux host glibc/dynamic-linker environments.

Next inside Phase 2:
- Add nested container values and full map semantics.
- Replace per-object page allocation with slab/arena on ARM64/x86; implement string
  comparisons; remove map phase-1 limits (non-string keys, missing-key get,
  nested values).
- Android x86 (32-bit) optional; validate ARM64 JNI `.so` on a real device;
  Windows x86 is EXE-only (no DLL/shared); Windows ARM64/macOS ARM64 longer term.

## Phase 2 — Real IR + architecture decoupling (IN PROGRESS)
- DONE: unified target registry (`target_specs`/`target_lookup`/`target_compile`,
  OS/arch/ABI/format/outputs fields, `--target-info` JSON) replacing main's
  target if-chain.
- DONE: shared expression IR + constant-folding optimizer used by all targets
  (`--opt-report` reports folded count); compiler self-host fixed point kept.
- DONE: ABI syscall adapter (`abi_syscall`, `g_abi`) and basic object write
  adapters (`format_write_elf/pe64/pe32`).
- DONE: minimal CFG-style linear stack IR (`cfg_*`, `--emit-ir`) with no-op
  peephole optimization for int/bool/control-flow subset.
- DONE: Windows x86 backend consumes CFG IR for int/control-flow subset
  (`y_ir_gen_fn`, `PE32, IR`), legacy AST fallback retained.
- DONE: x86-64 ELF/shared backend consumes CFG IR (`x_ir_gen_fn`,
  `ELF64, IR`) for int/control-flow subset.
- DONE: ARM64 ELF/shared backend consumes CFG IR (`arm_ir_gen_fn`,
  `ELF64, IR`) for int/control-flow subset.
- DONE: shared `cfg_opt` constant branch elimination, invoked by all three IR
  backends.
- DONE: CFG IR string subset (literals, concat, strlen, int-to-string, typed
  mixed print) consumed by all three IR backends; shared type inference now
  traverses arguments of builtin calls.
- DONE: CFG IR list subset (literals, len, index get/set, push) consumed by all
  three IR backends.
- DONE: CFG IR map subset (literals, len, index get/set, has/get/remove/keys)
  consumed by all three IR backends.
- DONE: CFG reachability analysis + unreachable block elimination in `cfg_opt`.
- DONE: table-driven ABI/format registries and redundant jump/label cleanup in
  `cfg_opt`.
- DONE: CFG block-local constant propagation and constant folding, plus integer
  identity peepholes (`x + 0`, `x * 1`, etc.), shared by all three IR backends.
- NEXT: migrate Windows x64 full backend to consume shared IR and extend IR
  with class/closure;
  format writer adapter API (ELF/PE/Mach-O) and platform runtime adapter API;
  further algebraic simplification, dead code, simple register allocation.

## Phase 3 — Language & runtime depth (DESIGN)
- Modules/import, minimal stdlib (string/list/map APIs, math, file/system).
- Error handling and consistent diagnostics across all targets.
- Type inference (optional annotations; no heavy static typing).
- Mobile GC tuning (bounded pause, lower memory); Android ABI/JNI richer types.

## Phase 4 — Agent tooling & benchmarks (DESIGN)
- Machine-readable language spec JSON; DONE: `lumoc --explain [<feature>]` queries backed by a table mirrored from `spec/features.json` (drift checked by `run_tests.py`).
- JSON diagnostics mode; formatter; AGENTS.md kept as short context.
- Token-efficiency benchmark suite with honest tokenizer methods, plus
  compile/run time, peak memory, edit-change size, repair-round metrics.
- **PARTIAL benchmark slice**: `benchmarks/token_bench.py` covers micro and
  multi-file tasks, syntax-error diagnostic feedback tokens, bugfix edit-change
  size, documentation token estimates, `--json` output, and honest toolchain
  detection/skips. `benchmarks/peak_mem.py` (Task 53) adds reproducible Windows
  peak working-set measurement (`psapi.GetProcessMemoryInfo` queried after exit
  before `CloseHandle`): measured `lumoc.exe` self-compile median 247.61 MiB and
  `tests/basic.lum` compile median 28.98 MiB (5 runs each, recorded in
  `benchmarks/peak_mem_results.json` and `DATASET_CARD.md`). Real agent
  repair-round metrics, independent agent first-compile success, and cross-language
  C/Kotlin peak memory remain unmeasured because no external agent CLIs
  (`claude`/`codex`/`aider`/`kimi`/`trae`) and no `gcc`/`clang`/`cl`/`kotlinc`/`java`
  are present on this host (never fabricated).

## Cross-cutting — Low Learning Cost (ACTIVE)
- Hard gate for all language changes: reuse existing mechanisms first; evaluate
  learning, implementation, maintenance, and token cost before adding syntax.
- DONE: `LEARNING_COST.md`, machine-readable `spec/features.json`, mandatory
  `AGENTS.md` gate, and automated feature-spec validation.
- DONE (Task 54): `lumoc --explain [<feature>]` backed by `spec/features.json`
  (embedded ASCII-safe table for id/level/status/cost/syntax/semantics; `run_tests.py`
  asserts exact equality with `spec/features.json` for all 24 features so edits to
  those fields cannot drift silently). Remaining follow-up: keep examples, costs,
  and interpreter/compiler behaviors in sync and consider deep links if needed.

## Cross-cutting — Examples + Templates (ACTIVE)
- DONE: `examples/features/` with 9 topic packages, each containing
  basic/practical/complex/error + expected output/error.
- DONE: `templates/language-feature/`, `templates/compiler-module/`,
  `templates/stdlib-module/`, and runnable template checks.
- DONE: current implementation docs `LANGUAGE_SPEC.md`, `GRAMMAR.md`,
  `TYPE_SYSTEM.md`, `SEMANTICS.md`, `STANDARD_LIBRARY.md`, `AI_GUIDE.md`.
- RULE: every new language feature/compiler module/library module must include
  runnable examples, reusable templates, affected-doc updates, and verification.

## Cross-cutting — Installer (PLANNED)
- The future Windows installer must install the native runtime/toolchain and
  register the `.lum` file association as part of installation, not only copy
  executables. Uninstall must remove only installer-created registry entries and
  preserve user source files. See `INSTALLER_REQUIREMENTS.md`.

## Long-term targets
- Windows x64 (done), Android ARM64 (in progress), Linux x64/ARM64,
  Android x64, Windows ARM64, macOS ARM64, optional x86-32.
