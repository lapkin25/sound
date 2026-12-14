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
DEAD  = '0'   # мёртвая клетка: поглощённая единица (пустой префикс поля)

ERROR_STATE = 'q_error'
ACCEPT_STATE = 'q_accept'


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
#        print(tape, state, head)
        if state in HALT_STATES:
            return tape, head, state
        sym = tape.get(head, BLANK)
        rule = program.get((state, sym))
        if rule is None:
            return tape, head, state
        nxt, write, move = rule
        if write is not None:
            if write == BLANK:
                tape.pop(head, None)          # стёртая клетка покидает словарь
            else:
                tape[head] = write
        head += move
        state = nxt
    raise RuntimeError('step limit exceeded')


# ─────────────────────────────────────────────────────────────
# Слой 3, часть 1. Навигация
# ─────────────────────────────────────────────────────────────

POSITIONAL = (MARK, SEP)              # клетки, которые считает навигация
CONTENT    = (ONE, DEAD, CRUMB, BLANK)      # клетки-содержимое: проходятся молча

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
        program = {}
        for sym in POSITIONAL:
            program[(entry, sym)] = (exit_state, None, 0)          # было: sym
        return program, exit_state

    program = {}
    u = [new_state('mv') for _ in range(count)]
    for sym in POSITIONAL:
        program[(entry, sym)] = (u[0], None, direction)            # было: sym
    for k, st in enumerate(u):
        for sym in POSITIONAL:
            program[(st, sym)] = ((exit_state, None, 0) if k == count - 1
                                  else (u[k + 1], None, direction))  # было: sym
        for sym in CONTENT:
            program[(st, sym)] = (st, None, direction)             # было: sym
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
# Слой 3, часть 2. Скан конца кадра и запись констант
# ─────────────────────────────────────────────────────────────

ALL_SYMS = (MARK, SEP, ONE, DEAD, CRUMB, BLANK)

def scan_right_to_frame_end(entry, exit_state=None):
    """
    Скан вправо до границы текущего кадра.

    Вход:  головка на MARK текущего кадра.
    Метод: движение по содержимому; на каждом SEP — двухсимвольная
        проверка правого соседа. Сосед MARK или BLANK → это SEP,
        закрывающий поле ret, то есть граница кадра. Сосед ONE, SEP
        или CRUMB → поле продолжается (SEP соседа — пустое поле).
    Выход: exit_state, головка на SEP границы (наращивание пишет
        новый кадр начиная с клетки справа от него).

    Не знает размеров: позиция границы зависит от длин блоков и
    статически не вычисляется — поэтому скан, а не move_fields.

    Защита: MARK, BLANK или CRUMB под walk — потеря границы или
    нарушение инварианта крошек → ERROR_STATE, а не тихая остановка.
    """
    if exit_state is None:
        exit_state = new_state('scx')
    walk = new_state('scw')
    peek = new_state('scp')
    program = {}
    program[(entry, MARK)] = (walk, None, +1)
    for sym in (SEP, ONE, DEAD, CRUMB, BLANK):    # контракт нарушен
        program[(entry, sym)] = (ERROR_STATE, sym, 0)
    program[(walk, ONE)] = (walk, None, +1)
    program[(walk, DEAD)] = (walk, None, +1)
    program[(walk, SEP)] = (peek, None, +1)
    for sym in (MARK, CRUMB, BLANK):              # граница потеряна
        program[(walk, sym)] = (ERROR_STATE, sym, 0)
    for sym in (MARK, BLANK):                     # граница найдена
        program[(peek, sym)] = (exit_state, sym, -1)
    for sym in (ONE, SEP, CRUMB):                 # поле продолжается
        program[(peek, sym)] = (walk, sym, 0)     # было: (walk, sym, +1)
    return program, exit_state


def write_cells(entry, cells, exit_state=None):
    """
    Запись последовательности символов cells, начиная с текущей клетки.
    Запись безусловная: символ пишется, что бы ни стояло в клетке.

    Два законных режима:
      * наращивание стека: клетки правее стека пусты, каждая запись
        идёт в BLANK — это основной путь CallPhase;
      * дозаполнение пустого поля существующего кадра: первая клетка
        — его закрывающий SEP, он перезаписывается, а в конце цепочки
        выписывается заново. Для n единиц передавайте
        write_cells(['1']*n + ['#']); при n == 0 — write_cells(['#']),
        что оставляет кадр без изменений.
    Выход: exit_state, головка на клетке справа от последней записанной.
    cells == [] — тождественный переход, головка на месте.
    """
    if exit_state is None:
        exit_state = new_state('wcx')
    if not cells:
        program = {}
        for sym in ALL_SYMS:
            program[(entry, sym)] = (exit_state, None, 0)   # было: (exit_state, sym, 0)
        return program, exit_state
    program = {}
    st = entry
    for k, sym in enumerate(cells):
        nxt = exit_state if k == len(cells) - 1 else new_state('wc')
        for cur in ALL_SYMS:                      # пишем, не глядя
            program[(st, cur)] = (nxt, sym, +1)
        st = nxt
    return program, exit_state


def write_unary_const(entry, n, exit_state=None):
    """
    Записать n единиц, начиная с текущей клетки; головка уходит на
    клетку правее последней единицы. n == 0 — тождественный переход.

    ВНИМАНИЕ: закрывающий SEP в запись не входит. При наращивании его
    дописывает следующий write_cells; при дозаполнении пустого поля
    собирайте цепочку как write_cells(['1']*n + ['#']) — иначе
    перезаписанный закрывающий SEP останется невосстановленным.
    """
    return write_cells(entry, [ONE] * n, exit_state)


# ─────────────────────────────────────────────────────────────
# Слой 3, часть 3. Затирание диапазона
# ─────────────────────────────────────────────────────────────

def erase_range(entry, stops=(MARK, BLANK), erase_first=True, exit_state=None):
    """
    Затирание диапазона вправо.

    Вход:  головка на первой клетке диапазона.
    Действие: клетки правее (включая стартовую при erase_first=True)
        заполняются BLANK — содержимое, разделители и крошки без
        разбора; скан останавливается на первом символе из stops,
        его не трогает и приземляется на нём (move 0, новых правил
        у exit_state нет — компоновка фаз как у навигации).

    stops — символы-границы. По умолчанию (MARK, BLANK): затир
        умирающего кадра останавливается на '$' вызывающего или на
        пустоте за стеком — вызывающий кадр не тронут, а «скан влево
        до '$'» в RetPhase после этого приземляется на него без
        отдельного подъёма по стеку.

    erase_first=True затирает и стартовую клетку: RetEraseFrame
        уничтожает и '$' умирающего кадра. erase_first=False
        сохраняет стартовую клетку — так стирают содержимое одного
        поля, начиная с первой единицы и останавливаясь на '#'.

    Старт на BLANK при BLANK в stops — тождественный переход:
        затирать нечего, граница уже под головкой.
    """
    if exit_state is None:
        exit_state = new_state('erx')
    program = {}
    if erase_first:
        walk = new_state('er')
        for sym in ALL_SYMS:
            if sym == BLANK and BLANK in stops:
                program[(entry, sym)] = (exit_state, None, 0)
            else:
                # стартовая клетка затирается, даже если она в stops
                w = None if sym == BLANK else BLANK
                program[(entry, sym)] = (walk, w, +1)
        st = walk
    else:
        st = entry
    for sym in ALL_SYMS:
        if sym in stops:
            program[(st, sym)] = (exit_state, None, 0)
        else:
            w = None if sym == BLANK else BLANK
            program[(st, sym)] = (st, w, +1)
    return program, exit_state



# ─────────────────────────────────────────────────────────────
# Слой 3, часть 4. Копирование блока крошкой
# ─────────────────────────────────────────────────────────────

def copy_block_with_crumb(entry, exit_state=None):
    """
    Копирование унарного блока-источника в конец стека.

    Вход:  головка на позиционной клетке слева от содержимого
        поля-источника (SEP, а для поля 0 — MARK).
    Действие: цикл «приписать одну единицу в конец стека, вернуться
        к крошке, продвинуть крошку на клетку вправо». Крошка 'x'
        движется по блоку источника слева направо и каждый раз
        восстанавливает единицу под собой: в каждый момент блок цел,
        ровно одна его клетка помечена 'x' вместо '1'.
    Выход: exit_state, головка на исходной позиционной клетке.
        Лента отличается от входной только приписанными за стеком
        единицами — ровно столько, сколько единиц в источнике.

    Приёмник — конец стека (первая BLANK правее): единственная
    безопасная точка вставки. Вставка единицы внутрь кадра сдвинула
    бы его разделители и сломала статические смещения, поэтому
    приёмник всегда «хвост» стека: последовательные вызовы макроса
    наращивают его по единице, прежние копии не задеваются.

    Пустой источник: копий ноль, лента не меняется.

    Инварианты к запуску:
      * на ленте ровно одна крошка — своя (компоновщик не запускает
        копирование при живой чужой);
      * в стеке нет дыр (стёртых единиц внутри полей) — скан конца
        стека ведётся по символам, дыра читалась бы как конец стека;
      * источник лежит в верхнем кадре (правее границы — только
        наращиваемый хвост).
    """
    if exit_state is None:
        exit_state = new_state('cpy')
    probe       = new_state('cp')
    go_end      = new_state('ce')
    go_back     = new_state('cb')
    advance     = new_state('ca')
    check_next  = new_state('cc')
    return_home = new_state('cr')

    program = {}

    # вход: с позиционной клетки шаг вправо на содержимое источника
    for sym in (MARK, SEP):
        program[(entry, sym)] = (probe, None, +1)
    for sym in (ONE, DEAD, CRUMB, BLANK):    # контракт нарушен
        program[(entry, sym)] = (ERROR_STATE, sym, 0)

    # probe: первая клетка содержимого источника
    program[(probe, ONE)] = (go_end, CRUMB, +1)   # пометить и в путь
    for sym in (SEP, BLANK):                      # пустой источник
        program[(probe, sym)] = (exit_state, None, -1)
    program[(probe, DEAD)] = (probe, None, +1)    # мёртвый префикс
    for sym in (MARK, CRUMB):
        program[(probe, sym)] = (ERROR_STATE, sym, 0)

    # go_end: вправо до конца стека (первая BLANK)
    for sym in (ONE, SEP, MARK, CRUMB, DEAD):
        program[(go_end, sym)] = (go_end, None, +1)
    program[(go_end, BLANK)] = (go_back, ONE, -1) # приписать единицу

    # go_back: влево до своей крошки
    for sym in (ONE, SEP, MARK, DEAD):
        program[(go_back, sym)] = (go_back, None, -1)
    program[(go_back, CRUMB)] = (advance, None, 0)
    program[(go_back, BLANK)] = (ERROR_STATE, BLANK, 0)

    # advance: восстановить единицу под крошкой, шаг вправо
    program[(advance, CRUMB)] = (check_next, ONE, +1)
    for sym in ALL_SYMS:
        if sym != CRUMB:
            program[(advance, sym)] = (ERROR_STATE, sym, 0)

    # check_next: клетка правее восстановленной единицы
    program[(check_next, ONE)] = (go_end, CRUMB, 0)      # цикл продолжается
    program[(check_next, SEP)] = (return_home, None, -1) # блок кончился
    for sym in (MARK, CRUMB, BLANK):
        program[(check_next, sym)] = (ERROR_STATE, sym, 0)

    # return_home: влево по единицам блока к позиционной клетке
    program[(return_home, ONE)] = (return_home, None, -1)
    program[(return_home, DEAD)] = (return_home, None, -1)
    for sym in (SEP, MARK):
        program[(return_home, sym)] = (exit_state, None, 0)
    for sym in (CRUMB, BLANK):
        program[(return_home, sym)] = (ERROR_STATE, sym, 0)

    return program, exit_state




