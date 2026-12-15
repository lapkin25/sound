
"""progs_v03.py — эталонные sound-v0.3 программы (hand-written) для сверки
трёх уровней: run_v03 / interp (машина) / run_machine (лента)."""

def P(K, code, main='main'):
    return {'format': 'sound-v0.3', 'K': K, 'main': main, 'code': dict(code)}

def SET(a, m):   return {'SET':  {'a': a, 'm': m}}
def COPY(a, b):  return {'COPY': {'a': a, 'b': b}}
def ADD(a, b, c):return {'ADD':  {'a': a, 'b': b, 'c': c}}
def SUB(a, b, c):return {'SUB':  {'a': a, 'b': b, 'c': c}}
def JZ(a, to):   return {'JZ':   {'a': a, 'to': to}}
def CALL(f, n):  return {'CALL': {'f': f, 'n': n}}
RET = {'RET': {}}
def UNJMP(T, to): return [SET(T, 0), JZ(T, to)]

PRED = P(1, {'main': [CALL('pred', 1), RET],
             'pred': [SUB('s0', 's0', 1), RET]})

SUB2 = P(2, {'sub2': [JZ('s1', 8), COPY('T0', 's0'), COPY('s0', 's1'),
                      CALL('pred', 1), COPY('s1', 's0'), COPY('s0', 'T0')]
                     + UNJMP('T9', 0) + [RET],
             'pred': PRED['code']['pred']}, main='sub2')

ADD2 = P(2, {'add2': [JZ('s1', 5), ADD('s0', 's0', 1), SUB('s1', 's1', 1)]
                     + UNJMP('T9', 0) + [RET]}, main='add2')

MUL  = P(2, {'mul': [JZ('s1', 6), COPY('T0', 's0'), SUB('s1', 's1', 1),
                     CALL('mul', 2), ADD('s0', 's0', 'T0'), RET,
                     SET('s0', 0), RET]}, main='mul')

FIB  = P(1, {'fib': [JZ('s0', 11), CALL('pred', 1), JZ('s0', 11),
                     COPY('T1', 's0'), CALL('fib', 1), COPY('T2', 's0'),
                     COPY('s0', 'T1'), CALL('pred', 1), CALL('fib', 1),
                     ADD('s0', 'T2', 's0'), RET,
                     SET('s0', 1), RET],
             'pred': PRED['code']['pred']}, main='fib')

SUM  = P(1, {'sum': [JZ('s0', 5), COPY('T0', 's0'), CALL('pred', 1),
                     CALL('sum', 1), ADD('s0', 's0', 'T0'), RET],
             'pred': PRED['code']['pred']}, main='sum')

# lt(a,b)=1 если a<b: ifz b {0} else {ifz a {1} else {lt(pred a, pred b)}}
LT = P(2, {'lt': [JZ('s1', 10), JZ('s0', 12), CALL('pred', 1), COPY('T0', 's0'),
                  COPY('s0', 's1'), CALL('pred', 1), COPY('s1', 's0'),
                  COPY('s0', 'T0')] + UNJMP('T9', 0)
                 + [SET('s0', 0), RET, SET('s0', 1), RET]}, main='lt')
# раскладка: 0 JZ s1->10, 1 JZ s0->12, 2..7 тело, 8,9 UNJMP->0, 10 SET s0 0,
# 11 RET(mid), 12 SET s0 1, 13 RET(final)

GCD = P(2, {'gcd': [JZ('s1', 14), COPY('T0', 's1'), COPY('T1', 's0'),
                    CALL('lt', 2), COPY('s1', 'T0'), JZ('s0', 11),
                    COPY('T2', 's0'), COPY('s0', 's1'), COPY('s1', 'T2'),
                    CALL('gcd', 2), RET,
                    SUB('s0', 's0', 's1'), CALL('gcd', 2), RET],
            'lt': LT['code']['lt']}, main='gcd')
# раскладка: 0 JZ s1->14, 1..4, 5 JZ s0->11, 6..9 (CALL gcd@9), 10 RET(mid),
# 11 SUB, 12 CALL gcd, 13 RET(mid), 14 RET(final)

DIV = P(2, {'div': [CALL('lt', 2), JZ('s0', 6), SUB('s0', 's0', 's1'),
                    CALL('div', 2), ADD('s0', 's0', 1), RET,
                    SET('s0', 0), RET],
            'lt': LT['code']['lt']}, main='div')

