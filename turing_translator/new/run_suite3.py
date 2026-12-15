# run_suite3.py — полный сьют: оракул vs run_v03 vs TT.interp (+L4 машина).
import sys
import pr_oracle as O
import pr_frontend as F
import sound_interp as SI
import sound_to_tuple as BR
import tm_translator as TT
from sound_init import build_input_tape
from sound_stack import make_frame, ACCEPT_STATE
from suite import SUITE

def machine_run(compiled, args, max_steps=3000000):
    program, geom, body_entry = compiled
    K_m, D_m = geom["main"]
    slots = list(args[:K_m]) + [0] * max(0, K_m - len(args))
    td = TT.tape_from_cells(make_frame(slots + [0] * D_m + [0]))
    tape, h, st, log = TT.run_traced(program, body_entry["main"], td, 0,
                                     max_steps, tail=0)
    if st != ACCEPT_STATE:
        raise RuntimeError(f"машина остановилась в {st!r}")
    return TT.house_slots(tape, K_m, D_m)

n_ok = n_bad = 0
only = sys.argv[1] if len(sys.argv) > 1 else None
for name, src, cases in SUITE:
    if only and name != only:
        continue
    try:
        prog = F.compile_program(src)
        mp = BR.bridge(prog)
        compiled = TT.compile_program(mp)
    except Exception as e:
        print(f"[BUILD-FAIL] {name}: {type(e).__name__}: {e}")
        n_bad += 1
        continue
    for args in cases:
        try:
            want = O.run_pr(src, list(args))
            s2, v2 = SI.run_v03(prog, list(args))
            s3, v3 = TT.interp(mp, list(args))
            ok = (v2 == want == v3 and s2[0] == want and s3[0] == want)
            tag = "L123"
            if ok and sum(args) <= 8:
                got = machine_run(compiled, list(args))
                if got[0] != want:
                    ok = False
                    print(f"[L4-FAIL] {name}{tuple(args)}: машина={got} want={want}")
                tag = "L1234"
            if ok:
                n_ok += 1
            else:
                n_bad += 1
                if tag == "L123":
                    print(f"[MISMATCH] {name}{tuple(args)}: oracle={want} "
                          f"v03=({s2},{v2}) TT=({s3},{v3})")
        except Exception as e:
            n_bad += 1
            print(f"[ERROR] {name}{tuple(args)}: {type(e).__name__}: {e}")
print(f"ok={n_ok} bad={n_bad}")