# ─────────────────────────────────────────────────────────────
# Слой 3.5. Макросы поля: затир и копия (M1)
# ─────────────────────────────────────────────────────────────

def erase_field_content(entry, K, D, field_idx, exit_state=None):
    """
    Затир содержимого поля: ONE → DEAD внутри одного поля кадра.

    Вход/выход: головка на MARK кадра (контракт фаз).
    Действие: от MARK пройти field_idx позиционных клеток к якорю поля,
        шагнуть на содержимое; по содержимому ONE → DEAD до закрывающего
        SEP; вернуться сканом влево до MARK кадра.
    Пустое или мёртвое поле — тождественный путь.
    """
    if exit_state is None:
        exit_state = new_state('efx')
    _check(K, D)
    F = K + D + 1
    if not 0 <= field_idx < F:
        raise IndexError(f'field_idx {field_idx} out of range [0, {F})')
    program = {}

    mv, cur = move_fields(entry, +1, field_idx)
    program.update(mv)

    # шаг с якоря на содержимое
    step = new_state('efs')
    walk = new_state('efw')
    slm_in = new_state('efl')                 # вход скана влево до MARK
    anchor_sym = MARK if field_idx == 0 else SEP
    program[(cur, anchor_sym)] = (step, None, +1)
    for sym in ALL_SYMS:
        if sym != anchor_sym:
            program[(cur, sym)] = (ERROR_STATE, sym, 0)

    program[(step, ONE)] = (walk, DEAD, +1)
    program[(step, DEAD)] = (walk, DEAD, +1)
    program[(step, SEP)] = (slm_in, None, 0)   # пустое поле
    program[(walk, ONE)] = (walk, DEAD, +1)
    program[(walk, DEAD)] = (walk, DEAD, +1)
    program[(walk, SEP)] = (slm_in, None, 0)
    for sym in (MARK, CRUMB, BLANK):
        program[(step, sym)] = (ERROR_STATE, sym, 0)
        program[(walk, sym)] = (ERROR_STATE, sym, 0)

    sl, slx = scan_left_to_mark(slm_in, exit_state)
    program.update(sl)
    return program, exit_state


def copy_field_to_field(entry, K, D, src, dst, exit_state=None):
    """
    Копирование единиц из поля src в поле dst одного кадра.

    Вход/выход: головка на MARK кадра. К концу макроса крошек нет.

    Источник: содержимое поля src (DEAD* ONE*); копируются только
        единицы, мёртвый префикс пропускается. Приёмник: единицы
        вставляются риплом перед закрывающим SEP поля dst — мёртвый
        префикс и прежние единицы приёмника не трогаются.
    Пустой источник (сразу SEP или только DEAD) — тождественный путь.
    src == dst → ValueError.

    Цикл по единицам источника (крошка 'x' помечает текущую единицу):
      скан влево до MARK → move_fields(+1, dst) → скан вправо до
      закрывающего SEP приёмника → insert_unit → скан влево до крошки
      (уникальна на всей ленте; при src > dst крошка едет риплом вправо
      вместе со стеком) → восстановление ONE → следующая крошка.
    """
    _check(K, D)
    F = K + D + 1
    for name, v in (('src', src), ('dst', dst)):
        if not 0 <= v < F:
            raise IndexError(f'{name} {v} out of range [0, {F})')
    if src == dst:
        raise ValueError(f'copy_field_to_field: src == dst ({src})')
    if exit_state is None:
        exit_state = new_state('cfx')

    program = {}

    # подъём к якорю источника
    mv0, at0 = move_fields(entry, +1, src)
    program.update(mv0)

    # шаг на содержимое источника
    step = new_state('c2f_step')
    skip = new_state('c2f_skip')
    home = new_state('c2f_home')
    anchor_sym = MARK if src == 0 else SEP
    program[(at0, anchor_sym)] = (step, None, +1)
    for sym in ALL_SYMS:
        if sym != anchor_sym:
            program[(at0, sym)] = (ERROR_STATE, sym, 0)

    # вход скана влево до MARK — определяется до первого использования
    l2m_in = new_state('c2f_l2m')
    sl1, sl1x = scan_left_to_mark(l2m_in)
    program.update(sl1)

    program[(step, DEAD)] = (skip, None, +1)    # мёртвый префикс
    program[(step, ONE)] = (l2m_in, CRUMB, 0)   # посадка крошки → скан влево
    program[(step, SEP)] = (home, None, 0)      # пусто без префикса
    program[(step, MARK)] = (ERROR_STATE, MARK, 0)
    program[(step, CRUMB)] = (ERROR_STATE, CRUMB, 0)
    program[(step, BLANK)] = (ERROR_STATE, BLANK, 0)

    program[(skip, DEAD)] = (skip, None, +1)
    program[(skip, ONE)] = (l2m_in, CRUMB, 0)
    program[(skip, SEP)] = (home, None, 0)      # префикс без единиц
    program[(skip, MARK)] = (ERROR_STATE, MARK, 0)
    program[(skip, CRUMB)] = (ERROR_STATE, CRUMB, 0)
    program[(skip, BLANK)] = (ERROR_STATE, BLANK, 0)

    # home: скан влево до MARK — тождественный выход
    sl0, _ = scan_left_to_mark(home, exit_state)
    program.update(sl0)

    # --- основной цикл: навигация к приёмнику и вставка ----------------
    mv1, atd = move_fields(sl1x, +1, dst)
    program.update(mv1)
    nav = new_state('c2f_nav')
    d_anchor_sym = MARK if dst == 0 else SEP
    program[(atd, d_anchor_sym)] = (nav, None, +1)
    for sym in ALL_SYMS:
        if sym != d_anchor_sym:
            program[(atd, sym)] = (ERROR_STATE, sym, 0)
    program[(nav, ONE)] = (nav, None, +1)
    program[(nav, DEAD)] = (nav, None, +1)
    ins_entry = new_state('c2f_ins')
    program[(nav, SEP)] = (ins_entry, None, 0)
    for sym in (MARK, CRUMB, BLANK):
        program[(nav, sym)] = (ERROR_STATE, sym, 0)

    # рипл-вставка одной единицы в приёмник
    ret_state = new_state('c2f_ret')
    insert_unit(program, ins_entry, ret_state)

    # скан влево до крошки (при src > dst крошка уехала вправо)
    found = new_state('c2f_found')
    for sym in (ONE, SEP, MARK, DEAD):
        program[(ret_state, sym)] = (ret_state, sym, -1)
    program[(ret_state, CRUMB)] = (found, None, 0)
    program[(ret_state, BLANK)] = (ERROR_STATE, BLANK, 0)

    # восстановление ONE под крошкой и шаг к следующей единице
    nxt = new_state('c2f_nxt')
    program[(found, CRUMB)] = (nxt, ONE, +1)
    program[(nxt, ONE)] = (l2m_in, CRUMB, 0)    # следующая крошка → l2m
    exh = new_state('c2f_exh')
    program[(nxt, SEP)] = (exh, None, 0)        # источник исчерпан
    for sym in (MARK, DEAD, CRUMB, BLANK):
        program[(nxt, sym)] = (ERROR_STATE, sym, 0)

    # выход: скан влево до MARK кадра
    sl2, _ = scan_left_to_mark(exh, exit_state)
    program.update(sl2)

    return program, exit_state


# ─────────────────────────────────────────────────────────────
# Слой 4. FrameEndPhase — запоминание границы кадра
# ─────────────────────────────────────────────────────────────

class FrameEndPhase:
    """
    Скан вправо до границы кадра; граница запоминается в состоянии.

    Уточнение к скелету: запоминание действует только на время
    немедленного продолжения — позиция границы зависит от длин
    полей, и вернуться в boundary_state позже можно лишь повторным
    сканом (так и будет внутри цикла CALL: одна итерация — один скан).
    """
    def __init__(self, entry=None, exit_state=None):
        if entry is None:
            entry = new_state('fe')
        self.entry = entry
        self.program, self.boundary_state = \
            scan_right_to_frame_end(entry, exit_state)




# ─────────────────────────────────────────────────────────────
# Слой 5, часть 0. Аппенд-макросы наращивания
# ─────────────────────────────────────────────────────────────

def append_sep(entry, exit_state=None):
    """Дописать '#' в конец стека. Вход: любая клетка стека.
    Выход: exit_state, головка на свежем SEP."""
    if exit_state is None:
        exit_state = new_state('asx')
    walk = new_state('asw')
    program = {}
    for sym in (MARK, SEP, ONE, CRUMB, DEAD):
        program[(entry, sym)] = (walk, None, +1)
    program[(entry, BLANK)] = (ERROR_STATE, BLANK, 0)   # вход вне стека
    for sym in (MARK, SEP, ONE, CRUMB, DEAD):
        program[(walk, sym)] = (walk, None, +1)
    program[(walk, BLANK)] = (exit_state, SEP, 0)
    return program, exit_state


def scan_left_to_mark(entry, exit_state=None):
    """Вернуться к маркеру нарастающего кадра: первый '$' слева.
    Нарастающий кадр содержит ровно один свой '$', двусмысленности нет."""
    if exit_state is None:
        exit_state = new_state('slx')
    walk = new_state('slw')
    program = {}
    program[(entry, MARK)] = (exit_state, None, 0)      # уже на месте
    for sym in (SEP, ONE, DEAD, CRUMB):
        program[(entry, sym)] = (walk, None, -1)
    program[(entry, BLANK)] = (ERROR_STATE, BLANK, 0)
    for sym in (SEP, ONE, DEAD, CRUMB):
        program[(walk, sym)] = (walk, None, -1)
    program[(walk, MARK)] = (exit_state, None, 0)
    program[(walk, BLANK)] = (ERROR_STATE, BLANK, 0)    # дыра в стеке
    return program, exit_state


def append_mark(entry, exit_state=None):
    """Пройти до конца стека и записать там '$' нового кадра.
    Головка остаётся на новом MARK."""
    if exit_state is None:
        exit_state = new_state('amx')
    walk = new_state('amw')
    program = {}
    for sym in (MARK, SEP, ONE, CRUMB, DEAD):
        program[(entry, sym)] = (walk, None, +1)
    program[(entry, BLANK)] = (ERROR_STATE, BLANK, 0)
    for sym in (MARK, SEP, ONE, CRUMB, DEAD):
        program[(walk, sym)] = (walk, None, +1)
    program[(walk, BLANK)] = (exit_state, MARK, 0)
    return program, exit_state



