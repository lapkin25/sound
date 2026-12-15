"""
sound_init.py — InitPhase: построение дома sound-машины на входной ленте.

Формат входной ленты (строка):
    $ # a0 # a1 ... # a(m-1)
где a_i — унарные блоки аргументов; завершающего разделителя нет.

Действие (своп-версия, O(1) на префиксе):
    1. своп: знак доллара в клетке 0 стирается, разделитель в клетке 1
       становится маркером (дом канонического формата make_frame начинается
       на клетку правее: MARK, затем [содержимое поля, SEP] для каждого поля);
    2. скан слотов s_0..s_(K-1): содержимое не трогается; пустой аргумент
       распознаётся по SEP на позиции содержимого; при исчерпании входа
       (BLANK на позиции содержимого слота j) падается (K-j)+D+1 разделителей;
    3. после закрывателя s_(K-1): если вход продолжается (m > K) — затир
       лишних аргументов до конца входа, возврат к якорю (закрывателю
       s_(K-1), он не затирается) и добор D+1 разделителей поверх стёртых
       клеток; если вход исчерпан (m == K) — добор D+1 сразу;
    4. K == 0: полное стирание входа правее MARK, затем добор D+1;
    5. возврат на MARK дома (скан влево до знака доллара).

Контракт: InitPhase(K, D, exit_state).program — вложенный формат
{st: {sym: (write, move, next)}}, move в R/L/S; вход q_init_start,
головка на клетке 0; выход exit_state, головка на MARK дома (клетка 1).
"""

from sound_stack import (MARK, SEP, ONE, BLANK, ERROR_STATE,
                         new_state, scan_left_to_mark, make_frame)

ALL_SYMS = (MARK, SEP, ONE, BLANK)


def build_input_tape(args):
    parts = []
    for a in args:
        n = a if isinstance(a, int) else len(a)
        if n < 0:
            raise ValueError('отрицательный аргумент: %r' % (a,))
        parts.append(ONE * n)
    return MARK + SEP + SEP.join(parts)


class InitPhase:
    def __init__(self, K, D, exit_state=None):
        if K < 0 or D < 0:
            raise ValueError('K=%d, D=%d' % (K, D))
        self.K, self.D = K, D
        self.entry = 'q_init_start'
        self.exit_state = exit_state if exit_state is not None else new_state('ini_x')
        self.program = {}
        self._emit()

    def _r(self, st, sym, w, mv, nx):
        assert sym not in self.program.setdefault(st, {}), (st, sym)
        self.program[st][sym] = (w, mv, nx)

    def _pad(self, entry, n):
        # пишет n разделителей, начиная с текущей клетки (она BLANK);
        # после последнего шаг влево, затем скан влево до MARK
        assert n >= 1
        st = entry
        for i in range(n):
            nx = 'q_home_l' if i == n - 1 else new_state('q_pd')
            for sym in ALL_SYMS:
                if sym == BLANK:
                    self._r(st, sym, SEP, 'R', nx)
                else:
                    self._r(st, sym, sym, 'S', ERROR_STATE)
            st = nx
        return st


    def _emit(self):
        K, D = self.K, self.D

        # 1. своп за два шага
        self._r(self.entry, MARK, BLANK, 'R', 'q_sw2')
        after = 'q_e0' if K == 0 else 'q_body_0'
        self._r('q_sw2', SEP, MARK, 'R', after)
        for sym in (ONE, BLANK):
            self._r('q_sw2', sym, sym, 'S', ERROR_STATE)

        # 5. домой: шаг влево с последней записанной клетки, скан до MARK
        slm_entry = new_state('q_hm')
        sl, slx = scan_left_to_mark(slm_entry, self.exit_state)
        for (st, sym), (nx, w, mv) in sl.items():
            self._r(st, sym, w, {-1: 'L', 0: 'S', +1: 'R'}[mv], nx)
        # от последней клетки пада: шаг влево, затем скан до MARK
        for sym in ALL_SYMS:
            self._r('q_home_l', sym, None, 'L', slm_entry)

        # 2. скан слотов
        for j in range(K):
            qb = 'q_body_%d' % j
            self._r(qb, ONE, None, 'R', qb)
            if j < K - 1:
                self._r(qb, SEP, None, 'R', 'q_body_%d' % (j + 1))
            else:
                self._r(qb, SEP, None, 'R', 'q_t0')
            fall = (K - j) + D + 1
            pad_entry = new_state('q_fp')
            self._pad(pad_entry, fall)
            self._r(qb, BLANK, None, 'S', pad_entry)

        # 3. темпы: позиция содержимого T0 после закрывателя s_(K-1)
        self._pad('q_tp', D + 1)                     # m == K: пад D+1
        self._r('q_t0', BLANK, None, 'S', 'q_tp')
        self._r('q_t0', ONE, BLANK, 'R', 'q_tr')     # m > K: затир
        self._r('q_t0', SEP, BLANK, 'R', 'q_tr')
        self._r('q_tr', ONE, BLANK, 'R', 'q_tr')
        self._r('q_tr', SEP, BLANK, 'R', 'q_tr')
        self._r('q_tr', BLANK, None, 'L', 'q_back')
        self._r('q_back', BLANK, None, 'L', 'q_back')
        self._r('q_back', SEP, None, 'R', 'q_zp')    # якорь: закрыватель s_(K-1)
        for sym in (ONE, MARK):
            self._r('q_back', sym, sym, 'S', ERROR_STATE)
        self._pad('q_zp', D + 1)

        # 4. K == 0: полное стирание входа правее MARK, добор D+1
        self._r('q_e0', ONE, BLANK, 'R', 'q_e0')
        self._r('q_e0', SEP, BLANK, 'R', 'q_e0')
        self._r('q_e0', BLANK, None, 'L', 'q_back0')
        self._r('q_back0', BLANK, None, 'L', 'q_back0')
        self._r('q_back0', MARK, None, 'R', 'q_z0')
        for sym in (SEP, ONE):
            self._r('q_back0', sym, sym, 'S', ERROR_STATE)
        self._pad('q_z0', D + 1)


