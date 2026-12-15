# pr_oracle.py — прямой интерпретатор PR v0.2 (оракул по AST).
# Семантика: унарные натуральные числа; sub насыщающий; pred(x) = max(0, x-1);
# add — сложение; ifz: e==0 -> then, e!=0 -> else (или пропуск).

class PREval(Exception): pass

def call_fn(name, args, fns):
    fn = fns[name]
    _, nm, ps, body = fn
    if len(args) != len(ps):
        raise PREval(f"арность '{name}'")
    env = dict(zip(ps, args))
    return _run_block(body, env, fns)

def _run_block(sts, env, fns):
    for st in sts:
        if st[0] == "let":
            env[st[1]] = _expr(st[2], env, fns)
        elif st[0] == "ifz":
            if _expr(st[1], env, fns) == 0:
                r = _run_block(st[2], env, fns)
                if r is not _NORET: return r
            elif st[3] is not None:
                r = _run_block(st[3], env, fns)
                if r is not _NORET: return r
        elif st[0] == "return":
            return _expr(st[1], env, fns)
    return _NORET

class _NoRet: pass
_NORET = _NoRet()

def _expr(e, env, fns):
    tag = e[0]
    if tag == "num": return e[1]
    if tag == "var":
        if e[1] not in env: raise PREval(f"неизвестная переменная '{e[1]}'")
        return env[e[1]]
    if tag == "add": return _expr(e[1], env, fns) + _expr(e[2], env, fns)
    if tag == "sub": return max(0, _expr(e[1], env, fns) - _expr(e[2], env, fns))
    if tag == "pred": return max(0, _expr(e[1], env, fns) - 1)
    if tag == "call": return call_fn(e[1], [_expr(a, env, fns) for a in e[2]], fns)
    raise PREval(f"неизвестный узел {tag!r}")

def run_pr(src, args):
    import pr_frontend as F
    fns = F.Parser(F.lex(src)).program()
    return call_fn("main", args, {fn[1]: fn for fn in fns})
