"""Full path: source Funny → HW01-03 frontend → TAC → class → real JVM."""
import tempfile
import unittest
from pathlib import Path
from compiler import checked_ast
from ir import lower, optimized_functions
from codegen import compile_class
from runner import run_class

HERE=Path(__file__).resolve().parents[1]


class IntegrationTests(unittest.TestCase):
    def run_source(self,source,function,args=(),expected=None,error=None,asserts=False,modes=(False,True)):
        ast=checked_ast(source)
        funcs=lower(ast,asserts)
        for opt in modes:
            with self.subTest(optimized=opt), tempfile.TemporaryDirectory() as d:
                path=compile_class(optimized_functions(funcs) if opt else funcs,'Main',d)
                result=run_class(path,function,list(args))
                if error:
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn(error,result.stderr)
                else:
                    self.assertEqual(result.returncode,0,result.stderr)
                    self.assertEqual(result.stdout.strip(),expected)

    def example(self,name):
        return (HERE/'examples'/name).read_text()

    def test_arithmetic(self):
        self.run_source('f(x:int) returns r:int {r=x*2+3;}', 'f',['4'],'11')

    def test_loop(self):
        self.run_source(self.example('sum.funny'),'sum',['5'],'10')

    def test_array_grow(self):
        self.run_source(self.example('arrays.funny'),'growarray',expected='[42, 0, 0, 17]')

    def test_array_length(self):
        self.run_source(self.example('arrays.funny'),'size',expected='4')

    def test_array_copy(self):
        src='f(a:int[]) returns r:int uses b {b=a; b[1]=99; r=a[1]+b[1];}'
        self.run_source(src,'f',['[1,2,3]'],'101')

    def test_tuple(self):
        self.run_source(self.example('functions.funny'),'pair',['4'],'[4, 5]')
        self.run_source(self.example('functions.funny'),'usepair',['4'],'9')

    def test_recursion(self):
        self.run_source(self.example('functions.funny'),'fact',['6'],'720')

    def test_runtime_exceptions(self):
        src=self.example('traps.funny')
        self.run_source(src,'divzero',['0'],error='ArithmeticException')
        self.run_source(src,'readbad',error='ArrayIndexOutOfBoundsException')
        self.run_source(src,'writebad',error='ArrayIndexOutOfBoundsException')

    def test_asserts(self):
        src=self.example('asserts.funny')
        for f in ('check','assumption'):
            self.run_source(src,f,['0'],'0',asserts=False)
            self.run_source(src,f,['0'],error='AssertionError',asserts=True)
            self.run_source(src,f,['3'],'3',asserts=True)

    def test_semantics(self):
        cases=[
            'f(x:int) returns r:int {x=1; r=x;}',
            'f(a:int[]) returns r:int {a[0]=1; r=0;}',
            'f() returns r:int {r=unknown;}',
            'f(a:int[]) returns r:int {r=a;}',
            'p(x:int) returns a:int,b:int {a=x;b=x;} f() returns r:int {r=p(1);}',
            'p(x:int) returns a:int,b:int {a=x;b=x;} f() returns r:int {a,b=p();r=a;}',
            'p() returns a:int,b:int {a=1;b=2;} f(x:int) returns r:int {x,r=p();}',
            'p() returns a:int,b:int[] {a=1;b[0]=2;}',
            'p() returns a:int,b:int {a=1;b=2;} f() returns r:int {x,x=p();r=x;}',
        ]
        for src in cases:
            with self.subTest(source=src), self.assertRaisesRegex(ValueError,r'\[\d+:\d+\]'):
                checked_ast(src)


if __name__=='__main__': unittest.main()
