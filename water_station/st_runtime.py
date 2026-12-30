"""A small Structured Text runtime, enough to run plc/water_station.st on a PC.

It covers only the part of IEC 61131-3 that the station uses: BOOL, INT, DINT, REAL and
TIME values, IF/ELSIF/ELSE, assignments, TON and R_TRIG blocks and a few functions.
Types are checked when the program loads, so mixing INT and REAL is an error here,
as it should be in a real PLC tool. It is not a certified or complete compiler.
"""
import re

TOKEN = re.compile(r"""
    (?P<skip>\s+|\(\*.*?\*\))
  | (?P<time>T\#\d+(?:ms|s|m))
  | (?P<real>\d+\.\d+)
  | (?P<int>\d+)
  | (?P<name>[A-Za-z_]\w*)
  | (?P<op>:=|<=|>=|<>|[-+*/()=<>;:,.])
""", re.X | re.S)

RANGES = {"INT": (-32768, 32767), "DINT": (-2**31, 2**31 - 1)}
DEFAULTS = {"BOOL": False, "INT": 0, "DINT": 0, "REAL": 0.0}


class STError(Exception):
    pass


class TON:
    """On-delay timer. Q turns on once IN has been true for PT."""
    inputs = {"IN": "BOOL", "PT": "TIME"}

    def __init__(self):
        self.Q, self.elapsed = False, 0

    def call(self, dt_ms, IN, PT):
        self.elapsed = min(self.elapsed + dt_ms, PT) if IN else 0
        self.Q = IN and self.elapsed >= PT


class R_TRIG:
    """Rising edge. Q is true for one scan when CLK turns on."""
    inputs = {"CLK": "BOOL"}

    def __init__(self):
        self.Q, self.last = False, False

    def call(self, dt_ms, CLK):
        self.Q, self.last = CLK and not self.last, CLK


BLOCKS = {"TON": TON, "R_TRIG": R_TRIG}
FUNCTIONS = {
    "INT_TO_REAL": (["INT"], "REAL", float),
    "DINT_TO_REAL": (["DINT"], "REAL", float),
    "DINT_TO_INT": (["DINT"], "INT", int),
    "REAL_TO_INT": (["REAL"], "INT", round),
    "LIMIT": (["REAL"] * 3, "REAL", lambda lo, x, hi: max(lo, min(x, hi))),
}


def tokenize(text):
    out, pos, line = [], 0, 1
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise STError(f"line {line}: cannot read {text[pos:pos + 15]!r}")
        if m.lastgroup != "skip":
            out.append((m.lastgroup, m.group(), line))
        line += m.group().count("\n")
        pos = m.end()
    out.append(("end", "", line))
    return out


