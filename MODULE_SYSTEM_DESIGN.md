# Lumono Module System Design (Proposal)

Status: **first core implemented; remaining design is a proposal**.
Implemented core: relative namespace `import "./path.lum" as alias`, named `import { add, PI as pi } from "./path.lum"`, package-qualified `import "mathlib/src/mathlib.lum" as alias` through the `--package name=path` map (or native `--registry <dir>` local `<root>/<pkg>/lumono.toml` or `<root>/<pkg>/<version>/lumono.toml` lookup, see §10.11), top-level `export` for `fn`/`class`/`val`/`var`, private names, cycle rejection, named-imported class inheritance, whole-program lowering, in-process canonical-path module deduplication, and an opt-in cross-process raw-AST frontend cache (`--module-cache <dir>`, plus `lumono_build.py --module-cache DIR` pass-through, see §10.7) that skips lex/parse of unchanged modules while still running whole-program lowering, type checking, and code generation. `--module-cache-probe` is a read-only feasibility probe. Native local `--registry` lookup (direct and highest local version-subdirectory) is implemented; remote registry-driven package resolution and separate compilation are not implemented. See `LANGUAGE_SPEC.md`, `LANGUAGE_AUDIT.md`, and `GRAMMAR.md`.

## 1. Goals and Constraints

Goals:

- Support real multi-file Lumono projects without replacing the current native compiler.
- Keep Lumono's small-keyword, brace-based style.
- Make module boundaries explicit: private by default, exported declarations only.
- Detect cycles before code generation and report a useful path.
- Preserve current native outputs, GC, JNI, and Windows x64 self-hosting.
- Make future separate compilation, package management, and incremental builds possible.

Constraints:

- There is no linker or object-file ABI in the current toolchain; every target compiles a whole program to one PE/ELF output.
- The frontend is shared by all targets, and the compiler is itself written in Lumono.
- Import resolution must not require changing any backend initially.
- A module system must not silently inject all declarations into global scope.
- The first implementation must remain bootstrap-compatible: the compiler source may avoid imports until the feature is stable.

## 2. Recommended Design: File-as-Module With Explicit Exports

A `.lum` file is a module. There is no separate `module` declaration.

```lumono
// math.lum
export val PI = 3

export fn add(a: int, b: int): int {
  return a + b
}

fn helper() { }       // private to this module

// main.lum
import "./math.lum" as math

fn main() {
  print(math.add(1, 2))
  print(math.PI)
}
```

Core rules:

- Module identity is the canonical absolute path of the source file.
- Paths are relative to the importing file and must identify a `.lum` file.
- `export` is allowed only on top-level `fn`, `class`, `val`, and `const` declarations in the first version.
- Exported mutable top-level `var` is supported as a shared module binding; callers should treat it as explicit shared state.
- All other top-level declarations are private.
- Imported names are bound in the importing module only through an explicit alias.
- No implicit re-export; `export import` is deferred.
- A module's own exported names are visible internally without qualification.
- The entry module is the file passed to `lumoc`; it must define or provide `main` as today.
- Top-level executable statements in imported modules are not allowed in the first version. Module initialization consists of declarations only; this avoids side-effect and cycle ordering ambiguities.

### Why namespace imports first

The minimum import form is:

```lumono
import "./math.lum" as math
```

Qualified access (`math.add`) is unambiguous, easy to resolve, and avoids shadowing rules. Named imports now cover unqualified function/value/class use and class parents; namespace-qualified class-parent syntax remains a later parser extension.

### Named imports (implemented in the first core)

Before the standard library is stabilized, add:

```lumono
import { add, PI as pi } from "./math.lum"
```

Named imports give concise code and make class/interface names usable in inheritance and annotations. The parser supports `import { add, PI as pi } from "./lib.lum"`, duplicate local alias rejection, missing-export diagnostics, and named-imported class parents; re-exports remain deferred.

Alternative: make named imports the only first form. This is friendlier for classes and types, but requires more resolver behavior before the first multi-file milestone. The recommended order is namespace core first, named form before the type-system implementation.

## 3. Resolution, Visibility, and Names

Resolution pipeline for an entry file:

1. Resolve all import paths relative to the importing file; canonicalize each path.
2. Reject missing files, non-`.lum` paths, and duplicate aliases in one module.
3. Build a directed import graph.
4. Check for cycles and topologically order modules.
5. Parse each module once; apply local scope/rename rules.
6. Resolve imported names against the dependency's export table.
7. Lower the module graph into one translation unit for current backends.

Visibility:

- Private declarations are inaccessible from other modules even if the same spelling is exported elsewhere.
- `export` names are checked for collisions within a module.
- Importing a name that is not exported is a compile error with the module path and closest available names.
- No wildcard `import *` in the first version.
- A module cannot access another module's private mutable state.

Name mangling for the whole-program lowering:

```text
module <canonical-path-id>:
  export add    -> __m<id>_add
  private helper -> remains local to the module's generated scope
```

The exact prefix is an internal detail; the guarantee is that private names cannot collide with another module and imports resolve to the same generated symbol.

## 4. Cycles and Initialization

Recommended first policy: **reject all import cycles**.

```text
compile error: import cycle:
  src/a.lum -> src/b.lum -> src/a.lum (line 3)
```

Reasons:

- The current compiler has no separate module initialization/phase system.
- Module-level exported values may depend on other modules; partial initialization is error-prone.
- Rejecting cycles gives a simple, testable correctness contract.

Future option (not in the first implementation):

- Allow cycles only between declarations whose evaluation has no initialization dependency, or under a future separate-compilation model.
- Never allow an uninitialized exported `val` to be observed silently.

Dependency order is a topological order of the import graph. Since the first version has declarations only, initialization is deterministic and has no side effects. If top-level initialization statements are added later, the topological order and cycle policy must be revisited before that feature is accepted.

## 5. Whole-Program Compilation and Backend Compatibility

The current compiler compiles a whole program to a single native output. The first module implementation should preserve that model:

- The module loader runs before `rename_program` / type inference / code generation.
- The ASTs of all reachable modules are lowered into one program, with module-qualified symbol names.
- Function/class metadata includes the module identity so private names cannot leak.
- Native output remains one PE/ELF file; no new linker is required.
- GC and runtime helpers receive no module-specific metadata.
- JNI exports are limited to explicitly exported top-level functions of the entry module in the first version; libraries can re-export later if a package ABI is designed.

This is the lowest-risk route because it does not require changing ABI, object formats, runtime helpers, or the self-host fixed point. The tradeoff is that every import invalidates the whole-program build; incremental compilation is deferred.

### Alternative: separate compilation plus linker

A true separate-compilation design would emit per-module object files and resolve symbols at link time. It would improve build times and enable binary libraries, but requires:

- a stable object ABI and symbol mangling,
- a linker or linkable object format for PE/ELF,
- module metadata and private/public symbol tables,
- cross-target link tests,
- and a bootstrap strategy for the compiler's own modules.

Recommendation: keep whole-program lowering for the first module milestone; design separate compilation only after the module semantics and type system are stable.

## 6. Caching and Incremental Compilation

First milestone (implemented):

- Canonical path deduplicates modules in-process on every compile (`mod_find`).
- An opt-in cross-process raw-AST parse cache (`--module-cache <dir>`) is keyed by raw source content SHA-256, compiler build identity, and parse `base` line base; whole-program lowering/typecheck/codegen still run on every compile (no incremental native object output).
- Every build re-reads each reachable source file to compute its content SHA-256 and re-resolves the import graph, `--package` map, exports, and cycles; no whole-program dependency state is trusted from cache metadata.

Future milestones:

- Interface/export-header-level caching to reduce dependent semantic work (requires stable serialized type/signature contracts).
- Separate compilation could reuse native objects when only dependents change (blocked on object ABI/linker; see §10.6).
- Cache directories must include compiler version and relevant format/schema parameters in the key; never reuse an object across incompatible compiler versions.
- A module cache must not change import visibility or error precedence.

## 7. Package/Build System Boundary

The module system defines **language-level imports**. It does not define package identity, version constraints, registry downloads, or lockfiles.

A later package manifest can provide:

- a project root,
- module search roots,
- dependency declarations/lockfile,
- target configuration,
- build commands.

For the first module milestone, only explicit relative `.lum` paths are accepted. Standard-library imports such as `std/io` or package imports should not be invented until the package/build design and module resolver agree on names.

## 8. Compatibility and Implementation Plan

### Parser and AST

1. Recognize `import` and `export` keywords; parse `as` and `from` contextually so existing identifiers named `as` do not break.
2. Parse `export` prefixes on top-level declarations only.
3. Parse relative import forms with source line locations.
4. Store import/export metadata on AST declarations and a module node.

### Driver

1. Load entry file.
2. Recursively parse the import graph, with canonical paths.
3. Run cycle detection before generation.
4. Run the shared frontend passes in dependency order or on the combined AST.
5. Generate current PE/ELF output without runtime changes.

### Bootstrap

- The compiler's own source need not use imports in the first milestone.
- Implement the loader in a separate compiler section with unit tests; preserve the old single-file API for the bootstrap host and existing tests.
- Run the Windows x64 fixed-point test after each small step.

### Acceptance Tests

Add tests for:

- simple relative import and qualified call;
- private symbol access rejection;
- duplicate module alias;
- missing export and missing file;
- direct and indirect cycles (exact cycle chain diagnostic);
- two modules exporting the same public name (no collision);
- private name collision (no collision);
- import from a nested directory using relative paths;
- named imports: aliasing, duplicate imports, missing-export diagnostics, and re-export rejection;
- no package/registry resolution in the first milestone;
- all existing regression tests and self-host fixed point.

## 9. Risks and Cost

| Risk | Mitigation |
|---|---|
| Parser/global state coupling | Add module metadata as a separate frontend structure before touching backends |
| Symbol collisions | Canonical-path-based internal mangling; tests for private/public collisions |
| Bootstrap regression | Keep compiler source import-free initially; fixed-point gate after every step |
| Cycle ambiguity | Reject cycles in first milestone with explicit path diagnostics |
| Build complexity | Namespace imports first; named imports implemented before type system; package manager separate |
| Duplicate logic across backends | Module lowering happens before the existing shared IR/backends; no backend module code |

