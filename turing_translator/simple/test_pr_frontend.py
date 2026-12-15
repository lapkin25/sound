# test_pr_frontend.py — эталоны pred/div, взаимная рекурсия, фолдинг, негативы
# Правки эталонов:
#   LET:  кейс (2,0) — sub(2,3) насыщается в 0, ветка ifz возвращает 0
#   TRICK: разные имена в ветках (одно имя — одна сущность)
#   NOELSE: проверка семантики (без старого утверждения «нет JZ» —
#           после инверсии условия JZ в коде законно присутствует)
#   + OVERRIDE: перекрытие встроенных sub/pred пользовательскими функциями
import json
import pr_frontend as pf, sound_interp as si

PRED = """
fn main(n) { return pred(n) }
fn pred(n) {
  ifz n { return 0 }
  else  { return sub(n, 1) }
}
"""
DIV = """
fn main(a, b) { return div(a, b) }
fn div(a, b) {
  ifz sub(a, b) {
    ifz sub(b, a) { return 1 } else { return 0 }   # a==b -> 1, a<b -> 0
  }
  else { return 1 + div(sub(a, b), b) }
}
"""
EVEN_ODD = """
fn main(a) { return even(a) }
fn even(n) { ifz n { return 1 } else { return odd(sub(n, 1)) } }
fn odd(n)  { ifz n { return 0 } else { return even(sub(n, 1)) } }
"""
LET = "fn main(a) { let d = sub(a, 3); ifz d { return 0 } else { return d } }"
LETCALL = "fn main(a) { let r = id(a); return pred(id(a)) }\nfn id(n) { return n }"
NOELSE = "fn main(n) { ifz pred(n) { let z = 7 }; return n }"
TRICK = "fn main(n) { ifz sub(n, 2) { let y1 = 1 } else { let y2 = 0 }; return n }"
OVERRIDE = """
fn main(a, b) { return sub(a, b) }
fn sub(a, b) { return pred(a) }        # перекрывает встроенную: только pred(a)
"""

def run_ok(name, src, cases):
    p = pf.compile_program(src)
    assert not any(i["op"] == "COPY" and i["a"] == i["b"] for i in p["code"]), name
    for args, want in cases:
        got = si.run(p, args)
        assert got == want, f"{name}{args}: {got} != {want}"
    dm = [f["D"] for f in p["functions"] if f["name"] == "main"][0]
    print(f"  {name}: OK, K={p['K']}, D(main)={dm}, instr={len(p['code'])}, "
          f"результаты={[f'{c[0]}->{c[1]}' for c in cases]}")
    return p

def run_err(name, src, frag):
    try:
        pf.compile_program(src)
    except pf.PRError as ex:
        assert frag in str(ex), f"{name}: ожидалось '{frag}', получено: {ex}"
        print(f"  {name}: OK ({ex})")
        return
    raise AssertionError(f"{name}: ожидалась ошибка, компиляция прошла")

print("=== эталоны ===")
p_pred = run_ok("pred", PRED, [([0],0), ([7],6), ([1],0)])
p_div  = run_ok("div", DIV, [([17,5],3), ([20,4],5), ([3,7],0), ([0,5],0), ([100,7],14),
                             ([4,4],1), ([9,9],1)])
print("=== взаимная рекурсия, let, фолдинг ===")
run_ok("even_odd", EVEN_ODD, [([4],1), ([5],0), ([0],1)])
run_ok("let", LET, [([10],7), ([3],0), ([2],0)])
run_ok("letcall", LETCALL, [([9],8), ([5],4), ([0],0)])
run_ok("noelse", NOELSE, [([5],5), ([1],1), ([0],0)])
run_ok("trick", TRICK, [([5],5), ([2],2), ([0],0)])
run_ok("override", OVERRIDE, [([7,3],6), ([0,9],0)])
print("=== негативы ===")
run_err("dead_code",   "fn main(x){ return 0 let y = 1 }", "после return")
run_err("falloff",     "fn main(x){ ifz x { return 0 } }", "без возврата")
run_err("empty_then",  "fn main(x){ ifz x {} else { return 0 } }", "без возврата")
run_err("unreachable", "fn main(x){ ifz x { return 0 } else { return 1 } let y = 2 }", "недостижимая")
run_err("unknown_fn",  "fn main(x){ return g(x) }", "неизвестная функция")
run_err("bad_arity",   "fn main(x){ return id(x, x) } fn id(n){ return n }", "арность")
run_err("dup_fn",      "fn main(x){ return 0 } fn main(x){ return 1 }", "дубликат")
run_err("dup_let",     "fn main(x){ let y = 1 let y = 2 return y }", "повторное let")
run_err("shadow",      "fn main(x){ let x = 1 return x }", "затеняет")
run_err("no_main",     "fn f(x){ return x }", "main")
run_err("unknown_var", "fn main(x){ return y }", "неизвестная переменная")
run_err("parse",       "fn main(x){ return 1 + }", "токен")
run_err("reserved_kw", "fn main(let){ return 0 }", "зарезервировано")
print("=== сериализация ===")
assert json.loads(json.dumps(p_div)) == p_div
for p, fn_ in ((p_div, "div.sound-v0.3.json"), (p_pred, "pred.sound-v0.3.json")):
    with open(fn_, "w", encoding="utf-8") as f: json.dump(p, f, ensure_ascii=False, indent=2)
print("  артефакты: div.sound-v0.3.json, pred.sound-v0.3.json")
print("ВСЕ ТЕСТЫ ПРОЙДЕНЫ")
