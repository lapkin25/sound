
# check_pr_vs_sound.py — сьют: PR-оракул (L1), v0.3-интерпретатор (L2),
# машинный interp (L3), реальная машина (L4). Уровни включаются флагами.

import pr_frontend as PF
import pr_oracle as O
import sound_interp as SI
import sound_to_tuple as ST
import tm_translator as TT

# ─────────── тестовые программы (без ';', без повторных let, без shadow) ───────────

PRED = "fn main(x){ return pred(pred(pred(x))) }"
ADD = "fn main(a,b){ return a+b }"
SUB = "fn main(a,b){ return sub(a,b) }"
MUL = """
fn main(a,b){ return mul(a,b) }
fn mul(a,b){ ifz b {return 0} else {return mul(a, pred(b)) + a} }
"""
SUM = """
fn main(n){ return sum(n) }
fn sum(n){ ifz n {return 0} else {return sum(pred(n)) + n} }
"""
LT = """
fn main(a,b){ return lt(a,b) }
fn lt(a,b){ ifz b {return 0} else { ifz a {return 1} else {return lt(pred(a), pred(b))} } }
"""
GCD = """
fn main(a,b){ return gcd(a,b) }
fn gcd(a,b){ ifz b {return a} else { ifz lt(b,a) {return gcd(b, sub(a,b))} else {return gcd(a, sub(b,a))} } }
fn lt(a,b){ ifz b {return 0} else { ifz a {return 1} else {return lt(pred(a), pred(b))} } }
"""
DIV = """
fn main(a,b){ return div(a,b) }
fn div(a,b){ ifz b {return 0} else { ifz lt(a,b) {return 0} else {return 1 + div(sub(a,b), b)} } }
fn lt(a,b){ ifz b {return 0} else { ifz a {return 1} else {return lt(pred(a), pred(b))} } }
"""
IFZ_VOID = "fn main(x){ ifz pred(x) { let q = 3 } return pred(x) }"
IFZ_FAST = """
fn main(x,y){ return g(x,y) }
fn g(a,b){ ifz a {return b} else {return pred(b)} }
"""
IFZ_FALL = "fn main(x){ let t = 0; ifz pred(x) { let w = 5 } return x }"
NESTED_MID = """
fn main(a,b){ return g(a,b) }
fn g(a,b){ ifz a { ifz b {return 1} else {return 2} } else { ifz b {return 3} else {return 4} } }
"""
LET_CHAIN = "fn main(x){ let a = pred(x); let b = pred(a); let c = pred(b); return c }"
DIAMOND = """
fn main(x){ return g(x) + g(pred(x)) }
fn g(x){ return h(h(x)) }
fn h(x){ return pred(pred(x)) }
"""
ZERO = """
fn main(x){ return c() + x }
fn c(){ return 5 }
"""
SPILL8 = """
fn main(p0,p1,p2,p3,p4,p5,p6,p7){ return sub(p0, add(p1, add(p2, add(p3, add(p4, add(p5, add(p6, p7))))))) }
"""
PRED2 = """
fn main(x){ return pred2(x) }
fn pred2(x){ return pred(x) }
"""
FIB = """
fn main(n){ return fib(n) }
fn fib(n){ ifz n {return 1} else { ifz pred(n) {return 1} else {return fib(pred(n)) + fib(pred(pred(n)))} } }
"""

CASES = [
 (PRED, [(3,0),(1,0),(5,2)]),
 (ADD, [(2,3,5),(0,0,0),(100,200,300),(7,0,7)]),
 (SUB, [(2,3,0),(5,2,3),(0,0,0),(9,1,8)]),
 (MUL, [(2,3,6),(0,5,0),(5,0,0),(3,4,12),(1,1,1)]),
 (SUM, [(0,0),(1,1),(4,10),(10,55)]),
 (LT, [(0,0,0),(0,2,1),(2,0,0),(3,3,0),(2,5,1),(5,2,0),(48,36,0)]),
 (GCD, [(6,4,2),(48,36,12),(0,0,0),(0,4,0),(7,7,7)]),
 (DIV, [(6,3,2),(3,7,0),(0,4,0),(7,2,3),(5,5,1)]),
 (IFZ_VOID, [(0,0),(3,2),(1,0)]),
 (IFZ_FAST, [(0,7,7),(5,7,6),(0,0,0)]),
 (IFZ_FALL, [(0,0),(1,1),(2,2)]),
 (NESTED_MID, [(0,0,1),(0,1,2),(1,0,3),(1,1,4)]),
 (LET_CHAIN, [(4,1),(0,0),(10,7)]),
 (DIAMOND, [(4,3),(0,0),(1,1),(10,19)]),
 (ZERO, [(0,5),(3,8)]),
 (SPILL8, [(30,1,2,3,4,5,6,7,2),(10,1,1,1,1,1,1,1,3),(9,1,1,1,1,1,1,1,2)]),
 (PRED2, [(0,0),(5,4)]),
 (FIB, [(0,1),(1,1),(5,8),(6,13)]),
]

def run_suite(do_l1=True, do_l2=True, do_l3=True, max_steps=200000, verbose=True):
    ok = fail = 0
    for src, tcs in CASES:
        p = None
        try:
            p = PF.compile_program(src)
            SI.check_static(p)
        except Exception as ex:
            print("COMPILE FAIL:", src.split("\n")[1][:40], "->", ex); fail += len(tcs); continue
        mp = None
        if do_l3:
            try:
                mp = ST.translate(p)
            except Exception as ex:
                print("BRIDGE FAIL:", src.split("\n")[1][:40], "->", ex); fail += len(tcs); continue
        for tc in tcs:
            args, want = tc[:-1], tc[-1]
            good = True
            try:
                if do_l1 and O.run_pr(src, args) != want: good = False; why = "L1"
                if good and do_l2 and SI.run_v03(p, list(args))[1] != want: good = False; why = "L2"
                if good and do_l3:
                    slots, val = TT.interp(mp, list(args), max_steps=max_steps)
                    if val != want: good = False; why = "L3"
            except Exception as ex:
                good = False; why = "%s: %r" % ("L1/L2/L3", ex)
            if good: ok += 1
            else:
                fail += 1
                if verbose: print("FAIL:", src.split("\n")[1][:40], args, "want", want, why if not good else "")
    return ok, fail

if __name__ == "__main__":
    ok, fail = run_suite(do_l1=True, do_l2=True, do_l3=True, max_steps=200000)
    print("OK %d / FAIL %d" % (ok, fail))