Overall cost: **medium-high** frontend work for the first milestone (parser, resolver, driver, tests, diagnostics), but it avoids a linker and backend rewrite. Package imports and separate compilation are later increments.

## 10. Module Cache and Separate Compilation: Feasibility, State, and First Slice

Status: **feasibility analysis, read-only probe, and opt-in cross-process raw-AST cache (`--module-cache <dir>`) implemented; no separate compilation yet**.

### 10.1 Verified starting state (live code)

- `load_program_full(entrypath, runtimepath, base)` reads and parses `runtime.lum` on every compile (`parse_source(rsrc, 0)`), then calls `load_module_file(entrypath, base)` for the user module graph and concatenates `rfs` plus `g_mod_asts[id]` in `g_mod_order` before `frontend_finish_renamed(fs)`.
- `load_module_file` already deduplicates modules **within one compiler process** by normalized canonical path (`mod_find(norm)` against `g_mod_paths`), tracks cycles with `g_mod_loading[id] == 1`, records completion order in `g_mod_order` (dependencies complete before dependents), and stores results in `g_mod_asts[id]` and `g_mod_exports[id]`. Therefore `--module-cache` is not an in-process duplicate-parse fix; it is specifically a **cross-process** cache problem.
- `lumono_build.py` `source_fingerprint` hashes every manifest and `.lum` file plus compiler/runtime bytes and options into one whole-program executable cache. Any source edit anywhere invalidates the whole executable and reruns the full compile.
- Compiler runtime gaps relevant to hashing/serialization:
  - No SHA-256 helper existed in the compiler. `char_code(s[i])` in `lumoc.lum` is an ASCII-only helper (maps non-ASCII to `63`), so it must **not** be used to hash UTF-8 bytes. Raw bytes are read with `__load8(s, 16 + i)` (string payload starts at byte offset 16; `__load64(s, 8)` holds byte length).
  - `read_file(path)` in `runtime.lum` strips a leading UTF-8 BOM (`EF BB BF`) before returning text, whereas a byte-level source digest should hash exact file bytes. The probe's `mcp_read_raw` reads via `__os_read_file` directly so hashes match `hashlib.sha256(Path(p).read_bytes())` even with BOM and CRLF.
  - Runtime `NUL` is raw `0` (`__typeof(NUL) == 0`), distinct from tagged integer `0` (`__typeof(0) == 1`). AST nodes also carry trailing list span tags `["@span", line, col, width]`.

### 10.2 First implementation slice: read-only `--module-cache-probe`

Invocation: `lumoc <entry.lum> --module-cache-probe [--package name=path ...]`. Output is a single JSON object on stdout; exit code is `0` on success and `1` on module-load errors or a missing entry input.

Behavior and isolation:

- Loads only user modules through the existing `load_module_file(entrypath, 0)` path with `base = 0` and `g_typecheck = 0` during loading (restored afterwards), so `@span` line numbers are plain 1-based source lines and no typecheck warnings are emitted.
- Does not run `frontend_finish_renamed`, closure lifting, optimization, or code generation, and writes **no** cache files. `--package` mappings are honored by `pkg_path_resolve` during loading. The probe branch forces `g_mc_dir = ""` so even combining `--module-cache-probe` with `--module-cache <dir>` never reads or writes module cache files.
- Records directed import edges in `g_mod_edges` (`[from_id, to_id, kind, spec]`, where `kind` is `"namespace"` or `"named"`), appended during `load_module_file` and reset alongside other `g_mod_*` arrays in `load_program`, `load_program_full`, and the probe.

JSON schema (format `1`):

| Field | Meaning |
|---|---|
| `format` | Integer `1` (probe schema version) |
| `entry` | Normalized entry path (`g_mod_entry`) |
| `module_count` | Number of distinct canonical modules (`len(g_mod_paths)`) |
| `order` | Post-order topological module ids (`g_mod_order`); for every edge `u -> v`, `pos[v] < pos[u]` |
| `modules` | Array indexed by module `id`: `id`, `path`, `is_entry` (`1`/`0`), `source_bytes`, `source_sha256`, `exports` (`[[public_name, mapped_name], ...]`), `ast_decls`, `ast_serialized_bytes`, `ast_sha256`, `ast_roundtrip_ok` |
| `edges` | Array of `{from, to, kind, spec}` directed import edges |

AST serialization format (`mcp_ser` / `mcp_deser` / `mcp_eq`):

```text
N                        -> NUL (__typeof == 0)
I<len>:<decimal text>    -> integer (__typeof == 1; negative values include '-')
S<len>:<raw bytes>       -> string (__typeof == 2; byte length, no escaping; O(n) byte copy)
L<count>:<items...>]     -> list (__typeof == 3; exactly count elements followed by ']')
U                        -> unsupported runtime type marker (decoded to a mismatch sentinel)
```

- Strings are byte-length-prefixed with zero escaping, so quotes, colons, newlines, and UTF-8 bytes round-trip byte-identically. Deserialized strings are built with `mcp_bytes_slice` (`rt_str_alloc` + `__load8`/`__store8` copy) instead of quadratic per-character `substr` concatenation; serialized chunks are combined with pairwise merging (`mcp_join_parts`) to avoid quadratic concatenation as well.
- `mcp_roundtrip` deserializes into a fresh tree and requires both `g_mcp_pos == len(text)` and recursive `mcp_eq(ast, decoded)`. `ast_sha256` is the SHA-256 of the serialized AST text, so comments-only source edits change `source_sha256` while leaving `ast_sha256` unchanged.

### 10.3 Which AST stage can actually be cached?

`g_mod_asts[id]` holds **post-rename and post-module-rewrite** ASTs and is **not position-independent**:

- Non-entry declarations are renamed to `__m<id>_<name>` where `id` is the module's first-discovery DFS index. Changing entry, adding an earlier import, or loading from a different graph assigns different `id`s.
- `mod_rewrite_expr` bakes resolved dependency export names (`__m<dep_id>_<export>`) directly into `id`/`call` AST nodes, and `mod_resolve_parent` rewrites class parents using those mapped names.
- Module-local loops in `load_module_file` also mutate the global slices `g_type_decls[type_start:]` and `g_parse_cls_types[cls_start:]` in place (mapping declaration and field/class names and rewriting annotation text via `mod_map_type_text`).

Conclusion: a cross-process module AST cache must store **raw `parse_source(src, 0)` ASTs captured before `rename_program(decls)` and before `mod_rewrite_stmt`** (or re-run those passes on every load from cached raw ASTs). Per-build work still performed on cache hits:

1. Resolve imports against the current build's dependency export tables and build fresh `own`/`exps`/`imports_resolved`/`named_resolved` mappings (cached module `id` placement for the current graph).
2. Run `rename_program(decls)` fresh per module (block-scope `$...` mangling depends on `g_rn`/`g_rid` scope state).
3. Replay or rebuild per-module side-table deltas (`g_type_decls`, `g_parse_cls_types`, `g_local_fn_sigs`) and apply the module's `mod_own_get`/`mod_map_type_text` mapping for the current graph.
4. Recompute `g_result_helpers` / `g_result_error_type` when the module path ends with `lib/result.lum`, and append modules to the flattened program in current `g_mod_order`.

### 10.4 Global state that must be reset, rebuilt, or replayed

| State group | Globals | Required handling for cache hits |
|---|---|---|
| Lexer/parser cursor and token tables | `g_toks`, `g_pos`, `g_toklines`, `g_tokcols`, `g_lex_col`, `g_parse_phase`, `g_lex_record`, `g_block_depth`, `g_line_base`, `g_cur_line` | `parse_source` overwrites most, but cached raw ASTs never touch tokens; always reset parser cursor state before a cache-miss parse. `cur_line()` subtracts `g_line_base` whenever `ln > g_line_base`, so line numbers depend on the `base` argument. Implemented cache stores the AST produced by `parse_source(src, base)` for the exact current `base` and includes `base` in both the filename key and envelope, so cached line numbers always match a cold parse in the same runtime/target context (while remaining position-independent with respect to module DFS `id` and `--package` mappings). |
| Module loader tables and transient mappings | `g_mod_paths`, `g_mod_asts`, `g_mod_exports`, `g_mod_loading`, `g_mod_order`, `g_mod_edges`, `g_mod_entry`, `g_cur_own`, `g_cur_imports`, `g_cur_named` | Rebuild all per compile for the current graph (same entries populated on load). Before rewriting a module's AST/side tables, set its `g_cur_own`/`g_cur_imports`/`g_cur_named` just like lines `g_cur_own = own` in `load_module_file` (child loads leave their own values in these globals, and the parent only works because parent sets its mappings after child loads finish). |
| Type/annotation side tables | `g_type_decls`, `g_parse_cls_types`, `g_local_fn_sigs`, `g_result_helpers`, `g_result_error_type`, `g_type_warnings` | Record **per-module deltas** keyed by module `id`/canonical path (pre-module-mapping entries or replay the slice-mapping loops for the current `mod_own_get`/`mod_map_type_text`), or re-extract them from cached raw ASTs without parsing bodies. |
| Error/position bookkeeping | `g_errors`, `g_cur_line`, `g_cur_line` consumers | Reset `g_errors = 0` before loading; never write cache entries for a failed load (`g_errors > 0`). Note `load_module_file` currently appends to `g_mod_paths` before parsing and leaves placeholder entries on error, so cache writers must commit only after full success and via atomic temp-file replace. |
| Rename / block-scope state | `g_rid`, `g_rscopes`, `g_rn` (reset inside `rename_program`), `g_scope_seq`, `g_xcount`, `g_xfns` | Run `rename_program` fresh per module on raw AST; never cache renamed AST unless block-mangled names and per-module `g_local_fn_sigs` line keys are re-keyed. Whole-program counters (`g_xcount` for `__xN` closures, `g_nnc` for `__cN` lifted closures) must be reset and assigned once over the combined program in deterministic order. |
| Post-merge semantic/IR passes | `cls_collect` (`g_cls_*`, `__mN` method ids), `infer_string_types` (`g_type_*`, `g_list_*`, `g_map_*` tables), `tc_program` (`g_tc_fs`, `g_tc_fn_index`), `ir_opt_program` (`g_opt_folds`) | Always re-run over the combined flattened `fs` for the current target/options. `g_strict_strings` and `g_typecheck`/`g_type_warnings` affect these later passes, so a raw AST cached before them need not include typecheck flags in its key, provided per-module ASTs are fresh and unmutated. |

