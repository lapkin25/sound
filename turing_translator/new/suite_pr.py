# suite_pr.py — эталонный сьют PR-программ: (имя, источник, список кейсов).
# Кейс: (args, levels) — levels: "L3" (interp), "L4" (машина, только малые args).

SUITE = []


def add(name, src, cases):
    SUITE.append((name, src, cases))


add("pred", """
fn main(a) { return pred(a) }
""", [((0,), "L3L4"), ((1,), "L3L4"), ((5,), "L3L4")])

add("pred_2p", """
fn main(a, b) { return pred(pred(a)) + pred(b) }
""", [((0, 0), "L3L4"), ((3, 2), "L3L4"), ((1, 0), "L3L4")])

add("sub2", """
fn main(a, b) { return sub(a, b) }
""", [((5, 3), "L3L4"), ((3, 5), "L3L4"), ((4, 4), "L3L4"),
      ((0, 0), "L3L4"), ((7, 0), "L3L4"), ((0, 3), "L3L4")])

add("add2", """
fn main(a, b) { return a + b }
""", [((0, 0), "L3L4"), ((2, 3), "L3L4"), ((100, 200), "L3")])

add("mul", """
fn mul(a, b) {
    ifz(b) { return 0 }
    return mul(a, pred(b)) + a
}
fn main(a, b) { return mul(a, b) }
""", [((0, 7), "L3L4"), ((7, 0), "L3L4"), ((3, 4), "L3L4"),
      ((1, 1), "L3L4"), ((5, 6), "L3")])

add("sum", """
fn sum(n) {
    ifz(n) { return 0 }
    return sum(pred(n)) + n
}
fn main(n) { return sum(n) }
""", [((0,), "L3L4"), ((1,), "L3L4"), ((3,), "L3L4"), ((10,), "L3")])

add("lt", """
fn lt(a, b) {
    ifz(a) { return 1 }
    ifz(b) { return 0 }
    return lt(pred(a), pred(b))
}
fn main(a, b) { return lt(a, b) }
""", [((0, 0), "L3L4"), ((0, 1), "L3L4"), ((1, 0), "L3L4"),
      ((1, 1), "L3L4"), ((3, 7), "L3L4"), ((7, 3), "L3L4"),
      ((4, 4), "L3L4")])

add("gcd", """
fn gcd(a, b) {
    ifz(b) { return a }
    return gcd(b, sub(a, b))
}
fn main(a, b) { return gcd(a, b) }
""", [((7, 3), "L3L4"), ((3, 7), "L3L4"), ((7, 7), "L3L4"),
      ((0, 5), "L3L4"), ((5, 0), "L3L4"), ((12, 8), "L3L4"),
      ((100, 7), "L3")])

add("div", """
fn lt(a, b) {
    ifz(a) { return 1 }
    ifz(b) { return 0 }
    return lt(pred(a), pred(b))
}
fn div(a, b) {
    ifz(b) { return 0 }
    ifz(lt(a, b)) {
        return 1 + div(sub(a, b), b)
    }
    return 0
}
fn main(a, b) { return div(a, b) }
""", [((0, 3), "L3L4"), ((3, 0), "L3L4"), ((7, 2), "L3L4"),
      ((6, 3), "L3L4"), ((1, 5), "L3L4"), ((5, 5), "L3L4"),
      ((0, 0), "L3L4")])

add("ifz_fast", """
fn main(a) { ifz(a) { return 1 } return 0 }
""", [((0,), "L3L4"), ((3,), "L3L4")])

add("ifz_fall", """
fn main(a) {
    let r = 9
    ifz(a) { return 7 }
    return r
}
""", [((0,), "L3L4"), ((2,), "L3L4")])

add("ifz_else_fall", """
fn g(p, q) {
    ifz(p) {
        return 1
    } else {
        ifz(q) {
            let t = pred(q)
            return t
        }
    }
    return 3
}
fn main(p, q) { return g(p, q) }
""", [((0, 1), "L3L4"), ((1, 0), "L3L4"), ((1, 2), "L3L4"), ((5, 7), "L3L4")])

add("ifz_else_fast", """
fn f(a) {
    ifz(a) { return 5 } else { return 9 }
}
fn main(a) { return f(a) }
""", [((0,), "L3L4"), ((2,), "L3L4")])

add("nested_mid", """
fn g(p) {
    ifz(p) {
        let t = pred(p)
        return t
    }
    return 2
}
fn main(p) { return g(p) }
""", [((0,), "L3L4"), ((1,), "L3L4"), ((5,), "L3L4")])

add("let_chain", """
fn main(a) {
    let x = a
    let y = x + 1
    let z = y + y
    return z
}
""", [((0,), "L3L4"), ((3,), "L3L4")])

add("diamond", """
fn c(x) { return x + 1 }
fn a(x) { return c(x) + 1 }
fn b(x) { return c(x) + 2 }
fn main(x) { return a(x) + b(x) }
""", [((0,), "L3L4"), ((2,), "L3L4")])

add("zero_arity", """
fn c() { return 5 }
fn main(a) { return c() + a }
""", [((0,), "L3L4"), ((3,), "L3L4")])

add("spill8", """
fn f(a, b, c, d, e, g, h, i) {
    return a + b + c + d + e + g + h + i
}
fn main(a, b, c, d, e, g, h, i) {
    return f(a, b, c, d, e, g, h, i)
}
""", [((1, 2, 0, 1, 0, 0, 1, 2), "L3L4")])

add("pred2", """
fn main(a) { return pred(pred(a)) }
""", [((0,), "L3L4"), ((2,), "L3L4"), ((9,), "L3L4")])

add("fib", """
fn fib(n) {
    ifz(n) { return 0 }
    let m = pred(n)
    ifz(m) { return 1 }
    return fib(pred(m)) + fib(m)
}
fn main(n) { return fib(n) }
""", [((0,), "L3L4"), ((1,), "L3L4"), ((2,), "L3L4"),
      ((3,), "L3L4"), ((4,), "L3"), ((5,), "L3")])

add("two_pred_args", """
fn f(a, b) { return sub(a, pred(b)) }
fn main(a, b) { return f(a, b) }
""", [((5, 3), "L3L4"), ((3, 5), "L3L4"), ((0, 0), "L3L4"),
      ((0, 1), "L3L4")])

add("value_call", """
fn inc(x) { return x + 1 }
fn main(a) { return inc(inc(a)) }
""", [((0,), "L3L4"), ((4,), "L3L4")])
