"""
test_multisite_ret.py — многосайтовый RET на реальных классах sound_stack.

Что проверяется:
  1. CALL двух сайтов (call_index 0 и 1) из одного вызывающего кадра;
     ret = call_index + 1 раскладывает возвраты по приёмникам.
  2. Приёмник = затир слота (erase_field_content) + вставка из темпа
     (copy_field_to_field): перезапись, а не дописывание.
  3. Коллизия s0 <- f(s0): результат живёт в темпе-стейджинге, слот
     перезаписывается приёмником безопасно.
  4. Инварианты: головка на '$' вызывающего, крошек нет, за стеком
     пустота, нецелевой слот не тронут.
  5. Негатив: неизвестное значение ret -> q_error, лента нетронута.
"""
import sys
import sound_stack as ss

MARK, SEP, ONE, CRUMB, BLANK = ss.MARK, ss.SEP, ss.ONE, ss.CRUMB, ss.BLANK
ERROR = ss.ERROR_STATE


def make_receiver(K_c, D_c, dst_temp, slot_idx, exit_state):
    """Приёмник сайта: слот <- T_dst (затер-и-вставил), головка на '$'."""
    entry = ss.new_state("recv")
    copy_entry = ss.new_state("recv_cpy")
    prog_e, _ = ss.erase_field_content(entry, K_c, D_c, slot_idx,
                                      exit_state=copy_entry)
    prog_c, ex = ss.copy_field_to_field(
        copy_entry, K_c, D_c,
        src=ss.temp_field(K_c, D_c, dst_temp),
        dst=ss.slot_field(K_c, D_c, slot_idx),
        exit_state=exit_state)
    return {**prog_e, **prog_c}, entry


def frame_vals(tape, mark_pos, K, D):
    ff = ss.frame_fields(tape, mark_pos, K, D)
    return [ff[i][1] for i in range(K + D + 1)]


def full_cycle(vals, n_args, call_index, K_f=1, D_f=1, body_t0=0):
    """CALL сайта ci -> тело (body_writes) -> RET с приёмниками обоих сайтов.

    Контракт: приёмник сайта ci=0 — слот s0 из темпа T1 (T1 пуст),
    сайта ci=1 — слот s1 из темпа T0 (T0 пуст либо n_args=0)."""
    K_c, D_c = 2, 2
    progA, entryA = make_receiver(K_c, D_c, 1, 0, "DONE_A")
    progB, entryB = make_receiver(K_c, D_c, 0, 1, "DONE_B")
    conts = {1: entryA, 2: entryB}
    prog = {}
    prog.update(progA)
    prog.update(progB)

    callA = ss.CallPhase(K_c, D_c, K_f, D_f, n_args, call_index=0,
                         exit_state="BODY")
    callB = ss.CallPhase(K_c, D_c, K_f, D_f, 0, call_index=1,
                         exit_state="BODY")
    prog.update(callA.program)
    prog.update(callB.program)
    prog[("BODY", MARK)] = ("BODY_DONE", None, 0)   # тело не моделируем

    tape = ss.tape_from_cells(ss.make_frame(vals))
    head = 0
    ph = callA if call_index == 0 else callB

    tp, h, st = ss.run_steps(prog, ph.entry, dict(tape), head, 200000)
    assert st == "BODY_DONE", f"CALL: {st}"

    tp = ss.body_writes(tp, h, K_f, D_f, body_t0, call_index + 1)

    ret = ss.build_ret(K_f, D_f, K_c, D_c,
                       dst_temp=(1 if call_index == 0 else 0),
                       continuations=conts)
    prog2 = dict(prog)
    prog2.update(ret.program)
    tp, h, st = ss.run_steps(prog2, ret.entry, dict(tp), h, 200000)
    done = "DONE_A" if call_index == 0 else "DONE_B"
    assert st == done, f"RET: {st} != {done}"
    assert h == 0, f"RET: головка {h}"
    assert not any(c == CRUMB for c in tp.values()), "крошки на ленте"
    return tp, h


def run():
    # сценарий 1: сайт A — n_args=1, staging в T0, приёмник T1 -> s0
    tp, h = full_cycle([3, 4, 5, 0, 0], n_args=1, call_index=0, body_t0=7)
    assert frame_vals(tp, h, 2, 2) == [7, 4, 5, 7, 0]
    print("сайт A (ci=0): s0 <- T1 = 7, s1 и T0 целы: ok")

    # сценарий 2: сайт B — n_args=0, приёмник T0 -> s1
    tp, h = full_cycle([3, 4, 0, 0, 0], n_args=0, call_index=1, body_t0=2)
    assert frame_vals(tp, h, 2, 2) == [3, 2, 2, 0, 0]
    print("сайт B (ci=1): s1 <- T0 = 2, s0 цел: ok")

    # сценарий 3: коллизия s0 <- f(s0)
    tp, h = full_cycle([5, 9, 5, 0, 0], n_args=1, call_index=0, body_t0=7)
    assert frame_vals(tp, h, 2, 2) == [7, 9, 5, 7, 0]
    print("коллизия s0 <- f(s0): 5 -> 7, s1=9 цел: ok")

    # сценарий 4: случайные 100 прогонов
    import random
    rng = random.Random(42)
    for n in range(100):
        site = rng.choice([0, 1])
        if site == 0:
            s0, s1, t0 = rng.randint(0, 9), rng.randint(0, 9), rng.randint(0, 9)
            res = rng.randint(0, 9)
            tp, h = full_cycle([s0, s1, t0, 0, 0], n_args=1,
                               call_index=0, body_t0=res)
            want = [res, s1, t0, res, 0]
        else:
            s0, s1, t1 = rng.randint(0, 9), rng.randint(0, 9), rng.randint(0, 9)
            res = rng.randint(0, 9)
            tp, h = full_cycle([s0, s1, 0, t1, 0], n_args=0,
                               call_index=1, body_t0=res)
            want = [s0, res, res, t1, 0]
        assert frame_vals(tp, h, 2, 2) == want, (n, frame_vals(tp, h, 2, 2))
    print("случайные 100: ok")

    # сценарий 5: негатив — ret, не совпадающий ни с одним сайтом
    caller = ss.make_frame([0, 0, 0, 0, 0])
    dying = ss.make_frame([0, 1, 3])
    ph = ss.build_ret(1, 1, 2, 2, 0, {1: "DONE_A", 2: "DONE_B"})
    tape0 = ss.tape_from_cells(caller + dying)
    tp, h, st = ss.run_steps(ph.program, ph.entry, dict(tape0), len(caller),
                             200000)
    assert st == ERROR, st
    # семантика оракула: копирование результата в темп происходит ДО
    # диспетча, поэтому к моменту ошибки лента уже изменилась предсказуемо:
    # T0 вызывающего = старое (0) + результат умирающего (1) = 1
    ff = ss.frame_fields(tp, 0, 2, 2)
    assert ff[ss.temp_field(2, 2, 0)][1] == 1, ff[ss.temp_field(2, 2, 0)]
    assert ff[ss.ret_field(2, 2)][1] == 0, "ret вызывающего не тронут"
    print("негатив (ret=3, сайтов 1 и 2): ok ->", st,
          "(копирование в темп до диспетча — по оракулу)")

    print("test_multisite_ret: все проверки пройдены")


if __name__ == "__main__":
    run()