### 10.5 Import graph fingerprinting and cache key rules

A cache entry and its consumers need two distinct keys:

- **Per-module AST key** (content-addressed, position-independent): `(AST_CACHE_FORMAT, compiler_cache_id, sha256 of source bytes fed to parse_source, base)`. Using `source_sha256` allows identical files to share raw ASTs because raw ASTs store no `norm` path strings (path-based `pkg_path_resolve`, `is_entry`, and `lib/result.lum` suffix checks run fresh after cache hits); `base` is included in the key because `cur_line()`/`expr_span_set()` compare token lines against `g_line_base`. `compiler_cache_id` in the implemented slice combines the running compiler binary's SHA-256 (self-read via `__cmdline()` first token) with `--module-cache-key` salt (`lumono_build.py` supplies `hashlib.sha256(lumoc.exe).hexdigest()`); see §10.7.
- **Graph / load-plan key** (needed only if caching post-rewrite ASTs or whole-program artifacts, **not** for raw AST entries): entry canonical path, ordered topological sequence of `(canonical_path, source_sha256)` for all reachable modules, directed edge list, `is_entry` designation, and the `--package` map (`g_pkg_names` plus `g_pkg_roots` pairs). Because changing `name=path` changes which file a package import resolves to without changing any importing `.lum` file's bytes, a post-rewrite cache would have to key on the `--package` map; the implemented raw AST cache deliberately does **not** hash `--package` and instead re-runs `pkg_path_resolve` on every hit (verified by a test that remaps `--package` with unchanged importer source and gets fresh target output and byte-identical executables).

Additional rules:

- Import/export interface compatibility: even with raw cached ASTs, module `A` imports specific names from dependency `B`. Named-import existence (`mod_export_get`) must still be validated against `B`'s current export table on every build; a module cache hit never bypasses export visibility, missing-export, duplicate-alias, or cycle checks. (A later optimization can cache a module's export header separately from its body AST, invalidating dependents when the export header changes.)
- Error precedence and diagnostics: cached modules must preserve the current deterministic topological error/rewrite order so first-failing module and reported paths remain predictable. Parse errors from a cached failing module should never be cached as a successful AST.
- Disk safety: cache files live under a dedicated cache directory, named by content hash (never by user-controlled unvalidated path strings), written via a temporary file + atomic rename, and validated on read (length bounds in `mcp_deser` plus magic/schema/version header). Any deserialize mismatch or `ast_roundtrip_ok`-style structural failure must treat the entry as a cache miss and fall back to reading source.

### 10.6 Separate compilation feasibility and non-goals

