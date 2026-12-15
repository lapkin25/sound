# run_suite.py — прогон сьюта: оракул PR <-> interp (L3) <-> машина (L4).
import sys
import pr_frontend as F
import pr_oracle as O
import sound_to_tuple as B
import tm_translator as TT
from suite_pr import SUITE

L4_ARG_SUM = 8          # машина — только малые аргументы (унарная лента)
L4_STEPS = 400000


def run_one(name, src, args, levels):
    want = O.run_pr(src, list(args))
    v03 = F.compile_program(src)
    tup = B.compile_v03(v03)
    TT.analyze(tup)
    notes = []
    ok = True
    if "L3" in levels:
        slots, val = TT.interp(tup, list(args))
        if val != want:
            ok = False
            notes.append(f"L3 interp={val}")
    if "L4" in levels and sum(args) <= L4_ARG_SUM:
        try:
            got, wnt = TT.run_machine(tup, list(args), max_steps=L4_STEPS)
            if got != wnt:
                ok = False
                notes.append(f"L4 machine={got} interp={wnt}")
            if not got or got[0] != want:
                ok = False
                notes.append(f"L4 got[0]={got[0] if got else None} oracle={want}")
        except Exception as e:
            ok = False
            notes.append(f"L4 ERROR {type(e).__name__}: {e}")
    elif "L4" in levels:
        notes.append("L4 skip (big args)")
    return ok, notes


def main():
    n_ok = n_fail = 0
    fails = []
    for name, src, cases in SUITE:
        for args, levels in cases:
            ok, notes = run_one(name, src, args, levels)
            tag = f"{name}{list(args)}"
            if ok:
                n_ok += 1
                if notes:
                    print(f"ok   {tag}  [{'; '.join(notes)}]")
            else:
                n_fail += 1
                fails.append(tag)
                print(f"FAIL {tag}  [{'; '.join(notes) or '?'}]")
    print(f"\nитог: ok={n_ok} fail={n_fail}")
    if fails:
        print("падения:", ", ".join(fails))
        sys.exit(1)


if __name__ == "__main__":
    main()