# ─────────────────────────────────────────────────────────────
# Слой 5. CallPhase — рост стека вправо
# ─────────────────────────────────────────────────────────────

def _wire(program, from_state, rules):
    """Прошить переходы с проверкой конфликтов на этапе сборки."""
    for sym, rule in rules.items():
        assert (from_state, sym) not in program, \
            f'конфликт правил: {(from_state, sym)}'
        program[(from_state, sym)] = rule


class CallPhase:
    """
    CALL i, f. Вход: головка на '$' вызывающего; аргументы лежат
    в темпах T_0..T_{n_args-1} вызывающего. Выход: головка на '$'
    нового кадра (компилятор ставит exit_state = вход тела f).

    Порядок сборки нового кадра (наращивание всегда в конец стека):
      MARK  [копия T_0  SEP] ...   K_f слотов; слот без аргумента —
        только SEP; аргумент слота i берётся из темпа T_i вызывающего
      SEP × D_f                    пустые темпы
      1^(i+1) SEP                  адрес возврата = call_index + 1
    затем посадка на новый MARK: move_fields(−1, F_f).

    MARK пишется первым: копировальный макрос ищет конец стека,
    скелет обязан стоять на его месте до первой копии. Разделители
    пишутся по одному после каждой копии — вставка «задним числом»
    между блоками переменной длины статически не считается.
    Возврат к следующему источнику: scan_left_to_mark до растущего
    MARK, затем move_fields(−1, F_c − g + 1) к позиции темпа g
    (все счётчики — константы компиляции).
    """
    def __init__(self, K_c, D_c, K_f, D_f, n_args, call_index, exit_state=None):
        if exit_state is None:
            exit_state = new_state('cal')
        assert 0 <= n_args <= K_f, f'n_args={n_args} вне [0, {K_f}]'
        assert n_args <= D_c, f'n_args={n_args} > темпов D_c={D_c}'
        assert call_index >= 0
        F_c = frame_field_count(K_c, D_c)
        F_f = frame_field_count(K_f, D_f)
        program = {}

        # контракт входа: только '$'
        entry = new_state('cle')
        guard = new_state('clg')
        _wire(program, entry, {MARK: (guard, None, 0),
                               SEP: (ERROR_STATE, SEP, 0),
                               ONE: (ERROR_STATE, ONE, 0),
                               CRUMB: (ERROR_STATE, CRUMB, 0),
                               DEAD: (ERROR_STATE, DEAD, 0),
                               BLANK: (ERROR_STATE, BLANK, 0)})

        # подфаза 0: до конца стека, MARK нового кадра
        p_am, cur = append_mark(guard)
        program.update(p_am)                       # cur: на новом MARK

        # подфаза 1: слоты
        for i in range(K_f):
            if i < n_args:
                g = temp_field(K_c, D_c, i)        # источник — темп T_i
                mv, mvx = move_fields(cur, -1, F_c - g + 1)
                program.update(mv)
                cp, cpx = copy_block_with_crumb(mvx)
                program.update(cp)
                ap, apx = append_sep(cpx)          # SEP сразу за копией
                program.update(ap)
                sl, slx = scan_left_to_mark(apx)   # назад к растущему MARK
                program.update(sl)
                cur = slx
            else:
                ap, apx = append_sep(cur)          # пустой слот
                program.update(ap)
                cur = apx

        # подфаза 2: D_f пустых темпов
        for _ in range(D_f):
            ap, apx = append_sep(cur)
            program.update(ap)
            cur = apx

        # подфаза 3: ret = i+1 единиц и закрывающий SEP — в конец стека.
        # Позиция головки зависит от последнего элемента скелета:
        # scan_left_to_mark оставляет её на MARK растущего кадра,
        # append_sep — на последнем SEP. В обоих случаях идём вправо
        # до первой BLANK (walk, а не один шаг) и пишем ret там.
        rw_walk = new_state('clw')
        for sym in (MARK, SEP, ONE, CRUMB, DEAD):
            _wire(program, cur, {sym: (rw_walk, None, +1)})
        _wire(program, cur, {BLANK: (ERROR_STATE, BLANK, 0)})
        for sym in (MARK, SEP, ONE, CRUMB, DEAD):
            _wire(program, rw_walk, {sym: (rw_walk, None, +1)})
        rw = new_state('clr')
        _wire(program, rw_walk, {BLANK: (rw, None, 0)})   # конец стека: писать здесь
        wr, wrx = write_cells(rw, [ONE] * (call_index + 1) + [SEP])
        program.update(wr)

        # шаг влево за закрывающий SEP и посадка на новый MARK
        back = new_state('clb')
        _wire(program, wrx, {BLANK: (back, None, -1)})
        mv2, mv2x = move_fields(back, -1, F_f)
        program.update(mv2)
        _wire(program, mv2x, {MARK: (exit_state, None, 0)})

        self.entry = entry
        self.program = program
        self.exit_state = exit_state


# ─────────────────────────────────────────────────────────────
# Слой 6. RetPhase — стирание кадра + dispatch
# ─────────────────────────────────────────────────────────────

def insert_unit(program, entry, exit_state):
    """
    Рипл-вставка: удлинить поле-приёмник на одну единицу.

    Вход:  головка на закрывающем SEP приёмника.
    Действие: в текущую клетку пишется ONE, старый SEP «несётся» вправо:
        на каждом шаге головка читает клетку, записывает несомый символ
        и забирает прочитанное как новое несомое. Несомые: ONE, SEP, MARK,
        CRUMB. Первый BLANK завершает перенос — в него пишется последний
        несомый символ, стек удлиняется на клетку.
    Выход: exit_state, головка на последней записанной клетке.
    """
    carry = {}
    for sym in (ONE, SEP, MARK, CRUMB, DEAD):
        carry[sym] = new_state('ins_carry_' + sym)


    # вход: под головкой SEP; пишем ONE, SEP несём вправо
    program[(entry, SEP)] = (carry[SEP], ONE, +1)

    for carried, c_state in carry.items():
        for read in (ONE, SEP, MARK, CRUMB, DEAD):
            program[(c_state, read)] = (carry[read], carried, +1)
        program[(c_state, BLANK)] = (exit_state, carried, 0)  # конец стека


class RetCopyResult:
    """
    Копирование результата умирающего кадра в темп вызывающего.
    Этапы:
      1) MARK умирающего -> якорь T0 умирающего;
      2) крошка на первую единицу; пустое T0 -> немедленный выход;
      3) цикл по единицам: якорь T0 -> якорь приёмника -> скан до
         закрывающего SEP -> insert_unit -> возврат к крошке;
      4) восстановление ONE под крошкой и шаг к следующей единице;
      5) источник исчерпан: скан влево до MARK умирающего;
      6) передача управления: (., MARK) -> (exit_state, None, 0).
    """

    def __init__(self, K_f, D_f, K_c, D_c, dst_temp, exit_state):
        t0_pos = temp_field(K_f, D_f, 0)
        dst_pos = temp_field(K_c, D_c, dst_temp)
        self.program = {}
        self.entry = new_state('rcr')

        # --- этап 1: MARK умирающего -> якорь T0
        mv_t0, at_t0 = move_fields(self.entry, +1, t0_pos)
        self.program.update(mv_t0)

        # --- этап 2: посадка крошки; пустое T0 -> скан влево до MARK и выход
        first_unit = new_state('rcr_first')
        self.program[(at_t0, SEP)] = (first_unit, None, +1)
        if t0_pos == 0:      # якорь T0 — сам MARK (K_f == 0)
            self.program[(at_t0, MARK)] = (first_unit, None, +1)
        empty_scan = new_state('rcr_empty')
        self.program[(first_unit, SEP)] = (empty_scan, None, -1)   # T0 пуст
        self.program[(first_unit, DEAD)] = (first_unit, None, +1)  # мёртвый префикс
        self.program[(empty_scan, ONE)] = (empty_scan, ONE, -1)
        self.program[(empty_scan, SEP)] = (empty_scan, SEP, -1)
        self.program[(empty_scan, DEAD)] = (empty_scan, DEAD, -1)
        self.program[(empty_scan, MARK)] = (exit_state, None, 0)

        loop = new_state('rcr_loop')            # головка на крошке
        self.program[(first_unit, ONE)] = (loop, CRUMB, 0)

        # --- этап 3a: от крошки влево по единицам до якоря T0
        to_anchor = new_state('rcr_to_anchor')
        self.program[(loop, CRUMB)] = (to_anchor, None, -1)
        self.program[(to_anchor, ONE)] = (to_anchor, ONE, -1)
        self.program[(to_anchor, DEAD)] = (to_anchor, DEAD, -1)
        at_anchor = new_state('rcr_at_anchor')  # головка на якоре T0
        self.program[(to_anchor, SEP)] = (at_anchor, None, 0)
        if t0_pos == 0:      # якорь T0 — сам MARK (K_f == 0)
            self.program[(to_anchor, MARK)] = (at_anchor, None, 0)

        # --- этап 3b: якорь T0 -> якорь приёмника. Смещение статично:
        #     рипл не меняет числа позиционных клеток, только их позиции
        mv_dst, at_dst = move_fields(
            at_anchor, -1,
            frame_offset(K_f, D_f, t0_pos, -1, K_c, D_c, dst_pos))
        self.program.update(mv_dst)

        # --- этап 3c: скан вправо по содержимому приёмника до SEP
        scan_dst = new_state('rcr_scan_dst')
        self.program[(at_dst, SEP)] = (scan_dst, None, +1)
        if dst_pos == 0:     # якорь приёмника — сам MARK (K_c == 0)
            self.program[(at_dst, MARK)] = (scan_dst, None, +1)
        self.program[(scan_dst, ONE)] = (scan_dst, ONE, +1)
        self.program[(scan_dst, DEAD)] = (scan_dst, DEAD, +1)
        ins_entry = new_state('rcr_ins')
        self.program[(scan_dst, SEP)] = (ins_entry, None, 0)

        # --- этап 3d: рипл-вставка; выход — на последней записанной клетке
        ret_state = new_state('rcr_ret')
        insert_unit(self.program, ins_entry, ret_state)

        # --- этап 3e: скан влево до крошки (уехала на клетку вправо)
        self.program[(ret_state, ONE)] = (ret_state, ONE, -1)
        self.program[(ret_state, SEP)] = (ret_state, SEP, -1)
        self.program[(ret_state, DEAD)] = (ret_state, DEAD, -1)
        found = new_state('rcr_found')          # головка на крошке
        self.program[(ret_state, CRUMB)] = (found, None, 0)

        # --- этап 4: восстановить ONE под крошкой и шагнуть вправо
        step_next = new_state('rcr_next')
        self.program[(found, CRUMB)] = (step_next, ONE, +1)
        self.program[(step_next, ONE)] = (loop, CRUMB, 0)      # след. единица
        exh = new_state('rcr_done')                             # источник исчерпан
        self.program[(step_next, SEP)] = (exh, None, 0)
        self.program[(step_next, MARK)] = (exh, None, 0)
        self.program[(step_next, DEAD)] = (ERROR_STATE, DEAD, 0)

        # --- этап 5: скан влево до MARK умирающего (не по смещению —
        #     все абсолютные позиции правее точки вставки уже сдвинулись)
        self.program[(exh, ONE)] = (exh, ONE, -1)
        self.program[(exh, SEP)] = (exh, SEP, -1)
        self.program[(exh, DEAD)] = (exh, DEAD, -1)

        # --- этап 6: передача управления — контракт фазы: головка на MARK
        self.program[(exh, MARK)] = (exit_state, None, 0)

        self.exit_state = exit_state


