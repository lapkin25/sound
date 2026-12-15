#!/usr/bin/env python3
# prcc.py — компилятор PR: файл программы -> sound-v0.3 + кортежная программа
# + полная таблица переходов машины Тьюринга.
#
# Использование:
#   python prcc.py program.pr                 # 5 артефактов с префиксом program
#   python prcc.py program.pr -o out/pred     # своё базовое имя
#   python prcc.py program.pr --run 2 "3,4"   # прогон кейсов по всем уровням
#
# Артефакты (PREFIX = базовое имя):
#   PREFIX.sound.json  — sound-v0.3 (dict-формат pr_frontend)
#   PREFIX.sound.txt   — дизассемблер sound-программы
#   PREFIX.tuple.json  — кортежная программа (мост sound_to_tuple)
#   PREFIX.tuple.txt   — читаемая распечатка кортежной программы
#   PREFIX.tm.txt      — полная таблица переходов МТ (включая InitPhase)
#
# Формат таблицы: "<состояние> <символ> -> <запись> <сдвиг> <следующее>"
#   запись: "." — не менять, "_" — стереть, иначе символ;
#   сдвиг: R / L / S. Вход: q_init_start, головка на клетке 0,
#   лента "$ # a0 # a1 ... # a(m-1)" (унарные аргументы, без хвостового разделителя).
#   Останов: q_accept — результат в слоте s0 дома; q_error — ошибка.
#
# Загрузчики: load_tuple(path) -> dict{имя: [опы...]} (кортежи),
#             load_tm(path) -> dict{(st,sym): (next, write, move)}.
# Совместимость: без f-строк — компилируется на Python 3.6+.

import argparse
import json
import os
import sys

import pr_frontend as F
import pr_oracle as O
import sound_interp as SI
import sound_to_tuple as BR
import tm_translator as TT
from sound_init import build_input_tape
from sound_stack import (run_steps, HALT_STATES, ACCEPT_STATE, ERROR_STATE,
                         BLANK)

MAX_STEPS = 3_000_000


class CompileFail(Exception):
    pass


# ───────────────────────────── утилиты ─────────────────────────────

def field_str(r, K):
    """Поле r в читаемом виде: s{i} для слотов, T{j} для темпов."""
    if r < K:
        return "s" + str(r)
    return "T" + str(r - 2 * K - 1)


def tuple_to_lists(x):
    if isinstance(x, (list, tuple)):
        return [tuple_to_lists(e) for e in x]
    return x


def lists_to_tuples(x):
    if isinstance(x, list):
        return tuple(lists_to_tuples(e) for e in x)
    return x


def write_char(w):
    """Кодировка записи для таблицы МТ."""
    if w is None:
        return "."
    return w


# ───────────────────────── дизассемблеры ─────────────────────────

def disassemble_sound(prog):
    """sound-v0.3 (dict) -> читаемый текст."""
    K = prog["K"]
    lines = ["format sound-v0.3  K=%d  main=%s  HALT_MARK=%d"
             % (K, prog["main"], prog["HALT_MARK"])]
    fn_by_pc = {}
    for f in prog["functions"]:
        fn_by_pc[f["entry"]] = f
    pc = 0
    while pc < prog["HALT_MARK"]:
        if pc in fn_by_pc:
            f = fn_by_pc[pc]
            lines.append("")
            lines.append("fn %s: entry=%d end=%d  D=%d  (arity=%d)"
                         % (f["name"], f["entry"], f["end"], f["D"], f["arity"]))
        op = prog["code"][pc]
        o = op["op"]
        if o == "SET":
            txt = "SET   %s = %d" % (field_str(op["a"], K), op["m"])
        elif o == "COPY":
            txt = "COPY  %s <- %s" % (field_str(op["a"], K), field_str(op["b"], K))
        elif o == "ADD":
            txt = "ADD   %s = %s + %s" % (field_str(op["a"], K),
                                          field_str(op["b"], K), field_str(op["c"], K))
        elif o == "SUB":
            txt = "SUB   %s = %s - %s" % (field_str(op["a"], K),
                                          field_str(op["b"], K), field_str(op["c"], K))
        elif o == "JZ":
            txt = "JZ    ifz %s goto [%d]" % (field_str(op["a"], K), op["to"])
        elif o == "CALL":
            txt = "CALL  %s  (аргументы в слотах s0..s%d)" % (op["f"], op["n"] - 1)
        elif o == "RET":
            txt = "RET   (значение = слот 0)"
        else:
            txt = "???   %r" % (op,)
        lines.append(" [%2d] %s" % (pc, txt))
        pc += 1
    return "\n".join(lines) + "\n"


