# Module Package Template

Copy this directory to start a small multi-file module package.

Current language support:

- A `.lum` file is a module.
- `export` is allowed on top-level `fn`, `class`, `interface`, `val`/`const`, and `var`.
- Relative namespace imports use `import "./lib.lum" as lib`.
- Named imports use `import { add, BASE as base } from "./lib.lum"`.
- Package-qualified imports such as `import "mathlib/src/mathlib.lum" as math` resolve through `--package name=path` or native `--registry <dir>` (direct `<pkg>/lumono.toml`, otherwise the highest local `<pkg>/<version>/` subdirectory).
- Unmarked top-level declarations are private.
- Import cycles are rejected.
- Opt-in `--module-cache` / `--module-interface-cache` exist. Separate compilation is not implemented.

Files:

- `lib.lum`: exported functions/value and a private helper
- `main.lum`: namespace import and entry-point usage
- `named_main.lum`: named import with alias
- `expected.out`: expected stdout
- `named.expected.out`: expected named-import stdout

Run from the repository root:

```bat
lumoc.exe templates\module-package\main.lum templates\module-package\_check.exe runtime.lum
templates\module-package\_check.exe
```

The expected output is:

```text
15
```

The template is verified by `templates\check_templates.py`.
