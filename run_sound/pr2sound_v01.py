#!/usr/bin/env python3
# pr2sound_v01.py v0.1.0 — компилятор нового формата PR (правила с образцами)
# в программу звуковой машины (fmt sound-v0.3, совместимо с run_sound.py v0.4.0).
#
# Новый формат PR:
#   имя(шаблон, ..., шаблон) = выражение.
#   main = выражение.
# Шаблон — число (литеральная проверка) или имя (слот). Число в заголовке
# слот не создаёт — это проверка; правило срабатывает, если все литеральные
# позиции совпали. Правила одной функции (одинаковая арность) образуют
# группу; просмотр сверху вниз, побеждает первое совпавшее. Правило без
# литеральных позиций (catch-all) обязано быть последним в группе.
#
# Ветвь f(...) & — параллельная: компилируется в SPAWN [f,n] + AWAIT
# (peek-семантика run_sound.py: SPAWN снимает n аргументов и кладёт tid
# на стек родителя; AWAIT ждёт tid с вершины). Дисциплина spawn соблю-
# дается по построению: & всегда непосредственно ожидается.
#
# Кодировка инструкций: [op, arg]; arg=None, где не нужен.
#   PUSH n            — положить константу
#   LOAD i / STORE i  — слот текущего фрейма
#   ADD / SUB / MUL   — b=pop(); a=pop(); V=a op b; push(V)
#   CALL [fn, n]      — снять n аргументов, новый фрейм
#   SPAWN [fn, n]     — снять n аргументов, новая задача, tid на стек
#   AWAIT             — peek: ждать tid с вершины стека
#   RET               — вернуть значение со стека
#   JZ idx / JMP idx  — переходы по абсолютному индексу
#   HALT              — завершение главной задачи
#   FAIL_<имя>        — барьер: ни одно правило группы не совпало
# Раскладка кода: main, затем fns в порядке следования групп (как в
# fib.sound.json); JZ/JMP компилятор переводит в числовые индексы.
#
# Вход: .pr-программа нового формата. Выход: .sound.json:
#   {"fmt": "sound-v0.3", "src_sha256": ..., "entry": "main",
#    "fns": {имя: {"params": [...], "slots": [...], "code": [...]}},
#    "main": {"code": [...]}}

import sys, json, hashlib

def normalize(text):
    lines = [ln.rstrip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln.strip())

def sha256_of(text):
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()

SYMS = ("=", "(", ")", ",", "+", "-", "*", ".", "&")
OPMAP = {"+": "ADD", "-": "SUB", "*": "MUL"}

class PRCompileError(Exception):
    pass

# ---------- разбор ----------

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

# ---------- кодогенерация ----------

def varmap(rule):
    m = {}
    for i, p in enumerate(rule["pats"]):
        if p[0] == "name":
            if p[1] in m:
                raise PRCompileError(f"переменная '{p[1]}' дважды в заголовке правила {rule['name']}")
            m[p[1]] = i
    return m

def emit_expr(out, ast, env, fn_arity):
    k = ast[0]
    if k == "num":
        out.append(["PUSH", ast[1]])
    elif k == "var":
        if ast[1] not in env:
            raise PRCompileError(f"переменная '{ast[1]}' не входит в заголовок правила")
        out.append(["LOAD", env[ast[1]]])
    elif k == "bin":
        emit_expr(out, ast[2], env, fn_arity)
        emit_expr(out, ast[3], env, fn_arity)
        out.append([OPMAP[ast[1]], None])
    elif k == "call":
        name, args, spawn = ast[1], ast[2], ast[3]
        if name not in fn_arity:
            raise PRCompileError(f"неизвестная функция '{name}'")
        if fn_arity[name] != len(args):
            raise PRCompileError(f"'{name}' ожидает {fn_arity[name]} аргументов, а получает {len(args)}")
        for a in args:
            emit_expr(out, a, env, fn_arity)
        if spawn:
            out.append(["SPAWN", [name, len(args)]])
            out.append(["AWAIT", None])
        else:
            out.append(["CALL", [name, len(args)]])

