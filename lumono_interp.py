#!/usr/bin/env python3
"""Lumono reference interpreter v0.2 - subset that actually runs Lumono code."""
import os
import sys

KEYWORDS = {
    "fn", "val", "var", "const", "if", "else", "for", "in", "while",
    "return", "true", "false", "break", "continue", "and", "or", "not",
    "class", "extends", "void", "int", "float", "string", "bool", "any",
}


class Tok:
    __slots__ = ("type", "value", "line")

    def __init__(self, type_, value, line=0):
        self.type = type_
        self.value = value
        self.line = line

    def __repr__(self):
        return f"{self.type}({self.value!r})"


def tokenize(src):
    toks, i, n, line = [], 0, len(src), 1
    two = {"==", "!=", "<=", ">=", "&&", "||", "..", "<<", ">>"}
    while i < n:
        c = src[i]
        if c == "\n":
            line += 1
            i += 1
            continue
        if c in " \t\r":
            i += 1
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c.isalpha() or c == "_":
            j = i
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            w = src[i:j]
            toks.append(Tok("KW" if w in KEYWORDS else "IDENT", w, line))
            i = j
            continue
        if c.isdigit():
            j, fl = i, False
            while j < n and (src[j].isdigit() or (src[j] == "." and j + 1 < n
                                                  and src[j + 1].isdigit() and not fl)):
                if src[j] == ".":
                    fl = True
                j += 1
            toks.append(Tok("FLOAT" if fl else "INT", src[i:j], line))
            i = j
            continue
        if c == '"':
            j, buf = i + 1, ""
            while j < n and src[j] != '"':
                if src[j] == "\\" and j + 1 < n:
                    buf += {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}.get(src[j + 1], src[j + 1])
                    j += 2
                else:
                    buf += src[j]
                    j += 1
            if j >= n:
                raise SyntaxError(f"unterminated string at line {line}")
            toks.append(Tok("STR", buf, line))
            i = j + 1
            continue
        if c == "'":
            j = i + 1
            if j < n and src[j] == "\\" and j + 1 < n:
                ch = {"n": "\n", "t": "\t", "\\": "\\", "'": "'"}.get(src[j + 1], src[j + 1])
                j += 2
            elif j < n:
                ch = src[j]
                j += 1
            else:
                ch = ""
            toks.append(Tok("STR", ch, line))
            i = j
            continue
        if src[i:i + 2] in two:
            toks.append(Tok("OP", src[i:i + 2], line))
            i += 2
            continue
        if c in "+-*/%=(){}[],:.;<>!&|^~":
            toks.append(Tok("OP", c, line))
            i += 1
            continue
        raise SyntaxError(f"unexpected character {c!r} at line {line}")
    toks.append(Tok("EOF", "", line))
    return toks


