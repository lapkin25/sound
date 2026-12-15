"""
tm_translator.py — компилятор sound-программ в машину Тьюринга
поверх sound_init.py (инициализация дома) и sound_stack.py (стек кадров).

Язык sound-программ (одна функция — список инструкций):
    ('SET',  dst, n)            dst = n            n — int >= 0
    ('COPY', dst, src)          dst = src          src — поле
    ('ADD',  dst, a, b)         dst = a + b        a,b — поле или int
    ('CALL', f, args, dst)      args — список полей/int; dst — поле или None
    ('RET',  expr)              expr — поле/int/None (только последняя)

Поля: 's0'.. — слоты, 'T0'.. — темпы. main — точка входа.
Соглашение о результате: RET main со значением пишет его в слот s0 дома.
"""

from sound_init import InitPhase, build_input_tape
from sound_stack import (
    MARK, SEP, ONE, CRUMB, BLANK, DEAD, ERROR_STATE, ACCEPT_STATE,
    frame_field_count, slot_field, temp_field, ret_field, new_state,
    move_fields, go_to_field, move_rel, scan_right_to_frame_end,
    write_cells, write_unary_const, erase_range, copy_block_with_crumb,
    erase_field_content, copy_field_to_field, insert_unit,
    scan_left_to_mark, append_sep, append_mark, _wire, CallPhase,
    RetCopyResult, RetEraseFrame,
    frame_fields, run_steps, make_frame, HALT_STATES,
)


# ───────────────────────────── helpers ─────────────────────────────

def field_of(K, D, name):
    """Индекс поля по имени 's_i' / 'T_j' с проверкой диапазона."""
    if isinstance(name, int):
        raise ValueError(f'константа {name} не поле')
    kind, i = parse_field(name)
    return slot_field(K, D, i) if kind == 's' else temp_field(K, D, i)


def is_temp(name):
    return isinstance(name, str) and name.startswith('T')


def parse_field(name):
    ("""'s_i' → ('s', i); 'T_j' → ('T', j); иначе ValueError.""")
    if isinstance(name, str) and name[:1] in ('s', 'T') and \
            name[1:].isdigit() and int(name[1:]) >= 0:
        return name[0], int(name[1:])
    raise ValueError(f'неизвестное поле {name!r}')


def link(prog, from_state, to_state):
    """Связка фаз: выход на MARK кадра → вход следующей фазы."""
    _wire(prog, from_state, {MARK: (to_state, None, 0)})


# ───────────────────────────── analyze ─────────────────────────────

def analyze(prog):
    """Размеры кадров (K, D) для каждой функции + статические проверки.

    K_f = max(упомянутые слоты, n_args вызовов из f)
    D_f = max(упомянутые темпы, n_args, +1 при value-call (приёмник T_n),
              +1 при value-RET (носитель T_0), +1 при alias-ADD (скретч),
              +1 при SUB со снапшотом вычитаемого (скретч)).
    """
    idx = {n: i for i, n in enumerate(prog)}
    geom = {}
    value_ret_flags = {}
    for name, body in prog.items():
        K = D = 0
        alias_add = sub_scratch = value_call = value_ret = False
        labels = {}
        jz_targets = []
        assert body and body[-1][0] == 'RET', f'{name}: тело без RET'
        for k, op in enumerate(body):
            kind = op[0]
            if kind in ('SET', 'COPY', 'ADD'):
                dst = op[1]
                kd, fd = parse_field(dst)          # проверка синтаксиса
                if kd == 's':
                    K = max(K, fd + 1)
                else:
                    D = max(D, fd + 1)
                if kind == 'SET':
                    n = op[2]
                    assert isinstance(n, int) and n >= 0, (name, k, op)
                elif kind == 'COPY':
                    src = op[2]
                    ks, fs = parse_field(src)
                    assert src != dst, (name, k, op)
                    if ks == 's':
                        K = max(K, fs + 1)
                    else:
                        D = max(D, fs + 1)
                else:
                    a, b = op[2], op[3]
                    for e in (a, b):
                        if not isinstance(e, int):
                            ke, fe = parse_field(e)
                            if ke == 's':
                                K = max(K, fe + 1)
                            else:
                                D = max(D, fe + 1)
                    if isinstance(a, str) and isinstance(b, str) and dst == a == b:
                        alias_add = True
            elif kind == 'SUB':
                dst, a, b = op[1], op[2], op[3]
                kd, fd = parse_field(dst)          # dst — только поле
                if kd == 's':
                    K = max(K, fd + 1)
                else:
                    D = max(D, fd + 1)
                for e in (a, b):
                    if not isinstance(e, int):
                        ke, fe = parse_field(e)
                        if ke == 's':
                            K = max(K, fe + 1)
                        else:
                            D = max(D, fe + 1)
                    else:
                        assert e >= 0, (name, k, op)
                # снапшот вычитаемого: b == dst (переписывается), но не
                # тройной alias d == a == b (там чистый затир)
                if isinstance(b, str) and b == dst and b != a:
                    sub_scratch = True
            elif kind == 'JZ':
                fld, lbl = op[1], op[2]
                assert isinstance(lbl, str), (name, k, op)
                assert not isinstance(fld, int), (name, k, op)
                kf, ff = parse_field(fld)
                if kf == 's':
                    K = max(K, ff + 1)
                else:
                    D = max(D, ff + 1)
                jz_targets.append((k, lbl))
            elif kind == 'LABEL':
                assert isinstance(op[1], str), (name, k, op)
                assert op[1] not in labels, f'{name}: дубль метки {op[1]!r}'
                labels[op[1]] = k
            elif kind == 'CALL':
                f2, args, dst = op[1], op[2], op[3]
                assert f2 in idx and (idx[f2] > idx[name] or f2 == name), \
                    f'{name}[{k}]: вызов {f2!r} не правее (ацикличность)'
                n = len(args)
                K = max(K, n)
                D = max(D, n)
                for a in args:
                    if is_temp(a) and int(a[1:]) < n:
                        raise SyntaxError(
                            f'{name}[{k}]: аргумент-темп {a!r} с индексом '
                            f'< {n} затирается staging-ом')
                    if not isinstance(a, int):
                        ka, fa = parse_field(a)     # синтаксис + подъём K/D
                        if ka == 's':
                            K = max(K, fa + 1)
                        else:
                            D = max(D, fa + 1)
                if dst is not None:
                    kd3, f3 = parse_field(dst)
                    if kd3 == 's':
                        K = max(K, f3 + 1)
                    else:
                        D = max(D, f3 + 1)
                    D = max(D, n + 1)
                    value_call = True
            elif kind == 'RET':
                assert k == len(body) - 1, f'{name}: RET не последняя ({k})'
                expr = op[1]
                if expr is not None:
                    value_ret = True
                    D = max(D, 1)
                    if isinstance(expr, str):
                        ke, fe = parse_field(expr)
                        if ke == 's':
                            K = max(K, fe + 1)
                        else:
                            D = max(D, fe + 1)
                    if name == 'main':
                        K = max(K, 1)      # результат — в слот s0
            else:
                raise SyntaxError(f'{name}[{k}]: неизвестная инструкция {op!r}')
        for _, lbl in jz_targets:
            assert lbl in labels, f'{name}: JZ на несуществующую метку {lbl!r}'
        if alias_add:
            D += 1
        if sub_scratch:
            D += 1
        geom[name] = (K, D)
        value_ret_flags[name] = value_ret

    for name2, body2 in prog.items():
        for op2 in body2:
            if op2[0] == 'CALL':
                f2, args2, dst2 = op2[1], op2[2], op2[3]
                n2 = len(args2)
                K2, D2 = geom[f2]
                geom[f2] = (max(K2, n2), max(D2, n2))
                if dst2 is not None and not value_ret_flags[f2]:
                    raise SyntaxError(
                        f'{name2}: value-вызов {f2!r}, но RET {f2!r} без значения')
    for name3 in prog:
        if name3 != 'main':
            assert any(op[0] == 'CALL' and op[1] == name3
                       for body3 in prog.values() for op in body3), \
                f'{name3!r}: функция не вызывается никем'
    return geom

