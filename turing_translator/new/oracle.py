
from fe_lite import Parser, lex

class Oracle:
    def __init__(self, fns):
        self.fmap = {f[0]: f for f in fns}
    def call(self, name, args):
        f = self.fmap[name]
        params, body = f[1], f[2]
        if len(args) != len(params):
            raise RuntimeError('арность %s' % name)
        env = dict(zip(params, args))
        return self.block(body, env)
    def block(self, stmts, env):
        for s in stmts:
            if s[0] == 'let':
                env[s[1]] = self.eval(s[2], env)
            elif s[0] == 'ifz':
                e, th, el = s[1], s[2], s[3]
                if self.eval(e, env) == 0:
                    return self.block(th, env)
                elif el is not None:
                    return self.block(el, env)
            elif s[0] == 'return':
                return self.eval(s[1], env)
        return None
    def eval(self, e, env):
        if e[0] == 'num':
            return e[1]
        if e[0] == 'var':
            return env[e[1]]
        if e[0] == 'call':
            return self.call(e[1], [self.eval(a, env) for a in e[2]])
        a, b = self.eval(e[2], env), self.eval(e[3], env)
        return a + b if e[1] == '+' else max(0, a - b)

def run_source(src, args):
    return Oracle(Parser(lex(src)).parse_program()).call('main', list(args))
