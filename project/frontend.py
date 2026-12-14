from dataclasses import dataclass
from functools import lru_cache
import re

from lexer import (TokenRule, Token, FUNNY_TOKEN_RULES, build_combined_nfa,
                   nfa_to_dfa, complete_dfa_with_trap, minimize_dfa_hopcroft, tokenize)
from parser import (Parser, ParseError, ASTNode, VarDefNode, FunctionNode,
                    FormulaNode, AssignStmtNode, ArrayAssignStmtNode,
                    VariableNode, BlockStmtNode, CallNode, BinaryOpNode)
from typechecker import TypeChecker, Symbol


@lru_cache(maxsize=1)
def build_dfa():
    # Актуальная грамматика: function не является ключевым словом,
    # requires/ensures являются; идентификаторы состоят из букв и цифр.
    rules = [r for r in FUNNY_TOKEN_RULES if r.name not in ('KEYWORD_FUNCTION', 'IDENT',
                                                        'KEYWORD_REQUIRES', 'KEYWORD_ENSURES')]
    rules.extend([
        TokenRule('KEYWORD_REQUIRES', 'requires', 100),
        TokenRule('KEYWORD_ENSURES', 'ensures', 100),
        TokenRule('IDENT', '[A-Za-z][A-Za-z0-9]*', 40),
    ])
    nfa, start = build_combined_nfa(rules)
    return minimize_dfa_hopcroft(complete_dfa_with_trap(nfa_to_dfa(nfa, start)))


def scan(text):
    # DFA из HW01 работает с ASCII. Комментарии могут содержать Unicode.
    # Заменяем их пробелами, сохраняя исходные позиции токенов.
    text = re.sub(r'//[^\r\n]*', lambda m: ' ' * len(m.group()), text)
    return tokenize(text, build_dfa())


class ProjectParser(Parser):
    def parse_var_def(self):
        name = self.consume('IDENT', 'Ожидалось имя переменной')
        self.consume('DELIM_COLON', 'Необходимо указать тип')
        return VarDefNode(name.line, name.col, name.lexeme, self.parse_type())

    def parse_local_def(self):
        name = self.consume('IDENT', 'Ожидалось имя локальной переменной')
        type_str = self.parse_type() if self.match('DELIM_COLON') else None
        return VarDefNode(name.line, name.col, name.lexeme, type_str)

    def parse_function_or_formula(self):
        name = self.consume('IDENT', 'Ожидалось имя функции или формулы')
        self.consume('DELIM_LPAREN', "Ожидалась '('")
        params = self.parse_param_list()
        self.consume('DELIM_RPAREN', "Ожидалась ')'")
        if self.match('OP_FAT_ARROW'):
            body = self.parse_predicate()
            self.match('DELIM_SEMICOLON')
            return FormulaNode(name.line, name.col, name.lexeme, params, body)

        requires = None
        if self.match('KEYWORD_REQUIRES'):
            requires = self.parse_predicate()
        self.consume('KEYWORD_RETURNS', "Ожидалось 'returns'")
        returns = [self.parse_var_def()]
        while self.match('DELIM_COMMA'):
            returns.append(self.parse_var_def())

        ensures = None
        if self.match('KEYWORD_ENSURES'):
            ensures = self.parse_predicate()
        uses = []
        if self.match('KEYWORD_USES'):
            uses.append(self.parse_local_def())
            while self.match('DELIM_COMMA'):
                uses.append(self.parse_local_def())
        body = self.parse_statement()
        return FunctionNode(name.line, name.col, name.lexeme, params, returns,
                            body, requires, ensures, uses)

    def parse_expression(self):
        return self.parse_arithmetic()

    def parse_predicate(self):
        return self.parse_implies()

    def parse_not(self):
        # Квантор может входить в состав более сложного предиката.
        if self.check('KEYWORD_FORALL') or self.check('KEYWORD_EXISTS'):
            return super().parse_predicate()
        return super().parse_not()


def parse_source(text):
    tokens = scan(text)
    errors = [ParseError(f'Недопустимый символ {t.lexeme!r}', t.line, t.col)
              for t in tokens if t.type == 'ERROR']
    if errors:
        return None, errors
    line = text.count('\n') + 1
    col = len(text.rsplit('\n', 1)[-1]) + 1
    parser = ProjectParser(tokens + [Token('EOF', '', line, col)])
    ast = parser.parse_module()
    return ast, parser.errors


@dataclass
class ArrayUpdateNode(ASTNode):
    array: ASTNode
    index: ASTNode
    value: ASTNode


def desugar(node):
    # a[i] = v -> a = set(a, i, v), где set — внутренний узел AST.
    if isinstance(node, ArrayAssignStmtNode):
        array = VariableNode(node.line, node.col, node.array_name)
        update = ArrayUpdateNode(node.line, node.col, array, node.index, node.value)
        return AssignStmtNode(node.line, node.col, [node.array_name], update)
    for name, value in vars(node).items():
        if isinstance(value, ASTNode):
            setattr(node, name, desugar(value))
        elif isinstance(value, list):
            setattr(node, name, [desugar(item) if isinstance(item, ASTNode) else item
                                 for item in value])
    return node