class RetEraseFrame:
    """
    Затереть кадр целиком: слоты, темпы, ret и маркер '$'.
    После стирания 'скан влево до $' автоматически приземляется
    на кадр вызывающего — отдельного подъёма по стеку нет.
    """
    def __init__(self, K_f, D_f, exit_state=None):
        _check(K_f, D_f)
        if exit_state is None:
            exit_state = new_state('ref')

        entry = new_state('ree')
        guard = new_state('reg')
        program = {}

        # контракт входа: только '$' умирающего кадра
        _wire(program, entry, {MARK: (guard, None, 0),
                               SEP: (ERROR_STATE, SEP, 0),
                               ONE: (ERROR_STATE, ONE, 0),
                               CRUMB: (ERROR_STATE, CRUMB, 0),
                               DEAD: (ERROR_STATE, DEAD, 0),
                               BLANK: (ERROR_STATE, BLANK, 0)})

        # Затир кадра целиком. Кадр умирающий — верхний, поэтому скан
        # останавливается на '$' вызывающего; отдельный подъём по стеку
        # не нужен. K_f, D_f затиру не нужны (скан, а не move_fields),
        # оставлены в сигнатуре для единообразия фаз.
        p_er, self.exit_state = erase_range(
            guard, stops=(MARK, BLANK), erase_first=True,
            exit_state=exit_state)
        program.update(p_er)

        self.entry = entry
        self.program = program


class RetDispatch:
    """
    Диспетч по значению ret — читает поле ret ДО затирания кадра.

    Вход:  головка на '$' умирающего кадра.
    Метод: move_fields(+1, ret_field) к якорю поля ret, шаг на
        содержимое, цепочка состояний d_0..d_M считает единицы;
        на закрывающем SEP ветка i: move_fields(-1, F) назад к '$'
        умирающего, затем свой затир кадра и свой скан влево сквозь
        пустоту до '$' вызывающего — выход в continuations[i].
        Неизвестное значение ret → q_error.
    Выход: continuations[i], головка на '$' вызывающего кадра.
    """
    def __init__(self, K_f, D_f, continuations):
        self.program = {}
        self.entry = new_state('rd')
        self.exit_states = {}

        r_idx = ret_field(K_f, D_f)
        F = frame_field_count(K_f, D_f)

        # вход: только '$' умирающего
        for sym in (ONE, DEAD, CRUMB, BLANK):
            self.program[(self.entry, sym)] = (ERROR_STATE, sym, 0)

        # от '$' умирающего к якорю поля ret (статичное смещение:
        # риплы не меняют числа позиционных клеток)
        mv, at_anchor = move_fields(self.entry, +1, r_idx)
        self.program.update(mv)

        M = max(continuations) if continuations else 0
        states = [new_state('rd_c') for _ in range(M + 1)]

        # шаг с якоря на первое содержимое поля ret
        anchor_sym = MARK if r_idx == 0 else SEP
        self.program[(at_anchor, anchor_sym)] = (states[0], None, +1)

        for i, st in enumerate(states):
            # st: головка на клетке содержимого ret (ONE или закрывающий SEP)
            if i < M:
                self.program[(st, ONE)] = (states[i + 1], None, +1)
            else:
                self.program[(st, ONE)] = (ERROR_STATE, ONE, 0)
            for sym in (MARK, DEAD, CRUMB, BLANK):
                self.program[(st, sym)] = (ERROR_STATE, sym, 0)

            if i in continuations:
                # ветка значения i: назад к '$' умирающего
                b = new_state('rd_b')
                self.program[(st, SEP)] = (b, None, 0)
                mvb, at_mark = move_fields(b, -1, F)
                self.program.update(mvb)

                # каждой ветке — свой затир и свой скан сквозь пустоту
                er = RetEraseFrame(K_f, D_f, exit_state=new_state('rd_er'))
                self.program.update(er.program)
                # предохранитель: слева от '$' умирающего обязана быть
                # часть стека (вызывающий). Пустота → стек пуст, кадр
                # единственный: затирать нечего — q_error, лента нетронута
                fuse = new_state('rd_fs')
                fuse_l = new_state('rd_fsl')
                self.program[(at_mark, MARK)] = (fuse, None, 0)
                self.program[(fuse, MARK)] = (fuse_l, None, -1)
                for fsym in (ONE, DEAD, SEP, CRUMB):
                    self.program[(fuse_l, fsym)] = (er.entry, fsym, +1)
                self.program[(fuse_l, BLANK)] = (ERROR_STATE, BLANK, 0)

                walk = new_state('rd_sw')
                self.program[(er.exit_state, BLANK)] = (walk, None, -1)
                self.program[(walk, BLANK)] = (walk, None, -1)
                self.program[(walk, SEP)] = (walk, None, -1)
                self.program[(walk, ONE)] = (walk, None, -1)
                self.program[(walk, DEAD)] = (walk, None, -1)
                self.program[(walk, MARK)] = (continuations[i], None, 0)
                self.exit_states[i] = continuations[i]
            else:
                self.program[(st, SEP)] = (ERROR_STATE, SEP, 0)


def build_ret(K_f, D_f, K_c, D_c, dst_temp, continuations):
    """Собрать фазу RET: копирование -> dispatch (читает ret до затира),
    ветки значений сами затирают кадр и выходят на '$' вызывающего."""
    if D_f > 0:                      # вызов с результатом
        assert dst_temp < D_c, f'dst_temp {dst_temp} >= D_c={D_c}'
        copy_phase = RetCopyResult(K_f, D_f, K_c, D_c, dst_temp, 'copy_done')
    else:                            # void: сразу dispatch
        copy_phase = None

    dispatch_phase = RetDispatch(K_f, D_f, continuations)

    program = {}
    if copy_phase is not None:
        program.update(copy_phase.program)
        # копирование выходит на MARK умирающего — на вход dispatch
        program[(copy_phase.exit_state, MARK)] = (dispatch_phase.entry, None, 0)
        entry = copy_phase.entry
    else:
        entry = dispatch_phase.entry
    program.update(dispatch_phase.program)

    class RetPhase:
        def __init__(self, program, entry):
            self.program = program
            self.entry = entry

    return RetPhase(program, entry)


# ─────────────────────────────────────────────────────────────
# Слой 7. Self-тесты
# ─────────────────────────────────────────────────────────────

def frame_fields(tape, mark_pos, K, D):
    """{idx: (якорь, единицы, ширина)} для кадра с '$' в mark_pos.
    Якорь — открывающая позиционная клетка (SEP, для поля 0 — MARK);
    ширина — длина содержимого поля (мёртвый префикс + единицы)."""
    F = K + D + 1
    out = {}
    pos = mark_pos
    for f in range(F):
        j, n = pos + 1, 0
        while tape.get(j, BLANK) == DEAD:
            j += 1
        while tape.get(j, BLANK) == ONE:
            n += 1
            j += 1
        out[f] = (pos, n, j - pos - 1)
        pos = j                       # SEP после поля f — позиция поля f+1
    return out


def oracle_call(tape, head, K_c, D_c, K_f, D_f, n_args, call_index):
    """Питоновская симуляция CALL. head — клетка '$' вызывающего.
    → (новая лента, клетка '$' нового кадра)."""
    nt = dict(tape)
    cf = frame_fields(nt, head, K_c, D_c)
    closing = cf[K_c + D_c][0] + cf[K_c + D_c][2] + 1
    e = closing + 1
    while nt.get(e, BLANK) != BLANK:
        e += 1
    cells = [MARK]
    for i in range(K_f):
        if i < n_args:
            cells += [ONE] * cf[temp_field(K_c, D_c, i)][1]
        cells += [SEP]
    cells += [SEP] * D_f + [ONE] * (call_index + 1) + [SEP]
    for k, c in enumerate(cells):
        nt[e + k] = c
    return nt, e


def oracle_ret(tape, head, K_f, D_f, K_c, D_c, dst_temp, call_index):
    """Питоновская симуляция RET — оракул для сверки.

    Вход:  head — клетка '$' умирающего кадра; (K_f, D_f) — его
        геометрия, (K_c, D_c) — вызывающего; dst_temp — темп-приёмник
        вызывающего; call_index — ожидаемое значение ret.

    Действия (в порядке машины):
      1) разбор умирающего кадра: n_src — длина T_0 (0 при D_f == 0),
         ret — длина последнего поля;
      2) копирование: n_src единиц вставляются риплом в темп
         T_dst_temp вызывающего перед его закрывающим SEP — всё правее
         (включая умирающий кадр) сдвигается на n_src вправо;
      3) dispatch: ret != call_index → q_error (в машине копирование
         уже сделано — негативные тесты сверяют только исход и структуру);
      4) затирание умирающего кадра (включая его '$');
      5) выход: головка на '$' вызывающего.

    → (новая лента, клетка '$' вызывающего, 'cont' | 'q_error').
    """
    tp = dict(tape)
    df = frame_fields(tp, head, K_f, D_f)
    n_src = df[temp_field(K_f, D_f, 0)][1] if D_f > 0 else 0
    rf = df[ret_field(K_f, D_f)]
    die_end = rf[0] + rf[2] + 1            # закрывающий SEP умирающего
    if rf[1] != call_index:
        return tp, head, ERROR_STATE

    # вызывающий: ближайший '$' слева (его позиции риплом не двигаются)
    caller_mark = max(p for p in tp if p < head and tp.get(p) == MARK)
    cf = frame_fields(tp, caller_mark, K_c, D_c)
    pos, n_old, w_old = cf[temp_field(K_c, D_c, dst_temp)]
    closing = pos + 1 + w_old              # закрывающий SEP приёмника

    if n_src:
        # рипл: клетки правее закрывающего SEP сдвигаются на n_src,
        # вставленные единицы встают на [closing, closing + n_src)
        for p in sorted((p for p in tp if p >= closing), reverse=True):
            tp[p + n_src] = tp.pop(p)
        for k in range(n_src):
            tp[closing + k] = ONE
        head += n_src
        die_end += n_src

    # затирание умирающего кадра
    for p in range(head, die_end + 1):
        tp.pop(p, None)

    return tp, caller_mark, 'cont'

def body_writes(tape, head, K_f, D_f, t0_len, ret_len):
    """Симуляция тела: переписать умирающий кадр — T0 = t0_len единиц,
    ret = ret_len единиц; прочие темпы пусты (тела пишет компилятор)."""
    df = frame_fields(tape, head, K_f, D_f)
    if D_f > 0:
        start = df[temp_field(K_f, D_f, 0)][0] + 1   # первая клетка T0
        seps = D_f                                    # закрытие T0..T_{D-1}
    else:
        start = df[ret_field(K_f, D_f)][0] + 1
        seps = 0
    tail = [ONE] * t0_len + [SEP] * seps + [ONE] * ret_len + [SEP]
    tp = {p: c for p, c in tape.items() if p < start}
    for k, c in enumerate(tail):
        tp[start + k] = c
    return tp


