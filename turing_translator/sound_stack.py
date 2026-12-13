"""
sound_stack.py — стек вызовов sound-машины на ленте МТ.

Конвенция ленты:
    _ ... _ $ #s0 # ... #s(K-1) #T0 # ... #T(D-1) #ret # $ #...кадр f...# _ _
    └── скретч ──┘└─ дом ─┘          └─ стек растёт вправо ─┘

Контракт всех фаз: головка на '$' текущего кадра → головка на '$' текущего кадра.
Все размеры (K, D, индексы полей) — константы компиляции; счётчиков на ленте нет.
"""

# ─────────────────────────────────────────────────────────────
# Слой 1. Конвенции
# ─────────────────────────────────────────────────────────────

MARK  = '$'   # маркер начала кадра (тот же у дома и кадров стека)
SEP   = '#'   # разделитель полей
ONE   = '1'   # разряд унарной записи
CRUMB = 'x'   # хлебная крошка копировальных макросов
BLANK = '_'   # пустая клетка; первый BLANK правее стека = конец стека

ERROR_STATE = 'q_error'
ACCEPT_STATE = 'q_accept'


# ─────────────────────────────────────────────────────────────
# Слой 2. Геометрия кадра (чистые функции)
# ─────────────────────────────────────────────────────────────

# ─────────────────────────────────────────────────────────────
# Слой 2. Геометрия кадра (чистые функции)
# ─────────────────────────────────────────────────────────────

def _check(K, D):
    """Кадр обязан иметь хотя бы поле ret: K, D >= 0, но K+D+1 >= 1."""
    if K < 0 or D < 0:
        raise ValueError(f'negative K or D: K={K}, D={D}')


def frame_field_count(K, D):
    """Число полей кадра: K слотов + D темпов + ret."""
    _check(K, D)
    return K + D + 1


def slot_field(K, D, i):
    """Индекс поля слота s_i внутри кадра (0-based от маркера)."""
    _check(K, D)
    if not 0 <= i < K:
        raise IndexError(f'slot {i} out of range [0, {K})')
    return i


def temp_field(K, D, j):
    """Индекс поля темпа T_j внутри кадра."""
    _check(K, D)
    if not 0 <= j < D:
        raise IndexError(f'temp {j} out of range [0, {D})')
    return K + j


def ret_field(K, D):
    """Индекс поля ret внутри кадра — всегда последний."""
    _check(K, D)
    return K + D


def frame_offset(K_cur, D_cur, field_idx, direction, K_nb, D_nb, target_field):
    """
    Расстояние между позициями полей соседних кадров — число
    позиционных клеток ('#' и '$'), которые ступает навигационный
    макрос от текущей позиции (не считая её) до целевой (включая её).

    dist = (F_левого − i_левого) + (j_правого + 1)

    direction == +1: сосед правее; левый кадр — текущий,
                     i_левого = field_idx, j_правого = target_field.
    direction == -1: сосед левее; левый кадр — сосед,
                     i_левого = target_field, j_правого = field_idx.

    Инвариант симметрии: путь вправо (i→j) и обратно влево (j→i)
    стоит одинаково — это одна полоса ленты.

    Соглашение о позиции «на поле i»: головка стоит на клетке '#'
    слева от содержимого поля i; для поля 0 — на маркере '$'.
    Навигационный макрос считает И '#', И '$' позиционными клетками.
    """
    F_cur = frame_field_count(K_cur, D_cur)
    if not 0 <= field_idx < F_cur:
        raise IndexError(f'field_idx {field_idx} out of range [0, {F_cur})')
    F_nb = frame_field_count(K_nb, D_nb)
    if not 0 <= target_field < F_nb:
        raise IndexError(f'target_field {target_field} out of range [0, {F_nb})')
    if direction == +1:
        return (F_cur - field_idx) + (target_field + 1)
    if direction == -1:
        return (F_nb - target_field) + (field_idx + 1)
    raise ValueError(f'direction must be +1 or -1, got {direction}')


# ─────────────────────────────────────────────────────────────
# Инфраструктура: имена состояний и исполнитель (нужен всем слоям)
# ─────────────────────────────────────────────────────────────