def disassemble_tuple(mp):
    """Кортежная программа (мост) -> читаемый текст."""
    lines = ["кортежная программа (порядок: caller раньше callee, main первым)"]
    for name, body in mp.items():
        lines.append("")
        lines.append("fn %s:  (%d оп)" % (name, len(body)))
        for op in body:
            kind = op[0]
            if kind == "LABEL":
                lines.append("%s:" % op[1])
            elif kind == "SET":
                lines.append("  SET   %s = %d" % (op[1], op[2]))
            elif kind == "COPY":
                lines.append("  COPY  %s <- %s" % (op[1], op[2]))
            elif kind in ("ADD", "SUB"):
                lines.append("  %s   %s = %s %s %s"
                             % (kind, op[1], op[2], "+" if kind == "ADD" else "-", op[3]))
            elif kind == "JZ":
                lines.append("  JZ    ifz %s goto %s" % (op[1], op[2]))
            elif kind == "CALL":
                lines.append("  CALL  %s(%s) -> %s"
                             % (op[1], ", ".join(op[2]), op[3]))
            elif kind == "RET":
                lines.append("  RET   %s" % op[1])
            else:
                lines.append("  ???   %r" % (op,))
    return "\n".join(lines) + "\n"


def dump_tm(program, path):
    """Таблица переходов МТ -> файл. '.' = не менять, '_' = стереть."""
    moves = {+1: "R", -1: "L", 0: "S"}
    rows = []
    for (st, sym), (nxt, write, move) in program.items():
        rows.append((st, sym, nxt, write_char(write), moves[move]))
    rows.sort()
    with open(path, "w", encoding="utf-8") as fh:
        for st, sym, nxt, w, mv in rows:
            fh.write("%s %s -> %s %s %s\n" % (st, sym, w, mv, nxt))


