# pr_frontend.py — PR v0.2 -> sound-v0.3 (спека v0.2, правка 2026-12-15)
# Резерв разделён на две категории:
#   RESERVED      — только синтаксические ключевые слова (жёстко зарезервированы);
#   BUILTIN_ARITY — перекрываемые встроенные sub/pred: вызов идёт в пользовательскую
#                   функцию, если она объявлена, иначе в встроенную развёртку.
import re

class PRError(Exception): pass

_TOK = re.compile(r"(?P<ws>\s+)|(?P<com>\#[^\n]*)|(?P<sep>;)|(?P<int>\d+)"
                  r"|(?P<name>[a-z_][a-z0-9_]*)|(?P<sym>[(){}=,+])")
RESERVED = ("fn", "let", "ifz", "else", "return")
BUILTIN_ARITY = {"sub": 2, "pred": 1}

def lex(src):
    toks, pos = [], 0
    while pos < len(src):
        m = _TOK.match(src, pos)
        if not m: raise PRError(f"лексер: неожидаемый символ {src[pos]!r} @ {pos}")
        pos = m.end()
        if m.lastgroup not in ("ws", "com", "sep"): toks.append((m.lastgroup, m.group()))
    toks.append(("eof", ""))
    return toks

class Parser:
    def __init__(self, toks): self.t, self.i = toks, 0
    def peek(self): return self.t[self.i]
    def adv(self): tok = self.t[self.i]; self.i += 1; return tok
    def at(self, s):
        k, v = self.peek(); return (k == "sym" or k == "name") and v == s
    def eat(self, s):
        if self.at(s): self.adv(); return True
        return False
    def expect(self, s):
        if not self.eat(s): raise PRError(f"ожидался '{s}', получено '{self.peek()[1]}'")
    def name(self):
        k, v = self.adv()
        if k != "name": raise PRError(f"ожидалось имя, получено '{v}'")
        if v in RESERVED: raise PRError(f"'{v}' — зарезервировано")
        return v

    def program(self):
        fns = []
        while self.peek()[0] != "eof": fns.append(self.fn())
        if not fns: raise PRError("пустая программа")
        return fns
    def fn(self):
        self.expect("fn"); nm = self.name(); self.expect("(")
        ps = []
        if not self.at(")"):
            ps.append(self.name())
            while self.eat(","): ps.append(self.name())
        self.expect(")")
        return ("fn", nm, ps, self.block())
    def block(self):
        self.expect("{"); out = []
        while not self.at("}"): out.append(self.stmt())
        self.expect("}")
        return out
    def stmt(self):
        if self.at("let"):
            self.adv(); nm = self.name(); self.expect("=")
            return ("let", nm, self.expr())
        if self.at("ifz"):
            self.adv(); e = self.expr(); th = self.block()
            el = None
            if self.at("else"): self.adv(); el = self.block()
            return ("ifz", e, th, el)
        if self.at("return"):
            self.adv(); return ("return", self.expr())
        raise PRError(f"неизвестный оператор: '{self.peek()[1]}'")
    def expr(self):
        n = self.term()
        while self.at("+"): self.adv(); n = ("add", n, self.term())
        return n
    def term(self):
        k, v = self.peek()
        if k == "int": self.adv(); return ("num", int(v))
        if k == "sym" and v == "(":
            self.adv(); e = self.expr(); self.expect(")"); return e
        if k == "name":
            if v in RESERVED: raise PRError(f"'{v}' — зарезервировано")
            self.adv()
            if self.at("("):          # имя со скобкой — вызов; встроенность решает компилятор
                self.adv(); args = []
                if not self.at(")"):
                    args.append(self.expr())
                    while self.eat(","): args.append(self.expr())
                self.expect(")")
                return ("call", v, args)
            return ("var", v)
        raise PRError(f"неожиданный токен '{v}' в выражении")

