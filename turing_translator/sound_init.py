"""sound_init.py — фаза инициализации фрейма sound-машины на ленте МТ.

Конвенции ленты
---------------
Входной формат (то, что кладёт set_input эмулятора):

    $ #a0 #a1 ... #a_{m-1} #  _  _  _ ...

где a_i — унарный блок из символов "1" (пустой блок = 0). За последним
аргументом стоит завершающий разделитель "#", дальше — неограниченный
скретч "_". Головка стартует на "$".

Целевой дом (нормализованный фрейм функции входа):

    $ #s0 ... #s_{K-1} #T0 ... #T_{D-1} #  _  _  ...

Аргументы ложатся в слоты s0..s_{K-1}: недостающие слоты добираются
нулями (пустыми полями), лишние аргументы стираются; темпы T0..T_{D-1}
остаются пустыми. После инициализации головка стоит на "$".

Ключевое наблюдение, ради которого фаза дешёвая: аргументы уже лежат
точно на местах слотов s0..s_{m-1} (смещения совпадают), поэтому
инициализация — это НЕ копирование, а только добор хвостовых
разделителей (m < K) или затирание лишнего хвоста (m > K).

Хвостовые нулевые аргументы на ленте неотличимы от отсутствующих —
это не потеря: пропущенный слот всё равно нулевой.
"""

SEP, BLANK, START = "#", "_", "$"
HALT = "HALT"


# ----------------------------- утилиты обвязки -----------------------------

def build_input_tape(args):
    """Входная лента из списка аргументов (унарная запись)."""
    return START + "".join(SEP + "1" * a for a in args) + SEP


def parse_input_tape(tape_str):
    """Список аргументов из входной ленты (для тестов и обвязки)."""
    body = tape_str.rstrip(BLANK)
    if not body.startswith(START):
        raise ValueError("лента должна начинаться с $")
    fields = body[1:].split(SEP)
    args = fields[1:-1] if body.endswith(SEP) else fields[1:]
    while args and args[-1] == "":
        args.pop()  # хвостовые нули = отсутствующие аргументы
    return [len(b) for b in args]


def init_house(tape_str, n_slots, n_temps):
    """Python-оракул: тот же результат, что даёт фаза инициализации МТ."""
    args = parse_input_tape(tape_str)
    slots = ["1" * a for a in args[:n_slots]]
    slots += [""] * (n_slots - len(slots))
    return START + "".join(SEP + f for f in slots + [""] * n_temps) + SEP


# ------------------------- генератор состояний МТ --------------------------

class InitPhase:
    """Генератор состояний фазы инициализации дома.

    program: dict[состояние] -> dict[символ] -> (запись, сдвиг, следующее)
    entry:   стартовое состояние (головка на "$")
    exit_state: куда передать управление после инициализации — в компиляторе
                это входное состояние макроса первой инструкции main.
    """

    def __init__(self, n_slots, n_temps, exit_state=HALT):
        self.K, self.D = n_slots, n_temps
        self.exit_state = exit_state
        self.program = {}
        self.entry = "q_init_start"
        self._pads = set()
        self._emit()

    def tr(self, state, read, write, move, nxt):
        table = self.program.setdefault(state, {})
        if read in table:
            raise AssertionError(f"дубль перехода {state} по {read!r}")
        table[read] = (write, move, nxt)

    def _pad_entry(self, R):
        """Вход цепочки, дописывающей R разделителей "#". Р — константа
        компиляции, поэтому счётчик живёт в состояниях, а не на ленте."""
        if R == 0:
            return "q_home"
        name = f"q_pad_{R}"
        if R in self._pads:
            return name
        self._pads.add(R)
        cur = name
        for i in range(R):
            nxt = "q_home" if i == R - 1 else f"q_pad_{R}_{i + 1}"
            self.tr(cur, "_", SEP, "R", nxt)
            self.tr(cur, SEP, SEP, "R", nxt)  # затирание: путь идёт по стёртому
            cur = nxt
        return name

    def _emit(self):
        K, D = self.K, self.D
        if K == 0:
            # слотов нет: стираем ВСЁ входное содержимое — сохранённых
            # разделителей нет, поэтому возврат идёт к "$" (q_ret_start),
            # а не к разделителю, как в общем случае
            self.tr(self.entry, START, START, "R", "q_erasing0")
            self.tr("q_erasing0", "1", "_", "R", "q_erasing0")
            self.tr("q_erasing0", SEP, "_", "R", "q_erasing0")
            self.tr("q_erasing0", "_", "_", "L", "q_ret_start")
            self.tr("q_ret_start", "_", "_", "L", "q_ret_start")
            self.tr("q_ret_start", "1", "_", "L", "q_ret_start")
            self.tr("q_ret_start", SEP, "_", "L", "q_ret_start")
            self.tr("q_ret_start", START, START, "R", self._pad_entry(D + 1))
        else:
            self.tr(self.entry, START, START, "R", "q_scan_0")
            for j in range(K):
                st, body = f"q_scan_{j}", f"q_body_{j}"
                # стоим на разделителе поля j; шаг вправо на содержимое
                self.tr(st, SEP, SEP, "R", body)
                # вход закончился раньше поля j: добор хвоста дома
                self.tr(st, "_", "_", "S", self._pad_entry((K - j) + D + 1))
                # скан блока поля j (содержимое не трогаем)
                self.tr(body, "1", "1", "R", body)
                if j + 1 < K:
                    self.tr(body, SEP, SEP, "S", f"q_scan_{j + 1}")
                else:
                    self.tr(body, SEP, SEP, "S", "q_erase")
                # вход закончился сразу после поля j: добор хвоста дома
                self.tr(body, "_", "_", "S", self._pad_entry((K - j - 1) + D + 1))
        # затирание лишних аргументов: стоим на разделителе после s_{K-1}
        self.tr("q_erase", SEP, SEP, "R", "q_erasing")
        self.tr("q_erasing", "1", "_", "R", "q_erasing")
        self.tr("q_erasing", SEP, "_", "R", "q_erasing")
        self.tr("q_erasing", "_", "_", "L", "q_ret_sep")
        self.tr("q_ret_sep", "_", "_", "L", "q_ret_sep")
        self.tr("q_ret_sep", SEP, SEP, "S", self._pad_entry(D + 1))
        # возврат на "$": между головкой и "$" только символы дома
        self.tr("q_home", "_", "_", "L", "q_home")
        self.tr("q_home", "1", "1", "L", "q_home")
        self.tr("q_home", SEP, SEP, "L", "q_home")
        self.tr("q_home", START, START, "S", self.exit_state)


