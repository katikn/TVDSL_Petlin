"""TAC, CFG and local optimization passes, adapted from the HW04 design."""
from dataclasses import dataclass, field
from copy import deepcopy


def wrap32(x):
    return (x + 2**31) % 2**32 - 2**31


def int_div(a, b):
    if not b:
        return None
    q = abs(a) // abs(b)
    return wrap32(q if (a < 0) == (b < 0) else -q)


ALU = {'add': lambda a,b: wrap32(a+b), 'sub': lambda a,b: wrap32(a-b),
       'mul': lambda a,b: wrap32(a*b), 'div': int_div, 'neg': lambda a: wrap32(-a)}
CMP = {'==': lambda a,b: a==b, '!=': lambda a,b: a!=b,
       '<': lambda a,b: a<b, '<=': lambda a,b: a<=b,
       '>': lambda a,b: a>b, '>=': lambda a,b: a>=b}


@dataclass
class Instr:
    op: str
    dst: object = None
    args: list = field(default_factory=list)
    aux: object = None

    def defs(self):
        return self.dst if isinstance(self.dst, list) else ([self.dst] if self.dst is not None else [])

    def uses(self):
        return {a for a in self.args if isinstance(a, str)}

    def __str__(self):
        if self.op == 'label':
            return f'{self.aux}:'
        lhs = f'{self.dst} = ' if self.dst is not None else ''
        return f'  {lhs}{self.op} ' + ', '.join(map(str, self.args)) + (f' [{self.aux}]' if self.aux is not None else '')


@dataclass
class IRFunc:
    name: str
    params: list
    returns: list
    types: dict
    code: list
    formula: bool = False


@dataclass
class BasicBlock:
    label: str
    instrs: list = field(default_factory=list)

    @property
    def succs(self):
        if not self.instrs:
            return []
        i = self.instrs[-1]
        if i.op == 'jmp':
            return [i.aux]
        if i.op == 'br':
            return list(dict.fromkeys(i.aux[1:]))
        return []


TERMS = {'jmp', 'br', 'ret', 'trap'}


def build_cfg(code):
    blocks = []
    for i in deepcopy(code):
        if i.op == 'label':
            if blocks and (not blocks[-1].instrs or blocks[-1].instrs[-1].op not in TERMS):
                blocks[-1].instrs.append(Instr('jmp', aux=i.aux))
            blocks.append(BasicBlock(i.aux))
        else:
            if not blocks or (blocks[-1].instrs and blocks[-1].instrs[-1].op in TERMS):
                blocks.append(BasicBlock(f'@block{len(blocks)}'))
            blocks[-1].instrs.append(i)
    return blocks


def reachable(blocks):
    by_label = {b.label: b for b in blocks}
    seen, todo = set(), [blocks[0].label] if blocks else []
    while todo:
        label = todo.pop()
        if label not in seen:
            seen.add(label)
            todo.extend(by_label[label].succs)
    return [b for b in blocks if b.label in seen]


def flatten(blocks):
    return [i for b in blocks for i in [Instr('label', aux=b.label), *b.instrs]]


def p_const(block):
    env = {}
    for i in block.instrs:
        i.args = [env.get(a, a) if isinstance(a, str) else a for a in i.args]
        if i.op in ALU and all(isinstance(a, int) for a in i.args):
            v = ALU[i.op](*i.args)
            if v is not None:
                i.op, i.args = 'mov', [v]
        if i.op == 'br' and all(isinstance(a, int) for a in i.args):
            cmp, t, f = i.aux
            i.op, i.aux, i.args = 'jmp', t if CMP[cmp](*i.args) else f, []
        for d in i.defs():
            env.pop(d, None)
        if i.op == 'mov' and isinstance(i.args[0], int):
            env[i.dst] = i.args[0]