# ============================== самотесты ==============================

def tape_to_dict_s(s):
    return {i: c for i, c in enumerate(s) if c != BLANK}


def oracle_init(args, K, D):
    vals = [args[i] if i < len(args) else 0 for i in range(K)] + [0] * D + [0]
    cells = make_frame(vals)
    return {1 + i: c for i, c in enumerate(cells)}


def flatten(program):
    shift = {'R': 1, 'L': -1, 'S': 0}
    flat = {}
    for st, row in program.items():
        for sym, (w, mv, nx) in row.items():
            flat[(st, sym)] = (nx, w, shift.get(mv, mv))
    return flat


def run_init(args, K, D, max_steps=200000):
    from sound_stack import run_steps
    inp = build_input_tape(args)
    td = tape_to_dict_s(inp)
    ph = InitPhase(K, D)
    tape, h, st = run_steps(flatten(ph.program), ph.entry, td, 0, max_steps)
    return tape, h, st, ph.exit_state


def test_fixed():
    cases = [
        ([], 2, 1), ([5], 2, 1), ([5, 3], 2, 1), ([1, 2, 3], 2, 1),
        ([], 0, 0), ([], 0, 2), ([3], 0, 2), ([1, 2], 0, 1),
        ([7], 1, 0), ([], 3, 0), ([2, 0, 4], 3, 2), ([0], 1, 1),
        ([1, 0], 3, 1), ([9, 9, 9, 9], 2, 2), ([0, 0], 2, 0),
    ]
    for args, K, D in cases:
        tape, h, st, want_state = run_init(args, K, D)
        exp = oracle_init(args, K, D)
        assert tape == exp, (args, K, D, sorted(tape.items()), sorted(exp.items()))
        assert st == want_state and h == 1, (args, K, D, st, h)
    print('fixed ok:', len(cases))


def test_random(n=400, seed=12345):
    import random
    rng = random.Random(seed)
    for _ in range(n):
        K = rng.randint(0, 4)
        D = rng.randint(0, 3)
        m = rng.randint(0, 5)
        args = [rng.randint(0, 4) for _ in range(m)]
        tape, h, st, want_state = run_init(args, K, D)
        exp = oracle_init(args, K, D)
        assert tape == exp, (args, K, D, sorted(tape.items()), sorted(exp.items()))
        assert st == want_state and h == 1, (args, K, D, st, h)
    print('random ok:', n)


def cross_check_make_frame(n=200, seed=777):
    import random
    rng = random.Random(seed)
    for _ in range(n):
        K = rng.randint(0, 4)
        D = rng.randint(0, 3)
        m = rng.randint(0, 5)
        args = [rng.randint(0, 5) for _ in range(m)]
        tape, h, st, _ = run_init(args, K, D)
        vals = [args[i] if i < len(args) else 0 for i in range(K)] + [0] * D + [0]
        s = BLANK + ''.join(make_frame(vals))
        assert tape == {i: c for i, c in enumerate(s) if c != BLANK}, (args, K, D)
    print('cross-check make_frame ok:', n)


def state_count(K, D):
    return len(InitPhase(K, D).program)


if __name__ == '__main__':
    test_fixed()
    test_random()
    cross_check_make_frame()
    print('states (2,1):', state_count(2, 1))