def n_args_of(op):
    return len(op[2])


# ───────────────────────────── interp (оракул) ─────────────────────────────

def expr_val(fr, e):
    if isinstance(e, int):
        return e
    if e[0] == 's':
        return fr['slots'][int(e[1:])]
    return fr['temps'][int(e[1:])]


def set_field(fr, name, v):
    if name[0] == 's':
        fr['slots'][int(name[1:])] = v
    else:
        fr['temps'][int(name[1:])] = v


def interp(prog, args, max_steps=None):
    """Питоновская семантика sound-программы. → (слоты main, значение RET)."""
    geom = analyze(prog)
    K_m, D_m = geom['main']
    labels_map = {fn: {op[1]: k for k, op in enumerate(body) if op[0] == 'LABEL'}
                  for fn, body in prog.items()}
    frames = [{'fn': 'main',
               'slots': list(args[:K_m]) + [0] * max(0, K_m - len(args)),
               'temps': [0] * D_m, 'pc': 0, 'ret': None, 'dst': None}]
    steps = 0
    while True:
        if max_steps is not None:
            steps += 1
            if steps > max_steps:
                raise RuntimeError("interp: step limit exceeded")
        fr = frames[-1]
        body = prog[fr['fn']]
        pc = fr['pc']
        if pc >= len(body):
            raise RuntimeError(f'{fr["fn"]}: RET недостижим')
        op = body[pc]
        fr['pc'] = pc + 1
        kind = op[0]
        if kind == 'SET':
            set_field(fr, op[1], op[2])
        elif kind == 'COPY':
            set_field(fr, op[1], expr_val(fr, op[2]))
        elif kind == 'ADD':
            set_field(fr, op[1], expr_val(fr, op[2]) + expr_val(fr, op[3]))
        elif kind == 'SUB':
            set_field(fr, op[1], max(0, expr_val(fr, op[2]) - expr_val(fr, op[3])))
        elif kind == 'JZ':
            if expr_val(fr, op[1]) == 0:
                fr['pc'] = labels_map[fr['fn']][op[2]]
        elif kind == 'LABEL':
            pass
        elif kind == 'CALL':
            f2, args_list, dst = op[1], op[2], op[3]
            n = len(args_list)
            for i, a in enumerate(args_list):
                fr['temps'][i] = expr_val(fr, a)      # staging-затир и запись
            if dst is not None:
                fr['temps'][n] = 0                    # pre-erase приёмника
            K2, D2 = geom[f2]
            frames.append({'fn': f2,
                           'slots': [fr['temps'][i] for i in range(n)]
                                    + [0] * max(0, K2 - n),
                           'temps': [0] * D2,
                           'pc': 0, 'ret': pc, 'dst': dst})
        elif kind == 'RET':
            v = expr_val(fr, op[1]) if op[1] is not None else None
            returning = frames.pop()          # кадр несёт dst и ret вызова
            if not frames:
                slots = fr['slots']       # итоговые слоты main (мутированные)
                if v is not None:
                    slots[0] = v          # main-RET: результат — в s0
                return slots, v
            caller = frames[-1]
            if v is not None and returning['dst'] is not None:
                n = len(prog[caller['fn']][returning['ret']][2])
                caller['temps'][n] = v                 # копия T0 → T_n
                set_field(caller, returning['dst'], caller['temps'][n])
        else:
            raise RuntimeError(op)


