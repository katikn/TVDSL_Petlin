"""Backend tests independent of HW01-03: real JVM, both optimization modes."""
import tempfile
import unittest
from pathlib import Path
from ir import IRFunc, Instr, optimized_functions, build_cfg, lower
from codegen import compile_class, descriptor
from runner import run_class


def node(kind, **kwargs):
    obj=type(kind, (), {})()
    vars(obj).update(kwargs)
    return obj


def v(name,ty='int'):
    return node('VarDefNode',name=name,type_str=ty)


def var(name,ty='int'):
    return node('VariableNode',name=name,inferred_type=ty)


def num(value): return node('IntLiteralNode',value=value,inferred_type='int')
def binary(op,a,b): return node('BinaryOpNode',op=op,left=a,right=b)
def assign(name,value): return node('AssignStmtNode',targets=[name],value=value)
def block(*stmts): return node('BlockStmtNode',statements=list(stmts))
def fn(name,params,returns,body,locals_=None):
    return node('FunctionNode',name=name,params=params,returns=returns,uses=[],local_types=locals_ or {},body=body)
def update(a,i,x): return node('ArrayUpdateNode',array=var(a,'int[]'),index=num(i),value=num(x))
def access(a,i): return node('ArrayAccessNode',array_name=a,index=num(i))
def call(name,*args,ty='int'): return node('CallNode',name=name,args=list(args),inferred_type=ty)


