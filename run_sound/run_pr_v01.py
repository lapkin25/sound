#!/usr/bin/env python3
# run_pr_v01.py v0.1.0 — прямой интерпретатор нового формата PR («прямая дорога»)
#
# Формат тот же, что в pr2sound_v01.py:
#   имя(шаблон, ..., шаблон) = выражение.
#   main = выражение.
# Ветвь f(...) & исполняется синхронно (значение то же; параллелизм —
# свойство модели исполнения, а не результата), но учитывается отдельным
# счётчиком tasks. Счётчик steps — вычислительные операции (bin, вызовы).
#
# Данные: только натуральные числа; SUB при a < b даёт отрицательное —
# разыскивать это задача программиста (дисциплина базовых случаев).
#
# Вывод: value, steps, tasks, sha256 нормализованного текста
# (нормализация: построчный rstrip, пустые строки отбрасываются —
# та же конвенция, что в run_pr.py / pr2sound.py).

import sys, hashlib

def normalize(text):
    lines = [ln.rstrip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln.strip())

def sha256_of(text):
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()

SYMS = ("=", "(", ")", ",", "+", "-", "*", ".", "&")

class PRRuntimeError(Exception):
    pass
class PRCompileError(Exception):
    pass

def tokenize(s):
    toks = []; i = 0
    while i < len(s):
        c = s[i]
        if c.isspace():
            i += 1; continue
        if s.startswith("--", i):
            break
        if c.isdigit():
            j = i
            while j < len(s) and s[j].isdigit(): j += 1
            toks.append(("num", int(s[i:j]))); i = j; continue
        if c.isalpha() or c == "_":
            j = i
            while j < len(s) and (s[j].isalnum() or s[j] == "_"): j += 1
            toks.append(("name", s[i:j])); i = j; continue
        if c in SYMS:
            toks.append(("sym", c)); i += 1; continue
        raise PRCompileError(f"неожиданный символ {c!r} в строке {s!r}")
    toks.append(("end", None))
    return toks

class Parser:
    def __init__(self, toks):
        self.toks = toks; self.i = 0
    def peek(self):
        return self.toks[self.i]
    def next(self):
        t = self.toks[self.i]; self.i += 1; return t
    def expect(self, kind, val):
        t = self.next()
        if t != (kind, val):
            raise PRCompileError(f"ожидалось {val!r}, найдено {t!r}")
    def expr(self):
        node = self.term()
        while self.peek() in (("sym","+"), ("sym","-")):
            op = self.next()[1]
            node = ("bin", op, node, self.term())
        return node
    def term(self):
        node = self.atom()
        while self.peek() == ("sym","*"):
            self.next()
            node = ("bin", "*", node, self.atom())
        return node
    def atom(self):
        t = self.next()
        if t == ("sym","("):
            e = self.expr()
            self.expect("sym", ")")
            return e
        if t[0] == "num":
            return ("num", t[1])
        if t[0] == "name":
            if self.peek() == ("sym","("):
                self.next()
                args = []
                if self.peek() == ("sym",")"):
                    self.next()
                else:
                    while True:
                        args.append(self.expr())
                        sep = self.next()
                        if sep == ("sym",")"): break
                        if sep != ("sym",","):
                            raise PRCompileError(f"ожидался ',' или ')', найдено {sep!r}")
                spawn = False
                if self.peek() == ("sym","&"):
                    self.next(); spawn = True
                return ("call", t[1], args, spawn)
            return ("var", t[1])
        raise PRCompileError(f"неожиданный токен {t!r} в выражении")
    def expr_end(self):
        e = self.expr()
        self.expect("sym", ".")
        if self.peek() != ("end", None):
            raise PRCompileError(f"лишние токены после точки: {self.peek()!r}")
        return e

def parse(src):
    rules = []; main_expr = None
    for raw in str(src).splitlines():
        line = raw.strip()
        if not line or line.startswith("--"):
            continue
        toks = tokenize(line)
        if len(toks) == 1:
            continue
        p = Parser(toks)
        t = p.next()
        if t[0] != "name":
            raise PRCompileError(f"ожидалось имя правила, найдено {t!r}")
        name = t[1]
        pats = []
        if p.peek() == ("sym","("):
            p.next()
            if p.peek() == ("sym",")"):
                p.next()
            else:
                while True:
                    a = p.next()
                    if a[0] not in ("num", "name"):
                        raise PRCompileError(f"в заголовке '{name}' ожидалось имя или число, найдено {a!r}")
                    pats.append(a)
                    sep = p.next()
                    if sep == ("sym",")"): break
                    if sep != ("sym",","):
                        raise PRCompileError(f"в заголовке '{name}' ожидался ',' или ')', найдено {sep!r}")
        if p.peek() != ("sym","="):
            raise PRCompileError(f"ожидался '=' в правиле '{name}'")
        p.next()
        expr = p.expr_end()
        if name == "main":
            if pats:
                raise PRCompileError("main задаётся без скобок: main = выражение.")
            if main_expr is not None:
                raise PRCompileError("правило main задано дважды")
            main_expr = expr
        else:
            rules.append({"name": name, "pats": pats, "expr": expr})
    if main_expr is None:
        raise PRCompileError("нет правила main")
    return rules, main_expr

class Counter:
    def __init__(self):
        self.steps = 0; self.tasks = 0; self.awaits = 0

def interp(src):
    rules, main_expr = parse(src)
    groups = {}
    for r in rules:
        key = (r["name"], len(r["pats"]))
        groups.setdefault(key, []).append((r["pats"], r["expr"]))
    groups.setdefault(("main", 0), [])
    st = Counter()
    sys.setrecursionlimit(20000)

    def ev(ast, env):
        k = ast[0]
        if k == "num":
            return ast[1]
        if k == "var":
            if ast[1] not in env:
                raise PRRuntimeError(f"переменная '{ast[1]}' не связана")
            return env[ast[1]]
        if k == "bin":
            a = ev(ast[2], env); b = ev(ast[3], env)
            st.steps += 1
            op = ast[1]
            return a + b if op == "+" else (a - b if op == "-" else a * b)
        if k == "call":
            name, args_ast, spawn = ast[1], ast[2], ast[3]
            args = [ev(a, env) for a in args_ast]
            st.steps += 1
            if spawn:
                st.tasks += 1; st.awaits += 1
            lst = groups.get((name, len(args)))
            if lst is None:
                raise PRRuntimeError(f"неизвестная функция '{name}' с арностью {len(args)}")
            for pats, expr in lst:
                env2 = {}; ok = True
                for i, p in enumerate(pats):
                    if p[0] == "num":
                        if args[i] != p[1]:
                            ok = False; break
                    else:
                        env2[p[1]] = args[i]
                if ok:
                    return ev(expr, env2)
            raise PRRuntimeError(f"{name}: ни одно правило не совпало для {args}")
        raise PRRuntimeError(f"неизвестный узел {ast!r}")

    value = ev(main_expr, {})
    return {"value": value, "steps": st.steps, "tasks": st.tasks,
            "sha256": sha256_of(src)}

def main():
    import argparse
    ap = argparse.ArgumentParser(description="прямой интерпретатор нового формата PR")
    ap.add_argument("input")
    args = ap.parse_args()
    with open(args.input, encoding="utf-8") as f:
        src = f.read()
    try:
        res = interp(src)
    except (PRCompileError, PRRuntimeError) as e:
        print(f"PR: {e}"); sys.exit(1)
    print(f"value = {res['value']}")
    print(f"steps = {res['steps']}")
    print(f"tasks = {res['tasks']}")
    print(f"sha256 = {res['sha256']}")

if __name__ == "__main__":
    main()