IFZ_THEN = P(1, {'main': [JZ('s0', 2), SET('s0', 5), RET]})
IFZ_ELSE = P(1, {'main': [JZ('s0', 2), SET('s0', 7), RET]})
IFZ_ELSE2 = P(1, {'main': [JZ('s0', 4), SET('s0', 7), SET('T9', 0),
                           JZ('T9', 5), SET('s0', 5), RET]})

# ifz pred(x) {return 1} return 2 (регрессия «загадки g»)
G_MYST = P(1, {'g': [CALL('pred', 1), JZ('s0', 4), SET('s0', 2), RET,
                     SET('s0', 1), RET],
               'pred': PRED['code']['pred']}, main='g')

# let-цепочка: живые темпы переживают CALL
LETCHAIN = P(2, {'main': [CALL('pred', 1), COPY('T0', 's0'), COPY('s0', 'T0'),
                          CALL('pred', 1), COPY('T1', 's0'), COPY('s0', 'T0'),
                          COPY('s1', 'T1'), CALL('add2', 2), RET],
                 'add2': ADD2['code']['add2']})

ROMB = P(2, {'main': [CALL('f', 1), RET],
             'f': [COPY('T0', 's0'), CALL('h', 1), COPY('T1', 's0'),
                   COPY('s0', 'T0'), CALL('h', 1), COPY('s1', 's0'),
                   COPY('s0', 'T1'), CALL('add2', 2), RET],
             'h': [SUB('s0', 's0', 1), RET],
             'add2': ADD2['code']['add2']})

SHUF = P(2, {'main': [COPY('T0', 's0'), SET('s0', 2), SET('s1', 3),
                      CALL('mul', 2), COPY('T1', 's0'), COPY('s0', 'T0'),
                      CALL('pred', 1), COPY('T2', 's0'), COPY('s0', 'T1'),
                      COPY('s1', 'T2'), CALL('add2', 2), RET],
             'mul': MUL['code']['mul'], 'pred': PRED['code']['pred'],
             'add2': ADD2['code']['add2']})

ZERO = P(1, {'main': [CALL('zero', 0), RET],
             'zero': [SET('s0', 7), RET]})

SPILL8 = P(8, {'main': [COPY(f'T{i}', f's{i}') for i in range(8)]
                       + [CALL('pred', 1)]
                       + [COPY(f's{i}', f'T{i}') for i in range(1, 8)]
                       + [RET],
               'pred': PRED['code']['pred']})

CASES = [
    ('pred', PRED, [0], 0), ('pred', PRED, [5], 4),
    ('sub2', SUB2, [5, 3], 2), ('sub2', SUB2, [0, 0], 0), ('sub2', SUB2, [0, 2], 0),
    ('add2', ADD2, [5, 3], 8), ('add2', ADD2, [0, 0], 0),
    ('mul', MUL, [3, 2], 6), ('mul', MUL, [7, 0], 0), ('mul', MUL, [0, 4], 0),
    ('fib', FIB, [0], 1), ('fib', FIB, [1], 1), ('fib', FIB, [5], 8),
    ('sum', SUM, [0], 0), ('sum', SUM, [5], 15), ('sum', SUM, [10], 55),
    ('lt', LT, [2, 3], 1), ('lt', LT, [3, 2], 0), ('lt', LT, [0, 0], 0), ('lt', LT, [0, 2], 1),
    ('gcd', GCD, [6, 4], 2), ('gcd', GCD, [4, 6], 2), ('gcd', GCD, [5, 3], 1),
    ('gcd', GCD, [0, 0], 0), ('gcd', GCD, [9, 6], 3),
    ('div', DIV, [6, 2], 3), ('div', DIV, [7, 2], 3), ('div', DIV, [3, 5], 0),
    ('ifz-then', IFZ_THEN, [0], 5), ('ifz-then', IFZ_THEN, [3], 3),
    ('ifz-else', IFZ_ELSE, [0], 0), ('ifz-else', IFZ_ELSE, [1], 7),
    ('ifz-else2', IFZ_ELSE2, [0], 5), ('ifz-else2', IFZ_ELSE2, [1], 7),
    ('g-myst', G_MYST, [1], 1), ('g-myst', G_MYST, [2], 2),
    ('letchain', LETCHAIN, [6], 9),
    ('romb', ROMB, [4], 6),
    ('shuf', SHUF, [3], 8),
    ('zero', ZERO, [], 7),
    ('spill8', SPILL8, [9, 1, 2, 3, 4, 5, 6, 7], 8),
]