_state_counters = {}

def new_state(prefix):
    """Уникальное имя состояния с данным префиксом."""
    n = _state_counters.get(prefix, 0)
    _state_counters[prefix] = n + 1
    return f'{prefix}_{n}'


HALT_STATES = frozenset({ERROR_STATE, ACCEPT_STATE})

def run_steps(program, entry, tape, head, max_steps=100000):
    """
    Исполнитель таблицы переходов.
    program: {(state, sym): (next_state, write, move)}, move ∈ {-1, 0, +1};
    write=None — не менять символ. Лента — dict {клетка: символ}.
    Остановка: состояние в HALT_STATES либо нет перехода для (state, sym).
    → (tape, head, state)
    """
    tape = dict(tape)
    state = entry
    for _ in range(max_steps):
        if state in HALT_STATES:
            return tape, head, state
        sym = tape.get(head, BLANK)
        rule = program.get((state, sym))
        if rule is None:
            return tape, head, state
        nxt, write, move = rule
        if write is not None:
            tape[head] = write
        head += move
        state = nxt
    raise RuntimeError('step limit exceeded')


# ─────────────────────────────────────────────────────────────
# Слой 3, часть 1. Навигация
# ─────────────────────────────────────────────────────────────

POSITIONAL = (MARK, SEP)              # клетки, которые считает навигация
CONTENT    = (ONE, CRUMB, BLANK)      # клетки-содержимое: проходятся молча

def move_fields(entry, direction, count, exit_state=None):
    """
    Универсальный навигационный макрос.

    Вход:  головка на позиционной клетке (SEP или MARK) — позиция поля.
    Действие: пройти `count` позиционных клеток в направлении direction.
        Счёт ведётся по SEP и MARK; '1', 'x' и '_' пересекаются как
        содержимое (включая дырки от стёртых единиц — навигация не
        зависит от того, оставляет ли стирание пустые клетки).
    Выход: exit_state, головка на целевой позиционной клетке.

    count == 0 — тождественный переход. direction ∈ {-1, +1}.

    Состояния u_k: 'головка на клетке, которая ещё не посчитана;
    осталось насчитать count−k позиционных'. Посадка в exit_state
    происходит переходом (последняя позиционная клетка → exit, move 0),
    поэтому сам exit_state правил не получает — компоновщик волен
    повесить на него входные правила следующей фазы.
    """
    if direction not in (-1, +1):
        raise ValueError(f'direction must be -1 or +1, got {direction}')
    if count < 0:
        raise ValueError(f'count must be >= 0, got {count}')
    if exit_state is None:
        exit_state = new_state('mvx')
    if count == 0:
        if exit_state == entry:
            return {}, exit_state
        program = {}
        for sym in POSITIONAL:
            program[(entry, sym)] = (exit_state, sym, 0)
        return program, exit_state

    program = {}
    u = [new_state('mv') for _ in range(count)]
    for sym in POSITIONAL:
        program[(entry, sym)] = (u[0], sym, direction)
    for k, st in enumerate(u):
        for sym in POSITIONAL:
            if k == count - 1:
                program[(st, sym)] = (exit_state, sym, 0)      # посадка
            else:
                program[(st, sym)] = (u[k + 1], sym, direction)
        for sym in CONTENT:
            program[(st, sym)] = (st, sym, direction)
    return program, exit_state


def go_to_field(entry, field_idx, exit_state=None):
    """
    Из позиции поля 0 (головка на MARK) в позицию поля field_idx
    текущего кадра. Внутри кадра между позициями полей a и b ровно
    |b − a| позиционных клеток — отдельная арифметика не нужна.
    → (program, exit): головка на позиции поля field_idx.
    """
    if field_idx < 0:
        raise IndexError(f'field_idx must be >= 0, got {field_idx}')
    return move_fields(entry, +1, field_idx, exit_state)


def move_rel(entry, from_field, to_field, exit_state=None):
    """
    Из позиции поля from_field в позицию поля to_field текущего кадра.
    → (program, exit)
    """
    dist = to_field - from_field
    return move_fields(entry, +1 if dist > 0 else -1, abs(dist), exit_state)


