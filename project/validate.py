"""Translation validation of small TAC blocks using 32-bit SMT bitvectors."""
import argparse
import ctypes
import ctypes.util
from pathlib import Path
import shutil
import subprocess
from ir import Instr


def smt(block_before, block_after, inputs, output):
    lines=['(set-logic QF_BV)']
    lines += [f'(declare-fun {x} () (_ BitVec 32))' for x in inputs]
    def evaluate(block):
        env={x:x for x in inputs}
        def value(a):
            return f'(_ bv{a % 2**32} 32)' if isinstance(a,int) else env[a]
        for i in block:
            vals=[value(a) for a in i.args]
            if i.op=='mov': expr=vals[0]
            elif i.op in ('add','sub','mul'):
                op={"add":"bvadd","sub":"bvsub","mul":"bvmul"}[i.op]
                expr=f'({op} {vals[0]} {vals[1]})'
            else: raise ValueError(f'Unsupported instruction: {i.op}')
            env[i.dst]=expr
        return env[output]
    a,b=evaluate(block_before),evaluate(block_after)
    lines += [f'(assert (not (= {a} {b})))','(check-sat)']
    return '\n'.join(lines)+'\n'


def solve(text):
    executable=shutil.which('z3')
    if executable:
        def run(script):
            result=subprocess.run([executable,'-in','-smt2'],input=script,text=True,capture_output=True,check=True)
            return result.stdout.strip()
    else:
        library=ctypes.util.find_library('z3')
        if not library: raise RuntimeError('Установи Z3: brew install z3')
        z3=ctypes.CDLL(library)
        z3.Z3_mk_config.restype=ctypes.c_void_p
        z3.Z3_mk_context.argtypes=[ctypes.c_void_p]; z3.Z3_mk_context.restype=ctypes.c_void_p
        z3.Z3_del_config.argtypes=[ctypes.c_void_p]
        z3.Z3_del_context.argtypes=[ctypes.c_void_p]
        z3.Z3_eval_smtlib2_string.argtypes=[ctypes.c_void_p,ctypes.c_char_p]
        z3.Z3_eval_smtlib2_string.restype=ctypes.c_char_p
        def run(script):
            config=z3.Z3_mk_config(); ctx=z3.Z3_mk_context(config); z3.Z3_del_config(config)
            try: return z3.Z3_eval_smtlib2_string(ctx,script.encode()).decode().strip()
            finally: z3.Z3_del_context(ctx)
    result=run(text)
    if result.splitlines()[0]=='sat': return run(text+'(get-model)\n')
    return result


def examples():
    for name,op,n,expected in [('add_zero','add',0,'unsat'),('mul_one','mul',1,'unsat'),('bad_add','add',1,'sat')]:
        yield name,smt([Instr(op,'r',['x',n])],[Instr('mov','r',['x'])],['x'],'r'),expected


def main():
    p=argparse.ArgumentParser(); p.add_argument('--out',type=Path,default=Path('build/smt')); args=p.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    for name,script,expected in examples():
        (args.out/(name+'.smt2')).write_text(script)
        result=solve(script)
        print(f'{name}: {result}')
        if result.splitlines()[0]!=expected: return 1
    return 0


if __name__=='__main__': raise SystemExit(main())