def test_fixed_cases():
    """Одиночный CALL/RET; два кадра в стеке; n_args=0; ret=1..4."""

    def run_call(tape, head, K_c, D_c, K_f, D_f, n_args, ci, tag):
        ph = CallPhase(K_c, D_c, K_f, D_f, n_args, ci, exit_state='body')
        ot, oh = oracle_call(tape, head, K_c, D_c, K_f, D_f, n_args, ci)
        tp, h, s = run_steps(ph.program, ph.entry, tape, head)
        assert s == 'body', f'{tag}: CALL исход {s}'
        assert tp == ot, f'{tag}: CALL лента != оракулу'
        assert h == oh, f'{tag}: CALL головка {h} != {oh}'
        assert not any(c == CRUMB for c in tp.values()), f'{tag}: крошка на ленте'
        return tp, h

    def run_ret(tape, head, K_f, D_f, K_c, D_c, dst_temp, conts, tag):
        ph = build_ret(K_f, D_f, K_c, D_c, dst_temp, conts)
        units = frame_fields(tape, head, K_f, D_f)[ret_field(K_f, D_f)][1]
        ot, oh, os_ = oracle_ret(tape, head, K_f, D_f, K_c, D_c, dst_temp, units)
        tp, h, s = run_steps(ph.program, ph.entry, tape, head)
        assert os_ == 'cont', f'{tag}: оракул отклонил ret={units}'
        assert s == conts[units], f'{tag}: RET исход {s} != {conts[units]}'
        assert tp == ot, f'{tag}: RET лента != оракулу'
        assert h == oh, f'{tag}: RET головка {h} != {oh}'
        assert not any(c == CRUMB for c in tp.values()), f'{tag}: крошка на ленте'
        return tp, h

    def home_of(n_t0):
        """Итоговый дом: s0=1, T0=n_t0 единиц, ret=1."""
        return tape_from_cells(make_frame([1, n_t0, 1]))

    # ── сюжет 1: одиночный CALL/RET с результатом ─────────────────────
    # дом [1,1,1]; CALL f(n_args=1, ci=0); тело: T0'=3, ret'=1; RET → T0=4
    tape = home_of(1)
    tp, h = run_call(tape, 0, 1, 1, 1, 1, 1, 0, 'F1')
    tp = body_writes(tp, h, 1, 1, 3, 1)
    tp, h = run_ret(tp, h, 1, 1, 1, 1, 0, {1: 'cont'}, 'F1')
    assert tp == home_of(4), sorted(tp)
    assert h == 0, h

    # ── сюжет 2: два кадра в стеке, два RET подряд ────────────────────
    # дом T0=1 → CALL f (s0=1) → CALL g из f (s0'=0, ci=1 → ret g = 2)
    # тело g: T0''=4, ret''=2 → RET g: T0' = 4
    # тело f: T0'=2, ret'=1 → RET f: T0 дома = 1+2 = 3
    tape = home_of(1)
    tp, h = run_call(tape, 0, 1, 1, 1, 1, 1, 0, 'F2')
    tp, h = run_call(tp, h, 1, 1, 1, 1, 0, 1, 'F2')
    tp = body_writes(tp, h, 1, 1, 4, 2)
    tp, h = run_ret(tp, h, 1, 1, 1, 1, 0, {2: 'ret1'}, 'F2')
    tp = body_writes(tp, h, 1, 1, 2, 1)
    tp, h = run_ret(tp, h, 1, 1, 1, 1, 0, {1: 'ret2'}, 'F2')
    assert tp == home_of(3), sorted(tp)
    assert h == 0, h

    # ── сюжет 3: n_args = 0, у вызываемого два пустых слота ──────────
    tape = home_of(1)
    tp, h = run_call(tape, 0, 1, 1, 2, 1, 0, 0, 'F3')
    tp = body_writes(tp, h, 2, 1, 2, 1)
    tp, h = run_ret(tp, h, 2, 1, 1, 1, 0, {1: 'cont'}, 'F3')
    assert tp == home_of(3), sorted(tp)
    assert h == 0, h

    # ── сюжет 4: ret = 1..4 (адрес = call_index + 1 единиц) ───────────
    for r in range(1, 5):
        tape = home_of(1)
        tp, h = run_call(tape, 0, 1, 1, 1, 1, 1, r - 1, f'F4.{r}')
        tp = body_writes(tp, h, 1, 1, 1, r)
        tp, h = run_ret(tp, h, 1, 1, 1, 1, 0, {r: 'cont'}, f'F4.{r}')
        assert tp == home_of(2), sorted(tp)
        assert h == 0, h

    print('fixed cases (CALL/RET, сверка с оракулами): ok')

def test_random():
    """Случайные геометрии и значения; сверка машина ↔ оракул."""
    import random
    rng = random.Random(20261214)
    for trial in range(60):
        K_c = rng.randrange(0, 4)
        D_c = rng.randrange(1, 4)
        K_f = rng.randrange(0, 4)
        D_f = rng.choice([0, 1, 1, 2])
        n_args = rng.randrange(0, min(K_f, D_c) + 1)
        dst_temp = rng.randrange(0, D_c)
        call_index = rng.randrange(0, 5)
        # дом: K_c слотов + D_c темпов + ret, случайные длины блоков
        home_vals = [rng.randrange(0, 5) for _ in range(K_c + D_c)] + [1]
        tape = tape_from_cells(make_frame(home_vals))
        head = 0
        tag = (f'R{trial}.call(K_c={K_c},D_c={D_c},K_f={K_f},D_f={D_f},'
               f'n_args={n_args},ci={call_index})')
        ph = CallPhase(K_c, D_c, K_f, D_f, n_args, call_index, exit_state='body')
        ot, oh = oracle_call(tape, head, K_c, D_c, K_f, D_f, n_args, call_index)
        tp, h, s = run_steps(ph.program, ph.entry, dict(tape), head)
        assert s == 'body', f'{tag}: исход {s}'
        assert tp == ot, f'{tag}: лента != оракулу'
        assert h == oh, f'{tag}: головка {h} != {oh}'
        assert not any(c == CRUMB for c in tp.values()), f'{tag}: крошка'

        ret_len = rng.randrange(1, 5)
        t0_len = rng.randrange(0, 5) if D_f > 0 else 0
        tp = body_writes(tp, h, K_f, D_f, t0_len, ret_len)
        conts = {ret_len: 'cont'}
        tag2 = f'R{trial}.ret(ret={ret_len},dst_temp={dst_temp})'
        ph2 = build_ret(K_f, D_f, K_c, D_c, dst_temp, conts)
        ot, oh, os_ = oracle_ret(tp, h, K_f, D_f, K_c, D_c, dst_temp, ret_len)
        tp2, h2, s2 = run_steps(ph2.program, ph2.entry, tp, h)
        assert os_ == 'cont', f'{tag2}: оракул отклонил'
        assert s2 == conts[ret_len], f'{tag2}: исход {s2}'
        assert tp2 == ot, f'{tag2}: лента != оракулу'
        assert h2 == oh, f'{tag2}: головка {h2} != {oh}'
        assert not any(c == CRUMB for c in tp2.values()), f'{tag2}: крошка'
    print('random CALL/RET (60 геометрий, сверка с оракулом): ok')

def test_negative():
    """Dispatch по неизвестному ret; RET при пустом стеке → q_error,
    дом не повреждён."""
    # ── кейс 1: неизвестный ret → q_error; копирование уже сделано,
    #    умирающий кадр не затёрт (dispatch читает ret до затира) ──
    tape = tape_from_cells(make_frame([1, 0, 1]))        # дом: s0=1, T0=0, ret=1
    die_mark = len(tape)
    for k, c in enumerate(make_frame([0, 2, 3])):        # f: s0'=0, T0'=2, ret'=3
        tape[die_mark + k] = c
    ph = build_ret(1, 1, 1, 1, 0, {1: 'cont'})
    tp, h, s = run_steps(ph.program, ph.entry, dict(tape), die_mark)
    assert s == ERROR_STATE, f'кейс 1: исход {s}'
    # результат уже в приёмнике дома (копирование идёт до dispatch)
    cf = frame_fields(tp, 0, 1, 1)
    assert cf[temp_field(1, 1, 0)][1] == 2,         f'кейс 1: T0 дома = {cf[temp_field(1, 1, 0)][1]}, ожидалось 2'
    # умирающий кадр цел (сдвинут риплом на n_src = 2)
    df = frame_fields(tp, die_mark + 2, 1, 1)
    assert df[temp_field(1, 1, 0)][1] == 2 and df[ret_field(1, 1)][1] == 3

    # ── кейс 2: RET при пустом стеке (умирающий — единственный кадр):
    #    предохранитель срабатывает до затирания — лента нетронута ──
    tape2 = tape_from_cells(make_frame([1, 0, 1]))
    ph2 = build_ret(1, 1, 1, 1, 0, {1: 'cont'})
    tp, h, s = run_steps(ph2.program, ph2.entry, dict(tape2), 0)
    assert s == ERROR_STATE, f'кейс 2: исход {s}'
    assert tp == tape2, f'кейс 2: лента изменена: {set(tp) ^ set(tape2)}'

    # ── кейс 3: контракт входа RetEraseFrame: головка не на '$' → q_error ──
    er = RetEraseFrame(1, 1)
    tp, h, s = run_steps(er.program, er.entry, dict(tape2), 1)
    assert s == ERROR_STATE and tp == tape2

    print('negative (неизвестный ret, пустой стек): ok')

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

    tp, h, _ = run_steps(prog, 'q0', holed, 0)
    assert h == 4
    assert tp == holed, f'nav polluted tape: added {set(tp) - set(holed)}'   # новая строка

    print('layer 3 part 1 (navigation): ok')


# ─────────────────────────────────────────────────────────────
# Тесты части 2
# ─────────────────────────────────────────────────────────────

