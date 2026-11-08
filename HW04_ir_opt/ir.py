#!/usr/bin/env python3
import os
import sys
import json
import argparse
import copy
from itertools import count
from collections import defaultdict
from dataclasses import dataclass, field, replace, asdict
from typing import Dict, List, Set, Any, Optional

from parser import (
    ModuleNode, FunctionNode, FormulaNode, VarDefNode, BlockStmtNode,
    AssignStmtNode, ArrayAssignStmtNode, IfStmtNode, WhileStmtNode,
    AssertStmtNode, AssumeStmtNode, BinaryOpNode, UnaryOpNode,
    CallNode, ArrayAccessNode, VariableNode, IntLiteralNode, BoolLiteralNode
)
from typechecker import analyze_semantics

# ---------------------------------------------------------------------------
# 1. Инструкции трехадресного кода (TAC)
# ---------------------------------------------------------------------------

PASSES = {'const', 'alg', 'cse', 'dce'}
TERM_OPS = {'jmp', 'br', 'ret', 'trap'}
DCE_PURE = {'mov', 'add', 'sub', 'mul', 'neg', 'aload', 'alen'}
CSE_OPS = {'add', 'sub', 'mul', 'div', 'neg', 'aload', 'alen'}


def wrap32(x: int) -> int:
    return (x + 2**31) % 2**32 - 2**31


def int_div(a: int, b: int) -> Optional[int]:
    if b == 0:
        return None
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


ALU = {
    'add': lambda a, b: wrap32(a + b),
    'sub': lambda a, b: wrap32(a - b),
    'mul': lambda a, b: wrap32(a * b),
    'div': int_div,
    'neg': lambda a: wrap32(-a)
}

CMP = {
    '==': lambda a, b: a == b,
    '!=': lambda a, b: a != b,
    '<':  lambda a, b: a < b,
    '<=': lambda a, b: a <= b,
    '>':  lambda a, b: a > b,
    '>=': lambda a, b: a >= b
}


@dataclass
class Instr:
    op: str
    dst: Any = None
    args: list = field(default_factory=list)
    aux: Any = None

    def defs(self) -> List[str]:
        if self.dst is None:
            return []
        return list(self.dst) if isinstance(self.dst, list) else [str(self.dst)]

    def uses(self) -> List[str]:
        return [str(a) for a in self.args if isinstance(a, str) and not a.startswith('@')]

    def __str__(self) -> str:
        if self.op == 'label':
            return f'{self.aux}:'
        if self.op == 'jmp':
            return f'  jmp {self.aux}'
        if self.op == 'br':
            cmp_op, lt, lf = self.aux
            a = ' '.join(map(str, self.args))
            return f'  br {cmp_op} {a} {lt} {lf}'
        if self.op == 'ret':
            return f'  ret {", ".join(map(str, self.args))}'.rstrip()
        if self.op == 'trap':
            return '  trap'
        if self.op == 'call':
            d = ", ".join(self.dst) if isinstance(self.dst, list) else str(self.dst)
            return f'  {d} = call {self.aux} {" ".join(map(str, self.args))}'.rstrip()
        if self.op == 'astore':
            return f'  astore {" ".join(map(str, self.args))}'
        return f'  {self.dst} = {self.op} {" ".join(map(str, self.args))}'


@dataclass
class IRFunc:
    name: str
    params: list
    returns: list
    uses: list
    types: dict
    code: list


def is_tmp(n: str) -> bool:
    return isinstance(n, str) and n.startswith('%t')


# ---------------------------------------------------------------------------
# 2. Генератор IR из AST
# ---------------------------------------------------------------------------

