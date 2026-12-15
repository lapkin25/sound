#!/usr/bin/env python3
# prcc.py — компилятор PR: файл программы -> sound-v0.3 + кортежная программа
# + полная таблица переходов машины Тьюринга.
#
# Использование:
#   python prcc.py program.pr                 # 5 артефактов с префиксом program
#   python prcc.py program.pr -o out/pred     # своё базовое имя
#   python prcc.py program.pr --run 2 "3,4"   # прогон кейсов по всем уровням
#   python prcc.py program.pr --lapkin        # + правила в формате lapkin-эмулятора
#   python prcc.py program.pr --lapkin --run 2 5  # + файлы входов .in.*.lapkin.txt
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

MAX_STEPS = 6_000_000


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


# ───────────────────────── lapkin-формат ─────────────────────────
#
# Формат эмулятора lapkin25 (turing_online.html):
#   первая строка файла — содержимое ленты, головка на первом символе;
#   правило: "<состояние>,<символ> > <запись>,<сдвиг>,<новое_состояние>";
#   старт — q1, останов — вход в q0; нет правила для пары — останов с ошибкой.
# Маппинг: q_init_start -> q1, q_accept/q_error -> q0, сдвиг S -> N,
# запись "." -> сам символ (в lapkin-формате точки нет), BLANK -> "_".

LAPKIN_BLANK = "_"
LAPKIN_MOVES = {+1: "R", -1: "L", 0: "N"}


def lapkin_state(st):
    """Внутреннее имя состояния -> имя в lapkin-формате."""
    if st == "q_init_start":
        return "q1"
    if st in ("q_accept", "q_error"):
        return "q0"
    if st in ("q1", "q0"):
        raise CompileFail("lapkin: внутреннее состояние %r конфликтует "
                          "со служебными именами q1/q0" % st)
    if any(ch in st for ch in ",> \t"):
        raise CompileFail("lapkin: имя состояния %r содержит недопустимый символ" % st)
    return st


def lapkin_write(write, sym):
    """Поле записи: None ('.') -> сам символ, BLANK -> '_', иначе символ."""
    if write is None:
        w = sym
    elif write == BLANK:
        w = LAPKIN_BLANK
    else:
        w = write
    if len(w) != 1 or w in ",> \t":
        raise CompileFail("lapkin: символ записи %r не влезает в формат" % w)
    return w


def to_lapkin_lines(program):
    """Таблица МТ -> (строки lapkin-формата, словарь для roundtrip-проверки)."""
    key2orig = {}
    lines = []
    for (st, sym), (nxt, write, move) in sorted(program.items()):
        lst = lapkin_state(st)
        lnxt = lapkin_state(nxt)
        if len(sym) != 1 or sym in ",> \t":
            raise CompileFail("lapkin: символ ленты %r не влезает в формат" % sym)
        lsym = sym if sym != BLANK else LAPKIN_BLANK
        key = (lst, lsym)
        if key in key2orig:
            raise CompileFail("lapkin: правила %r и %r дают одну пару (%r, %r)"
                              % (key2orig[key][:2], (st, sym), lst, lsym))
        key2orig[key] = (st, sym, nxt, write, move)
        lines.append("%s,%s > %s,%s,%s"
                     % (lst, lsym, lapkin_write(write, sym),
                        LAPKIN_MOVES[move], lnxt))
    return lines, key2orig


def parse_lapkin_lines(lines):
    """Строки lapkin-формата -> dict{(st,sym): (write, move_char, nxt)}."""
    table = {}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if " > " not in line:
            raise CompileFail("lapkin: нет ' > ' в строке %r" % line)
        left, right = line.split(" > ", 1)
        lparts = left.split(",")
        rparts = right.split(",")
        if len(lparts) != 2 or len(rparts) != 3:
            raise CompileFail("lapkin: плохая строка %r" % line)
        key = (lparts[0], lparts[1])
        if key in table:
            raise CompileFail("lapkin: дубль правила для пары %r" % (key,))
        table[key] = (rparts[0], rparts[1], rparts[2])
    return table


def lapkin_roundtrip(program, key2orig, lines):
    """Проверка: распарсенные lapkin-строки совпадают с исходной таблицей."""
    table = parse_lapkin_lines(lines)
    if set(table) != set(key2orig):
        raise CompileFail("lapkin: roundtrip: наборы пар не совпали")
    moves = {"R": +1, "L": -1, "N": 0}
    for key, (w, mv, lnxt) in table.items():
        st, sym, nxt, write, move = key2orig[key]
        if moves[mv] != move:
            raise CompileFail("lapkin: roundtrip: сдвиг не совпал в %r" % (key,))
        if lapkin_write(write, sym) != w:
            raise CompileFail("lapkin: roundtrip: запись не совпала в %r" % (key,))
        if lapkin_state(nxt) != lnxt:
            raise CompileFail("lapkin: roundtrip: состояние не совпало в %r" % (key,))


def run_lapkin(table, tape_str, max_steps=MAX_STEPS):
    """Исполнение в семантике lapkin-эмулятора: старт q1, останов q0.

    -> (финальная лента dict, головка, шаги, min_head, состояние, error)
    error=True — останов по отсутствию правила.
    """
    tape = {i: ch for i, ch in enumerate(tape_str)}
    state, head, steps = "q1", 0, 0
    min_head, error = 0, False
    while steps < max_steps:
        if state == "q0":
            break
        sym = tape.get(head, LAPKIN_BLANK)
        rule = table.get((state, sym))
        if rule is None:
            error = True
            break
        write, mv, nxt = rule
        if write == LAPKIN_BLANK:
            tape.pop(head, None)
        else:
            tape[head] = write
        head += {"R": 1, "L": -1, "N": 0}[mv]
        if head < min_head:
            min_head = head
        state = nxt
        steps += 1
    return tape, head, steps, min_head, state, error


def emit_lapkin(program, prefix, cases):
    """Выдать lapkin-артефакты: PREFIX.lapkin.txt + по файлу на кейс.

    cases — список пар (метка, строка ленты); метка входит в имя файла.
    Перед записью — roundtrip-проверка и прогон каждого кейса.
    """
    lines, key2orig = to_lapkin_lines(program)
    lapkin_roundtrip(program, key2orig, lines)
    with open(prefix + ".lapkin.txt", "w", encoding="utf-8") as fh:
        for line in lines:
            fh.write(line + "\n")
    table = parse_lapkin_lines(lines)
    print("lapkin: %d правил, roundtrip ok -> %s.lapkin.txt" % (len(lines), prefix))
    for label, tape_str in cases:
        path = "%s.in.%s.lapkin.txt" % (prefix, label)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(tape_str + "\n")
            for line in lines:
                fh.write(line + "\n")
        tape, head, steps, min_head, state, error = run_lapkin(table, tape_str)
        if error or state != "q0":
            print("  lapkin %s: останов с ошибкой после %d шагов (состояние %r)"
                  % (label, steps, state))
        else:
            print("  lapkin %s: %d шагов, останов q0, min_head=%d"
                  % (label, steps, min_head))
    return lines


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
    ap.add_argument("--lapkin", action="store_true",
                    help="выдать правила и входы в формате lapkin-эмулятора")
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

    if args.lapkin:
        cases_lk = []
        if args.run is not None:
            for a in (parse_cases(args.run) if args.run else [()]):
                cases_lk.append(("_".join(str(x) for x in a) or "0",
                                 build_input_tape(a)))
        try:
            emit_lapkin(compiled[0], prefix, cases_lk)
        except CompileFail as e:
            print("prcc: lapkin: " + str(e))
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
