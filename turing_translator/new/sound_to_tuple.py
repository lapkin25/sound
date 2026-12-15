# sound_to_tuple.py — мост sound-v0.3 (dict) -> кортежная программа tm_translator.
# Маппинг полей: r < K -> 's{r}' r >= 2K+1 -> 'T{r-K}' (машинная staging-зона
# T0..T{K-1} мертва для мапленых темпов: staging CALL занимает temps[0..n],
# n <= K, а мапленые темпы начинаются с индекса K+1). Зона K..2K -> BridgeError.
# mid-RET: SET Tz,0 JZ Tz -> L_{fn}_ret перед финальным RET — метка L_{fn}_ret.
# CALL: аргументы в слотах s0..s{n-1}, dst None (результат придёт в s0).
# Порядок функций: Kahn, caller раньше callee цикл -> BridgeError
# недостижимые от main функции молча отбрасываются.

class BridgeError(Exception): pass


def topo_order(prog):
    fns = {f["name"]: f for f in prog["functions"]}
    seen = {"main"}
    stack = ["main"]
    while stack:
        nm = stack.pop()
        f = fns[nm]
        for pc in range(f["entry"], f["end"]):
            op = prog["code"][pc]
            if op["op"] == "CALL" and op["f"] not in seen:
                seen.add(op["f"])
                stack.append(op["f"])
    edges = {}          # caller -> set(callee)
    indeg = {nm: 0 for nm in seen}
    for nm in seen:
        f = fns[nm]
        for pc in range(f["entry"], f["end"]):
            op = prog["code"][pc]
            if op["op"] == "CALL" and op["f"] != nm and op["f"] in seen:
                edges.setdefault(nm, set()).add(op["f"])
    for nm, callees in edges.items():
        for c in callees:
            indeg[c] += 1
    order = [nm for nm in seen if indeg[nm] == 0]
    if "main" not in order:
        raise BridgeError("main достижим только по циклу")
    out, i = [], 0
    ready = list(order)
    while ready:
        nm = ready.pop()
        out.append(nm)
        for c in edges.get(nm, ()):
            indeg[c] -= 1
            if indeg[c] == 0:
                ready.append(c)
    if len(out) != len(seen):
        cyc = sorted(set(seen) - set(out))
        raise BridgeError(f"циклический вызов: {cyc}")
    # main первым (детерминизм: Kahn от главных корней уже даёт, но страховка)
    if out[0] != "main":
        out.remove("main")
        out.insert(0, "main")
    return out


def _map(r, K, nm):
    if r < K:
        return f"s{r}"
    if r >= 2 * K + 1:
        return f"T{r - K}"
    raise BridgeError(f"{nm}: поле {r} в мёртвой зоне [{K}, {2 * K}] (staging)")


def bridge(prog):
    K = prog["K"]
    fns = {f["name"]: f for f in prog["functions"]}
    order = topo_order(prog)
    out = {}
    for nm in order:
        f = fns[nm]
        s, e = f["entry"], f["end"]
        n_ops = e - s
        code = prog["code"]
        tgt = set()
        for off in range(n_ops):
            op = code[s + off]
            if op["op"] == "JZ":
                tgt.add(op["to"] - s)
            if op["op"] == "RET" and off != n_ops - 1:
                tgt.add(n_ops - 1)
        maxT = K
        for off in range(n_ops):
            op = code[s + off]
            for key in ("a", "b", "c"):
                r = op.get(key)
                if isinstance(r, int) and r >= 2 * K + 1:
                    maxT = max(maxT, r - K)
        Tz = max(maxT + 1, K + 1)

        def lab(off):
            return f"L_{nm}_ret" if off == n_ops - 1 else f"L_{nm}_{off}"

        body = []
        for off in range(n_ops):
            if off in tgt:
                body.append(("LABEL", lab(off)))
            op = code[s + off]
            o = op["op"]
            if o == "SET":
                body.append(("SET", _map(op["a"], K, nm), op["m"]))
            elif o == "COPY":
                body.append(("COPY", _map(op["a"], K, nm), _map(op["b"], K, nm)))
            elif o in ("ADD", "SUB"):
                body.append((o, _map(op["a"], K, nm),
                             _map(op["b"], K, nm), _map(op["c"], K, nm)))
            elif o == "JZ":
                body.append(("JZ", _map(op["a"], K, nm), lab(op["to"] - s)))
            elif o == "CALL":
                # dst='s0' обязателен: в TT.interp при RET результат пишется
                # вызывающему только при dst is not None; s0 — ровно v0.3.
                body.append(("CALL", op["f"],
                             [f"s{i}" for i in range(op["n"])], "s0"))
            elif o == "RET":
                if off != n_ops - 1:
                    body.append(("SET", f"T{Tz}", 0))
                    body.append(("JZ", f"T{Tz}", f"L_{nm}_ret"))
                else:
                    body.append(("RET", "s0"))
            else:
                raise BridgeError(f"{nm}: неизвестная опа {o!r}")
        out[nm] = body
    return out


def smoke():
    import pr_frontend as F, tm_translator as TT, pr_oracle as O
    src = """
fn mul(a, b) { ifz (b) { return 0 } else { return a + mul(a, pred(b)) } }
fn main(a, b) { return mul(a, b) }
"""
    prog = F.compile_program(src)
    mp = bridge(prog)
    for args in [(2, 3), (4, 3), (0, 5), (5, 0), (3, 3)]:
        got = TT.interp(mp, list(args))
        want = O.run_pr(src, list(args))
        assert got[1] == want and got[0][0] == want, (args, got, want)
    print("smoke mul ok")
    src2 = """
fn fib(n) {
  ifz (n) { return 0 }
  else { ifz (pred(n)) { return 1 } else { return fib(pred(n)) + fib(pred(pred(n))) } }
}
fn main(n) { return fib(n) }
"""
    prog2 = F.compile_program(src2)
    mp2 = bridge(prog2)
    for n in [0, 1, 2, 3, 4, 5, 6, 7]:
        got = TT.interp(mp2, [n])
        want = O.run_pr(src2, [n])
        assert got[1] == want, (n, got, want)
    print("smoke fib ok")
    # негатив 1: взаимная рекурсия
    src3 = """
fn a1(x) { return b1(x) }
fn b1(x) { return a1(x) }
fn main(x) { return a1(x) }
"""
    prog3 = F.compile_program(src3)
    try:
        bridge(prog3)
        raise AssertionError("цикл не пойман")
    except BridgeError:
        print("neg1 ok: цикл -> BridgeError")
    # негатив 2: staging-поле (инъекция r=K в SET)
    prog4 = F.compile_program("fn main(a) { return pred(a) }")
    prog4["code"][0]["a"] = prog["K"]  # зона K..2K
    try:
        bridge(prog4)
        raise AssertionError("staging не пойман")
    except BridgeError:
        print("neg2 ok: staging-поле -> BridgeError")
    # негатив 3: недостижимая функция молча отброшена
    src5 = """
fn dead(x) { return x }
fn main(a) { return pred(a) }
"""
    prog5 = F.compile_program(src5)
    mp5 = bridge(prog5)
    assert "dead" not in mp5 and set(mp5) == {"main"}
    print("neg3 ok: недостижимая отброшена")


if __name__ == "__main__":
    smoke()