def test_layer3_scan_write():
    # стек: дом [1,1,1] + кадр f [2,0,1] + кадр g [0,0,0]
    cells = make_frame([1, 1, 1]) + make_frame([2, 0, 1]) + make_frame([0, 0, 0])
    tape = tape_from_cells(cells)

    prog, ex = scan_right_to_frame_end('q0')

    # от дома: граница дом|f — SEP с индексом 6
    _, h, s = run_steps(prog, 'q0', tape, 0)
    assert (h, s) == (6, ex)

    # от f: граница f|g — SEP с индексом 13 (не дальше!)
    _, h, s = run_steps(prog, 'q0', tape, 7)
    assert (h, s) == (13, ex)

    # стек из одного дома: граница на SEP с индексом 6, правее пусто
    tape0 = tape_from_cells(make_frame([1, 1, 1]))
    _, h, s = run_steps(prog, 'q0', tape0, 0)
    assert (h, s) == (6, ex)

    # вырожденный кадр K=D=0: '$ #' — граница на SEP с индексом 1
    tape1 = tape_from_cells([MARK, SEP])
    _, h, s = run_steps(prog, 'q0', tape1, 0)
    assert (h, s) == (1, ex)

    # пустые поля внутри: кадр [0,2,0] — граница на SEP с индексом 5
    tape2 = tape_from_cells(make_frame([0, 2, 0]))
    _, h, s = run_steps(prog, 'q0', tape2, 0)
    assert (h, s) == (5, ex)

    # негативный: потеря границы (BLANK под walk) → q_error
    _, h, s = run_steps(prog, 'q0', {0: MARK}, 0)
    assert s == ERROR_STATE

    # ── запись констант ──
    # append трёх единиц в пустую область
    p, ex = write_unary_const('q0', 3)
    tp, h, s = run_steps(p, 'q0', {}, 0)
    assert tp == {0: ONE, 1: ONE, 2: ONE} and h == 3 and s == ex

    # n == 0 — тождественный переход
    p, ex = write_unary_const('q0', 0)
    tp, h, s = run_steps(p, 'q0', {}, 5)
    assert tp == {} and h == 5 and s == ex

    # write_cells со смешанным содержимым: SEP 1 1 SEP
    p, ex = write_cells('q0', [SEP, ONE, ONE, SEP])
    tp, h, s = run_steps(p, 'q0', {}, 0)
    assert tp == {0: SEP, 1: ONE, 2: ONE, 3: SEP} and h == 4 and s == ex

    # дозаполнение пустого поля: кадр [0,0,0] → [0,0,2]
    # (перезапись закрывающего SEP и выписывание нового)
    tape = tape_from_cells(make_frame([0, 0, 0]))
    p_nav, nav_ex = go_to_field('q0', 2)              # SEP с индексом 2
    p_wr, wr_ex = write_cells('w0', [ONE, ONE, SEP])
    program = dict(p_nav)
    program.update(p_wr)
    for sym in POSITIONAL:
        program[(nav_ex, sym)] = ('w0', sym, +1)
    tp, h, s = run_steps(program, 'q0', tape, 0)
    assert tp == tape_from_cells(make_frame([0, 0, 2]))
    assert h == 6 and s == wr_ex

    # FrameEndPhase ведёт себя как скан и отдаёт boundary_state
    fe = FrameEndPhase()
    _, h, s = run_steps(fe.program, fe.entry, tape_from_cells(
        make_frame([1, 1, 1]) + make_frame([2, 0, 1])), 0)
    assert (h, s) == (6, fe.boundary_state)

    print('layer 3 part 2 (scan + write): ok')

# ─────────────────────────────────────────────────────────────
# Тесты части 3
# ─────────────────────────────────────────────────────────────

def test_layer3_erase():
    cells = make_frame([1, 1, 1]) + make_frame([2, 0, 1]) + make_frame([0, 0, 0])
    full = tape_from_cells(cells)          # клетки 0..17; за стеком — 18

    # затир текущего кадра вместе с его '$': дом стёрт, кадр f цел
    p, ex = erase_range('q0')              # stops=(MARK, BLANK)
    tp, h, s = run_steps(p, 'q0', full, 0)
    assert (h, s) == (7, ex), (h, s, ex)
    exp = {i: c for i, c in enumerate(cells) if i >= 7}
    assert tp == exp, sorted(tp)

    # затир среднего кадра f: дом и g целы
    tp, h, s = run_steps(p, 'q0', full, 7)
    assert (h, s) == (14, ex), (h, s, ex)
    exp = {i: c for i, c in enumerate(cells) if not (7 <= i <= 13)}
    assert tp == exp, sorted(tp)

    # затир верхнего кадра g: стоп на пустоте за стеком (клетка 18)
    tp, h, s = run_steps(p, 'q0', full, 14)
    assert (h, s) == (18, ex), (h, s, ex)
    exp = {i: c for i, c in enumerate(cells) if i < 14}
    assert tp == exp, sorted(tp)

    # stops=(BLANK,): весь стек под ноль, включая все '$'
    p_all, ex_all = erase_range('q0', stops=(BLANK,))
    tp, h, s = run_steps(p_all, 'q0', full, 0)
    assert (h, s) == (18, ex_all), (h, s, ex_all)
    assert tp == {}, tp

    # содержимое одного поля: erase_first=False, стоп на '#'
    p_f, ex_f = erase_range('q0', stops=(SEP,), erase_first=False)
    tp, h, s = run_steps(p_f, 'q0', full, 1)
    assert (h, s) == (2, ex_f), (h, s, ex_f)
    exp = dict(full); del exp[1]
    assert tp == exp, sorted(tp)

    # крошка стирается как содержимое
    tp, h, s = run_steps(p_f, 'q0', {1: ONE, 2: CRUMB, 3: SEP}, 1)
    assert (h, s) == (3, ex_f), (h, s, ex_f)
    assert tp == {3: SEP}

    # старт на стоп-символе без erase_first — тождественный переход
    tp, h, s = run_steps(p_f, 'q0', full, 2)
    assert (h, s) == (2, ex_f) and tp == full

    # старт на пустоте при stops с BLANK — тождественный переход
    tp, h, s = run_steps(p, 'q0', {}, 5)
    assert (h, s) == (5, ex) and tp == {}

    # цепочка: стёрли кадр f — скан от дома видит границу дома (SEP 6)
    tp2, _, _ = run_steps(p, 'q0', full, 7)
    prog_scan, ex_scan = scan_right_to_frame_end('s0')
    _, h2, s2 = run_steps(prog_scan, 's0', tp2, 0)
    assert (h2, s2) == (6, ex_scan), (h2, s2, ex_scan)

    print('layer 3 part 3 (erase): ok')


def test_layer3_copy():
    # стек: дом [1,1,1] + кадр f [2,0,1]; конец стека — клетка 14
    cells = make_frame([1, 1, 1]) + make_frame([2, 0, 1])
    tape = tape_from_cells(cells)

    p, ex = copy_block_with_crumb('q0')

    # копия s0 дома (1 единица): одна единица за стеком, источник цел
    tp, h, s = run_steps(p, 'q0', tape, 0)
    assert (h, s) == (0, ex), (h, s, ex)
    exp = dict(tape); exp[14] = ONE
    assert tp == exp, sorted(tp)

    # копия пустого темпа T0' кадра f (позиция 10): лента без изменений
    tp, h, s = run_steps(p, 'q0', tape, 10)
    assert (h, s) == (10, ex), (h, s, ex)
    assert tp == tape

    # копия s0' кадра f (2 единицы): две единицы за стеком
    tp, h, s = run_steps(p, 'q0', tape, 7)
    assert (h, s) == (7, ex), (h, s, ex)
    exp = dict(tape); exp[14] = ONE; exp[15] = ONE
    assert tp == exp, sorted(tp)

    # последовательные копии: приёмник уезжает вправо
    t1, _, _ = run_steps(p, 'q0', tape, 0)      # s0 дома → клетка 14
    t2, h2, s2 = run_steps(p, 'q0', t1, 2)      # T0 дома → клетка 15
    assert (h2, s2) == (2, ex), (h2, s2, ex)
    exp = dict(tape); exp[14] = ONE; exp[15] = ONE
    assert t2 == exp, sorted(t2)

    # пустое первое поле (позиция — MARK): без изменений
    cells_e = make_frame([0, 2, 0])
    tp, h, s = run_steps(p, 'q0', tape_from_cells(cells_e), 0)
    assert (h, s) == (0, ex) and tp == tape_from_cells(cells_e)

    # длинный блок: 5 единиц за стеком
    cells_big = make_frame([5, 0, 0])
    tp, h, s = run_steps(p, 'q0', tape_from_cells(cells_big), 0)
    assert (h, s) == (0, ex), (h, s, ex)
    exp = tape_from_cells(cells_big)
    for i in range(9, 14):
        exp[i] = ONE
    assert tp == exp, sorted(tp)

    # негативный: вход не с позиционной клетки → q_error
    _, h, s = run_steps(p, 'q0', tape, 1)
    assert s == ERROR_STATE, s

    # после всех копий на ленте нет крошек
    assert not any(c == CRUMB for c in t2.values())

    print('layer 3 part 4 (copy): ok')