class IRGen:
    def __init__(self, decl: FunctionNode):
        self.code: List[Instr] = []
        self.temp_count = 0
        self.label_count = 0
        self.types = {v.name: v.type_str for v in decl.params + decl.returns + decl.uses}

    def emit(self, op: str, dst: Any = None, args=(), aux: Any = None) -> Instr:
        i = Instr(op, dst, list(args), aux)
        self.code.append(i)
        return i

    def tmp(self, ty: str = "int") -> str:
        self.temp_count += 1
        name = f'%t{self.temp_count}'
        self.types[name] = ty
        return name

    def label(self, prefix: str = 'L') -> str:
        self.label_count += 1
        return f'{prefix}_{self.label_count}'

    def place(self, lbl: str):
        self.emit('label', aux=lbl)

    def expr(self, e, dst=None) -> Any:
        if isinstance(e, IntLiteralNode):
            if dst:
                self.emit('mov', dst, [e.value])
                return dst
            return e.value

        if isinstance(e, BoolLiteralNode):
            v = 1 if e.value else 0
            if dst:
                self.emit('mov', dst, [v])
                return dst
            return v

        if isinstance(e, VariableNode):
            if dst:
                self.emit('mov', dst, [e.name])
                return dst
            return e.name

        d = dst or self.tmp()

        if isinstance(e, UnaryOpNode):
            if e.op == '-':
                self.emit('neg', d, [self.expr(e.operand)])
            elif e.op == 'not':
                lt, lf, le = self.label('not_t'), self.label('not_f'), self.label('not_end')
                self.cond(e, lt, lf)
                self.place(lt)
                self.emit('mov', d, [1])
                self.emit('jmp', aux=le)
                self.place(lf)
                self.emit('mov', d, [0])
                self.place(le)

        elif isinstance(e, BinaryOpNode):
            if e.op in ('+', '-', '*', '/'):
                op_map = {'+': 'add', '-': 'sub', '*': 'mul', '/': 'div'}
                a = self.expr(e.left)
                b = self.expr(e.right)
                self.emit(op_map[e.op], d, [a, b])
            else:
                lt, lf, le = self.label('cmp_t'), self.label('cmp_f'), self.label('cmp_end')
                self.cond(e, lt, lf)
                self.place(lt)
                self.emit('mov', d, [1])
                self.emit('jmp', aux=le)
                self.place(lf)
                self.emit('mov', d, [0])
                self.place(le)

        elif isinstance(e, ArrayAccessNode):
            idx = self.expr(e.index)
            self.emit('aload', d, [e.array_name, idx])

        elif isinstance(e, CallNode):
            if e.name == 'length':
                arr = self.expr(e.args[0])
                self.emit('alen', d, [arr])
            else:
                args = [self.expr(a) for a in e.args]
                self.emit('call', [d], args, e.name)

        return d

    def cond(self, e, lt: str, lf: str):
        if isinstance(e, BinaryOpNode) and e.op in CMP:
            a = self.expr(e.left)
            b = self.expr(e.right)
            self.emit('br', None, [a, b], (e.op, lt, lf))
        elif isinstance(e, UnaryOpNode) and e.op == 'not':
            self.cond(e.operand, lf, lt)
        elif isinstance(e, BoolLiteralNode):
            self.emit('jmp', aux=lt if e.value else lf)
        elif isinstance(e, BinaryOpNode) and e.op == 'and':
            mid = self.label('and_mid')
            self.cond(e.left, mid, lf)
            self.place(mid)
            self.cond(e.right, lt, lf)
        elif isinstance(e, BinaryOpNode) and e.op == 'or':
            mid = self.label('or_mid')
            self.cond(e.left, lt, mid)
            self.place(mid)
            self.cond(e.right, lt, lf)
        elif isinstance(e, BinaryOpNode) and e.op == '->':
            mid = self.label('imp_mid')
            self.cond(e.left, mid, lt)
            self.place(mid)
            self.cond(e.right, lt, lf)
        else:
            v = self.expr(e)
            self.emit('br', None, [v, 1], ('==', lt, lf))

    def stmt(self, s):
        if isinstance(s, BlockStmtNode):
            for sub in s.statements:
                self.stmt(sub)
        elif isinstance(s, AssignStmtNode):
            if len(s.targets) == 1:
                self.expr(s.value, dst=s.targets[0])
            else:
                if isinstance(s.value, CallNode):
                    args = [self.expr(a) for a in s.value.args]
                    self.emit('call', list(s.targets), args, s.value.name)
        elif isinstance(s, ArrayAssignStmtNode):
            idx = self.expr(s.index)
            val = self.expr(s.value)
            self.emit('astore', None, [s.array_name, idx, val])
        elif isinstance(s, IfStmtNode):
            lt, le = self.label('then'), self.label('end')
            lf = self.label('else') if s.else_branch else le
            self.cond(s.condition, lt, lf)
            self.place(lt)
            self.stmt(s.then_branch)
            if s.else_branch:
                self.emit('jmp', aux=le)
                self.place(lf)
                self.stmt(s.else_branch)
            self.place(le)
        elif isinstance(s, WhileStmtNode):
            lc, lb, le = self.label('w_cond'), self.label('w_body'), self.label('w_end')
            self.place(lc)
            self.cond(s.condition, lb, le)
            self.place(lb)
            self.stmt(s.body)
            self.emit('jmp', aux=lc)
            self.place(le)
        elif isinstance(s, AssertStmtNode):
            lok, lbad = self.label('assert_ok'), self.label('assert_bad')
            self.cond(s.predicate, lok, lbad)
            self.place(lbad)
            self.emit('trap')
            self.place(lok)
        elif isinstance(s, AssumeStmtNode):
            pass