def load_tuple(path):
    """PREFIX.tuple.json -> dict{имя: [опы-кортежи]} для TT.interp."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return {nm: [lists_to_tuples(op) for op in body] for nm, body in data.items()}


def load_tm(path):
    """PREFIX.tm.txt -> dict{(st,sym): (next, write, move)}."""
    moves = {"R": +1, "L": -1, "S": 0}
    program = {}
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            st, sym, arrow, w, mv, nxt = line.split()
            if arrow != "->":
                raise ValueError("плохая строка таблицы: %r" % line)
            write = None if w == "." else w
            program[(st, sym)] = (nxt, write, moves[mv])
    return program


# ───────────────────────── исполнение ─────────────────────────

def run_machine_count(program, args, K_m, D_m, max_steps=MAX_STEPS):
    """Честный полный путь: InitPhase + тело main. -> (слоты, число шагов).

    Семантика совпадает с sound_stack.run_steps; добавлен счётчик шагов.
    """
    tape = {}
    for i, ch in enumerate(build_input_tape(args)):
        if ch != BLANK:
            tape[i] = ch
    state, head, steps = "q_init_start", 0, 0
    while steps < max_steps:
        if state in HALT_STATES:
            break
        sym = tape.get(head, BLANK)
        rule = program.get((state, sym))
        if rule is None:
            break
        nxt, write, move = rule
        if write is not None:
            if write == BLANK:
                tape.pop(head, None)
            else:
                tape[head] = write
        head += move
        state = nxt
        steps += 1
    if state != ACCEPT_STATE:
        raise RuntimeError("машина остановилась в %r" % state)
    return TT.house_slots(tape, K_m, D_m), steps


def run_cases(src, prog, mp, compiled, cases):
    """Прогон кейсов по всем уровням. -> True, если всё ok."""
    program, geom, body_entry = compiled
    K_m, D_m = geom["main"]
    n_ok = n_bad = 0
    for args in cases:
        args = list(args)
        want = O.run_pr(src, args)
        s2, v2 = SI.run_v03(prog, args)
        s3, v3 = TT.interp(mp, args)
        got, steps = run_machine_count(program, args, K_m, D_m)
        ok = (want == v2 == v3 == got[0] == s2[0] == s3[0])
        tag = "[ok] " if ok else "[FAIL]"
        print("%s main(%s) = %s   oracle=%s sound=%s interp=%s tm=%s   шагов МТ: %d"
              % (tag, ", ".join(str(a) for a in args), want, want, v2, v3,
                 got[0], steps))
        if ok:
            n_ok += 1
        else:
            n_bad += 1
    return n_bad == 0


def parse_cases(raw):
    """Список строк -> список кортежей аргументов."""
    out = []
    for item in raw:
        item = item.strip()
        if "," in item:
            out.append(tuple(int(p) for p in item.split(",")))
        else:
            out.append((int(item),))
    return out


# ───────────────────────────── main ─────────────────────────────

def compile_file(path, prefix):
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    try:
        prog = F.compile_program(src)
    except (F.PRError, ValueError, AssertionError) as e:
        raise CompileFail(str(e))
    try:
        mp = BR.bridge(prog)
    except BR.BridgeError as e:
        raise CompileFail("мост: " + str(e))
    compiled = TT.compile_program(mp)
    program, geom, body_entry = compiled

    d = os.path.dirname(prefix)
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(prefix + ".sound.json", "w", encoding="utf-8") as fh:
        json.dump(prog, fh, ensure_ascii=False, indent=1)
    with open(prefix + ".sound.txt", "w", encoding="utf-8") as fh:
        fh.write(disassemble_sound(prog))
    with open(prefix + ".tuple.json", "w", encoding="utf-8") as fh:
        json.dump(tuple_to_lists(mp), fh, ensure_ascii=False, indent=1)
    with open(prefix + ".tuple.txt", "w", encoding="utf-8") as fh:
        fh.write(disassemble_tuple(mp))
    dump_tm(program, prefix + ".tm.txt")

    n_rules = len(program)
    print("компиляция ok: %d функций, K=%d, таблица МТ: %d правил"
          % (len(prog["functions"]), prog["K"], n_rules))
    for f in prog["functions"]:
        print("  fn %-10s arity=%d D=%d  [%d..%d)"
              % (f["name"], f["arity"], f["D"], f["entry"], f["end"]))
    print("артефакты: %s.sound.json/.sound.txt/.tuple.json/.tuple.txt/.tm.txt" % prefix)
    return src, prog, mp, compiled


def main(argv):
    ap = argparse.ArgumentParser(description="PR -> sound + машина Тьюринга")
    ap.add_argument("source", help="PR-файл")
    ap.add_argument("-o", "--output", default=None, help="базовое имя артефактов")
    ap.add_argument("--run", nargs="*", metavar="ARG",
                    help="прогон кейсов (аргументы: 2 или \"3,4\") по всем уровням")
    args = ap.parse_args(argv)

    prefix = args.output
    if prefix is None:
        base = args.source.rsplit(".", 1)[0]
        prefix = base
    try:
        src, prog, mp, compiled = compile_file(args.source, prefix)
    except CompileFail as e:
        print("prcc: " + str(e))
        return 2

    if args.run is not None:
        cases = parse_cases(args.run) if args.run else [()]
        try:
            if not run_cases(src, prog, mp, compiled, cases):
                return 1
        except Exception as e:
            print("prcc: исполнение: %s: %s" % (type(e).__name__, e))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