class Program:
    def __init__(self, source, shared):
        """shared maps the outside names (registers and terminals) to their types."""
        self.tokens, self.i, self.dt = tokenize(source), 0, 100
        self.types = dict(shared)
        self.v = {name: DEFAULTS[t] for name, t in shared.items()}
        self.lower = {name.lower() for name in shared}
        self.blocks = {}
        self.expect("PROGRAM")
        self.next()
        self.expect("VAR")
        while not self.accept("END_VAR"):
            self.declare()
        self.body = self.block({"END_PROGRAM"})
        self.expect("END_PROGRAM")

    # reading tokens
    def fail(self, message):
        raise STError(f"line {self.tokens[self.i][2]}: {message}")

    def next(self):
        self.i += 1
        return self.tokens[self.i - 1]

    def peek(self):
        return self.tokens[self.i][1]

    def accept(self, text):
        if self.peek() == text:
            self.i += 1
            return True
        return False

    def expect(self, text):
        if not self.accept(text):
            self.fail(f"expected {text}, found {self.peek()!r}")

    def declare(self):
        name = self.next()[1]
        self.expect(":")
        kind = self.next()[1]
        self.expect(";")
        if name.lower() in self.lower:      # names are not case sensitive in IEC 61131-3
            self.fail(f"{name} is declared twice")
        self.lower.add(name.lower())
        if kind in BLOCKS:
            self.blocks[name] = BLOCKS[kind]()
        elif kind in DEFAULTS:
            self.types[name], self.v[name] = kind, DEFAULTS[kind]
        else:
            self.fail(f"unknown type {kind}")

    # statements
    def block(self, stops):
        steps = []
        while self.peek() not in stops:
            if self.tokens[self.i][0] == "end":
                self.fail("the program ends too early")
            steps.append(self.statement())

        def run():
            for step in steps:
                step()
        return run

    def statement(self):
        if self.accept("IF"):
            return self.if_statement()
        kind, name, line = self.next()
        if kind != "name":
            self.fail(f"unexpected {name!r}")
        if name in self.blocks:
            return self.block_call(name)
        if name not in self.types:
            self.fail(f"{name} is not declared")
        self.expect(":=")
        want = self.types[name]
        got, value = self.expression()
        value = self.convert(got, value, want)
        self.expect(";")
        store = self.v
        if want in RANGES:
            low, high = RANGES[want]

            def run():
                x = value()
                if not low <= x <= high:
                    raise STError(f"line {line}: {name} overflows with {x}")
                store[name] = x
        else:
            def run():
                store[name] = value()
        return run

    def if_statement(self):
        branches, otherwise = [], None
        while True:
            condition = self.typed("BOOL")
            self.expect("THEN")
            branches.append((condition, self.block({"ELSIF", "ELSE", "END_IF"})))
            if not self.accept("ELSIF"):
                break
        if self.accept("ELSE"):
            otherwise = self.block({"END_IF"})
        self.expect("END_IF")
        self.expect(";")

        def run():
            for condition, body in branches:
                if condition():
                    return body()
            if otherwise:
                otherwise()
        return run

    def block_call(self, name):
        fb, args = self.blocks[name], {}
        self.expect("(")
        while not self.accept(")"):
            arg = self.next()[1]
            if arg not in fb.inputs:
                self.fail(f"{name} has no input {arg}")
            self.expect(":=")
            args[arg] = self.typed(fb.inputs[arg])
            self.accept(",")
        self.expect(";")
        if set(args) != set(fb.inputs):
            self.fail(f"{name} needs {', '.join(fb.inputs)}")
        return lambda: fb.call(self.dt, **{k: f() for k, f in args.items()})

    # expressions: each returns (type, function that gives the value)
    def typed(self, want):
        got, value = self.expression()
        return self.convert(got, value, want)

    def convert(self, got, value, want):
        if got == want or (got == "INT" and want == "DINT"):
            return value
        self.fail(f"needs {want} but this is {got}")

    def expression(self):
        return self.chain(self.and_level, {"OR": lambda a, b: a or b}, "BOOL")

    def and_level(self):
        return self.chain(self.comparison, {"AND": lambda a, b: a and b}, "BOOL")

    def chain(self, lower, ops, need):
        kind, left = lower()
        while self.peek() in ops:
            op = ops[self.next()[1]]
            kind2, right = lower()
            if kind != need or kind2 != need:
                self.fail(f"AND/OR needs {need} on both sides")
            left = (lambda a, b, f: lambda: f(a(), b()))(left, right, op)
        return kind, left

    def comparison(self):
        kind, left = self.sum_level()
        ops = {"=": lambda a, b: a == b, "<>": lambda a, b: a != b, "<": lambda a, b: a < b,
               ">": lambda a, b: a > b, "<=": lambda a, b: a <= b, ">=": lambda a, b: a >= b}
        if self.peek() not in ops:
            return kind, left
        op = ops[self.next()[1]]
        kind2, right = self.sum_level()
        self.common(kind, kind2)
        return "BOOL", lambda: op(left(), right())

    def common(self, a, b):
        if a == b and a != "BOOL":
            return a
        if {a, b} == {"INT", "DINT"}:
            return "DINT"
        self.fail(f"cannot combine {a} and {b}")

    def sum_level(self):
        return self.arithmetic(self.product, {"+": lambda a, b: a + b, "-": lambda a, b: a - b})

    def product(self):
        return self.arithmetic(self.unary, {"*": lambda a, b: a * b, "/": None})

    def arithmetic(self, lower, ops):
        kind, left = lower()
        while self.peek() in ops:
            op = ops[self.next()[1]]
            kind2, right = lower()
            kind = self.common(kind, kind2)
            if op is None:      # whole-number division drops the remainder, toward zero
                op = (lambda a, b: a / b) if kind == "REAL" else (lambda a, b: int(a / b))
            left = (lambda a, b, f: lambda: f(a(), b()))(left, right, op)
        return kind, left

    def unary(self):
        if self.accept("NOT"):
            kind, value = self.unary()
            if kind != "BOOL":
                self.fail("NOT needs BOOL")
            return "BOOL", lambda: not value()
        if self.accept("("):
            inner = self.expression()
            self.expect(")")
            return inner
        kind, text, _ = self.next()
        if kind == "int":
            number = int(text)
            return ("INT" if number <= 32767 else "DINT"), lambda: number
        if kind == "real":
            number = float(text)
            return "REAL", lambda: number
        if kind == "time":
            amount, unit = re.fullmatch(r"T#(\d+)(ms|s|m)", text).groups()
            ms = int(amount) * {"ms": 1, "s": 1000, "m": 60000}[unit]
            return "TIME", lambda: ms
        if text in ("TRUE", "FALSE"):
            return "BOOL", lambda: text == "TRUE"
        if text in FUNCTIONS:
            wants, result, function = FUNCTIONS[text]
            self.expect("(")
            args = []
            for n, want in enumerate(wants):
                if n:
                    self.expect(",")
                args.append(self.typed(want))
            self.expect(")")
            return result, lambda: function(*[a() for a in args])
        if text in self.blocks:
            self.expect(".")
            self.expect("Q")
            fb = self.blocks[text]
            return "BOOL", lambda: fb.Q
        if text in self.types:
            store = self.v
            return self.types[text], lambda: store[text]
        self.fail(f"{text!r} is not declared")

    def scan(self, dt_ms):
        self.dt = dt_ms
        self.body()