def gen_function(d: FunctionNode) -> IRFunc:
    g = IRGen(d)
    g.place('entry')
    g.stmt(d.body)
    g.emit('ret', None, [r.name for r in d.returns])
    return IRFunc(
        name=d.name,
        params=[(p.name, p.type_str) for p in d.params],
        returns=[(r.name, r.type_str) for r in d.returns],
        uses=[(u.name, u.type_str) for u in d.uses],
        types=g.types,
        code=g.code
    )


# ---------------------------------------------------------------------------
# 3. Базовые блоки и CFG
# ---------------------------------------------------------------------------

@dataclass
class BasicBlock:
    label: str
    instrs: list

    @property
    def succs(self) -> List[str]:
        if not self.instrs:
            return []
        t = self.instrs[-1]
        if t.op == 'jmp':
            return [t.aux]
        if t.op == 'br':
            return list(dict.fromkeys(t.aux[1:]))
        return []


def build_cfg(code: List[Instr]) -> List[BasicBlock]:
    blocks: List[BasicBlock] = []
    dead_counter = 0

    def is_term(b: BasicBlock) -> bool:
        return bool(b.instrs) and b.instrs[-1].op in TERM_OPS

    for i in code:
        if i.op == 'label':
            if blocks and not is_term(blocks[-1]):
                blocks[-1].instrs.append(Instr('jmp', aux=i.aux))
            blocks.append(BasicBlock(i.aux, []))
        else:
            if not blocks or is_term(blocks[-1]):
                dead_counter += 1
                blocks.append(BasicBlock(f'dead_{dead_counter}', []))
            blocks[-1].instrs.append(i)

    return blocks


def reachable(blocks: List[BasicBlock]) -> List[BasicBlock]:
    by_label = {b.label: b for b in blocks}
    seen, stack = set(), [blocks[0].label] if blocks else []
    while stack:
        curr = stack.pop()
        if curr not in seen and curr in by_label:
            seen.add(curr)
            stack.extend(by_label[curr].succs)
    return [b for b in blocks if b.label in seen]


def flatten(blocks: List[BasicBlock]) -> List[Instr]:
    body = []
    for idx, b in enumerate(blocks):
        ins = list(b.instrs)
        if ins and ins[-1].op == 'jmp' and idx + 1 < len(blocks) and ins[-1].aux == blocks[idx + 1].label:
            ins.pop()
        body.append(ins)

    referenced = {
        lbl for blk in body for i in blk if i.op in ('jmp', 'br')
        for lbl in ([i.aux] if i.op == 'jmp' else i.aux[1:])
    }

    out = []
    for idx, (b, ins) in enumerate(zip(blocks, body)):
        if idx == 0 or b.label in referenced:
            out.append(Instr('label', aux=b.label))
        out.extend(ins)
    return out


# ---------------------------------------------------------------------------
# 4. Локальные оптимизации
# ---------------------------------------------------------------------------

def p_const(b: BasicBlock):
    env = {}
    for i in b.instrs:
        if i.op != 'ret':
            i.args = [env.get(a, a) if isinstance(a, str) else a for a in i.args]

        if i.op in ALU and all(isinstance(a, int) for a in i.args):
            res = ALU[i.op](*i.args)
            if res is not None:
                i.op, i.args = 'mov', [res]
        elif i.op == 'br' and all(isinstance(a, int) for a in i.args):
            cmp_op, t, f = i.aux
            if cmp_op in CMP:
                i.op, i.aux, i.args = 'jmp', (t if CMP[cmp_op](*i.args) else f), []

        for d in i.defs():
            env.pop(d, None)
            for k in [k for k, v in env.items() if v == d]:
                del env[k]

        if i.op == 'mov' and isinstance(i.args[0], int) and i.dst != i.args[0]:
            env[i.dst] = i.args[0]