def compile_group(name, arity, rules_list, fn_arity):
    last_idx = len(rules_list) - 1
    last = rules_list[last_idx]
    last_catch_all = all(p[0] == "name" for p in last["pats"])
    for i, r in enumerate(rules_list):
        if not any(p[0] == "num" for p in r["pats"]) and i != last_idx:
            raise PRCompileError(f"правило {name} (№{i+1}) без литеральных позиций должно быть последним в группе")
    out = []
    for i, r in enumerate(rules_list):
        for pos, p in enumerate(r["pats"]):
            if p[0] == "num":
                out.append(["LOAD", pos])
                out.append(["PUSH", p[1]])
                out.append(["SUB", None])
                out.append(["JZ", f"B_{name}_{i}"])
        if i == last_idx:
            if last_catch_all:
                emit_expr(out, last["expr"], varmap(last), fn_arity)
                out.append(["RET", None])
            else:
                out.append(["FAIL_" + name, None])
    for i in range(last_idx):
        out.append(["__LABEL", f"B_{name}_{i}"])
        emit_expr(out, rules_list[i]["expr"], varmap(rules_list[i]), fn_arity)
        out.append(["RET", None])
    if not last_catch_all:
        out.append(["__LABEL", f"B_{name}_{last_idx}"])
        emit_expr(out, last["expr"], varmap(last), fn_arity)
        out.append(["RET", None])
    return out

def compile_program(src):
    rules, main_expr = parse(src)
    groups = {}; order = []
    for r in rules:
        key = (r["name"], len(r["pats"]))
        if key not in groups:
            groups[key] = []; order.append(key)
        groups[key].append(r)
    fn_arity = {}
    for key in order:
        if fn_arity.get(key[0]) not in (None, key[1]):
            raise PRCompileError(f"функция '{key[0]}' задана с разными арностями: {fn_arity[key[0]]} и {key[1]}")
        fn_arity[key[0]] = key[1]
    main_code = []
    emit_expr(main_code, main_expr, {}, fn_arity)
    main_code.append(["HALT", None])
    fns_code = {}
    for key in order:
        name, arity = key
        if name == "main":
            raise PRCompileError("main задаётся без скобок: main = выражение.")
        fns_code[name] = compile_group(name, arity, groups[key], fn_arity)
    # раскладка: main, затем fns в порядке следования; числовые прыжки
    sections = [("main", main_code)] + list(fns_code.items())
    labels = {}; offset = 0; flat = []
    for name, ins_list in sections:
        start = offset; out = []
        for ins in ins_list:
            if ins[0] == "__LABEL":
                labels[ins[1]] = start + len(out)
            else:
                out.append([ins[0], ins[1]])
        flat.append((name, out))
        offset += len(out)
    for _, out in flat:
        for ins in out:
            if ins[0] in ("JZ", "JMP"):
                ins[1] = labels[ins[1]]
    fns_json = {}
    for name, out in flat:
        if name == "main":
            main_out = out
        else:
            arity = fn_arity[name]
            first = groups[(name, arity)][0]
            params = []
            for i, p in enumerate(first["pats"]):
                params.append(p[1] if p[0] == "name" else f"__p{i}")
            fns_json[name] = {"params": params, "slots": list(params), "code": out}
    return {"fmt": "sound-v0.3",
            "src_sha256": sha256_of(src),
            "entry": "main",
            "fns": fns_json,
            "main": {"code": main_out}}

def main():
    import argparse
    ap = argparse.ArgumentParser(description="компилятор нового формата PR -> sound-v0.3")
    ap.add_argument("input"); ap.add_argument("-o", "--out")
    args = ap.parse_args()
    with open(args.input, encoding="utf-8") as f:
        src = f.read()
    try:
        prog = compile_program(src)
    except PRCompileError as e:
        print(f"PR: {e}"); sys.exit(1)
    text = json.dumps(prog, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"скопилировано: {sum(len(f['code']) for f in prog['fns'].values()) + len(prog['main']['code'])} инструкций -> {args.out}")
    else:
        print(text)

if __name__ == "__main__":
    main()
