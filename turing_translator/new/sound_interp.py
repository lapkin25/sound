
# sound_interp.py — чекер и интерпретатор формата sound-v0.3.
# Формат (снят с pr_frontend.Compiler.program/dict_of):
#   {"format": "sound-v0.3", "K": int>=1, "main": "main",
#    "HALT_MARK": len(code), "functions": [...], "code": [...]}
# Опы (dict):
#   {"op":"SET","a":f,"m":n>=0}
#   {"op":"COPY","a":f,"b":f,"c":a}          c==a (тройная форма)
#   {"op":"ADD"/"SUB","a":f,"b":f,"c":f}     a = b + c / a = max(0, b - c)
#   {"op":"JZ","a":f,"to":abs_pc}            a==0 -> pc=to (внутри среза)
#   {"op":"CALL","f":name,"n":n}             аргументы уже в слотах 0..n-1
#   {"op":"RET"}                             значение = слот 0
# Поля: r < K -> слот r; K <= r <= 2K -> staging-зона (запрещена);
#       r >= 2K+1 -> темп r-2K-1 (индекс < D функции).

class SIError(Exception): pass

def _fok(r, K, D):
    if not isinstance(r, int) or isinstance(r, bool) or r < 0:
        return False
    if r < K:
        return True
    if r < 2 * K + 1:
        return False
    return r - 2 * K - 1 < D

def check(prog):
    if not isinstance(prog, dict) or prog.get("format") != "sound-v0.3":
        raise SIError("формат не sound-v0.3")
    code, K, fns = prog["code"], prog["K"], prog["functions"]
    if prog.get("HALT_MARK") != len(code):
        raise SIError("HALT_MARK != len(code)")
    if K < 1:
        raise SIError("K < 1")
    fnmap, prev_end = {}, 0
    for f in fns:
        for k in ("name", "arity", "entry", "end", "D"):
            if k not in f:
                raise SIError(f"функция без '{k}'")
        if f["entry"] != prev_end:
            raise SIError("срезы не встык")
        if f["end"] <= f["entry"]:
            raise SIError(f"пустой срез '{f['name']}'")
        if f["D"] < K + 1:
            raise SIError(f"{f['name']}: D < K+1")
        fnmap[f["name"]] = f
        prev_end = f["end"]
    if prev_end != len(code):
        raise SIError("конец последнего среза != len(code)")
    if "main" not in fnmap:
        raise SIError("нет main")
    # Позиция среза main в списке functions семантически пуста: точка входа
    # берётся из fnmap["main"]["entry"], а фронтенд кладёт срезы в порядке
    # объявления исходника (main может быть не первым).
    for f in fns:
        s, e, nm = f["entry"], f["end"], f["name"]
        # достижимость всех оп среза и терминальность путей на RET
        reached, stack = set(), [s]
        while stack:
            pc = stack.pop()
            if pc in reached:
                continue
            if pc >= e:
                raise SIError(f"{nm}: путь без возврата (pc {pc})")
            reached.add(pc)
            op = code[pc]["op"]
            if op == "RET":
                continue
            if op == "JZ":
                to = code[pc]["to"]
                if not (s <= to < e):
                    raise SIError(f"{nm}: JZ вне среза")
                stack += [pc + 1, to]
            else:
                stack.append(pc + 1)
        for pc in range(s, e):
            if pc not in reached:
                raise SIError(f"{nm}: недостижимая инструкция pc={pc}")
        for pc in range(s, e):
            ins, op = code[pc], code[pc]["op"]
            if op == "SET":
                if not _fok(ins["a"], K, f["D"]):
                    raise SIError(f"{nm}[{pc}]: SET поле {ins['a']}")
                m = ins["m"]
                if not isinstance(m, int) or isinstance(m, bool) or m < 0:
                    raise SIError(f"{nm}[{pc}]: SET m={m!r}")
            elif op == "COPY":
                if ins.get("c") != ins.get("a"):
                    raise SIError(f"{nm}[{pc}]: COPY c != a")
                for fld in (ins["a"], ins["b"]):
                    if not _fok(fld, K, f["D"]):
                        raise SIError(f"{nm}[{pc}]: COPY поле {fld}")
            elif op in ("ADD", "SUB"):
                for fld in (ins["a"], ins["b"], ins["c"]):
                    if not _fok(fld, K, f["D"]):
                        raise SIError(f"{nm}[{pc}]: {op} поле {fld}")
            elif op == "JZ":
                if not _fok(ins["a"], K, f["D"]):
                    raise SIError(f"{nm}[{pc}]: JZ поле {ins['a']}")
            elif op == "CALL":
                f2, n = ins["f"], ins["n"]
                if f2 not in fnmap:
                    raise SIError(f"{nm}[{pc}]: вызов неизвестной '{f2}'")
                if n != fnmap[f2]["arity"]:
                    raise SIError(f"{nm}[{pc}]: CALL n != арности '{f2}'")
                if n > K:
                    raise SIError(f"{nm}[{pc}]: CALL n > K")
            elif op == "RET":
                pass
            else:
                raise SIError(f"{nm}[{pc}]: неизвестная оп {op!r}")
    return fnmap

def run_v03(prog, args, max_steps=2_000_000):
    """Исполнение v0.3-программы. -> (слоты main, значение RET)."""
    fnmap = check(prog)
    code, K = prog["code"], prog["K"]
    frames = []
    def push(f, actual):
        slots = list(actual[:f["arity"]]) + [0] * max(0, f["K" ] if False else 0)
        slots = list(actual) + [0] * max(0, K - len(actual))
        if len(slots) > K:
            slots = slots[:K]
        frames.append({"f": f, "slots": slots, "temps": [0] * f["D"], "pc": f["entry"]})
    push(fnmap["main"], list(args))
    steps = 0
    while True:
        steps += 1
        if steps > max_steps:
            raise SIError("превышен лимит шагов")
        fr = frames[-1]
        f = fr["f"]
        if fr["pc"] >= f["end"]:
            raise SIError(f"{f['name']}: fall-off без RET")
        ins = code[fr["pc"]]; op = ins["op"]
        def get(r):
            return fr["slots"][r] if r < K else fr["temps"][r - 2 * K - 1]
        def put(r, v):
            if r < K: fr["slots"][r] = v
            else:     fr["temps"][r - 2 * K - 1] = v
        if op == "SET":
            put(ins["a"], ins["m"]); fr["pc"] += 1
        elif op == "COPY":
            put(ins["a"], get(ins["b"])); fr["pc"] += 1
        elif op == "ADD":
            put(ins["a"], get(ins["b"]) + get(ins["c"])); fr["pc"] += 1
        elif op == "SUB":
            put(ins["a"], max(0, get(ins["b"]) - get(ins["c"]))); fr["pc"] += 1
        elif op == "JZ":
            fr["pc"] = ins["to"] if get(ins["a"]) == 0 else fr["pc"] + 1
        elif op == "CALL":
            f2 = fnmap[ins["f"]]
            push(f2, fr["slots"][:ins["n"]])
        elif op == "RET":
            v = fr["slots"][0]
            frames.pop()
            if not frames:
                return fr["slots"], v
            frames[-1]["slots"][0] = v
            frames[-1]["pc"] += 1
        else:
            raise SIError(f"неизвестная оп {op!r}")