class Compiler:
    def __init__(self, fns):
        self.fns = fns
        self.sigs = {}
        for _, nm, ps, _ in fns:
            if nm in self.sigs: raise PRError(f"дубликат функции '{nm}'")
            self.sigs[nm] = len(ps)
        if "main" not in self.sigs: raise PRError("программа должна содержать main")
        self.K = max(1, max(self.sigs.values()))
        self.pending = []; self._lid = 0

    def compile(self):
        for _, nm, ps, body in self.fns: self.compile_fn(nm, ps, body)
        self.code, self.funcs = self.flatten()
        self.check_cfg()
        return self.program()

    # --- статический анализ ---
    def guar(self, blk):  # блок гарантированно завершается return?
        if not blk: return False
        st = blk[-1]
        if st[0] == "return": return True
        if st[0] == "ifz":
            return st[3] is not None and self.guar(st[2]) and self.guar(st[3])
        return False

    def scan_need(self, body):  # нужен ли слот one (встроенный pred или трюк-инверсия)
        self.f_pred = self.f_inv = False
        def wexpr(e):
            if e[0] == "call":
                if e[1] == "pred" and "pred" not in self.sigs: self.f_pred = True
                for a in e[2]: wexpr(a)
            elif e[0] == "add":
                wexpr(e[1]); wexpr(e[2])
        def wstmts(sts):
            for st in sts:
                if st[0] == "let": wexpr(st[2])
                elif st[0] == "ifz":
                    wexpr(st[1]); wstmts(st[2])
                    if st[3] is not None:
                        wstmts(st[3])
                        if not self.guar(st[3]): self.f_inv = True
                    else:
                        self.f_inv = True   # ifz без else тоже идёт через инверсию
                else: wexpr(st[1])          # return: условие one может жить и тут
        wstmts(body)
        return self.f_pred or self.f_inv

    # --- кодоген ---
    def newlabel(self): self._lid += 1; return self._lid
    def emit(self, tup): self.items.append(("ins", tup))
    def place(self, L): self.items.append(("label", L))
    def tpush(self):
        j = self.top; self.top += 1
        if self.top > self.maxd: self.maxd = self.top
        return j
    def tpop(self, k=1): self.top -= k
    def slot_of(self, nm):
        if nm in self.params: return self.K + self.spill[self.params.index(nm)]
        if nm in self.varslot: return self.K + self.varslot[nm]
        raise PRError(f"неизвестная переменная '{nm}'")

    def compile_fn(self, nm, ps, body):
        self.params = ps; self.items = []
        n = len(ps)
        self.spill = list(range(n))          # разлив параметров: t0..t_{n-1}
        top = n
        self.one = None
        if self.scan_need(body): self.one = top; top += 1
        self.varslot = {}
        def lets(sts):                        # let-слоты: одно имя — одна сущность
            nonlocal top
            for st in sts:
                if st[0] == "let":
                    v = st[1]
                    if v in ps: raise PRError(f"'{v}': let затеняет параметр")
                    if v in self.varslot: raise PRError(f"повторное let '{v}'")
                    self.varslot[v] = top; top += 1
                elif st[0] == "ifz":
                    lets(st[2])
                    if st[3] is not None: lets(st[3])
        lets(body)
        self.top = self.maxd = top
        for i in range(n): self.emit(("COPY", self.K + self.spill[i], i))
        if self.one is not None: self.emit(("SET", self.K + self.one, 1))
        self.gen_block(body)
        self.pending.append((nm, n, self.items, self.maxd,
                             {"spill": self.spill, "vars": dict(self.varslot), "one": self.one}))

    def gen_block(self, sts):
        for idx, st in enumerate(sts):
            if st[0] == "let":
                self.gen_expr(st[2], self.K + self.varslot[st[1]])
            elif st[0] == "ifz":
                self.gen_ifz(st)
            else:  # return
                self.gen_expr(st[1], 0)
                self.emit(("RET",))
                if idx != len(sts) - 1:
                    raise PRError("мёртвый код: операторы после return")

    def gen_ifz(self, st):
        _, e, th, el = st
        t = self.tpush()
        self.gen_expr(e, self.K + t)          # строгое вычисление условия
        if el is not None and self.guar(el):
            # else заканчивается return: fast-path
            L_A = self.newlabel()
            self.emit(("JZ", self.K + t, L_A))    # e == 0 -> then
            self.tpop(1)
            self.gen_block(el)
            self.place(L_A); self.gen_block(th)
        elif el is None:
            # ifz без else: инверсия w = one - e; JZ w -> за then (e != 0 -> пропустить then)
            w = self.tpush()
            self.emit(("COPY", self.K + w, self.K + self.one))
            self.emit(("SUB", self.K + w, self.K + t))
            L_end = self.newlabel()
            self.emit(("JZ", self.K + w, L_end))
            self.tpop(2)
            self.gen_block(th); self.place(L_end)
        else:
            # else проваливается: двухсторожечная инверсия
            #   w = one - e;  JZ w -> L_else (e != 0 -> else);
            #   then;  g = one - w = e;  JZ g -> L_end (e == 0 -> пропустить else)
            w = self.tpush()
            self.emit(("COPY", self.K + w, self.K + self.one))
            self.emit(("SUB", self.K + w, self.K + t))
            L_else = self.newlabel()
            self.emit(("JZ", self.K + w, L_else))
            self.tpop(1)                          # освобождаем t; w живёт до конца then
            self.gen_block(th)
            g = self.tpush()
            self.emit(("COPY", self.K + g, self.K + self.one))
            self.emit(("SUB", self.K + g, self.K + w))
            L_end = self.newlabel()
            self.emit(("JZ", self.K + g, L_end))
            self.tpop(2)
            self.place(L_else); self.gen_block(el); self.place(L_end)

    def gen_expr(self, e, dst):
        tag = e[0]
        if tag == "num": self.emit(("SET", dst, e[1]))
        elif tag == "var":
            s = self.slot_of(e[1])
            if dst != s: self.emit(("COPY", dst, s))
        elif tag == "add":
            t1 = self.tpush(); self.gen_expr(e[1], self.K + t1)
            t2 = self.tpush(); self.gen_expr(e[2], self.K + t2)
            if dst != self.K + t1: self.emit(("COPY", dst, self.K + t1))
            self.emit(("ADD", dst, self.K + t2))
            self.tpop(2)
        else:  # call: пользовательская функция или перекрываемая встроенная
            self.gen_call(e[1], e[2], dst)

    def gen_call(self, fname, args, dst):
        if fname in self.sigs:                    # пользовательская функция перекрывает встроенную
            want = self.sigs[fname]
            if len(args) != want:
                raise PRError(f"арность '{fname}': ожидалось {want}, получено {len(args)}")
            ta = []
            for a in args:
                j = self.tpush(); self.gen_expr(a, self.K + j); ta.append(j)
            for i, j in enumerate(ta): self.emit(("COPY", i, self.K + j))  # шафл в s0..s_{n-1}
            self.emit(("CALL", fname, len(args)))
            if dst != 0: self.emit(("COPY", dst, 0))                       # ответ в s0
            self.tpop(len(ta))
        elif fname == "sub" and len(args) == 2:   # встроенная развёртка
            t1 = self.tpush(); self.gen_expr(args[0], self.K + t1)
            t2 = self.tpush(); self.gen_expr(args[1], self.K + t2)
            if dst != self.K + t1: self.emit(("COPY", dst, self.K + t1))
            self.emit(("SUB", dst, self.K + t2))
            self.tpop(2)
        elif fname == "pred" and len(args) == 1:  # встроенная развёртка
            t1 = self.tpush(); self.gen_expr(args[0], self.K + t1)
            if dst != self.K + t1: self.emit(("COPY", dst, self.K + t1))
            if self.one is None: raise PRError("внутренняя ошибка: one не аллокирован")
            self.emit(("SUB", dst, self.K + self.one))
            self.tpop(1)
        else:
            raise PRError(f"неизвестная функция '{fname}'")

    # --- пипхол, флэттен, CFG ---
    def peephole(self, items):
        while True:
            changed = False
            out = [it for it in items
                   if not (it[0] == "ins" and it[1][0] == "COPY"
                           and it[1][1] == it[1][2])]
            if len(out) != len(items): changed = True
            items = out
            out = []; i = 0
            while i < len(items):
                it = items[i]
                if (it[0] == "ins" and it[1][0] == "JZ" and i + 1 < len(items)
                        and items[i+1][0] == "label" and items[i+1][1] == it[1][2]):
                    changed = True; i += 1; continue
                out.append(it); i += 1
            items = out
            if not changed: return items

    def dict_of(self, tup, lab):
        op = tup[0]
        if op == "SET": return {"op": "SET", "a": tup[1], "m": tup[2]}
        if op in ("COPY", "ADD", "SUB"): return {"op": op, "a": tup[1], "b": tup[2]}
        if op == "JZ": return {"op": "JZ", "a": tup[1], "to": lab[tup[2]]}
        if op == "CALL": return {"op": "CALL", "f": tup[1], "n": tup[2]}
        if op == "RET": return {"op": "RET"}
        raise PRError(f"внутренняя ошибка: неизвестный опкод '{op}'")

    def flatten(self):
        code, funcs = [], []
        for nm, n, items, D, meta in self.pending:
            items = self.peephole(items)
            entry = len(code)
            lab, pend, pos = {}, [], entry
            for it in items:
                if it[0] == "label": pend.append(it[1])
                else:
                    for L in pend: lab[L] = pos
                    pend = []; pos += 1
            for L in pend: lab[L] = pos           # хвостовые метки -> точка fall-off
            for it in items:
                if it[0] == "ins": code.append(self.dict_of(it[1], lab))
            funcs.append({"name": nm, "arity": n, "entry": entry, "end": len(code),
                          "D": D, **meta})
        return code, funcs

    def check_cfg(self):
        for f in self.funcs:
            s, e, nm = f["entry"], f["end"], f["name"]
            seen, stack = set(), [s]
            while stack:
                pc = stack.pop()
                if pc in seen: continue
                seen.add(pc)
                if pc >= e: raise PRError(f"путь без возврата в '{nm}' (pc {pc})")
                ins = self.code[pc]; op = ins["op"]
                if op == "RET": continue
                if op == "JZ":
                    to = ins["to"]
                    if not (s <= to <= e): raise PRError(f"JZ вне функции в '{nm}'")
                    stack += [pc + 1, to]
                else: stack.append(pc + 1)
            for pc in range(s, e):
                if pc not in seen:
                    raise PRError(f"мёртвый код: недостижимая инструкция pc={pc} в '{nm}'")

    def program(self):
        return {"format": "sound-v0.3", "K": self.K, "main": "main",
                "HALT_MARK": len(self.code), "functions": self.funcs, "code": self.code}

def compile_program(src):
    return Compiler(Parser(lex(src)).program()).compile()
