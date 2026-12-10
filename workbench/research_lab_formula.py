"""Bounded, prefix-only research formulas. Source is never executed as Python."""
from __future__ import annotations

import ast
import hashlib
import keyword
import math
import operator
import re
from collections import deque

FIELDS = ('open', 'high', 'low', 'close', 'volume')
MAX_BARS = 5000
MAX_WORK = 360_000
_FN = {'sma', 'ema', 'lag', 'crossup', 'crossdown', 'abs', 'min', 'max', 'week', 'month'}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge}
_IDENT = re.compile(r'[a-z][a-z0-9_]{0,23}\Z')
ENGINE = 'daily-research-dsl-1'
DEFAULT = """# Aplus 研究表达式（非 Pine）。按已确认日线运算。
param fast = 5
param slow = 20
plot fastline = sma(close, fast)
plot slowline = sma(close, slow)
enter = crossup(fastline, slowline)
exit = crossdown(fastline, slowline)
alert = enter or exit"""


def _finite(x):
    return x if x is not None and math.isfinite(x) and abs(x) <= 1e50 else None


def _op(fn, *args):
    if any(a is None for a in args):
        return None
    try:
        return _finite(fn(*args))
    except (ArithmeticError, ValueError):
        return None


class Formula:
    """One compiled text; each named series may only reference prior lines."""
    def __init__(self, source):
        if not isinstance(source, str) or len(source) > 3600:
            raise ValueError('表达式过长（最多 3600 字）')
        self.source = source
        self.version = hashlib.sha256((ENGINE + '\n' + source).encode()).hexdigest()
        self.lines, self.params, self.plots, self.size = [], {}, [], 0
        self.periods, self.visuals = set(), []
        names = set(FIELDS)
        for lineno, line in enumerate(source.splitlines(), 1):
            line = line.split('#', 1)[0].strip()
            if not line:
                continue
            try:
                if len(line) > 300 or len(self.lines)+len(self.params) >= 24:
                    raise ValueError('每行最多 300 字，共 24 条定义')
                m = re.fullmatch(r'(?:(param|plot|let|band|mark)\s+([a-z][a-z0-9_]*)|(enter|exit|alert))\s*=\s*(.+)', line)
                if not m:
                    raise ValueError('请写 param/let/plot/band/mark 名称 = 表达式，或 enter/exit/alert = 条件')
                kind, ident, signal, rhs = m.groups()
                name = ident or signal
                if ident and any(v[1] == name for v in self.visuals):
                    raise ValueError('输出名称重复')
                if (not _IDENT.fullmatch(name) or keyword.iskeyword(name) or name in names or name in _FN
                        or (ident and ident in ('enter','exit','alert','date','equity','drawdown','position','signal'))):
                    raise ValueError('名称重复、保留或不合法')
                expr = ast.parse(rhs, mode='eval').body
                if kind == 'param':
                    multiplier = 1
                    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op,(ast.UAdd,ast.USub)):
                        multiplier = -1 if isinstance(expr.op,ast.USub) else 1
                        expr = expr.operand
                    if not isinstance(expr, ast.Constant) or type(expr.value) not in (int, float) or _finite(expr.value) is None:
                        raise ValueError('参数必须是有限数值常量')
                    self.params[name] = multiplier*expr.value
                elif kind == 'band':
                    columns = [name+'_low', name+'_high']
                    if any(col in names or any(v[1]==col for v in self.visuals) for col in columns) or not isinstance(expr, ast.Tuple) or len(expr.elts)!=2:
                        raise ValueError('区间写法：band 名称 = 下界, 上界（名称不能冲突）')
                    for column,node in zip(columns,expr.elts):
                        self._validate(node, names, 0)
                        self.lines.append((column,node))
                    self.plots.extend(columns)
                    self.visuals.append(('band',name,*columns))
                    names.update(columns)
                    # The band itself is not a scalar. Its two named output fields are.
                    continue
                else:
                    self._validate(expr, names, 0)
                    self.lines.append((name, expr))
                    if kind in ('plot','mark'):
                        self.plots.append(name)
                        self.visuals.append((kind,name,name))
                names.add(name)
            except (ValueError, SyntaxError, RecursionError, OverflowError) as exc:
                detail = exc.msg if isinstance(exc, SyntaxError) else str(exc)
                raise ValueError(f'第 {lineno} 行：{detail}') from None
        if not self.lines:
            raise ValueError('至少需要一条输出表达式')
        if bool('enter' in names) != bool('exit' in names):
            raise ValueError('策略须成对定义 enter 和 exit')

    def _validate(self, node, names, depth):
        self.size += 1
        if depth > 12 or self.size > 140:
            raise ValueError('表达式过于复杂')
        if isinstance(node, ast.Name) and node.id in names:
            return
        if isinstance(node, ast.Constant) and type(node.value) in (int, float) and _finite(node.value) is not None:
            return
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            children = (node.left, node.right)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd, ast.Not)):
            children = (node.operand,)
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in _CMP:
            children = (node.left, node.comparators[0])
        elif isinstance(node, ast.BoolOp) and isinstance(node.op, (ast.And, ast.Or)):
            children = node.values
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FN and not node.keywords:
            fn = node.func.id
            if len(node.args) != (1 if fn in ('abs','week','month') else 2):
                raise ValueError(f'{fn} 参数个数错误')
            if fn in ('week','month'):
                if not isinstance(node.args[0], ast.Name) or node.args[0].id not in FIELDS:
                    raise ValueError(f'{fn} 只接受基础 OHLCV 字段')
                self.periods.add(fn)
            if fn in ('sma', 'ema', 'lag'):
                lookback = self._window(node.args[1])
                if type(lookback) is not int or not 1 <= lookback <= 250:
                    raise ValueError(f'{fn} 周期须为 1–250 的整数或参数')
                children = node.args[:1]
            else:
                children = node.args
        else:
            raise ValueError('不支持的名称、操作或语法；只接受研究表达式')
        for child in children:
            self._validate(child, names, depth+1)

    def _window(self, node):
        if isinstance(node, ast.Name):
            return self.params.get(node.id)
        if isinstance(node, ast.Constant):
            return node.value
        return None

    def stream(self):
        return _Stream(self)

    def evaluate(self, bars):
        if not bars:
            raise ValueError('行情为空')
        run = self.stream()
        out = {}
        for bar in bars:
            for name, value in run.step(bar).items():
                out.setdefault(name, []).append(value)
        return out


