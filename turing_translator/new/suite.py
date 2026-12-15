# suite.py — эталонные PR-программы и кейсы. Ожидания считает оракул.

SUITE = [
("pred", """
fn main(a) { return pred(a) }
""", [(0,), (1,), (2,), (3,), (5,), (8,)]),

("pred_2p", """
fn main(a, b) { return sub(pred(a), pred(b)) }
""", [(5, 3), (9, 9), (0, 0), (1, 4), (7, 2)]),

("sub2", """
fn main(a, b) { return sub(a, b) }
""", [(0, 0), (5, 3), (3, 5), (7, 7), (9, 2)]),

("add2", """
fn main(a, b) { return a + b }
""", [(0, 0), (1, 2), (3, 4), (5, 5)]),

("mul", """
fn mul(a, b) { ifz (b) { return 0 } else { return a + mul(a, pred(b)) } }
fn main(a, b) { return mul(a, b) }
""", [(0, 0), (3, 0), (0, 4), (2, 3), (4, 3), (1, 7), (3, 3)]),

("sum", """
fn sum(n) { ifz (n) { return 0 } else { return n + sum(pred(n)) } }
fn main(n) { return sum(n) }
""", [(0,), (1,), (3,), (5,), (8,)]),

("lt", """
fn sign(x) { ifz (x) { return 0 } else { return 1 } }
fn lt(a, b) { return sign(sub(b, a)) }
fn main(a, b) { return lt(a, b) }
""", [(0, 0), (2, 5), (5, 2), (3, 3), (0, 4), (4, 0)]),

("gcd", """
fn gcd(a, b) { ifz (b) { return a } else { return gcd(b, sub(a, b)) } }
fn main(a, b) { return gcd(a, b) }
""", [(6, 4), (8, 5), (4, 4), (3, 9), (0, 5), (5, 0), (2, 6)]),

("div_guard", """
fn div(a, b) { ifz (sub(a, b)) { return 1 } else { return 1 + div(sub(a, b), b) } }
fn main(a, b) { ifz (b) { return 0 } else { return div(a, b) } }
""", [(5, 2), (6, 3), (2, 5), (0, 3), (4, 0), (3, 1)]),

("ifz_fast", """
fn main(a) { ifz (a) { return 5 } else { return pred(a) } }
""", [(0,), (1,), (4,)]),

("ifz_fall", """
fn main(a) { let x = pred(a) ifz (x) { return 100 } return 7 }
""", [(0,), (1,), (2,), (5,)]),

("ifz_else_fall", """
fn main(a) { ifz (a) { return 1 } else { let u = a } return pred(u) }
""", [(0,), (1,), (3,), (6,)]),

("nested_mid", """
fn main(a, b) {
  ifz (a) { ifz (b) { return 1 } else { return 2 } }
  else { ifz (b) { return 3 } else { return 4 } }
}
""", [(0, 0), (0, 1), (1, 0), (1, 1), (2, 2)]),

("let_chain", """
fn main(a) { let x = pred(a) let y = pred(x) let z = pred(y) return z }
""", [(0,), (1,), (2,), (3,), (6,)]),

("diamond", """
fn d(x) { ifz (x) { return 1 } else { return pred(x) } }
fn main(a) { let u = d(a) let v = d(u) return d(v) }
""", [(0,), (1,), (2,), (3,), (4,)]),

("zero_arity", """
fn main() { return h() }
fn h() { return 7 }
""", [()]),

("spill8", """
fn main(a, b, c, d, e, f, g, h) {
  return sub(sub(sub(sub(sub(sub(sub(a, b), c), d), e), f), g), h)
}
""", [(1,0,0,0,0,0,0,0), (9,1,1,1,1,1,1,1), (3,3,3,3,3,3,3,3),
      (8,0,1,0,1,0,1,0)]),

("fib", """
fn fib(n) {
  ifz (n) { return 0 }
  else { ifz (pred(n)) { return 1 } else { return fib(pred(n)) + fib(pred(pred(n))) } }
}
fn main(n) { return fib(n) }
""", [(0,), (1,), (2,), (3,), (4,), (5,), (6,), (7,)]),

("two_pred_args", """
fn main(a, b) { return pred(a) + pred(b) }
""", [(5, 4), (9, 9), (0, 0), (1, 1), (3, 7)]),

("value_call", """
fn main(a) { return pred(f(a)) }
fn f(x) { return x + 1 }
""", [(0,), (1,), (3,), (7,)]),

("mid_ret", """
fn main(a) { ifz (a) { return 1 } else { let x = 2 return x } }
""", [(0,), (1,), (3,)]),
]