def p_alg(b: BasicBlock):
    for i in b.instrs:
        if i.op not in ALU or i.op == 'neg' or len(i.args) != 2:
            continue
        (x, y), op, r = i.args, i.op, None

        if op in ('add', 'sub') and y == 0:
            r = x
        elif op == 'add' and x == 0:
            r = y
        elif op in ('mul', 'div') and y == 1:
            r = x
        elif op == 'mul' and x == 1:
            r = y
        elif op == 'mul' and (x == 0 or y == 0):
            r = 0
        elif op == 'sub' and x == y:
            r = 0
        elif op == 'div' and x == y and x != 0:
            r = 1

        if r is not None:
            i.op, i.args = 'mov', [r]
        elif op == 'mul' and (x == 2 or y == 2):
            other = y if x == 2 else x
            i.op, i.args = 'add', [other, other]


def p_cse(b: BasicBlock):
    avail = {}
    for i in b.instrs:
        key = None
        if i.op in CSE_OPS:
            args_repr = tuple(sorted(map(str, i.args))) if i.op in ('add', 'mul') else tuple(map(str, i.args))
            key = (i.op, args_repr)
            if key in avail:
                i.op, i.args, key = 'mov', [avail[key]], None

        for d in i.defs():
            avail = {k: v for k, v in avail.items() if v != d and d not in k[1]}

        if i.op == 'astore' and i.args:
            arr_name = str(i.args[0])
            avail = {k: v for k, v in avail.items() if not (k[0] == 'aload' and k[1][0] == arr_name)}

        if key and i.dst not in key[1]:
            avail[key] = i.dst


def p_dce(blocks: List[BasicBlock]):
    _, lout = liveness(blocks)
    for b in blocks:
        live = set(lout[b.label])
        keep = []
        for i in reversed(b.instrs):
            ds = i.defs()
            is_pure = (i.op in DCE_PURE) or (i.op == 'div' and len(i.args) > 1 and isinstance(i.args[1], int) and i.args[1] != 0)
            if (is_pure and not (set(ds) & live)) or (i.op == 'mov' and i.dst == i.args[0]):
                continue
            keep.append(i)
            live = (live - set(ds)) | set(i.uses())
        b.instrs = keep[::-1]


def optimize(blocks: List[BasicBlock], passes: Set[str]) -> List[BasicBlock]:
    for _ in range(30):
        snap = [(b.label, [str(i) for i in b.instrs]) for b in blocks]
        for b in blocks:
            if 'const' in passes:
                p_const(b)
            if 'alg' in passes:
                p_alg(b)
            if 'cse' in passes:
                p_cse(b)
        if 'dce' in passes:
            p_dce(blocks)

        blocks = reachable(blocks)
        if snap == [(b.label, [str(i) for i in b.instrs]) for b in blocks]:
            break
    return blocks


# ---------------------------------------------------------------------------
# 5. Анализ живости, граф конфликтов и раскраска
# ---------------------------------------------------------------------------

def liveness(blocks: List[BasicBlock]):
    use, defs = {}, {}
    for b in blocks:
        u, d = set(), set()
        for i in b.instrs:
            for x in i.uses():
                if x not in d:
                    u.add(x)
            for x in i.defs():
                d.add(x)
        use[b.label], defs[b.label] = u, d

    lin = {b.label: set() for b in blocks}
    lout = {b.label: set() for b in blocks}
    changed = True
    while changed:
        changed = False
        for b in reversed(blocks):
            out_s = set().union(*[lin[s] for s in b.succs]) if b.succs else set()
            in_s = use[b.label] | (out_s - defs[b.label])
            if out_s != lout[b.label] or in_s != lin[b.label]:
                lout[b.label], lin[b.label], changed = out_s, in_s, True
    return lin, lout


def interference(blocks: List[BasicBlock]) -> Dict[str, Set[str]]:
    _, lout = liveness(blocks)
    graph = defaultdict(set)
    for b in blocks:
        live = set(lout[b.label])
        for i in reversed(b.instrs):
            ds = i.defs()
            for d in ds:
                if is_tmp(d):
                    graph[d]
                    for x in live | set(ds):
                        if x != d and is_tmp(x):
                            if i.op == 'mov' and i.args and str(i.args[0]) == x:
                                continue
                            graph[d].add(x)
                            graph[x].add(d)
            live -= set(ds)
            live |= set(i.uses())
    return graph