# ───────────────────── emit-макросы над одним кадром ─────────────────────

def nav_to_field_close(prog, entry, K, D, field_idx, exit_state):
    """Вход на MARK кадра → скан вправо по содержимому поля field_idx
    до его закрывающего SEP → exit_state (головка на SEP)."""
    p, cur = move_fields(entry, +1, field_idx)
    prog.update(p)
    step = new_state('ncf_s')
    anchor_sym = MARK if field_idx == 0 else SEP
    _wire(prog, cur, {anchor_sym: (step, None, +1),
                      **{s: (ERROR_STATE, s, 0) for s in ALL if s != anchor_sym}})
    nav = new_state('ncf_n')
    prog[(step, ONE)] = (nav, None, +1)
    prog[(step, DEAD)] = (nav, None, +1)
    prog[(step, SEP)] = (exit_state, None, 0)
    for s in (MARK, CRUMB, BLANK):
        prog[(step, s)] = (ERROR_STATE, s, 0)
    for s in (ONE, DEAD):
        prog[(nav, s)] = (nav, None, +1)
    prog[(nav, SEP)] = (exit_state, None, 0)
    for s in (MARK, CRUMB, BLANK):
        prog[(nav, s)] = (ERROR_STATE, s, 0)
    return exit_state


ALL = (MARK, SEP, ONE, DEAD, CRUMB, BLANK)


def emit_append_units(prog, entry, K, D, field_idx, n, exit_state=None):
    """Вставить n единиц в конец содержимого поля (риплами), БЕЗ затира.
    n == 0 — тождественный путь."""
    if exit_state is None:
        exit_state = new_state('au_x')
    if n == 0:
        link(prog, entry, exit_state)
        return exit_state
    cur = entry
    for _ in range(n):
        close = nav_to_field_close(prog, cur, K, D, field_idx, new_state('au_c'))
        ret = new_state('au_r')
        insert_unit(prog, close, ret)
        sl, slx = scan_left_to_mark(ret)
        prog.update(sl)
        cur = slx
    link(prog, cur, exit_state)
    return exit_state


def emit_const_field(prog, entry, K, D, field_idx, n, erase=True,
                     exit_state=None):
    """Записать константу n в поле: (затир) + n вставок-риплов."""
    if exit_state is None:
        exit_state = new_state('cf_x')
    cur = entry
    if erase:
        p, cur = erase_field_content(cur, K, D, field_idx)
        prog.update(p)
    return emit_append_units(prog, cur, K, D, field_idx, n, exit_state)


def emit_copy_field(prog, entry, K, D, src, dst, erase=True, exit_state=None):
    """COPY: (затир dst) + копия поля src → dst."""
    if exit_state is None:
        exit_state = new_state('cp_x')
    cur = entry
    if erase:
        p, cur = erase_field_content(cur, K, D, dst)
        prog.update(p)
    p, cur = copy_field_to_field(cur, K, D, src, dst)
    prog.update(p)
    link(prog, cur, exit_state)
    return exit_state


def emit_add(prog, entry, K, D, d, a, b, exit_state=None):
    """ADD d, a, b. Четыре маршрута (см. анализ)."""
    if exit_state is None:
        exit_state = new_state('ad_x')
    da = a if isinstance(a, str) else None
    db = b if isinstance(b, str) else None
    cur = entry
    if da is None and db is None:
        return emit_const_field(prog, cur, K, D, field_of(K, D, d), a + b,
                                exit_state=exit_state)
    if da is None:                       # a — константа, b — поле
        f_b, f_d = field_of(K, D, b), field_of(K, D, d)
        if f_b != f_d:
            cur = emit_const_field(prog, cur, K, D, f_d, a)          # затир d
            p, cur = copy_field_to_field(cur, K, D, f_b, f_d)
            prog.update(p)
        else:
            cur = emit_append_units(prog, cur, K, D, f_d, a)
    elif db is None:                     # b — константа, a — поле
        f_a, f_d = field_of(K, D, a), field_of(K, D, d)
        if f_a != f_d:
            cur = emit_const_field(prog, cur, K, D, f_d, b)          # затир d
            p, cur = copy_field_to_field(cur, K, D, f_a, f_d)
            prog.update(p)
        else:
            cur = emit_append_units(prog, cur, K, D, f_d, b)
    else:                                # оба поля
        f_a, f_b, f_d = field_of(K, D, a), field_of(K, D, b), field_of(K, D, d)
        if f_d == f_a == f_b:
            scratch = temp_field(K, D, D - 1)   # analyze поднял D на +1 для alias
            cur = emit_const_field(prog, cur, K, D, scratch, 0)      # затир скретча
            cur = emit_copy_field(prog, cur, K, D, f_a, scratch, erase=False)
            p, cur = copy_field_to_field(cur, K, D, scratch, f_d)
            prog.update(p)
        elif f_d == f_a:
            p, cur = copy_field_to_field(cur, K, D, f_b, f_d)
            prog.update(p)
        elif f_d == f_b:
            p, cur = copy_field_to_field(cur, K, D, f_a, f_d)
            prog.update(p)
        else:
            cur = emit_const_field(prog, cur, K, D, f_d, 0)          # затир d
            p, cur = copy_field_to_field(cur, K, D, f_a, f_d)
            prog.update(p)
            p, cur = copy_field_to_field(cur, K, D, f_b, f_d)
            prog.update(p)
    link(prog, cur, exit_state)
    return exit_state