class ProjectTypeChecker(TypeChecker):
    def __init__(self):
        super().__init__()
        self.parameters = set()

    def define(self, var):
        symbol = Symbol(var.name, var.type_str, var.line, var.col, var.type_str is None)
        if not self.current_scope.define(var.name, symbol):
            self.error(f'Повторное имя {var.name}', var.line, var.col)

    def check_function(self, node):
        self.current_function = self.functions.get(node.name)
        if len(node.returns) > 1 and any(r.type_str != 'int' for r in node.returns):
            self.error('ABI множественного возврата требует int', node.line, node.col)
        if len(node.params) > 255:
            self.error('Слишком много параметров JVM', node.line, node.col)
        self.enter_scope()
        self.parameters = {p.name for p in node.params}
        for param in node.params:
            self.define(param)
        self.check_condition(node.requires, 'requires')
        for result in node.returns:
            self.define(result)
        self.check_condition(node.ensures, 'ensures')
        for local in node.uses:
            self.define(local)
        self.check_statement(node.body)

        # Типы локальных переменных относятся ко всей функции, а не к блоку.
        local_types = {}
        excluded = self.parameters | {r.name for r in node.returns}
        for name, symbol in self.current_scope.symbols.items():
            if name in excluded:
                continue
            if symbol.type_str is None:
                self.error(f'Не удалось вывести тип {name}', symbol.line, symbol.col)
            else:
                local_types[name] = symbol.type_str
        node.local_types = local_types
        for local in node.uses:
            local.type_str = local_types.get(local.name, local.type_str)
        self.exit_scope()
        self.parameters = set()
        self.current_function = None

    def check_condition(self, expr, context):
        if expr is not None:
            actual = self.check_expression(expr)
            if actual not in ('bool', 'error'):
                self.error(f'{context}: требуется предикат', expr.line, expr.col)

    def assign(self, name, actual, stmt):
        if name in self.parameters:
            self.error(f'Нельзя изменять параметр {name}', stmt.line, stmt.col)
            return
        if actual == 'error':
            return
        if actual not in ('int', 'int[]'):
            self.error(f'Недопустимый тип присваивания: {actual}', stmt.line, stmt.col)
            return
        symbol = self.current_scope.lookup(name)
        if symbol is None:
            self.current_scope.define(name, Symbol(name, actual, stmt.line, stmt.col, True))
        elif symbol.type_str is None:
            symbol.type_str = actual
        elif symbol.type_str != actual:
            self.error(f'{name}: ожидался {symbol.type_str}, получен {actual}', stmt.line, stmt.col)

    def check_statement(self, stmt):
        if isinstance(stmt, BlockStmtNode):
            for child in stmt.statements:
                self.check_statement(child)
            return
        if not isinstance(stmt, AssignStmtNode):
            return super().check_statement(stmt)

        actual = self.check_expression(stmt.value)
        if len(set(stmt.targets)) != len(stmt.targets):
            self.error('Повторная цель присваивания', stmt.line, stmt.col)
        if len(stmt.targets) == 1:
            self.assign(stmt.targets[0], actual, stmt)
            return
        signature = self.functions.get(stmt.value.name) if isinstance(stmt.value, CallNode) else None
        if signature is None or signature.is_formula or len(signature.return_types) != len(stmt.targets):
            self.error('Неверное множественное присваивание', stmt.line, stmt.col)
            return
        for name, type_str in zip(stmt.targets, signature.return_types):
            self.assign(name, type_str, stmt)

    def _check_expr_internal(self, expr):
        if isinstance(expr, ArrayUpdateNode):
            # Первая запись в массив также выводит тип int[].
            symbol = self.current_scope.lookup(expr.array.name)
            if symbol is None or symbol.type_str is None:
                self.assign(expr.array.name, 'int[]', expr)
            types = [self.check_expression(e) for e in (expr.array, expr.index, expr.value)]
            if types == ['int[]', 'int', 'int']:
                return 'int[]'
            if 'error' not in types:
                self.error('set ожидает int[], int, int', expr.line, expr.col)
            return 'error'
        if isinstance(expr, VariableNode):
            symbol = self.current_scope.lookup(expr.name)
            if symbol is not None and symbol.type_str is None:
                self.error(f'Тип {expr.name} ещё не выведен', expr.line, expr.col)
                return 'error'
        actual = super()._check_expr_internal(expr)
        if isinstance(expr, BinaryOpNode) and expr.op in ('==', '!='):
            if getattr(expr.left, 'inferred_type', None) not in ('int', 'int[]', 'bool', 'error'):
                self.error('Кортеж нельзя сравнивать как значение', expr.line, expr.col)
                return 'error'
        return actual
