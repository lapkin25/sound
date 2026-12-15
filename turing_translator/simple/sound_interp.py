# sound_interp.py — оракул sound-v0.3 над кадровой моделью
# Кадр: [s0..s_{K-1}, t0..t_{D-1}, ret]; ret хранит адрес возврата этого кадра.
# CALL: копия s0..s_{n-1} вызывающего в s0..s_{n-1} нового кадра; адрес возврата
#       (pc+1) пишется в кадр callee.
# RET:  s0 кэлея -> s0 вызывающего; pc берётся из СОБСТВЕННОГО ret-поля до pop.
# HALT_MARK = len(code): ret-поле дома; RET из main (стек пуст) даёт останов.
def run(prog, args, max_steps=5_000_000):
    K, code, HALT = prog["K"], prog["code"], prog["HALT_MARK"]
    ftab = {f["name"]: f for f in prog["functions"]}
    m = ftab[prog["main"]]
    if len(args) > K: raise RuntimeError("слишком много аргументов")
    home = [0] * (K + m["D"] + 1)
    for i, v in enumerate(args): home[i] = v
    home[-1] = HALT
    frames, pc, steps = [(home, m)], m["entry"], 0
    while True:
        steps += 1
        if steps > max_steps: raise RuntimeError("предел шагов")
        cur, f = frames[-1]
        if pc >= HALT: raise RuntimeError(f"pc вне кода: {pc}")
        ins = code[pc]; op = ins["op"]
        if op == "SET": cur[ins["a"]] = ins["m"]; pc += 1
        elif op == "COPY": cur[ins["a"]] = cur[ins["b"]]; pc += 1
        elif op == "ADD": cur[ins["a"]] += cur[ins["b"]]; pc += 1
        elif op == "SUB": cur[ins["a"]] = max(cur[ins["a"]] - cur[ins["b"]], 0); pc += 1
        elif op == "JZ": pc = ins["to"] if cur[ins["a"]] == 0 else pc + 1
        elif op == "CALL":
            c = ftab[ins["f"]]
            nf = [0] * (K + c["D"] + 1)
            for i in range(ins["n"]): nf[i] = cur[i]
            nf[-1] = pc + 1                  # адрес возврата — в кадр callee
            frames.append((nf, c)); pc = c["entry"]
        elif op == "RET":
            val = cur[0]
            ret_addr = cur[-1]               # свой ret-поль до pop
            frames.pop()
            if not frames: return val        # RET из main -> останов
            par, _ = frames[-1]
            par[0] = val; pc = ret_addr
        else: raise RuntimeError(f"неизвестный опкод {op}")