def emit_expr_to_temp0(prog, entry, K, D, expr, exit_state):
    """value-RET: вычислить expr в темп T_0 умирающего кадра."""
    f0 = temp_field(K, D, 0)
    if isinstance(expr, int):
        return emit_const_field(prog, entry, K, D, f0, expr,
                                exit_state=exit_state)
    return emit_copy_field(prog, entry, K, D, field_of(K, D, expr), f0,
                           exit_state=exit_state)


# ───────────────────────────── emit_call ─────────────────────────────

def emit_call(prog, entry, K_c, D_c, K_f, D_f, args, dst, call_index,
              body_entry, site_reg, cont, exit_state=None):
    """Полная фаза CALL: staging → pre-erase приёмника → CallPhase.
    exit_state — вход тела f (CallPhase посадит на MARK нового кадра)."""
    if exit_state is None:
        exit_state = new_state('cll_x')
    n = len(args)
    cur = entry
    for i, a in enumerate(args):
        f_i = temp_field(K_c, D_c, i)
        p, cur = erase_field_content(cur, K_c, D_c, f_i)
        prog.update(p)
        if isinstance(a, int):
            cur = emit_const_field(prog, cur, K_c, D_c, f_i, a, erase=False)
        else:
            cur = emit_copy_field(prog, cur, K_c, D_c, field_of(K_c, D_c, a),
                                  f_i, erase=False)
    if dst is not None:
        p, cur = erase_field_content(cur, K_c, D_c, temp_field(K_c, D_c, n))
        prog.update(p)
    call = CallPhase(K_c, D_c, K_f, D_f, n, call_index, exit_state=body_entry)
    prog.update(call.program)
    link(prog, cur, call.entry)
    site_reg[call_index] = {
        'K_c': K_c, 'D_c': D_c, 'n': n,
        'dst': field_of(K_c, D_c, dst) if dst is not None else None,
        'cont': cont,
    }
    return exit_state, call.entry


# ───────────────────── многосайтовый RET-диспетч ─────────────────────

def build_multisite_ret(prog, entry, K_f, D_f, sites):
    """RET функции f: диспетч по полю ret ДО мутаций.
    sites: {ci: {'K_c','D_c','n','dst'|None,'cont'}}.
    Ветка ci: назад на MARK умирающего → предохранитель → (value)
    RetCopyResult → затир кадра → лифт влево → приёмник сайта → cont."""
    r_idx = ret_field(K_f, D_f)
    F = frame_field_count(K_f, D_f)
    # CallPhase пишет ret = ci + 1 единиц; ветка ci срабатывает на ci+1-й
    M = max(sites) if sites else 0
    counters = [new_state('mr_c') for _ in range(M + 2)]

    _wire(prog, entry, {s: (ERROR_STATE, s, 0) for s in ALL if s != MARK})
    anchor_sym = MARK if r_idx == 0 else SEP
    p, at_anchor = move_fields(entry, +1, r_idx)
    prog.update(p)
    _wire(prog, at_anchor,
          {anchor_sym: (counters[0], None, +1),
           **{s: (ERROR_STATE, s, 0) for s in ALL if s != anchor_sym}})

    for i, st in enumerate(counters):
        if i < M + 1:
            prog[(st, ONE)] = (counters[i + 1], None, +1)
        else:
            prog[(st, ONE)] = (ERROR_STATE, ONE, 0)
        for s in (MARK, DEAD, CRUMB, BLANK):
            prog[(st, s)] = (ERROR_STATE, s, 0)
        if (i - 1) not in sites:
            prog[(st, SEP)] = (ERROR_STATE, SEP, 0)
            continue

        site = sites[i - 1]
        K_c, D_c, n = site['K_c'], site['D_c'], site['n']
        b = new_state('mr_b')
        prog[(st, SEP)] = (b, None, 0)
        p, at_mark = move_fields(b, -1, F)
        prog.update(p)

        fuse = new_state('mr_fs')
        fuse_l = new_state('mr_fsl')
        prog[(at_mark, MARK)] = (fuse, None, 0)
        prog[(fuse, MARK)] = (fuse_l, None, -1)
        for s in (SEP, ONE, DEAD, CRUMB):
            prog[(fuse, s)] = (ERROR_STATE, s, 0)
        prog[(fuse, BLANK)] = (ERROR_STATE, BLANK, 0)

        if site['dst'] is not None:                    # value-сайт
            rcp = RetCopyResult(K_f, D_f, K_c, D_c, n, new_state('mr_rcx'))
            er = RetEraseFrame(K_f, D_f, exit_state=new_state('mr_erx'))
            prog.update(rcp.program)
            link(prog, rcp.exit_state, er.entry)
            prog.update(er.program)
            entry_to, after = rcp.entry, er.exit_state
        else:                                          # void-сайт
            er = RetEraseFrame(K_f, D_f, exit_state=new_state('mr_erx'))
            prog.update(er.program)
            entry_to, after = er.entry, er.exit_state
        for s in (SEP, ONE, DEAD, CRUMB):
            prog[(fuse_l, s)] = (entry_to, s, +1)
        prog[(fuse_l, BLANK)] = (ERROR_STATE, BLANK, 0)

        walk = new_state('mr_sw')                      # лифт влево
        prog[(after, BLANK)] = (walk, None, -1)
        for s in (BLANK, SEP, ONE, DEAD):
            prog[(walk, s)] = (walk, None, -1)
        if site['dst'] is not None:                    # приёмник только у value-сайта
            t_n = temp_field(K_c, D_c, n)
            if site['dst'] != t_n:
                recv = new_state('mr_recv')
                prog[(walk, MARK)] = (recv, None, 0)
                p, e2 = erase_field_content(recv, K_c, D_c, site['dst'])
                prog.update(p)
                p, e3 = copy_field_to_field(e2, K_c, D_c, t_n, site['dst'])
                prog.update(p)
                link(prog, e3, site['cont'])
            else:
                prog[(walk, MARK)] = (site['cont'], None, 0)
        else:
            prog[(walk, MARK)] = (site['cont'], None, 0)


