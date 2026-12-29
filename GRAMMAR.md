# Lumono Grammar

> Scope: the grammar accepted by the current parser (✅ implemented). It does not imply that every backend supports every semantic feature; see `LANGUAGE_SPEC.md`, `TYPE_SYSTEM.md`, and `SEMANTICS.md`. Planned syntax is not included here.

## Program and Blocks

```ebnf
program        = { statement } ;
block          = "{" { statement } "}" ;
statement      = var_decl
               | fn_decl
               | class_decl
               | interface_decl
               | import_stmt
               | export_stmt
               | if_stmt
               | while_stmt
               | for_stmt
               | return_stmt
               | break_stmt
               | continue_stmt
               | expr_stmt ;

import_stmt    = "import" STRING "as" IDENT [ ";" ] ;
               | "import" "{" named_import { "," named_import } "}" "from" STRING [ ";" ] ;
named_import   = IDENT [ "as" IDENT ] ;
export_stmt    = "export" ( fn_decl | class_decl | interface_decl | var_decl ) ;

expr_stmt      = expression [ ";" ] ;
```

Source is tokenized; statements are separated by grammar and an optional `;`. Line comments start with `//`.

## Declarations

```ebnf
var_decl       = ( "var" | "val" | "const" ) IDENT [ type_annotation ] [ "=" expression ] [ ";" ] ;
fn_decl        = "fn" IDENT [ type_params ] "(" [ parameters ] ")" [ type_annotation ] block ;
parameters     = parameter { "," parameter } ;
parameter      = IDENT [ type_annotation ] ;
type_params    = "<" type_param { "," type_param } ">" ;
type_param     = IDENT [ ":" IDENT ] ;

class_decl     = "class" IDENT [ type_params ] [ ":" class_bases ] "{" { class_member } "}" ;
class_bases    = IDENT { "," IDENT } ;
class_member   = method_decl | field_decl ;
method_decl    = [ "fn" ] IDENT "(" [ parameters ] ")" [ type_annotation ] block ;
field_decl     = [ "var" | "val" ] IDENT type_annotation [ ";" ] ;

interface_decl = "interface" IDENT "{" { method_sig } "}" ;
method_sig     = "fn" IDENT "(" [ parameters ] ")" [ type_annotation ] [ ";" ] ;

type_annotation = ":" [ "[]" ] IDENT [ "<" balanced-angle-content ">" ] ;
```

Notes:

- `var` is mutable; `val` and `const` are immutable bindings in the current implementation.
- `type_annotation` is parsed, and class field names use it for inference, but it is not a full static type system. Nested generic forms such as `list<list<int>>` and `map<string,list<int>>` are accepted: inside annotations the lexer's `>>` shift token counts as two closing angles, and a `>=` token closes one angle and leaves `=` for the initializer.
- Class constructors are named `init` and are parsed as methods.
- `import` and `export` are recognized keywords; `as` is contextual after an import path.
- `import` and `export` are top-level only. `export` is accepted for `fn`, `class`, `interface`, `val`, `const`, and `var`.
- Top-level generic functions and classes use `fn name<T>` / `class Box<T>`; an optional `: Iface` bound after a type parameter is parsed. Call sites do not accept explicit `<T>` arguments.
- `interface Name { fn m(...): R }` is parsed. A class header may list one or more bases/interfaces after `:`.
- Import paths beginning with `.` or `/` are path-relative; other Lua-style strings are package-qualified paths resolved through the compiler's `--package name=path` map or native `--registry <dir>` local registry lookup (direct manifest or highest local version subdirectory).

## Control Flow

```ebnf
if_stmt        = "if" expression block
                 { "elif" expression block }
                 [ "else" ( block | if_stmt ) ] ;
while_stmt     = "while" expression block ;
for_stmt       = "for" IDENT "in" expression [ ".." expression ] block ;
return_stmt    = "return" [ expression ] [ ";" ] ;
break_stmt     = "break" [ ";" ] ;
continue_stmt  = "continue" [ ";" ] ;
```

- `for i in start..end` iterates integers with `end` exclusive.
- `for x in expr` iterates list elements or map keys; this is the same `for` keyword.
- `else if` is accepted in addition to `elif`.

## Expressions

```ebnf
expression     = assignment ;
assignment     = or_expr [ ( "=" | "+=" | "-=" | "*=" | "/=" | "%=" | "&=" | "|=" | "^=" ) assignment ] ;
or_expr        = and_expr { ( "||" | "or" ) and_expr } ;
and_expr       = eq_expr { ( "&&" | "and" ) eq_expr } ;
eq_expr        = cmp_expr { ( "==" | "!=" ) cmp_expr } ;
cmp_expr       = bitor_expr { ( "<" | "<=" | ">" | ">=" ) bitor_expr } ;
bitor_expr     = bitxor_expr { "|" bitxor_expr } ;
bitxor_expr    = bitand_expr { "^" bitand_expr } ;
bitand_expr    = shift_expr { "&" shift_expr } ;
shift_expr     = term { ( "<<" | ">>" ) term } ;
term           = factor { ( "+" | "-" ) factor } ;
factor         = unary { ( "*" | "/" | "%" ) unary } ;
unary          = ( "!" | "not" | "-" | "~" ) unary | postfix ;
postfix        = primary { call_suffix | index_suffix | member_suffix } ;
call_suffix    = "(" [ expression { "," expression } ] ")" ;
index_suffix   = "[" expression "]" ;
member_suffix  = "." IDENT [ "(" [ expression { "," expression } ] ")" ] ;
primary        = INT
               | STRING
               | "true" | "false"
               | IDENT
               | "(" expression ")"
               | "[" [ expression { "," expression } ] "]"
               | "{" [ expression ":" expression { "," expression ":" expression } ] "}" ;
```

## Lexical Forms (Indicative)

```text
IDENT       = ( letter | "_" ) { letter | digit | "_" }
INT         = digit { digit }
STRING      = '"' { escaped-char | normal-char | "${" expression "}" } '"'
COMMENT     = "//" { any-char-except-newline }
```

String interpolation and `\${` escaping are implemented. The current grammar includes namespace/named/package-qualified imports, explicit `export` declarations, `interface`, and generic function/class declarations. `float`, `any`, `module`, `match`, `try/catch`, and lambda literals are **not** part of the current grammar.

## Status

- ✅ Implemented: declarations, functions, classes, interfaces, generic function/class declarations, if/elif/else, while, for, functions/closures, list/map literals, assignment and compound assignment, string interpolation, calls/index/member/method syntax, top-level `export`, relative namespace `import "./path.lum" as alias`, named imports, and package-qualified imports.
- ⚠️ Partial: type annotations (parsed, not fully enforced), target-specific language coverage.
- ⏳ Planned / not syntax yet: exceptions, float/any, destructuring, operator overloading.
