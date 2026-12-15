#!/usr/bin/env python3
# tm_debug.py — трассировка застревания МТ из prcc-конвейера.
# Использование: python tm_debug.py gcd.pr 12,16
import sys
import pr_frontend as F
import pr_oracle as O
import sound_to_tuple as BR
import tm_translator as TT
from sound_init import build_input_tape
from sound_stack import BLANK, HALT_STATES, ACCEPT_STATE

MAX_STEPS = 10_000_000


def compile_prog(path):
    src = open(path, encoding="utf-8").read()
    prog = F.compile_program(src)
    mp = BR.bridge(prog)
    program, geom, body_entry = TT.compile_program(mp)
    return src, prog, mp, program, geom


def trace(program, args, K_m, D_m, verbose=False):
    """Тот же цикл, что run_machine_count, но с отчётом о месте остановки."""
    tape = {}
    for i, ch in enumerate(build_input_tape(list(args))):
        if ch != BLANK:
            tape[i] = ch
    state, head, steps = "q_init_start", 0, 0
    while steps < MAX_STEPS:
        if state in HALT_STATES:
            break
        sym = tape.get(head, BLANK)
        rule = program.get((state, sym))
        if rule is None:
            print("ЗАТЫК на шаге %d: нет правила для (%r, %r)" % (steps, state, sym))
            print("головка на клетке %d" % head)
            lo, hi = head - 6, head + 7
            window = " ".join(tape.get(i, BLANK) for i in range(lo, hi))
            print("лента [%d..%d]: %s" % (lo, hi, window))
            print("            " + " " * (head - lo) + "^ здесь головка")
            return None, steps, "ЗАТЫК", state
        nxt, write, move = rule
        if write is not None:
            if write == BLANK:
                tape.pop(head, None)
            else:
                tape[head] = write
        head += move
        state = nxt
        steps += 1
    if steps >= MAX_STEPS:
        print("ЛИМИТ шагов %d исчерпан в состоянии %r:" % (steps, state))
        print("таблица, скорее всего, цела — кейс слишком тяжёлый для MAX_STEPS")
        return None, steps, "ЛИМИТ", state
    return TT.house_slots(tape, K_m, D_m), steps, state


def main(argv):
    path, case = argv[0], argv[1]
    if "," in case:
        args = tuple(int(p) for p in case.split(","))
    else:
        args = (int(case),)
    print("кейс: main(%s)" % ", ".join(str(a) for a in args))

    src, prog, mp, program, geom = compile_prog(path)
    K_m, D_m = geom["main"]

    want = O.run_pr(src, list(args))
    print("оракул run_pr : %s" % (want,))
    s3, v3 = TT.interp(mp, list(args))
    print("interp        : %d " % v3)
    if want != v3:
        print("!! оракул и interp расходятся — баг выше уровня МТ (фронтенд/мост)")

    _r = trace(program, args, K_m, D_m)
    if len(_r) == 4:
        got, steps, how, st = _r
    else:
        steps, how, st = _r
        got = None

    print("шагов        : %s" % steps)
    print("чем кончилось: %s" % how)
    print("состояние    : %s" % (st,))

    if how in ("ЗАТЫК", "ЛИМИТ"):
        print("\nподсказка: grep \"%s \" %s.tm.txt — какие символы у этого состояния покрыты"
              % (st, path.rsplit(".", 1)[0]))
    elif how == ACCEPT_STATE:
        if got is not None:
            print("tm      : %d" % got)
            print("сходится: %s" % (got == v3))

        print("ok: main(%s) = %s, слот s0 = %s, шагов МТ: %d"
              % (", ".join(str(a) for a in args), want, got[0], steps))
    return 0 if how == ACCEPT_STATE else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