def p_alg(block):
    for i in block.instrs:
        if i.op not in ('add','sub','mul','div'):
            continue
        x, y = i.args
        op = i.op
        r = None
        if (op in ('add','sub') and y == 0) or (op in ('mul','div') and y == 1):
            r = x
        elif (op == 'add' and x == 0) or (op == 'mul' and x == 1):
            r = y
        elif (op == 'mul' and (x == 0 or y == 0)) or (op == 'sub' and x == y):
            r = 0
        # x/x cannot be simplified: x may be zero.
        if r is not None:
            i.op, i.args = 'mov', [r]


def liveness(blocks):
    use, defs = {}, {}
    for b in blocks:
        u, d = set(), set()
        for i in b.instrs:
            u |= i.uses() - d
            d.update(i.defs())
        use[b.label], defs[b.label] = u, d
    lin = {b.label: set() for b in blocks}
    lout = {b.label: set() for b in blocks}
    while True:
        changed = False
        for b in reversed(blocks):
            out = set().union(*(lin[s] for s in b.succs))
            inside = use[b.label] | (out - defs[b.label])
            if (inside, out) != (lin[b.label], lout[b.label]):
                lin[b.label], lout[b.label] = inside, out
                changed = True
        if not changed:
            return lin, lout


def p_dce(blocks):
    _, outs = liveness(blocks)
    for b in blocks:
        live, keep = set(outs[b.label]), []
        for i in reversed(b.instrs):
            d = set(i.defs())
            pure = i.op in {'mov','add','sub','mul','neg'}
            # Never discard reads, updates, calls or division: they may trap.
            if (pure and d and not (d & live)) or (i.op == 'mov' and i.dst == i.args[0]):
                continue
            keep.append(i)
            live = (live - d) | i.uses()
        b.instrs = keep[::-1]


def optimize(blocks):
    blocks = deepcopy(blocks)
    for _ in range(30):
        snapshot = repr(blocks)
        for b in blocks:
            p_const(b)
            p_alg(b)
        blocks = reachable(blocks)
        p_dce(blocks)
        if repr(blocks) == snapshot:
            break
    return blocks