# ───────────────────────────── compile ─────────────────────────────

# ───────────────── SUB/JZ: kill-макросы, emit_sub, emit_jz ─────────────────

def emit_kill_one(prog, entry, K, D, field_idx, exit_state=None, sat_exit=None):
    """Убить левейшую единицу поля (ONE → DEAD). Пустое поле (DEAD* SEP)
    — путь насыщения. Вход/выход: MARK кадра."""
    if exit_state is None:
        exit_state = new_state('ko_x')
    if sat_exit is None:
        sat_exit = exit_state
    p, cur = move_fields(entry, +1, field_idx)
    prog.update(p)
    step = new_state('ko_s')
    anchor_sym = MARK if field_idx == 0 else SEP
    prog[(cur, anchor_sym)] = (step, None, +1)
    for s in ALL:
        if s != anchor_sym:
            prog[(cur, s)] = (ERROR_STATE, s, 0)
    slk = new_state('ko_k')
    sls = new_state('ko_e')
    prog[(step, ONE)] = (slk, DEAD, 0)             # убить левейшую единицу
    prog[(step, DEAD)] = (step, None, +1)          # мёртвый префикс
    prog[(step, SEP)] = (sls, None, 0)             # пустое поле — насыщение
    for s in (MARK, CRUMB, BLANK):
        prog[(step, s)] = (ERROR_STATE, s, 0)
    sl1, _ = scan_left_to_mark(slk, exit_state)
    prog.update(sl1)
    sl2, _ = scan_left_to_mark(sls, sat_exit)
    prog.update(sl2)
    return exit_state


def kill_const_chain(prog, entry, K, D, field_idx, k, exit_state=None):
    """Убить до k единиц поля (статический цикл, ранний выход при насыщении)."""
    if exit_state is None:
        exit_state = new_state('kcc_x')
    cur = entry
    for i in range(k):
        target = exit_state if i == k - 1 else new_state('kcc')
        cur = emit_kill_one(prog, cur, K, D, field_idx,
                            exit_state=target, sat_exit=exit_state)
    if k == 0:
        link(prog, entry, exit_state)
    return exit_state