# ─────────────────────────────────────────────────────────────
# Слой 4. FrameEndPhase — запоминание границы кадра
# ─────────────────────────────────────────────────────────────

class FrameEndPhase:
    """
    Скан вправо до границы кадра; позиция границы запоминается
    в состоянии, к которому вернутся фазы наращивания/стирания.

    .__init__(K, D, exit_state)
    .program   — таблица переходов
    .entry     — входное состояние
    .boundary_state — состояние-позиция на границе (для CallPhase)
    """


# ─────────────────────────────────────────────────────────────
# Слой 5. CallPhase — рост стека вправо
# ─────────────────────────────────────────────────────────────

class CallPhase:
    """
    CALL i, f. Вход: головка на '$' вызывающего, вершины стека значений
    — в темпах. Выход: головка на '$' нового кадра (вход тела f).

    Подфазы:
      1. копирование n_args аргументов из темпов в слоты нового кадра
         (в порядке возрастания номеров; разделители нового кадра
         пишутся ПОСЛЕ копирования — приёмники не зависят от длин
         уже скопированных блоков);
      2. наращивание: MARK, разделители под K_f слотов, D_f пустых
         темпов, ret = i+1 через write_unary_const;
      3. передача управления: переход в entry тела f (подставляет
         компилятор через exit_state).

    .__init__(K_c, D_c, K_f, D_f, n_args, call_index, exit_state)
    .program, .entry
    """


# ─────────────────────────────────────────────────────────────
# Слой 6. RetPhase — стирание кадра + dispatch
# ─────────────────────────────────────────────────────────────

class RetCopyResult:
    """
    Скопировать T0 умирающего кадра в темп-приёмник вызывающего.
    Номер приёмника и смещение — константы точки вызова.
    ВАЖНО: выполняется ДО стирания кадра.

    .__init__(K_f, D_f, K_c, D_c, dst_temp, exit_state)
    """

class RetEraseFrame:
    """
    Затереть кадр целиком: слоты, темпы, ret и маркер '$'.
    После стирания 'скан влево до $' автоматически приземляется
    на кадр вызывающего — отдельного подъёма по стеку нет.

    .__init__(K_f, D_f, exit_state)
    """

class RetDispatch:
    """
    Читать ret (уже стёртый с ленты — значение знает компилятор):
    цикл 'съесть одну единицу — шаг по таблице', после i единиц —
    прыжок в continuations[i]. Неизвестное значение → q_error.

    .__init__(continuations: dict[int, str])
    .program, .entry
    """

def build_ret(K_f, D_f, K_c, D_c, dst_temp, continuations):
    """Собрать три подфазы в одну фазу RET с общим входом/выходом."""


# ─────────────────────────────────────────────────────────────
# Слой 7. Self-тесты
# ─────────────────────────────────────────────────────────────

def oracle_call(tape, head, K_c, D_c, K_f, D_f, n_args, call_index):
    """Питоновская симуляция CALL — оракул для сверки."""

def oracle_ret(tape, head, K_f, D_f, K_c, D_c, dst_temp, call_index):
    """Питоновская симуляция RET — оракул для сверки."""

def test_fixed_cases():
    """Одиночный CALL/RET; два кадра в стеке; n_args=0; ret=1..4."""

def test_random():
    """Случайные геометрии и значения; сверка машина ↔ оракул."""

def test_negative():
    """Dispatch по неизвестному ret; RET при пустом стеке → q_error,
    дом не повреждён."""

