
# demo_pred.py — витрина: pred на всех уровнях конвейера.
import pr_frontend as F
import pr_oracle as O
import sound_interp as SI
import sound_to_tuple as BR
import tm_translator as TT
from sound_init import build_input_tape

SRC = "fn main(a) { return pred(a) }"
CASES = [(0,), (1,), (2,), (5,), (9,)]

def fname(r, K, D):
    if r < K: return f"s{r}"
    if r >= 2*K+1: return f"T{r-K}"
    return f"?{r}"

def disasm(prog):
    K = prog["K"]
    lines = []
    for f in prog["functions"]:
        lines.append(f"fn {f['name']}: entry={f['entry']} end={f['end']} K={K} D={f['D']}")
        for pc in range(f["entry"], f["end"]):
            op = prog["code"][pc]
            o = op["op"]
            if o == "SET":
                txt = f"SET {fname(op['a'],K,f['D'])} = {op['m']}"
            elif o == "COPY":
                txt = f"COPY {fname(op['a'],K,f['D'])} <- {fname(op['b'],K,f['D'])}"
            elif o in ("ADD", "SUB"):
                txt = f"{o} {fname(op['a'],K,f['D'])} = {fname(op['b'],K,f['D'])} " \
                      f"{'+' if o=='ADD' else '-'} {fname(op['c'],K,f['D'])}"
            elif o == "JZ":
                txt = f"JZ {fname(op['a'],K,f['D'])} == 0 -> pc {op['to']}"
            elif o == "CALL":
                txt = f"CALL {op['f']} n={op['n']}"
            elif o == "RET":
                txt = "RET"
            lines.append(f" [{pc}] {txt}")
    return "\n".join(lines)

prog = F.compile_program(SRC)
mp = BR.bridge(prog)
program, geom, body_entry = TT.compile_program(mp)
K_m, D_m = geom["main"]

print("=== Акт 0: PR-исходник ===")
print(SRC)
print()
print("=== L0: оракул (прямой интерпретатор PR) ===")
for a in CASES:
    print(f"  pred{a} = {O.run_pr(SRC, list(a))}")
print()
print("=== L1: sound-v0.3 (дизассемблер) ===")
print(disasm(prog))
print()
print("=== L2: интерпретатор run_v03 ===")
for a in CASES:
    slots, v = SI.run_v03(prog, list(a))
    print(f"  pred{a}: value={v} slots={slots}")
print()
print("=== L3: interp кортежной программы (TT.interp) ===")
for a in CASES:
    s3, v3 = TT.interp(mp, list(a))
    print(f"  pred{a}: value={v3} slots={s3}")
print()
print("=== L4: честная машина: InitPhase на ленте + тело main ===")
for a in CASES:
    tape_in = build_input_tape(list(a))
    td = TT.tape_from_cells(tape_in)
    tape, h, st, log = TT.run_traced(program, "q_init_start", td, 0,
                                     max_steps=1000000, tail=10**7)
    got = TT.house_slots(tape, K_m, D_m)
    want = O.run_pr(SRC, list(a))
    ok = (st == TT.ACCEPT_STATE and got[0] == want)
    print(f"  вход={tape_in!r} pred{a}: машина={got[0]} оракул={want} "
          f"шагов={len(log)} stop={st!r} {'ok' if ok else 'FAIL'}")