def emit_kill_loop(prog, entry, K, D, dst_idx, src_idx, exit_state=None):
    """Цикл: на каждую единицу src — убить одну единицу dst. Крошка ходит
    по src с восстановлением (src цел и на выходе, и при насыщении dst).
    Вход/выход: MARK кадра, крошек нет."""
    if exit_state is None:
        exit_state = new_state('kl_x')
    s_anchor = MARK if src_idx == 0 else SEP
    d_anchor = MARK if dst_idx == 0 else SEP

    def wire_step(cur, anchor_sym, nxt):
        prog[(cur, anchor_sym)] = (nxt, None, +1)
        for s in ALL:
            if s != anchor_sym:
                prog[(cur, s)] = (ERROR_STATE, s, 0)

    def go_src(from_mark, crumb_st, end_st):
        """MARK → якорь src → DEAD*/ONE* → крошка (crumb_st) или конец (end_st)."""
        mv, cur = move_fields(from_mark, +1, src_idx)
        prog.update(mv)
        st = new_state('kl_ss')
        wire_step(cur, s_anchor, st)
        walk = new_state('kl_sw')
        prog[(st, DEAD)] = (walk, None, +1)
        prog[(st, ONE)] = (walk, None, +1)
        prog[(st, SEP)] = (end_st, None, 0)
        for s in (MARK, BLANK):
            prog[(st, s)] = (ERROR_STATE, s, 0)
        prog[(st, CRUMB)] = (crumb_st, None, 0)   # крошка на 1-й клетке (1-й виток)
        prog[(walk, DEAD)] = (walk, None, +1)
        prog[(walk, ONE)] = (walk, None, +1)
        prog[(walk, CRUMB)] = (crumb_st, None, 0)
        for s in (MARK, SEP, BLANK):
            prog[(walk, s)] = (ERROR_STATE, s, 0)

    # посадка: MARK → якорь src → DEAD* → левейшая ONE → крошка 'x'
    mv0, c0 = move_fields(entry, +1, src_idx)
    prog.update(mv0)
    p0 = new_state('kl_p0')
    wire_step(c0, s_anchor, p0)
    crumb1 = new_state('kl_c1')
    plant_empty = new_state('kl_pe')
    prog[(p0, DEAD)] = (p0, None, +1)
    prog[(p0, ONE)] = (crumb1, 'x', 0)
    prog[(p0, SEP)] = (plant_empty, None, 0)       # источник пуст
    for s in (MARK, CRUMB, BLANK):
        prog[(p0, s)] = (ERROR_STATE, s, 0)
    sl0, _ = scan_left_to_mark(plant_empty, exit_state)
    prog.update(sl0)
    sl1, nav_d = scan_left_to_mark(crumb1, new_state('kl_d'))
    prog.update(sl1)

    # виток: kill-ветка — nav_d → dst → DEAD* → ONE → DEAD
    mv1, cd = move_fields(nav_d, +1, dst_idx)
    prog.update(mv1)
    ds = new_state('kl_ds')
    wire_step(cd, d_anchor, ds)
    ak = new_state('kl_ak')
    sat = new_state('kl_sat')
    prog[(ds, DEAD)] = (ds, None, +1)
    prog[(ds, ONE)] = (ak, DEAD, 0)
    prog[(ds, SEP)] = (sat, None, 0)               # насыщение dst
    for s in (MARK, CRUMB, BLANK):
        prog[(ds, s)] = (ERROR_STATE, s, 0)
    sl2, nav_s = scan_left_to_mark(ak, new_state('kl_s'))
    prog.update(sl2)

    # виток: nav_s → src → DEAD*/ONE* → крошка → восстановить → шаг вправо
    crumb_st, end_st = new_state('kl_c2'), new_state('kl_c3')
    go_src(nav_s, crumb_st, end_st)
    for s in ALL:                                  # крошка обязана найтись
        prog[(end_st, s)] = (ERROR_STATE, s, 0)
    adv = new_state('kl_ad')
    prog[(crumb_st, CRUMB)] = (adv, ONE, +1)       # восстановить и шагнуть
    for s in ALL:
        if s != CRUMB:
            prog[(crumb_st, s)] = (ERROR_STATE, s, 0)
    back_l = new_state('kl_l')
    back_e = new_state('kl_l2')
    prog[(adv, ONE)] = (back_l, CRUMB, 0)          # крошка переезжает
    prog[(adv, SEP)] = (back_e, None, 0)           # источник исчерпан
    for s in (MARK, DEAD, CRUMB, BLANK):
        prog[(adv, s)] = (ERROR_STATE, s, 0)
    sl3, _ = scan_left_to_mark(back_l, nav_d)      # следующий виток
    prog.update(sl3)
    sl4, _ = scan_left_to_mark(back_e, exit_state)
    prog.update(sl4)

    # насыщение: назад к крошке, восстановить, выйти (src цел)
    sl5, sat_home = scan_left_to_mark(sat, new_state('kl_s2'))
    prog.update(sl5)
    crumb_st2, end_st2 = new_state('kl_c4'), new_state('kl_c5')
    go_src(sat_home, crumb_st2, end_st2)
    for s in ALL:
        prog[(end_st2, s)] = (ERROR_STATE, s, 0)
    back_s = new_state('kl_l3')
    prog[(crumb_st2, CRUMB)] = (back_s, ONE, 0)    # восстановить и остаться
    for s in ALL:
        if s != CRUMB:
            prog[(crumb_st2, s)] = (ERROR_STATE, s, 0)
    sl6, _ = scan_left_to_mark(back_s, exit_state)
    prog.update(sl6)
    return exit_state


def emit_sub(prog, entry, K, D, d, a, b, exit_state=None):
    """SUB d, a, b: d = max(0, va − vb); a и b сохраняются (кроме d == b)."""
    if exit_state is None:
        exit_state = new_state('sub_x')
    f_d = field_of(K, D, d)
    f_a = field_of(K, D, a) if isinstance(a, str) else None
    f_b = field_of(K, D, b) if isinstance(b, str) else None
    cur = entry
    if f_a is None and f_b is None:
        return emit_const_field(prog, cur, K, D, f_d, max(0, a - b),
                                exit_state=exit_state)
    if f_b is None:                          # b — константа k
        if f_d == f_a:
            cur = kill_const_chain(prog, cur, K, D, f_d, b, exit_state)
        else:
            cur = emit_copy_field(prog, cur, K, D, f_a, f_d)
            cur = kill_const_chain(prog, cur, K, D, f_d, b, exit_state)
    elif f_a is None:                        # a — константа c
        if f_d != f_b:
            cur = emit_const_field(prog, cur, K, D, f_d, a)
            cur = emit_kill_loop(prog, cur, K, D, f_d, f_b, exit_state)
        else:                                # d == b: снапшот
            S = temp_field(K, D, D - 1)
            cur = emit_const_field(prog, cur, K, D, S, 0)
            p, cur = copy_field_to_field(cur, K, D, f_b, S)
            prog.update(p)
            cur = emit_const_field(prog, cur, K, D, f_d, a)
            cur = emit_kill_loop(prog, cur, K, D, f_d, S, exit_state)
    else:                                    # оба поля
        if f_d == f_a == f_b:
            cur = emit_const_field(prog, cur, K, D, f_d, 0,
                                   exit_state=exit_state)
        elif f_d == f_a:
            cur = emit_kill_loop(prog, cur, K, D, f_d, f_b, exit_state)
        elif f_d == f_b:
            S = temp_field(K, D, D - 1)
            cur = emit_const_field(prog, cur, K, D, S, 0)
            p, cur = copy_field_to_field(cur, K, D, f_b, S)
            prog.update(p)
            cur = emit_copy_field(prog, cur, K, D, f_a, f_d)
            cur = emit_kill_loop(prog, cur, K, D, f_d, S, exit_state)
        else:
            cur = emit_copy_field(prog, cur, K, D, f_a, f_d)
            cur = emit_kill_loop(prog, cur, K, D, f_d, f_b, exit_state)
    if cur != exit_state:
        link(prog, cur, exit_state)
    return exit_state