def color_graph(graph: Dict[str, Set[str]]) -> Dict[str, int]:
    colors = {}
    for node in sorted(graph, key=lambda n: (-len(graph[n]), n)):
        used = {colors[m] for m in graph[node] if m in colors}
        c = 0
        while c in used:
            c += 1
        colors[node] = c
    return colors


def analyze(blocks: List[BasicBlock]):
    g = interference(blocks)
    col = color_graph(g)
    flat = flatten(blocks)
    temps = {n for b in blocks for i in b.instrs for n in (i.defs() + i.uses()) if is_tmp(n)}
    m = {
        'instrs': sum(1 for i in flat if i.op != 'label'),
        'blocks': len(blocks),
        'temps': len(temps),
        'colors': len(set(col.values())) if col else 0
    }
    return m, g, col


# ---------------------------------------------------------------------------
# 6. Интерпретатор IR (проверка эквивалентности до/после)
# ---------------------------------------------------------------------------

class Trap(Exception):
    pass


def run_ir(ir_funcs: Dict[str, IRFunc], name: str, args: list, fuel: int = 500000) -> list:
    st = [fuel]

    def call(fname: str, fargs: list):
        f = ir_funcs[fname]
        env = {n: ([] if t == 'int[]' else 0) for n, t in f.types.items()}
        for (p_name, _), val in zip(f.params, fargs):
            env[p_name] = val

        pos = {i.aux: idx for idx, i in enumerate(f.code) if i.op == 'label'}
        val = lambda a: env[a] if isinstance(a, str) else a
        pc = 0

        while pc < len(f.code):
            i = f.code[pc]
            pc += 1
            o = i.op
            if o == 'label':
                continue
            st[0] -= 1
            if st[0] < 0:
                raise Trap('fuel')

            if o == 'mov':
                env[i.dst] = val(i.args[0])
            elif o in ALU:
                x = [val(a) for a in i.args]
                if o == 'div' and x[1] == 0:
                    raise Trap('div0')
                env[i.dst] = ALU[o](*x)
            elif o == 'alen':
                env[i.dst] = len(val(i.args[0]))
            elif o == 'aload':
                a, k = val(i.args[0]), val(i.args[1])
                if not 0 <= k < len(a):
                    raise Trap('index')
                env[i.dst] = a[k]
            elif o == 'astore':
                a, k, v = val(i.args[0]), val(i.args[1]), val(i.args[2])
                if not 0 <= k < len(a):
                    raise Trap('index')
                a[k] = v
            elif o == 'call':
                sub_res = call(i.aux, [val(a) for a in i.args])
                for d, r in zip(i.dst, sub_res):
                    env[d] = r
            elif o == 'br':
                cmp_op, t, fl = i.aux
                cond = CMP[cmp_op](val(i.args[0]), val(i.args[1]))
                pc = pos[t if cond else fl]
            elif o == 'jmp':
                pc = pos[i.aux]
            elif o == 'ret':
                return [val(a) for a in i.args]
            elif o == 'trap':
                raise Trap('assert')

        return [env.get(r[0], 0) for r in f.returns]

    return call(name, list(args))


# ---------------------------------------------------------------------------
# 7. Экспорт в DOT, JSON и текстовый отчет
# ---------------------------------------------------------------------------

def cfg_dot(name: str, blocks: List[BasicBlock]) -> str:
    lines = [f'digraph "{name}" {{', '  node [shape=box, fontname=monospace];']
    for b in blocks:
        body = ''.join(str(i).strip() + '\\l' for i in b.instrs)
        lines.append(f'  "{b.label}" [label="{b.label}:\\l{body}"];')
        for s in b.succs:
            lines.append(f'  "{b.label}" -> "{s}";')
    lines.append('}\n')
    return '\n'.join(lines)


def conflicts_dot(name: str, g: Dict[str, Set[str]], col: Dict[str, int]) -> str:
    lines = [f'graph "{name}" {{', '  node [style=filled, colorscheme=set312];']
    for n in sorted(g):
        c = col.get(n, 0)
        lines.append(f'  "{n}" [label="{n}\\nc{c}", fillcolor={c % 12 + 1}];')
    seen = set()
    for a in sorted(g):
        for b in sorted(g[a]):
            edge = tuple(sorted([a, b]))
            if edge not in seen:
                seen.add(edge)
                lines.append(f'  "{a}" -- "{b}";')
    lines.append('}\n')
    return '\n'.join(lines)