def test_layer5_append_sep():
    # стек: дом [1,1,1] + кадр f [2,0,1]; клетки 0..13, первая пустота — 14
    cells = make_frame([1, 1, 1]) + make_frame([2, 0, 1])
    tape = tape_from_cells(cells)
    p, ex = append_sep('q0')

    tp, h, s = run_steps(p, 'q0', tape, 0)
    assert (h, s) == (14, ex), (h, s, ex)
    assert tp == {**tape, 14: SEP}, sorted(tp)

    # второй append подряд (вход уже на SEP): следующий SEP на 15
    tp, h, s = run_steps(p, 'q0', tp, 14)
    assert (h, s) == (15, ex), (h, s, ex)
    assert tp == {**tape, 14: SEP, 15: SEP}, sorted(tp)

    # вход с содержимого — тоже доходит
    tp, h, s = run_steps(p, 'q0', tape, 3)
    assert (h, s) == (14, ex) and tp == {**tape, 14: SEP}

    # стек из одного вырожденного кадра '$ #': append на клетку 2
    tp, h, s = run_steps(p, 'q0', tape_from_cells([MARK, SEP]), 0)
    assert (h, s) == (2, ex) and tp == {0: MARK, 1: SEP, 2: SEP}

    # негативы: вход на пустоте за стеком / на пустой ленте → q_error
    _, _, s = run_steps(p, 'q0', tape, 14); assert s == ERROR_STATE
    _, _, s = run_steps(p, 'q0', {}, 5);    assert s == ERROR_STATE

    # ── scan_left_to_mark ──
    growing = tape_from_cells(make_frame([1, 1, 1]) + [MARK, ONE])
    ps, sex = scan_left_to_mark('s0')
    tp, h, s = run_steps(ps, 's0', growing, 8)
    assert (h, s) == (7, sex), (h, s, ex)
    assert tp == growing                              # лента не тронута

    # вход уже на MARK — тождественный переход
    tp, h, s = run_steps(ps, 's0', growing, 7)
    assert (h, s) == (7, sex) and tp == growing

    # длинный нарастающий кадр: маркер на 7, вход с последнего SEP (12)
    growing2 = tape_from_cells(make_frame([2, 0, 1]) + [MARK, ONE, ONE, SEP, ONE, SEP])
    tp, h, s = run_steps(ps, 's0', growing2, 12)
    assert (h, s) == (7, sex), (h, s, ex)
    assert tp == growing2
    _, _, s = run_steps(ps, 's0', {}, 3); assert s == ERROR_STATE

    # ── композиция: копия → append → возврат к следующему источнику ──
    # дом [2,0,1]: K=1,D=1,F=3; s0@0(2 ед.), T0@3(пуст), ret@4(1 ед.), закр.@6
    caller = tape_from_cells(make_frame([2, 0, 1]))

    # подфаза 1 CallPhase: сдать маркер в конец стека (клетка 7)
    def put_mark(entry, exit_state):
        walk = new_state('pmw')
        program = {}
        for sym in (MARK, SEP, ONE, CRUMB, DEAD):
            program[(entry, sym)] = (walk, None, +1)
            program[(walk, sym)] = (walk, None, +1)
        program[(walk, BLANK)] = (exit_state, MARK, 0)
        return program, exit_state
    pm, _ = put_mark('m0', 'm_done')
    t0, _, _ = run_steps(pm, 'm0', caller, 0)
    assert t0 == {**caller, 7: MARK}, sorted(t0)

    pc, cex = copy_block_with_crumb('c0')
    pa, aex = append_sep('a0')
    psl, sex2 = scan_left_to_mark('sl0')
    pmv, mvex = move_fields('mv0', -1, 3 - 0)   # F_c − i = 3 → позиция поля 1
    program = {}
    for d in (pc, pa, psl, pmv):
        program.update(d)
    for sym in (MARK, SEP):
        program[(cex, sym)] = ('a0', None, 0)
    for sym in (SEP, ONE):
        program[(aex, sym)] = ('sl0', None, 0)  # ← move 0: вход скана уже на SEP
    for sym in (MARK, SEP):
        program[(sex2, sym)] = ('mv0', None, 0) # ← move 0: контракт move_fields

    # источник 0 (s0, 2 ед.): копия на 8,9; SEP на 10; возврат к T0@3
    tp, h, s = run_steps(program, 'c0', t0, 0)
    assert (h, s) == (3, mvex), (h, s, mvex)
    assert tp == {**caller, 7: MARK, 8: ONE, 9: ONE, 10: SEP}, sorted(tp)

    # источник 1 (пустой T0@3): SEP на 11; возврат к ret@4
    pmv2, mvex2 = move_fields('mv0', -1, 3 - 1)  # F_c − i = 2 → поле 2
    program.update(pmv2)
    for sym in (MARK, SEP):
        program[(sex2, sym)] = ('mv0', None, 0)
    tp, h, s = run_steps(program, 'c0', tp, 3)
    assert (h, s) == (4, mvex2), (h, s, mvex2)
    assert tp == {**caller, 7: MARK, 8: ONE, 9: ONE, 10: SEP, 11: SEP}, sorted(tp)

    # источник 2 (ret@4, 1 ед.): копия на 12; SEP на 13; возврат к закр.@6
    pmv3, mvex3 = move_fields('mv0', -1, 3 - 2)  # F_c − i = 1 → закрывающий SEP
    program.update(pmv3)
    for sym in (MARK, SEP):
        program[(sex2, sym)] = ('mv0', None, 0)
    tp, h, s = run_steps(program, 'c0', tp, 4)
    assert (h, s) == (6, mvex3), (h, s, mvex3)
    assert tp == {**caller, 7: MARK, 8: ONE, 9: ONE, 10: SEP,
                  11: SEP, 12: ONE, 13: SEP}, sorted(tp)

    # скелет слотов готов; из закрывающего SEP — D_f подряд append_sep (темпы)
    for _ in range(1):                            # D_f = 1
        tp, h, s = run_steps(pa, 'a0', tp, h)
    assert h == 14 and tp[14] == SEP, (h, tp)

    assert not any(c == CRUMB for c in tp.values())
    print('layer 5 part 0 (append_sep + scan_left_to_mark): ok')


def test_layer5_call():
    def check_call(tape, head, K_c, D_c, K_f, D_f, n_args, ci, tag):
        ph = CallPhase(K_c, D_c, K_f, D_f, n_args, ci, exit_state='body')
        tp, h, s = run_steps(ph.program, ph.entry, tape, head)
        ot, oh = oracle_call(tape, head, K_c, D_c, K_f, D_f, n_args, ci)
        assert s == 'body', (tag, s)
        assert (h, tp) == (oh, ot), (tag, h, oh)
        assert not any(c == CRUMB for c in tp.values()), tag
        return tp, h

    def end_of_stack(tape):
        e = max(tape) + 1
        while tape.get(e, BLANK) != BLANK:
            e += 1
        return e

    # A: CALL f(K_f=2, D_f=1) с двумя аргументами; ручная сверка скелета
    tape = tape_from_cells(make_frame([0, 1, 1, 2, 0]))   # s0,s1,T0,T1,ret
    tp, h = check_call(tape, 0, 2, 2, 2, 1, 2, 0, 'A')
    assert tp == {**tape, 10: MARK, 11: ONE, 12: SEP, 13: ONE, 14: ONE,
                  15: SEP, 16: SEP, 17: ONE, 18: SEP}, sorted(tp)

    # B: n_args=0, ret=4; слоты и темп — пары соседних разделителей
    tape = tape_from_cells(make_frame([1, 0, 0, 0, 1]))
    e = end_of_stack(tape)
    tp, h = check_call(tape, 0, 2, 2, 2, 1, 0, 3, 'B')
    exp = dict(tape)
    exp[e], exp[e+1], exp[e+2], exp[e+3] = MARK, SEP, SEP, SEP
    for k in range(4, 8):
        exp[e + k] = ONE
    exp[e + 8] = SEP
    assert tp == exp, sorted(tp)

    # C: цепочка из трёх CALL, каждый кадр становится вызывающим
    tape = tape_from_cells(make_frame([0, 1, 1, 2, 0]))
    tp, h = check_call(tape, 0, 2, 2, 2, 1, 2, 0, 'C1')
    tp, h = check_call(tp, h, 2, 1, 1, 2, 1, 1, 'C2')   # T0' пуст → пустой слот
    tp, h = check_call(tp, h, 1, 2, 1, 0, 0, 2, 'C3')

    # D: вырожденный вызываемый K_f=D_f=0: '$ 1 #'
    tape = tape_from_cells(make_frame([1, 0, 0, 0, 1]))
    e = end_of_stack(tape)
    tp, h = check_call(tape, 0, 2, 2, 0, 0, 0, 0, 'D')
    assert tp == {**tape, e: MARK, e+1: ONE, e+2: SEP} and h == e

    # E: негативы — вход не на '$' и пустая лента → q_error
    ph = CallPhase(2, 2, 2, 1, 2, 0)
    _, _, s = run_steps(ph.program, ph.entry,
                        tape_from_cells(make_frame([0, 1, 1, 2, 0])), 1)
    assert s == ERROR_STATE
    _, _, s = run_steps(ph.program, ph.entry, {}, 0)
    assert s == ERROR_STATE

    # R: машина ↔ оракул на случайных геометриях
    import random
    random.seed(42)
    for t in range(150):
        K_c, D_c = random.randint(0, 3), random.randint(0, 3)
        K_f, D_f = random.randint(0, 3), random.randint(0, 2)
        n_args = random.randint(0, min(D_c, K_f))
        ci = random.randint(0, 3)
        counts = [random.randint(0, 3) for _ in range(K_c + D_c + 1)]
        check_call(tape_from_cells(make_frame(counts)), 0,
                   K_c, D_c, K_f, D_f, n_args, ci, f'R{t}')

    print('layer 5 (CallPhase): ok')



def test_ret_phase():
    def check_ret(tape, head, K_f, D_f, K_c, D_c, dst_temp, ret_val, tag):
        # Сборка RET фазы
        continuations = {ret_val: 'cont'}
        ret_phase = build_ret(K_f, D_f, K_c, D_c, dst_temp, continuations)
        
        # Выполнение
        tp, h, s = run_steps(ret_phase.program, ret_phase.entry, tape, head)
        
        # Основные проверки
        assert s == 'cont', f'{tag}: неверный выход'
        caller_mark = max(p for p in tape if p < head and tape.get(p) == MARK)
        assert h == caller_mark, f'{tag}: головка не на $ вызывающего'

        # результат — в темпе-приёмнике вызывающего, длина = длина T0 dying
        cf0 = frame_fields(tape, head, K_f, D_f)
        n_src = cf0[temp_field(K_f, D_f, 0)][1] if D_f > 0 else 0
        cf = frame_fields(tp, caller_mark, K_c, D_c)
        pos, n_dst, _w = cf[temp_field(K_c, D_c, dst_temp)]
        # вставка, а не перезапись: к прежнему содержимому приёмника
        # приписывается результат умирающего кадра
        old_dst = frame_fields(tape, caller_mark, K_c, D_c) \
                        [temp_field(K_c, D_c, dst_temp)][1]
        assert n_dst == n_src + old_dst, \
            f'{tag}: результат {n_dst} != {n_src}+{old_dst}'

        # за стеком не осталось мусора: правее закрывающего SEP пусто
        closing = cf[K_c + D_c][0] + cf[K_c + D_c][2] + 1
        assert all(p > closing for p in tp) is False or \
               all(tp.get(p, BLANK) == BLANK for p in range(closing + 1, max(tp) + 1)), tag
        
        # Проверка стирания кадра: исходный регион умирающего кадра
        # [head, первый BLANK за ним) сдвинут вправо на n_src вставленных
        # единиц — в tp там должно быть пусто
        end = head
        while tape.get(end, BLANK) != BLANK:
            end += 1
        lo, hi = head + n_src, end + n_src
        assert all(tp.get(p, BLANK) == BLANK for p in range(lo, hi)), \
            f'{tag}: регион умирающего кадра не стёрт'
        
        # Проверка копирования результата: якорь поля-приёмника — SEP
        result_anchor = cf[temp_field(K_c, D_c, dst_temp)][0]
        assert tp.get(result_anchor, BLANK) == SEP, f'{tag}: нет SEP перед результатом'
        
        return tp

    def end_of_stack(tape):
        e = max(tape) + 1
        while tape.get(e, BLANK) != BLANK:
            e += 1
        return e

    # A: непустой результат — умирающий [1,2,1]: T0 = 2 единицы
    tape = tape_from_cells(make_frame([1, 0, 1]) + make_frame([1, 2, 1]))
    check_ret(tape, 6, 1, 1, 1, 1, 0, 1, 'A')          # dying: 6..13

    # B: пустой результат — T0 умирающего пуст
    tape = tape_from_cells(make_frame([1, 0, 1]) + make_frame([1, 0, 1]))
    check_ret(tape, 6, 1, 1, 1, 1, 0, 1, 'B')

    # C: большой результат
    tape = tape_from_cells(make_frame([1, 0, 1]) + make_frame([1, 3, 1]))
    check_ret(tape, 6, 1, 1, 1, 1, 0, 1, 'C')

    # D: у вызывающего есть темп-приёмник: дом [1,1,1] (0..6), dying [2,2,1] (7..15)
    tape = tape_from_cells(make_frame([1, 1, 1]) + make_frame([2, 2, 1]))
    check_ret(tape, 7, 1, 1, 1, 1, 0, 1, 'D')

    # E: вырожденный умирающий '$ 1 #' — void, копирования нет
    tape = tape_from_cells(make_frame([1, 1, 1]) + [MARK, ONE, SEP])
    check_ret(tape, 7, 0, 0, 1, 1, 0, 1, 'E')

    # G: разные значения ret
    for ret in range(1, 5):
        tape = tape_from_cells(make_frame([1, 0, 1]) + make_frame([1, 0, ret]))
        check_ret(tape, 6, 1, 1, 1, 1, 0, ret, f'G{ret}')