class _Stream:
    """Each append receives only *one* already-observed bar; retains bounded windows."""
    def __init__(self, formula):
        self.formula, self.history, self.count = formula, {}, 0
        from .research_lab_periods import ConfirmedPeriod
        self.periods = {name: ConfirmedPeriod(name) for name in formula.periods}

    def step(self, bar):
        self.count += 1
        if self.count > MAX_BARS or self.count * self.formula.size > MAX_WORK:
            raise ValueError('超出运行预算：请缩短历史范围或简化表达式')
        env = {key: bar[key] for key in FIELDS}
        env.update(self.formula.params)
        confirmed = {name: obj.advance(bar) for name, obj in self.periods.items()}

        def calc(node):
            if isinstance(node, ast.Name):
                return env[node.id]
            if isinstance(node, ast.Constant):
                return node.value
            if isinstance(node, ast.UnaryOp):
                fn = {ast.USub: operator.neg, ast.UAdd: operator.pos, ast.Not: operator.not_}[type(node.op)]
                return _op(fn, calc(node.operand))
            if isinstance(node, ast.BinOp):
                return _op(_BIN[type(node.op)], calc(node.left), calc(node.right))
            if isinstance(node, ast.Compare):
                return _op(_CMP[type(node.ops[0])], calc(node.left), calc(node.comparators[0]))
            if isinstance(node, ast.BoolOp):
                # Update stateful children on every bar, even when the answer is already known.
                parts = [calc(i) for i in node.values]
                is_and = isinstance(node.op, ast.And)
                if any(v is not None and bool(v) != is_and for v in parts):
                    return not is_and
                return None if None in parts else is_and
            fn = node.func.id
            if fn in ('week','month'):
                return (confirmed[fn] or {}).get(node.args[0].id)
            v = calc(node.args[0])
            if fn == 'abs':
                return _op(abs, v)
            if fn in ('crossup','crossdown','min','max'):
                other = calc(node.args[1])
                if fn in ('min', 'max'):
                    return _op(min if fn == 'min' else max, v, other)
                pa, pb = self.history.get(node, (None, None))
                self.history[node] = (v, other)
                return _op(lambda a, b, c, d: (a <= b and c > d) if fn == 'crossup'
                           else (a >= b and c < d), pa, pb, v, other)
            period = self.formula._window(node.args[1])
            if node not in self.history:
                self.history[node] = [deque(), 0., None]
            state = self.history[node]
            q = state[0]
            if fn == 'lag':
                result = q.popleft() if len(q) == period else None
                q.append(v)
                return result
            if v is None:
                q.clear()
                state[1:] = [0., None]
                return None
            if len(q) == period:
                state[1] -= q.popleft()
            q.append(v)
            state[1] += v
            if len(q) < period:
                return None
            if fn == 'sma' or state[2] is None:
                state[2] = state[1]/period
            else:
                state[2] = (2*v+(period-1)*state[2])/(period+1)
            return _finite(state[2])

        for name, expr in self.formula.lines:
            env[name] = calc(expr)
        return {name: env[name] for name in (*self.formula.plots, 'enter', 'exit', 'alert') if name in env}