def emit_jz(prog, entry, K, D, field_idx, zero_state, exit_state):
    """JZ поле, метка: ноль (DEAD* SEP) → zero_state, неноль → exit_state.
    Вход/выход: MARK кадра в обеих ветках."""
    p, cur = move_fields(entry, +1, field_idx)
    prog.update(p)
    step = new_state('jz_s')
    anchor_sym = MARK if field_idx == 0 else SEP
    prog[(cur, anchor_sym)] = (step, None, +1)
    for s in ALL:
        if s != anchor_sym:
            prog[(cur, s)] = (ERROR_STATE, s, 0)
    w = new_state('jz_w')
    zslm = new_state('jz_zl')
    nslm = new_state('jz_nl')
    prog[(step, DEAD)] = (w, None, +1)
    prog[(step, SEP)] = (zslm, None, 0)            # пустое поле — ноль
    prog[(step, ONE)] = (nslm, None, 0)            # неноль
    for s in (MARK, CRUMB, BLANK):
        prog[(step, s)] = (ERROR_STATE, s, 0)
    prog[(w, DEAD)] = (w, None, +1)
    prog[(w, SEP)] = (zslm, None, 0)
    prog[(w, ONE)] = (nslm, None, 0)
    for s in (MARK, CRUMB, BLANK):
        prog[(w, s)] = (ERROR_STATE, s, 0)
    sl1, _ = scan_left_to_mark(zslm, zero_state)
    prog.update(sl1)
    sl2, _ = scan_left_to_mark(nslm, exit_state)
    prog.update(sl2)
    return exit_state


def compile_program(prog):
    """→ (program, geom, body_entry). Двухпроходная сборка: сначала
    entry-состояния инструкций (LABEL прозрачен, JZ целится вперёд),
    затем тела и RET-фазы."""
    geom = analyze(prog)
    call_counter = {}
    sites = {}
    program = {}

    # проход 1: entry-состояния инструкций
    entries = {}
    body_entry = {}
    for name, body in prog.items():
        e = {k: new_state(f'e_{name}_{k}') for k, op in enumerate(body)
             if op[0] != 'LABEL'}
        last = e.get(len(body) - 1)
        for k in range(len(body) - 1, -1, -1):
            if body[k][0] == 'LABEL':
                assert last is not None, f'{name}: LABEL за RET'
                e[k] = last                      # LABEL прозрачен
            else:
                last = e[k]
        entries[name] = e
        body_entry[name] = e[0]

    # проход 2: тела
    K_m, D_m = geom['main']
    init = InitPhase(K_m, D_m, exit_state=body_entry['main'])
    program.update(flatten_init(init.program))

    ret_entry_by_name = {}
    for name, body in prog.items():
        K, D = geom[name]
        ret_entry = None if name == 'main' else new_state('ret_' + name)
        ret_entry_by_name[name] = ret_entry
        e = entries[name]
        label_pc = {op[1]: k for k, op in enumerate(body) if op[0] == 'LABEL'}
        for k, op in enumerate(body):
            kind = op[0]
            if kind == 'LABEL':
                continue
            cur = e[k]
            nxt = e[k + 1] if k + 1 < len(body) else None
            if kind == 'SET':
                cur = emit_const_field(program, cur, K, D,
                                       field_of(K, D, op[1]), op[2],
                                       exit_state=nxt)
            elif kind == 'COPY':
                cur = emit_copy_field(program, cur, K, D,
                                      field_of(K, D, op[2]),
                                      field_of(K, D, op[1]), exit_state=nxt)
            elif kind == 'ADD':
                cur = emit_add(program, cur, K, D, op[1], op[2], op[3],
                               exit_state=nxt)
            elif kind == 'SUB':
                cur = emit_sub(program, cur, K, D, op[1], op[2], op[3],
                               exit_state=nxt)
            elif kind == 'JZ':
                lt = label_pc[op[2]]
                assert lt != k, f'{name}[{k}]: JZ на собственную метку {op[2]!r}'
                emit_jz(program, cur, K, D, field_of(K, D, op[1]),
                        e[lt], nxt)
            elif kind == 'CALL':
                f2, args, dst = op[1], op[2], op[3]
                K2, D2 = geom[f2]
                ci = call_counter.get(f2, 0)
                call_counter[f2] = ci + 1
                sites.setdefault(f2, {})
                _, _ = emit_call(program, cur, K, D, K2, D2, args, dst,
                                 ci, body_entry[f2], sites[f2], cont=nxt,
                                 exit_state=nxt)
                cur = nxt
            elif kind == 'RET':
                if name == 'main':
                    expr = op[1]
                    if expr is None or expr == 's0':
                        link(program, cur, ACCEPT_STATE)
                    else:
                        s0 = slot_field(K, D, 0)
                        if isinstance(expr, int):
                            cur = emit_const_field(program, cur, K, D, s0,
                                                   expr, exit_state=ACCEPT_STATE)
                        else:
                            cur = emit_copy_field(program, cur, K, D,
                                                  field_of(K, D, expr), s0,
                                                  exit_state=ACCEPT_STATE)
                else:
                    if op[1] is None:
                        link(program, cur, ret_entry)
                    elif is_temp(op[1]) and int(op[1][1:]) == 0:
                        # RET T0: носитель уже в T0 (копия в себя запрещена)
                        link(program, cur, ret_entry)
                    else:
                        cur = emit_expr_to_temp0(program, cur, K, D, op[1],
                                                 exit_state=ret_entry)
    for name in prog:
        if name == 'main' or name not in sites:
            continue
        K, D = geom[name]
        disp_entry = new_state('rte_' + name)
        link(program, ret_entry_by_name[name], disp_entry)
        build_multisite_ret(program, disp_entry, K, D, sites[name])
    return program, geom, body_entry


