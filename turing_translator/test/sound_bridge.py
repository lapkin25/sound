"""
sound_bridge.py — мост между tm_translator.py (наш транслятор) и форматом
sound.json + исполнителем turing_machine.py.

Схема sound.json (формат из sound2turing.py, дополненный канонической
кодировкой инструкций):

    {
      "entry": "main",
      "fns": {
        "main": {
          "params": [...], "slots": [...],
          "code": [
            ["SET",  "s0", 5],
            ["COPY", "dst", "src"],
            ["ADD",  "dst", "a", "b"],        // a, b — поле или int
            ["CALL", "f", ["s0"], "s0"],      // dst: поле или null (void)
            ["RET", "s0"]                     // или ["RET"] / ["RET", null]
          ]
        },
        ...
      }
    }

Поля: "s0".. — слоты, "T0".. — темпы, целые — константы.
"entry" переименовывается в "main" (точка входа транслятора).
Метаданные params/slots используются только для мягкой проверки диапазона:
реальные размеры K/D транслятор выводит сам.

Различие с их sound2turing.py: там compile_add — заглушка (фиксированное
двоичное сложение, операнды игнорируются), LOAD/STORE/PUSH/CALL — nop'ы.
Мост заменяет их компилятор целиком; их TuringMachine используется как
исполнитель в неизменном API (set_input, run, log).
"""

MOVE_MAP = {1: 'R', -1: 'L', 0: 'N'}


# ───────────────────── sound.json → наш IR ─────────────────────

def sound_json_to_ir(sound_program):
    """{'entry', 'fns': {name: {params, slots, code}}} → {fn: [кортежи]}.

    Входная функция (sound_program['entry']) переименовывается в 'main'.
    """
    fns = sound_program.get('fns', {})
    entry = sound_program.get('entry', 'main')
    ir = {}
    for name, fn in fns.items():
        ir_name = 'main' if name == entry else name
        code = []
        for instr in fn.get('code', []):
            kind = instr[0]
            if kind == 'SET':
                code.append(('SET', instr[1], int(instr[2])))
            elif kind == 'COPY':
                code.append(('COPY', instr[1], instr[2]))
            elif kind == 'ADD':
                code.append(('ADD', instr[1], instr[2], instr[3]))
            elif kind == 'CALL':
                f2 = instr[1]
                f2 = 'main' if f2 == entry else f2
                if isinstance(instr[2], list):          # каноническая форма
                    args = list(instr[2])
                    dst = instr[3] if len(instr) > 3 else None
                else:                                   # плоская форма [f, a1..an, dst]
                    dst = instr[-1]
                    args = list(instr[2:-1])
                code.append(('CALL', f2, args, dst))
            elif kind == 'RET':
                expr = instr[1] if len(instr) > 1 else None
                code.append(('RET', expr))
            else:
                raise SyntaxError(f'{name}: неизвестная инструкция {kind!r}')
        ir[ir_name] = code
    # мягкая проверка диапазонов по метаданным (если заданы)
    for name, fn in fns.items():
        ir_name = 'main' if name == entry else name
        limit = len(fn.get('params', [])) + len(fn.get('slots', []))
        if not limit:
            continue
        for op in ir[ir_name]:
            for x in op[1:]:
                if isinstance(x, str) and x.startswith('s') and x[1:].isdigit():
                    if int(x[1:]) >= limit:
                        raise ValueError(
                            f'{ir_name}: слот {x} вне диапазона '
                            f'params+slots ({limit})')
    return ir


# ───────────────────── наша таблица → их config ─────────────────────

def to_tm_config(program, initial_state, accept_state):
    """{(st, sym): (nxt, write, ±1/0)} → их {'alphabet', 'initial_state',
    'accept_state', 'transitions' с 'R'/'L'/'N'}."""
    transitions = {}
    alphabet = set()
    for (st, sym), (nxt, wr, mv) in program.items():
        transitions[(st, sym)] = (nxt, wr if wr is not None else sym, MOVE_MAP[mv])
        alphabet.add(sym)
        alphabet.add(wr)
    return {
        'alphabet': alphabet,
        'initial_state': initial_state,
        'accept_state': accept_state,
        'transitions': transitions,
    }


# ───────────────────── полный путь sound.json → запуск ─────────────────────

class SoundRun:
    """Результат прогона: успех + слоты дома + журнал."""

    def __init__(self, ok, state, slots, machine):
        self.ok = ok
        self.state = state
        self.slots = slots
        self.machine = machine


def run_sound_json(sound_program, args, max_steps=200000,
                   tape_size=400000, head_start=200000):
    """Полная цепочка: sound.json → IR → compile_program → их config →
    их TuringMachine → слоты main-кадра.

    Требует sound_stack.py (его импортирует tm_translator) — импорт
    ленивый, чтобы мостом можно было пользоваться и без компиляции.
    """
    from tm_translator import compile_program, house_slots
    from sound_stack import ACCEPT_STATE
    from turing_machine import TuringMachine

    ir = sound_json_to_ir(sound_program)
    program, geom = compile_program(ir)
    K_m, D_m = geom['main']
    cfg = to_tm_config(program, 'q_init_start', ACCEPT_STATE)
    tm = TuringMachine(cfg, tape_size=tape_size, head_start=head_start)
    tm.set_input(args)                      # унарная запись: $ #a0 ... #
    tm.run(max_steps)
    ok = (tm.current_state == ACCEPT_STATE)
    slots = house_slots(tm.tape_dict(), K_m, D_m) if ok else None
    return SoundRun(ok, tm.current_state, slots, tm)