True separate compilation (compiling a module once to `.obj`/`.o` and linking unchanged objects without recompiling dependents' code generation) is **blocked by backend architecture**, independent of AST caching:

- `compile_fs` lays out one flat machine-code section (`sec`) and data image (`build_pe`/`build_pe32`/`build_elf`), resolving `rel_placeholder` fixups directly with rel32 displacements to final labels (`Fname`, runtime helpers, method/closure labels). There is no relocatable object format writer and no symbol import/export table for linking separate objects.
- Symbol and metadata IDs are whole-program ordinal assignments: closure labels (`__cN`/`__xN`), class method IDs (`__mN` via `cls_collect`), string pool indices, and global variable slots all depend on the combined program order.
- The GC scans stack and fixed global root ranges of a single program image and heap; module initialization order and cross-module function pointers assume one linked image.
- Consequently, **Phase 1 cross-process module caching can only skip frontend lex/parse (and raw AST re-materialization)** and, only when opt-in `--module-interface-cache` is enabled, pure `mod_export_sigs` header derivation, while still running whole-program rename/typecheck/lowering/codegen. It must promise no object-level incremental codegen.

Phased recommendation:

1. **Phase A (implemented)**: design boundary, `g_mod_edges` graph recording, pure-Lumono SHA-256 over raw file bytes, length-prefixed AST serializer/deserializer with roundtrip proof, and read-only `--module-cache-probe`. Tests cover diamond graphs (shared module parsed/counted once), namespace and named edges, topological order, UTF-8 strings/comments, CRLF, BOM, exact byte lengths 55/56/63/64/119/120 (SHA-256 padding boundaries), determinism, comment-only edits (source hash changes, AST hash stable), and missing-module/missing-entry error paths.
2. **Phase B (implemented as pre-rename snapshot + roundtrip-verified payload)**: pre-`rename_program` raw AST capture, per-module side-table delta and `g_node_spans` path capture, `for_seq` delta capture, and roundtrip-verified serialization (`mc_serialize_entry` deserializes and checks `mcp_eq` + `mc_validate_root` before any bytes can be written); warm-vs-cold compiles produce **byte-identical** PE/ELF outputs and identical `--typecheck` diagnostics.
3. **Phase C first slice (implemented)**: opt-in cross-process `--module-cache <dir>` (keyed by compiler build hash + `--module-cache-key` salt + `source_sha256` + `base` + schema version, SHA-256 integrity header, strict bounded deserializer and structural/span-path validation, self-healing corrupt-entry fallback to source, offline determinism) and pass-through wiring in `lumono_build.py --module-cache DIR`. Atomic temp-file+rename and recursive native cache-directory creation are implemented via new Windows x64 `CreateDirectoryA`/`MoveFileExA`/`DeleteFileA` intrinsics; see §10.7 for exact guarantees. Export-header caching remains future work.
   - **Interface-header context extension (implemented)**: `--module-interface-cache` stores context-bound `LUMONO_MODIF` v2 sidecars (`export_sigs` plus `if_hash` and native context digest `ctx_hash`); a valid context-matching hit skips only `mod_export_sigs` export-header signature derivation. Dependency interface edits, compiler salt/binary changes, target/typecheck/package context changes, legacy v1 sidecars and corrupt sidecars invalidate it. It is not whole-program typecheck memoization and not separate compilation.
4. **Separate compilation**: only after an object ABI, relocation/linker design, and cross-target GC/global root contract are designed and approved; keep whole-program lowering in the meantime.

   - **Re-verified Task 55 on current host**: `lumoc.lum` still contains zero `COFF`, `.obj`, or `--emit-ast` occurrences; final image layout remains owned by `build_pe` (`lumoc.lum:4133`), `build_pe32` (`lumoc.lum:9336`), and `build_elf` (`lumoc.lum:11382`) with flat code section `sec` and direct rel32 label fixups. External linkers/compilers `cl`, `clang`, `gcc`, `lld` are all absent on this host (probed via `shutil.which`), so even a new COFF `.obj` writer could not be link-verified end-to-end here. Minimal prerequisite slice before any object ABI work: a format-conformance testable standalone COFF writer emitting `.text`/`.rdata`/`.reloc`/symbol table for a toy leaf function, validated by byte-level fixture parsing in Python (`struct`) and only later linked once a toolchain or minimal internal COFF linker with a symbol/relocation ABI is designed.


### 10.6.1 Toy COFF-like object ABI and relocation plan (Task 63; L1+L2 implemented in `lumono_obj.py` Task 64)

Implementation status (Task 64 + Task 71): **L1 (`write_coff`/`parse_coff`) and L2 (`link_coff`/`compute_rel32`) are implemented and tested in pure Python `lumono_obj.py`**, and **a narrow opt-in compiler-emitted object path `lumoc --emit-obj` (Task 71, parameter subset extended Task 78)** emits real canonical COFF `.obj` for a documented toy subset (single-module 0–2 parameter functions returning integer literals, first parameter, 2-param `a+b` sum, zero-arg calls, or 1-arg forwarding calls with `.text` `REL32` call relocations and external symbol table entries; parameter forms differential-tested on CPU against regular `lumoc` execution), verified by linking two or three separately compiled compiler `.obj` files with `lumono_obj.link_coff` and executing on CPU — without modifying `build_pe`/`sec` default compilation (including exact canonical round-trip and CPU execution of linked AMD64 machine code verifying `REL32` call displacement and `ADDR64` pointer slots; 11 negative/malformed cases verified to raise `ValueError`). **Also implemented in Task 73**: `lumono_obj.build_pe64_executable` (pure Python non-ASLR PE32+ `.exe` packer with `kernel32.dll!ExitProcess` import table and ABI-aligned entry wrapper) plus `link_coff(..., addr64_base=...)` support so linked compiler-emitted `.obj` files package into runnable PE `.exe` files — verified end-to-end by compiling separate `.lum` sources with `lumoc --emit-obj`, packaging with `lumono_obj`, and running OS subprocesses that exit with expected codes (42 and 7). **Full L3 general module `.obj` emission in `lumoc.lum` and general ASLR/import/full-linker PE linking remain NOT IMPLEMENTED** and `lumoc.lum` still emits whole-program images only — unchanged statement below: **No `.obj` emission is implemented in `lumoc.lum` today** (`COFF`/`.obj` 0 occurrences; `build_pe` `lumoc.lum:4133`, `build_pe32` `lumoc.lum:9336`, `build_elf` `lumoc.lum:11382` still own final flat-image layout, and `resolve_fixups` `lumoc.lum:4107-4114` patches flat-section offsets with `rel = find_label(fx[1]) - (fx[0] + 4)` via `sec_patch4`).

1. **Target container**: Microsoft AMD64 PE/COFF relocatable object (`.obj`) — `IMAGE_FILE_HEADER` 20 bytes (`Machine = 0x8664`, `NumberOfSections`, `TimeDateStamp = 0` for determinism, `PointerToSymbolTable`, `NumberOfSymbols`, `SizeOfOptionalHeader = 0`, `Characteristics = 0`), followed by 40-byte `IMAGE_SECTION_HEADER` records, section raw bytes (16-byte file alignment), symbol table (18-byte records), and string table (4-byte total length prefix + NUL-terminated names >8 bytes).
2. **Section set per module object** (instead of one flat `sec` + combined data image):
   - `.text` (`Characteristics = 0x60000020` code/execute/read): module function bodies aligned to 16 bytes. Local branch labels within one function are resolved immediately intra-section (`L<number>` never enter the symbol table); calls to module-local functions and closures use `REL32` relocations to internal `STATIC` symbols so cross-section movement is impossible and linker placement is free.
   - `.rdata` (`0x40000040` initialized read-only data): non-GC constant tables and immutable byte blobs.
   - `.data$gcstr` (`0xC0000040` initialized read-write data, 8-byte aligned): GC-managed string/object literals whose headers/pointer fields need relocations — all internal pointer fields reference symbols via relocations (`ADDR64` for 64-bit data pointers, accompanied by link-time base-relocation handling in the final image), never precomputed flat offsets.
   - `.data$gcroots` (`0xC0000040`): module global variable slots (`G<name>`), 8 bytes each, referenced via `REL32` addressing (`[rip + rel32]`) or absolute address relocations per codegen convention.
   - `.rdata$gcrtptr` (`0x40000040`): one pointer slot per module global root, each with an `ADDR64` relocation to the corresponding `G<name>` symbol. At link time the linker concatenates all `.data$gcrtptr` contributions into the final `GCROOTS` array and patches root count from the **link-time total slot count** (replacing compile-time `(len(g_globals) << 1) | 1` baked at `lumoc.lum:2642-2643`).
   - Relocation entries live in each section's COFF `PointerToRelocations` table (10-byte `IMAGE_RELOCATION` records: `VirtualAddress` uint32 section-relative offset of patched field, `SymbolTableIndex` uint32, `Type` uint16).
3. **Symbol table and name mangling (replacing whole-program ordinals)**:
   - External symbol naming `<mh12>__<kind>__<name>`: `mh12` = first 12 hex chars of SHA-256 over normalized canonical module path (deterministic and independent of module load order or count). Exported `fn`/method/closure entry symbols use `IMAGE_SYM_CLASS_EXTERNAL` (`StorageClass = 2`, `SectionNumber > 0`); module-internal helpers and literal labels use `IMAGE_SYM_CLASS_STATIC` (`StorageClass = 3`) with `.L`-prefixed names (e.g. `.Lstr_<sha256-16-of-bytes>` content-addressed literal labels, allowing deduplication within a module).
   - Closure and method symbols no longer use ordinal `__cN`/`__mN` counters (`cls_collect` program order): closure symbol stable key = SHA-256 over `(module_path, enclosing_fn_qualified_name, closure_index_within_fn_body_traversal)` so edits in other functions or modules never renumber a closure's symbol.
   - Cross-module function calls emit `call rel32` with a `REL32` relocation to an **undefined external symbol** (`SectionNumber = 0`, `Value = 0`, `StorageClass = EXTERNAL`) for `<dep_mh12>__fn__<name>`; the linker resolves it from the defining module's `.obj` or errors with an explicit unresolved-symbol diagnostic naming the package/module and symbol.
   - **Runtime helper single-definition rule**: module objects never emit `RT_*` helper bodies — they emit undefined external references (`RT_ALLOC`, `RT_TYPEOF`, `RT_PRINT`, GC helpers, `RT_READFILE` etc.). A single runtime object (`lumoc_rt.obj`, compiled once from the runtime) defines every `RT_*` symbol plus `HEAP_START`/`HEAP_END`/`STACK_TOP`; linker rejects duplicate definitions of any strong external symbol (including `STACK_TOP`) and resolves main entry from the designated entry module object only. `g_globals` ordering no longer affects codegen because each module addresses its own globals by symbol, not merged ordinal slot.
4. **Relocation types and exact linker arithmetic**:
   - `IMAGE_REL_AMD64_REL32` (`Type = 4`): `VirtualAddress` = 4-byte displacement field offset in section; field initialized to signed addend `A` (normally `0` when referencing a symbol's `Value`, or explicit `A` for string data offsets). Linker computes `rel = (S + A) - (P + 4)` where `P = patch_section_final_rva + reloc.VirtualAddress` and `S = symbol_section_final_rva + symbol.Value` (or final virtual address, consistently in RVA or VA space as long as both share the image base). Out-of-range `rel` outside signed 32-bit (`-2^31 <= rel < 2^31`) is a hard link error (no silent 32-bit truncation). This generalizes current `resolve_fixups` (`lumoc.lum:4111-4112`) by replacing global `find_label` offsets with symbol/section RVA lookup plus addend.
   - `IMAGE_REL_AMD64_ADDR64` (`Type = 1`): 8-byte field patched with `S + A` for absolute pointer slots such as `.rdata$gcrtptr`; when the final PE image enables ASLR (`IMAGE_DLLCHARACTERISTICS_DYNAMIC_BASE`), every `ADDR64` site emitted into final image sections must also get a `.reloc` base relocation entry (`IMAGE_REL_BASED_DIR64` block) so Windows loader relocation updates it — mandatory detail before shipping linked ASLR images.
5. **Single-thread GC/stack invariants preserved by the ABI**: separate compilation does not change threading/GC model — each linked image still has one runtime heap and one conservative stack scan using merged `GCROOTS` and main `STACK_TOP` (entry module startup captures `STACK_TOP` once into the single `STACK_TOP` slot; module initialization functions `<mh12>__init` are called in link-determined topological module order with explicit init-order array in `.rdata` generated from the module graph). Object-level caching key must include compiler ABI version salt so incompatible object formats never mix (refusing stale objects with a clear `obj.incompatible` error rather than linking garbage).
6. **Staged implementation path (L1 first, zero external linker required)**:
   - **L1 — Standalone COFF writer/parser + `struct` conformance tests (unblocked today, no compiler changes)**: implement a pure Python `lumono_obj.py` (`.py` only) that writes a minimal AMD64 `.obj` byte stream for a toy module (`.text`, `.data$gcroots`, `.rdata$gcrtptr` + `.text` relocations, symbol table and string table) and parses it back strictly via `struct`, validating every offset, section raw size, relocation `SymbolTableIndex` bound, string-table length and NUL termination, and symbol `SectionNumber` validity. Tests in `tests/run_tests.py` assert golden byte layout on a tiny fixture, round-trip equality, malformed/truncated/bad-index input rejection (`ValueError`, never silent acceptance), and determinism (identical inputs -> identical SHA-256). Zero external linker or `dumpbin` needed.
   - **L2 — Toy internal symbol/RVA linker in `lumono_obj.py`**: lay out sections in deterministic order, resolve `EXTERNAL` undefined symbols across toy `.obj` inputs + a stub runtime symbol map, apply `REL32` (`(S+A)-(P+4)`) and `ADDR64` patches, reject duplicate/missing symbols and rel32 overflow, and verify linked `.text` bytes by golden machine-code assertions and by executing tiny position-independent leaf routines on x64.
   - **L3 — Compiler backend `.obj` emission behind an explicit opt-in flag** (never default): refactor x64 `sec` writes to emit section-relative offsets + relocation records instead of immediate `find_label` fixups, emit module symbols using §10.6.1 mangling, and link with L2 linker to produce a PE image byte-comparable with whole-program `build_pe` on parity fixtures (default `build_pe` path and fixed point remain untouched until parity proven and explicitly approved).

### 10.7 Implemented cross-process raw-AST cache (`--module-cache <dir>`)

CLI and options:

- `lumoc <entry.lum> [-o <out>] [--target <target>] --module-cache <dir> [--module-cache-key <text>] [--module-cache-stats]`
- `--module-cache <dir>` activates caching for all targets (every target's module loader calls `load_module_file`). It is off by default (`g_mc_dir == ""`); the legacy positional CLI and self-host builds do not enable it.
- `--module-cache-key <text>` adds a caller-supplied salt (`g_mc_salt`) to the compiler identity; `lumono_build.py --module-cache DIR` passes `--module-cache-key <sha256 of compiler binary>`.
- `--module-cache-stats` prints one trailing line after a successful compile: `module cache: hits=H misses=M` (`H + M` equals the number of distinct reachable modules loaded in that run). Without this flag, compiler stdout is unchanged (no per-module hit/miss logging on clean runs).
- Cache maintenance lives in `lumono_build.py` (Python has safe directory iteration/unlink without adding Win32 filesystem intrinsics to `lumoc`): `python lumono_build.py --module-cache DIR --module-cache-stat` emits a read-only JSON report (`entries`, `bytes`, `valid_entries`, `corrupt_entries`, `skipped`, `exists`); `--module-cache-clear` removes only `mc_<64 lowercase hex>.lumcache` regular non-symlink files directly inside the resolved `DIR`, guarded by exact regex namespace matching, `entry.resolve().parent == cache_root` containment, and refusal of filesystem-root targets. Unrelated files, non-matching names, subdirectories, and symlinks are skipped. Per-file permission errors are reported in `errors` with exit code 1; missing directories are a zero-count no-op. Per-run hit/miss totals remain in `lumoc --module-cache-stats` (a run with a missing/unwritable cache dir also prints `module_cache.write_failed` warnings on stderr-equivalent compiler diagnostic stdout or `module_cache` JSON warnings under `--diagnostics=json`).
- Native `lumoc` recursively creates missing cache directories (prefix components plus final component) using `CreateDirectoryA` and writes through sibling `.tmp` files plus `MoveFileExA(MOVEFILE_REPLACE_EXISTING)` with final readback verification. An unwritable directory (or a path blocked by a regular file) remains a best-effort warning (`module_cache.write_failed`/`if_write_failed`) and never fails an otherwise valid compilation; tests cover both auto-created nested directories and blocked-path warnings with byte-identical executables. `lumono_build.py --module-cache DIR` creates `<dir>` recursively (`parents=True, exist_ok=True`) and rejects an empty/whitespace-only `--module-cache` argument (`--module-cache directory must not be empty`).

What is cached (position-independent raw boundary):

- Each module's cache entry stores `root`, a 10-element list:
  - `root[0]` `decls`: pre-`rename_program`, pre-`mod_rewrite_stmt` declaration ASTs (`export` unwrapped to its inner declaration list), including statement line numbers, `@col:` tags, `@span` tags, and `__for<N>` hidden names baked by the parser for the exact `base` stored in the envelope.
  - `root[1]` `export_names`: public exported names (strings).
  - `root[2]` `imp_raw`: namespace import triples `[rel, alias, line]`.
  - `root[3]` `imp_named_raw`: named import tuples `[rel, inames, ialases, line]`.
  - `root[4]` `ty_delta`: `g_type_decls` entries appended by this module's own parse (before child module loads and before `mod_own_get`/`mod_map_type_text` mapping).
  - `root[5]` `cls_delta`: `g_parse_cls_types` entries appended by this module's own parse (unmapped `[cname, ftypes]`).
  - `root[6]` `lsig_delta`: `g_local_fn_sigs` entries appended by this module's own parse (`[name, ptypes, rtype, fline]`).
  - `root[7]` `span_rows`: `[index_path, line, col, width]` rows for every `g_node_spans` entry produced by this module's parse, in original order. `index_path` addresses the node inside `root` (found by `__raw_eq` list identity search in `root[0..6]`); entries whose node is not in those slices (the discarded outer `["export", inner]` wrapper list and `fmark` markers of unannotated fields) are kept in `root[9]` `extra_nodes` and addressed by `[9, k]`. Consequently every `g_node_spans` entry is restored pointing at the exact deserialized list object in this module's own `root` (`__raw_eq` identity preserved, never cross-module aliased).
  - `root[8]` `for_count`: `for_seq` increment caused by this module's own parse (`for_seq` after parse minus before child imports), because `for` loops bake `"__for" + str(for_seq)` into ASTs during `parse_stmt_core`.

What runs fresh on every compile (cache hits never skip these):

1. `mod_find` in-process deduplication and cycle detection (`g_mod_loading[id] == 1`), module `id` assignment from current DFS discovery order, and `read_file(norm)` + `mcp_sha256(src)` over the BOM-stripped source bytes actually fed to `parse_source`.
2. On a cache hit: replay `ty_delta`/`cls_delta`/`lsig_delta` into their global arrays and `g_node_spans` from the freshly deserialized `root` (each cache file read deserializes a fresh object tree, so two modules with identical bytes never share mutable AST lists), advance `for_seq = for_seq + for_count`, and take the same branch point as cold parse **before** `rename_program(decls)` and before any child `load_module_file` call.
3. Shared post-raw pipeline (identical code path for cold parse and cache hit): `rename_program(decls)` fresh (self-contained `g_rid`/`g_rn` reset), `pkg_path_resolve(norm, rel)` (so `--package` remaps or module relocation re-resolve dependencies without stale paths), recursive `load_module_file` for dependencies, named-import existence checks against current `g_mod_exports[did]`, duplicate-alias and local-name collision checks, cycle checks, `own`/`exps` construction with current module `id` and `is_entry`, `g_result_helpers`/`g_result_error_type` for paths ending `lib/result.lum`, `g_type_decls`/`g_parse_cls_types` slice mapping via `mod_own_get`/`mod_map_type_text`, and `mod_resolve_parent`/`mod_rewrite_stmt`.
4. After `load_module_file` completes: `cls_collect`, `infer_string_types`, optional `tc_program` (both `--typecheck` warn and `--typecheck=error`), `validate_string_program`, `ir_opt_program`, closure lifting, and backend code generation all run over the combined flattened `fs` in current `g_mod_order`. Whole-program mangled names (`__m<id>_`), `__for<N>` numbering, closure/method IDs, and diagnostics are therefore identical to a no-cache build (verified byte-identical PE and ELF outputs and identical `--typecheck` text/JSON lines including `width`).

Cache key, envelope, and integrity format:

- Source hash `src_hash = mcp_sha256(src)` hashes the exact `read_file(norm)` string passed to `parse_source` (UTF-8 BOM stripped, bytes preserved via `__load8`). A BOM-only change leaves `src_hash` unchanged because the parsed text is identical.
- Compiler identity `comp_id` = `"MCP1|" + self_hash + "|" + g_mc_salt`, where `self_hash` is computed once per process by `mc_cmdline_exe_hash()`: it reads the first token (quote- and space-aware, capped at 32768 chars) of `__cmdline()` (`GetCommandLineA` via `RT_CMDLINE`), reads that executable file with `mcp_read_raw`, and computes `mcp_sha256`. If self-exe reading fails, `self_hash` falls back to `"nohash"`, making `--module-cache-key` the explicit salt channel.
- Entry filename: `mc_<mcp_sha256(comp_id + "|" + src_hash + "|" + str(base))>.lumcache` inside `g_mc_dir`, flat (no subdirectories or user-controlled path fragments in filenames).
- File bytes: `<64 lowercase hex SHA-256 of body>\n<body>` where `body = mcp_ser(["LUMONO_MODCACHE", 1, src_hash, base, comp_id, root])` (`mcp_ser` now also supports boolean tag `B0`/`B1` losslessly and counts unsupported types in `g_mcp_unsupported`; `U` markers are never accepted on cache reads).
- Read validation order (`mc_cache_load`): `mcp_read_raw` must return a string (`NUL` means ordinary missing-file miss, `g_mc_last_corrupt = 0`); length >= 66 and byte 64 is `\n`; `mcp_sha256` of body bytes equals header hex; strict `mcp_deser` from `g_mcp_pos = 65` must finish with `g_mcp_err == 0` and `g_mcp_pos == len(raw)`; envelope fields `env[0..4]` must equal `"LUMONO_MODCACHE"`, `1`, `src_hash`, `base`, `comp_id`; `mc_validate_root(root)` must pass and resolve every span row's node via bounded `mc_path_get` into a local `sp_nodes` list **before any global list (`g_type_decls`, `g_parse_cls_types`, `g_local_fn_sigs`, `g_node_spans`, `for_seq`) is modified**.
- `mcp_deser` hardening (also benefits `mcp_roundtrip`): `g_mcp_err` and `g_mcp_depth` globals; rejects `U` and unknown tags; length headers must be 1..9 decimal digits followed by `:`; `I` token length 1..18 with optional leading `-` (min length 2 then) and all remaining characters digits; `S` length and `L` count must be non-negative and fit remaining buffer (`L` count additionally bounded by `ln - g_mcp_pos - 1` so a bogus `L999999999:` header fails immediately instead of looping); list nesting depth > 400 rejected; `while` loops stop immediately on `g_mcp_err != 0` and validators use nested `if` type guards rather than relying on `and`/`or` short-circuit before indexing (x64 full backend `&&` evaluates both operands).

Write guards, self-healing, and atomicity limits:

- On a cache miss, raw snapshots (`decls`, slices, span paths, `for_count`) and `mc_serialize_entry` run immediately after `parse_source` and top-level declaration filtering succeed, **before** `rename_program` and child loads mutate ASTs or append child side-table entries. `mc_serialize_entry` refuses to emit bytes if `g_mcp_unsupported != 0`, if strict deserialization roundtrip + `mcp_eq` fails, or if `mc_validate_root` rejects the decoded tree (extremely deep ASTs beyond the depth caps simply skip caching).
- Disk write is deferred until the very end of `load_module_file` and only when `g_errors == 0` (after dependency imports, export visibility, collision, and rewrite checks all succeeded for this module and its loaded dependencies). Parse-phase errors exit during `parse_source` before any snapshot/write; cycle, missing import, or missing-export failures return with `g_errors > 0` and write nothing.
- Write-once for valid entries: if the target cache file exists and did not fail validation on this run, it is left untouched (mtimes unchanged). Missing or corrupt entries are written/overwritten via `mc_write_atomic` (sibling `.tmp` file, readback, atomic rename) after a successful load, so a corrupt entry self-heals on the next successful build. Corrupt payloads (`g_mc_last_corrupt == 1`, diagnostic code `module_cache.corrupt`) and SHA-256-valid envelope format/policy mismatches (`g_mc_last_corrupt == 2`, code `module_cache.incompatible`, covering wrong magic/version or unexpected `src_hash`/`base`/`comp_id`) emit an actionable `module cache warning:` diagnostic line (or structured `module_cache` JSON warning when `--diagnostics=json`) naming the entry path and stating that source rebuild and entry replacement are being attempted. After every cache write, the file is read back and compared byte-for-byte with `cache_blob`; mismatch or unreadable output emits `module_cache.write_failed` (`check cache directory existence and write permissions (compilation continues without cache)`) without failing the compile.
- Atomicity: cache writes use a sibling `.tmp` file, readback, then `rt_rename_path` (`MoveFileExA` with `MOVEFILE_REPLACE_EXISTING`) and final readback; failures delete the temp via `DeleteFileA` and emit the existing write warnings. Because entries are immutable content-addressed values, concurrent writers of the same key write identical bytes; an interrupted or racing write yields a SHA-256/validation mismatch on later reads and is treated as a cache miss (never executed). Concurrent read/write performance or multi-process cache locking is out of scope for this slice.

`expr_span_copy` determinism fix:

- Previously `expr_span_copy(dst, src)` called `expr_span_set(dst, sp[0], sp[1])`, which recomputed `width` using `g_toks[g_pos - 1]`, `g_toklines[ep]`, `g_tokcols[ep]`, and `g_line_base` — the token cursor left behind by whichever module ran `parse_source` most recently (the last child module in cold loads, or an earlier parent/runtime parse on warm cache hits). Namespace member/call rewrites in `mod_rewrite_expr` used this helper.
- `expr_span_copy` now attaches a fresh `["@span", sp[0], sp[1], sp[2]]` tag copied directly from `expr_span(src)`. Rewritten identifier/call spans are stable and independent of parser cursor leftovers, which is required for byte-identical warm/cold machine code (since `@span` feeds `rt_err_span` immediates in x64 codegen) and identical diagnostic widths.

Verification scope and non-goals:

- Proven by `tests/run_tests.py`: cold/warm PE and ELF byte identity across `windows-x64` (including classes/inheritance, `lib/result.lum` Result narrowing, nested `list<list<int>>`, `for` loops, UTF-8 BOM/CRLF module, mutable field spans) and phase-1 subset graphs on `windows-x86` and `linux-x64`; runtime output parity; raw cache ASTs containing no `__m` mangled names; partial single-module edit (`hits=4 misses=1`) and graph reshuffle changing module `id`s (warm hits still byte-identical to no-cache reference); `--package` remap re-resolving to a different package root on entry cache hits; identical `--typecheck` text and `--diagnostics=json` output (all type warnings with non-null `line`/`column`/`width`) and `--typecheck=error` rejection without output executable; accidental garbage corruption and SHA-256-valid adversarial bodies (bad tags, huge list counts, 1500-level nesting bombs, negative/oversize integers, missing terminators, wrong magic/version/`src_hash`/`base`, malformed `root` field types, out-of-bounds span paths, negative `for_count`) all falling back safely to source and self-healing to all-hit on the next run; compiler binary byte change invalidating cache via self-hash while `--module-cache-key` salt changes key; cached dependencies never bypassing missing-export errors; import-cycle failures not poisoning cache and later recovery; `--module-cache`/`--module-cache-key` missing-value CLI errors; nonexistent native cache dir graceful fallback; `lumono_build.py --module-cache` recursive directory creation, pass-through, warm/partial-edit byte-identical builds vs uncached builds, and empty-directory rejection; corrupt/policy-mismatch/write-failure warnings (including `--diagnostics=json` structured warnings); `--module-cache-stat` read-only JSON counts/bytes/validity (file set and bytes unchanged), `--module-cache-clear` removal of only exact `mc_<64-hex>.lumcache` regular files while preserving unrelated files, non-hex `.lumcache` names, same-named directories (no recursion), symlinks, and external targets, read-only-file permission failure reporting with exit 1, missing-directory no-op, non-directory path error, and filesystem-root refusal.
- Still unimplemented: separate compilation / `.obj`/`.o` emission and linking; incremental whole-program type checking or code generation (unchanged modules still run rename/typecheck/codegen after their ASTs are reused); remote `registry.json` fetching/materialization and dependency-constraint matching inside native `lumoc` (local `<root>/<pkg>/lumono.toml` and `<root>/<pkg>/<version>/lumono.toml` highest-version lookup via native `--registry <dir>` is implemented); cross-process `lumono_self` interpreter module caching.

### 10.8 Per-module build fingerprints: dry-run report and default-enable decision

`lumono_build.py --module-fingerprints [--json]` is the per-module build-graph fingerprint slice built on top of `--module-cache-probe` rather than a Python re-implementation of import parsing:

- It runs `lumoc <entry> --module-cache-probe --package <name>=<abs_root> ...` (the exact package map and entry used by builds), parses the `format:1` JSON graph, and computes three distinct identities per module plus one graph identity:
  - `source_sha256`: raw file bytes hash reported by the probe (comment/format-only edits change it even when AST is identical, matching §10.5).
  - `interface_sha256`: SHA-256 of the canonical JSON of the module's position-independent `export_sigs` signature records (`canonical_interface_material` in `lumono_build.py`; full schema and invalidation rationale in §10.10). Body-only edits leave `interface_sha256` unchanged while changing `source_sha256` and module `fingerprint`; export name or signature/annotation edits change `interface_sha256`, and unrelated DFS `id` shifts do not. (Originally computed from `sorted(exports)` name pairs only; revised in §10.10 to fix `__m<id>_` contamination and missing signature types.) The probe also emits `export_sigs` per module.
  - Module build `fingerprint`: `sha256("LUMONO_MODFP1|<source_sha256>|<compiler_sha256>|<target>|<canonical JSON target_options>")`. Unlike the position-independent raw-AST cache key (`src_hash` + `comp_id` + `base`, §10.5), this build-oriented fingerprint includes `target`/`typecheck` options so cross-target/typecheck changes never report false reuse.
  - `graph_fingerprint`: SHA-256 of canonical JSON over `entry`, topological `order` (resolved canonical module paths), sorted per-module `(path, source_sha256, fingerprint)` records, resolved `edges` (`from`/`to` canonical paths, `kind`, `spec`), `package_map`, `target`/`options`, and `compiler_sha256`/`runtime_sha256` (mirrors the graph/load-plan key in §10.5).

Dry-run and invalidation semantics:

- Default invocation is pure dry-run: no `lumoc` codegen, no `lumono.lock` creation/refresh, no `.lumono-cache.json` or output writes, and no `.lumono-module-cache.json` creation/update (`--registry-cache` copying is also suppressed).
- Delta summary (`added`/`removed`/`changed`/`unchanged`) compares module `fingerprint`s against `.lumono-module-cache.json` if readable (corrupt JSON treated as empty). Writing that state file requires `--save-module-state` and uses a sibling `.tmp` file + `os.replace` only after a successful probe; probe errors exit 1 and leave any existing state file untouched.
- **Decision (not enabled by default)**: per-module build fingerprints are deliberately not wired into `lumono_build.py`'s build-skip condition. The existing `.lumono-cache.json` whole-program fingerprint already skips the entire `lumoc` invocation when nothing changed; once any reachable module changes, `lumoc` still performs whole-program `rename_program`, `typecheck`, lowering, and PE/ELF code generation (§10.6). Skipping codegen per module is impossible without an object ABI/linker. Per-module and `interface_sha256` reporting is therefore the useful deliverable now (for observability, affected-module previews, and future interface-header caching), and default build semantics stay unchanged.

This document is a design proposal for the unimplemented parts (registry-driven package resolution, interface caching, and separate compilation). Implementation requires approval of the module syntax, cycle policy, export visibility, and whole-program-lowering strategy.

### 10.9 Opt-in per-module incremental build entry (`--incremental`)

`lumono_build.py --incremental` wires the per-module fingerprint report into the real build path as an explicit opt-in, without changing the default build path:

- It is a build mode and is rejected together with `--check`, `--lock-only`, `--explain`, or `--module-fingerprints`.
- Before building it reuses `module_fingerprint_report` (the `--module-cache-probe` graph, module fingerprints, and delta against `.lumono-module-cache.json`) and computes `affected`: added/changed modules plus their transitive dependents over resolved module `dependencies` (fixed-point reachability). Text output is `incremental: modules=<n> graph=<fp>`, `incremental: delta +A -R ~C =U`, `incremental: affected=<n>`, and one `incremental: affected_module <path>` line per affected module; `--json` prints one compact JSON line instead (`mode`, `module_count`, `graph_fingerprint`, `module_cache`, `state`, `affected`).
- It automatically creates `<project-root>/.lumono-modcache` and passes `--module-cache <abs> --module-cache-key <sha256(lumoc.exe)>` to the compiler, or honors an explicit `--module-cache DIR` when provided.
- `.lumono-module-cache.json` is written (atomic `.tmp` + `os.replace`) only after a successful compile or an up-to-date whole-program cache hit; probe failures and compile failures leave the previous state untouched. The default build path and `.lumono-cache.json` whole-program skip remain unchanged.
- A rebuild still runs whole-program `rename_program`/typecheck/codegen (with raw-AST parse reuse), because skipping codegen per module still requires the object ABI/linker described in §10.7. The affected-module list is the actionable dependency preview for future interface-level invalidation.

### 10.10 Interface/export-header caching: feasibility, gap analysis, and first slice

**Scope.** First opt-in slice of interface/export-header caching, layered on the raw-AST module cache (`§10.7`) and `--module-fingerprints` (`§10.8`). It caches **position-independent per-module export interface headers (`export_sigs`)** and makes `interface_sha256` a sound signature-aware interface invalidation key. It does **not** implement separate compilation, object linking, per-module typecheck skipping, or default build-skip changes.

#### What export signature/type info can be cached

`export_sigs` is a list of 5-element records `[name, kind, list1, list2, extra]` (strings and nested string lists only; all strings freshly referenced from source/metadata and never mutated in place afterwards):

- `fn` (`kind = "fn"`): `list1` = parameter annotation type strings (for an untyped `fn`, one `""` per parameter so arity is preserved), `list2` = `[return_type_text]` (`[""]` if unannotated), `extra` = `"typed"` or `"untyped"` (derived from presence in the module's own `g_type_decls` `["fn", ...]` entries). All strings are raw pre-mapping annotation text — no `__m<id>_` names and no module `id` baked in.
- `var` / `val` (`kind = "var"` or `"val"`, taken from raw top-level `decl[0]` so mutable `var` and immutable `val` stay distinct): `list1 = []`, `list2 = [vtype]` (from `g_type_decls` `["var", name, vtype]` annotation records, which top-level annotated `val` also produces; `[""]` if unannotated), `extra = "typed"`/`"untyped"`.
- `class` (`kind = "class"`): `list1` = method signature records `[mname, ptypes_list, rtype]` (from `["method", cname, mname, ptypes, rtype]` entries), `list2` = field signature records `[fname, ftype]` (from `["field", cname, fname, ftype]` entries), `extra` = raw parent type string (`d[2]` when string, `""` otherwise). Line numbers and the `field` `fmark` AST node reference (`tye[5]`) are deliberately excluded, so line shifts from body edits and object identity never enter the interface identity.

Because `export_sigs` is built before line `15064`-style `mod_map_type_text` in-place mutation of the module's `g_type_decls` slice and before `d[1]` `__m<id>_` mangling and `mod_rewrite_stmt`, later in-place mapping or rewriting cannot corrupt the header.

#### What cannot be cached naively and what global state must reset/recompute

Not interface-header-cacheable (must still be recomputed per build with current graph context):
- Mapped export names `exps` (`__m<id>_<name>` for non-entry modules): depend on the current DFS traversal `id`.
- `mod_map_type_text`-mapped `g_type_decls` slices and `mod_named_get`/`mod_own_get` mappings: depend on current module `id`, dependency `id`s, and resolved import aliases (`g_cur_own`, `g_cur_imports`, `g_cur_named`).
- `mod_rewrite_stmt` output ASTs and `g_mod_asts` (post-rewrite ASTs in this compiler): embed current graph `id` names. The raw-AST cache (`§10.7`) caches pre-rewrite ASTs instead; interface sidecars never carry ASTs.
- Global side-table positions/indices (`type_start`, `cls_type_start`, `g_node_spans` list order, AST node object identities) and any `g_tc_*` / `g_result_helpers` / codegen/pool labels.

Global state that must still run or be reset on interface sidecar hits:
- The graph walk, DFS `id` assignment, `g_mod_paths`/`g_mod_asts`/`g_mod_exports`/`g_mod_ifaces`/`g_mod_if_ctx`/`g_mod_loading` slot allocation, and `g_mod_ifaces` plus `g_mod_if_ctx` reset to `[]` alongside the other `g_mod_*` arrays in `module_cache_probe`, `load_program`, and `load_program_full` (`g_mc_if_hits`/`g_mc_if_misses` are reset when `--module-interface-cache` is parsed).
- `own`/`exps` construction, `mcp_named_ok` named-import visibility checks, `mod_resolve_parent` (in `g_mod_order` topological order after all modules load), global type-slice replay and `mod_map_type_text` mapping, `rename_program`, `mod_rewrite_stmt`, `typecheck`, optimization, and codegen. Skipping `mod_export_sigs` on a hit skips only export signature header derivation; warm/cold PE and ELF binaries and diagnostics are therefore byte-identical.
- `--module-cache-probe` forces `g_mc_if_dir = ""` and always derives `export_sigs` fresh from raw AST + `g_type_decls` delta so the probe remains uncached ground truth.

#### Gaps found in `interface_sha256` and invalidation model

1. **DFS `id` contamination (false invalidation)**: the previous formula hashed `sorted(m["exports"])` = `[public_name, "__m<id>_<name>"]` pairs. Inserting an unrelated earlier import shifted module DFS `id`s, which changed `mapped_name` (`__m2_double` to `__m3_double`) and therefore changed `interface_sha256` for a byte-identical module with unchanged exports. Fixed: `interface_sha256` now hashes `export_sigs`, which never contains mangled names (verified in tests by asserting mapped `exports` strings change across a graph `id` shift while `interface_sha256` stays identical).
2. **Missing signature types (missed invalidation)**: hashing export names alone could not detect `export fn double(x: int): int` changing to `export fn double(x: string): int` or class field/method type edits. Fixed: `interface_sha256 = sha256(canonical_interface_material(export_sigs))` where `canonical_interface_material` sorts `export_sigs` by export name (and class method/field lists by method/field name) and serializes with `json.dumps(..., ensure_ascii=False, separators=(",", ":"))`. Pure body edits and line shifts leave it unchanged; export signature/type/name changes change it.
3. **Dependency interface context and invalidation report**:
   - Each module also reports `interface_context_sha256` = SHA-256 of compact sorted JSON `{"self": interface_sha256, "deps": [<sorted direct dependency interface_sha256 values>]}`. It changes exactly when the module's own interface or a direct dependency's interface changes — insensitive to body-only edits of dependencies and DFS `id` shifts.
   - State file `.lumono-module-cache.json` (still `"format": 1`) now also stores `"interfaces": {path: interface_sha256}`. `--module-fingerprints` computes `state["interface"] = {added, removed, changed, unchanged}` by comparing `interface_sha256` against `prev["interfaces"]` (older state files lacking `interfaces` simply report all current modules as interface-`added` on the first comparison) and `interface_affected` = `added` plus `changed` interface modules plus their transitive dependents over resolved module `dependencies`. Body-only edits of a dependency therefore produce an empty `interface_affected` list while signature edits of a dependency pull its importers into `interface_affected`. This remains dry-run reporting only and does not replace `fingerprint`-based `state["changed"]` or `--incremental`'s body-level `affected_module_paths` in the build path.

#### Opt-in native slice: `--module-interface-cache <dir>`

- CLI: `lumoc <input.lum> [-o <out>] [--module-cache <dir>] --module-interface-cache <dir> [--module-cache-stats]`, and `lumono_build.py --module-interface-cache DIR` pass-through (resolves relative `DIR` against project root, creates it recursively, rejects empty/whitespace strings and the filesystem root, and passes `--module-cache-key <compiler sha256>` so compiler identity salt matches `--module-cache` runs). Native `lumoc` uses the same recursive cache-directory creation and best-effort warning semantics as `--module-cache`: it never refuses to compile for a missing/unwritable directory. Missing/empty CLI argument fails with `compile error: --module-interface-cache needs a directory` (exit 1). `--module-interface-cache` works both with and without `--module-cache`.
- Lookup and payload (v2 context sidecars): entry path is `<dir>/if_<mcp_sha256(comp_id + "|MCIF2|" + src_hash + "|" + str(base))>.lumcache` (`MCIF2` namespace tag is distinct from v1 `MCIF1` filenames and untouched `mc_<...>` raw-AST entries, so `--module-cache-clear` never deletes `if_` entries and old `MCIF1` files are ignored without warnings). Payload envelope is `["LUMONO_MODIF", 2, src_hash, base, comp_id, export_sigs, if_hash, ctx_hash]` (8 fields): `if_hash = mcp_sha256(mcp_ser(export_sigs))` is the compiler's interface signature digest, and `ctx_hash` is the native `interface_context_sha256`-style context digest. `base` is stored and compared verbatim (the loader's `base` argument, which may be integer `0` or a path string — compared with `env[3] != base`, never string-type-asserted). Envelopes are serialized with `mcp_ser`, wrapped as `<sha256(body)>
<body>` and roundtrip-verified with `mcp_eq` before any write, then written atomically via `mc_write_atomic` (temp file + rename, `if_force_write` overwrite on self-heal).
- Native context digest `ctx_hash` formula: `mc_val_sha256(["LUMONO_IFCTX", 1, self_if_hash, dep_ctx_pairs, ctx_salt_hash])`, where `mc_val_sha256(v)` is `mcp_sha256(mcp_ser(v))` (`""` on serializer failure); `self_if_hash` is the verified module `if_hash` (`env[6]` recomputed from `env[5]`); `dep_ctx_pairs` is the sorted (byte-lexicographic `mcif_ctx_str_lt` over `__load8` bytes, deduplicated by path) list of `[g_mod_paths[did], g_mod_if_ctx[did]]` over distinct direct `g_mod_edges` dependency ids `did` of this module (so DFS `id` assignment and import statement order do not change it; `g_mod_if_ctx` values were computed and verified earlier in DFS when each dependency finished loading); and `ctx_salt_hash = mc_val_sha256(["LUMONO_IFCTX_SALT", 1, comp_id, g_target, g_typecheck, g_strict_strings, pkgs_sorted])` binds compiler identity (`comp_id` = binary hash plus `--module-cache-key` salt `g_mc_salt`), target `g_target`, typecheck mode `g_typecheck` (0 default, 1 warn, 2 error) and strict-string option `g_strict_strings`, and sorted `name=root` `--package` mapping strings. Relationship to `--module-fingerprints` `interface_context_sha256`: `lumono_build.py`'s JSON `interface_context_sha256` hashes canonical JSON `{"self": interface_sha256, "deps": [...]}` over direct (non-transitive) dependencies for dry-run reports and is **unchanged** (neither probe JSON nor `--module-fingerprints` JSON fields changed); native `ctx_hash` uses compiler `mcp_ser` encoding, transitive verified dependency context digests, and compiler/target/options/package salt, and is what gates sidecar hits. Both invalidate on self and dependency interface changes; their byte values intentionally differ by serialization format.
- Why `ctx_hash` is validated inside a stable filename rather than embedded in the filename: with an unchanged module source hash, `if_<...>` path stays the same when a dependency's interface context changes. Load therefore looks up the stable path, validates envelope integrity and `export_sigs`/`if_hash`, then recomputes `exp_ctx = mcif_ctx_hash_for_module(mod_id, env[6], comp_id)` from the *verified* `env[6]` (never trusting an unverified `export_sigs` field) and checks `env[7] == exp_ctx`. A context mismatch invalidates in place with `if_force_write = true` and `mc_write_atomic` replacement — no accumulation of orphan stale-context sidecar files, and independent modules (whose `ctx_hash` did not change) still hit on the same run.
- Cache behavior: on a valid hit (outer SHA-256, strict `mcp_deser` full consumption, version `2`, 8-field shape, `src_hash`/`base`/`comp_id` equality, `mc_validate_if_sigs` shape check, `if_hash` equality, and `ctx_hash == exp_ctx` context digest equality all pass) the loader **uses cached `export_sigs` directly and skips `mod_export_sigs` derivation**, setting `g_mod_ifaces[id] = export_sigs` and `g_mod_if_ctx[id] = ctx_hash` so dependents compute their own context from this verified context. On miss it runs `mod_export_sigs` (pure header derivation), computes `if_ctx_hash` and serializes `if_blob`, and writes after module load completes with `g_errors == 0` via `mc_write_atomic` when `if_force_write` or file missing (with post-write `file_exists` check). Compiler `g_mod_if_ctx` slot creation pushes `""` and resets to `[]` alongside `g_mod_ifaces` in `module_cache_probe`/`load_program`/`load_program_full`.
- Failure/negative behavior: corrupt payloads (bad outer hash, truncation, trailing bytes, non-8-field v2 list, bad magic, failed `mc_validate_if_sigs`, non-string `env[6]`/`env[7]`, mismatched `if_hash`) emit `module_cache.if_corrupt` (`g_mc_if_corrupt = 1`); format/version/metadata mismatches (`env[0] != "LUMONO_MODIF"`, version != 2 **including legacy v1 7-field sidecars placed at a v2 path**, `src_hash`/`base`/`comp_id` mismatch from cross-module swaps) emit `module_cache.if_incompatible` (`g_mc_if_corrupt = 2`); context digest mismatch (`env[7] != exp_ctx`, `g_mc_if_corrupt = 3`) emits `module_cache.if_context` with message `interface cache context digest mismatch in <path>; rebuilding from source and replacing the entry`. All three self-heal by rebuilding from source and writing a fresh v2 sidecar on success; miss on an absent file or changed source/compiler-salt filename emits no warning and does not force write. Unwritable native directory emits `module_cache.if_write_failed` (compilation still exits 0 and produces reference binary). Failed or error-producing module loads never write sidecars. Source edits (`src_hash` change) naturally change the filename key.
- What is deliberately not memoized (blocker for full interface typecheck skipping): whole-program `typecheck` runs over the merged, in-place `mod_map_type_text`-mapped `g_type_decls` table after `mod_resolve_parent` topological parent resolution and checks cross-module class inheritance/override, field and method argument types against the combined program's type context. A module's typecheck outcome is therefore not a pure function of only its own source hash plus direct dependency header digests without constructing isolated per-module type-context snapshots; skipping global typecheck on a context hit could change diagnostics. This slice consequently memoizes only pure `export_sigs` header derivation (`mod_export_sigs`) and never skips typecheck, `mod_rewrite_stmt`, `mod_map_type_text`, `mod_resolve_parent`, lowering or codegen. Default builds (without `--module-interface-cache`) are completely unchanged.
- Observability and tests: with `--module-cache-stats`, `--module-interface-cache` prints a separate `module interface cache: hits=H misses=M` line (existing `module cache: hits=... misses=...` format unchanged); `--module-fingerprints` and `--module-cache-probe` output fields are unchanged (probe forces `g_mc_if_dir = ""` and never writes `if_` files). Covered in `tests/run_tests.py` by the `module interface cache` block (v1 tests, all passing unchanged against v2) and the new `module interface context cache` block (cold/warm and combined raw+interface cache parity, probe `export_sigs` ground-truth equality, `--module-fingerprints` `canonical_interface_sha256` parity, dependency `unused_extra` signature edit invalidating 2 dependent sidecars with `module_cache.if_context` (`hits=1 misses=3`, independent helper sidecar bytes unchanged) and warm `4/0` convergence, `--typecheck=error` `g_typecheck` option salt and `--package` map salt invalidation on the exact same 4 `if_` filenames (`hits=0 misses=4`, 4 context warnings, `.exe` parity), `--module-cache-key` salt filename namespace isolation without warnings while default salt sidecars still hit, byte-valid synthetic legacy v1 sidecar (`module_cache.if_incompatible`, `hits=3 misses=1` self-heal to parsed v2), corrupt bytes (`module_cache.if_corrupt`) and valid-sha tampered `ctx_hash` (`module_cache.if_context`) self-heal, `linux-x64` ELF cold/warm parity vs same-output-path non-cache reference plus `elf_trap_emu` run (`23\n`), and `lumono_build.py` default build parity).

### 10.11 Native `--registry` local package lookup (direct manifest and local version-subdirectory slices)

Native `lumoc` accepts repeatable `--registry <dir>` options for direct (non-`lumono_build.py`) compilation:

- When a non-relative package import `<pkg>/<path.lum>` is not matched by an explicit `--package <pkg>=<root>` entry, `pkg_path_resolve` falls back to `mod_reg_pkg_get(pkg)`: scanning `g_reg_roots` in command-line order and returning the first matching package root in each root before moving to the next root. Empty, `.` and `..` package names are skipped. Explicit `--package` always takes precedence regardless of flag order.
- Per registry root `<dir>` in `g_reg_roots`, `mod_reg_pkg_get` first validates `<pkg>` with `reg_pkg_name_ok` (non-empty, not `.`/`..`, no `/` or `\` — matching `lumono_build.py` `safe_registry_component`, so backslash segments like `sub\..\..\other` cannot be collapsed by `mod_norm` to escape the registry root; Task 39), then checks direct `<dir>/<pkg>/lumono.toml` (`file_exists`); if present it returns `mod_norm(<dir>/<pkg>)` immediately. Otherwise it lists local subdirectories of `<dir>/<pkg>` via `__os_list_dirs` (`RT_LIST_DIRS` using `FindFirstFileA`/`FindNextFileA`/`FindClose` `IAT14..16` gated by `g_need_list_dirs` on full x64; only directories, excluding `.`/`..`, returned newline-separated in a Lumono string block) and considers `<dir>/<pkg>/<sub>/lumono.toml` files. Subdirectories without `lumono.toml` or plain files named like versions are ignored. `reg_toml_str_field` only matches `name`/`version` keys at top level (before any `[section]`) or inside a `[package]` section header allowing spaces/tabs inside brackets (`[ package ]`) and spaces/tabs plus an optional `#` comment or trailing CRLF after `]`, while rejecting junk trailers such as `[package]junk` (Task 42); keys inside other `[...]` sections are ignored. String values accept both double-quoted basic strings and (since Task 41) single-quoted TOML literal strings (scanned to the next `'`). Double-quoted scanning skips backslash-escaped characters and both quote forms require a closing quote on the same line, rejecting unterminated strings instead of slicing to end of line (Task 42). Task 43 also matches quoted basic/literal keys (`"name"`/`'name'`, exact `name`/`version` match) alongside bare keys and validates via `reg_toml_tail_ok` (shared with section-header trailer checks) that only spaces/tabs, an optional `#` comment, or trailing CRLF follow the closing value quote, rejecting trailing junk like `version = "1.2.0"junk`. Task 47 also accepts TOML root-table dotted keys `package.name` and `package.version` (bare or `"..."`/`'...'` quoted key segments, optional spaces/tabs around `.`) only in the root table before any `[section]` header (`sec_mode == 0`); inside `[package]` or other sections `package.name` remains a nested sub-table key and is ignored, matching `tomllib`/`lumono_build.py` `package_identity`. Root bare `name` shorthand, first-match line order, `nm == pkg` identity, and version-subdir fallback to subdir name are unchanged. Double-quoted basic-string values decode TOML escapes (`\b`, `\t`, `\n`, `\f`, `\r`, `\"`, `\\`, `\uXXXX`, `\UXXXXXXXX`) to exact byte sequences and reject unknown/incomplete escapes, non-scalar codepoints (surrogates `0xD800..0xDFFF` or `>0x10FFFF`), and unescaped control bytes (`<0x20` except tab `0x09`, and `0x7F`), matching `tomllib` (Task 49); single-quoted literal strings never decode escapes. Task 50 also accepts root-table single-line inline-table manifests `package = { name = ..., version = ... }` (bare or quoted keys in any order, single- or double-quoted string values with basic escapes decoded, `#` trailers/CRLF accepted, and non-target values such as `entry` strings with `,`/`}` or nested arrays/tables skipped structurally via `reg_toml_inline_pkg_field`/`reg_toml_inline_val_delim`), validated over the whole inline table before returning a value: trailing/double commas, missing commas, duplicate target keys, multi-line inline tables, or trailing junk after `}` reject the inline entry, non-string values (e.g. `name = 123`) return `""` for that field, and inline `package = {...}` lines under `[build]`/`[package]` (`sec_mode != 0`) are ignored. A value failing decode/trailer checks is skipped like an invalid value (so `version` falls back to subdir name and `name` returns `` unless a later valid line matches). A subdir manifest whose scoped `name` is missing, empty, or differs from `<pkg>` is skipped (Task 39: `nm == pkg` required, matching `lumono_build.py` `choose_registry_package`); manifests omitting `version` still fall back to the subdir name when `name == pkg` and the subdir name is a strict version.
- Version for each candidate is manifest `version = "..."` (scanned by `reg_toml_str_field`, handling flat keys and `[package]`-table keys and ignoring `#` comments, no `\r` literal reliance) with fallback to the subdirectory name when `version` is absent. Candidates are only ranked when `reg_strict_ver_ok(ver)` holds (exactly 2 or 3 dot-separated components of 1-9 ASCII digits each, matching `lumono_build.py` `parse_version` grammar with a 9-digit bound), so non-semver manifest versions (`99.0-rc.1`, `v2.0.0`, `2beta`) and non-version directory fallbacks (`latest`, `build`) are skipped. `reg_ver_parts`/`reg_ver_cmp` compare decimal digits of dot-separated components numerically (`1.10.0` beats `1.2.0`, `1.2` equals `1.2.0` with missing components counting as `0`, ties keep the first seen entry). The highest-version candidate directory in the first root that has any valid candidate is returned (`<dir>/<pkg>/<version-subdir>`, so imports resolve `src/...` beneath it).
- Multiple `--registry` roots in native `lumoc` are searched in source order: the first root with a matching direct package or valid version-subdirectory candidate wins, regardless of versions offered by later roots (pinned by `run_tests.py` Task 20/27/47/49/50 tests). This differs from `lumono_build.py`'s local directory-registry resolution: `choose_registry_package` collects matching candidates across all `--registry` roots and sorts `(parse_version(version), -root_index)`, so the global highest matching version across all local roots wins and an earlier root only breaks exact-version ties (`PACKAGE_SYSTEM.md`); remote registry sources in `lumono_build.py` use source-priority ordering. Native explicit `--package` mappings still take precedence over `--registry` in both tools, regardless of flag order. Unconstrained misses fall through to the unchanged `unknown package: <pkg>` compile error; with active constraints for `<pkg>`, misses fail with `package constraint not satisfied: <pkg>`. Missing or empty `--registry` values fail immediately with `compile error: --registry needs a directory`. `--registry` also opts the CLI into `new_mode` argument parsing and is listed in `print_usage`.
- Raw-AST `--module-cache` entries are loaded before import path resolution and key on `(comp_id, src_hash, base)`, so they remain valid across `--registry` maps. Interface cache context salts (`mcif_ctx_salt_hash`) hash the sorted `g_reg_roots` list alongside `g_pkg_names`/`g_pkg_roots`, and (Task 56, only when non-empty) sorted `name=range` entries from `--constraint`, so switching roots or constraints triggers context digest mismatch while unconstrained salt bytes stay unchanged.
- Remaining boundary (all in `lumono_build.py`, not native `lumoc`): remote `http(s)://`/`file://` `registry.json` fetching, inline/archive materialization, content-addressed archive/index caching, `--offline`, and lockfile `remote_pin` verification — **re-verified blocked natively in Task 57**: `lumoc.lum` contains 0 occurrences of `http`, `parse_json`/`json_parse`, `WinHttp`/`wininet`/`URLDownloadToFile`, `file://`, `inflate`/`zlib` (sole `fn json_` is the diagnostic string escaper). Self-hosted native remote fetching would require a bare-metal HTTP/TLS client, JSON parser, archive format/inflate decoder, and safe materializer duplicating `lumono_build.py`; intentional non-goal for local compiler increments, kept in `lumono_build.py`; automatic `[dependencies]` loading without flags (Task 56 added `--constraint <pkg>=<range>` and Task 57 added opt-in `--manifest <lumono.toml>` which loads `[dependencies]` path specs relative to the manifest directory into package mappings with precedence `--package` > manifest path > `--registry` and turns version-only specs into native registry constraints, matching `lumono_build` string=path / table=path+version / table=version semantics); and cross-root global highest-version sorting across `--registry` roots (native intentionally pins source-order root priority; `choose_registry_package` performs global version sort with earlier-root tie-break).