class IRGen:
    """Lower the typed AST to TAC. All branches have explicit successors."""
    def __init__(self, decl, runtime_asserts):
        self.decl = decl
        self.runtime_asserts = runtime_asserts
        self.code = []
        self.temp_count = self.label_count = 0
        self.types = {v.name:v.type_str for v in decl.params + getattr(decl,'returns',[]) + getattr(decl,'uses',[])}
        self.types.update(getattr(decl,'local_types',{}))

    def emit(self, op, dst=None, args=(), aux=None):
        self.code.append(Instr(op,dst,list(args),aux))

    def tmp(self, ty='int'):
        self.temp_count += 1
        name = f'%t{self.temp_count}'
        self.types[name] = ty
        return name

    def label(self):
        self.label_count += 1
        return f'L{self.label_count}'

    def place(self, label):
        self.emit('label',aux=label)

    def expr(self,e):
        k = type(e).__name__
        if k == 'IntLiteralNode':
            return wrap32(e.value)
        if k == 'BoolLiteralNode':
            return int(e.value)
        if k == 'VariableNode':
            return e.name
        if k == 'QuantifierNode':
            raise ValueError(f'[{e.line}:{e.col}] Квантор допустим только в статической аннотации')
        if k == 'BinaryOpNode' and e.op in ('+','-','*','/'):
            d = self.tmp()
            self.emit({'+':'add','-':'sub','*':'mul','/':'div'}[e.op],d,[self.expr(e.left),self.expr(e.right)])
            return d
        if k == 'UnaryOpNode' and e.op == '-':
            d = self.tmp()
            self.emit('neg',d,[self.expr(e.operand)])
            return d
        if k == 'ArrayAccessNode':
            d = self.tmp()
            self.emit('aload',d,[e.array_name,self.expr(e.index)])
            return d
        if k == 'ArrayUpdateNode':
            d = self.tmp('int[]')
            self.emit('awith',d,[self.expr(e.array),self.expr(e.index),self.expr(e.value)])
            return d
        if k == 'CallNode':
            d = self.tmp(e.inferred_type)
            args = [self.expr(a) for a in e.args]
            self.emit('alen' if e.name == 'length' else 'call',d,args,None if e.name == 'length' else e.name)
            return d
        if k in ('BinaryOpNode','UnaryOpNode'):
            d = self.tmp('bool')
            t,f,end = self.label(),self.label(),self.label()
            self.cond(e,t,f)
            self.place(t); self.emit('mov',d,[1]); self.emit('jmp',aux=end)
            self.place(f); self.emit('mov',d,[0]); self.emit('jmp',aux=end)
            self.place(end)
            return d
        raise ValueError(f'Не поддерживается выражение {k}')

    def cond(self,e,t,f):
        k = type(e).__name__
        if k == 'BinaryOpNode' and e.op in CMP:
            self.emit('br',args=[self.expr(e.left),self.expr(e.right)],aux=(e.op,t,f))
        elif k == 'BinaryOpNode' and e.op in ('and','or','->'):
            mid = self.label()
            if e.op == 'and': self.cond(e.left,mid,f)
            elif e.op == 'or': self.cond(e.left,t,mid)
            else: self.cond(e.left,mid,t)
            self.place(mid); self.cond(e.right,t,f)
        elif k == 'UnaryOpNode' and e.op == 'not':
            self.cond(e.operand,f,t)
        elif k == 'BoolLiteralNode':
            self.emit('jmp',aux=t if e.value else f)
        else:
            self.emit('br',args=[self.expr(e),1],aux=('==',t,f))

    def stmt(self,s):
        k = type(s).__name__
        if k == 'BlockStmtNode':
            for child in s.statements: self.stmt(child)
        elif k == 'AssignStmtNode':
            if len(s.targets) == 1:
                self.emit('mov',s.targets[0],[self.expr(s.value)])
            else:
                self.emit('call',list(s.targets),[self.expr(a) for a in s.value.args],s.value.name)
        elif k == 'IfStmtNode':
            t,f,end = self.label(),self.label(),self.label()
            self.cond(s.condition,t,f)
            self.place(t); self.stmt(s.then_branch); self.emit('jmp',aux=end)
            self.place(f)
            if s.else_branch: self.stmt(s.else_branch)
            self.emit('jmp',aux=end); self.place(end)
        elif k == 'WhileStmtNode':
            head,body,end = self.label(),self.label(),self.label()
            self.emit('jmp',aux=head); self.place(head)
            self.cond(s.condition,body,end)
            self.place(body); self.stmt(s.body); self.emit('jmp',aux=head); self.place(end)
        elif k in ('AssertStmtNode','AssumeStmtNode'):
            if self.runtime_asserts:
                ok,bad = self.label(),self.label()
                self.cond(s.predicate,ok,bad)
                self.place(bad); self.emit('trap',aux=f'{k[:-8]} at {s.line}:{s.col}')
                self.place(ok)
        else:
            raise ValueError(f'Не поддерживается оператор {k}')

    def generate(self):
        d = self.decl
        formula = type(d).__name__ == 'FormulaNode'
        self.place('entry')
        if formula:
            self.emit('ret',args=[self.expr(d.body)])
            returns = [('@result','bool')]
        else:
            self.stmt(d.body)
            returns = [(r.name,r.type_str) for r in d.returns]
            self.emit('ret',args=[r[0] for r in returns])
        return IRFunc(d.name,[(p.name,p.type_str) for p in d.params],returns,self.types,self.code,formula)


def lower(module,runtime_asserts=False):
    # Formulas are specification-only; emit executable ones on demand when
    # called by executable predicates. Quantified formulas remain static.
    declarations = {d.name:d for d in module.declarations}
    needed = set(d.name for d in module.declarations if type(d).__name__ == 'FunctionNode')
    result = {}
    while needed - result.keys():
        name = sorted(needed - result.keys())[0]
        f = IRGen(declarations[name],runtime_asserts).generate()
        result[name] = f
        needed.update(i.aux for i in f.code if i.op == 'call')
    return result


def optimized_functions(funcs):
    result = deepcopy(funcs)
    for f in result.values():
        f.code = flatten(optimize(build_cfg(f.code)))
    return result
