"""
Тест коллизии RET: целевой слот занят (случай s0 <- f(s0)).

Проверяемая гипотеза: парковка результата СРАЗУ в целевой слот родителя
(до стирания кадра callee) безопасна даже при коллизии, потому что CALL
уже поглотил аргументы на этапе staging. Альтернатива (парковка в темп)
портит живые значения и отброшена.

Протокол RET:
  1. ret callee -> целевой слот родителя (затирающая запись + сдвиг хвоста);
  2. маркер сайта -> ret-поле РОДИТЕЛЯ (вставка в пустое поле);
  3. стирание кадра callee (справа налево до START);
  4. диспетчер: чтение маркера в ret родителя -> ветка приёмника.
"""
BLANK, START, SEP, ONE = '_', '$', '#', '1'

class Tape:
    def __init__(self, cells): self.cells = list(cells)
    def __str__(self): return ''.join(self.cells).rstrip(BLANK) or '<empty>'
    def write(self, i, ch):
        while len(self.cells) <= i: self.cells.append(BLANK)
        self.cells[i] = ch
    def read(self, i):
        return self.cells[i] if i < len(self.cells) else BLANK

class Frame:
    """START | #s0 | ... | #T0 | ... | #ret | #END"""
    def __init__(self, slots, temps, ret=''):
        self.slots, self.temps, self.ret = list(slots), list(temps), ret
    def cells(self):
        out = [START]
        for v in self.slots + self.temps:
            out += [SEP] + [ONE]*v
        out += [SEP] + list(self.ret) + [SEP]
        return out

def build(parent, callee):
    return Tape(parent.cells() + callee.cells() + [BLANK]*4)

def locate_frame(tape, head):
    assert tape.read(head) == START
    i = head + 1
    while tape.read(i) not in (START, BLANK):
        i += 1
    return head, i

def frame_fields(tape, head, K, D):
    """Области значений. Поля 0..K+D-1 — унарные, ret — общий скан (там маркер)."""
    left, _ = locate_frame(tape, head)
    spans, p = [], left + 1
    for j in range(K + D + 1):
        q = p + 1
        if j < K + D:
            while tape.read(q) == ONE: q += 1
        else:
            while tape.read(q) not in (SEP, BLANK, START): q += 1
        spans.append((p + 1, q))
        p = q
    return spans

def copy_ret_to_slot(tape, hp, hc, slot_idx, K, D):
    _, right = locate_frame(tape, hp)
    assert tape.read(right) == START
    r_ds, r_de = frame_fields(tape, hc, K, D)[K + D]
    value = tape.cells[r_ds:r_de]
    s_ds, s_de = frame_fields(tape, hp, K, D)[slot_idx]
    tape.cells[s_ds:s_de] = list(value)          # затирание + сдвиг хвоста
    return len(value)

def mark_parent_ret(tape, hp, marker, K, D):
    r_ds, r_de = frame_fields(tape, hp, K, D)[K + D]
    assert r_de == r_ds, "ret-поле родителя не пусто"
    tape.cells[r_ds:r_ds] = [marker]
    return r_ds

def erase_frame(tape, hc):
    left, right = locate_frame(tape, hc)
    for i in range(right - 1, left - 1, -1):
        tape.write(i, BLANK)
    return left

def dispatch(tape, hp, K, D, site_of):
    r_ds, _ = frame_fields(tape, hp, K, D)[K + D]
    return site_of[tape.read(r_ds)]

def frame_of(tape, hp, K=2, D=2):
    spans = frame_fields(tape, hp, K, D)
    def val(i):
        seg = tape.cells[spans[i][0]:spans[i][1]]
        return len(seg) if set(seg) <= {ONE} else ''.join(seg)
    return [val(i) for i in range(K)], [val(i) for i in range(K, K+D)], val(K+D)

def run_ret(parent, callee, target_slot, marker, site_of, K=2, D=2):
    tape = build(parent, callee)
    hp = tape.cells.index(START)
    hc = tape.cells.index(START, hp + 1)
    copy_ret_to_slot(tape, hp, hc, target_slot, K, D)
    mark_parent_ret(tape, hp, marker, K, D)
    _, right = locate_frame(tape, hp)
    erase_frame(tape, right)
    return tape, hp, dispatch(tape, hp, K, D, site_of)

# ---------------- тесты ----------------
def test_collision_and_controls():
    SITE = {'A': 'recv_A', 'B': 'recv_B'}
    cases = [
        ("A", Frame([3,0],[0,0]), Frame([3,0],[0,0],'1111111'), 0, 'A',
         ([7,0],[0,0],'A','recv_A')),   # коллизия: s0<-f(s0)
        ("B", Frame([3,0],[0,0]), Frame([3,0],[0,0],'1111111'), 1, 'A',
         ([3,7],[0,0],'A','recv_A')),   # контроль: слот не тронут
        ("C", Frame([0,0],[0,0]), Frame([0,0],[0,0],'11111'), 0, 'B',
         ([5,0],[0,0],'B','recv_B')),   # пустой слот, унарный ноль результата
        ("E", Frame([1,2],[0,0]), Frame([1,2],[0,0],'1111'), 0, 'A',
         ([4,2],[0,0],'A','recv_A')),   # рост значения слота
        ("F", Frame([9,1],[0,0]), Frame([9,1],[0,0],'11'), 0, 'A',
         ([2,1],[0,0],'A','recv_A')),   # усадка значения слота
        ("G", Frame([4,0],[0,0]), Frame([4,0],[0,0],''), 1, 'B',
         ([4,0],[0,0],'B','recv_B')),   # нулевой результат != маркер
    ]
    for name, parent, callee, tgt, mk, exp in cases:
        tape, hp, recv = run_ret(parent, callee, tgt, mk, SITE)
        slots, temps, ret = frame_of(tape, hp)
        assert (slots, temps, ret, recv) == exp, (name, slots, temps, ret, recv)
        # инвариант: после протокола маркер живёт в РОДИТЕЛЕ, кадр callee стёрт
        assert tape.cells.count(START) == 1
    print("test_collision_and_controls: OK (6 кейсов)")

def test_temp_parking_is_trap():
    # альтернатива "парковать в темп" уничтожает живое значение T0=9
    SITE = {'A': 'recv_A', 'B': 'recv_B'}
    parent, callee = Frame([3,0],[9,0]), Frame([3,0],[0,0],'1111111')
    tape = build(parent, callee)
    hp = tape.cells.index(START)
    _, right = locate_frame(tape, hp)
    r_ds, r_de = frame_fields(tape, right, 2, 2)[4]
    t0_ds, t0_de = frame_fields(tape, hp, 2, 2)[2]
    tape.cells[t0_ds:t0_de] = list(tape.cells[r_ds:r_de])
    slots, temps, ret = frame_of(tape, hp)
    assert temps[0] == 7   # 9 безвозвратно потеряно
    print("test_temp_parking_is_trap: OK (ловушка подтверждена)")

if __name__ == '__main__':
    test_collision_and_controls()
    test_temp_parking_is_trap()
    print("ВСЕ ТЕСТЫ ПРОЙДЕНЫ")
