
import re

class CompileError(Exception):
    pass

TOK = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|[(){}=+,-]")
KW = ('fn', 'let', 'ifz', 'else', 'return')

def lex(s):
    out = []
    for m in TOK.finditer(s):
        t = m.group(0)
        if t.isdigit():
            out.append(('num', int(t)))
        elif t[0].isalpha() or t[0] == '_':
            out.append(('id', t))
        else:
            out.append((t, t))
    return out

class Parser:
    def __init__(self, toks):
        self.t = toks
        self.i = 0
    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else ('eof', '')
    def nxt(self):
        tok = self.peek()
        self.i += 1
        return tok
    def expect(self, kind, val=None):
        k, v = self.nxt()
        if k != kind or (val is not None and v != val):
            raise CompileError('ожидалось %r, получено %r' % (val or kind, v))
        return v
    def parse_program(self):
        fns = []
        while self.peek()[0] != 'eof':
            fns.append(self.parse_fn())
        return fns
    def parse_fn(self):
        self.expect('id', 'fn')
        name = self.expect('id')
        self.expect('(')
        params = []
        if self.peek()[0] != ')':
            params.append(self.expect('id'))
            while self.peek()[0] == ',':
                self.nxt()
                params.append(self.expect('id'))
        self.expect(')')
        body = self.parse_block()
        return (name, params, body)
    def parse_block(self):
        self.expect('{')
        stmts = []
        while self.peek() != ('}', '}'):
            stmts.append(self.parse_stmt())
        self.expect('}')
        return stmts
    def parse_stmt(self):
        k, v = self.peek()
        if k == 'id' and v == 'let':
            self.nxt()
            name = self.expect('id')
            self.expect('=')
            return ('let', name, self.parse_expr())
        if k == 'id' and v == 'ifz':
            self.nxt()
            e = self.parse_expr()
            th = self.parse_block()
            el = None
            if self.peek() == ('id', 'else'):
                self.nxt()
                el = self.parse_block()
            return ('ifz', e, th, el)
        if k == 'id' and v == 'return':
            self.nxt()
            return ('return', self.parse_expr())
        raise CompileError('неизвестный оператор: %r' % (v,))
    def parse_expr(self):
        e = self.parse_term()
        while self.peek()[0] in ('+', '-'):
            op = self.nxt()[0]
            e = ('bin', op, e, self.parse_term())
        return e
    def parse_term(self):
        k, v = self.nxt()
        if k == 'num':
            return ('num', v)
        if k == 'id':
            if self.peek()[0] == '(':
                self.nxt()
                args = []
                if self.peek()[0] != ')':
                    args.append(self.parse_expr())
                    while self.peek()[0] == ',':
                        self.nxt()
                        args.append(self.parse_expr())
                self.expect(')')
                return ('call', v, args)
            return ('var', v)
        raise CompileError('ожидался терм, получено %r' % (v,))


def compile_program(src):
    fns = Parser(lex(src)).parse_program()
    names = [f[0] for f in fns]
    if len(names) != len(set(names)):
        raise CompileError('дубликат функции')
    if 'main' not in names:
        raise CompileError('нет main')
    fmap = {f[0]: f for f in fns}
    arities = {f[0]: len(f[1]) for f in fns}
    K = max(arities.values())
    code = []
    fdescs = []
    for (name, params, body) in fns:
        g = FnGen(name, params, body, K, arities, fmap)
        g.run(code)
        fdescs.append({'name': name, 'arity': len(params), 'entry': g.entry,
                       'end': g.end, 'D': g.D, 'spill': len(params),
                       'vars': g.nlets, 'one': g.one_field})
    return {'format': 'sound-v0.3', 'K': K, 'main': 'main',
            'HALT_MARK': len(code), 'functions': fdescs, 'code': code}

class FnGen:
    def __init__(self, name, params, body, K, arities, fmap):
        self.name = name
        self.params = params
        self.body = body
        self.K = K
        self.arities = arities
        self.fmap = fmap
        self.nxt = len(params)
        self.nlets = 0
        self.out = None
        self.env = {}
    def fld(self, j):
        return 2 * self.K + 1 + j
    def new_temp(self):
        t = self.fld(self.nxt)
        self.nxt += 1
        return t
    def run(self, code):
        self.entry = len(code)
        self.out = self.out or []
        code.extend(self.out)
        self.one_j = self.nxt
        self.nxt += 1
        self.one_field = self.fld(self.one_j)
        code.append({'op': 'SET', 'a': self.one_field, 'm': 1})
        for i, p in enumerate(self.params):
            self.env[p] = self.fld(i)
        self.emit_block(code, self.body)
        if code[-1].get('op') != 'RET':
            raise CompileError('функция %s: нет финального return' % self.name)
        self.end = len(code)
        self.D = self.K + 1 + self.nxt
    def eval(self, code, e):
        if e[0] == 'num':
            t = self.new_temp()
            code.append({'op': 'SET', 'a': t, 'm': e[1]})
            return t
        if e[0] == 'var':
            src = self.env[e[1]]
            t = self.new_temp()
            code.append({'op': 'COPY', 'a': t, 'b': src})
            return t
        if e[0] == 'call':
            f = e[1]
            if f not in self.fmap:
                raise CompileError('нет функции %r' % f)
            if len(e[2]) != self.arities[f]:
                raise CompileError('арность %s: %d вместо %d' % (f, len(e[2]), self.arities[f]))
            tas = [self.eval(code, a) for a in e[2]]
            for i, ta in enumerate(tas):
                if ta != i:
                    code.append({'op': 'COPY', 'a': i, 'b': ta})
            code.append({'op': 'CALL', 'f': f, 'n': len(tas)})
            t = self.new_temp()
            code.append({'op': 'COPY', 'a': t, 'b': 0})
            return t
        if e[0] == 'bin':
            tl = self.eval(code, e[2])
            tr = self.eval(code, e[3])
            code.append({'op': 'ADD' if e[1] == '+' else 'SUB', 'a': tl, 'c': tr})
            return tl
        raise CompileError('неизвестное выражение %r' % (e,))

    def emit_block(self, code, stmts):
        terminated = False
        for s in stmts:
            if terminated:
                raise CompileError('%s: недостижимый оператор после return' % self.name)
            if s[0] == 'let':
                t = self.eval(code, s[2])
                self.env[s[1]] = t
                self.nlets += 1
                terminated = False
            elif s[0] == 'return':
                t = self.eval(code, s[1])
                if t != 0:
                    code.append({'op': 'COPY', 'a': 0, 'b': t})
                code.append({'op': 'RET', 'a': 0})
                terminated = True
            elif s[0] == 'ifz':
                terminated = self.emit_ifz(code, s)
            else:
                raise CompileError('неизвестный оператор %r' % (s[0],))
        return terminated

    def emit_ifz(self, code, s):
        e, th, el = s[1], s[2], s[3]
        t = self.eval(code, e)
        jz_idx = len(code)
        code.append({'op': 'JZ', 'a': t, 'to': 0})
        jz_end_idx = None
        el_term = False
        if el is not None:
            el_term = self.emit_block(code, el)
            if not el_term:
                jz_end_idx = len(code)
                code.append({'op': 'JZ', 'a': self.one_field, 'to': 0})
        else:
            if code and code[-1].get('op') == 'RET':
                el_term = False
        lzero = len(code)
        code[jz_idx]['to'] = lzero
        th_term = self.emit_block(code, th)
        if jz_end_idx is not None:
            code[jz_end_idx]['to'] = len(code)
        return el_term and th_term

def compile_ok(src):
    return compile_program(src)