# ───────────────────────────── исполнитель ─────────────────────────────

def tape_to_dict(s):
    return {i: c for i, c in enumerate(s) if c != BLANK}


def tape_from_cells(cells):
    return {i: c for i, c in enumerate(cells) if c != BLANK}


def flatten_init(nested):
    """InitPhase.program: {st: {sym: (write, move, next)}} →
    {(st, sym): (next, write, move)}."""
    SHIFT = {'R': 1, 'L': -1, 'S': 0}
    flat = {}
    for st, row in nested.items():
        for sym, (w, mv, nx) in row.items():
            flat[(st, sym)] = (nx, w, SHIFT.get(mv, mv))
    return flat


def run_traced(program, entry, tape_dict, head, max_steps=60000, tail=40):
    """Исполнитель с журналом последних `tail` шагов.
    → (tape, head, state, log)."""
    tape = dict(tape_dict)
    h, st = head, entry
    log = []
    for step in range(max_steps):
        if st in HALT_STATES:
            return tape, h, st, log
        sym = tape.get(h, BLANK)
        rule = program.get((st, sym))
        if rule is None:
            log.append(('NO_RULE', st, h, sym))
            return tape, h, st, log
        log.append((step, st, h, sym))
        if len(log) > tail:
            log.pop(0)
        nxt, wr, mv = rule
        if wr is not None:
            if wr == BLANK:
                tape.pop(h, None)
            else:
                tape[h] = wr
        h += mv
        st = nxt
    raise RuntimeError('step limit exceeded')


def house_slots(tape, K_m, D_m):
    mark = min(i for i, c in tape.items() if c == MARK)
    ff = frame_fields(tape, mark, K_m, D_m)
    return [ff[i][1] for i in range(K_m)]


def run_machine(prog, args, max_steps=200000):
    """Дом строится напрямую make_frame (заглушка InitPhase); вход — тело main."""
    program, geom, body_entry = compile_program(prog)
    K_m, D_m = geom['main']
    slots = list(args[:K_m]) + [0] * max(0, K_m - len(args))
    td = tape_from_cells(make_frame(slots + [0] * D_m + [0]))
    tape, h, st, log = run_traced(program, body_entry['main'], td, 0,
                                  max_steps, tail=0)
    if st != ACCEPT_STATE:
        raise RuntimeError(f'машина остановилась в {st!r}')
    got = house_slots(tape, K_m, D_m)
    want, _ = interp(prog, args)
    return got, want


# ───────────────────────────── демо и тесты ─────────────────────────────

def demo(name, prog, args):
    try:
        got, want = run_machine(prog, args, max_steps=60000)
    except Exception as e:
        print(f'{name}: ОШИБКА {type(e).__name__}: {e}')
        return False
    ok = got == want
    print(f'{name}: машина {got} | оракул {want} | {"ok" if ok else "FAIL"}')
    return ok


if __name__ == '__main__':
    demo1 = {
        'main': [('SET', 's0', 5),
                 ('CALL', 'f', ['s0'], 's0'),
                 ('CALL', 'f', ['s0'], 's1'),
                 ('RET', None)],
        'f': [('ADD', 's0', 's0', 1), ('RET', 's0')],
    }
    demo2 = {   # void-вызов
        'main': [('SET', 's0', 2),
                 ('CALL', 'f', ['s0'], None),
                 ('RET', None)],
        'f': [('RET', None)],
    }
    demo3 = {   # вложенность main → a → b, value через T
        'main': [('SET', 's0', 3),
                 ('CALL', 'a', ['s0'], 'T0'),
                 ('RET', None)],
        'a': [('CALL', 'b', ['s0'], 's0'), ('RET', 's0')],
        'b': [('ADD', 's0', 's0', 2), ('RET', 's0')],
    }
    demo4 = {   # main-RET со значением + alias-ADD со скретчем
        'main': [('SET', 's0', 2),
                 ('ADD', 's1', 's0', 's0'),
                 ('RET', 's1')],
    }
    r = [demo('demo1', demo1, [5]), demo('demo2', demo2, [2]),
         demo('demo3', demo3, [3]), demo('demo4', demo4, [])]
    print('Все демо ok' if all(r) else 'Есть FAIL')
