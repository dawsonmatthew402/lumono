# Compiler Module Template

The current compiler implementation is concentrated in a single `lumoc.lum`. The modules below are **logical boundaries/interface contracts**, not independent source files. When adding a compiler module, you must follow this template to provide responsibilities, inputs/outputs, interfaces, a minimal example, and test samples.

## Module Responsibilities and Interfaces at a Glance

| Module | Responsibility | Input | Output | Main interface / code anchors | Minimal implementation example | Test sample |
|---|---|---|---|---|---|---|
| Lexer | Convert source code into tokens with line numbers | `src: string` | token list | `lex(src)`, `g_toks` | `lex` splits `var x = 1` into a `KW/ID/OP/INT` sequence | `tests/basic.lum` |
| Parser | Convert a token sequence into an AST | tokens | AST list | `parse_program`, `parse_stmt`, `parse_expr`, `parse_block` | `parse_stmt_core` recognizes `if/while/for/fn/class` | `tests/parse_error.fail.lum` |
| AST | Unified node representation consumed by the type checker/IR/backends | source semantics | list-form AST nodes | `["fn", name, params, body]`, `["if", ...]`, `["call", ...]` | `["bin", "+", left, right]` represents addition | `tests/ir_cfg.lum` (indirectly verified via lowering) |
| Type Checker | Infer string/list/map/class types and perform strict validation | AST | type table + diagnostics | `infer_string_types(fs)`, `validate_string_program(fs)` | Infer the string type of `var s = "a" + b` | `tests/target_errors/string_int_add.lum` |
| IR | Lower the AST to the shared expression IR / CFG-style linear IR | AST | CFG instruction list | `ir_opt_program`, `cfg_lower_expr`, `cfg_lower_stmt`, `--emit-ir` | `1 + 2` lowers to `const 1; const 2; bin +` | `tests/ir_cfg.lum`, `tests/ir_strings.lum` |
| Optimizer | Constant folding and control-flow cleanup at the target- and backend-independent layer | AST / CFG | optimized AST/CFG | `ir_opt_program`, `cfg_opt`, `--opt-report` | Fold `1 + 2 * 3`; delete unreachable blocks/redundant jumps | `tests/opt_fold.lum`, `tests/ir_const_branch.lum` |
| Code Generator | Convert IR/AST into target machine code and object files | IR or AST | machine code buffer, ELF/PE file | `y_ir_gen_fn`, `x_ir_gen_fn`, `arm_ir_gen_fn`, `gen_*` | `x_ir_gen_fn` generates x86-64 machine code for each IR instruction | `tests/cross_target.lum`, `tests/ir_lists.lum` |
| Runtime | Provide allocation/GC, strings, containers, printing, and JNI helpers | runtime call | target semantic result | `runtime.lum`, `XH_*`, `YH_*`, `AH_*` | `XH_concat` allocates and returns the concatenated string | `tests/target_cases/gc_stress.lum`, `tests/target_cases/gc_list_stress.lum` |

## How to Copy

1. Copy `MODULE_TEMPLATE.md` as the new module description and fill in all `<...>` placeholders.
2. Copy `module_test_template.py` and `sample_input.lum`, and adapt them into the module's minimal test entry.
3. Provide the module interface functions in the real implementation; do not write only comments or pseudocode.
4. Add success-path, error-path, and cross-target verification; mark the status as implemented/partial/planned.

## Filled Example: Optimizer

- Responsibility: optimize the shared IR without changing observable program semantics.
- Input: AST (`ir_opt_program`) or CFG instruction list (`cfg_opt`).
- Output: optimized AST/CFG, with folding/cleanup counts updated.
- Interface: `ir_opt_program(fs)`, `cfg_opt()`, CLI `--opt-report`, `--emit-ir`.
- Minimal implementation example:
  ```lumono
  fn cfg_opt() {
    // remove const/load+drop pairs, fold const branches, remove unreachable blocks
    // then clean fall-through jumps and unused labels
    cfg_elim_unreachable()
    cfg_clean_jumps()
    return NUL
  }
  ```
- Test sample: `python templates/compiler-module/module_test_template.py` (checks `--emit-ir`, `--opt-report`, and actual Windows x64 execution).

## Known Current Limitations

- Lexer/Parser/AST/Type Checker/IR/Optimizer/Codegen/Runtime have not yet been split into independent source files or packages.
- There is no public AST dump CLI; currently they can only be observed indirectly through IR/optimization reports.
- The full Windows x64 backend still consumes the AST directly; IR is consumed only by subsets of the Windows x86, x86-64, and ARM64 backends.
- class/closures have not yet entered the CFG IR.