# ------------------------------ мини-симулятор -----------------------------

def run_tm(program, entry, tape_str, max_steps=200000):
    """Отладочный исполнитель для проверки фазы (не замена эмулятору МТ)."""
    tape, head, state = list(tape_str), 0, entry
    for _ in range(max_steps):
        if state == HALT:
            return tape, head
        if state not in program or tape[head] not in program[state]:
            raise RuntimeError(
                f"нет перехода: {state} / {tape[head]!r} (позиция {head})")
        write, move, nxt = program[state][tape[head]]
        tape[head] = write
        head += {"L": -1, "R": 1, "S": 0}[move]
        if head < 0:
            tape.insert(0, "_")
            head = 0
        while head >= len(tape):
            tape.append("_")
        state = nxt
    raise RuntimeError("превышен лимит шагов")


def house_after_init(tape, head):
    """Дом из ленты после инициализации (головка обязана стоять на $)."""
    assert tape[head] == START, "головка не на $"
    return "".join(tape[head:]).rstrip("_")


if __name__ == "__main__":
    cases = [
        ([], 2, 2), ([2], 2, 2), ([2, 1], 2, 2), ([2, 1, 3], 2, 2),
        ([0, 1], 2, 2), ([5, 0, 7, 2], 4, 3), ([], 1, 1), ([9], 3, 5),
        ([1, 2, 3], 3, 1), ([4], 2, 4), ([0], 1, 1),
    ]
    for args, K, D in cases:
        inp = build_input_tape(args)
        tape, head = run_tm(InitPhase(K, D).program, "q_init_start", inp)
        got, want = house_after_init(tape, head), init_house(inp, K, D)
        assert got == want, f"{args}, K={K}, D={D}: {got!r} != {want!r}"
        assert parse_input_tape(inp) == args or args[-1:] == [0], (args,)
    print("Фиксированные кейсы: ок")

    import random
    rng = random.Random(7)
    for _ in range(400):
        K, D = rng.randint(0, 4), rng.randint(1, 4)
        args = [rng.randint(0, 7) for _ in range(rng.randint(0, 6))]
        inp = build_input_tape(args)
        tape, head = run_tm(InitPhase(K, D).program, "q_init_start", inp)
        assert house_after_init(tape, head) == init_house(inp, K, D), (
            args, K, D, house_after_init(tape, head))
    print("Случайные кейсы: ок")

    for args in ([2, 1], [7, 0, 3], [0, 0, 1], []):
        assert parse_input_tape(build_input_tape(args)) == args, args
    print("Разбор входа: ок")

    demo = InitPhase(2, 2)
    print("Состояний фазы:", len(demo.program))
    tape, head = run_tm(demo.program, "q_init_start", "$#11#1#")
    print("Пример: $ #11 #1 ->", house_after_init(tape, head), "| шагов: см. трассу")