def test_ret_erase():
    cells = make_frame([1, 1, 1]) + make_frame([2, 0, 1]) + make_frame([3, 0, 2])
    tape = tape_from_cells(cells)
    ref = RetEraseFrame(1, 1, exit_state='after')

    # затир среднего кадра f: дом и g целы, останов на '$' кадра g
    tp, h, s = run_steps(ref.program, ref.entry, tape, 7)
    assert (h, s) == (14, 'after'), (h, s)
    exp = {i: c for i, c in enumerate(cells) if not (7 <= i <= 13)}
    assert tp == exp, sorted(tp)

    # затир верхнего кадра g: останов на пустоте за стеком (клетка 23)
    tp, h, s = run_steps(ref.program, ref.entry, tape, 14)
    assert (h, s) == (23, 'after'), (h, s)
    exp = {i: c for i, c in enumerate(cells) if i < 14}
    assert tp == exp, sorted(tp)

    # вырожденный кадр '$ #': вход на закрывающем '#' (не на '$')
    # нарушает контракт фазы → q_error, лента не тронута
    tape1 = tape_from_cells(make_frame([1, 0, 0]) + [MARK, SEP])
    tp, h, s = run_steps(ref.program, ref.entry, tape1, 6)
    assert s == ERROR_STATE and tp == tape1

    # вырожденный кадр '$ #' поверх дома: сотрётся целиком,
    # вход на '$' кадра (клетка 5), останов на пустоте за стеком (клетка 7)
    tape1 = tape_from_cells(make_frame([1, 0, 0]) + [MARK, SEP])
    tp, h, s = run_steps(ref.program, ref.entry, tape1, 5)
    assert (h, s) == (7, 'after'), (h, s)
    assert tp == tape_from_cells(make_frame([1, 0, 0])), sorted(tp)

    # второй негатив: вход на закрывающем SEP вырожденного кадра → q_error
    _, _, s = run_steps(ref.program, ref.entry, tape1, 6)
    assert s == ERROR_STATE

    # негативный: вход не на MARK (ONE под головкой) → q_error
    _, _, s = run_steps(ref.program, ref.entry, tape, 8)
    assert s == ERROR_STATE

    print('layer 6 (RetEraseFrame): ok')



# ─────────────────────────────────────────────────────────────
# Оракулы слоя 3.5 (M1)
# ─────────────────────────────────────────────────────────────

def frame_d_cells(tape, mark_pos, K, D):
    """Оракульный близнец frame_fields: {(якорь, единицы, ширина)}."""
    return frame_fields(tape, mark_pos, K, D)


def oracle_erase_field(tape, head, K, D, field):
    """Питоновская симуляция erase_field_content. head — '$' кадра.
    → (новая лента, головка)."""
    tp = dict(tape)
    rf = frame_fields(tp, head, K, D)
    pos, n, w = rf[field]
    for p in range(pos + 1, pos + 1 + w):
        if tp.get(p) == ONE:
            tp[p] = DEAD
    return tp, head


def oracle_copy_field(tape, head, K, D, src, dst):
    """Питоновская симуляция copy_field_to_field. head — '$' кадра.
    Единицы источника вставляются риплом перед закрывающим SEP
    приёмника; всё правее сдвигается на n_src. → (новая лента, головка)."""
    tp = dict(tape)
    rf = frame_fields(tp, head, K, D)
    s_pos, s_n, s_w = rf[src]
    d_pos, d_n, d_w = rf[dst]
    closing = d_pos + d_w + 1              # закрывающий SEP приёмника
    if s_n:
        for p in sorted((p for p in tp if p >= closing), reverse=True):
            tp[p + s_n] = tp.pop(p)
        for k in range(s_n):
            tp[closing + k] = ONE
    return tp, head


# ─────────────────────────────────────────────────────────────
# Тесты слоя 3.5 (M1)
# ─────────────────────────────────────────────────────────────

def test_m1_macros():
    import random
    rng = random.Random(31337)

    def make_frame_d(dead, units):
        """Кадр с мёртвыми префиксами: DEAD* ONE* + SEP на каждое поле."""
        cells = [MARK]
        for d, u in zip(dead, units):
            cells.extend([DEAD] * d + [ONE] * u + [SEP])
        return cells

    def norm(tape):
        return {p: c for p, c in tape.items() if c != BLANK}

    def check_inv(tape, mark, K, D):
        """Инвариант поля DEAD* ONE*: единица после мёртвой запрещена."""
        rf = frame_fields(tape, mark, K, D)
        for f, (pos, n, w) in rf.items():
            saw_one = False
            for p in range(pos + 1, pos + 1 + w):
                c = tape.get(p, BLANK)
                if c == ONE:
                    saw_one = True
                elif c == DEAD and saw_one:
                    raise AssertionError(f'DEAD после ONE в поле {f}: {sorted(tape.items())}')

    def do_op(kind, ent, tp_m, tp_o, mark, K, D, a, b, tag):
        """Прогнать операцию на машине и на оракуле, сверить."""
        if kind == 'erase':
            prog, ex = erase_field_content(ent, K, D, a)
            otp, oh = oracle_erase_field(tp_o, mark, K, D, a)
        else:
            prog, ex = copy_field_to_field(ent, K, D, a, b)
            otp, oh = oracle_copy_field(tp_o, mark, K, D, a, b)
        tp, h, s = run_steps(prog, ent, tp_m, mark)
        assert s == ex, f'{tag}: исход {s} (лента {sorted(norm(tp).items())})'
        assert h == mark, f'{tag}: головка {h} != {mark}'
        assert norm(tp) == norm(otp), \
            f'{tag}: лента != оракулу\nмашина: {sorted(norm(tp).items())}\n' \
            f'оракул: {sorted(norm(otp).items())}'
        assert not any(c == CRUMB for c in tp.values()), f'{tag}: крошка'
        check_inv(tp, mark, K, D)
        return tp, otp

    # ── фиксированные кейсы: средний кадр трёхкадрового стека ─────────
    # K=2, D=2 → поля 0..4 (s0 s1 T0 T1 ret)
    def f_case(dead, units):
        cells = make_frame([1, 0, 1]) + make_frame_d(dead, units) + make_frame([2, 0, 1])
        return tape_from_cells(cells), 6

    # E1: затир живого поля
    tape, mark = f_case([0]*5, [2, 1, 0, 0, 1])
    tape, _ = do_op('erase', 'e1', tape, tape, mark, 2, 2, 0, None, 'E1')
    # E2: затир поля с мёртвым префиксом
    tape, mark = f_case([0, 1, 0, 0, 0], [0, 2, 0, 0, 1])
    tape, _ = do_op('erase', 'e2', tape, tape, mark, 2, 2, 1, None, 'E2')
    # E3: затир мёртвого поля (без единиц) — тождественный путь
    tape, mark = f_case([1, 0, 0, 0, 0], [0, 0, 0, 0, 1])
    tape, _ = do_op('erase', 'e3', tape, tape, mark, 2, 2, 0, None, 'E3')
    # E4: затир пустого поля — тождественный путь
    tape, mark = f_case([0]*5, [0, 0, 0, 0, 1])
    tape, _ = do_op('erase', 'e4', tape, tape, mark, 2, 2, 2, None, 'E4')

    # C1: копия вправо
    tape, mark = f_case([0]*5, [2, 0, 0, 0, 1])
    tape, _ = do_op('copy', 'c1', tape, tape, mark, 2, 2, 0, 2, 'C1')
    # C2: копия влево
    tape, mark = f_case([0]*5, [1, 0, 0, 2, 1])
    tape, _ = do_op('copy', 'c2', tape, tape, mark, 2, 2, 3, 0, 'C2')
    # C3: копия из мёртвого поля (префикс без единиц) — тождественный путь
    tape, mark = f_case([0, 2, 0, 0, 0], [0, 0, 0, 0, 1])
    tape, _ = do_op('copy', 'c3', tape, tape, mark, 2, 2, 1, 0, 'C3')
    # C4: копия из пустого поля (без префикса) — тождественный путь
    tape, mark = f_case([0]*5, [0, 0, 0, 0, 1])
    tape, _ = do_op('copy', 'c4', tape, tape, mark, 2, 2, 2, 0, 'C4')
    # C5: источник с префиксом И единицами
    tape, mark = f_case([1, 0, 0, 0, 0], [3, 0, 0, 0, 1])
    tape, _ = do_op('copy', 'c5', tape, tape, mark, 2, 2, 0, 2, 'C5')

    # C6: src == dst → ValueError
    ent = new_state('c6')
    try:
        copy_field_to_field(ent, 2, 2, 0, 0)
        assert False, 'C6: нет ValueError'
    except ValueError:
        pass

    # цепочка: затир T0 → копия s0→T0 → копия T0→s1
    tape, mark = f_case([0]*5, [3, 0, 0, 0, 1])
    tape, ot = do_op('erase', 'ch1', tape, tape, mark, 2, 2, 2, None, 'CH.e')
    tape, ot = do_op('copy', 'ch2', tape, ot, mark, 2, 2, 0, 2, 'CH.c1')
    tape, ot = do_op('copy', 'ch3', tape, ot, mark, 2, 2, 2, 1, 'CH.c2')
    assert ot == f_case([0, 0, 0, 0, 0], [3, 3, 3, 0, 1])[0], sorted(norm(ot).items())

    # ── рандом: K 0–3, D 1–4, DEAD-префиксы, цепочки 1–3 операций ─────
    for trial in range(60):
        K = rng.randrange(0, 4)
        D = rng.randrange(1, 5)
        F = K + D + 1
        n_frames = rng.randrange(1, 4)
        f_idx = rng.randrange(0, n_frames)
        frames, offsets, off = [], [], 0
        for k in range(n_frames):
            offsets.append(off)
            if k == f_idx:
                dead = [rng.randrange(0, 3) for _ in range(F - 1)] + [0]
                units = [rng.randrange(0, 6) for _ in range(F - 1)] + [1]
                frames.append(make_frame_d(dead, units))
            else:
                counts = [rng.randrange(0, 4) for _ in range(F)]
                frames.append(make_frame(counts))
            off += len(frames[-1])
        mark = offsets[f_idx]
        tp_m = tape_from_cells(sum(frames, []))
        tp_o = dict(tp_m)
        for op in range(rng.randrange(1, 4)):
            if rng.random() < 0.4 or F - 1 < 2:
                a = rng.randrange(0, F - 1)
                tp_m, tp_o = do_op('erase', new_state('rt'), tp_m, tp_o,
                                   mark, K, D, a, None, f'R{trial}.{op}e')
            else:
                a, b = rng.sample(range(F - 1), 2)
                tp_m, tp_o = do_op('copy', new_state('rt'), tp_m, tp_o,
                                   mark, K, D, a, b, f'R{trial}.{op}c')
    print('layer 3.5 (затир и копия полей, 60 геометрий): ok')


if __name__ == '__main__':
    test_fixed_cases()
    test_random()
    test_negative()
    test_layer2()
    test_layer3_nav()
    test_layer3_scan_write()
    test_layer3_erase()
    test_layer3_copy()
    test_layer5_append_sep()
    test_layer5_call()
    test_ret_phase()
    test_ret_erase()
    test_m1_macros()
    print('sound_stack: all tests passed')