def test_layer2():
    # — счёт полей и индексы —
    assert frame_field_count(3, 2) == 6
    assert (slot_field(3, 2, 0), slot_field(3, 2, 2)) == (0, 2)
    assert (temp_field(3, 2, 0), temp_field(3, 2, 1)) == (3, 4)
    assert ret_field(3, 2) == 5

    # — симметрия: из A в поле b правого соседа столько же, сколько
    #   обратно из поля b соседа в A —
    for K1, D1 in [(1, 1), (3, 2), (0, 4), (5, 0)]:
        for K2, D2 in [(1, 0), (2, 2), (0, 1)]:
            F1, F2 = frame_field_count(K1, D1), frame_field_count(K2, D2)
            for a in range(F1):
                for b in range(F2):
                    assert frame_offset(K1, D1, a, +1, K2, D2, b) == \
                           frame_offset(K2, D2, b, -1, K1, D1, a)

    # — контрольный пример: main(K=1,D=1) → f(K=1,D=1) —
    #   из ret дома в s0 кадра f: (3−2) + (0+1) = 2
    assert frame_offset(1, 1, ret_field(1, 1), +1, 1, 1, slot_field(1, 1, 0)) == 2
    #   из T0 дома в T0 кадра f: (3−1) + (1+1) = 4
    assert frame_offset(1, 1, temp_field(1, 1, 0), +1, 1, 1, temp_field(1, 1, 0)) == 4

    # — негативные —
    for bad in (lambda: frame_field_count(-1, 0),
                lambda: slot_field(3, 2, 3),
                lambda: frame_offset(1, 1, 5, +1, 1, 1, 0),   # field_idx вне кадра
                lambda: frame_offset(1, 1, 0, 0, 1, 1, 0)):   # не направление
        try:
            bad(); assert False
        except (ValueError, IndexError):
            pass

    print('layer 2: ok')

# ─────────────────────────────────────────────────────────────
# Тесты части 1
# ─────────────────────────────────────────────────────────────

def make_frame(values):
    """Клетки кадра: MARK, содержимое полей, каждое поле закрывается SEP.
    values — длины блоков (слоты, темпы, ret); 0 = пустое поле (соседние SEP)."""
    cells = [MARK]
    for v in values:
        cells.extend([ONE] * v)
        cells.append(SEP)
    return cells

def tape_from_cells(cells):
    return {i: c for i, c in enumerate(cells) if c != BLANK}

def test_layer3_nav():
    # дом [1,1,1] + кадр f [2,0,1]; в f темп T0' пуст
    cells = make_frame([1, 1, 1]) + make_frame([2, 0, 1])
    tape = tape_from_cells(cells)
    # позиции: дом s0=0, T0=2, ret=4; f: s0'=7, T0'=10, ret'=11
    assert cells[0] == MARK and cells[2] == SEP and cells[4] == SEP
    assert cells[7] == MARK and cells[10] == SEP and cells[11] == SEP

    def run(prog, entry, head):
        _, h, _ = run_steps(prog, entry, tape, head)
        return h

    # межкадровые переходы — расстояния только из frame_offset
    prog, _ = move_fields('q0', +1, frame_offset(1, 1, 2, +1, 1, 1, 0))
    assert run(prog, 'q0', 4) == 7        # ret → s0'
    prog, _ = move_fields('q0', +1, frame_offset(1, 1, 1, +1, 1, 1, 1))
    assert run(prog, 'q0', 2) == 10       # T0 → T0' (T0' пуст)
    prog, _ = move_fields('q0', -1, frame_offset(1, 1, 2, -1, 1, 1, 2))
    assert run(prog, 'q0', 11) == 4       # ret' → ret
    prog, _ = move_fields('q0', -1, frame_offset(1, 1, 1, -1, 1, 1, 1))
    assert run(prog, 'q0', 10) == 2       # T0' → T0

    # внутрикадровые
    prog, _ = go_to_field('q0', 2)
    assert run(prog, 'q0', 7) == 11       # от MARK кадра f к ret'
    prog, _ = move_rel('q0', 0, 1)
    assert run(prog, 'q0', 7) == 10       # s0' → T0' через пустое поле
    prog, _ = move_rel('q0', 2, 2)
    assert run(prog, 'q0', 4) == 4        # тождественный переход

    # навигация сквозь дырку: стираем единицу в s0 дома
    holed = dict(tape)
    del holed[1]
    prog, _ = move_fields('q0', +1, 2)
    _, h, _ = run_steps(prog, 'q0', holed, 0)
    assert h == 4                          # s0 → ret, дырка пройдена

    print('layer 3 part 1 (navigation): ok')



if __name__ == '__main__':
#    test_fixed_cases()
#    test_random()
#    test_negative()
    test_layer2()
    test_layer3_nav()
    print('sound_stack: all tests passed')