class Parser:
    def __init__(self, toks):
        self.t = toks
        self.p = 0

    def peek(self):
        return self.t[self.p]

    def at(self, value):
        tok = self.peek()
        return tok.type in ("OP", "KW") and tok.value == value

    def take(self):
        tok = self.t[self.p]
        self.p += 1
        return tok

    def expect(self, value):
        if not self.at(value):
            raise SyntaxError(f"expected {value!r} but got {self.peek()!r}")
        return self.take()

    def parse(self):
        body = []
        while self.peek().type != "EOF":
            body.append(self.stmt())
        return ("block", body)

    def block(self):
        self.expect("{")
        body = []
        while not self.at("}"):
            if self.peek().type == "EOF":
                raise SyntaxError("unclosed block")
            body.append(self.stmt())
        self.expect("}")
        return body

    def stmt(self):
        tok = self.peek()
        if tok.type == "KW" and tok.value in ("val", "var", "const"):
            kw = tok.value
            self.take()
            name = self.expect_ident()
            self.skip_type_annotation()
            init = ("lit", None)
            if self.at("="):
                self.take()
                init = self.expr()
            self.opt_semi()
            return ("val", name, init, kw == "var")
        if tok.type == "KW" and tok.value == "fn":
            self.take()
            name = self.expect_ident()
            self.expect("(")
            params = []
            while not self.at(")"):
                p = self.expect_ident()
                self.skip_type_annotation()
                params.append(p)
                if self.at(","):
                    self.take()
            self.expect(")")
            self.skip_type_annotation()
            return ("fn", name, params, self.block())
        if tok.type == "KW" and tok.value == "if":
            return self.if_stmt()
        if tok.type == "KW" and tok.value == "while":
            self.take()
            cond = self.expr()
            return ("while", cond, self.block())
        if tok.type == "KW" and tok.value == "for":
            self.take()
            var = self.expect_ident()
            self.expect("in")
            start = self.expr()
            self.expect("..")
            end = self.expr()
            return ("for", var, start, end, self.block())
        if tok.type == "KW" and tok.value == "return":
            self.take()
            if self.at("}") or self.peek().type == "EOF":
                return ("return", None)
            val = self.expr()
            self.opt_semi()
            return ("return", val)
        if tok.type == "KW" and tok.value == "break":
            self.take()
            self.opt_semi()
            return ("break",)
        if tok.type == "KW" and tok.value == "continue":
            self.take()
            self.opt_semi()
            return ("continue",)
        e = self.expr()
        self.opt_semi()
        return ("expr", e)

    def if_stmt(self):
        self.take()  # if
        cond = self.expr()
        then = self.block()
        other = None
        if self.at("else"):
            self.take()
            if self.at("if"):
                other = [self.if_stmt()]
            else:
                other = self.block()
        return ("if", cond, then, other)

    def skip_type_annotation(self):
        if self.at(":"):
            self.take()
            # 类型可能是 int / string / []int
            if self.at("["):
                self.take()
                self.expect("]")
            if self.peek().type in ("KW", "IDENT"):
                self.take()
            if self.at("<"):
                depth = 0
                while True:
                    if self.at(">="):
                        depth -= 1
                        self.t[self.p] = Tok("OP", "=", self.peek().line)
                        if depth <= 0:
                            break
                        continue
                    if self.at("<"):
                        depth += 1
                    elif self.at(">>"):
                        depth -= 2
                    elif self.at(">"):
                        depth -= 1
                    self.take()
                    if depth <= 0 or self.peek().type == "EOF":
                        break

    def expect_ident(self):
        tok = self.peek()
        if tok.type not in ("IDENT", "KW"):
            raise SyntaxError(f"expected identifier but got {tok!r}")
        self.take()
        return tok.value

    def opt_semi(self):
        if self.at(";"):
            self.take()

    # ---------- expressions ----------
    def expr(self):
        return self.assignment()

    def assignment(self):
        left = self.or_expr()
        if self.at("="):
            self.take()
            right = self.assignment()
            return ("assign", left, right)
        return left

    def or_expr(self):
        left = self.and_expr()
        while self.at("||") or self.at("or"):
            self.take()
            left = ("bin", "||", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.eq_expr()
        while self.at("&&") or self.at("and"):
            self.take()
            left = ("bin", "&&", left, self.eq_expr())
        return left

    def eq_expr(self):
        left = self.cmp_expr()
        while self.at("==") or self.at("!="):
            op = self.take().value
            left = ("bin", op, left, self.cmp_expr())
        return left

    def cmp_expr(self):
        left = self.bitor()
        while self.at("<") or self.at("<=") or self.at(">") or self.at(">="):
            op = self.take().value
            left = ("bin", op, left, self.bitor())
        return left

    def bitor(self):
        left = self.bitxor()
        while self.at("|"):
            self.take()
            left = ("bin", "|", left, self.bitxor())
        return left

    def bitxor(self):
        left = self.bitand()
        while self.at("^"):
            self.take()
            left = ("bin", "^", left, self.bitand())
        return left

    def bitand(self):
        left = self.shift()
        while self.at("&"):
            self.take()
            left = ("bin", "&", left, self.shift())
        return left

    def shift(self):
        left = self.term()
        while self.at("<<") or self.at(">>"):
            op = self.take().value
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.factor()
        while self.at("+") or self.at("-"):
            op = self.take().value
            left = ("bin", op, left, self.factor())
        return left

    def factor(self):
        left = self.unary()
        while self.at("*") or self.at("/") or self.at("%"):
            op = self.take().value
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at("!") or self.at("not") or self.at("-") or self.at("~"):
            op = self.take().value
            return ("un", "!" if op in ("!", "not") else op, self.unary())
        return self.postfix()

    def postfix(self):
        e = self.primary()
        while True:
            if self.at("("):
                self.take()
                args = []
                while not self.at(")"):
                    args.append(self.expr())
                    if self.at(","):
                        self.take()
                self.expect(")")
                e = ("call", e, args)
            elif self.at("["):
                self.take()
                idx = self.expr()
                self.expect("]")
                e = ("index", e, idx)
            elif self.at("."):
                self.take()
                name = self.expect_ident()
                if self.at("("):
                    self.take()
                    args = []
                    while not self.at(")"):
                        args.append(self.expr())
                        if self.at(","):
                            self.take()
                    self.expect(")")
                    e = ("mcall", e, name, args)
                else:
                    e = ("member", e, name)
            else:
                break
        return e

    def primary(self):
        tok = self.peek()
        if tok.type == "INT":
            self.take()
            return ("lit", int(tok.value))
        if tok.type == "FLOAT":
            self.take()
            return ("lit", float(tok.value))
        if tok.type == "STR":
            self.take()
            return ("lit", tok.value)
        if tok.type == "KW" and tok.value == "true":
            self.take()
            return ("lit", True)
        if tok.type == "KW" and tok.value == "false":
            self.take()
            return ("lit", False)
        if tok.type in ("IDENT", "KW"):
            self.take()
            return ("id", tok.value)
        if self.at("("):
            self.take()
            e = self.expr()
            self.expect(")")
            return e
        if self.at("["):
            self.take()
            items = []
            while not self.at("]"):
                items.append(self.expr())
                if self.at(","):
                    self.take()
            self.expect("]")
            return ("list", items)
        raise SyntaxError(f"unexpected token {tok!r}")


class Ret(Exception):
    def __init__(self, v=None):
        self.v = v


class Brk(Exception):
    pass


class Cont(Exception):
    pass


class Env:
    def __init__(self, parent=None):
        self.vars = {}
        self.mutable = {}
        self.parent = parent

    def get(self, name):
        e = self
        while e:
            if name in e.vars:
                return e.vars[name]
            e = e.parent
        raise RuntimeError(f"undefined variable: {name}")

    def set(self, name, value):
        e = self
        while e:
            if name in e.vars:
                if not e.mutable.get(name, True):
                    raise RuntimeError(f"cannot assign to immutable variable: {name}")
                e.vars[name] = value
                return
            e = e.parent
        raise RuntimeError(f"undefined variable: {name}")

    def define(self, name, value, mutable=True):
        self.vars[name] = value
        self.mutable[name] = mutable


def truthy(v):
    return bool(v)


def add(a, b):
    if isinstance(a, str) and isinstance(b, str):
        return a + b
    if isinstance(a, str) or isinstance(b, str):
        return tostr(a) + tostr(b)
    return a + b


def int_div(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return a / b
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q


def int_mod(a, b):
    if isinstance(a, float) or isinstance(b, float):
        return a % b
    return a - int_div(a, b) * b


def tostr(v):
    if v is True:
        return "true"
    if v is False:
        return "false"
    if v is None:
        return "null"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def count(v):
    if isinstance(v, (str, list)):
        return len(v)
    raise RuntimeError(f"len() needs string/array, got {type(v).__name__}")


class Interp:
    def __init__(self, program):
        self.globals = Env()
        self.globals.define("print", ("builtin", "print"))
        self.globals.define("len", ("builtin", "len"))
        self.globals.define("str", ("builtin", "str"))
        self.globals.define("argv", ("builtin", "argv"))
        self.globals.define("read_file", ("builtin", "read_file"))
        self.globals.define("file_exists", ("builtin", "file_exists"))
        self.globals.define("write_bytes", ("builtin", "write_bytes"))
        self.globals.define("fdiv", ("builtin", "fdiv"))
        self.globals.define("is_str", ("builtin", "is_str"))
        self.globals.define("is_list", ("builtin", "is_list"))
        self.globals.define("__exit", ("builtin", "__exit"))
        self.program = program

    def run(self):
        self.exec_block(self.program[1], self.globals)
        if "main" in self.globals.vars:
            self.call(self.globals.vars["main"], [])

    def exec_block(self, body, env):
        for s in body:
            self.exec_stmt(s, env)

    def exec_stmt(self, s, env):
        k = s[0]
        if k == "block":
            self.exec_block(s[1], env)
        elif k == "val":
            env.define(s[1], self.eval(s[2], env), s[3] if len(s) > 3 else True)
        elif k == "fn":
            env.define(s[1], ("fn", s[2], s[3]))
        elif k == "expr":
            self.eval(s[1], env)
        elif k == "if":
            if truthy(self.eval(s[1], env)):
                self.exec_block(s[2], Env(env))
            elif s[3] is not None:
                self.exec_block(s[3], Env(env))
        elif k == "while":
            guard = 0
            while truthy(self.eval(s[1], env)):
                guard += 1
                if guard > 5_000_000:
                    raise RuntimeError("infinite loop guard hit")
                try:
                    self.exec_block(s[2], Env(env))
                except Brk:
                    break
                except Cont:
                    continue
        elif k == "for":
            a = self.eval(s[2], env)
            b = self.eval(s[3], env)
            for i in range(int(a), int(b)):
                loopenv = Env(env)
                loopenv.define(s[1], i)
                try:
                    self.exec_block(s[4], loopenv)
                except Brk:
                    break
                except Cont:
                    continue
        elif k == "return":
            raise Ret(self.eval(s[1], env) if s[1] is not None else None)
        elif k == "break":
            raise Brk()
        elif k == "continue":
            raise Cont()

    def call(self, fn, args):
        if isinstance(fn, tuple) and fn[0] == "builtin":
            return self.builtin(fn[1], args)
        if isinstance(fn, tuple) and fn[0] == "fn":
            params, body = fn[1], fn[2]
            if len(params) != len(args):
                raise RuntimeError(f"expected {len(params)} args, got {len(args)}")
            fenv = Env(self.globals)
            for p, a in zip(params, args):
                fenv.define(p, a)
            try:
                self.exec_block(body, fenv)
            except Ret as r:
                return r.v
            return None
        raise RuntimeError("value is not callable")

    def builtin(self, name, args):
        if name == "__exit":
            raise SystemExit(int(args[0]) if args else 1)
        if name == "print":
            print(" ".join(tostr(a) for a in args))
            return None
        if name == "len":
            return count(args[0])
        if name == "str":
            return tostr(args[0])
        if name == "argv":
            return sys.argv[2:]
        if name == "read_file":
            with open(args[0], "r", encoding="utf-8-sig") as f:
                return f.read()
        if name == "file_exists":
            return 1 if os.path.exists(args[0]) else 0
        if name == "write_bytes":
            with open(args[0], "wb") as f:
                f.write(bytes(int(a) & 0xFF for a in args[1]))
            return None
        if name == "fdiv":
            return args[0] / args[1]
        if name == "is_str":
            return isinstance(args[0], str)
        if name == "is_list":
            return isinstance(args[0], list)
        raise RuntimeError(f"unknown builtin {name}")

    def eval(self, e, env):
        k = e[0]
        if k == "lit":
            return e[1]
        if k == "id":
            return env.get(e[1])
        if k == "list":
            return [self.eval(x, env) for x in e[1]]
        if k == "un":
            v = self.eval(e[2], env)
            if e[1] == "!":
                return not truthy(v)
            if e[1] == "~":
                return ~v
            return -v
        if k == "bin":
            op = e[1]
            if op == "&&":
                return truthy(self.eval(e[2], env)) and truthy(self.eval(e[3], env))
            if op == "||":
                return truthy(self.eval(e[2], env)) or truthy(self.eval(e[3], env))
            a = self.eval(e[2], env)
            b = self.eval(e[3], env)
            if op == "+":
                return add(a, b)
            if op == "-":
                return a - b
            if op == "*":
                return a * b
            if op == "/":
                return int_div(a, b)
            if op == "%":
                return int_mod(a, b)
            if op == "==":
                return a == b
            if op == "!=":
                return a != b
            if op == "<":
                return a < b
            if op == "<=":
                return a <= b
            if op == ">":
                return a > b
            if op == ">=":
                return a >= b
            if op == "&":
                return a & b
            if op == "|":
                return a | b
            if op == "^":
                return a ^ b
            if op == "<<":
                return a << b
            if op == ">>":
                return a >> b
        if k == "call":
            fn = self.eval(e[1], env)
            args = [self.eval(x, env) for x in e[2]]
            return self.call(fn, args)
        if k == "mcall":
            obj = self.eval(e[1], env)
            name = e[2]
            args = [self.eval(x, env) for x in e[3]]
            if name == "push" and isinstance(obj, list):
                obj.append(args[0])
                return None
            if name == "len":
                return count(obj)
            raise RuntimeError(f"unknown method .{name}")
        if k == "index":
            obj = self.eval(e[1], env)
            idx = self.eval(e[2], env)
            return obj[idx]
        if k == "assign":
            target = e[1]
            value = self.eval(e[2], env)
            if target[0] == "id":
                env.set(target[1], value)
                return value
            if target[0] == "index":
                obj = self.eval(target[1], env)
                idx = self.eval(target[2], env)
                obj[idx] = value
                return value
            raise RuntimeError("invalid assignment target")
        raise RuntimeError(f"cannot evaluate {k}")


def main():
    sys.setrecursionlimit(max(20000, sys.getrecursionlimit()))
    if len(sys.argv) < 2:
        print("usage: python lumono_interp.py <file.lum>")
        return 1
    with open(sys.argv[1], "r", encoding="utf-8-sig") as f:
        src = f.read()
    try:
        toks = tokenize(src)
        prog = Parser(toks).parse()
        Interp(prog).run()
    except SystemExit:
        raise
    except SyntaxError as e:
        print(f"compile error: {e}")
        return 1
    except RuntimeError as e:
        print(f"runtime error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