def text_report(results, passes: Set[str]) -> str:
    out = [f'# Оптимизации: {",".join(sorted(passes)) or "нет"}']
    for r in results:
        out += [f'\n== {r["name"]} ==', '-- IR до оптимизаций --']
        out += [str(i) for i in r['ir0'].code]
        out += ['-- IR после оптимизаций --']
        out += [str(i) for i in r['ir1'].code]
        out += ['-- Раскраска временных (после) --']
        coloring_str = ', '.join(f'{t}: r{c}' for t, c in sorted(r['col1'].items()))
        out.append('  ' + (coloring_str or '(нет временных)'))
        out.append('-- Метрики (до -> после) --')
        for k in ('instrs', 'blocks', 'temps', 'colors'):
            out.append(f'  {k:7} {r["m0"][k]:>4} -> {r["m1"][k]:>4}')
    return '\n'.join(out) + '\n'


def json_report(results, passes: Set[str]) -> str:
    fn_data = {}
    for r in results:
        f = r['ir1']
        fn_data[r['name']] = {
            'params': f.params,
            'returns': f.returns,
            'uses': f.uses,
            'types': f.types,
            'before': {
                'code': [asdict(i) for i in r['ir0'].code],
                'metrics': r['m0']
            },
            'after': {
                'code': [asdict(i) for i in f.code],
                'metrics': r['m1'],
                'coloring': r['col1'],
                'cfg': {b.label: b.succs for b in r['bb1']}
            }
        }
    return json.dumps({'passes': sorted(passes), 'functions': fn_data}, ensure_ascii=False, indent=2)


def compile_text(text: str, passes: Set[str]):
    ast, errors = analyze_semantics(text)
    if errors:
        return None, errors

    results = []
    for decl in ast.declarations:
        if not isinstance(decl, FunctionNode):
            continue
        func = gen_function(decl)
        b0 = build_cfg(func.code)
        b1 = optimize(copy.deepcopy(b0), passes)
        m0, g0, c0 = analyze(b0)
        m1, g1, c1 = analyze(b1)
        results.append({
            'name': decl.name,
            'ir0': replace(func, code=flatten(b0)),
            'ir1': replace(func, code=flatten(b1)),
            'bb0': b0,
            'bb1': b1,
            'm0': m0,
            'm1': m1,
            'g1': g1,
            'col1': c1
        })
    return results, []


# ---------------------------------------------------------------------------
# 8. CLI точка входа
# ---------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description="Funny IR: TAC, CFG, оптимизации, раскраска (HW4)")
    parser.add_argument("file", help="Путь к файлу с кодом Funny")
    parser.add_argument("--opt", default="const,alg,dce",
                        help="Оптимизации через запятую: const,alg,cse,dce, all или none (по умолчанию: const,alg,dce)")
    parser.add_argument("--dot", action="store_true", help="Сгенерировать CFG и граф конфликтов в формате DOT")
    parser.add_argument("--out", help="Каталог вывода (по умолчанию рядом с исходником)")
    args = parser.parse_args(argv)

    if args.opt == 'all':
        passes = PASSES
    elif args.opt == 'none':
        passes = set()
    else:
        passes = set(args.opt.split(','))

    if passes - PASSES:
        parser.error(f"Неизвестные оптимизации: {sorted(passes - PASSES)}")

    with open(args.file, "r", encoding="utf-8") as f:
        src = f.read()

    results, errors = compile_text(src, passes)
    if errors:
        for err in errors:
            print(f"{args.file}:{err}", file=sys.stderr)
        return 1

    out_dir = args.out or os.path.dirname(os.path.abspath(args.file))
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, os.path.splitext(os.path.basename(args.file))[0])

    txt = text_report(results, passes)
    with open(f"{base}.ir.txt", "w", encoding="utf-8") as f:
        f.write(txt)

    with open(f"{base}.ir.json", "w", encoding="utf-8") as f:
        f.write(json_report(results, passes) + "\n")

    if args.dot:
        for r in results:
            with open(f"{base}.{r['name']}.cfg.dot", "w", encoding="utf-8") as f:
                f.write(cfg_dot(r['name'], r['bb1']))
            with open(f"{base}.{r['name']}.conflicts.dot", "w", encoding="utf-8") as f:
                f.write(conflicts_dot(r['name'], r['g1'], r['col1']))

    print(txt)
    return 0


if __name__ == '__main__':
    sys.exit(main())