class BackendTests(unittest.TestCase):
    def run_program(self,decls,function,args=(),expected=None,error=None,asserts=False,modes=(False,True)):
        funcs=lower(node('ModuleNode',declarations=decls),asserts)
        for opt in modes:
            with self.subTest(optimized=opt), tempfile.TemporaryDirectory() as d:
                path=compile_class(optimized_functions(funcs) if opt else funcs,'Main',d)
                self.assertEqual(path.read_bytes()[:4],b'\xca\xfe\xba\xbe')
                result=run_class(path,function,list(args))
                if error:
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn(error,result.stderr)
                else:
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertEqual(result.stdout.strip(),expected)

    def test_arithmetic_overflow(self):
        f=fn('calc',[v('x')],[v('r')],assign('r',binary('+',binary('*',var('x'),num(2)),num(1))))
        self.run_program([f],'calc',['2147483647'], '-1')

    def test_division_min(self):
        f=fn('calc',[],[v('r')],assign('r',binary('/',num(-2147483648),num(-1))))
        self.run_program([f],'calc',expected='-2147483648')

    def test_loop_and_if(self):
        conditional=node('IfStmtNode',condition=binary('==',var('i'),num(2)),then_branch=assign('r',binary('+',var('r'),num(1))),else_branch=assign('r',binary('+',var('r'),num(2))))
        loop=node('WhileStmtNode',condition=binary('<',var('i'),var('n')),body=block(conditional,assign('i',binary('+',var('i'),num(1)))))
        f=fn('sum',[v('n')],[v('r')],block(assign('i',num(0)),assign('r',num(0)),loop),{'i':'int'})
        self.run_program([f],'sum',['5'],'9')

    def test_array_grow(self):
        f=fn('grow',[],[v('a','int[]')],block(assign('a',update('a',0,42)),assign('a',update('a',3,17))))
        self.run_program([f],'grow',expected='[42, 0, 0, 17]')

    def test_array_copy(self):
        f=fn('copy',[v('a','int[]')],[v('r')],block(assign('b',var('a','int[]')),assign('b',update('b',1,99)),assign('r',binary('+',access('a',1),access('b',1)))),{'b':'int[]'})
        self.run_program([f],'copy',['[1,2,3]'],'101')

    def test_array_equality(self):
        f=fn('eq',[v('a','int[]'),v('b','int[]')],[v('r')],node('IfStmtNode',condition=binary('==',var('a','int[]'),var('b','int[]')),then_branch=assign('r',num(1)),else_branch=assign('r',num(0))))
        self.run_program([f],'eq',['[1,2]','[1,2]'],'1')
        self.run_program([f],'eq',['[1,2]','[1,3]'],'0')

    def test_tuple(self):
        pair=fn('pair',[v('x')],[v('a'),v('b')],block(assign('a',var('x')),assign('b',binary('+',var('x'),num(1)))))
        f=fn('usepair',[],[v('r')],block(node('AssignStmtNode',targets=['x','y'],value=call('pair',num(4))),assign('r',binary('+',var('x'),var('y')))),{'x':'int','y':'int'})
        self.run_program([pair,f],'pair',['4'],'[4, 5]')
        self.run_program([pair,f],'usepair',expected='9')

    def test_recursive(self):
        f=fn('fact',[v('n')],[v('r')],node('IfStmtNode',condition=binary('<=',var('n'),num(1)),then_branch=assign('r',num(1)),else_branch=assign('r',binary('*',var('n'),call('fact',binary('-',var('n'),num(1)))))))
        self.run_program([f],'fact',['6'],'720')

    def test_division_not_deleted(self):
        f=fn('fail',[v('x')],[v('r')],block(assign('unused',binary('/',var('x'),var('x'))),assign('r',num(5))),{'unused':'int'})
        self.run_program([f],'fail',['0'],error='ArithmeticException')

    def test_read_not_deleted(self):
        f=fn('fail',[],[v('r')],block(assign('unused',access('a',0)),assign('r',num(5))),{'unused':'int','a':'int[]'})
        self.run_program([f],'fail',error='ArrayIndexOutOfBoundsException')

    def test_negative_write(self):
        f=fn('fail',[],[v('a','int[]')],assign('a',update('a',-1,4)))
        self.run_program([f],'fail',error='ArrayIndexOutOfBoundsException')

    def test_short_circuit(self):
        cond=binary('and',node('BoolLiteralNode',value=False),binary('==',binary('/',num(1),num(0)),num(0)))
        f=fn('f',[],[v('r')],node('IfStmtNode',condition=cond,then_branch=assign('r',num(1)),else_branch=assign('r',num(2))))
        self.run_program([f],'f',expected='2')

    def test_assert_and_assume(self):
        for kind in ('AssertStmtNode','AssumeStmtNode'):
            f=fn('f',[],[v('r')],block(node(kind,predicate=node('BoolLiteralNode',value=False),line=1,col=1),assign('r',num(3))))
            self.run_program([f],'f',expected='3',asserts=False)
            self.run_program([f],'f',error='AssertionError',asserts=True)

    def test_formula_call(self):
        formula=node('FormulaNode',name='positive',params=[v('x')],body=binary('>',var('x'),num(0)))
        pred=call('positive',var('x'),ty='bool')
        f=fn('check',[v('x')],[v('r')],block(node('AssertStmtNode',predicate=pred,line=1,col=1),assign('r',var('x'))))
        self.run_program([f,formula],'check',['0'],error='AssertionError',asserts=True)
        self.run_program([f,formula],'check',['3'],'3',asserts=True)

    def test_array_return_and_length(self):
        grow=fn('grow',[],[v('a','int[]')],assign('a',update('a',3,17)))
        f=fn('size',[],[v('r')],block(assign('a',call('grow',ty='int[]')),assign('r',call('length',var('a','int[]')))),{'a':'int[]'})
        self.run_program([grow,f],'size',expected='4')

    def test_tuple_assignment_order(self):
        swap=fn('swap',[v('x'),v('y')],[v('a'),v('b')],block(assign('a',var('y')),assign('b',var('x'))))
        f=fn('f',[],[v('x'),v('y')],block(assign('x',num(1)),assign('y',num(2)),node('AssignStmtNode',targets=['x','y'],value=call('swap',var('x'),var('y')))))
        self.run_program([swap,f],'f',expected='[2, 1]')

    def test_opt_and_cfg(self):
        f=IRFunc('f',[],[('r','int')],{'r':'int','%t1':'int','%t2':'int'},[Instr('label',aux='entry'),Instr('add','%t1',[2,3]),Instr('mul','%t2',[3,4]),Instr('mov','r',['%t1']),Instr('ret',args=['r'])])
        out=optimized_functions({'f':f})['f']
        self.assertEqual([i.op for i in out.code],['label','ret'])
        self.assertEqual(out.code[-1].args,[5])
        self.assertEqual(build_cfg(out.code)[0].succs,[])
        self.assertEqual(descriptor(out),'()I')


if __name__=='__main__': unittest.main()
