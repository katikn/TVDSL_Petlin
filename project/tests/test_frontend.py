import unittest
from frontend import scan, parse_source, desugar, ProjectTypeChecker


class FrontendTests(unittest.TestCase):
    def parse(self, text):
        ast, errors = parse_source(text)
        self.assertEqual(errors, [], '\n'.join(map(str, errors)))
        return ast

    def types(self, text, valid=True):
        ast = desugar(self.parse(text))
        checker = ProjectTypeChecker()
        checker.check_module(ast)
        if valid:
            self.assertEqual(checker.errors, [], '\n'.join(map(str, checker.errors)))
        else:
            self.assertTrue(checker.errors)
        return ast

    def test_tokens(self):
        tokens = scan('f(x:int) returns r:int {r=x+1;}')
        expected = [
            ('IDENT', 'f'), ('DELIM_LPAREN', '('), ('IDENT', 'x'),
            ('DELIM_COLON', ':'), ('KEYWORD_INT', 'int'), ('DELIM_RPAREN', ')'),
            ('KEYWORD_RETURNS', 'returns'), ('IDENT', 'r'), ('DELIM_COLON', ':'),
            ('KEYWORD_INT', 'int'), ('DELIM_LBRACE', '{'), ('IDENT', 'r'),
            ('OP_ASSIGN', '='), ('IDENT', 'x'), ('OP_PLUS', '+'),
            ('INT', '1'), ('DELIM_SEMICOLON', ';'), ('DELIM_RBRACE', '}'),
        ]
        self.assertEqual([(t.type, t.lexeme) for t in tokens], expected)

    def test_keywords_and_positions(self):
        tokens = scan('requires required ensures ensure // комментарий\n  a<=1')
        self.assertEqual([(t.type, t.lexeme) for t in tokens], [
            ('KEYWORD_REQUIRES', 'requires'), ('IDENT', 'required'),
            ('KEYWORD_ENSURES', 'ensures'), ('IDENT', 'ensure'),
            ('IDENT', 'a'), ('OP_LE', '<='), ('INT', '1'),
        ])
        self.assertEqual((tokens[4].line, tokens[4].col), (2, 3))

    def test_ast(self):
        ast = self.parse('f() returns r:int {r=2+3*4;}')
        expr = ast.declarations[0].body.statements[0].value.to_dict()
        self.assertEqual(expr, {
            '_node': 'BinaryOpNode', 'line': 1, 'col': 22, 'op': '+',
            'left': {'_node': 'IntLiteralNode', 'line': 1, 'col': 22, 'value': 2},
            'right': {'_node': 'BinaryOpNode', 'line': 1, 'col': 24, 'op': '*',
                      'left': {'_node': 'IntLiteralNode', 'line': 1, 'col': 24, 'value': 3},
                      'right': {'_node': 'IntLiteralNode', 'line': 1, 'col': 26, 'value': 4}},
        })

    def test_desugar(self):
        ast = self.parse('f() returns a:int[] {a[0]=42;}')
        self.assertEqual(ast.declarations[0].body.statements[0].to_dict(), {
            '_node': 'ArrayAssignStmtNode', 'line': 1, 'col': 22, 'array_name': 'a',
            'index': {'_node': 'IntLiteralNode', 'line': 1, 'col': 24, 'value': 0},
            'value': {'_node': 'IntLiteralNode', 'line': 1, 'col': 27, 'value': 42},
        })
        stmt = desugar(ast).declarations[0].body.statements[0].to_dict()
        self.assertEqual(stmt, {
            '_node': 'AssignStmtNode', 'line': 1, 'col': 22, 'targets': ['a'],
            'value': {'_node': 'ArrayUpdateNode', 'line': 1, 'col': 22,
                      'array': {'_node': 'VariableNode', 'line': 1, 'col': 22, 'name': 'a'},
                      'index': {'_node': 'IntLiteralNode', 'line': 1, 'col': 24, 'value': 0},
                      'value': {'_node': 'IntLiteralNode', 'line': 1, 'col': 27, 'value': 42}},
        })

    def test_locals(self):
        ast = self.types('f(a:int[]) returns r:int uses x, b {x=2; b=a; r=x+length(b);}')
        fn = ast.declarations[0]
        self.assertEqual(fn.local_types, {'x': 'int', 'b': 'int[]'})
        self.assertEqual([x.type_str for x in fn.uses], ['int', 'int[]'])
        self.assertEqual(fn.body.statements[-1].value.inferred_type, 'int')

    def test_array_first_assignment(self):
        ast = self.types('f() returns r:int uses a {a[3]=17; r=length(a);}')
        self.assertEqual(ast.declarations[0].local_types, {'a': 'int[]'})
        self.assertEqual(ast.declarations[0].body.statements[0].value.inferred_type, 'int[]')

    def test_implicit_local(self):
        ast = self.types('f() returns r:int {a[0]=1; r=a[0];}')
        self.assertEqual(ast.declarations[0].local_types, {'a': 'int[]'})

    def test_array_copy(self):
        self.types('f(a:int[]) returns b:int[] {b=a; b[1]=7;}')

    def test_grow_array(self):
        self.types('growarray() returns a:int[] {a[0]=42; a[3]=17;}')

    def test_control_flow(self):
        ast = self.types('f(n:int) returns r:int uses i {i=0; r=0; '
                         'while(i<n) invariant i>=0 {if(i==2) {r=r+1;} else {r=r+2;} i=i+1;}}')
        self.assertEqual(ast.declarations[0].local_types, {'i': 'int'})

    def test_nested_desugar(self):
        ast = desugar(self.parse('f() returns a:int[] {if(true) {a[0]=42;} else a[1]=3;}'))
        stmt = ast.declarations[0].body.statements[0]
        self.assertEqual(type(stmt.then_branch.statements[0].value).__name__, 'ArrayUpdateNode')
        self.assertEqual(type(stmt.else_branch.value).__name__, 'ArrayUpdateNode')

    def test_tuple(self):
        ast = self.types('pair(x:int) returns a:int,b:int {a=x; b=x+1;} '
                         'f() returns r:int uses x,y {x,y=pair(3); r=x+y;}')
        self.assertEqual(ast.declarations[1].local_types, {'x': 'int', 'y': 'int'})

    def test_recursion(self):
        self.types('fact(n:int) returns r:int {if(n<=1) r=1; else r=n*fact(n-1);}')

    def test_contracts_and_formula(self):
        self.types('positive(x:int) => x>=0\n'
                   'f(x:int) requires positive(x) returns r:int ensures r>=0 '
                   '{assume x>=0; r=x; assert r>=0;}')

    def test_quantifier(self):
        self.types('f(a:int[]) requires forall(i:int | i>=0 -> i>=0) '
                   'returns r:int {r=length(a);}')

    def test_bad_syntax(self):
        cases = [
            'f(x) returns r:int {r=x;}',
            'f(x:int) returns r {r=x;}',
            'f() returns {r=1;}',
            'f() returns r:int {r=1}',
            'f() returns r:int {r=(1+2;}',
            'f() returns r:int {r=1;',
            'f() returns r:int {r=@;}',
            'f() returns r:int {r=1+;}',
            'f() returns r:int {r=1;} garbage',
            'f() returns r:int {a[1=3;}',
            'f_1() returns r:int {r=1;}',
            '',
        ]
        for source in cases:
            with self.subTest(source=source):
                _, errors = parse_source(source)
                self.assertTrue(errors)
                self.assertGreaterEqual(errors[0].line, 1)
                self.assertGreaterEqual(errors[0].col, 1)

    def test_bad_types(self):
        cases = [
            'f() returns r:int uses x {x=1; x[0]=3; r=x;}',
            'f(a:int[]) returns r:int {r=a;}',
            'f(a:int[]) returns r:int {a[1]=2; r=0;}',
            'f(x:int) returns r:int {x=2; r=x;}',
            'f() returns r:int uses x {r=0;}',
            'f() returns r:int {r=unknown;}',
            'f() returns r:int {r=true;}',
            'f() returns a:int[] {a[true]=1;}',
            'f() returns a:int[] {a[0]=true;}',
            'pair() returns a:int,b:int {a=1;b=2;} f() returns r:int {r=pair();}',
            'f() returns r:int {r=length(1);}',
        ]
        for source in cases:
            with self.subTest(source=source):
                self.types(source, valid=False)


if __name__ == '__main__':
    unittest.main()
